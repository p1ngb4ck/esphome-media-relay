"""The panel's keys ('K': HID page and usage, modifiers, what its keyboard layout puts on the key)
as X keysyms for VNC. A key the layout puts a character on is that character's keysym (a dead
key's the dead_ keysym of its mark); the others keycodemapdb's keymaps.csv ("USB Keycodes" to "X11
keysym", unshifted / shifted), a US layout; keysyms as in X11's keysymdef.h and XF86keysym.h
(libvncserver's rfb/keysym.h, TigerVNC's XF86keysym.h), the dead_ ones xkbcommon-keysyms.h."""

from __future__ import annotations

HID_KEYBOARD = 0x07
HID_CONSUMER = 0x0C
MOD_SHIFT = 1

# Usage: (keysym, keysym with shift).
KEYBOARD: dict[int, tuple[int, int]] = {
    **{0x04 + i: (0x61 + i, 0x41 + i) for i in range(26)},  # a..z
    **{0x1E + i: (ord(d), ord(s)) for i, (d, s) in enumerate(zip("1234567890", "!@#$%^&*()", strict=True))},
    0x28: (0xFF0D, 0xFF0D),  # Return
    0x29: (0xFF1B, 0xFF1B),  # Escape
    0x2A: (0xFF08, 0xFF08),  # BackSpace
    0x2B: (0xFF09, 0xFF09),  # Tab
    0x2C: (0x0020, 0x0020),  # space
    0x2D: (ord("-"), ord("_")),
    0x2E: (ord("="), ord("+")),
    0x2F: (ord("["), ord("{")),
    0x30: (ord("]"), ord("}")),
    0x31: (ord("\\"), ord("|")),
    0x32: (ord("\\"), ord("|")),  # non-US # (keymaps.csv)
    0x33: (ord(";"), ord(":")),
    0x34: (ord("'"), ord('"')),
    0x35: (ord("`"), ord("~")),
    0x36: (ord(","), ord("<")),
    0x37: (ord("."), ord(">")),
    0x38: (ord("/"), ord("?")),
    0x39: (0xFFE5, 0xFFE5),  # Caps_Lock
    **{0x3A + i: (0xFFBE + i, 0xFFBE + i) for i in range(12)},  # F1..F12
    0x46: (0xFF61, 0xFF61),  # Print
    0x47: (0xFF14, 0xFF14),  # Scroll_Lock
    0x48: (0xFF13, 0xFF13),  # Pause
    0x49: (0xFF63, 0xFF63),  # Insert
    0x4A: (0xFF50, 0xFF50),  # Home
    0x4B: (0xFF55, 0xFF55),  # Page_Up
    0x4C: (0xFFFF, 0xFFFF),  # Delete
    0x4D: (0xFF57, 0xFF57),  # End
    0x4E: (0xFF56, 0xFF56),  # Page_Down
    0x4F: (0xFF53, 0xFF53),  # Right
    0x50: (0xFF51, 0xFF51),  # Left
    0x51: (0xFF54, 0xFF54),  # Down
    0x52: (0xFF52, 0xFF52),  # Up
    0x53: (0xFF7F, 0xFF7F),  # Num_Lock
    0x54: (0xFFAF, 0xFFAF),  # KP_Divide
    0x55: (0xFFAA, 0xFFAA),  # KP_Multiply
    0x56: (0xFFAD, 0xFFAD),  # KP_Subtract
    0x57: (0xFFAB, 0xFFAB),  # KP_Add
    0x58: (0xFF8D, 0xFF8D),  # KP_Enter
    **{0x59 + i: (0xFFB1 + i, 0xFFB1 + i) for i in range(9)},  # KP_1..KP_9
    0x62: (0xFFB0, 0xFFB0),  # KP_0
    0x63: (0xFFAE, 0xFFAE),  # KP_Decimal
    0x64: (ord("<"), ord(">")),  # the 102nd key
    0x65: (0xFF67, 0xFF67),  # Menu
    0x67: (0xFFBD, 0xFFBD),  # KP_Equal
    **{0x68 + i: (0xFFCA + i, 0xFFCA + i) for i in range(12)},  # F13..F24
    0x75: (0xFF6A, 0xFF6A),  # Help
    0xE0: (0xFFE3, 0xFFE3),  # Control_L
    0xE1: (0xFFE1, 0xFFE1),  # Shift_L
    0xE2: (0xFFE9, 0xFFE9),  # Alt_L
    0xE3: (0xFFEB, 0xFFEB),  # Super_L
    0xE4: (0xFFE4, 0xFFE4),  # Control_R
    0xE5: (0xFFE2, 0xFFE2),  # Shift_R
    0xE6: (0xFFEA, 0xFFEA),  # Alt_R
    0xE7: (0xFFEC, 0xFFEC),  # Super_R
}

