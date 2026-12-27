"""Keyboard layouts for the panels (GET /api/esphome_media_relay/keyboard), made here from xkeyboard-config.

The same tables as ESPHome's hid component makes (script/generate_hid_layouts.py, hid/layouts):
xkeyboard-config's symbols and keycodes/evdev from its release archive, the keysym names from
libxkbcommon's xkbcommon-keysyms.h. Installed (async_install, from a panel's sources: its options) into <config>/esphome_media_relay/keyboard: a
<name>.kbl per layout (hid::parse_layout()) and index.tsv; till then the ones in keyboard/ next to
this file are served.
"""

from __future__ import annotations

import asyncio
import bz2
from dataclasses import dataclass
from datetime import datetime
import gzip
import io
import json
import logging
import lzma
from pathlib import Path
import re
import shutil
import struct
import tarfile
import unicodedata
import zlib

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .relay_core.urls import read_up_to

_LOGGER = logging.getLogger(__name__)

DEFAULT_XKB_URL = "https://www.x.org/releases/individual/data/xkeyboard-config/xkeyboard-config-2.47.tar.xz"
DEFAULT_KEYSYMS_URL = (
    "https://raw.githubusercontent.com/xkbcommon/libxkbcommon/xkbcommon-1.13.0/include/xkbcommon/xkbcommon-keysyms.h"
)
BUNDLED_DIR = Path(__file__).parent / "keyboard"
DOWNLOAD_TIMEOUT_S = 120
DOWNLOAD_MAX_BYTES = 64 * 1024 * 1024
UNPACKED_MAX_BYTES = 128 * 1024 * 1024
INSTALLED = "installed.json"
# The panel's settings for them (GET/POST /api/esphome_media_relay/options).
KEYBOARD_SOURCE = "keyboard_source"
KEYBOARD_KEYSYMS = "keyboard_keysyms"
KEYBOARD_STATUS = "keyboard_status"
KEYBOARD_INSTALL = "keyboard_install"
# Sent once the layouts served changed (installed): names() is new.
SIGNAL_KEYBOARD = "esphome_media_relay_keyboard"


class KeyboardError(Exception):
    """The layouts could not be installed (the reason, for the user)."""




def convert(archive: bytes, keysyms_header: str) -> tuple[dict[str, bytes], list[tuple[str, str]]]:
    """(name -> .kbl, (name, description) of each) of every layout in an xkeyboard-config archive,
    the variants complete (their file's default variant with their own keys over it)."""
    texts, evdev = _read_archive(archive)
    keysyms = load_keysyms(keysyms_header)
    keycodes = load_keycodes(evdev)
    symbols = Symbols(texts, keysyms)
    files: dict[str, bytes] = {}
    index: list[tuple[str, str]] = []
    for file in sorted(name for name in texts if "/" not in name):
        if file in SKIP_FILES or file.endswith("_vndr"):
            continue
        variants = symbols.variants(file)
        default = symbols.defaults.get(file)
        if default is None:
            continue
        layouts: dict[str, tuple[str, dict[int, tuple[str, ...]]]] = {}
        for variant in variants:
            description, keys = symbols.resolve(file, variant)
            mapped = by_usage(keys, keycodes)
            if len(mapped) >= 30:
                layouts[variant] = (description, mapped)
        if default not in layouts:
            continue
        base = layouts[default][1]
        for variant, (description, mapped) in layouts.items():
            name = file if variant == default else f"{file}({variant})"
            full = dict(base)
            full.update(mapped)
            files[name] = kbl(full)
            index.append((name, description))
    if not files:
        raise KeyboardError("no keyboard layout in that archive")
    return files, index


def _unpacked(archive: bytes) -> bytes:
    """The tar file in the archive, up to UNPACKED_MAX_BYTES."""
    for opener in (lzma.open, gzip.open, bz2.open):
        try:
            with opener(io.BytesIO(archive)) as file:
                data = file.read(UNPACKED_MAX_BYTES + 1)
        except (OSError, EOFError, lzma.LZMAError, zlib.error):
            continue
        if len(data) > UNPACKED_MAX_BYTES:
            raise KeyboardError(f"the archive is larger than {UNPACKED_MAX_BYTES >> 20} MB unpacked")
        return data
    return archive


def _read_archive(archive: bytes) -> tuple[dict[str, str], str]:
    """The symbols files (by their path under symbols/) and keycodes/evdev of an xkeyboard-config
    source archive (.tar.xz, .tar.gz, ...)."""
    try:
        with tarfile.open(fileobj=io.BytesIO(_unpacked(archive)), mode="r:") as tar:
            members = [m for m in tar.getmembers() if m.isfile()]
            evdev = next((m for m in members if m.name.endswith("keycodes/evdev")), None)
            if evdev is None:
                raise KeyboardError("not an xkeyboard-config archive (no keycodes/evdev)")
            root = evdev.name[: -len("keycodes/evdev")]
            texts: dict[str, str] = {}
            for member in members:
                if not member.name.startswith(root + "symbols/"):
                    continue
                data = tar.extractfile(member)
                if data is not None:
                    texts[member.name[len(root) + len("symbols/") :]] = data.read().decode("utf-8", "replace")
            data = tar.extractfile(evdev)
            return texts, data.read().decode("utf-8", "replace") if data is not None else ""
    except (tarfile.TarError, EOFError, OSError) as err:
        raise KeyboardError(f"not an archive that can be read: {err}") from err


@dataclass
class Installed:
    xkb_url: str
    keysyms_url: str
    count: int
    at: str