LAYOUT_DEAD = 0x80000000  # 'K' codepoint: a dead key, the combining mark it puts on the next
KEY_RIGHT_ALT = 0xE6
ISO_LEVEL3_SHIFT = 0xFE03

# A dead key's combining mark: its keysym (the marks hid/layouts' DEAD_KEYS gives them).
DEAD: dict[int, int] = {
    0x0300: 0xFE50,  # dead_grave
    0x0301: 0xFE51,  # dead_acute
    0x0302: 0xFE52,  # dead_circumflex
    0x0303: 0xFE53,  # dead_tilde
    0x0304: 0xFE54,  # dead_macron
    0x0306: 0xFE55,  # dead_breve
    0x0307: 0xFE56,  # dead_abovedot
    0x0308: 0xFE57,  # dead_diaeresis
    0x030A: 0xFE58,  # dead_abovering
    0x030B: 0xFE59,  # dead_doubleacute
    0x030C: 0xFE5A,  # dead_caron
    0x0327: 0xFE5B,  # dead_cedilla
    0x0328: 0xFE5C,  # dead_ogonek
    0x0345: 0xFE5D,  # dead_iota
    0x0323: 0xFE60,  # dead_belowdot
    0x0309: 0xFE61,  # dead_hook
    0x031B: 0xFE62,  # dead_horn
    0x0335: 0xFE63,  # dead_stroke
    0x0313: 0xFE64,  # dead_abovecomma
    0x0314: 0xFE65,  # dead_abovereversedcomma
    0x030F: 0xFE66,  # dead_doublegrave
    0x0325: 0xFE67,  # dead_belowring
    0x0331: 0xFE68,  # dead_belowmacron
    0x032D: 0xFE69,  # dead_belowcircumflex
    0x0330: 0xFE6A,  # dead_belowtilde
    0x032E: 0xFE6B,  # dead_belowbreve
    0x0324: 0xFE6C,  # dead_belowdiaeresis
    0x0311: 0xFE6D,  # dead_invertedbreve
    0x0326: 0xFE6E,  # dead_belowcomma
    0x0332: 0xFE90,  # dead_lowline
    0x030D: 0xFE91,  # dead_aboveverticalline
    0x0329: 0xFE92,  # dead_belowverticalline
    0x0338: 0xFE93,  # dead_longsolidusoverlay
}


def char_keysym(code: int) -> int | None:
    """The keysym of a character: Latin-1 as it is, the rest Unicode keysyms (keysymdef.h)."""
    if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF:
        return code
    if 0x100 <= code <= 0x10FFFF:
        return 0x01000000 | code
    return None


# Consumer usages, those the SPICE client passes on too.
CONSUMER: dict[int, int] = {
    0x0030: 0x1008FF2A,  # PowerOff
    0x0032: 0x1008FF2F,  # Sleep
    0x0040: 0xFF67,  # Menu
    0x00B5: 0x1008FF17,  # AudioNext
    0x00B6: 0x1008FF16,  # AudioPrev
    0x00B7: 0x1008FF15,  # AudioStop
    0x00CD: 0x1008FF14,  # AudioPlay
    0x00E2: 0x1008FF12,  # AudioMute
    0x00E9: 0x1008FF13,  # AudioRaiseVolume
    0x00EA: 0x1008FF11,  # AudioLowerVolume
    0x018A: 0x1008FF19,  # Mail
    0x0192: 0x1008FF1D,  # Calculator
    0x0194: 0x1008FF33,  # MyComputer
    0x0221: 0x1008FF1B,  # Search
    0x0223: 0x1008FF18,  # HomePage
    0x0224: 0x1008FF26,  # Back
    0x0225: 0x1008FF27,  # Forward
    0x0226: 0x1008FF28,  # Stop
    0x0227: 0x1008FF29,  # Refresh
    0x022A: 0x1008FF30,  # Favorites
}


def keysym(page: int, usage: int, mods: int, codepoint: int = 0, level3: bool = False) -> int | None:
    """The keysym of a key the SPICE client would pass on too, None for the others."""
    if page == HID_KEYBOARD:
        if usage == KEY_RIGHT_ALT and level3:
            return ISO_LEVEL3_SHIFT
        if codepoint & LAYOUT_DEAD:
            if (sym := DEAD.get(codepoint & ~LAYOUT_DEAD)) is not None:
                return sym
        elif codepoint and (sym := char_keysym(codepoint)) is not None:
            return sym
    if page == HID_KEYBOARD and usage in KEYBOARD:
        return KEYBOARD[usage][1 if mods & MOD_SHIFT else 0]
    if page == HID_CONSUMER:
        return CONSUMER.get(usage)
    return None