class KeyboardLayouts:
    """The layouts served to the panels, and their installation from the sources."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.directory_installed = Path(hass.config.path("esphome_media_relay", "keyboard"))
        self._lock = asyncio.Lock()
        self.installed: Installed | None = None
        self.installing = False
        self.error = ""
        self.names: list[str] = []  # the layouts served, as index.tsv lists them

    async def async_load(self) -> None:
        self.installed = await self.hass.async_add_executor_job(self._read_installed)
        self.names = await self.hass.async_add_executor_job(self._read_names)

    def _read_names(self) -> list[str]:
        try:
            text = (self.directory() / "index.tsv").read_text(encoding="utf-8")
        except OSError:
            return []
        return [line.split("\t", 1)[0] for line in text.splitlines() if line.split("\t", 1)[0]]

    def _read_installed(self) -> Installed | None:
        try:
            data = json.loads((self.directory_installed / INSTALLED).read_text(encoding="utf-8"))
            return Installed(str(data["xkb_url"]), str(data["keysyms_url"]), int(data["count"]), str(data["at"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def directory(self) -> Path:
        """Where the layouts are served from: the installed ones, else those that came with this."""
        return self.directory_installed if self.installed is not None else BUNDLED_DIR

    def status(self) -> str:
        if self.installing:
            return "Installing..."
        if self.installed is not None:
            source = self.installed.xkb_url.rsplit("/", 1)[-1]
            text = f"{self.installed.count} layouts installed {self.installed.at} from {source}"
        else:
            text = "The layouts that came with ESPHome Media Relay"
        return f"{text}; the last installation failed: {self.error}" if self.error else text

    async def async_install(self, xkb_url: str, keysyms_url: str) -> int:
        """Download, make and put in place the layouts; their count (KeyboardError if not)."""
        xkb_url, keysyms_url = xkb_url.strip(), keysyms_url.strip()
        async with self._lock:
            self.installing = True
            try:
                archive = await self._download(xkb_url)
                header = (await self._download(keysyms_url)).decode("utf-8", "replace")
                files, index = await self.hass.async_add_executor_job(convert, archive, header)
                installed = Installed(xkb_url, keysyms_url, len(files), datetime.now().strftime("%Y-%m-%d"))
                await self.hass.async_add_executor_job(self._write, files, index, installed)
            except KeyboardError as err:
                self.error = str(err)
                raise
            finally:
                self.installing = False
            self.installed = installed
            self.error = ""
            self.names = await self.hass.async_add_executor_job(self._read_names)
            async_dispatcher_send(self.hass, SIGNAL_KEYBOARD)
            _LOGGER.info("%d keyboard layouts installed from %s", len(files), xkb_url)
            return len(files)

    async def _download(self, url: str) -> bytes:
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=DOWNLOAD_TIMEOUT_S)) as response:
                if response.status != 200:
                    raise KeyboardError(f"{url}: HTTP {response.status}")
                data = await read_up_to(response.content, DOWNLOAD_MAX_BYTES + 1)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise KeyboardError(f"{url}: {err}") from err
        if len(data) > DOWNLOAD_MAX_BYTES:
            raise KeyboardError(f"{url}: larger than {DOWNLOAD_MAX_BYTES >> 20} MB")
        return data

    def _write(self, files: dict[str, bytes], index: list[tuple[str, str]], installed: Installed) -> None:
        """Into a new directory first, which then takes the old one's place."""
        target = self.directory_installed
        fresh = target.with_name(target.name + ".new")
        shutil.rmtree(fresh, ignore_errors=True)
        fresh.mkdir(parents=True)
        for name, data in files.items():
            (fresh / f"{name}.kbl").write_bytes(data)
        lines = [
            f"{name}\t{description}"
            for name, description in sorted(index, key=lambda e: (not e[1], e[1].casefold(), e[0]))
        ]
        (fresh / "index.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (fresh / INSTALLED).write_text(json.dumps(installed.__dict__), encoding="utf-8")
        old = target.with_name(target.name + ".old")
        shutil.rmtree(old, ignore_errors=True)
        if target.exists():
            target.rename(old)
        fresh.rename(target)
        shutil.rmtree(old, ignore_errors=True)


# --- the tables: as ESPHome's script/generate_hid_layouts.py and hid/layouts make them ---

# drivers/hid/hid-input.c, hid_keyboard[]: HID keyboard usage -> evdev key code (0: none).
HID_KEYBOARD = [
    0, 0, 0, 0, 30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38,
    50, 49, 24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44, 2, 3,
    4, 5, 6, 7, 8, 9, 10, 11, 28, 1, 14, 15, 57, 12, 13, 26,
    27, 43, 43, 39, 40, 41, 51, 52, 53, 58, 59, 60, 61, 62, 63, 64,
    65, 66, 67, 68, 87, 88, 99, 70, 119, 110, 102, 104, 111, 107, 109, 106,
    105, 108, 103, 69, 98, 55, 74, 78, 96, 79, 80, 81, 75, 76, 77, 71,
    72, 73, 82, 83, 86, 127, 116, 117, 183, 184, 185, 186, 187, 188, 189, 190,
    191, 192, 193, 194, 134, 138, 130, 132, 128, 129, 131, 137, 133, 135, 136, 113,
    115, 114, 0, 0, 0, 121, 0, 89, 93, 124, 92, 94, 95, 0, 0, 0,
]  # fmt: skip

# The usages a layout decides: letters, digits, punctuation and the ISO and JIS extra keys.
# Enter, Tab, Space and the keypad do not change.
USAGES = [*range(0x04, 0x28), *range(0x2D, 0x39), 0x64, 0x87, 0x89]

# Not keyboard layouts: option fragments, vendor keys and the shared parts others include.
SKIP_FILES = {
    "altwin", "capslock", "caps", "compose", "ctrl", "empty", "eurosign", "fkeys",
    "group", "grp", "hyper", "inet", "keypad", "kpdl", "level2", "level3", "level5",
    "lv2", "lv3", "lv5", "meta", "nbsp", "parens", "pc", "rupeesign", "scrolllock",
    "shift", "srvr_ctrl", "srvrkeys", "terminate", "typo", "grab", "trans", "brai",
    "meson.build", "apl", "bqn", "latin", "olpc",
}  # fmt: skip

LEVELS = 4

# What a dead key puts on the key after it (as hid/layouts' DEAD_KEYS).
DEAD_KEYS = {
    'dead_grave': 'COMBINING GRAVE ACCENT',
    'dead_acute': 'COMBINING ACUTE ACCENT',
    'dead_circumflex': 'COMBINING CIRCUMFLEX ACCENT',
    'dead_tilde': 'COMBINING TILDE',
    'dead_perispomeni': 'COMBINING TILDE',
    'dead_macron': 'COMBINING MACRON',
    'dead_breve': 'COMBINING BREVE',
    'dead_abovedot': 'COMBINING DOT ABOVE',
    'dead_diaeresis': 'COMBINING DIAERESIS',
    'dead_abovering': 'COMBINING RING ABOVE',
    'dead_doubleacute': 'COMBINING DOUBLE ACUTE ACCENT',
    'dead_caron': 'COMBINING CARON',
    'dead_cedilla': 'COMBINING CEDILLA',
    'dead_ogonek': 'COMBINING OGONEK',
    'dead_iota': 'COMBINING GREEK YPOGEGRAMMENI',
    'dead_belowdot': 'COMBINING DOT BELOW',
    'dead_hook': 'COMBINING HOOK ABOVE',
    'dead_horn': 'COMBINING HORN',
    'dead_stroke': 'COMBINING SHORT STROKE OVERLAY',
    'dead_abovecomma': 'COMBINING COMMA ABOVE',
    'dead_psili': 'COMBINING COMMA ABOVE',
    'dead_abovereversedcomma': 'COMBINING REVERSED COMMA ABOVE',
    'dead_dasia': 'COMBINING REVERSED COMMA ABOVE',
    'dead_doublegrave': 'COMBINING DOUBLE GRAVE ACCENT',
    'dead_belowring': 'COMBINING RING BELOW',
    'dead_belowmacron': 'COMBINING MACRON BELOW',
    'dead_belowcircumflex': 'COMBINING CIRCUMFLEX ACCENT BELOW',
    'dead_belowtilde': 'COMBINING TILDE BELOW',
    'dead_belowbreve': 'COMBINING BREVE BELOW',
    'dead_belowdiaeresis': 'COMBINING DIAERESIS BELOW',
    'dead_invertedbreve': 'COMBINING INVERTED BREVE',
    'dead_belowcomma': 'COMBINING COMMA BELOW',
    'dead_lowline': 'COMBINING LOW LINE',
    'dead_aboveverticalline': 'COMBINING VERTICAL LINE ABOVE',
    'dead_belowverticalline': 'COMBINING VERTICAL LINE BELOW',
    'dead_longsolidusoverlay': 'COMBINING LONG SOLIDUS OVERLAY',
}

# The character a dead key types on its own (followed by space, or pressed twice), where there is a
# spacing form of it (as hid/layouts' SPACING).
SPACING = {
    'COMBINING GRAVE ACCENT': '`',
    'COMBINING ACUTE ACCENT': '´',
    'COMBINING CIRCUMFLEX ACCENT': '^',
    'COMBINING TILDE': '~',
    'COMBINING MACRON': '¯',
    'COMBINING BREVE': '˘',
    'COMBINING DOT ABOVE': '˙',
    'COMBINING DIAERESIS': '¨',
    'COMBINING RING ABOVE': '˚',
    'COMBINING DOUBLE ACUTE ACCENT': '˝',
    'COMBINING CARON': 'ˇ',
    'COMBINING CEDILLA': '¸',
    'COMBINING OGONEK': '˛',
}



def load_keysyms(header: str) -> dict[str, str | None]:
    """Keysym name -> the character it types, or None."""
    pattern = re.compile(
        r"#define XKB_KEY_(\w+)\s+0x([0-9a-fA-F]+)\s*(?:/\*\s*U\+([0-9A-Fa-f]+))?"
    )
    values: dict[str, int] = {}
    chars: dict[int, str] = {}
    for line in header.splitlines():
        if not (m := pattern.match(line)):
            continue
        value = int(m.group(2), 16)
        values.setdefault(m.group(1), value)
        if m.group(3) is not None:
            chars.setdefault(value, chr(int(m.group(3), 16)))
    out: dict[str, str | None] = {}
    for name, value in values.items():
        if value in chars:
            out[name] = chars[value]
        elif 0x20 <= value <= 0x7E or 0xA0 <= value <= 0xFF:
            # Latin-1 keysyms are their own code points.
            out[name] = chr(value)
        elif 0x01000100 <= value <= 0x0110FFFF:
            out[name] = chr(value - 0x01000000)
        else:
            # Deprecated aliases carry no comment; their value names the character.
            out[name] = None
    return out


def load_keycodes(text: str) -> dict[int, list[str]]:
    """evdev code -> XKB key names (aliases included)."""
    names: dict[str, int] = {}
    for m in re.finditer(r"<(\w+)>\s*=\s*(\d+)\s*;", text):
        names.setdefault(m.group(1), int(m.group(2)))
    for m in re.finditer(r"alias\s*<(\w+)>\s*=\s*<(\w+)>\s*;", text):
        if m.group(2) in names:
            names.setdefault(m.group(1), names[m.group(2)])
    by_code: dict[int, list[str]] = {}
    for name, code in names.items():
        by_code.setdefault(code - 8, []).append(name)
    return by_code


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


class Symbols:
    def __init__(self, texts: dict[str, str], keysyms: dict[str, str | None]) -> None:
        self.texts = texts
        self.keysyms = keysyms
        self.files: dict[str, dict[str, tuple[str, str]]] = {}
        self.defaults: dict[str, str] = {}
        self.cache: dict[tuple[str, str], tuple[str, dict[str, list[str]]]] = {}

    def variants(self, file: str) -> dict[str, tuple[str, str]]:
        """variant -> (body, flags) of one symbols file."""
        if file not in self.files:
            text = strip_comments(self.texts[file])
            found: dict[str, tuple[str, str]] = {}
            pattern = re.compile(
                r"((?:\w+\s+)*)xkb_symbols\s+\"([^\"]+)\"\s*\{", re.DOTALL
            )
            pos = 0
            while m := pattern.search(text, pos):
                depth, i = 1, m.end()
                while depth and i < len(text):
                    depth += {"{": 1, "}": -1}.get(text[i], 0)
                    i += 1
                found[m.group(2)] = (text[m.end() : i - 1], m.group(1))
                if "default" in m.group(1).split() and file not in self.defaults:
                    self.defaults[file] = m.group(2)
                pos = i
            if found and file not in self.defaults:
                self.defaults[file] = next(iter(found))
            self.files[file] = found
        return self.files[file]

    def symbol(self, name: str) -> str | None:
        name = name.strip()
        if name in DEAD_KEYS:
            return name
        if re.fullmatch(r"U[0-9A-Fa-f]{4,6}", name):
            return chr(int(name[1:], 16))
        if re.fullmatch(r"0x[0-9A-Fa-f]+", name):
            value = int(name, 16)
            if 0x01000100 <= value <= 0x0110FFFF:
                return chr(value - 0x01000000)
            return None
        if re.fullmatch(r"\d", name):
            return name
        return self.keysyms.get(name)

    def resolve(
        self, file: str, variant: str | None
    ) -> tuple[str, dict[str, list[str]]]:
        """(description, key name -> characters per level) of file(variant)."""
        variants = self.variants(file)
        variant = variant or self.defaults.get(file)
        if variant not in variants:
            return "", {}
        if (file, variant) in self.cache:
            return self.cache[(file, variant)]
        self.cache[(file, variant)] = ("", {})  # cut include loops
        body, _ = variants[variant]
        keys: dict[str, list[str]] = {}
        description = ""
        statement = re.compile(
            r"(include|augment|override|replace)\s+\"([^\"]+)\""
            r"|name\s*\[\s*group1\s*\]\s*=\s*\"([^\"]*)\""
            r"|(?:(?:replace|override|augment)\s+)?key\s*<(\w+)>\s*\{([^}]*)\}",
            re.IGNORECASE,
        )
        for m in statement.finditer(body):
            if m.group(1):
                for part in re.split(r"[+|]", m.group(2)):
                    if not (
                        pm := re.fullmatch(
                            r"\s*([\w-]+)(?:\(([^)]*)\))?(?::\d)?\s*", part
                        )
                    ):
                        continue
                    if pm.group(1) not in self.texts:
                        continue
                    sub_desc, sub_keys = self.resolve(pm.group(1), pm.group(2))
                    for name, levels in sub_keys.items():
                        if m.group(1).lower() == "augment" and name in keys:
                            continue
                        keys[name] = list(levels)
                    description = description or sub_desc
            elif m.group(3) is not None:
                description = m.group(3)
            elif m.group(4):
                group = re.search(
                    r"(?:symbols\s*\[\s*group1\s*\]\s*=\s*)?\[([^\]]*)\]",
                    m.group(5),
                    re.IGNORECASE,
                )
                if group is None:
                    continue
                levels = [self.symbol(s) for s in group.group(1).split(",")][:LEVELS]
                current = keys.get(m.group(4), [""] * LEVELS)
                for i, value in enumerate(levels):
                    current[i] = value or ""
                for i in range(len(levels), LEVELS):
                    current[i] = ""
                keys[m.group(4)] = current
        result = (description, keys)
        self.cache[(file, variant)] = result
        return result


def by_usage(
    keys: dict[str, list[str]], keycodes: dict[int, list[str]]
) -> dict[int, tuple[str, ...]]:
    out: dict[int, tuple[str, ...]] = {}
    for usage in USAGES:
        code = HID_KEYBOARD[usage] if usage < len(HID_KEYBOARD) else 0
        for name in keycodes.get(code, []):
            if name in keys and any(keys[name]):
                out[usage] = tuple(keys[name])
                break
    return out


def combining(symbol: str) -> str | None:
    """The combining character of a dead key, or None if the symbol is not one."""
    name = DEAD_KEYS.get(symbol)
    return unicodedata.lookup(name) if name is not None else None


def compose_table(keys: dict[int, tuple[str, ...]]) -> list[tuple[str, str, str]]:
    """(combining, base, result) for every dead key of the layout with every character it
    types, and space; only pairs that make one precomposed character, or a spacing form."""
    dead = {
        c for levels in keys.values() for s in levels if (c := combining(s)) is not None
    }
    bases = {
        s
        for levels in keys.values()
        for s in levels
        if len(s) == 1 and combining(s) is None
    }
    out = []
    for mark in sorted(dead):
        spacing = SPACING.get(unicodedata.name(mark))
        if spacing is not None:
            out.append((mark, " ", spacing))
            out.append((mark, mark, spacing))
        for base in sorted(bases):
            composed = unicodedata.normalize("NFC", base + mark)
            if len(composed) == 1 and composed != base:
                out.append((mark, base, composed))
    return out


def table(
    keys: dict[int, tuple[str, ...]],
) -> tuple[list[tuple[int, int, bool, tuple[int, ...]]], list[tuple[int, int, int]]]:
    """The keys (usage, dead key bit per level, alphabetic, character per level) and the
    compositions (mark, base, result) of a layout, as hid_input.h's KeyboardLayout holds them."""
    rows = []
    for usage, levels in sorted(keys.items()):
        chars, dead = [], 0
        for level, symbol in enumerate(levels[:LEVELS]):
            mark = combining(symbol)
            if mark is not None:
                dead |= 1 << level
                chars.append(ord(mark))
            else:
                chars.append(ord(symbol) if len(symbol) == 1 else 0)
        chars += [0] * (LEVELS - len(chars))
        lower, upper = levels[0], levels[1] if len(levels) > 1 else ""
        alphabetic = (
            len(lower) == 1
            and lower.isalpha()
            and lower != upper
            and lower.upper() == upper
        )
        rows.append((usage, dead, alphabetic, tuple(chars)))
    compose = [
        (ord(mark), ord(base), ord(result))
        for mark, base, result in compose_table(keys)
    ]
    return rows, compose


# A layout as a file (hid::parse_layout()): "KBL1", key count and composition count (uint16),
# then the keys as LayoutKey and the compositions as LayoutCompose, little-endian.
KBL_MAGIC = b"KBL1"


def kbl(keys: dict[int, tuple[str, ...]]) -> bytes:
    rows, compose = table(keys)
    out = bytearray(KBL_MAGIC + struct.pack("<HH", len(rows), len(compose)))
    for usage, dead, alphabetic, chars in rows:
        out += struct.pack("<BBBx4I", usage, dead, int(alphabetic), *chars)
    for entry in compose:
        out += struct.pack("<3I", *entry)
    return bytes(out)
