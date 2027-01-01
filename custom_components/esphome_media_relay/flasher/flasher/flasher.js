import { ESPLoader, Transport, UsbJtagSerialReset } from "./esptool-js/bundle.js?v=0.7.1";
import { BUILDS_REPO, BUILDS_LIST, BUILD_INFO, FIRMWARE, FACTORY, TABLE, APP_MAGIC, MANIFEST, PACKAGES, TREE, HEADER_BYTES, buildInfo, listingOf, sha256Hex, effectiveRanges, buildsFor, rangeText, PACKAGE_GROUPS, hardwareNeeds, audioRules, updateFileOf } from "./builds.js?v=20261231";

const DATA = "data/";
const CONFIG = "config.json";
const PICTURES = "boards/";
const REPO_NAME_MAX = 23;
const REPO_URL_MAX = 127;
const ESPRESSIF_USB_VID = 0x303a;
const USB_SERIAL_JTAG_PID = 0x1001;
const PORT_LOST = Symbol("port lost");
const UART_BRIDGES = {
  0x1a86: ["WCH", { 0x7523: "CH340", 0x55d3: "CH343", 0x55d4: "CH9102" }],
  0x10c4: ["Silicon Labs", { 0xea60: "CP210x" }],
  0x0403: ["FTDI", {}],
};
const P4_CHIP_ID = 0x12;
const HEADER = [0x49, 0x4d, 0x50, 0x52, 0x4f, 0x56];
const FRAME_MAX = 255;
const COMMAND_BEGIN = 0x93, COMMAND_ARGS = 0x94, COMMAND_RUN = 0x95, COMMAND_READ = 0x96;
const COMMAND_PIECE = 100;
const FRAME_MS = 4000, ANSWER_MS = 35000, CORE_READY_MS = 120000, BUNDLE_MS = 60000, INSTALL_MS = 600000, BOOT_MS = 240000;
const ABSENT = ["unknown command", "no commands"];
const improvErrors = () => ({
  1: new Failed("invalid request"), 2: new Failed("unknown request"), 3: new Failed("unable to connect"), 4: new Failed("not authorized"), 255: new Failed("unknown error"),
});
const NO_ANSWER = "no answer from the device";
const BOOTLOADER = 0x2000;
const SERIAL_BAUD = 115200;
const SERIAL_BUFFER = 65536;
const FLASH_BAUD = 460800;
const PARTITION_TABLE = 0x8000;
const RAMDISK_BLOCK = 4096;
const BUNDLE_NAME = 40;
const CORE_NONE = "none";
const FLASHER = "flasher";
const FLASH_TILE = "flash_tile";
const FLASH_BUS = "flash_bus";
const DOWNLOAD_FOLDER = "download_folder";
const NETWORK = "network";
const ROTATIONS = ["0", "90", "180", "270"];
const BOOT_UP = "setup() finished successfully";
const C6_PROGRESS = /Coprocessor update (\d+) %/;
const BOOT_FAIL = /Guru Meditation|abort\(\) was called|crashed while starting|rst:0x|ESP-ROM:/;
const BOARD_I2C = { i2c_bus_a: "i2c_a_", i2c_bus_b: "i2c_b_" };
const BOARD_UARTS = { uart_a: "uart_a_", uart_b: "uart_b_" };
const LOG_UARTS = { UART0: 0, UART1: 1, USB_SERIAL_JTAG: 16 };
const USB_FS_PINS = { "24_25": 0, "26_27": 1, NONE: 2 };
const USB_FS_PINS_BUILD = "24_25";
const USB_FS_KEY = "usb_fs_pins";
const USB_FS_GPIOS = { "24_25": [24, 25], "26_27": [26, 27], NONE: [] };
const USB_FULL_SPEED_ONLY = ".full_speed_only";
const USB_HOST = "usb_host";
const GAMEPAD_UI_PREFIX = "gamepad_";
const EXPANDER_PREFIX = "ioexp_";
const EXPANDER_PIN = /^(ioexp_\w+):(\d+)$/;
const EXPANDER_LEVELS = "io_expander.0.levels";
const ANY_PIN_MARK = "*";
const NVS_ERASE_RPC = 0x8e;
const UPDATE_COMMAND = "firmware_update_file";
const NVS_PAGE = 4096;
const NVS_ENTRIES = 126;
const NVS_U8 = 0x01;
const NVS_I8 = 0x11;
const NVS_U32 = 0x04;
const FREQ = /^([0-9.]+)\s*(hz|khz|mhz|ghz|bps|kbps|mbps|gbps)$/i;
const FREQ_SCALE = { hz: 1, khz: 1e3, mhz: 1e6, ghz: 1e9, bps: 1, kbps: 1e3, mbps: 1e6, gbps: 1e9 };
const STORAGE = "storage";
const STORAGES = [
  { pkg: "sd_storage", title: "SD card", option: "sd_storage.0.mount_path", mount: "/sdcard" },
  { pkg: "usb_storage", title: "USB storage", mount: "/usb" },
];
const PATH_OPTION = /(^|[._])(dir|directory|folder|file|path)$/;
const FEATURES_PATH = ".sel";
const SD_STORAGE = "sd_storage";
const CSI_CAMERA = "csi_camera";
const DISPLAY_DSI = "display_dsi";
const TOUCH_MODEL_PACKAGE = "touch_";
const HA_API = "ha_api";
const HA_KEY = "api.0.encryption.key";
const HA_KEY_COMMAND = "api_key";
const HA_KEY_MS = 20000;
const SD_MMC_KEY = "sd_clk_pin";
const SD_SPI_KEY = "sd_spi_bus";
const SD_SPI_CS = "sd_cs_pin";
const SD_SPI_MHZ = "sd_spi_mhz";
const USB_STORAGE = "usb_storage";
const GAMES = "emulator";
const CORE_FOLDER = "emu_cores";
const USB_WIFI = "usb_wifi";
const USB_ETHERNET = "usb_ethernet";
const USB_WIFI_CHIPS = [["RTL8188EU", "rtl8188eufw.bin"], ["RTL8188FU", "rtl8188fufw.bin"], ["RTL8192CU / RTL8191CU", "rtl8192cufw_TMSC.bin, _A.bin or _B.bin"],
  ["RTL8192EU / RTL8191EU", "rtl8192eu_nic.bin"], ["RTL8723BU", "rtl8723bu_nic.bin"]];
const USB_ETHERNET_CHIPS = ["CDC-ECM", "CDC-NCM", "RNDIS", "Realtek RTL8152 / RTL8153 / RTL8156", "ASIX AX88772 / AX88178 / AX88179", "Davicom DM9601", "CoreChip SR9700"];
const SLOT_TITLES = { i2c_bus_a: "I2C bus A", i2c_bus_b: "I2C bus B", uart_a: "UART A", uart_b: "UART B", log_uart: "Log UART" };
const SLOT_ORDER = ["i2c_buses", "spi_buses", "uart_ports", "log_uart"];
const SPI_SECTION = "spi_buses";
const I2C_SECTION = "i2c_buses";
const SPI_LINES = {
  1: [["clk", "CLK"], ["mosi", "MOSI"], ["miso", "MISO"]],
  2: [["clk", "CLK"], ["mosi", "D0"], ["miso", "D1"]],
  4: [["clk", "CLK"], ["mosi", "D0"], ["miso", "D1"], ["d2", "D2"], ["d3", "D3"]],
};
const spiLineTitles = () => ({ 1: t("1 (standard)"), 2: t("2 (dual)"), 4: t("4 (quad)") });
const FLASH_SLOT = "spi_a";
const FLASH_KEYS = ["cs", "mhz", "excl", "fmt", "pkg", "fs"];
const BOARD_I2C_FREQUENCY = "400kHz";
const FLASH_TITLE = "External SPI flash";
const FLASH_GROUP = "Drivers";
const EXPERT_GROUP = "Developer";
const EXPERT_STEPS = [3, 4];
const TICKED = "ticked";
const FLASH_MOUNT = "/flash";
const FLASH_PARTITION = "ext_packages";
const STORE_INTERNAL = "internal";
const storeTitles = () => ({
  internal: new Message("Internal package partition"),
  sd: new Message("Package disk on the board's SD card slot"),
  usb: new Message("Package disk on USB storage"),
  sdspi: new Message("Package disk on the SD card (SPI adapter)"),
  flash: new Message("Package disk on the external SPI flash (file system {mount})", { mount: FLASH_MOUNT }),
  partition: new Message("Package partition on external SPI flash"),
});
const DISK_FILE = "packages.disk";
const DISK_MB = "256";
const DISK_MB_MAX = 4095;
const FOLDER_MAX = 63;
const DISK_MS = 60000;
const DISK_TRIES = 60;
const DISK_RETRY = ["no storage"];
const DISK_FAILED = "package disk not created";
const DISK_STORES = [1, 2, 3];
const FORGET_RETRY = ["busy", "no answer"];
const FORGET_NONE = "is no package disk";
const STORE_DEFAULT_LINE = "Packages install to ";
const FIRMWARE_PATH = "firmware_path";
const WAY_USB = "usb";
const WAY_PANEL = "p4nos";
const WAY_ESPHOME = "esphome";
const WAY_STEPS = { [WAY_USB]: [0, 1, 2, 3, 4, 5], [WAY_PANEL]: [0, 5], [WAY_ESPHOME]: [0, 1, 2, 3, 4, 5] };
const PANEL_KEYS = ["board", "display", "language", "c6", "camera"];
const wayTitles = () => ({
  [WAY_USB]: new Message("Over USB"),
  [WAY_PANEL]: new Message("Update file for a panel with P4NOS"),
  [WAY_ESPHOME]: new Message("Update file for a device with official ESPHome"),
});
const stepTitles = () => [new Message("Board + display"), new Message("Hostname + security"), new Message("Network"), new Message("Packages"), new Message("Package store + folders"), fileWay() ? new Message("Create update file") : new Message("Check + flash")];
const stepLeads = () => [
  way === WAY_PANEL ? t("The board and the display of your panel.") : t("The board, and for a board without a display of its own, the display."),
  t("The panel's name, its fallback access point and the keys and passwords of its packages."),
  fileWay() ? t("The panel's network adapters. The device sets them up at its first start.") : t("The panel's network adapters, sent over the same USB cable after the first boot."),
  fileWay() ? t("Pick what the panel installs. Dependencies come by themselves.") : t("Pick what the panel installs after the flash. Dependencies come by themselves."),
  t("Where the panel installs its packages and where the packages you picked keep their files. Only storages your board and your chosen drivers give are offered."),
  fileWay() ? t("One question is left, then this page makes the file and saves it on this device.") : t("Plug a data cable into the board's UART port or the chip's own USB port, then Connect and flash."),
];
const stepInfo = () => fileWay() ? {} : ({
  5: [t("Which USB port"), [
    ["ok", t("The UART port: the one with the USB serial chip (CH340, CH343, CP2102, FTDI), often printed UART or COM.")],
    ["ok", t("Or the chip's own USB port (JTAG in its name in the port list): flash and install run there too. On a board without a USB serial chip it is the only one.")],
    ["tip", t("On the chip's own USB port the board leaves and comes back when it restarts after the flash: click Reconnect in the status line and choose the same port again. The install goes on.")],
    ["no", t("The whole flash is erased first: nothing that was on the panel stays.")],
    ["tip", t("Won't connect? Close other serial tools. Hold BOOT, tap RESET, release BOOT.")],
    ["tip", t("Keep this tab open until it is done.")],
  ]],
});
const ICONS = {
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  board: '<rect x="3" y="5" width="18" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M7 2v3M12 2v3M17 2v3M7 19v3M12 19v3M17 19v3"/>',
  display: '<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
  chip: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  ethernet: '<rect x="4" y="5" width="16" height="12" rx="1.5"/><path d="M8 17v3h8v-3M8 9v3M11 9v3M13 9v3M16 9v3"/>',
  apps: '<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>',
  flash: '<path d="M12 3v11"/><path d="M7.5 9.5L12 14l4.5-4.5"/><path d="M4 16v3a2 2 0 002 2h12a2 2 0 002-2v-3"/>',
  wifi: '<path d="M2.5 9a14 14 0 0119 0"/><path d="M5.5 12.5a9.5 9.5 0 0113 0"/><path d="M8.7 16a5 5 0 016.6 0"/><circle cx="12" cy="19.2" r="0.9"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>',
  folder: '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/>',
  language: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18"/>',
  usb: '<path d="M12 21V4M12 4l-2.5 3.5h5zM12 15l-5-3V9M12 17.5l5-3.5v-2.5"/><circle cx="7" cy="8" r="1.4"/><rect x="15.6" y="8.6" width="2.8" height="2.8"/><circle cx="12" cy="21" r="1.6"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M12 11v6M9.5 14.5L12 17l2.5-2.5"/>',
  refresh: '<path d="M20 11a8 8 0 00-14.5-4L3 9.5M3 4v5.5h5.5M4 13a8 8 0 0014.5 4l2.5-2.5M21 20v-5.5h-5.5"/>',
  swap: '<path d="M4 8h14l-3.5-3.5M20 16H6l3.5 3.5"/>',
};
const STEP_ICONS = ["board", "lock", "wifi", "apps", "folder", "flash"];
const LAST_STEP = STEP_ICONS.length - 1;
const PARTS = ["bootloader", "partition table", "firmware", "corepackage bundle"];
const C6_BAR = "C6 firmware";
const ERASE_BAR = "erase";
const LANGUAGE_BAR = "language";
const barTitles = (driver) => {
  const language = [LANGUAGE_BAR, t("Panel language")];
  const c6 = [C6_BAR, t("C6 firmware")];
  return [[ERASE_BAR, t("Flash: erase")], ["bootloader", t("Flash: bootloader")], ["partition table", t("Flash: partition table")], ["firmware", t("Flash: firmware")],
    ["corepackage bundle", t("Flash: corepackage bundle")], ["coreinstall", t("Coreinstaller")], ...(driver ? [c6, language] : [language, c6]),
    ["download", t("Package download")], ["restore", t("Package install")]];
};
const LANGUAGE = "language";
const LANGUAGE_COMMAND = "language_load";
const LANGUAGE_FOLDER = "languages/";
const LANGUAGE_PATH = /language/;
const LANGUAGE_DEFAULT = "lang";
const LANGUAGE_RETRY = "the storage of the language folder is not there";
const RAMDISK_FOLDER = "/ramdisk/";
const PAGE_LANGUAGES = "lang/";
const PAGE_LANGUAGE_KEY = "p4nos-language";
const KEY_LANGUAGE = "en";
const INSTALLED = /: (\S+) \S+ installed (?:on|as files in) \S+(?:.*\((\d+) of (\d+)\))?/;
const RESTORE_DONE = "Package restore finished";
const RESTORE_LEFT = "still in the saved list";
const RESTORE_TOTAL = /Package restore: (\d+) packages to install/;
const DOWNLOADING = /: (\S+): downloading, (\d+) KB(?: \((\d+) of (\d+)\))?/;
const LOADING_FIRST = /Loading (\d+) packages into PSRAM first/;
const LOADING_BROKEN = /: not loaded: |the rest is loaded one by one/;
const PACKAGE_STARTED = /\[package_manager:\d+\][^:]*: \S+ \S+ started$/;
const READ_AGAIN = ["BufferOverrunError", "FramingError", "BreakError", "ParityError"];
const RESTORE_MS = 900000;
const ZONE_KEYS = ["std", "dst", "s_sec", "s_day", "s_type", "s_mon", "s_week", "s_dow", "e_sec", "e_day", "e_type", "e_mon", "e_week", "e_dow"];
const ON_OFF = { 1: "1", on: "1", true: "1", 0: "0", off: "0", false: "0" };

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let index = null;
let presets = {};
let expert = false;
let packageSearch = "";
let packageGroup = null;
const driverSectionsOpen = new Set();
const DRIVER_SECTIONS = [
  ["Camera", (key) => key.startsWith("csi_")],
  ["USB", (key, devices) => key === USB_HOST || devices.has(key)],
  ["Gamepad UI", (key) => key.startsWith(GAMEPAD_UI_PREFIX)],
  ["Storage", (key) => key.startsWith("storage_") || key === FLASH_TITLE || key === SD_STORAGE],
  ["Lights and switches", (key) => key.startsWith("light_") || key === "gpio_switch" || key === "display_backlight"],
  ["Network", (key) => key === "spi_ethernet"],
  ["IO expanders", (key) => key.startsWith(EXPANDER_PREFIX)],
  ["Other", () => true],
];
const driverSectionTitles = () => ({
  Camera: t("Camera"), USB: "USB", "Gamepad UI": t("Gamepad UI"), Storage: t("Storage"), "Lights and switches": t("Lights and switches"), Network: t("Network"), "IO expanders": t("IO expanders"), Other: t("Other"),
});
const groupTitles = () => ({ Drivers: t("Drivers"), Services: t("Services"), Apps: t("Apps"), Sensors: t("Sensors"), Developer: t("Developer") });
const hardwareTitles = () => ({ display_dsi: t("display"), esp32_hosted: t("Wi-Fi coprocessor") });
let setupOpen = null;
let builds = {};
let sections = [];
let step = 0;
let way = null;
let wayFile = false;
let wayOpen = true;
let updateBuild = null;
let updateShown = null;
let alphaRead = false;
let alphaAccepted = null;
let c6Reached = false;
let source = { builds: BUILDS_REPO, packages: "", site: "../" };
let sourceAccepted = false;
let busy = false;
const busesOpen = {};
const busesAdded = new Set();
const groupsOpen = {};
const moreOpen = new Set();

let words = {};
let pageLanguage = KEY_LANGUAGE;
let pageLanguages = [{ code: KEY_LANGUAGE, name: "English" }];
function fill(text, values, show) {
  return text.replace(/\{(\w+)\}/g, (all, name) => (name in values ? show(values[name]) : all));
}
function english(value) {
  if (Array.isArray(value)) return value.map(english).join("");
  return value instanceof Error ? value.message : String(value);
}
function shown(value) {
  if (Array.isArray(value)) return value.map(shown).join("");
  return value instanceof Failed || value instanceof Message ? fill(words[value.text] || value.text, value.values, shown) : english(value);
}
function t(text, values = {}) {
  return fill(words[text] || text, values, shown);
}
function joined(list, by) {
  return list.flatMap((item, i) => (i ? [by, item] : [item]));
}
class Message {
  constructor(text, values = {}) {
    this.text = text;
    this.values = values;
  }
  toString() {
    return fill(this.text, this.values, english);
  }
}
class Failed extends Error {
  constructor(text, values = {}) {
    super(fill(text, values, english));
    this.text = text;
    this.values = values;
  }
}
class Skipped extends Failed {}
function noCommand(command, err) {
  return err instanceof Skipped && err.message.startsWith("no command") ? new Failed("the firmware has no command {command}", { command }) : err;
}
function fileWay() {
  return way === WAY_PANEL || way === WAY_ESPHOME;
}
// work reads the settings before its first await
function waySettings(work) {
  const all = sections;
  if (way === WAY_PANEL) sections = [[FLASHER, PANEL_KEYS.filter((key) => get(FLASHER, key) !== undefined).map((key) => [key, get(FLASHER, key)])]];
  try {
    return work();
  } finally {
    sections = all;
  }
}
function stored(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    localStorage.setItem(key, value);
  } catch {}
  return null;
}
function sourceAddress(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password && !url.search && !url.hash ? url.href.replace(/\/+$/, "") : "";
  } catch {
    return "";
  }
}
function sourceName(address) {
  const { host, pathname } = new URL(address);
  const parts = pathname.split("/").filter(Boolean);
  return host === "raw.githubusercontent.com" && parts.length > 1 ? parts.slice(0, 2).join("/") : [host, ...parts].join("/");
}
async function configRead() {
  let config = null;
  try {
    const r = await fetch(CONFIG, { cache: "no-store" });
    if (!r.ok) return;
    config = await r.json();
  } catch (err) {
    log(`${CONFIG}: not read, the page's own addresses are used: ${err.message || err}`);
    return;
  }
  for (const key of ["builds", "packages", "site"]) {
    if (config?.[key] === undefined) continue;
    const address = sourceAddress(config[key]);
    if (!address || (key === "packages" && address.length > REPO_URL_MAX)) log(`${CONFIG}: ${key}: no usable https address, the page's own is used`);
    else source[key] = key === "packages" ? address : address + "/";
  }
}
function packagesSource(rules) {
  const own = rules.packages?.repository;
  if (!own || !source.packages || source.packages === own.url.replace(/\/+$/, "")) {
    source.packages = "";
    return rules;
  }
  const full = sourceName(source.packages);
  const name = full.slice(0, REPO_NAME_MAX).replace(/[^A-Za-z0-9]+$/, "");
  return { ...rules, packages: { ...rules.packages, repository: { name, url: source.packages, public_key: "" }, repository_label: new Message("Add the package repository {name}", { name: full }) } };
}
function otherSources() {
  const list = [];
  if (source.builds !== BUILDS_REPO) list.push([new Message("Builds"), source.builds]);
  if (index?.rules && source.packages) list.push([new Message("Package repository"), source.packages]);
  return list;
}
function sourceNames() {
  return [...new Set(otherSources().map(([, address]) => sourceName(address)))].join(", ");
}
function sourceBox() {
  const box = $("source");
  const list = otherSources();
  box.style.display = list.length ? "" : "none";
  box.replaceChildren();
  if (!list.length) return;
  const words = document.createElement("b");
  words.textContent = t("The files of this installer do not come from the original P4NOS source.");
  const ul = document.createElement("ul");
  for (const [label, address] of list) {
    const item = document.createElement("li");
    item.textContent = `${shown(label)}: ${sourceName(address)} (${address})`;
    ul.append(item);
  }
  box.append(words, ul);
}
function sourceConfirm(page, change) {
  if (!otherSources().length) return;
  const box = document.createElement("div");
  box.className = "alpha c6";
  note(box, t("The files written to your board come from {source}, not from the original P4NOS source.", { source: sourceNames() }), "");
  confirmRow(box, t("I trust this source and want to install from it."), sourceAccepted, (on) => ((sourceAccepted = on), change()));
  page.append(box);
}
function sourceProblems() {
  return otherSources().length && !sourceAccepted ? [new Message("Source: confirm that you trust {source} (step {step})", { source: sourceNames(), step: stepTitles()[5] })] : [];
}
async function pageLanguageSet(code) {
  let texts = {};
  if (code !== KEY_LANGUAGE) {
    try {
      const r = await fetch(PAGE_LANGUAGES + code + ".json", { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      texts = await r.json();
    } catch (err) {
      log(`page language ${code}: not loaded: ${err.message || err}`);
      code = KEY_LANGUAGE;
    }
  }
  words = texts;
  pageLanguage = code;
  pageTexts();
}
async function pageLanguageStart() {
  try {
    const r = await fetch(PAGE_LANGUAGES + "index.json", { cache: "no-store" });
    if (r.ok) pageLanguages = await r.json();
  } catch {}
  $("lang").replaceChildren(...pageLanguages.map((l) => new Option(l.name, l.code)));
  const wanted = [stored(PAGE_LANGUAGE_KEY), ...(navigator.languages || []).map((l) => l.toLowerCase().split("-")[0])];
  await pageLanguageSet(wanted.find((code) => pageLanguages.some((l) => l.code === code)) || KEY_LANGUAGE);
}
function pageTexts() {
  document.documentElement.lang = pageLanguage;
  document.title = t("P4NOS install");
  $("lang").value = pageLanguage;
  $("lang").setAttribute("aria-label", t("Language"));
  $("nav-home").textContent = t("Home");
  $("nav-install").textContent = t("Install");
  $("nav-docs").textContent = t("Docs");
  const pages = pageLanguage === KEY_LANGUAGE ? source.site : `${source.site}${pageLanguage}/`;
  $("nav-brand").href = $("nav-home").href = pages;
  $("nav-docs").href = pages + "docs.html";
  $("crumbs").setAttribute("aria-label", t("Installation steps"));
  $("expert-switch").title = t("Shows the options only experts need");
  $("expert-title").textContent = t("Expert");
  $("log-title").textContent = t("Log");
  $("back").textContent = t("Back");
  $("next").textContent = t("Next");
  $("load").textContent = t("Load settings");
  $("save").textContent = t("Save settings");
}
function textDirections() {
  for (const el of document.querySelectorAll("main *, .band *, dialog *")) if (!el.childElementCount && el.id !== "log") el.dir = "auto";
}
function rowText(text) {
  const span = document.createElement("span");
  span.textContent = text;
  return span;
}

const LOG_CLOCK = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
let logScroll = false;
function log(text) {
  const box = $("log");
  box.append(LOG_CLOCK.format(new Date()) + " " + text + "\n");
  if (logScroll) return;
  logScroll = true;
  requestAnimationFrame(() => {
    logScroll = false;
    box.scrollTop = box.scrollHeight;
  });
}
function status(text, kind = "busy") {
  $("status").className = "status " + kind;
  $("status").textContent = text;
}
function progress(key, done, total, part = "") {
  const bar = document.getElementById("bar-" + key.replace(/ /g, "-"));
  if (!bar) return;
  const pct = Math.floor((done * 100) / (total || 1));
  bar.querySelector(".fill").style.width = pct + "%";
  bar.querySelector(".text").textContent = PARTS.includes(key) ? pct + "%" : key === C6_BAR || key === LANGUAGE_BAR ? part : `${done}/${total} ${part}`;
}
async function eraseShown(work) {
  const line = document.getElementById("bar-" + ERASE_BAR);
  const text = line?.querySelector(".text");
  const start = Date.now();
  const seconds = () => Math.floor((Date.now() - start) / 1000) + " s";
  const show = (state, words) => {
    if (line) line.className = "phase wait " + state;
    if (text) text.textContent = words;
  };
  status(t("Erasing the whole flash. Keep the board connected."));
  show("running", t("erasing, {time}", { time: seconds() }));
  const timer = setInterval(() => show("running", t("erasing, {time}", { time: seconds() })), 1000);
  try {
    await work;
    show("done", t("erased in {time}", { time: seconds() }));
  } catch (err) {
    show("failed", t("failed after {time}", { time: seconds() }));
    throw err;
  } finally {
    clearInterval(timer);
  }
}
function revText(rev) {
  return "v" + Math.floor(rev / 100) + "." + (rev % 100);
}

function improvRead(text) {
  const out = [];
  let current = null;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    if (line.startsWith("[") && line.endsWith("]")) {
      const name = line.slice(1, -1).trim();
      current = out.find((s) => s[0] === name);
      if (!current) {
        current = [name, []];
        out.push(current);
      }
    } else if (line.includes("=") && current) {
      const at = line.indexOf("=");
      const item = [line.slice(0, at).trim(), line.slice(at + 1).trim()];
      const have = current[1].findIndex(([k]) => k === item[0]);
      if (have >= 0) current[1][have] = item;
      else current[1].push(item);
    }
  }
  return out;
}
function improvWrite(list) {
  return list.filter(([, items]) => items.length).map(([name, items]) => `[${name}]\n` + items.map(([k, v]) => `${k}=${v}\n`).join("")).join("");
}
function get(section, key, fallback = undefined) {
  for (const [name, items] of sections) if (name === section) for (const [k, v] of items) if (k === key) return v;
  return fallback;
}
function set(section, key, value) {
  let entry = sections.find((s) => s[0] === section);
  if (!entry) {
    entry = [section, []];
    sections.push(entry);
  }
  const at = entry[1].findIndex(([k]) => k === key);
  if (value === null || value === undefined || value === "") {
    if (at >= 0) entry[1].splice(at, 1);
  } else if (at >= 0) entry[1][at] = [key, value];
  else entry[1].push([key, value]);
}
function zoneName() {
  const values = ZONE_KEYS.map((key) => get("time_zone", "time." + key));
  if (values.every((v) => v === undefined)) return "";
  const same = (z) => z && z[2].every((v, i) => String(v) === values[i]);
  const named = (name) => index.zones.find((z) => z[0] === name);
  const found = [named(get(FLASHER, "zone")), named(Intl.DateTimeFormat().resolvedOptions().timeZone)].find(same) || index.zones.find(same);
  return found ? found[0] : null;
}
function zoneSet(text) {
  const name = text.trim();
  const z = index.zones.find((x) => x[0].toLowerCase() === name.toLowerCase());
  if (name && !z) return status(t("unknown time zone {name}", { name }), "error");
  ZONE_KEYS.forEach((key, i) => set("time_zone", "time." + key, z ? String(z[2][i]) : null));
  set(FLASHER, "zone", z ? z[0] : null);
  status(z ? t("time zone {name} ({rule})", { name: z[0], rule: z[1] }) : t("no time zone set"), "ok");
}
function audioBoard(board) {
  const b = { ...(index?.rules?.audio_defaults || {}), ...board };
  if (!("mic" in b)) {
    for (const [key, kind] of index?.rules?.mic_default || []) {
      if (key in b) {
        b.mic = kind;
        break;
      }
    }
  }
  for (const spec of Object.values(index?.rules?.board_audio || {})) {
    for (const [key] of spec.options) {
      if (key.endsWith("_inverted") && key.slice(0, -"_inverted".length) + "_pin" in b) b[key] = coreNorm(b[key] ?? "false");
    }
  }
  return b;
}
function audioWanted(wanted, value) {
  if (wanted === null) return true;
  const choices = typeof wanted === "string" ? [wanted] : wanted;
  return choices.includes(String(value).trim().toLowerCase());
}
function audioNames(b) {
  return Object.entries(index.rules.board_audio || {}).filter(([, spec]) => coreWhen(spec, b) !== null).map(([name]) => name);
}
function audioCore(b, build) {
  b = audioBoard(b);
  const names = new Set();
  const taken = new Set();
  for (const [name, spec] of Object.entries(index.rules.board_audio || {})) {
    if (coreWhen(spec, b) === null || !build.info.core[name]?.marked) continue;
    const pins = spec.options.filter(([key]) => key.endsWith("_pin") && key in b).map(([key]) => coreValue(key, b[key]));
    if (pins.some((pin) => taken.has(pin))) continue;
    names.add(name);
    for (const pin of pins) taken.add(pin);
  }
  return names;
}
function boardAudio(board, build, userWins = true, core = []) {
  const b = audioBoard(board);
  const out = [];
  const names = [];
  const notes = [];
  for (const [name, spec] of Object.entries(index.rules.board_audio || {})) {
    if (coreWhen(spec, b) === null || core.includes(name)) continue;
    if (build && !(build.info.installable || []).includes(name)) {
      notes.push(`board audio ${name}: the build has no such package, not sent`);
      continue;
    }
    const known = new Set(((build && build.info.catalog[name]) || []).map((line) => line.path));
    const items = [];
    for (const [boardKey, path] of spec.options) {
      let raw = b[boardKey];
      const pinKey = boardKey.endsWith("_inverted") ? boardKey.slice(0, -"_inverted".length) + "_pin" : null;
      if (raw === undefined && pinKey !== null && pinKey in b) raw = "false";
      if (raw === undefined) {
        if (pinKey === null) notes.push(`board audio ${name}: the board file has no ${boardKey} (${path}, a basic option): the package does not start`);
        continue;
      }
      if (build && !known.has(path)) {
        notes.push(`board audio ${name}: the build has no changeable option ${path}, ${boardKey} not sent`);
        continue;
      }
      if (userWins && get("package " + name, path) !== undefined) {
        notes.push(`board audio ${name}: ${path}: your value, not the board's`);
        continue;
      }
      items.push([path, boardKey.endsWith("_inverted") ? coreNorm(raw) : coreValue(boardKey, raw)]);
    }
    out.push(["package " + name, items]);
    names.push(name);
  }
  return [out, names, notes];
}
function packagesListMerge(list, names, core = []) {
  const merged = list.map(([name, items]) => [name, items.map(([k, v]) => [k, v])]);
  const entries = listEntries(merged);
  const listed = entries.filter((x) => !core.includes(entryName(x)));
  if (!names.length && listed.length === entries.length) return merged;
  let entry = merged.find(([name]) => name === "packages");
  if (!entry) {
    entry = ["packages", []];
    merged.push(entry);
  }
  const at = entry[1].findIndex(([k]) => k === "list");
  const have = new Set(listed.map(entryName));
  for (const name of names) if (!have.has(name)) listed.push(name);
  const text = listed.join(",") || (index.rules.packages?.empty ?? "*");
  if (at >= 0) entry[1][at] = ["list", text];
  else entry[1].push(["list", text]);
  return merged;
}
function sectionPackage(name) {
  return name.startsWith("package ") ? name.slice(8).trim() : null;
}
function deviceText(audio = null, coreNames = [], selections = [], folder = null) {
  let kept = sections.filter(([name]) => name !== FLASHER && name !== NETWORK && name !== STORAGE);
  if (folder) {
    const section = "package " + folder.pkg;
    const items = [...(kept.find(([name]) => name === section)?.[1] || []).filter(([key]) => key !== folder.path), ...(folder.value ? [[folder.path, folder.value]] : [])];
    kept = kept.some(([name]) => name === section) ? kept.map((entry) => (entry[0] === section ? [section, items] : entry)) : [...kept, [section, items]];
  }
  for (const [name, text] of selections) {
    const entry = kept.find(([section]) => section === "package " + name);
    if (entry) kept = kept.map((item) => (item === entry ? [item[0], [...item[1].filter(([key]) => key !== FEATURES_PATH), [FEATURES_PATH, text]]] : item));
    else kept = [...kept, ["package " + name, [[FEATURES_PATH, text]]]];
  }
  return improvWrite(audio ? [...audio[0], ...packagesListMerge(kept, audio[1], audio[2])] : kept);
}
function coreNames(build, b) {
  try {
    return corePlan(b, build)[0];
  } catch {
    return [];
  }
}
function withDeps(build, names, have = new Set(), hard = treeRead(build.tree)[1]) {
  const all = new Set(have);
  const todo = [...names];
  while (todo.length) {
    const name = todo.pop();
    if (all.has(name)) continue;
    all.add(name);
    for (const dep of hard[name] || []) if (!dep.includes("|")) todo.push(dep);
  }
  return all;
}
function listedNames() {
  return listEntries().filter((e) => e !== index.rules.packages?.empty && !e.endsWith("~")).map(entryName);
}
function packagesWithDeps(build, b) {
  return withDeps(build, listedNames(), coreNames(build, b));
}
function randomKey() {
  return btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))));
}
function packagesInstalled(build, b) {
  const [, hard] = treeRead(build.tree);
  const all = new Set(coreNames(build, b));
  const todo = listedNames();
  while (todo.length) {
    const name = todo.pop();
    if (all.has(name)) continue;
    all.add(name);
    const features = featuresOn(build, name).filter((f) => !featureMissing(build, b, f).length);
    for (const group of [...(hard[name] || []), ...features.flatMap((f) => (f[3] || "").split(","))])
      for (const dep of group.split("|").map((d) => d.trim()).filter(Boolean)) todo.push(entryName(dep));
  }
  return all;
}
let haKeyMade = null;
function haKeyFill(build, b) {
  const section = "package " + HA_API;
  const given = get(section, HA_KEY);
  if ((given && given !== haKeyMade) || !packagesInstalled(build, b).has(HA_API)) return;
  if (!(build.info.catalog[HA_API] || []).some((line) => line.path === HA_KEY)) return;
  haKeyMade = randomKey();
  set(section, HA_KEY, haKeyMade);
  log("[security] " + HA_API + ": no Home Assistant key given, one was made for this flash (Hostname + security)");
}
async function haKeyOnPanel(link, wanted, ms) {
  const deadline = Date.now() + ms;
  for (;;) {
    let problem;
    try {
      const [ok, error, data] = await link.command(HA_KEY_COMMAND, {});
      if (ok && data?.key === wanted) return "";
      problem = ok ? "the panel has another key" : error;
    } catch (err) {
      problem = String(err.message || err);
    }
    if (Date.now() > deadline) return problem;
    await sleep(1000);
  }
}
async function haKeyCheck(link) {
  const wanted = get("package " + HA_API, HA_KEY);
  if (!wanted) return "";
  const problem = await haKeyOnPanel(link, wanted, HA_KEY_MS);
  log("[security] Home Assistant key " + (problem ? "not in use on the panel yet: " + problem : "in use on the panel"));
  return problem ? new Message(", the Home Assistant key is used from the panel's next start") : "";
}
function flashSpec() {
  const spec = index.rules.slots[flashSlot()];
  return spec && spec.keys.includes("cs") ? spec : null;
}
function flashSlot() {
  const stored = Object.entries(index.rules.slots).find(([slot, spec]) => spec.section === SPI_SECTION && FLASH_KEYS.some((key) => get(SPI_SECTION, `${slot}.${key}`) !== undefined));
  return stored ? stored[0] : get(FLASHER, FLASH_BUS) || board().ext_flash_bus || FLASH_SLOT;
}
function flashMove(slot) {
  const from = flashSlot();
  if (!slot || slot === from) return;
  for (const key of FLASH_KEYS) {
    const value = get(SPI_SECTION, `${from}.${key}`);
    set(SPI_SECTION, `${from}.${key}`, null);
    if (value !== undefined) set(SPI_SECTION, `${slot}.${key}`, value);
  }
  set(FLASHER, FLASH_BUS, slot);
  render();
}
function flashValue(key) {
  const spec = flashSpec();
  return spec ? get(spec.section, `${flashSlot()}.${key}`) : undefined;
}
function flashTicked() {
  return get(FLASHER, FLASH_TILE) === "1";
}
function flashOn() {
  return !!flashValue("cs");
}
function flashKb(key) {
  const n = Number(flashValue(key));
  return flashOn() && Number.isFinite(n) && n > 0 ? n : 0;
}
function storagesOf(build, b) {
  const have = packagesWithDeps(build, b);
  const catalog = build.info.catalog;
  const list = STORAGES.filter((s) => have.has(s.pkg)).map((s) => {
    const line = s.option && (catalog[s.pkg] || []).find((l) => l.path === s.option);
    const mount = (s.option && get("package " + s.pkg, s.option)) || line?.default || s.mount;
    return { ...s, mount };
  });
  if (flashKb("fs") > 0) list.push({ pkg: null, title: FLASH_TITLE, mount: FLASH_MOUNT });
  return list;
}
function storeChoices(build, b) {
  const core = coreNames(build, b);
  const storages = storagesOf(build, b);
  const mountOf = (pkg) => storages.find((s) => s.pkg === pkg)?.mount;
  const titles = storeTitles();
  const out = [{ key: STORE_INTERNAL, title: titles.internal }];
  if (core.includes(SD_STORAGE) && mountOf(SD_STORAGE)) out.push({ key: "sd", title: titles.sd, mount: mountOf(SD_STORAGE) });
  const marker = index.rules.core[SD_STORAGE]?.normal_option;
  const sdSpi = marker && (build.info.catalog[SD_STORAGE] || []).some((l) => l.path.endsWith(marker));
  if (!core.includes(SD_STORAGE) && listedNames().includes(SD_STORAGE) && sdSpi && mountOf(SD_STORAGE)) out.push({ key: "sdspi", title: titles.sdspi, mount: mountOf(SD_STORAGE), driver: SD_STORAGE });
  if (mountOf(USB_STORAGE)) out.push({ key: "usb", title: titles.usb, mount: mountOf(USB_STORAGE), driver: core.includes(USB_STORAGE) ? null : USB_STORAGE });
  if (flashKb("fs") > 0) out.push({ key: "flash", title: titles.flash, mount: FLASH_MOUNT });
  if (flashKb("pkg") > 0) out.push({ key: "partition", title: titles.partition, partition: FLASH_PARTITION });
  return out;
}
function storeKey() {
  return get(STORAGE, "store") || STORE_INTERNAL;
}
function storeOf(build, b) {
  const choice = storeChoices(build, b).find((c) => c.key === storeKey());
  if (!choice) return null;
  const store = { ...choice, first: [] };
  if (choice.mount) {
    store.path = choice.mount + "/" + (relOf(get(STORAGE, "disk_file")) || DISK_FILE);
    store.sizeMb = Number(get(STORAGE, "disk_mb") || DISK_MB);
  } else if (choice.partition) {
    store.path = choice.partition;
    store.sizeMb = Math.max(1, Math.floor(flashKb("pkg") / 1024));
  }
  if (choice.driver) {
    const core = coreNames(build, b);
    store.first = [...withDeps(build, [choice.driver])].filter((name) => !core.includes(name));
  }
  return store;
}
function realPackages(names) {
  return names.filter((name) => !name.startsWith("comp_") && !name.startsWith("lib_"));
}
function readable(path) {
  const text = path.split(".").pop().replace(/_/g, " ").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : path;
}
function spiSlots() {
  return Object.entries(index.rules.slots).filter(([slot, spec]) => spec.section === SPI_SECTION && slotKnown(slot)).map(([slot]) => slot);
}
function slotTitle(slot) {
  if (index.rules.slots[slot]?.section !== SPI_SECTION) return SLOT_TITLES[slot] || slot;
  return spiSlots().length > 1 ? "SPI bus " + slot.split("_").slice(1).join(" ").toUpperCase() : "SPI bus";
}
function flashStored() {
  return FLASH_KEYS.some((key) => flashValue(key) !== undefined);
}
function flashExclusive(b) {
  const value = flashValue("excl");
  if (value === undefined && "ext_flash_cs" in b) return coreNorm(b.ext_flash_exclusive || "false") === "true";
  return String(value ?? "").trim() === "1";
}
function flashProblems(b) {
  const spec = flashSpec();
  if (!spec || !(flashTicked() || flashStored())) return [];
  if (!flashOn()) return [new Message("{title}: no chip select chosen (step {step}, in its box)", { title: FLASH_TITLE, step: stepTitles()[3] })];
  const missing = ["clk", "mosi", "miso"].filter((key) => get(spec.section, `${flashSlot()}.${key}`) === undefined && !(spec.board && spec.board + key in b));
  return missing.length ? [new Message("{title}: its chip select is set, the {bus} has no {pins} (step {step}, Buses for your devices)", {
    title: FLASH_TITLE, bus: slotTitle(flashSlot()), pins: missing.map((key) => key.toUpperCase()).join(" / "), step: stepTitles()[3],
  })] : [];
}
function storeText(store) {
  if (!store.path) return store.title;
  return `${store.title}: ${store.path}` + (store.sizeMb ? `, ${store.sizeMb} MB` : "");
}
function gamesFolder() {
  return listedNames().includes(GAMES) ? get(STORAGE, "install") || "" : "";
}
function pathOptions(build, b) {
  const have = packagesWithDeps(build, b);
  const mounts = new Set(STORAGES.map((s) => s.option).filter(Boolean));
  const language = languageOption(build);
  const out = [];
  for (const [pkg, lines] of Object.entries(build.info.catalog).sort()) {
    if (!have.has(pkg)) continue;
    for (const l of lines) {
      if (l.type !== "string" || mounts.has(l.path) || /mount_path$/.test(l.path) || !PATH_OPTION.test(l.path)) continue;
      if (/^[a-z]+:\/\//i.test(l.default || "")) continue;
      if (language?.pkg === pkg && language.path === l.path) continue;
      out.push({ pkg, path: l.path });
    }
  }
  return out;
}
function relOf(value) {
  return String(value || "").replace(/^\/+/, "").replace(/\/+$/, "");
}
function splitPath(value, storages) {
  const v = String(value || "");
  const s = storages.find((x) => v === x.mount || v.startsWith(x.mount + "/"));
  return s ? [s, v.slice(s.mount.length + 1)] : [null, relOf(v)];
}
function folderOk(folder) {
  return folder.startsWith("/") && !folder.endsWith("/") && folder.length <= FOLDER_MAX;
}
function storageProblems(build, b) {
  const problems = [];
  const key = storeKey();
  const steps = stepTitles();
  if (!storeChoices(build, b).some((c) => c.key === key))
    problems.push(new Message("package store: {store}: its storage is not there any more (step {step})", { store: storeTitles()[key] || key, step: steps[4] }));
  if (storeOf(build, b)?.mount) {
    const size = String(get(STORAGE, "disk_mb") ?? DISK_MB).trim();
    if (!/^[1-9]\d*$/.test(size) || Number(size) > DISK_MB_MAX) problems.push(new Message("package disk size {size}: a whole number from 1 to {max} MB (step {step})", { size: size || new Message("(empty)"), max: DISK_MB_MAX, step: steps[4] }));
    const file = String(get(STORAGE, "disk_file") ?? DISK_FILE).trim();
    if (!file || file.includes("/")) problems.push(new Message("package disk file {file}: a file name without / (step {step})", { file: file || new Message("(empty)"), step: steps[4] }));
    else if (storeOf(build, b).path.length > FOLDER_MAX) problems.push(new Message("package disk path {path}: at most {max} characters (step {step})", { path: storeOf(build, b).path, max: FOLDER_MAX, step: steps[4] }));
  }
  const download = get(STORAGE, "download");
  if (get(FLASHER, DOWNLOAD_FOLDER) === "1" && !download) problems.push(new Message("download folder: no storage chosen (step {step})", { step: steps[4] }));
  if (download && !folderOk(download)) problems.push(new Message("download folder {folder}: an absolute path without a trailing /, at most {max} characters (step {step})", { folder: download, max: FOLDER_MAX, step: steps[4] }));
  const storages = storagesOf(build, b);
  const language = languageFolder(build, b);
  if (language?.value && !folderOk(language.value)) problems.push(new Message("language folder {folder}: an absolute path without a trailing /, at most {max} characters (step {step})", { folder: language.value, max: FOLDER_MAX, step: steps[4] }));
  else if (language?.value && !language.storage) problems.push(new Message("language folder {folder} is on no storage this panel has ({mounts}) (step {step})", { folder: language.value, mounts: storages.map((s) => s.mount).join(", "), step: steps[4] }));
  if (download && folderOk(download) && !splitPath(download, storages)[0]) problems.push(new Message("download folder {folder} is on no storage this panel has ({mounts}) (step {step})", { folder: download, mounts: storages.map((s) => s.mount).join(", ") || new Message("none"), step: steps[4] }));
  if (listedNames().includes(GAMES)) {
    const install = get(STORAGE, "install");
    const title = build.info.titles?.[GAMES] || GAMES;
    if (!storages.length) problems.push(new Message("{title}: no storage with a file system on this panel for its core folder (no SD slot on the board, no storage driver picked)", { title }));
    else if (!install) problems.push(new Message("{title}: its core folder is not chosen (step {step}, in its box)", { title, step: steps[3] }));
    else if (!folderOk(install)) problems.push(new Message("{title}: its core folder {folder}: an absolute path without a trailing /, at most {max} characters (step {step}, in its box)", { title, folder: install, max: FOLDER_MAX, step: steps[3] }));
    else if (!splitPath(install, storages)[0]) problems.push(new Message("{title}: its core folder {folder} is on no storage this panel has ({mounts})", { title, folder: install, mounts: storages.map((s) => s.mount).join(", ") }));
  }
  return problems;
}
function storageRow(parent, label, storages, value, defRel, store) {
  const wrap = document.createElement("div");
  wrap.className = "row path-row";
  wrap.append(rowText(label));
  const [cur, rel] = splitPath(value, storages);
  const select = document.createElement("select");
  select.append(new Option(storages.length > 1 ? t("choose...") : "", ""));
  for (const s of storages) select.append(new Option(`${s.title} (${s.mount})`, s.mount));
  const preset = cur || (!value && storages.length === 1 ? storages[0] : null);
  select.value = preset ? preset.mount : "";
  const input = document.createElement("input");
  input.type = "text";
  input.value = value ? rel : defRel;
  const save = () => {
    const mount = select.value;
    const r = relOf(input.value);
    store(mount ? (r ? mount + "/" + r : mount) : "");
    renderSummary();
  };
  select.addEventListener("change", save);
  input.addEventListener("change", save);
  wrap.append(select, input);
  parent.append(wrap);
  if (!value && preset && defRel) save();
  return wrap;
}
function storageStep(page, build) {
  const b = board();
  const storages = storagesOf(build, b);
  const choices = storeChoices(build, b);
  const key = storeKey();
  const steps = stepTitles();
  head(page, t("Where the packages are installed"));
  const pick = document.createElement("div");
  pick.className = "row";
  pick.append(rowText(t("Package store")));
  const stores = document.createElement("select");
  for (const c of choices) stores.append(new Option(shown(c.title), c.key));
  if (!choices.some((c) => c.key === key)) stores.append(new Option(t("{store}: its storage is not there any more", { store: storeTitles()[key] || key }), key));
  stores.size = Math.max(2, stores.options.length);
  stores.value = key;
  stores.addEventListener("change", () => {
    set(STORAGE, "store", stores.value === STORE_INTERNAL ? null : stores.value);
    render();
  });
  pick.append(stores);
  page.append(pick);
  const store = storeOf(build, b);
  if (store?.mount) {
    row(page, t("Package disk file (on {mount})", { mount: store.mount }), STORAGE, "disk_file", { fallback: DISK_FILE, onChange: (v) => set(STORAGE, "disk_file", v.trim()) });
    const size = row(page, t("Size (MB)"), STORAGE, "disk_mb", {
      fallback: DISK_MB,
      onChange: (v) => {
        const text = v.trim();
        if (text && (!/^[1-9]\d*$/.test(text) || Number(text) > DISK_MB_MAX)) {
          status(t("package disk size: a whole number from 1 to {max} MB", { max: DISK_MB_MAX }), "error");
          size.value = get(STORAGE, "disk_mb", DISK_MB);
          return;
        }
        set(STORAGE, "disk_mb", text);
      },
    });
  }
  note(page, t("Internal is preselected. Listed are only storages this panel has: the board's SD slot, and USB storage, an SD card on an SPI adapter or the external SPI flash when ticked in the step {step}.", { step: steps[3] }));
  if (store?.first.length) note(page, t("Installed first, on the internal partition: {packages}", { packages: realPackages(store.first).map((name) => build.info.titles?.[name] || name).join(", ") }));
  head(page, t("Storages this panel will have"));
  if (!storages.length) note(page, t("None with a file system: the board has no SD slot and no storage driver is ticked in the step {step}. Packages that keep files need one.", { step: steps[3] }));
  else note(page, storages.map((s) => `${s.title}: ${s.mount}`).join(" - "));
  head(page, t("Downloads during the install"));
  const dl = document.createElement("div");
  dl.className = "row";
  dl.append(rowText(t("Downloads go to")));
  const choice = document.createElement("select");
  choice.append(new Option(t("RAM disk"), "ram"), new Option(t("a folder"), "folder"));
  choice.options[1].disabled = !storages.length && !get(STORAGE, "download");
  choice.value = get(FLASHER, DOWNLOAD_FOLDER) === "1" || get(STORAGE, "download") ? "folder" : "ram";
  if (choice.value === "folder") set(FLASHER, DOWNLOAD_FOLDER, "1");
  choice.addEventListener("change", () => {
    const folder = choice.value === "folder";
    set(FLASHER, DOWNLOAD_FOLDER, folder ? "1" : null);
    if (!folder) set(STORAGE, "download", null);
    render();
  });
  dl.append(choice);
  page.append(dl);
  if (choice.value === "folder") storageRow(page, t("Download folder"), storages, get(STORAGE, "download"), "downloads", (v) => set(STORAGE, "download", v));
  const ticked = listedNames();
  const paths = pathOptions(build, b).filter((o) => !(o.pkg === USB_WIFI && ticked.includes(USB_WIFI) && o.path.endsWith(FIRMWARE_PATH)));
  head(page, t("Folders of the packages you picked (optional)"));
  const language = languageFolder(build, b);
  if (language?.value) storageRow(page, t("Language folder"), storages, language.value, LANGUAGE_DEFAULT, (v) => set("package " + language.pkg, language.path, v)).title = language.path;
  else if (!paths.length) note(page, t("None of the picked packages keeps files."));
  for (const o of paths)
    storageRow(page, `${build.info.titles?.[o.pkg] || o.pkg}: ${readable(o.path)}`, storages, get("package " + o.pkg, o.path), "", (v) => set("package " + o.pkg, o.path, v)).title = o.path;
  if (paths.length) note(page, fileWay() ? t("Empty is fine: each can be set later on the panel or in the web settings.") : t("Empty is fine and never stops a flash: each can be set later on the panel or in the web settings."));
}
function valuesLater() {
  const key = get("package " + HA_API, HA_KEY);
  return new Map(key ? [[HA_API, [[HA_KEY, key]]]] : []);
}
function packageValueCalls(name, items) {
  return items.map(([path, value]) => path === ".sel"
    ? ["package_features_set", { name, features: String(value).replace(/;+$/, ""), prefer: "" }]
    : ["package_option_set", { name, path, value: String(value) }]);
}
function entryName(entry) {
  return entry.replace(/[!~]+$/, "").replace(/-/g, "_");
}
function listEntries(list = sections) {
  const entry = list.find(([name]) => name === "packages");
  const text = (entry && (entry[1].find(([k]) => k === "list") || [])[1]) || "";
  return text.split(",").map((x) => x.trim()).filter(Boolean);
}
function packageChoices(build, b) {
  const core = coreNames(build, b);
  const sensor = index.rules.core?.[CSI_CAMERA]?.model_package;
  const builtIn = sensor && coreNames(build, board(true)).some((name) => name.startsWith(sensor) && name !== CSI_CAMERA);
  const audio = !index.boards[get(FLASHER, "board")] || audioNames(b).length ?index.rules.board_audio || {} : {};
  return (build.info.packages || []).filter((c) => !core.includes(c.name) && !(builtIn && c.name.startsWith(sensor)) && !(c.name in audio));
}
function packagesSelected() {
  if (get("packages", "list") === undefined) return new Set();
  return new Set(listEntries().filter((e) => e !== index.rules.packages.empty && !e.endsWith("~")).map(entryName));
}
function packagesKeptSafe() {
  return new Set(listEntries().filter((e) => e.endsWith(index.rules.packages.safe_mark)).map(entryName));
}
function packagesListSet(choices, selected, safe = null) {
  const shown = new Set(choices.map((c) => c.name));
  const entries = listEntries();
  const kept = entries.filter((e) => e !== index.rules.packages.empty && !shown.has(entryName(e)));
  let marked = Object.fromEntries(entries.filter((e) => shown.has(entryName(e)) && !e.endsWith("~")).map((e) => [entryName(e), e]));
  if (safe) marked = Object.fromEntries([...safe].map((name) => [name, name + index.rules.packages.safe_mark]));
  const chosen = choices.filter((c) => selected.has(c.name)).map((c) => marked[c.name] || c.name);
  set("packages", "list", [...kept, ...chosen].join(",") || index.rules.packages.empty);
}
function recommended(build, b) {
  const names = new Set();
  for (const [name, ...keys] of index.rules.packages?.recommended || []) if (keys.every((key) => key in b)) names.add(name);
  const core = coreNames(build, b);
  return new Set(packageChoices(build, b).filter((c) => names.has(c.name) && c.needs.every((need) => core.includes(need.name))).map((c) => c.name));
}
function coreFolderDefault(build) {
  if (!listedNames().includes(GAMES) || get(STORAGE, "install")) return;
  const b = board();
  const storages = storagesOf(build, b);
  const mount = storeOf(build, b)?.mount || storages[0]?.mount;
  if (mount) set(STORAGE, "install", mount + "/" + CORE_FOLDER);
}
function addressesDefault(build) {
  coreFolderDefault(build);
  for (const name of listedNames()) {
    for (const l of build.info.catalog[name] || []) {
      if (!mustSet(l) || get("package " + name, l.path) !== undefined) continue;
      const value = addressDefault(l.path);
      if (value) set("package " + name, l.path, value);
    }
  }
}
function packagesDefault(build) {
  if (!index.rules.packages || !build.info.packages) return;
  if (get("packages", "list") === undefined) packagesListSet(packageChoices(build, board()), recommended(build, board()));
  addressesDefault(build);
}
function defaultRepoOn() {
  const value = get(FLASHER, index.rules.packages?.repository_key ?? "default_repo");
  return value === undefined || (ON_OFF[String(value).trim().toLowerCase()] ?? "1") === "1";
}
async function waitNetwork(link) {
  const rules = index.rules.packages;
  const begun = Date.now();
  const deadline = begun + rules.network_up_s * 1000;
  let answer = new Message("asking the panel");
  for (;;) {
    status(t("package install: waiting for the panel's network ({answer}), {seconds} of at most {max} s", { answer, seconds: Math.round((Date.now() - begun) / 1000), max: rules.network_up_s }));
    let strings = null;
    try {
      strings = (await link.request(rules.network_state_rpc, [], rules.network_state_rpc, FRAME_MS)).map((s) => new TextDecoder().decode(s));
    } catch (err) {
      answer = err;
    }
    if (strings && /^\d+$/.test(strings[0] || "")) {
      const flags = Number(strings[0]);
      if (flags & rules.network_online) {
        log("[install] network connected" + (strings.length > 1 ? ": " + strings.slice(1).join(", ") : ""));
        return;
      }
      if (!(flags & rules.network_interfaces)) throw new Failed("package install: the panel has no network interface; the install is not started, the list stays saved on the panel");
      answer = new Message("offline");
    }
    if (Date.now() >= deadline) throw new Failed("package install: the panel reports no network connection within {seconds} s ({answer}); the install is not started, the list stays saved on the panel", { seconds: rules.network_up_s, answer });
    await sleep(rules.network_ask_s * 1000);
  }
}
async function addRepository(link) {
  const rules = index.rules.packages;
  const repo = rules.repository;
  const state = { free: false };
  let wake = null;
  const watch = (line) => {
    const loading = DOWNLOADING.exec(line);
    if (loading) status(t("package install: the panel is still busy with its own install: {name}, {size} KB", { name: loading[1], size: loading[2] }));
    if (!line.includes(rules.refreshed_line) && !INSTALLED.test(line) && !line.includes(rules.core_done) && !line.includes(RESTORE_DONE)) return;
    state.free = true;
    if (wake) {
      const w = wake;
      wake = null;
      w();
    }
  };
  link.listeners.push(watch);
  let command = rules.repository_command;
  let data = { name: repo.name, url: repo.url, public_key: repo.public_key };
  let tries = 0;
  status(t("package install: package repository {name}", { name: repo.name }));
  try {
    while (tries < rules.tries) {
      state.free = false;
      let done, why;
      try {
        [done, why] = await link.command(command, data);
      } catch (err) {
        throw new Failed("package repository: {error}", { error: noCommand(command, err) });
      }
      if (done) {
        log(`[install] package repository ${repo.name} ${command === rules.repository_command ? "added" : "enabled"} (${repo.url})`);
        return;
      }
      if (command === rules.repository_command && why.includes(rules.repository_exists)) {
        log(`[install] package repository: ${why}; ${rules.repository_enable} next`);
        command = rules.repository_enable;
        data = { name: repo.name, enabled: true };
        continue;
      }
      tries++;
      if (!rules.busy.some((mark) => why.toLowerCase().includes(mark))) throw new Failed("package repository {name} refused: {error}", { name: repo.name, error: why });
      log(`[install] package repository: ${why}; next try when the panel is free`);
      status(t("package install: {error}; waiting until the panel is free", { error: why }));
      while (!state.free) {
        const woke = await withTimeout(new Promise((resolve) => (wake = resolve)).then(() => true), RESTORE_MS);
        if (!woke) throw new Failed("package repository: the panel stayed busy for {seconds} s", { seconds: RESTORE_MS / 1000 });
      }
    }
    throw new Failed("package repository: the panel stayed busy ({tries} tries)", { tries: rules.tries });
  } finally {
    link.listeners.splice(link.listeners.indexOf(watch), 1);
  }
}
function restoreNames(list, tree) {
  const empty = index.rules.packages?.empty ?? "*";
  const names = [...new Set(listEntries(list).filter((e) => e !== empty && !e.endsWith("~")).map(entryName))];
  const [, hard] = treeRead(tree);
  const reach = (name) => {
    const seen = new Set();
    const queue = [name];
    while (queue.length) {
      for (const group of hard[queue.pop()] || []) {
        for (const dep of group.split("|")) {
          if (seen.has(dep)) continue;
          seen.add(dep);
          queue.push(dep);
        }
      }
    }
    return seen.size;
  };
  const size = Object.fromEntries(names.map((n) => [n, reach(n)]));
  return names.sort((x, y) => size[y] - size[x]);
}

function gpio(value) {
  const text = String(value).trim();
  const m = /^GPIO0*(\d+)$/i.exec(text);
  if (m) return Number(m[1]);
  return /^-?\d+$/.test(text) ? Number(text) : null;
}
function coreValue(key, value) {
  if (key.endsWith("_voltage")) {
    const v = /^([0-9.]+)\s*V$/i.exec(value);
    return v ? String(Math.round(Number(v[1]) * 1000)) : value.toLowerCase() === "passthrough" ? "passthrough" : value;
  }
  const m = /^GPIO0*(\d+)$/.exec(value);
  return m && key.endsWith("_pin") ? m[1] : value;
}
function coreNorm(value) {
  const text = String(value).trim().replace(/^["']|["']$/g, "");
  const f = FREQ.exec(text);
  if (f) return String(Number(f[1]) * FREQ_SCALE[f[2].toLowerCase()]);
  const low = text.toLowerCase();
  if (low === "true" || low === "false") return low;
  const pin = /^gpio0*(\d+)$/.exec(low);
  if (pin) return pin[1];
  const n = Number(low);
  return low !== "" && !Number.isNaN(n) ? String(n) : low;
}
function ownBoard() {
  return index.boards[get(FLASHER, "board")] || {};
}
function board(withCamera = false) {
  const values = { ...ownBoard() };
  if (get(FLASHER, "display") && !values.display_model) values.display_model = get(FLASHER, "display");
  if (values.display_model) Object.assign(values, index?.display_values?.[values.display_model.toUpperCase()] || {});
  if (get(FLASHER, "rotation")) values.lvgl_rotation = get(FLASHER, "rotation");
  if (get(FLASHER, USB_FS_KEY)) values[USB_FS_KEY] = get(FLASHER, USB_FS_KEY);
  const camera = index?.rules?.core?.[CSI_CAMERA]?.when?.[0];
  if (!withCamera && camera && get(FLASHER, "camera") === "off") values[camera] = "false";
  return audioBoard(values);
}
function displayPinOptions() {
  return index?.rules?.core?.[DISPLAY_DSI]?.model_options || [];
}
function displayModelPrefixes() {
  return [index?.rules?.core?.[DISPLAY_DSI]?.model_package, TOUCH_MODEL_PACKAGE].filter(Boolean);
}
function displayPackages(model) {
  return displayModelPrefixes().map((prefix) => prefix + modelSlug(model));
}
function displayPinPackage(section) {
  return section.startsWith("package ") && displayModelPrefixes().some((prefix) => section.slice(8).startsWith(prefix));
}
function packagePinRows(catalog, model) {
  return displayPackages(model).flatMap((pkg) => (catalog[pkg] || []).filter((l) => l.type === "pin").map((l) => ["package " + pkg, l.path]));
}
function displayPinRowsOf(build) {
  const display = get(FLASHER, "display");
  return !display || ownBoard().display_model ? [] : packagePinRows(build.info.catalog, display);
}
function displayPinStrays(build) {
  const chosen = ownBoard().display_model || get(FLASHER, "display");
  const own = new Set(chosen ? displayPackages(chosen).map((pkg) => "package " + pkg) : []);
  const paths = pinPathsOf(build.info.catalog);
  return sections.filter(([name]) => displayPinPackage(name) && !own.has(name)).flatMap(([name, items]) => items.filter(([key]) => paths.has(key)).map(([key, value]) => [name, key, value]));
}
function displayPinsDrop(build) {
  for (const [name, key] of displayPinStrays(build)) set(name, key, null);
  sections = sections.filter(([name, items]) => items.length || !displayPinPackage(name));
}
function displayPinProblems(build) {
  const problems = displayPinStrays(build).map(([section, option, value]) => new Message("[{section}] {option}={value}: the chosen display has no such pin option (remove it)", { section, option, value }));
  for (const [section, option] of displayPinRowsOf(build)) {
    const n = gpio(get(section, option) ?? "");
    if (n === null || n < 0) problems.push(new Message("[{section}] {option}: needed (wired to the display; choose a free pin)", { section, option }));
  }
  return problems;
}
function displayPinRows(page, build) {
  const b = board();
  for (const [section, option] of displayPinRowsOf(build)) {
    const current = get(section, option);
    const free = freePins(b, build.info.catalog, section, option, current);
    const label = t("{option} of {package} (wired to the display)", { option, package: section.slice(8) });
    const keep = (v) => (set(section, option, /^\d+$/.test(v.trim()) ? `GPIO${v.trim()}` : v.trim()), render());
    if (!free) row(page, label, section, option, { onChange: keep });
    else row(page, label, section, option, { choices: pinChoices(free, current), empty: t("choose a free pin..."), onChange: keep });
  }
}
function modelSlug(model) {
  let text = model.toLowerCase().replace("waveshare-esp32-p4-wifi6-touch-lcd", "ws-p4lcd").replace("waveshare", "ws");
  text = text.replace("-dsi-touch", "-t").replace("buydisplay", "bd").replace("luckfox", "lf");
  text = text.replace("amelin-aml", "aml").replace("-07403l", "").replace("osptek-", "");
  text = text.replace("lilygo-t-display-p4", "tdp4").replace("m5stack-", "").replace("seeed-reterminal-", "");
  return text.replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
}
function layoutClass(b) {
  const res = b.display_width && b.display_height ? [Number(b.display_width), Number(b.display_height)] : index.models[b.display_model.toUpperCase()];
  if (!res) throw new Failed("display model {model}: no resolution", { model: b.display_model });
  const longer = Math.max(...res);
  return longer <= 560 ? "small" : longer < 1280 ? "medium" : "big";
}
function coreWhen(spec, b) {
  const [first, value] = spec.when;
  return [first, ...(spec.when_or || [])].find((key) => key in b && audioWanted(value, b[key])) ?? null;
}
function modelSpec(spec, b) {
  const options = [];
  for (const [key, path] of spec.model_options || []) {
    const field = /\{(\w+)\}/.exec(path);
    if (field && !(field[1] in b)) continue;
    options.push([key, "=" + (field ? path.replace(field[0], b[field[1]]) : path)]);
  }
  return options.length ? { when: spec.when, options, soft: true } : { when: spec.when };
}
function coreWanted(b) {
  const wanted = {};
  for (const [name, spec] of Object.entries(index.rules.core)) {
    const key = coreWhen(spec, b);
    if (key === null) continue;
    if (spec.layout_package) {
      wanted[spec.layout_package + layoutClass(b)] = { when: spec.when };
      continue;
    }
    wanted[name] = spec;
    if (spec.model_package) wanted[spec.model_package + modelSlug(b[spec.model_key || key])] = modelSpec(spec, b);
  }
  return wanted;
}
function coreFeatures(spec, b) {
  if (spec.feature) return b[spec.feature].toLowerCase();
  return Object.entries(spec.features || {}).filter(([, key]) => key in b).map(([name]) => name).join(",");
}
function treeRead(text) {
  const order = [];
  const hard = {};
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    const [name, deps = ""] = line.split("\t");
    order.push(name.trim());
    hard[name.trim()] = deps.split(";")[0].split(",").map((d) => d.trim()).filter(Boolean);
  }
  return [order, hard];
}
function corePlan(b, build) {
  const audio = audioCore(b, build);
  const wanted = Object.fromEntries(Object.entries(coreWanted(b)).filter(([name]) => !(name in (index.rules.board_audio || {})) || audio.has(name)));
  const font = languageOf(build)?.font;
  if (font && b.display_model) wanted[font] = {};
  if (!Object.keys(wanted).length) return [[], {}];
  const [order, hard] = treeRead(build.tree);
  const options = {};
  const needs = {};
  const oneOf = (deps) => deps.map((d) => {
    const alts = d.split("|");
    return alts.find((a) => a in wanted) ?? alts.find((a) => a in needs) ?? alts[0];
  });
  for (const [name, spec] of Object.entries(wanted)) {
    const item = build.info.core[name];
    if (!(name in hard) || !item) throw new Failed("{name}: not in the build's dependency tree or manifest", { name });
    options[name] = item.options;
    needs[name] = [];
    for (const feature of coreFeatures(spec, b).split(",").filter(Boolean)) {
      const chosen = item.features.split(";").map((f) => f.split("=")).find((f) => f[0] === feature);
      if (!chosen) throw new Failed("{name}: the build has no feature {feature}", { name, feature });
      needs[name].push(...(chosen[3] || "").split(",").map((d) => d.trim().replace(/-/g, "_")).filter(Boolean));
    }
    for (const d of oneOf(hard[name])) if (!needs[name].includes(d)) needs[name].push(d);
  }
  const queue = Object.keys(wanted);
  while (queue.length) {
    const name = queue.pop();
    for (const dep of needs[name] || []) {
      if (dep in needs) continue;
      needs[dep] = oneOf(hard[dep] || []);
      queue.push(dep);
    }
  }
  const plan = [];
  const seen = new Set();
  const visit = (name) => {
    if (seen.has(name) || !(name in hard)) return;
    seen.add(name);
    needs[name].forEach(visit);
    plan.push(name);
  };
  order.filter((n) => n in needs).forEach(visit);
  return [plan, options];
}
function coreBoardValues(b, name, spec) {
  const out = [];
  for (const [key, path, names] of spec.options || []) {
    if (!(key in b)) continue;
    const full = path.startsWith("=") ? path.slice(1) : spec.prefix + path;
    if (names && !(b[key] in names)) throw new Failed("board file {key}: {value} is none of {choices}", { key, value: b[key], choices: Object.keys(names).join(", ") });
    const wants = names ? names[b[key]] : b[key];
    out.push([full, wants, names ? wants : coreValue(key, wants), key]);
  }
  return out;
}
function realDefault(value) {
  const text = String(value ?? "").trim();
  return text && text !== "?" && text !== "-" ? text : null;
}
function addressDefault(path) {
  if (!path.endsWith(".address")) return null;
  const parts = path.split(".");
  const at = parts.findIndex((part) => /^\d+$/.test(part));
  const value = at > 0 ? index.rules.address_defaults?.[parts[at - 1]] : undefined;
  return value === undefined ? null : "0x" + value.toString(16).toUpperCase().padStart(2, "0");
}
function boardPresets(build, b) {
  b = coreBoard(b);
  const out = {};
  const put = (pkg, path, value) => ((out[pkg] = out[pkg] || {})[path] = path.endsWith("_pin") && /^\d+$/.test(String(value)) ? "GPIO" + value : String(value));
  for (const [name, spec] of Object.entries(coreWanted(b))) {
    try {
      for (const [full, wants] of coreBoardValues(b, name, spec)) put(name, full, wants);
    } catch {}
  }
  for (const [section, items] of boardAudio(b, build, false)[0]) for (const [path, value] of items) put(sectionPackage(section), path, value);
  return out;
}
function presetOf(pkg, l) {
  return presets[pkg]?.[l.path] ?? realDefault(l.default) ?? addressDefault(l.path);
}
function coreBoard(b) {
  const c6 = index.rules.c6 || {};
  if (!("hosted_variant" in b)) return b;
  const bus = String(b.hosted_transport ?? "sdio").toLowerCase();
  const unused = (keys) => Object.fromEntries(keys.map((key) => [key, c6.pin_unused ?? "-"]));
  if (bus === "spi") return { ...unused(c6.sdio_only_keys || []), ...b };
  if (bus !== "spi_hd") return b;
  const lines = Number(b[c6.spi_hd_lines_key] ?? c6.spi_hd_lines ?? 4);
  return { ...b, ...unused(["hosted_cmd_pin", ...(c6.data_keys || []).slice(lines)]) };
}
function coreOptionsText(b, names, options) {
  b = coreBoard(b);
  const out = [];
  const notes = [];
  for (const [name, spec] of Object.entries(coreWanted(b))) {
    if (!names.includes(name)) continue;
    const lines = {};
    for (const line of options[name] || []) {
      const f = line.split("\t");
      if (f.length >= 5) lines[f[0]] = f;
    }
    const section = [];
    if (name in (index.rules.board_audio || {})) {
      for (const [key, path] of spec.options) if (!(key in b) && !key.endsWith("_inverted")) notes.push(`board audio ${name}: the board file has no ${key} (${path.slice(1)}, a basic option): the package does not start`);
    }
    for (const [full, wants, preset, key] of coreBoardValues(b, name, spec)) {
      if (get("package " + name, full) !== undefined) {
        notes.push(`option ${full}: your value, not the board's ${wants}`);
        continue;
      }
      let value = preset;
      const found = lines[full];
      if (value === "passthrough" && found && found[1] !== "string") value = "3300";
      if (spec.soft && (!found || found[2] === "-")) {
        notes.push(`board file ${key}: ${wants}: the build's ${name} package does not take it`);
        continue;
      }
      if (Object.keys(lines).length && !found) throw new Failed("option {option}: the build's {name} package has no such option", { option: full, name });
      if (found && found[4] !== "1" && found[4] !== "2") {
        if (coreNorm(found[2]) === coreNorm(wants)) {
          notes.push(`option ${full} = ${found[2]}: set in the build, same as the board`);
          continue;
        }
        throw new Failed("option {option}: set in the build to {value}, the board wants {wanted}", { option: full, value: found[2], wanted: wants });
      }
      section.push(`${full}=${value}`);
    }
    if (spec.feature || spec.features) section.push(`.sel=${coreFeatures(spec, b)};`);
    if (section.length) out.push(`[package ${name}]\n` + section.join("\n") + "\n");
  }
  return [out.join(""), notes];
}
function boardBusesText(b, usj) {
  const pin = (key) => coreValue(key + "_pin", b[key]);
  const num = (v) => Math.trunc(Number(coreNorm(v)));
  let text = "";
  let lines = [];
  for (const [slot, p] of Object.entries(BOARD_I2C)) {
    if (!(p + "sda" in b) || !(p + "scl" in b)) continue;
    lines.push(`${slot}.sda=${pin(p + "sda")}`, `${slot}.scl=${pin(p + "scl")}`);
    lines.push(`${slot}.freq=${num(b[p + "frequency"] || BOARD_I2C_FREQUENCY)}`);
    if (p + "pullup" in b) lines.push(`${slot}.pullup=${coreNorm(b[p + "pullup"]) === "true" ? 1 : 0}`);
    if (p + "recovery" in b) lines.push(`${slot}.recovery=${coreNorm(b[p + "recovery"]) === "true" ? 1 : 0}`);
    lines.push(`${slot}.board=1`);
  }
  if (lines.length) text += "[i2c_buses]\n" + lines.join("\n") + "\n";
  lines = [];
  for (const [slot, p] of Object.entries(BOARD_UARTS)) {
    if (!(p + "tx" in b) && !(p + "rx" in b)) continue;
    for (const key of ["tx", "rx", "de"]) if (p + key in b) lines.push(`${slot}.${key}=${pin(p + key)}`);
    if (p + "baud" in b) lines.push(`${slot}.baud=${num(b[p + "baud"])}`);
    lines.push(`${slot}.board=1`);
  }
  if (lines.length) text += "[uart_ports]\n" + lines.join("\n") + "\n";
  for (const [ns, values] of boardNvsSpaces(b, usj)) text += `[${ns}]\n` + nvsText(ns, values).join("\n") + "\n";
  lines = [];
  for (const [slot, slotSpec] of Object.entries(index.rules.slots)) {
    const p = slotSpec.board;
    if (slotSpec.section !== SPI_SECTION || !p || !(p + "clk" in b)) continue;
    for (const key of ["clk", "mosi", "miso", "d2", "d3"]) if (p + key in b) lines.push(`${slot}.${key}=${pin(p + key)}`);
    if (p + "lines" in b) lines.push(`${slot}.lines=${num(b[p + "lines"])}`);
    if ("ext_flash_cs" in b && (b.ext_flash_bus || FLASH_SLOT) === slot) {
      lines.push(`${slot}.cs=${pin("ext_flash_cs")}`);
      if ("ext_flash_mhz" in b) lines.push(`${slot}.mhz=${num(b.ext_flash_mhz)}`);
      lines.push(`${slot}.excl=${coreNorm(b.ext_flash_exclusive || "false") === "true" ? 1 : 0}`);
    }
    lines.push(`${slot}.board=1`);
  }
  if (lines.length) text += "[spi_buses]\n" + lines.join("\n") + "\n";
  return text;
}
function boardOnlyText() {
  const b = board(true);
  const spec = index.rules.core?.[CSI_CAMERA];
  if (!spec || coreWhen(spec, b) === null || !(spec.model_key in b)) return "";
  const off = coreWhen(spec, board()) === null ? coreOptionsText(b, [CSI_CAMERA], {})[0] : "";
  return `[packages]\nboard_only=${CSI_CAMERA},${spec.model_package}${modelSlug(b[spec.model_key])}\n${off}`;
}
function boardPinsText(b, catalog) {
  const pins = new Set(index.rules.board_pins[get(FLASHER, "board")] || []);
  const chosen = displayPinOptions().filter(([key]) => key in b).map(([key]) => gpio(b[key]));
  if (b.display_model) chosen.push(...packagePinRows(catalog, b.display_model).map(([section, option]) => gpio(get(section, option) ?? "")));
  if (USB_FS_KEY in b) chosen.push(...(USB_FS_GPIOS[String(b[USB_FS_KEY]).toUpperCase()] || []));
  for (const n of chosen) if (n !== null && n >= 0 && n < 64) pins.add(n);
  return "[packages]\nboard_pins=" + [...pins].sort((x, y) => x - y).join(",") + "\n";
}
function partitionTable(data) {
  const table = {};
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  for (let o = 0; o + 32 <= data.length; o += 32) {
    if (data[o] !== 0xaa || data[o + 1] !== 0x50) break;
    const row = [view.getUint32(o + 4, true), view.getUint32(o + 8, true)];
    const label = new TextDecoder().decode(data.slice(o + 12, o + 28)).split("\0")[0];
    const kind = data[o + 2];
    const sub = data[o + 3];
    if (kind === 0 && (sub === 0 || sub === 0x10)) table[sub === 0 ? "app:factory" : "app:ota_0"] = row;
    table["name:" + label] = row;
  }
  return table;
}
function bundleOf(table, images) {
  if (!images.length) return null;
  const [start, size] = table["name:packages"];
  const parts = [];
  let length = 0;
  for (const [name, image] of images) {
    const head = new Uint8Array(BUNDLE_NAME + 4);
    head.set(new TextEncoder().encode(name).slice(0, BUNDLE_NAME - 1));
    new DataView(head.buffer).setUint32(BUNDLE_NAME, image.length, true);
    parts.push(head, image);
    length += head.length + image.length;
  }
  const data = new Uint8Array(length);
  let at = 0;
  for (const p of parts) {
    data.set(p, at);
    at += p.length;
  }
  const room = (length + 0xfff) & ~0xfff;
  if (room > size) throw new Failed("the bundle ({size} bytes) does not fit the packages partition", { size: length });
  return [start + size - room, data];
}

function isUsjPort(port) {
  const { usbVendorId: vid, usbProductId: pid } = port.getInfo();
  return vid === ESPRESSIF_USB_VID && pid === USB_SERIAL_JTAG_PID;
}
function logUartValues(b, usj) {
  const values = [];
  if (usj) values.push(["uart", NVS_I8, LOG_UARTS.USB_SERIAL_JTAG]);
  else if ("log_uart" in b) values.push(["uart", NVS_I8, boardCode(LOG_UARTS, "log_uart", b.log_uart)]);
  if ("log_baud" in b) values.push(["baud", NVS_U32, Math.trunc(Number(coreNorm(b.log_baud)))]);
  return values.length ? [...values, ["board", NVS_I8, 1]] : [];
}
function fsHostHeld(b, usj) {
  return usj && boardCode(USB_FS_PINS, "usb_fs_pins", b.usb_fs_pins ?? USB_FS_PINS_BUILD) === USB_FS_PINS["24_25"];
}
function usbHostValues(b, usj) {
  const fs = "usb_fs_pins" in b ? boardCode(USB_FS_PINS, "usb_fs_pins", b.usb_fs_pins) : null;
  const install = fsHostHeld(b, usj) ? USB_FS_PINS.NONE : fs;
  return install === null ? [] : [["fs", NVS_I8, install], ["board", NVS_I8, 1]];
}
function nvsText(ns, values) {
  return values.map(([key, , value]) => `${ns}.${key}=${value}`);
}
function afterInstallText(b, usj) {
  if (!usj) return "";
  const logUart = [...("log_uart" in b ? [] : ["log_uart.uart="]), ...nvsText("log_uart", logUartValues(b, false))];
  const usbHost = usbHostValues(b, false);
  return `[log_uart]\n${logUart.join("\n")}\n` + (usbHost.length ? `[usb_host]\n${nvsText("usb_host", usbHost).join("\n")}\n` : "");
}
function boardCode(codes, key, value) {
  const code = codes[String(value).toUpperCase()];
  if (code === undefined) throw new Failed("board value {key}: {value} is none of {choices}", { key, value, choices: Object.keys(codes).join(", ") });
  return code;
}
function crc32(bytes) {
  let c = 0;
  for (const byte of bytes) {
    c ^= byte;
    for (let k = 0; k < 8; k++) c = c & 1 ? (c >>> 1) ^ 0xedb88320 : c >>> 1;
  }
  return ~c >>> 0;
}
function nvsPage(spaces) {
  const page = new Uint8Array(NVS_PAGE).fill(0xff);
  const view = new DataView(page.buffer);
  view.setUint32(0, 0xfffffffe, true);
  view.setUint32(4, 0, true);
  page[8] = 0xfe;
  view.setUint32(28, crc32(page.subarray(4, 28)), true);
  let entry = 0;
  const put = (ns, type, key, value) => {
    if (entry >= NVS_ENTRIES) throw new Failed("NVS: more board values than one page holds");
    const at = 64 + entry * 32;
    page.fill(0, at + 8, at + 24);
    page.set(new TextEncoder().encode(key).slice(0, 15), at + 8);
    page[at] = ns;
    page[at + 1] = type;
    page[at + 2] = 1;
    page[at + 3] = 0xff;
    if (type === NVS_U32) view.setUint32(at + 24, value, true);
    else if (type === NVS_I8) view.setInt8(at + 24, value);
    else view.setUint8(at + 24, value);
    const covered = new Uint8Array(28);
    covered.set(page.subarray(at, at + 4), 0);
    covered.set(page.subarray(at + 8, at + 32), 4);
    view.setUint32(at + 4, crc32(covered), true);
    page[32 + (entry >> 2)] &= ~(1 << ((entry & 3) * 2));
    entry++;
  };
  spaces.forEach(([name, values], i) => {
    put(0, NVS_U8, name, i + 1);
    for (const [key, type, value] of values) put(i + 1, type, key, value);
  });
  return page;
}
function boardNvsSpaces(b, usj) {
  return [["log_uart", logUartValues(b, usj)], ["usb_host", usbHostValues(b, usj)]].filter(([, values]) => values.length);
}
function boardNvs(b, usj) {
  const spaces = boardNvsSpaces(b, usj);
  return spaces.length ? nvsPage(spaces) : null;
}

function slotsOwnedByBoard(b) {
  const owned = {};
  for (const [slot, spec] of Object.entries(index.rules.slots)) {
    if (spec.board) for (const key of spec.pins) if (spec.board + key in b) owned[spec.board + key] = slot;
    if (spec.board_cs && spec.board_cs in b) owned[spec.board_cs] = slot;
    for (const key of spec.board_keys || []) if (key in b) owned[key] = slot;
  }
  return owned;
}
function pinPathsOf(catalog) {
  return new Set(Object.values(catalog).flat().filter((l) => l.type === "pin").map((l) => l.path));
}
function userPins(pinPaths) {
  const user = {};
  for (const [name, items] of sections) {
    for (const [key, value] of items) {
      const [slot, field] = key.split(".", 2);
      let owner = null;
      if (name.startsWith("package ")) owner = pinPaths.has(key) ? name : null;
      else if (index.rules.slots[slot] && index.rules.slots[slot].pins.includes(field) && index.rules.slots[slot].section === name) owner = slot;
      const n = owner ? gpio(value) : null;
      if (n !== null && n >= 0) (user[n] = user[n] || []).push([owner, key]);
    }
  }
  return user;
}
function chipOf(b) {
  return index.rules.chip_pins[String(b.board_variant || "").toUpperCase()] || null;
}
function logUartNumber(b) {
  const value = (get("log_uart", "log_uart.uart") || "").trim();
  if (value) return /^\d+$/.test(value) ? Number(value) : null;
  return index.rules.log_uarts[String(b.log_uart || "").toUpperCase()] ?? null;
}
function pinHolders(b, pinPaths, skip = null) {
  const held = {};
  const add = (n, text) => (held[n] = held[n] || []).push(text);
  const variant = String(b.board_variant || "").toUpperCase();
  for (const [pin, label] of Object.entries((chipOf(b) || {}).used || {})) add(Number(pin), new Message("the chip's {label}", { label }));
  if (logUartNumber(b) === 0) for (const [role, pin] of Object.entries(index.rules.uart0_pins[variant] || {})) add(pin, new Message("the log UART0 {role}", { role: role.toUpperCase() }));
  if (USB_FS_KEY in b) for (const n of USB_FS_GPIOS[String(b[USB_FS_KEY]).toUpperCase()] || []) add(n, new Message("the USB full-speed port"));
  const user = userPins(pinPaths);
  const userSlots = new Set(Object.values(user).flat().map(([o]) => o));
  if (skip) userSlots.add(skip[0]);
  const owned = slotsOwnedByBoard(b);
  const boardNamed = new Set();
  for (const [key, value] of Object.entries(b)) {
    if (!/^GPIO\d+$/i.test(String(value).trim())) continue;
    const n = gpio(value);
    boardNamed.add(n);
    if (!userSlots.has(owned[key] || "board")) add(n, new Message("the board's {key}", { key }));
  }
  for (const n of index.rules.board_pins[get(FLASHER, "board")] || []) if (!boardNamed.has(n)) add(n, new Message("named in the board file"));
  for (const [n, users] of Object.entries(user))
    for (const [owner, key] of users) if (!skip || owner !== skip[0] || key !== skip[1]) add(Number(n), owner + " " + key);
  return held;
}
function pinProblems(b, catalog) {
  const problems = [];
  const pinPaths = pinPathsOf(catalog);
  const chip = chipOf(b);
  const user = userPins(pinPaths);
  if (Object.keys(user).length && !chip) problems.push(new Message("board_variant {variant}: no pin facts of this chip in the release data", { variant: b.board_variant || new Message("none") }));
  for (const [n, users] of Object.entries(user).sort((x, y) => x[0] - y[0])) {
    for (const [owner, key] of users) {
      if (chip && Number(n) > chip.max) {
        problems.push(new Message("GPIO{pin} ({owner}): the chip has GPIO0..GPIO{max}", { pin: n, owner: owner + " " + key, max: chip.max }));
        continue;
      }
      const holders = pinHolders(b, pinPaths, [owner, key])[n];
      if (holders) problems.push(new Message("GPIO{pin} ({owner}) is used: {holders}", { pin: n, owner: owner + " " + key, holders: joined(holders, "; ") }));
    }
  }
  return problems;
}
function freePins(b, catalog, owner, key, current) {
  const chip = chipOf(b);
  if (!chip) return null;
  const held = pinHolders(b, pinPathsOf(catalog), [owner, key]);
  const pins = [];
  for (let n = 0; n <= chip.max; n++) if (!held[n]) pins.push(n);
  const now = current === undefined ? null : gpio(current);
  if (now !== null && now >= 0 && !pins.includes(now)) pins.push(now);
  return pins.sort((x, y) => x - y);
}
function pinChoices(free, current) {
  const now = current === undefined ? null : gpio(current);
  return free.map((n) => (n === now ? String(current) : "GPIO" + n));
}
function expandersChosen(build, b) {
  const pins = index.rules.expander_pins || {};
  return [...new Set([...coreNames(build, b), ...listedNames()])].filter((name) => pins[name]);
}
function expanderHolders(build, b) {
  const held = {};
  const own = boardPresets(build, b);
  const hold = (value, owner, key) => EXPANDER_PIN.test(String(value ?? "").trim()) && (held[String(value).trim()] ||= []).push([owner, key]);
  for (const [key, value] of Object.entries(b)) hold(value, "board", key);
  for (const name of expandersChosen(build, b)) {
    const levels = get("package " + name, EXPANDER_LEVELS) ?? own[name]?.[EXPANDER_LEVELS] ?? "";
    for (const part of levels.split(",")) if (/^\s*\d+/.test(part)) hold(`${name}:${parseInt(part, 10)}`, "package " + name, EXPANDER_LEVELS);
  }
  for (const name of coreNames(build, b)) {
    for (const line of build.info.core[name]?.options || []) {
      const f = line.split("\t");
      if (f.length >= 5 && f[1] === "pin" && f[4] === "0") hold(f[2], "package " + name, f[0]);
    }
  }
  for (const [name, items] of sections) if (name.startsWith("package ")) for (const [key, value] of items) hold(value, name, key);
  return held;
}
function expanderPins(build, b, owner, key) {
  const held = expanderHolders(build, b);
  return expandersChosen(build, b).flatMap((name) => index.rules.expander_pins[name].map((n) => `${name}:${n}`))
    .filter((pin) => !(held[pin] || []).some(([o, k]) => o !== owner || k !== key));
}
function pinText(build, value) {
  const m = EXPANDER_PIN.exec(value);
  return m ? t("{expander}, pin {pin}", { expander: build.info.titles?.[m[1]] || m[1], pin: m[2] }) : value;
}
function expanderProblems(build, b) {
  const problems = [];
  const chosen = expandersChosen(build, b);
  const held = expanderHolders(build, b);
  for (const [name, items] of sections) {
    if (!name.startsWith("package ")) continue;
    for (const [key, value] of items) {
      const m = EXPANDER_PIN.exec(String(value ?? "").trim());
      if (!m) continue;
      const pin = new Message("{expander}, pin {pin}", { expander: build.info.titles?.[m[1]] || m[1], pin: m[2] });
      const others = held[m[0]].filter(([o, k]) => o !== name || k !== key).map(([o, k]) => `${o} ${k}`);
      if (!chosen.includes(m[1])) problems.push(new Message("{pin} ({owner}): this IO expander is not ticked", { pin, owner: name + " " + key }));
      else if (others.length) problems.push(new Message("{pin} ({owner}) is used: {holders}", { pin, owner: name + " " + key, holders: others.join("; ") }));
    }
  }
  return problems;
}
function interfacesOf(b) {
  return [...("eth_type" in b ? ["ethernet"] : []), ...("hosted_variant" in b ? ["wifi"] : [])];
}
function ip4(text) {
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(text) && text.split(".").every((n) => Number(n) <= 255);
}
function legacyIp(text) {
  const parts = (text || "dhcp").split(",").map((p) => p.trim());
  if (parts[0] !== "static") return { mode: "dhcp" };
  const values = { mode: "manual" };
  index.rules.network.fields.forEach((key, i) => {
    if (parts[i + 1]) values[key] = parts[i + 1];
  });
  return values;
}
function networkSettings() {
  const items = {};
  for (const [name, entries] of sections) if (name === NETWORK) for (const [k, v] of entries) items[k] = v;
  const fields = index.rules.network.fields;
  const ethernet = { enabled: items["ethernet.enabled"] };
  if ("ethernet.ip" in items) Object.assign(ethernet, legacyIp(items["ethernet.ip"]));
  for (const key of ["mode", ...fields]) if ("ethernet." + key in items) ethernet[key] = items["ethernet." + key];
  const numbered = {};
  for (const [key, value] of Object.entries(items)) {
    const m = /^wifi\.(\d+)\.([a-z0-9_]+)$/.exec(key);
    if (m) (numbered[m[1]] = numbered[m[1]] || {})[m[2]] = value;
  }
  const networks = [];
  if (items["wifi.ssid"])
    networks.push({ ssid: items["wifi.ssid"], password: items["wifi.password"] || "", hidden: items["wifi.hidden"] || "0", ...legacyIp(items["wifi.ip"]) });
  for (const n of Object.keys(numbered).map(Number).sort((x, y) => x - y)) networks.push(numbered[n]);
  return {
    priority: (items.priority || "").split(",").map((p) => p.trim()).filter(Boolean),
    ethernet,
    wifi: { enabled: items["wifi.enabled"], networks },
  };
}
function networkStore(net, present) {
  const fields = index.rules.network.fields;
  const items = [];
  const filled = (v) => v !== undefined && v !== null && v !== "";
  const priority = net.priority.filter((p) => present.includes(p));
  if (priority.length) items.push(["priority", priority.join(",")]);
  const ethManual = net.ethernet.mode === "manual";
  if (present.includes("ethernet"))
    for (const key of ["enabled", "mode", ...fields])
      if (filled(net.ethernet[key]) && (ethManual || !fields.includes(key))) items.push(["ethernet." + key, net.ethernet[key]]);
  if (present.includes("wifi") && filled(net.wifi.enabled)) items.push(["wifi.enabled", net.wifi.enabled]);
  if (present.includes("wifi")) net.wifi.networks.forEach((w, i) => {
    const manual = w.mode === "manual";
    for (const key of ["ssid", "password", "hidden", "mode", ...fields])
      if (filled(w[key]) && (manual || !fields.includes(key))) items.push([`wifi.${i + 1}.${key}`, w[key]]);
  });
  sections = sections.filter(([name]) => name !== NETWORK);
  if (items.length) sections.push([NETWORK, items]);
}
function addressingProblems(label, values) {
  const mode = values.mode || "dhcp";
  if (!index.rules.network.modes.includes(mode)) return [new Message("{label} mode={mode}: dhcp or manual", { label, mode })];
  if (mode === "dhcp") return [];
  const out = index.rules.network.required.filter((k) => !values[k]).map((k) => new Message("{label} {key}: needed for a manual address", { label, key: k }));
  for (const k of index.rules.network.fields) if (values[k] && !ip4(values[k])) out.push(new Message("{label} {key}={value}: no IPv4 address", { label, key: k, value: values[k] }));
  return out;
}
function networkProblems(b, savedMax) {
  const problems = [];
  const present = interfacesOf(b);
  const net = networkSettings();
  const rules = index.rules.network;
  for (const name of net.priority) if (!present.includes(name)) problems.push(new Message("network priority: the board has no {name} (it has {present})", { name, present: present.join(", ") || new Message("none") }));
  if (new Set(net.priority).size !== net.priority.length) problems.push(new Message("network priority: an adapter is named twice"));
  const used = {
    ethernet: Object.values(net.ethernet).some((v) => v !== undefined && v !== null && v !== ""),
    wifi: (net.wifi.enabled !== undefined && net.wifi.enabled !== "") || net.wifi.networks.length > 0,
  };
  for (const name of ["ethernet", "wifi"]) if (used[name] && !present.includes(name)) problems.push(new Message("network {name}: the board has no {name} adapter", { name }));
  for (const [name, on] of [["ethernet", net.ethernet.enabled], ["wifi", net.wifi.enabled]])
    if (on !== undefined && on !== "" && !(on in ON_OFF)) problems.push(new Message("network {name}.enabled={value}: 1 or 0", { name, value: on }));
  problems.push(...addressingProblems("network ethernet", net.ethernet));
  const seen = new Set();
  net.wifi.networks.forEach((w, i) => {
    const label = `network wifi.${i + 1}`;
    const ssid = w.ssid || "";
    if (!ssid) problems.push(new Message("{label} ssid: needed", { label }));
    else if (new TextEncoder().encode(ssid).length > rules.ssid_max) problems.push(new Message("{label} ssid: at most {max} bytes", { label, max: rules.ssid_max }));
    else if (seen.has(ssid)) problems.push(new Message("{label} ssid {ssid}: listed twice (the panel keeps one entry per SSID)", { label, ssid }));
    seen.add(ssid);
    if (new TextEncoder().encode(w.password || "").length > rules.password_max) problems.push(new Message("{label} password: at most {max} bytes", { label, max: rules.password_max }));
    if (!["0", "1"].includes(w.hidden || "0")) problems.push(new Message("{label} hidden={value}: 1 or 0", { label, value: w.hidden }));
    problems.push(...addressingProblems(label, w));
  });
  if (savedMax !== null && savedMax !== undefined && net.wifi.networks.length > savedMax)
    problems.push(new Message("network wifi: {count} networks, the build keeps {max} (wifi saved_networks)", { count: net.wifi.networks.length, max: savedMax }));
  return problems;
}
function comboDisplays() {
  return index.rules.displays?.combo || {};
}
function displayChoices(build) {
  const combos = comboDisplays();
  return Object.keys(build.info.displays).filter((m) => !(m.toUpperCase() in combos)).sort();
}
function comboText(entry) {
  return entry.board ? new Message("the combo board {board} (board + display in one product; pick that board)", { board: entry.board }) : new Message("the combo product {product} (board + display in one product, no board file yet)", { product: entry.product });
}
function displayProblems(build) {
  const combo = ownBoard().display_model;
  const chosen = get(FLASHER, "display");
  if (combo) {
    if (chosen && chosen !== combo) return [new Message("display {model}: the board is a board + display combo with {combo}, its display is fixed", { model: chosen, combo })];
    return combo in build.info.displays ? [] : [new Message("display {model}: the build has no model package for it", { model: combo })];
  }
  const offered = displayChoices(build);
  if (!chosen) return [new Message("display: the board has no display of its own, choose one of the build's displays ({displays})", { displays: displaysSorted(offered).map(displayName).join(", ") || new Message("none") })];
  const entry = comboDisplays()[chosen.toUpperCase()];
  if (entry) return [new Message("display {model}: the display of {combo}, not offered for a board without a display (the build's displays for it: {displays})", { model: chosen, combo: comboText(entry), displays: offered.join(", ") || new Message("none") })];
  return chosen in build.info.displays ? [] : [new Message("display {model}: the build has no model package for it", { model: chosen })];
}
function languageOf(build) {
  const languages = build.info.languages;
  const code = get(FLASHER, LANGUAGE);
  if (code) return languages.find((l) => l.code === code) || null;
  if (way === WAY_PANEL) return null;
  const offered = shownBuild()?.info.languages.some((l) => l.code === pageLanguage);
  return (offered && languages.find((l) => l.code === pageLanguage)) || languages.find((l) => !l.file) || null;
}
function languageOption(build) {
  for (const [pkg, lines] of Object.entries(build.info.catalog)) {
    const line = lines.find((l) => l.type === "string" && LANGUAGE_PATH.test(l.path) && PATH_OPTION.test(l.path));
    if (line) return { pkg, path: line.path };
  }
  return null;
}
function languageFolder(build, b) {
  const option = languageFor(build, b)?.file ? languageOption(build) : null;
  if (!option) return null;
  const storages = storagesOf(build, b);
  if (!storages.length) return { ...option, value: "", storage: null, driver: null };
  const value = get("package " + option.pkg, option.path) || (storeOf(build, b)?.mount || storages[0].mount) + "/" + LANGUAGE_DEFAULT;
  const [storage] = splitPath(value, storages);
  const driver = storage?.pkg && !coreNames(build, b).includes(storage.pkg) ? storage.pkg : null;
  return { ...option, value, storage, driver };
}
function languagePlace(build, b) {
  const folder = languageFolder(build, b);
  if (folder?.driver && !defaultRepoOn()) return { ...folder, value: "", storage: null, driver: null };
  if (!folder?.storage) return folder;
  const nvs = !folder.storage.pkg || (!!folder.driver && boardHasC6(b) && c6Choice() === "stock");
  return nvs ? { ...folder, driver: null, nvs } : folder;
}
function languageFits(build, b) {
  const option = languageOption(build);
  return !option || coreNames(build, b).includes(option.pkg);
}
function languageFor(build, b) {
  return languageFits(build, b) ? languageOf(build) : null;
}
function languageProblems(build, b) {
  const languages = build.info.languages;
  const code = get(FLASHER, LANGUAGE);
  if (!languages.length && code && code !== KEY_LANGUAGE) return [new Message("Panel language {code}: the build {name} has no languages (step {step})", { code, name: build.name, step: stepTitles()[0] })];
  if (!languages.length || languageOf(build) || !languageFits(build, b)) return [];
  if (way === WAY_PANEL && !code) return [new Message("Panel language: choose the one that was chosen when P4NOS was installed (step {step})", { step: stepTitles()[0] })];
  return [new Message("Panel language {code}: this build has {languages} (step {step})", { code, languages: languages.map((l) => l.name).join(", "), step: stepTitles()[0] })];
}
function languageSection(page, build) {
  const languages = build.info.languages;
  const problems = languages.length ? [] : languageProblems(build, board());
  if (!languages.length && !problems.length) return;
  head(page, t("Panel language"));
  if (problems.length) {
    note(page, shown(problems), "error");
    button(page, t("Remove"), () => (set(FLASHER, LANGUAGE, null), render()));
    return;
  }
  if (!languageFits(build, board())) {
    note(page, t("The panel language needs a display: choose the board and its display first."));
    return;
  }
  note(page, way === WAY_PANEL ? t("The language you chose when P4NOS was installed. The panel compares it and refuses a file that does not match. The language it shows now stays.")
    : way === WAY_ESPHOME ? t("The language of the panel's screen and web page. You can change it later on the panel under Settings > Language.")
    : t("The language of the panel's screen and web page. It is loaded onto the panel with the flash and shows before the packages are installed. You can change it later on the panel under Settings > Language."));
  const items = languages.map((l) => ({
    value: l.code, title: l.name, detail: l.file ? t("translation for this build") : t("built into the firmware"),
    tags: l.file ? [l.missing ? t("missing texts are shown in English") : t("complete")] : [],
  }));
  cardGrid(page, t("Panel language"), items, languageOf(build)?.code, (v) => (set(FLASHER, LANGUAGE, v), render()));
}
function cameraSection(page) {
  const spec = index.rules.core?.[CSI_CAMERA];
  if (!spec || coreWhen(spec, board(true)) === null) return;
  head(page, t("Built-in camera"));
  note(page, t("Is its package installed on the panel?"));
  cardGrid(page, t("Built-in camera"), [
    { value: "on", title: t("Installed"), detail: t("as it comes with the installation"), tags: [] },
    { value: "off", title: t("Not installed"), detail: t("you have removed it"), tags: [] },
  ], get(FLASHER, "camera") === "off" ? "off" : "on", (v) => (set(FLASHER, "camera", v === "off" ? v : null), render()));
}
function addressProblems(catalog, b) {
  const problems = [];
  const own = audioNames(b);
  const selected = (get("packages", "list") || "").split(",").map((x) => x.trim())
    .filter((x) => x && !x.endsWith("~")).map((x) => x.replace(/!$/, "").replace(/-/g, "_")).filter((x) => !own.includes(x));
  for (const pkg of selected) {
    const entry = sections.find(([name]) => name === "package " + pkg);
    const given = new Set((entry ? entry[1] : []).filter(([, v]) => String(v ?? "").trim() !== "").map(([k]) => k));
    for (const line of catalog[pkg] || []) {
      if (mustSet(line) && !given.has(line.path))
        problems.push(new Message("[package {name}] {option}: needed (set at install, no preset)", { name: pkg, option: line.path }));
    }
  }
  return problems;
}
function mustSet(line) {
  return line.basic && line.type !== "pin" && line.default === "?" && !line.path.endsWith(".inverted");
}
function securityOption(line) {
  return line.type === "secret" || /\.(username|user)$/.test(line.path);
}
function checkAll(build, withC6 = true) {
  const problems = [];
  const b = board();
  if (!get(FLASHER, "board") || !index.boards[get(FLASHER, "board")]) problems.push(new Message("no board chosen"));
  else problems.push(...storageProblems(build, b));
  for (const [key, limit, onOff] of index.rules.identity) {
    const v = get("identity", key);
    if (v === undefined) continue;
    if (v.length > limit) problems.push(new Message("identity {key}: at most {max} characters", { key, max: limit }));
    if (onOff && !["", "on", "off"].includes(v)) problems.push(new Message("identity {key}: on or off", { key }));
    if (key === "ap_pw" && v && v.length < 8) problems.push(new Message("identity ap_pw: at least 8 characters"));
  }
  const catalog = build.info.catalog;
  for (const [name, items] of sections) {
    if (!name.startsWith("package ")) continue;
    const pkg = name.slice(8);
    const known = Object.fromEntries((catalog[pkg] || []).map((l) => [l.path, l]));
    for (const [key, value] of items) {
      if (key === FEATURES_PATH) continue;
      const line = known[key];
      if (!line) problems.push(new Message("[{section}] {option}: the build's {name} package has no such runtime option", { section: name, option: key, name: pkg }));
      else if ((line.type === "enum" || line.type === "bool") && line.choices && !line.choices.split(",").includes(value))
        problems.push(new Message("[{section}] {option}={value}: one of {choices}", { section: name, option: key, value, choices: line.choices }));
    }
  }
  problems.push(...addressProblems(catalog, b));
  problems.push(...pinProblems(b, catalog));
  problems.push(...expanderProblems(build, b));
  if (way !== WAY_PANEL) problems.push(...displayPinProblems(build));
  problems.push(...flashProblems(b));
  problems.push(...sdBoardProblems(b));
  problems.push(...busProblems(build, b));
  problems.push(...sdProblems(build, b));
  problems.push(...cameraProblems(build, b));
  problems.push(...exclusiveProblems(build, b));
  problems.push(...hardwareBusProblems(build, b));
  problems.push(...hostedBoardProblems(b));
  problems.push(...hostedBusProblems(build, b));
  if (withC6) problems.push(...c6Problems(b));
  problems.push(...networkProblems(b, build.info.wifi_saved_max));
  const installable = new Set(build.info.installable);
  for (const n of (get("packages", "list") || "").split(",").map((x) => x.trim().replace(/[!~]+$/, "").replace(/-/g, "_")).filter((x) => x && x !== "*"))
    if (!installable.has(n)) problems.push(new Message("packages list: the build has no package {name}", { name: n }));
  if (index.boards[get(FLASHER, "board")]) problems.push(...displayProblems(build));
  if (b.lvgl_rotation && !ROTATIONS.includes(String(b.lvgl_rotation))) problems.push(new Message("rotation {value}: one of {choices}", { value: b.lvgl_rotation, choices: ROTATIONS.join(", ") }));
  problems.push(...languageProblems(build, b));
  problems.push(...sourceProblems());
  return problems;
}
function staticArgs(values) {
  if ((values.mode || "dhcp") !== "manual") return ["dhcp"];
  const args = ["static", ...index.rules.network.fields.map((k) => values[k] || "")];
  while (args[args.length - 1] === "") args.pop();
  return args;
}
function networkRpcs(b, saveOnly = false) {
  const present = interfacesOf(b);
  const net = networkSettings();
  const calls = [];
  const priority = net.priority.filter((p) => present.includes(p));
  if (priority.length > 1) calls.push({ label: "priority " + priority.join(","), rpc: 0x81, args: priority, answer: 0x81, ms: 4000 });
  for (const [name, on] of [["ethernet", net.ethernet.enabled], ["wifi", net.wifi.enabled]])
    if (present.includes(name) && on in ON_OFF) calls.push({ label: `${name} ${ON_OFF[on] === "1" ? "on" : "off"}`, rpc: 0x82, args: [name, ON_OFF[on]], answer: 0x82, ms: 4000 });
  if (present.includes("ethernet") && net.ethernet.mode) {
    const args = staticArgs(net.ethernet);
    calls.push({ label: "ethernet " + args[0], rpc: 0x83, args, answer: 0x83, ms: 4000 });
  }
  if (!present.includes("wifi")) return calls;
  const connect = ON_OFF[net.wifi.enabled || "1"] === "1";
  net.wifi.networks.forEach((w, i) => {
    const args = staticArgs(w);
    const ssid = w.ssid || "";
    if (i === 0 && connect && !saveOnly) {
      calls.push({ label: `wifi ${ssid} (${args[0]}, connect)`, rpc: 0x84, args: [ssid, w.password || "", w.hidden === "1" ? "1" : "0", ...args], answer: 0x01, ms: 100000, secret: 1 });
      return;
    }
    const manual = args[0] === "static";
    const pick = (k) => (manual ? w[k] || "" : "");
    calls.push({
      label: `wifi ${ssid} (${args[0]}, saved)`, command: index.rules.network.save_command, ms: ANSWER_MS,
      data: { ssid, password: w.password || "", hidden: w.hidden === "1", static_ip: pick("address"), subnet: pick("subnet"), gateway: pick("gateway"), dns1: pick("dns1"), dns2: pick("dns2") },
    });
  });
  return calls;
}
function callText(c) {
  if (c.rpc !== undefined) return `RPC 0x${c.rpc.toString(16)} ${c.label}: ` + c.args.map((a, i) => (i === c.secret && a ? "***" : a)).join(",");
  return `command ${c.command} ${c.label}: ` + JSON.stringify({ ...c.data, password: c.data.password ? "***" : "" });
}

function improvFrame(code, strings) {
  const encoded = strings.map((s) => new TextEncoder().encode(s));
  if (encoded.reduce((n, e) => n + e.length + 1, 0) + 2 > FRAME_MAX) throw new Failed("RPC {code} does not fit one frame", { code: "0x" + code.toString(16) });
  const payload = [];
  for (const e of encoded) payload.push(e.length, ...e);
  const data = [code, payload.length, ...payload];
  const frame = [...HEADER, 1, 0x03, data.length, ...data];
  let sum = 0;
  for (const x of frame) sum = (sum + x) & 0xff;
  return new Uint8Array([...frame, sum, 0x0a]);
}

class Link {
  constructor(port) {
    this.port = port;
    this.buffer = [];
    this.pending = [];
    this.waiter = null;
    this.lines = [];
    this.listeners = [];
    this.watch = null;
    this.watchResolve = null;
    this.reader = port.readable.getReader();
    this.reading = this.readLoop();
  }
  async readLoop() {
    for (;;) {
      let result;
      try {
        result = await this.reader.read();
      } catch (err) {
        if (!READ_AGAIN.includes(err?.name) || !this.port.readable) return;
        this.reader.releaseLock();
        this.reader = this.port.readable.getReader();
        continue;
      }
      if (result.done) return;
      for (const b of result.value) this.buffer.push(b);
      this.parse();
    }
  }
  text(bytes) {
    for (const b of bytes) {
      if (b === 0x0a) {
        const line = new TextDecoder().decode(new Uint8Array(this.pending)).replace(/\r$/, "").replace(/\x1b\[[0-9;]*m/g, "");
        this.pending = [];
        this.lines.push(line);
        log("| " + line);
        for (const listener of [...this.listeners]) listener(line);
        if (this.watch && this.watch.test(line) && this.watchResolve) {
          const r = this.watchResolve;
          this.watchResolve = null;
          r(line);
        }
      } else this.pending.push(b);
    }
  }
  headerTail() {
    for (let n = Math.min(this.buffer.length, HEADER.length - 1); n > 0; n--) {
      if (this.buffer.slice(-n).every((x, i) => x === HEADER[i])) return n;
    }
    return 0;
  }
  parse() {
    for (;;) {
      let start = -1;
      for (let i = 0; i + HEADER.length <= this.buffer.length; i++) {
        if (HEADER.every((x, k) => this.buffer[i + k] === x)) {
          start = i;
          break;
        }
      }
      if (start < 0) {
        const keep = this.headerTail();
        if (this.buffer.length > keep) this.text(this.buffer.splice(0, this.buffer.length - keep));
        return;
      }
      if (start > 0) this.text(this.buffer.splice(0, start));
      if (this.buffer.length > 6 && this.buffer[6] !== 1) {
        this.text(this.buffer.splice(0, 1));
        continue;
      }
      if (this.buffer.length < 9 || this.buffer.length < 10 + this.buffer[8]) return;
      const length = this.buffer[8];
      const frame = this.buffer.slice(0, 10 + length);
      let sum = 0;
      for (let i = 0; i < 9 + length; i++) sum = (sum + frame[i]) & 0xff;
      if (sum !== frame[9 + length]) {
        this.text(this.buffer.splice(0, 1));
        continue;
      }
      this.buffer.splice(0, 10 + length);
      const kind = frame[7];
      const data = frame.slice(9, 9 + length);
      if (kind === 0x02 && data[0] && this.waiter) this.waiter.reject(new Failed("device error: {error}", { error: improvErrors()[data[0]] || data[0] }));
      if (kind === 0x04 && data.length >= 2 && this.waiter && data[0] === this.waiter.code) {
        const strings = [];
        let pos = 2;
        const end = Math.min(data.length, 2 + data[1]);
        while (pos < end) {
          const n = data[pos];
          strings.push(new Uint8Array(data.slice(pos + 1, pos + 1 + n)));
          pos += 1 + n;
        }
        this.waiter.resolve(strings);
      }
    }
  }
  async write(bytes) {
    const writer = this.port.writable.getWriter();
    try {
      await writer.write(bytes);
    } finally {
      writer.releaseLock();
    }
  }
  frame(code, ms) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => done(new Failed("no answer from the device")), ms);
      const done = (err, value) => {
        clearTimeout(timer);
        this.waiter = null;
        if (err) reject(err);
        else resolve(value);
      };
      this.waiter = { code, resolve: (v) => done(null, v), reject: (e) => done(e) };
    });
  }
  async request(code, strings, answer, ms) {
    const wait = this.frame(answer, ms);
    await this.write(improvFrame(code, strings));
    return wait;
  }
  async command(name, data, ms = ANSWER_MS) {
    const text = JSON.stringify(data);
    let sent = false;
    let answer;
    try {
      await this.request(COMMAND_BEGIN, [name, String(text.length)], COMMAND_BEGIN, FRAME_MS);
      for (let i = 0; i < text.length; i += COMMAND_PIECE) await this.request(COMMAND_ARGS, [text.slice(i, i + COMMAND_PIECE)], COMMAND_ARGS, FRAME_MS);
      sent = true;
      const first = await this.request(COMMAND_RUN, [], COMMAND_RUN, ms);
      const total = Number(new TextDecoder().decode(first[0]));
      const parts = [first[1]];
      let have = first[1].length;
      while (have < total) {
        const piece = (await this.request(COMMAND_READ, [String(have)], COMMAND_READ, FRAME_MS))[1];
        if (!piece.length) throw new Failed("the answer ends at {have} of {total} bytes", { have, total });
        parts.push(piece);
        have += piece.length;
      }
      const all = new Uint8Array(have);
      let at = 0;
      for (const p of parts) {
        all.set(p, at);
        at += p.length;
      }
      answer = new TextDecoder().decode(all.slice(0, total));
    } catch (err) {
      if (!sent) throw new Skipped("{command}: {error}", { command: name, error: err });
      return [false, String(err.message || err), null];
    }
    let json;
    try {
      json = JSON.parse(answer);
    } catch {
      return [false, "no JSON answer", null];
    }
    const ok = !!json.success;
    const error = String(json.error || "");
    if (!ok && ABSENT.includes(error)) throw new Skipped("no command {command}", { command: name });
    return [ok, error, json.data];
  }
  expect(pattern) {
    this.watch = pattern;
    return new Promise((resolve) => (this.watchResolve = resolve));
  }
  async close() {
    try {
      await this.reader.cancel();
    } catch {}
    try {
      this.reader.releaseLock();
    } catch {}
  }
}

function withTimeout(promise, ms) {
  return Promise.race([promise, sleep(ms).then(() => null)]);
}

async function repoFetch(path, options = {}) {
  const r = await fetch(source.builds + path, { cache: "no-store", ...options });
  if (!r.ok && r.status !== 206) throw new Error(source.builds + path + ": " + r.status);
  return r;
}
async function imageHeader(name) {
  try {
    const r = await repoFetch(name + "/" + FIRMWARE, { headers: { Range: `bytes=0-${HEADER_BYTES - 1}` } });
    return new Uint8Array(await r.arrayBuffer()).slice(0, HEADER_BYTES);
  } catch {
    const r = await repoFetch(name + "/" + FIRMWARE);
    return new Uint8Array(await r.arrayBuffer()).slice(0, HEADER_BYTES);
  }
}
async function checkedBytes(name, meta, rel) {
  const data = new Uint8Array(await (await repoFetch(name + "/" + rel)).arrayBuffer());
  const want = meta.files?.[rel];
  if (want && (data.length !== want.size || (await sha256Hex(data)) !== want.sha256))
    throw new Failed("{file}: not the file {info} names (the builds repository is being updated; reload the page in a few minutes)", { file: name + "/" + rel, info: BUILD_INFO });
  return data;
}
async function loadBuild(name) {
  if (builds[name]) return builds[name];
  const meta = await repoFetch(name + "/" + BUILD_INFO).then((r) => r.json());
  const [manifestBytes, treeBytes, header] = await Promise.all([
    checkedBytes(name, meta, MANIFEST), checkedBytes(name, meta, TREE), imageHeader(name)]);
  const manifest = JSON.parse(new TextDecoder().decode(manifestBytes));
  const tree = new TextDecoder().decode(treeBytes);
  const info = buildInfo(name, { manifest, tree, header, listing: listingOf(meta), wifiSavedMax: meta.wifi_saved_max ?? null, chipRevision: meta.chip_revision, languages: meta.languages ?? [] }, index.rules);
  builds[name] = { name, info, tree, meta };
  return builds[name];
}
async function buildBytes(build, rel) {
  return checkedBytes(build.name, build.meta, rel);
}

function diskNeedOf(images) {
  return images.reduce((n, [, i]) => n + Math.ceil(i.length / RAMDISK_BLOCK) * RAMDISK_BLOCK + RAMDISK_BLOCK, 0);
}
function setupLine(command, data) {
  return `${command}\t${JSON.stringify(data)}\n`;
}
function setupDisk(store) {
  return setupLine("package_disk_forget", { path: store.path })
    + setupLine("package_disk_create", { path: store.path, size_mb: String(store.sizeMb) })
    + setupLine("package_default_store", { store: store.path });
}
function updateSetup(build, b, names, options, language) {
  const [audioSections, audioNames] = boardAudio(b, build, true, names);
  const audio = [audioSections, audioNames, names.filter((name) => name in (index.rules.board_audio || {}))];
  const texts = [boardBusesText(b, false), boardPinsText(b, build.info.catalog), boardOnlyText(), deviceText(audio, names, featureSelections(build, b), language?.folder), coreOptionsText(b, names, options)[0]];
  const download = get(STORAGE, "download");
  const store = storeOf(build, b);
  if (!store) throw new Failed("package store: {store}: its storage is not there", { store: storeTitles()[storeKey()] || storeKey() });
  const rules = index.rules.packages;
  const repo = !!rules?.repository && defaultRepoOn();
  let out = texts.filter(Boolean).map((text) => setupLine("settings_import", { path: "", format: "kv", text, reboot: false })).join("");
  if (download) out += setupLine("package_download_folder", { folder: download });
  out += setupLine("package_download_override", { enabled: !!download, keep: !!download }) + "-\n";
  if (language) out += setupLine(LANGUAGE_COMMAND, { path: language.path, nvs: true });
  for (const c of networkRpcs(b, true))
    out += c.rpc !== undefined ? "improv\t" + [...improvFrame(c.rpc, c.args)].map((x) => x.toString(16).padStart(2, "0")).join("") + "\n" : setupLine(c.command, c.data);
  out += store.path && !store.driver ? setupDisk(store) : setupLine("package_default_store", { store: "0" });
  if (repo) {
    const { name, url, public_key } = rules.repository;
    out += setupLine(rules.repository_command, { name, url, public_key });
    if (store.driver) out += setupLine(rules.restore_command, { names: store.driver }) + setupDisk(store);
  }
  const folder = gamesFolder();
  return out + (folder ? setupLine("package_install_dir", { folder }) : "");
}
async function updateFile(build, b) {
  const [names, options] = corePlan(b, build);
  const missing = names.filter((name) => !build.info.files[name]);
  if (missing.length) throw new Failed("no package file in the build: {names}", { names: missing.join(", ") });
  const chosen = languageFor(build, b);
  const language = chosen?.file ? { path: RAMDISK_FOLDER + chosen.file + ".yaml", folder: languagePlace(build, b) } : null;
  const setup = updateSetup(build, b, names, options, language);
  const [c6] = await c6Files(b);
  const firmware = await buildBytes(build, FIRMWARE);
  if (!new TextDecoder("latin1").decode(firmware).includes(UPDATE_COMMAND)) throw new Failed("the firmware has no command {command}", { command: UPDATE_COMMAND });
  const table = await buildBytes(build, TABLE);
  const images = [];
  for (const name of names) images.push([name, await buildBytes(build, PACKAGES + "/" + build.info.files[name])]);
  images.push(...c6);
  if (language) images.push([chosen.file + ".yaml", await buildBytes(build, LANGUAGE_FOLDER + chosen.file + ".yaml")]);
  return updateFileOf({
    setup, id: build.info.firmware_id, min: build.info.min, max: build.info.max, firmware, table,
    tree: new TextEncoder().encode(build.tree), names, bundle: bundleOf(partitionTable(table), images)?.[1], diskNeed: diskNeedOf(images),
  });
}

async function plan(build, b, usj = false) {
  const [names, options] = corePlan(b, build);
  const [optionsText, notes] = coreOptionsText(b, names, options);
  const [audioSections, audioNames, audioNotes] = boardAudio(b, build, true, names);
  for (const n of [...notes, ...audioNotes]) log(n);
  const tableBytes = await buildBytes(build, TABLE);
  const table = partitionTable(tableBytes);
  const app = table["app:factory"] || table["app:ota_0"];
  if (!app) throw new Failed("no app partition in the partition table");
  const factory = await buildBytes(build, FACTORY);
  if (factory[BOOTLOADER] !== APP_MAGIC) throw new Failed("the build's factory image has no bootloader at {address}", { address: "0x2000" });
  const bootloader = factory.slice(BOOTLOADER, PARTITION_TABLE);
  const images = [];
  for (const name of names) if (build.info.files[name]) images.push([name, await buildBytes(build, PACKAGES + "/" + build.info.files[name])]);
  const [c6, c6Version] = await c6Files(b);
  if (c6.length && !images.length) throw new Failed("plan: the C6 firmware travels in the corepackage bundle, and this board has no corepackage");
  if (c6.length) log(`[plan] C6 firmware ${c6Version} in the bundle: ` + c6.map(([name, data]) => `${name} (${data.length} bytes)`).join(", "));
  const language = languageFor(build, b);
  const languageFile = language?.file ? [[language.file + ".yaml", await buildBytes(build, LANGUAGE_FOLDER + language.file + ".yaml")]] : [];
  if (languageFile.length && !images.length) throw new Failed("plan: the panel language travels in the corepackage bundle, and this board has no corepackage");
  if (languageFile.length) log(`[plan] panel language ${language.code} in the bundle: ${languageFile[0][0]} (${languageFile[0][1].length} bytes)` + (names.includes(language.font) ? `, font package ${language.font}` : ""));
  const extra = [...c6, ...languageFile];
  const bundle = bundleOf(table, [...images, ...extra]);
  const nvsData = boardNvs(b, usj);
  if (nvsData && !table["name:nvs"]) throw new Failed("the build's partition table has no nvs partition for the board values");
  return {
    nvs: nvsData ? [table["name:nvs"][0], nvsData] : null,
    nvsNames: boardNvsSpaces(b, usj).map(([ns, values]) => ns + " " + nvsText(ns, values).join(" ")).join(", "),
    app: app[0], bootloader, table: tableBytes, image: await buildBytes(build, FIRMWARE),
    names: names.join(",") || CORE_NONE, list: names, images, total: [...images, ...extra].reduce((n, [, i]) => n + i.length, 0),
    c6, c6Version, language: languageFile.length ? { name: language.name, code: language.code, file: languageFile[0][0], path: RAMDISK_FOLDER + languageFile[0][0], folder: languagePlace(build, b) } : null,
    diskNeed: diskNeedOf([...images, ...extra]),
    options: optionsText, buses: boardBusesText(b, usj), boardPins: boardPinsText(b, build.info.catalog), bundle, tree: names.length ? build.tree : "",
    audio: [audioSections, audioNames, names.filter((name) => name in (index.rules.board_audio || {}))],
  };
}

function lineWatch(link, match) {
  let wake = null;
  const seen = new Promise((resolve) => (wake = resolve));
  const watch = (line) => {
    if (match(line)) wake(line);
  };
  link.listeners.push(watch);
  return {
    seen,
    stop: () => {
      const at = link.listeners.indexOf(watch);
      if (at >= 0) link.listeners.splice(at, 1);
    },
  };
}
async function storeCall(link, command, data) {
  let ok, error;
  try {
    [ok, error] = await link.command(command, data);
  } catch (err) {
    throw new Failed("{command}: {error}", { command, error: noCommand(command, err) });
  }
  log(`[store] ${command} ${JSON.stringify(data)}: ${ok ? "ok" : error}`);
  return [ok, error];
}
async function storeDefault(link, store) {
  const [ok, error] = await storeCall(link, "package_default_store", { store: String(store) });
  if (!ok) throw new Failed("{command}: {error}", { command: "package_default_store", error });
}
async function storeDefaultDisk(link, path) {
  const wanted = `${STORE_DEFAULT_LINE}${path} by default`;
  for (const number of DISK_STORES) {
    const named = lineWatch(link, (line) => line.includes(STORE_DEFAULT_LINE));
    try {
      const [ok] = await storeCall(link, "package_default_store", { store: String(number) });
      if (!ok) continue;
      const line = await withTimeout(named.seen, FRAME_MS);
      if (line && line.includes(wanted)) return;
    } finally {
      named.stop();
    }
  }
  throw new Failed("package_default_store: no store of {stores} is the package disk {path} (no '{line}' line)", { stores: DISK_STORES.join(", "), path, line: wanted });
}
async function diskForget(link, path) {
  const command = "package_disk_forget";
  const deadline = Date.now() + DISK_MS;
  let error = "";
  for (let attempt = 0; attempt < DISK_TRIES && Date.now() <= deadline; attempt++) {
    let ok;
    try {
      [ok, error] = await link.command(command, { path });
    } catch (err) {
      if (!(err instanceof Skipped) || !FORGET_RETRY.some((mark) => String(err.message).includes(mark))) throw new Failed("{command}: {error}", { command, error: noCommand(command, err) });
      ok = false;
      error = String(err.message);
    }
    log(`[store] ${command} ${JSON.stringify({ path })}: ${ok ? "ok" : error}`);
    if (ok || error.includes(FORGET_NONE)) return;
    if (!FORGET_RETRY.some((mark) => error.toLowerCase().includes(mark))) throw new Failed("{command}: {error}", { command, error });
  }
  throw new Failed("{command}: {error} (the panel stayed busy)", { command, error: error || new Message("no try") });
}
async function diskCreate(link, store, retry) {
  const deadline = Date.now() + DISK_MS;
  const waits = (text) => DISK_RETRY.some((mark) => text.toLowerCase().includes(mark));
  for (;;) {
    await diskForget(link, store.path);
    const [ok, error] = await storeCall(link, "package_disk_create", { path: store.path, size_mb: String(store.sizeMb) });
    if (ok) return;
    if (!retry || !waits(error) || Date.now() > deadline) throw new Failed("{command}: {error}", { command: "package_disk_create", error });
    log("[store] the storage is not ready; next try at the panel's next line");
    const next = lineWatch(link, (line) => !waits(line) && !line.includes(FORGET_NONE));
    try {
      await withTimeout(next.seen, Math.max(0, deadline - Date.now()));
    } finally {
      next.stop();
    }
  }
}
async function storeDisk(link, store, retry) {
  const opened = `Package disk ${store.path}: `;
  const disk = lineWatch(link, (line) => line.includes(opened) || line.includes(`${store.path}: ${DISK_FAILED}`));
  try {
    status(t("package store: the panel creates {path} ({size} MB)", { path: store.path, size: store.sizeMb }));
    await diskCreate(link, store, retry);
    const line = await withTimeout(disk.seen, DISK_MS);
    if (!line) throw new Failed("package disk {path}: no '{line}' line within {seconds} s", { path: store.path, line: opened.trim(), seconds: DISK_MS / 1000 });
    if (!line.includes(opened)) throw new Failed("package disk: {error}", { error: line.replace(/^.*?\]: /, "") });
    log("[store] package disk " + store.path + " is open");
    status(t("package store: {path} is open", { path: store.path }));
  } finally {
    disk.stop();
  }
  await storeDefaultDisk(link, store.path);
}
async function installDir(link) {
  const folder = gamesFolder();
  if (!folder) return;
  const [ok, error] = await storeCall(link, "package_install_dir", { folder });
  if (!ok) throw new Failed("{command}: {error}", { command: "package_install_dir", error });
}

function reconnectClick(ids) {
  status(t("The board restarted and its USB port went away: click Reconnect and choose the port again ({port}).", { port: ids }), "busy");
  return new Promise((resolve) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "small-button";
    button.textContent = t("Reconnect");
    button.addEventListener("click", () => {
      button.remove();
      resolve();
    }, { once: true });
    $("status").append(" ", button);
  });
}
async function reconnectPort(old) {
  const { usbVendorId: vid, usbProductId: pid } = old.getInfo();
  const ids = portIds(old);
  log(`[port] ${ids} went away at the restart: choose it again with Reconnect`);
  try {
    await old.close();
  } catch {}
  for (;;) {
    await reconnectClick(ids);
    try {
      const port = await navigator.serial.requestPort(vid === undefined ? {} : { filters: [pid === undefined ? { usbVendorId: vid } : { usbVendorId: vid, usbProductId: pid }] });
      await port.open({ baudRate: SERIAL_BAUD, bufferSize: SERIAL_BUFFER });
      log("[port] reconnected: coreinstall goes on over the new connection");
      return [port, new Link(port)];
    } catch (err) {
      log("[port] reconnect: " + String(err.message || err));
    }
  }
}
function portIds(port) {
  const { usbVendorId: vid, usbProductId: pid } = port.getInfo();
  const hex = (n) => (n ?? 0).toString(16).padStart(4, "0");
  return `${hex(vid)}:${hex(pid)}`;
}
function portCheck(port) {
  const { usbVendorId: vid, usbProductId: pid } = port.getInfo();
  const ids = portIds(port);
  if (isUsjPort(port)) {
    log(`[port] ${ids} USB-Serial-JTAG: flash, first boot and install over this port; afterwards the board's own console and USB FS host values`);
    return;
  }
  const bridge = UART_BRIDGES[vid];
  if (bridge) log(`[port] USB-to-UART chip (${[bridge[0], bridge[1][pid]].filter(Boolean).join(" ")}, ${ids}): the right port`);
  else log(`[port] USB serial device ${ids}. If the panel does not answer after the flash, use the board's USB-to-UART port.`);
}

async function resetChip(port, transport) {
  if (port.getInfo().usbVendorId === ESPRESSIF_USB_VID) {
    await new UsbJtagSerialReset(transport).reset();
    return;
  }
  await transport.setDTR(false);
  await transport.setRTS(true);
  await sleep(100);
  await transport.setRTS(false);
}

async function releaseLines(port) {
  await port.setSignals({ requestToSend: false });
  await port.setSignals({ dataTerminalReady: true });
  await port.setSignals({ dataTerminalReady: false });
}

async function pageCurrent() {
  const mine = new URL(import.meta.url).searchParams.get("v");
  const html = await (await fetch("index.html", { cache: "no-store" })).text();
  const live = /flasher\.js\?v=(\d+)/.exec(html)?.[1];
  if (live && mine !== live) throw new Failed("this page is flasher version {mine}, the current one is {live}: save your settings with \"Save settings\", reload the page (Ctrl+F5) and load them again; nothing was written", { mine, live });
}

async function flashRun() {
  busy = true;
  render();
  const terminal = { clean() {}, writeLine: (d) => log(d), write: (d) => log(d) };
  let port;
  let transport;
  let link;
  let held = false;
  try {
    const b = board();
    port = await navigator.serial.requestPort();
    portCheck(port);
    await pageCurrent();
    transport = new Transport(port);
    const serialOptions = { bufferSize: SERIAL_BUFFER };
    const loader = new ESPLoader({ transport, baudrate: FLASH_BAUD, romBaudrate: SERIAL_BAUD, terminal, serialOptions });
    status(t("connect"));
    await loader.main();
    if (loader.chip.CHIP_NAME !== "ESP32-P4") throw new Failed("this is an {chip}, not an ESP32-P4", { chip: loader.chip.CHIP_NAME });
    const revision = await loader.chip.getChipRevision(loader);
    log("[connect] ESP32-P4 " + revText(revision));
    const fits = buildsFor(index.builds, P4_CHIP_ID, revision);
    const chosen = fits[0];
    if (!chosen) throw new Failed("no build for this chip: ESP32-P4 {revision}; the builds here: {builds}. Nothing was written.", { revision: revText(revision), builds: buildsText() });
    if (fits.length > 1) throw new Failed("{first} and {second} both fit", { first: fits[0].name, second: fits[1].name });
    const build = await loadBuild(chosen.name);
    log(`[build] ${build.name} (${rangeText(effectiveRanges(index.builds)[build.name])})`);
    for (const [label, address] of otherSources()) log(`[source] ${label}: ${address}`);
    packagesDefault(build);
    haKeyFill(build, b);
    const problems = checkAll(build);
    for (const p of problems) log("problem: " + p);
    if (problems.length) throw Object.assign(new Failed("the settings have problems"), { problems });
    status(t("plan"));
    const usj = isUsjPort(port);
    const p = await plan(build, b, usj);
    log("[plan] " + p.list.length + " corepackages: " + p.names);
    const fileArray = [{ data: p.bootloader, address: BOOTLOADER }, { data: p.table, address: PARTITION_TABLE }, { data: p.image, address: p.app }];
    const labels = PARTS.slice(0, 3);
    if (p.bundle) {
      fileArray.push({ data: p.bundle[1], address: p.bundle[0] });
      labels.push("corepackage bundle");
    }
    if (p.nvs) {
      fileArray.push({ data: p.nvs[1], address: p.nvs[0] });
      labels.push("board values");
      log(`[flash] board values into the NVS at 0x${p.nvs[0].toString(16)}: ` + p.nvsNames);
    }
    log("[flash] erase the whole flash");
    await eraseShown(loader.eraseFlash());
    status(t("flash"));
    log("[flash] bootloader, partition table, core firmware" + (p.bundle ? ", corepackage bundle" : ""));
    await loader.writeFlash({
      fileArray, flashSize: "keep", flashMode: "keep", flashFreq: "keep", eraseAll: false, compress: true,
      reportProgress: (index, written, total) => progress(labels[index], written, total),
    });
    if (transport.baudrate !== SERIAL_BAUD) await transport.changeBaudrate(SERIAL_BAUD, serialOptions);
    let lost = new Promise((resolve) => port.addEventListener("disconnect", () => resolve(PORT_LOST), { once: true }));
    await resetChip(port, transport);
    log(`[port] after the reset: readable ${!!port.readable}, writable ${!!port.writable}`);
    try {
      if (port.readable?.locked) await transport.reader?.cancel();
    } catch {}
    await transport.waitForUnlock(50);
    link = lost && !port.readable ? null : new Link(port);
    log("[flash] written, reset");
    status(t("coreinstall"));
    let deadline = Date.now() + CORE_READY_MS;
    let ok, error;
    for (;;) {
      let first;
      try {
        if (!link) first = PORT_LOST;
        else {
          const answer = link.command("package_core", { names: p.names, size: String(p.diskNeed) });
          answer.catch(() => {});
          first = lost ? await Promise.race([answer, lost]) : await answer;
        }
      } catch (err) {
        if (lost && !port.readable) first = PORT_LOST;
        else {
          if (!(err instanceof Skipped) || Date.now() > deadline) throw new Failed("the package manager did not answer: {error}", { error: err });
          await sleep(1000);
          continue;
        }
      }
      if (first === PORT_LOST) {
        await link?.close();
        [port, link] = await reconnectPort(port);
        lost = null;
        deadline = Date.now() + CORE_READY_MS;
        status(t("coreinstall"));
        continue;
      }
      [ok, error] = first;
      break;
    }
    if (!ok) throw new Failed("package_core refused: {error}", { error });
    if (p.tree) {
      [ok, error] = await link.command("package_tree", { text: p.tree });
      log("dependency tree: " + (ok ? "stored" : error));
      if (!ok) throw new Failed("{command}: {error}", { command: "package_tree", error });
    }
    for (const [label, text, needed] of [["board buses", p.buses, false], ["board pins", p.boardPins, true], ["board camera", boardOnlyText(), false], ["user settings", deviceText(p.audio, p.list, featureSelections(build, b), p.language?.folder), true], ["corepackage options", p.options, true]]) {
      if (!text) continue;
      [ok, error] = await link.command("settings_import", { path: "", format: "kv", text, reboot: false });
      log(label + ": " + (ok ? "ok" : error));
      if (needed && !ok) throw new Failed("{command}: {error}", { command: label, error });
    }
    const download = get(STORAGE, "download");
    for (const [command, data] of [
      ...(download ? [["package_download_folder", { folder: download }]] : []),
      ["package_download_override", { enabled: !!download, keep: !!download }],
    ]) {
      [ok, error] = await link.command(command, data);
      log(`${command} ${data.folder ?? (data.enabled ? "download folder" : "RAM disk")}: ${ok ? "ok" : error}`);
      if (!ok) throw new Failed("{command}: {error}", { command, error });
    }
    const coreDone = [];
    const coreCount = (line) => {
      const m = INSTALLED.exec(line);
      if (m && p.list.includes(m[1]) && !coreDone.includes(m[1])) {
        coreDone.push(m[1]);
        progress("coreinstall", coreDone.length, p.list.length, m[1]);
      }
    };
    link.listeners.push(coreCount);
    if (p.list.length) {
      [ok, error] = await link.command("package_core_bundle", { size: String(p.bundle[1].length) }, BUNDLE_MS);
      if (!ok) throw new Failed("bundle: {error}", { error });
      log("bundle taken by the panel");
      const installed = link.expect(/Corepackages installed|Corepackage queue stopped: .*/);
      [ok, error] = await link.command("package_core_install", {}, INSTALL_MS);
      if (!ok && error === "timeout") {
        const line = await withTimeout(installed, INSTALL_MS);
        ok = !!line && line.includes("Corepackages installed");
        error = line || new Message("no line");
      }
      if (!ok) throw new Failed("install: {error}", { error });
      const last = p.list.includes("ui") ? "ui" : p.list[p.list.length - 1];
      const started = await withTimeout(link.expect(new RegExp(": " + last.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + " \\S+ started|" + BOOT_FAIL.source)), INSTALL_MS);
      if (!started || !started.includes(" " + last + " ") || !started.includes("started")) throw new Failed("corepackages did not start: {line}", { line: started || new Message("no line") });
      progress("coreinstall", p.list.length, p.list.length, last);
      log("[coreinstall] corepackages installed and started");
    }
    link.listeners.splice(link.listeners.indexOf(coreCount), 1);
    status(t("boot"));
    const c6Count = (line) => {
      const m = C6_PROGRESS.exec(line);
      if (m) progress(C6_BAR, Number(m[1]), 100, m[1] + " %");
    };
    if (p.c6.length) {
      status(t("C6 firmware"));
      link.listeners.push(c6Count);
    }
    if (!link.lines.some((l) => l.includes(BOOT_UP))) {
      const line = await withTimeout(link.expect(new RegExp(BOOT_UP.replace(/[()]/g, "\\$&") + "|" + BOOT_FAIL.source)), BOOT_MS + (p.c6.length ? c6Rules().install_s * 1000 : 0));
      if (!line || !line.includes(BOOT_UP)) throw new Failed("first boot: {line}", { line: line || new Message("no '{line}' line", { line: BOOT_UP }) });
    }
    log("[boot] " + BOOT_UP);
    if (p.c6.length) link.listeners.splice(link.listeners.indexOf(c6Count), 1);
    held = p.c6.length > 0 || !!p.language;
    const languageDriver = p.language?.folder?.driver;
    let languageText = "";
    if (p.language && !languageDriver) languageText = await languageLoad(link, p.language);
    await c6Install(link, p);
    if (held && !languageDriver) {
      held = false;
      await bundleRelease(link);
    }
    const netDeadline = Date.now() + CORE_READY_MS;
    for (const c of networkRpcs(b)) {
      let waited = false;
      for (;;) {
        try {
          if (c.rpc !== undefined) await link.request(c.rpc, c.args, c.answer, c.ms);
          else {
            const [done, why] = await link.command(c.command, c.data, c.ms);
            if (!done) throw new Error(why);
          }
          log("network " + c.label + ": ok");
          break;
        } catch (err) {
          const absent = err instanceof Skipped && err.message.startsWith("no command");
          const silent = err instanceof Skipped ? !absent : err.message === NO_ANSWER;
          if (silent && Date.now() < netDeadline) {
            if (!waited) log("network " + c.label + ": the panel does not answer yet, asking again");
            waited = true;
            await sleep(1000);
            continue;
          }
          throw new Failed("network {name}: {error}", { name: c.label, error: noCommand(c.command, err) });
        }
      }
    }
    const restoreList = restoreNames(packagesListMerge(sections, p.audio[1], p.audio[2]), build.tree);
    const store = storeOf(build, b);
    if (!store) throw new Failed("package store: {store}: its storage is not there", { store: storeTitles()[storeKey()] || storeKey() });
    status(t("package store"));
    log("[store] " + storeText(store));
    if (store.path && !store.driver) await storeDisk(link, store, false);
    else await storeDefault(link, 0);
    let restoreText = [new Message("no package list")];
    const wanted = restoreList.length > 0 || !!store.driver;
    if (!wanted && index.rules.packages?.repository && defaultRepoOn()) await addRepository(link);
    if (wanted && index.rules.packages && !defaultRepoOn()) {
      restoreText = [new Message("package install not run: the panel needs a package repository ('{label}' is off), the list stays saved on the panel", { label: index.rules.packages.repository_label })];
      if (store.driver) restoreText.push(new Message("; the package disk {path} is not set up (its driver {driver} comes from the repository), the store stays the internal partition", { path: store.path, driver: store.driver }));
      log("[install] " + english(restoreText));
      await installDir(link);
    } else if (wanted) {
      const rules = index.rules.packages;
      if (!rules) throw new Failed("package install: the release data has no restore rules (export it again)");
      status(t("package install"));
      await waitNetwork(link);
      await addRepository(link);
      restoreText = [restoreList.length ? new Message("package install finished") : new Message("no package list")];
      const restored = [];
      const later = valuesLater();
      const pending = [];
      const applyPending = async () => {
        while (pending.length) {
          const name = pending.shift();
          const items = later.get(name);
          later.delete(name);
          for (const [command, data] of packageValueCalls(name, items)) {
            const [done, why] = await link.command(command, data);
            const target = data.path || "features";
            log(`[package ${name}] ${target}: ${done ? "ok" : why}`);
            if (!done) throw new Failed("[package {name}] {option}: {error}", { name, option: target, error: why });
          }
        }
      };
      const refreshedCount = new RegExp(rules.refreshed_count);
      const core = new Set(coreNames(build, b));
      const planNames = withDeps(build, [...(store.driver ? [store.driver] : []), ...restoreList], core);
      let total = planNames.size - core.size;
      const loaded = new Set();
      let loadedCount = 0;
      let restoredCount = 0;
      const restoreRun = async (names, last) => {
        log(`[install] one ${rules.restore_command} call, the panel installs the dependencies: ${names.join(",")}`);
        const before = restored.length;
        const state = { end: "", own: false, free: false, started: false, count: null, up: false };
        const base = restoredCount;
        let first = 0;
        let counted = 0;
        let plan = 0;
        let complete = false;
        let wake = null;
        const sum = (count) => {
          total = last ? base + count : Math.max(total, base + count);
        };
        const fetched = (name, count) => {
          loadedCount = Math.max(loadedCount, count || (loaded.has(name) ? 0 : loadedCount + 1));
          loaded.add(name);
          progress("download", loadedCount, Math.max(total, loadedCount), name);
        };
        const taken = (name) => {
          restored.push(name);
          if (later.has(name) && !pending.includes(name)) pending.push(name);
        };
        const restoreWatch = (line) => {
          const m = INSTALLED.exec(line);
          if (m && !restored.includes(m[1])) {
            taken(m[1]);
            if (m[3]) sum(Number(m[3]));
            if (m[2]) counted = Math.max(counted, Number(m[2]));
            complete = !!m[2] && m[2] === m[3] && Number(m[3]) === plan;
            restoredCount = m[2] ? Math.max(restoredCount, base + counted) : restoredCount + 1;
            fetched(m[1], m[2] || first ? Math.max(restoredCount, first && Math.min(total, base + first)) : 0);
            progress("restore", restoredCount, Math.max(total, restoredCount), m[1]);
            status(t("package install: {done} of {total}: {name}", { done: restoredCount, total: Math.max(total, restoredCount), name: m[1] }));
          }
          const planned = RESTORE_TOTAL.exec(line);
          if (planned) {
            plan = Number(planned[1]);
            sum(plan);
            progress("download", loadedCount, Math.max(total, loadedCount));
            progress("restore", restoredCount, Math.max(total, restoredCount));
            status(planned[1] === "1" ? t("package install: {count} package to install", { count: 1 }) : t("package install: {count} packages to install", { count: planned[1] }));
          }
          const ahead = LOADING_FIRST.exec(line);
          if (ahead) first = Math.max(0, loadedCount - base) + Number(ahead[1]);
          else if (LOADING_BROKEN.test(line)) first = 0;
          const loading = DOWNLOADING.exec(line);
          if (loading && !loaded.has(loading[1])) {
            if (loading[4]) sum(Number(loading[4]));
            fetched(loading[1], loading[3] ? base + Number(loading[3]) : 0);
            status(t("package download: {done} of {total}: {name}, {size} KB", { done: loadedCount, total: Math.max(total, loadedCount), name: loading[1], size: loading[2] }));
          }
          const ended = line.includes(RESTORE_DONE) || (complete && PACKAGE_STARTED.test(line));
          if (ended && !line.includes(RESTORE_LEFT) && restored.length > before) {
            for (const name of [HA_API, ...later.keys()]) if (planNames.has(name) && !restored.includes(name) && (last || names.includes(name))) taken(name);
            if (last) {
              loadedCount = Math.max(total, loadedCount);
              restoredCount = Math.max(total, restoredCount);
              progress("download", loadedCount, loadedCount);
              progress("restore", restoredCount, restoredCount);
            }
          }
          const count = refreshedCount.exec(line);
          if (count) status(t("package install: {count} packages in the repository, the panel plans the install", { count: count[1] }));
          if (count && state.started) state.count = Number(count[1]);
          if (rules.start_done && line.includes(rules.start_done)) state.up = !!state.end;
          else if (ended) state.end ||= line.includes(RESTORE_DONE) ? line : RESTORE_DONE;
          else if (BOOT_FAIL.test(line)) state.end = line;
          else if (line.includes(rules.running_line) || m?.[3]) state.own = true;
          else if (line.includes(rules.refreshed_line) || m || line.includes(rules.core_done)) state.free = true;
          else return;
          if (wake) {
            const w = wake;
            wake = null;
            w();
          }
        };
        const waitFor = async (done) => {
          while (!done()) {
            const woke = await withTimeout(new Promise((resolve) => (wake = resolve)).then(() => true), RESTORE_MS);
            if (!woke) throw new Failed("package install: no '{line}' within {seconds} s ({count} installed)", { line: RESTORE_DONE, seconds: RESTORE_MS / 1000, count: restored.length });
            await applyPending();
          }
        };
        link.listeners.push(restoreWatch);
        try {
          let started = false;
          for (let attempt = 0; attempt < rules.tries && !started; attempt++) {
            state.free = false;
            let done, why;
            status(t("package install: the panel reads the package repository"));
            try {
              [done, why] = await link.command(rules.restore_command, { names: names.join(",") });
            } catch (err) {
              throw new Failed("package install: {error}", { error: noCommand(rules.restore_command, err) });
            }
            if (done) {
              log("[install] started");
              started = true;
              state.started = true;
              break;
            }
            if (!rules.busy.some((mark) => why.toLowerCase().includes(mark))) throw new Failed("package install refused: {error}", { error: why });
            log("[install] " + why + "; next try when the panel is free");
            status(t("package install: {error}; waiting until the panel is free", { error: why }));
            await waitFor(() => state.free || state.end || state.own);
            if (state.end || state.own) {
              log("[install] the panel runs its own restore of the saved list");
              started = true;
              state.started = true;
            }
          }
          if (!started) throw new Failed("package install: the panel stayed busy ({tries} tries)", { tries: rules.tries });
          await waitFor(() => state.end || state.count === 0);
          await applyPending();
          if (state.count === 0) throw new Failed("package install: the repositories gave no packages (network up? repository reachable?)");
          if (!state.end.includes(RESTORE_DONE)) throw new Failed("package install: {error}", { error: state.end });
          if (restored.length === before && last && state.end.includes(RESTORE_LEFT)) throw new Failed("package install: '{line}' with none of the {count} packages installed", { line: state.end, count: names.length });
          log("[install] " + state.end + " (" + (counted || restoredCount - base) + " installed)");
          if (last && rules.start_done) {
            status(t("package start"));
            while (!state.up) {
              const woke = await withTimeout(new Promise((resolve) => (wake = resolve)).then(() => true), RESTORE_MS);
              if (!woke) throw new Failed("package start: no '{line}' within {seconds} s", { line: rules.start_done, seconds: RESTORE_MS / 1000 });
            }
            log("[install] " + rules.start_done);
          }
        } finally {
          link.listeners.splice(link.listeners.indexOf(restoreWatch), 1);
        }
      };
      let rest = restoreList;
      const driverRun = async (driver, first) => {
        rest = rest.filter((name) => !first.includes(name));
        await restoreRun([driver], !rest.length);
      };
      if (store.driver) {
        await driverRun(store.driver, store.first);
        status(t("package store"));
        await storeDisk(link, store, true);
      }
      if (languageDriver) {
        if (!store.first.includes(languageDriver)) await driverRun(languageDriver, [...withDeps(build, [languageDriver])].filter((name) => !core.has(name)));
        languageText = await languageLoad(link, p.language);
        held = false;
        await bundleRelease(link);
      }
      if (rest.length) {
        await installDir(link);
        status(t("package install"));
        await restoreRun(rest, true);
      }
      for (const name of later.keys()) log(`[package ${name}]: its install was not seen, its values were not sent again`);
      if (restored.includes(HA_API)) restoreText.push(await haKeyCheck(link));
    }
    if (fsHostHeld(b, usj)) await link.request(NVS_ERASE_RPC, ["usb_host"], NVS_ERASE_RPC, FRAME_MS);
    const after = afterInstallText(b, usj);
    if (after) {
      [ok, error] = await link.command("settings_import", { path: "", format: "kv", text: after, reboot: false });
      if (!ok) throw new Failed("board values after the install: {error}", { error });
      log("[board] from the next start the board's own console and USB FS host values: " + after.replace(/\n/g, " ").trim());
    }
    status(t("Done: flashed, corepackages installed, first boot up, network settings sent, package store: {store}, {install}.", { store: store.title, install: restoreText }) + languageText, "ok");
  } catch (err) {
    console.error(err);
    log("FAILED: " + String(err.message || err));
    status(t("Failed: {error}", { error: err }) + (err.problems ? ": " + shown(joined(err.problems, "; ")) : ""), "error");
  } finally {
    if (held) await bundleRelease(link);
    await link?.close();
    if (!link) {
      try {
        await transport?.disconnect();
      } catch {}
    }
    try {
      if (link) await releaseLines(port);
    } catch {}
    try {
      await port?.close();
    } catch {}
    busy = false;
    render();
  }
}

function row(parent, label, section, key, opts = {}) {
  const wrap = document.createElement("label");
  wrap.className = "row";
  wrap.append(rowText(label));
  let input;
  if (opts.choices) {
    input = document.createElement("select");
    input.append(new Option(opts.empty || "", ""));
    for (const c of opts.choices) input.append(new Option(opts.text ? opts.text(c) : c, c));
  } else {
    input = document.createElement("input");
    input.type = opts.secret ? "password" : "text";
    if (opts.list) {
      const id = "dl-" + Math.random().toString(36).slice(2);
      const list = document.createElement("datalist");
      list.id = id;
      for (const c of opts.list) list.append(new Option(c));
      wrap.append(list);
      input.setAttribute("list", id);
    }
  }
  input.value = get(section, key, opts.fallback ?? "") ?? "";
  input.addEventListener("change", () => {
    if (opts.onChange) opts.onChange(input.value);
    else set(section, key, input.value.trim());
    renderSummary();
  });
  wrap.append(input);
  if (opts.secret) secretTools(wrap, input);
  parent.append(wrap);
  return input;
}
function secretTools(wrap, input) {
  const tools = document.createElement("span");
  tools.className = "secret-tools";
  const show = document.createElement("button");
  show.type = "button";
  show.className = "small-button ghost";
  show.textContent = t("Show");
  show.addEventListener("click", (e) => {
    e.preventDefault();
    const hidden = input.type === "password";
    input.type = hidden ? "text" : "password";
    show.textContent = hidden ? t("Hide") : t("Show");
  });
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "small-button ghost";
  copy.textContent = t("Copy");
  copy.addEventListener("click", async (e) => {
    e.preventDefault();
    if (!input.value) return;
    try {
      await navigator.clipboard.writeText(input.value);
    } catch {
      input.type = "text";
      show.textContent = t("Hide");
      input.select();
      document.execCommand("copy");
    }
    copy.textContent = t("Copied");
    setTimeout(() => (copy.textContent = t("Copy")), 1500);
  });
  tools.append(show, copy);
  wrap.append(tools);
  input.reveal = () => {
    input.type = "text";
    show.textContent = t("Hide");
  };
}
function valueRow(parent, label, obj, key, save, opts = {}) {
  const wrap = document.createElement("label");
  wrap.className = "row";
  wrap.append(rowText(label));
  let input;
  if (opts.choices) {
    input = document.createElement("select");
    for (const c of opts.choices) input.append(new Option(c, c));
  } else {
    input = document.createElement("input");
    input.type = opts.secret ? "password" : "text";
  }
  if ((obj[key] === undefined || obj[key] === "") && opts.fallback !== undefined) {
    obj[key] = opts.fallback;
    save();
  }
  input.value = obj[key] ?? "";
  input.addEventListener("change", () => {
    obj[key] = input.value.trim();
    save();
    if (opts.redraw) render();
    else renderSummary();
  });
  wrap.append(input);
  if (opts.secret) secretTools(wrap, input);
  parent.append(wrap);
  return input;
}
function infoBox(parent, title, lines) {
  const box = document.createElement("aside");
  box.className = "info-box";
  const icon = document.createElement("span");
  icon.className = "info-icon";
  icon.textContent = "i";
  const body = document.createElement("div");
  const strong = document.createElement("strong");
  strong.textContent = title;
  const list = document.createElement("ul");
  for (const [kind, text] of lines) {
    const item = document.createElement("li");
    item.className = kind;
    item.textContent = text;
    list.append(item);
  }
  body.append(strong, list);
  box.append(icon, body);
  parent.append(box);
  return box;
}
function head(parent, text) {
  const h = document.createElement("h4");
  h.className = "sub-title";
  h.textContent = text;
  parent.append(h);
}
function note(parent, text, kind = "explain") {
  const p = document.createElement("p");
  p.className = kind;
  p.textContent = text;
  parent.append(p);
  return p;
}
function optBox(parent, title, detail = "", open = false) {
  const details = document.createElement("details");
  details.className = "opt";
  details.open = open;
  const summary = document.createElement("summary");
  summary.append(title);
  if (detail) {
    const small = document.createElement("small");
    small.textContent = detail;
    summary.append(small);
  }
  const body = document.createElement("div");
  body.className = "body";
  details.append(summary, body);
  parent.append(details);
  return [details, body];
}
function icon(name) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ICONS.board}</svg>`;
}
function symbol(iconName, label, detail, empty) {
  const item = document.createElement("span");
  item.className = "sym" + (empty ? " empty" : "");
  item.innerHTML = `<i>${icon(iconName)}</i>`;
  const text = document.createElement("span");
  text.textContent = label;
  if (detail) {
    const small = document.createElement("small");
    small.textContent = " " + detail;
    text.append(small);
  }
  item.append(text);
  return item;
}
function displayModel() {
  return ownBoard().display_model || get(FLASHER, "display") || "";
}
function modelSize(b) {
  return b.display_width && b.display_height ? [Number(b.display_width), Number(b.display_height)] : index.models?.[String(b.display_model || "").toUpperCase()];
}
function boardArt() {
  const name = get(FLASHER, "board");
  if (!index || !index.boards[name]) return [];
  const model = ownBoard().display_model ? "" : displayModel();
  return [boardFacts(name), model && displayFacts(model)].filter((facts) => facts && facts.photo).map((facts) => photo(facts.photo, ""));
}
function renderSummary() {
  $("art").replaceChildren(...boardArt());
  const symbols = $("sum-symbols");
  symbols.replaceChildren();
  const line = document.createElement("span");
  const label = document.createElement("small");
  label.textContent = t("Way");
  const chosen = document.createElement("b");
  chosen.textContent = shown(wayTitles()[way]);
  line.append(label, chosen);
  $("sum-way").replaceChildren(line);
  button($("sum-way"), t("Change"), () => ((wayOpen = true), render(), window.scrollTo(0, 0)), busy, "small-button ghost");
  const name = get(FLASHER, "board");
  if (!index || !index.boards[name]) {
    $("sum-title").textContent = t("Choose your board");
    $("sum-sub").textContent = t("The summary of your installation builds up here.");
    symbols.append(symbol("board", t("Board"), "", true), symbol("display", t("Display"), "", true), symbol("flash", t("Firmware"), "", true));
    return;
  }
  const b = board();
  const model = displayModel();
  $("sum-title").textContent = fullName(boardFacts(name));
  $("sum-sub").textContent = model ? (ownBoard().display_model ? t("{model} (part of the board)", { model: boardModel(name) }) : displayName(model)) : t("Choose the connected display");
  symbols.append(model ? symbol("display", ownBoard().display_model ? t("Integrated display") : displayFacts(model).name,b.lvgl_rotation ? b.lvgl_rotation + "°" : "") : symbol("display", t("Display"), "", true));
  if (b.board_variant) symbols.append(symbol("chip", String(b.board_variant)));
  const present = interfacesOf(b);
  if (present.includes("ethernet")) symbols.append(symbol("ethernet", t("Ethernet")));
  if (present.includes("wifi")) {
    const count = networkSettings().wifi.networks.length;
    symbols.append(symbol("wifi", t("Wi-Fi"), count ? (count === 1 ? t("{count} network", { count }) : t("{count} networks", { count })) : ""));
  }
  const empty = index.rules.packages?.empty;
  const packages = listEntries().filter((e) => e !== empty && !e.endsWith("~"));
  const count = packages.length;
  if (get("packages", "list") !== undefined) symbols.append(symbol("apps", count === 1 ? t("{count} package", { count }) : t("{count} packages", { count })));
  const language = shownBuild() && languageFor(shownBuild(), b);
  if (language) symbols.append(symbol("language", t("Panel language: {name}", { name: language.name })));
}
function dataText(text) {
  return words[text] || text || "";
}
function boardFacts(key) {
  const at = key.indexOf("-");
  return index.cards?.boards?.[key] || (at > 0 ? { vendor: key.slice(0, at), name: key.slice(at + 1) } : { vendor: "", name: key });
}
function displayFacts(model) {
  return index.cards?.displays?.[model.toUpperCase()] || { vendor: "", name: model };
}
function fullName(facts) {
  return [facts.vendor, facts.name].filter(Boolean).join(" ");
}
function boardModel(key) {
  return boardFacts(key).name;
}
function displayName(model) {
  return fullName(displayFacts(model));
}
function sizeText(facts, res) {
  if (!res || !res[0] || !res[1]) return dataText(facts.see);
  const [width, height] = res;
  if (!facts.inches) return facts.see ? t("{what}, {width} x {height}", { what: dataText(facts.see), width, height }) : `${width} x ${height}`;
  const size = new Intl.NumberFormat(pageLanguage, { numberingSystem: "latn" }).format(facts.inches);
  return height > width ? t("{size} inch, {width} x {height}, upright", { size, width, height }) : t("{size} inch, {width} x {height}", { size, width, height });
}
function boardCard(key) {
  const b = index.boards[key];
  const facts = boardFacts(key);
  const res = b.display_model ? modelSize(b) : null;
  const tags = [];
  if ("hosted_variant" in b) tags.push(t("Wi-Fi"));
  if ("eth_type" in b) tags.push(t("Ethernet"));
  if (b.codec) tags.push(t("Audio"));
  if (b.camera_integrated === "true") tags.push(t("Camera"));
  return {
    value: key, vendor: facts.vendor, title: facts.name, detail: b.display_model ? sizeText(facts, res) : dataText(facts.see) || t("no display of its own"), more: dataText(facts.more), tags,
    picture: facts.photo && facts,
  };
}
function boardCards(keys, current) {
  const groups = new Map();
  for (const key of keys) {
    const facts = boardFacts(key);
    const id = facts.group ? `${facts.vendor} ${facts.group}` : key;
    groups.set(id, [...(groups.get(id) || []), key]);
  }
  return [...groups.values()].map((group) => {
    if (group.length === 1) return boardCard(group[0]);
    const cards = group.map(boardCard);
    const chosen = cards.find((card) => card.value === current);
    return {
      ...(chosen || cards[0]), value: chosen ? chosen.value : null, title: boardFacts(group[0]).group, more: "",
      detail: chosen ? chosen.detail : [...new Set(cards.map((card) => card.detail))].join(" / "),
      versions: cards.map((card) => ({ value: card.value, text: card.more })),
    };
  });
}
function displayCard(model) {
  const facts = displayFacts(model);
  const res = index.models?.[model.toUpperCase()];
  return { value: model, vendor: facts.vendor, title: facts.name, detail: sizeText(facts, res), more: dataText(facts.more), tags: [], picture: facts.photo && facts };
}
function photo([file, width, height], alt) {
  const img = document.createElement("img");
  img.src = PICTURES + file;
  img.width = width;
  img.height = height;
  img.alt = alt;
  return img;
}
function cardPicture(facts) {
  const box = document.createElement("span");
  box.className = "pic";
  box.append(photo(facts.photo, t("Photo: {name}", { name: fullName(facts) })));
  if (facts.circuit) {
    const circuit = photo(facts.circuit, dataText(facts.more));
    circuit.className = "circuit";
    box.append(circuit);
  }
  return box;
}
function boardGroups(page, current, pick) {
  const known = Object.keys(index.cards?.boards || {});
  const place = (key) => (known.includes(key) ? known.indexOf(key) : known.length);
  const boards = Object.keys(index.boards).sort((a, b) => place(a) - place(b));
  note(page, fileWay() ? t("Tip: most boards have their name printed on them. The same board can look slightly different from one revision to the next. That is fine.")
    : t("Tip: most boards have their name printed on them. The same board can look slightly different from one revision to the next. That is fine: the installer finds the chip revision by itself."));
  for (const [title, text, keys] of [
    [t("Panels with a display"), t("Board and display in one product, sorted by size."), boards.filter((key) => index.boards[key].display_model)],
    [t("Boards for a display of your choice"), t("You pick the display below."), boards.filter((key) => !index.boards[key].display_model)],
  ]) {
    if (!keys.length) continue;
    head(page, title);
    note(page, text);
    cardGrid(page, title, boardCards(keys, current), current, pick);
  }
}
function displaysSorted(models) {
  const known = Object.keys(index.cards?.displays || {});
  const place = (model) => (known.includes(model.toUpperCase()) ? known.indexOf(model.toUpperCase()) : known.length);
  return [...models].sort((a, b) => place(a) - place(b));
}
function cardGrid(parent, label, items, current, pick) {
  const grid = document.createElement("div");
  grid.className = "cards";
  grid.setAttribute("role", "radiogroup");
  grid.setAttribute("aria-label", label);
  for (const item of items) {
    const card = document.createElement(item.versions ? "div" : "button");
    if (!item.versions) card.type = "button";
    card.className = item.picture ? "board pictured" : "board";
    if (!item.versions) card.setAttribute("role", "radio");
    card.setAttribute(item.versions ? "data-checked" : "aria-checked", String(item.value !== null && item.value === current));
    if (item.picture) {
      grid.classList.add("pictured");
      card.append(cardPicture(item.picture));
    }
    if (item.icon) {
      grid.classList.add("ways");
      const mark = document.createElement("i");
      mark.innerHTML = icon(item.icon);
      card.append(mark);
    }
    if (item.vendor) {
      const vendor = document.createElement("span");
      vendor.className = "vendor";
      vendor.textContent = item.vendor;
      card.append(vendor);
    }
    const title = document.createElement("strong");
    title.textContent = item.title;
    card.append(title);
    if (item.detail) {
      const small = document.createElement("small");
      small.textContent = item.detail;
      card.append(small);
    }
    if (item.more) {
      const more = document.createElement("span");
      more.className = "more";
      more.textContent = item.more;
      card.append(more);
    }
    if (item.tags.length) {
      const tags = document.createElement("span");
      tags.className = "tags";
      for (const text of item.tags) {
        const tag = document.createElement("span");
        tag.textContent = text;
        tags.append(tag);
      }
      card.append(tags);
    }
    if (item.versions) {
      const select = document.createElement("select");
      select.className = "version";
      select.setAttribute("aria-label", t("Version of {name}", { name: item.title }));
      if (item.value === null) select.append(new Option(t("Choose the version..."), ""));
      for (const version of item.versions) select.append(new Option(version.text, version.value));
      select.value = item.value ?? "";
      select.addEventListener("change", () => pick(select.value));
      card.insertBefore(select, card.querySelector(".tags"));
      card.addEventListener("click", (event) => {
        if (event.target === select || item.value !== null) return;
        select.focus();
        try {
          select.showPicker?.();
        } catch {}
      });
    } else card.addEventListener("click", () => pick(item.value));
    grid.append(card);
  }
  parent.append(grid);
}
function boardInfo(parent) {
  const name = get(FLASHER, "board");
  if (!index.boards[name]) return;
  const b = board();
  const [details, body] = optBox(parent, t("Board details"), name);
  details.classList.add("infobox");
  const dl = document.createElement("dl");
  const present = interfacesOf(b);
  for (const [term, value] of [
    [t("Chip"), b.board_variant || "-"],
    [t("Display"), ownBoard().display_model ? t("{model} (part of the board)", { model: boardModel(name) }) : (get(FLASHER, "display") && displayName(get(FLASHER, "display"))) || t("none of its own")],
    [t("Rotation"), b.lvgl_rotation || "0"],
    [t("Network"), present.map((p) => (p === "wifi" ? t("Wi-Fi") : t("Ethernet"))).join(", ") || "-"],
  ]) {
    const dt = document.createElement("dt");
    dt.textContent = term;
    const dd = document.createElement("dd");
    dd.textContent = value;
    dl.append(dt, dd);
  }
  body.append(dl);
}
function button(parent, text, action, disabled = false, cls = "small-button") {
  const b = document.createElement("button");
  b.type = "button";
  b.className = cls;
  b.textContent = text;
  b.disabled = disabled;
  b.addEventListener("click", action);
  parent.append(b);
  return b;
}
function addressingRows(parent, values, save) {
  valueRow(parent, t("Addressing"), values, "mode", save, { choices: index.rules.network.modes, fallback: "dhcp", redraw: true });
  if (values.mode !== "manual") return;
  for (const key of index.rules.network.fields)
    valueRow(parent, index.rules.network.required.includes(key) ? t("{key} (needed)", { key }) : key, values, key, save);
}
function networkStep(page) {
  const present = interfacesOf(board());
  if (!present.length) {
    note(page, t("No network adapter: choose the board in step 1 (the adapters come from its board file)."), "muted");
    return;
  }
  const net = networkSettings();
  const save = () => networkStore(net, present);
  if (present.includes("ethernet")) {
    head(page, t("Ethernet"));
    valueRow(page, t("On after start"), net.ethernet, "enabled", save, { choices: ["1", "0"], fallback: "1" });
    addressingRows(page, net.ethernet, save);
  }
  if (present.includes("wifi")) {
    head(page, t("Wi-Fi (over the coprocessor)"));
    const max = shownBuild()?.info.wifi_saved_max;
    note(page, max ? t("Network 1 is connected after the first boot, the others are saved in this order (the build keeps {max}).", { max }) : t("Network 1 is connected after the first boot, the others are saved in this order."));
    valueRow(page, t("On after start"), net.wifi, "enabled", save, { choices: ["1", "0"], fallback: "1" });
    const list = net.wifi.networks;
    const change = (fn) => () => {
      fn();
      save();
      render();
    };
    list.forEach((w, i) => {
      const slot = document.createElement("div");
      slot.className = "slot";
      const title = document.createElement("h3");
      title.append(rowText(t("Network {number}", { number: i + 1 })));
      const actions = document.createElement("span");
      actions.className = "actions";
      button(actions, "↑", change(() => list.splice(i - 1, 0, list.splice(i, 1)[0])), i === 0, "small-button ghost").title = t("Up");
      button(actions, "↓", change(() => list.splice(i + 1, 0, list.splice(i, 1)[0])), i === list.length - 1, "small-button ghost").title = t("Down");
      button(actions, t("Remove"), change(() => list.splice(i, 1)), false, "small-button ghost");
      title.append(actions);
      slot.append(title);
      valueRow(slot, "SSID", w, "ssid", save);
      valueRow(slot, t("Password"), w, "password", save, { secret: true });
      valueRow(slot, t("Hidden network"), w, "hidden", save, { choices: ["0", "1"], fallback: "0" });
      addressingRows(slot, w, save);
      page.append(slot);
    });
    button(page, t("Add network"), change(() => list.push({ mode: "dhcp", hidden: "0" })));
  }
  if (present.length > 1) {
    head(page, t("Adapter priority"));
    const orders = [present.join(","), [...present].reverse().join(",")];
    const holder = { order: net.priority.join(",") };
    valueRow(page, t("Order"), holder, "order", () => {
      net.priority = holder.order.split(",").filter(Boolean);
      save();
    }, { choices: orders, fallback: orders[0] });
  }
}
function optionRow(parent, pkg, l, pinRow, label = readable(l.path), empty = t("choose...")) {
  const section = "package " + pkg;
  const preset = presetOf(pkg, l);
  let input;
  if (l.type === "pin") input = pinRow(parent, label, section, section, l.path, preset, (l.choices || "").endsWith(ANY_PIN_MARK));
  else {
    const listed = l.choices && !l.choices.includes("..") ? l.choices.split(",") : null;
    const choices = listed && preset !== null && !listed.includes(preset) ? [...listed, preset] : listed;
    input = row(parent, label, section, l.path, {
      ...(choices ? { choices, empty } : {}),
      fallback: preset ?? "",
      onChange: (v) => set(section, l.path, v.trim() === "" || v.trim() === preset ? null : v.trim()),
    });
  }
  if (input?.parentElement) input.parentElement.title = l.path;
  return input;
}
function slotKeys(slot) {
  const spec = index.rules.slots[slot];
  if (!spec) return [];
  return spec.section === SPI_SECTION ? spec.keys.filter((key) => !FLASH_KEYS.includes(key)) : spec.keys;
}
function boardSlotPins(b, slot) {
  const spec = index.rules.slots[slot];
  if (!spec || !spec.board) return [];
  return spec.pins.filter((key) => spec.board + key in b).map((key) => `${key.toUpperCase()} ${b[spec.board + key]}`);
}
function slotFixed(b, slot) {
  const spec = index.rules.slots[slot];
  return boardSlotPins(b, slot).length > 0 && !slotKeys(slot).some((key) => get(spec.section, `${slot}.${key}`) !== undefined);
}
function slotRow(parent, slot, spec, key, pinRow) {
  const label = `${slot}.${key} (${index.rules.key_help[key] || (spec.pins.includes(key) ? t("GPIO number") : "")})`;
  if (spec.pins.includes(key)) pinRow(parent, label, spec.section, slot, `${slot}.${key}`);
  else row(parent, label, spec.section, `${slot}.${key}`);
}
function spiRows(parent, slot, spec, keys, pinRow) {
  const key = `${slot}.lines`;
  const wrap = document.createElement("label");
  wrap.className = "row";
  wrap.append(rowText(t("Data lines")));
  const select = document.createElement("select");
  select.append(new Option(t("not set"), ""));
  for (const [value, title] of Object.entries(spiLineTitles())) select.append(new Option(title, value));
  const lines = String(get(spec.section, key) ?? "").trim();
  if (lines && !(lines in SPI_LINES)) select.append(new Option(lines, lines));
  select.value = lines;
  select.addEventListener("change", () => {
    set(spec.section, key, select.value);
    if (select.value !== "4") for (const extra of ["d2", "d3"]) set(spec.section, `${slot}.${extra}`, null);
    render();
  });
  wrap.append(select);
  parent.append(wrap);
  for (const [pin, name] of SPI_LINES[lines] || SPI_LINES[1]) if (spec.pins.includes(pin)) pinRow(parent, name, spec.section, slot, `${slot}.${pin}`);
  const named = new Set(SPI_LINES[4].map(([pin]) => pin));
  for (const other of keys) if (other !== "lines" && !named.has(other)) slotRow(parent, slot, spec, other, pinRow);
}
function slotOf(value) {
  const slots = index.rules.slots;
  if (slots[value]) return value;
  return Object.keys(slots).find((slot) => slots[slot].id === value) || null;
}
function busLine(l) {
  const values = (l.choices || "").split(",").map((x) => x.trim()).filter(Boolean);
  return l.type === "ref" && values.length > 0 && values.every((value) => slotOf(value));
}
function boardSd(b) {
  return SD_MMC_KEY in b ? "mmc" : SD_SPI_KEY in b ? "spi" : null;
}
function sdSpiBuses() {
  return (index.rules.core[SD_STORAGE]?.options || []).find(([key]) => key === SD_SPI_KEY)?.[2] || {};
}
function sdBoardProblems(b) {
  const spiKeys = [SD_SPI_KEY, SD_SPI_CS, SD_SPI_MHZ].filter((key) => key in b);
  if (SD_MMC_KEY in b && spiKeys.length)
    return [new Message("board file: SD-MMC keys ({mmc}) and SD-SPI keys ({spi}); the board's SD card is on one of them", { mmc: SD_MMC_KEY, spi: spiKeys.join(" / ") })];
  if (SD_SPI_KEY in b && !(b[SD_SPI_KEY] in sdSpiBuses())) return [new Message("board file {key}: {value} is none of {choices}", { key: SD_SPI_KEY, value: b[SD_SPI_KEY], choices: Object.keys(sdSpiBuses()).join(", ") })];
  if (spiKeys.length && !(SD_SPI_KEY in b && SD_SPI_CS in b)) return [new Message("board file: an SD card on SPI needs both {bus} and {cs}", { bus: SD_SPI_KEY, cs: SD_SPI_CS })];
  return [];
}
function busUsers(build, choices) {
  const users = {};
  const add = (slot, title) => {
    if (!(slot in users)) users[slot] = [];
    if (!users[slot].includes(title)) users[slot].push(title);
  };
  const selected = packagesSelected();
  const core = coreNames(build, board());
  const names = [...[...core].sort(), ...(choices || []).filter((c) => selected.has(c.name)).map((c) => c.name)];
  for (const name of new Set(names)) {
    if (core.includes(name) && index.rules.core[name]?.else_normal) {
      if (name === SD_STORAGE && boardSd(board()) === "spi" && board()[SD_SPI_KEY] in sdSpiBuses()) add(board()[SD_SPI_KEY], build.info.titles?.[name] || name);
      const busKey = index.rules.core[name].bus_key;
      if (busKey && board()[busKey] in index.rules.slots) add(board()[busKey], build.info.titles?.[name] || name);
      continue;
    }
    for (const l of build.info.catalog[name] || []) {
      if (!busLine(l)) continue;
      const slot = slotOf(get("package " + name, l.path) || l.default);
      if (slot) add(slot, build.info.titles?.[name] || name);
    }
  }
  if (flashSpec() && (flashTicked() || flashStored() || "ext_flash_cs" in board())) add(flashSlot(), FLASH_TITLE);
  return users;
}
function slotKnown(slot) {
  const spec = index.rules.slots[slot];
  if (!spec?.needs_id) return true;
  const catalog = shownBuild()?.info.catalog || {};
  return Object.values(catalog).some((lines) => lines.some((l) => (l.choices || "").split(",").map((x) => x.trim()).includes(spec.id)));
}
function busMissing(b, slot) {
  const spec = index.rules.slots[slot];
  if (!spec) return [];
  const need = spec.section === I2C_SECTION ? spec.pins : spec.section === SPI_SECTION ? ["clk", "mosi", "miso"] : [];
  return need.filter((key) => get(spec.section, `${slot}.${key}`) === undefined && !(spec.board && spec.board + key in b));
}
function busProblems(build, b) {
  if (!index.rules.packages || !build.info.packages) return [];
  const problems = [];
  for (const [slot, users] of Object.entries(busUsers(build, packageChoices(build, b)))) {
    const names = users.filter((name) => name !== FLASH_TITLE);
    const missing = names.length ? busMissing(b, slot) : [];
    if (missing.length) problems.push(new Message("{names}: {bus} has no {pins} (step {step}, Buses for your devices)", { names: names.join(", "), bus: slotTitle(slot), pins: missing.map((key) => key.toUpperCase()).join(" / "), step: stepTitles()[3] }));
  }
  return problems;
}
function sdCorePaths() {
  const core = index.rules.core[SD_STORAGE];
  return new Set((core?.options || []).filter(([, path]) => !path.startsWith("=")).map(([, path]) => core.prefix + path));
}
function sdProblems(build, b) {
  if (coreNames(build, b).includes(SD_STORAGE) || !packagesSelected().has(SD_STORAGE)) return [];
  const board = sdCorePaths();
  const line = (build.info.catalog[SD_STORAGE] || []).find((l) => l.type === "pin" && l.path.endsWith(".cs_pin") && !board.has(l.path));
  if (!line || get("package " + SD_STORAGE, line.path)) return [];
  return [new Message("{title}: no chip select chosen (step {step}, in its box)", { title: build.info.titles?.[SD_STORAGE] || SD_STORAGE, step: stepTitles()[3] })];
}
function cameraProblems(build, b) {
  const spec = index.rules.core[CSI_CAMERA];
  if (!spec) return [];
  const title = (name) => build.info.titles?.[name] || name;
  const integrated = spec.when[0];
  if (coreNorm(b[integrated] ?? "false") === "true" && !(spec.model_key in b)) return [new Message("board file: {key} without {sensor} (the built-in camera's sensor)", { key: integrated, sensor: spec.model_key })];
  const core = coreNames(build, b);
  const listed = listedNames();
  const sensors = [...new Set([...[...core].sort(), ...listed])].filter((name) => name.startsWith(spec.model_package) && name !== CSI_CAMERA);
  const builtIn = sensors.filter((name) => core.includes(name));
  const problems = [];
  for (const name of sensors) {
    if (builtIn.length && !builtIn.includes(name)) problems.push(new Message("{title}: the board's camera is {sensor} (built in), no other sensor fits its port", { title: title(name), sensor: b[spec.model_key] }));
  }
  if (!builtIn.length && sensors.length > 1) problems.push(new Message("{title}: one camera sensor package for its port, chosen: {packages}", { title: title(CSI_CAMERA), packages: sensors.map(title).join(", ") }));
  if (listed.includes(CSI_CAMERA) && !sensors.length) problems.push(new Message("{title}: no camera sensor package chosen", { title: title(CSI_CAMERA) }));
  const [, hard] = treeRead(build.tree);
  const have = new Set([...core, ...listed]);
  for (const name of listed)
    for (const group of hard[name] || []) {
      const names = group.split("|").map((dep) => dep.trim());
      if (names.length > 1 && names.some(cameraSensor) && !names.some((dep) => have.has(dep))) problems.push(new Message("{title}: needs a camera, choose the camera sensor or the USB camera", { title: title(name) }));
    }
  return problems;
}
function exclusiveProblems(build, b) {
  if (!index.rules.packages || !build.info.packages) return [];
  const users = busUsers(build, packageChoices(build, b));
  const card = build.info.titles?.[SD_STORAGE] || SD_STORAGE;
  const cardOn = coreNames(build, b).includes(SD_STORAGE) ? boardSd(b) === "spi" : packagesSelected().has(SD_STORAGE);
  const problems = [];
  for (const [slot, names] of Object.entries(users)) {
    if (index.rules.slots[slot]?.section !== SPI_SECTION) continue;
    const alone = names.filter((name) => (name === card && cardOn) || (name === FLASH_TITLE && flashExclusive(b)));
    if (!alone.length || names.length < 2) continue;
    const others = names.filter((name) => name !== alone[0]);
    problems.push(new Message("{title} has the {bus} alone, but it is also used by: {others} (step {step}, give one of them another bus)", { title: alone[0], bus: slotTitle(slot), others: others.join(", "), step: stepTitles()[3] }));
  }
  return problems;
}
function hardwareBusProblems(build, b) {
  if (!index.rules.packages || !build.info.packages) return [];
  const users = busUsers(build, packageChoices(build, b));
  const card = build.info.titles?.[SD_STORAGE] || SD_STORAGE;
  const cardOn = coreNames(build, b).includes(SD_STORAGE) ? boardSd(b) === "spi" : packagesSelected().has(SD_STORAGE);
  const problems = [];
  for (const [slot, names] of Object.entries(users)) {
    if (!index.rules.slots[slot]?.software) continue;
    for (const name of names) if ((name === card && cardOn) || name === FLASH_TITLE) problems.push(new Message("{title} needs a hardware SPI bus, {bus} is a software bus", { title: name, bus: slotTitle(slot) }));
  }
  return problems;
}
function c6Rules() {
  return index.rules.c6;
}
function boardHasC6(b) {
  return !!c6Rules() && String(b.hosted_variant || "").toUpperCase() === c6Rules().variant;
}
function hostedBus(b) {
  return String(b.hosted_transport || "sdio").toLowerCase();
}
function hdLines(b) {
  const r = c6Rules();
  return Number(coreValue(r.spi_hd_lines_key, String(b[r.spi_hd_lines_key] ?? r.spi_hd_lines)));
}
function hdKeys(lines) {
  const keys = c6Rules().spi_hd_keys;
  return Object.fromEntries(["spi_clk", "spi_cs", "spi_dr", ...["spi_d0", "spi_d1", "spi_d2", "spi_d3"].slice(0, lines)].map((f) => [f, keys[f]]));
}
function c6Spi(b) {
  const r = c6Rules();
  const out = { spi_mode: gpio(coreValue("hosted_spi_mode", String(b.hosted_spi_mode ?? r.spi_mode_default))) };
  if (hostedBus(b) === "spi_hd") {
    const lines = hdLines(b);
    const keys = hdKeys(lines);
    out.spi_lines = lines;
    for (const field of Object.keys(r.spi_hd_keys)) out[field] = field in keys ? (keys[field] in b ? gpio(coreValue(keys[field], String(b[keys[field]]))) : null) : -1;
    return out;
  }
  for (const [field, key] of Object.entries(r.spi_keys)) out[field] = key in b ? gpio(coreValue(key, String(b[key]))) : null;
  return out;
}
function c6Drop() {
  if (c6Rules() && !boardHasC6(board())) set(FLASHER, c6Rules().key, null);
}
function c6Choice() {
  return String(get(FLASHER, c6Rules()?.key || "c6") || "").trim().toLowerCase();
}
function c6Written(b) {
  return boardHasC6(b) && ["offload", "stock"].includes(c6Choice());
}
function hostedBoardProblems(b) {
  if (!("hosted_variant" in b) || !c6Rules()) return [];
  const r = c6Rules();
  const bus = hostedBus(b);
  if (!r.buses.includes(bus)) return [new Message("board file {key}: {value} is none of {choices}", { key: "hosted_transport", value: b.hosted_transport, choices: r.buses.join(", ") })];
  if (bus === "sdio") return [];
  const hd = bus === "spi_hd";
  let c6Keys, keys;
  if (hd) {
    const lines = hdLines(b);
    if (!r.spi_hd_line_choices.includes(lines)) return [new Message("board file {key}: one of {choices}", { key: r.spi_hd_lines_key, choices: r.spi_hd_line_choices.join(", ") })];
    c6Keys = hdKeys(lines);
    keys = [...r.spi_hd_p4_keys, ...r.data_keys.slice(0, lines), ...(boardHasC6(b) ? Object.values(c6Keys) : [])];
  } else {
    c6Keys = r.spi_keys;
    keys = [...r.spi_p4_keys, ...(boardHasC6(b) ? Object.values(c6Keys) : [])];
  }
  const missing = keys.filter((key) => !(key in b));
  if (missing.length) return [new Message("board file: the coprocessor on {bus} needs {keys}", { bus: bus.toUpperCase(), keys: missing.join(", ") })];
  if (!boardHasC6(b)) return [];
  const v = c6Spi(b);
  const modes = hd ? r.spi_hd_modes : r.spi_modes;
  if (!modes.includes(v.spi_mode)) return [new Message("board file hosted_spi_mode: {mode}; the C6 firmware runs {bus} modes {first} to {last}", { mode: b.hosted_spi_mode, bus: bus.toUpperCase(), first: modes[0], last: modes[modes.length - 1] })];
  const pins = Object.keys(c6Keys).map((field) => v[field]);
  if (new Set(pins).size !== pins.length || pins.some((pin) => pin === null || pin < 0 || pin > r.gpio_max))
    return [new Message("board file: the C6 SPI pins ({keys}) are {count} different C6 GPIOs 0..{max}", { keys: Object.values(c6Keys).join(", "), count: pins.length, max: r.gpio_max })];
  return [];
}
function hostedBusProblems(build, b) {
  if (!("hosted_variant" in b) || !c6Rules() || !["spi", "spi_hd"].includes(hostedBus(b))) return [];
  const slot = c6Rules().spi_slot;
  const names = index.rules.packages && build.info.packages ? busUsers(build, packageChoices(build, b))[slot] || [] : [];
  const prefix = index.rules.slots[slot]?.board || "";
  const keys = prefix ? Object.keys(b).filter((key) => key.startsWith(prefix)) : [];
  const problems = [];
  if (names.length) problems.push(new Message("{bus} is the coprocessor's SPI bus on this board, also used by: {names} (give them another bus)", { bus: slotTitle(slot), names: names.join(", ") }));
  if (keys.length) problems.push(new Message("board file: {keys} on {bus}, the coprocessor's SPI bus", { keys: keys.join(", "), bus: slotTitle(slot) }));
  return problems;
}
let c6Release = null;
let c6Loading = null;
async function c6Manifest(name) {
  try {
    return await repoFetch(c6Rules().repo_folder + "/" + name).then((r) => r.json());
  } catch (err) {
    return { error: english(err) };
  }
}
function c6Load() {
  if (c6Release || c6Loading || !c6Rules()) return;
  c6Loading = Promise.all([c6Manifest(c6Rules().offload_manifest), c6Manifest(c6Rules().stock_manifest)]).then(([offload, stock]) => {
    c6Release = { offload, stock };
    c6Loading = null;
    render();
  });
}
function c6FlashProblem(b) {
  const r = c6Rules();
  const have = b[r.flash_key] ?? r.flash_mb;
  if (!r.flash_key || Number(have) >= r.offload_flash_mb) return null;
  return new Message("Coprocessor (C6): our offload firmware needs {need} MB of flash, the coprocessor of this board has {have} MB", { need: r.offload_flash_mb, have });
}
function c6OffloadEntry(b) {
  if (c6FlashProblem(b)) return null;
  const entry = c6Release?.offload?.versions?.[0];
  return entry && entry.minimal_url && (entry.buses || []).includes(hostedBus(b)) ? entry : null;
}
function c6StockEntry(b) {
  const bus = hostedBus(b);
  const wanted = bus === "spi" || bus === "spi_hd" ? c6Spi(b) : {};
  return (c6Release?.stock?.versions || []).find((e) => (e.buses || []).includes(bus) && Object.entries(wanted).every(([field, value]) => e[field] === value)) || null;
}
function c6Offered(b) {
  const offered = ["keep"];
  if (c6OffloadEntry(b)) offered.push("offload");
  if (c6StockEntry(b)) offered.push("stock");
  return offered;
}
function c6Problems(b) {
  if (!c6Rules()) return [];
  const choice = c6Choice();
  const r = c6Rules();
  if (!choice) return boardHasC6(b) ? [new Message("Coprocessor (C6): choose its firmware (step {step})", { step: stepTitles()[0] })] : [];
  if (!(choice in r.choices)) return [new Message("[{section}] {option}={value}: one of {choices}", { section: FLASHER, option: r.key, value: choice, choices: Object.keys(r.choices).join(", ") })];
  if (choice !== "keep" && !boardHasC6(b)) return [new Message("[{section}] {option}={value}: the board has no ESP32-C6 coprocessor", { section: FLASHER, option: r.key, value: choice })];
  if (c6Written(b) && !c6Reached) return [new Message("Coprocessor (C6): confirm that you can reach it over a serial connection (step {step})", { step: stepTitles()[0] })];
  if (choice === "offload" && c6FlashProblem(b)) return [c6FlashProblem(b)];
  if (choice !== "keep" && c6Release && !c6Offered(b).includes(choice)) return [new Message("Coprocessor (C6): the C6 release has no {choice} image for this board's bus and pins", { choice })];
  return [];
}
async function c6Bytes(rel, sha) {
  const data = new Uint8Array(await (await repoFetch(c6Rules().repo_folder + "/" + rel)).arrayBuffer());
  if ((await sha256Hex(data)) !== String(sha).toLowerCase()) throw new Failed("C6 release {file}: not the file its manifest names (sha256; the builds repository is being updated; reload the page in a few minutes)", { file: rel });
  return data;
}
async function c6Files(b) {
  const choice = c6Choice();
  const r = c6Rules();
  if ((choice !== "offload" && choice !== "stock") || !boardHasC6(b)) return [[], ""];
  if (c6Loading) await c6Loading;
  c6Load();
  if (c6Loading) await c6Loading;
  const bus = hostedBus(b);
  let manifest;
  let files;
  if (choice === "offload") {
    const entry = c6OffloadEntry(b);
    if (!entry) throw new Failed("C6 release: no offload image with a minimal image for the {bus} bus in {file}", { bus: bus.toUpperCase(), file: `${r.repo_folder}/${r.offload_manifest}` + (c6Release?.offload?.error ? ` (${c6Release.offload.error})` : "") });
    files = [[r.bundle_main, await c6Bytes(entry.url, entry.sha256)], [r.bundle_minimal, await c6Bytes(entry.minimal_url, entry.minimal_sha256)]];
    manifest = { ...entry, url: r.bundle_main, minimal_url: r.bundle_minimal };
  } else {
    const entry = c6StockEntry(b);
    const stock = { bus: bus.toUpperCase(), file: `${r.repo_folder}/${r.stock_manifest}` + (c6Release?.stock?.error ? ` (${c6Release.stock.error})` : "") };
    if (!entry && bus === "sdio") throw new Failed("C6 release: no stock image for the {bus} bus in {file}", stock);
    if (!entry) throw new Failed("C6 release: no stock image for the {bus} bus with these C6 pins in {file}", stock);
    files = [[r.bundle_main, await c6Bytes(entry.url, entry.sha256)]];
    manifest = Object.fromEntries(Object.entries(entry).filter(([key]) => !key.startsWith("factory")));
    manifest.url = r.bundle_main;
  }
  return [[[r.bundle_manifest, new TextEncoder().encode(JSON.stringify({ versions: [manifest] }))], ...files], manifest.version];
}
function c6Section(page) {
  const b = board();
  if (!boardHasC6(b)) return;
  const r = c6Rules();
  c6Load();
  head(page, t("Coprocessor (C6): which firmware it runs"));
  const bus = hostedBus(b);
  const details = {
    keep: fileWay() ? t("Nothing is written to the C6.") : t("Nothing is written to the C6. No C6 step in the flash run."),
    offload: fileWay() ? t("One image for SDIO, SPI full duplex and SPI half duplex. The panel installs it right after the corepackages: minimal image first, then the main image.")
      : t("One image for SDIO, SPI full duplex and SPI half duplex. The flash run installs it right after the corepackages: minimal image first, then the main image."),
    stock: bus === "sdio" ? t("The variant for this board's bus.") : t("The variant for this board's bus whose C6 pins match the board file."),
  };
  if (!c6Release) note(page, t("Reading the C6 releases ..."));
  const offered = c6Release ? c6Offered(b) : ["keep"];
  const current = c6Choice();
  const items = (current && !offered.includes(current) ? [...offered, current] : offered).map((key) => ({ value: key, title: r.choices[key] || key, detail: details[key] || "", tags: [] }));
  cardGrid(page, t("Coprocessor firmware"), items, current, (v) => ((c6Reached = c6Reached && v === current), set(FLASHER, r.key, v), render()));
  if (c6Written(b)) {
    const box = document.createElement("div");
    box.className = "alpha c6";
    note(box, t("The coprocessor (ESP32-C6) gets a new firmware. This is still being tested."), "");
    confirmRow(box, t("I can reach the coprocessor (ESP32-C6) of my board over a serial connection."), c6Reached, (on) => ((c6Reached = on), nextState()));
    page.append(box);
  }
  if (c6FlashProblem(b)) note(page, shown(c6FlashProblem(b)));
  if (c6Release && !offered.includes("stock")) note(page, bus === "sdio" ? t("Stock: the C6 release has no image for this board's bus, so it is not offered.") : t("Stock: the C6 release has no image for this board's SPI pins, so it is not offered."));
  if (c6Release?.offload?.error && c6Release?.stock?.error) note(page, t("The C6 releases could not be read: {error}", { error: c6Release.offload.error }), "error");
  if (bus === "spi") {
    const v = c6Spi(b);
    note(page, t("Bus (from the board file): SPI full duplex, mode {mode}", { mode: v.spi_mode }));
    note(page, t("C6 pins (from the board file): CLK {clk}, MOSI {mosi}, MISO {miso}, CS {cs}, handshake {hs}, data ready {dr}", { clk: v.spi_clk, mosi: v.spi_mosi, miso: v.spi_miso, cs: v.spi_cs, hs: v.spi_hs, dr: v.spi_dr }));
  } else if (bus === "spi_hd") {
    const v = c6Spi(b);
    const data = ["spi_d0", "spi_d1", "spi_d2", "spi_d3"].slice(0, v.spi_lines).map((f, i) => `D${i} ${v[f]}`).join(", ");
    note(page, v.spi_lines > 1 ? t("Bus (from the board file): SPI half duplex, {count} data lines, mode {mode}", { count: v.spi_lines, mode: v.spi_mode }) : t("Bus (from the board file): SPI half duplex, {count} data line, mode {mode}", { count: v.spi_lines, mode: v.spi_mode }));
    note(page, t("C6 pins (from the board file): CLK {clk}, CS {cs}, data ready {dr}, {data}", { clk: v.spi_clk, cs: v.spi_cs, dr: v.spi_dr, data }));
  } else note(page, t("Connection to the C6: SDIO, 4-bit, on the P4's SDMMC controller"));
  if (bus !== "sdio")
    note(page, t("Read-only here, set in the board file. The panel writes them after our image on the C6 (32 bytes); the C6 keeps them in its own NVS and starts the right bus from its first boot, the minimal image too."));
}
async function languageLoad(link, language) {
  status(t("Panel language: {name}", { name: language.name }));
  const deadline = Date.now() + CORE_READY_MS;
  const storageDeadline = Date.now() + DISK_MS;
  const waits = (text) => text.includes(LANGUAGE_RETRY);
  let nvs = !!language.folder?.nvs;
  let waiting = false;
  let ok, error;
  for (;;) {
    try {
      [ok, error] = await link.command(LANGUAGE_COMMAND, nvs ? { path: language.path, nvs } : { path: language.path });
      if (ok || nvs || !waits(error)) break;
      if (Date.now() > storageDeadline) {
        log("[language] the storage of the language folder did not come; the panel is asked to keep the language inside");
        nvs = true;
        continue;
      }
      if (!waiting) log("[language] the storage of the language folder is not ready; asking again at the panel's next lines");
      waiting = true;
      const next = lineWatch(link, (line) => !waits(line));
      try {
        await withTimeout(next.seen, Math.max(0, storageDeadline - Date.now()));
      } finally {
        next.stop();
      }
    } catch (err) {
      const absent = noCommand(LANGUAGE_COMMAND, err);
      if (absent !== err) {
        log("[language] " + absent.message);
        progress(LANGUAGE_BAR, 0, 1, t("not loaded"));
        return "";
      }
      ok = false;
      error = err;
      if (Date.now() > deadline) break;
      await sleep(1000);
    }
  }
  progress(LANGUAGE_BAR, ok ? 1 : 0, 1, ok ? language.name : t("not loaded"));
  let text = "";
  if (!ok) text = new Message("The panel language {name} was NOT loaded ({error}): the panel shows the firmware's own language. Copy the file {file} into the language folder first, then it can be chosen on the panel under Settings > Language.", { name: language.name, error, file: language.file });
  else if (error) text = new Message("The panel shows {name} now, but not after its next start ({error}).", { name: language.name, error });
  else if (nvs) text = new Message("The panel language {name} is kept inside the panel, because the storage was not there.", { name: language.name });
  log(`[language] ${LANGUAGE_COMMAND} ${language.path}: ${ok ? "ok" : "failed"}${text ? ". " + text : ""}`);
  return text ? " " + shown(text) : "";
}
async function bundleRelease(link) {
  let ok = false;
  let error;
  try {
    [ok, error] = await link.command("package_bundle_release", {});
  } catch (err) {
    error = noCommand("package_bundle_release", err).message;
  }
  log("[bundle] package_bundle_release: " + (ok ? "ok" : error + "; the RAM disk is given back at the next restart"));
}
async function c6Install(link, p) {
  const r = c6Rules();
  if (!p.c6.length) return;
  status(t("C6 firmware"));
  const call = async (command, data) => {
    let ok, error, answer;
    try {
      [ok, error, answer] = await link.command(command, data);
    } catch (err) {
      throw new Failed("{command}: {error}", { command, error: noCommand(command, err) });
    }
    log(`[c6] ${command} ${Object.keys(data).length ? JSON.stringify(data) : ""}: ${ok ? "ok" : error}`);
    return [ok, error, answer];
  };
  const state = async () => {
    const [ok, error, answer] = await call("c6_update_state", {});
    if (!ok) throw new Failed("{command}: {error}", { command: "c6_update_state", error });
    return typeof answer === "string" ? JSON.parse(answer) : answer || {};
  };
  let [ok, error] = await call("c6_update_source", { path: r.ramdisk_manifest });
  if (!ok) throw new Failed("{command}: {error}", { command: "c6_update_source", error });
  [ok, error] = await call("c6_update_check", {});
  if (!ok) throw new Failed("{command}: {error}", { command: "c6_update_check", error });
  let s = await state();
  const checkEnd = Date.now() + r.check_s * 1000;
  while (!s.latest && Date.now() < checkEnd) {
    await sleep(1000);
    s = await state();
  }
  if (!s.latest) throw new Failed("the panel read no C6 image from {path} (its log names why)", { path: r.ramdisk_manifest });
  const target = s.latest;
  if (s.current === target) {
    progress(C6_BAR, 1, 1, t("C6 runs {version}", { version: target }));
    log("[c6] the C6 already runs " + target);
    await call("c6_update_source", { path: "" });
    return;
  }
  log(`[c6] C6 runs ${s.current || "an unknown firmware"}, installing ${target}`);
  const firstLine = link.lines.length;
  [ok, error] = await call("c6_update_install", {});
  if (!ok) throw new Failed("{command}: {error}", { command: "c6_update_install", error });
  const end = Date.now() + r.install_s * 1000;
  let started = false;
  while (Date.now() < end) {
    await sleep(2000);
    let restarted = -1;
    for (let n = link.lines.length - 1; n >= firstLine; n--) if (/rst:0x|ESP-ROM:/.test(link.lines[n])) { restarted = n; break; }
    if (restarted >= 0 && !link.lines.slice(restarted).some((line) => line.includes(BOOT_UP))) continue;
    try {
      s = await state();
    } catch (err) {
      log("[c6] " + err.message + "; asking again");
      continue;
    }
    if (s.installing) {
      started = true;
      progress(C6_BAR, Number(s.progress) || 0, 100, (Number(s.progress) || 0) + " %");
      continue;
    }
    if (s.current === target) {
      progress(C6_BAR, 100, 100, t("C6 up: {version}", { version: target }));
      log("[c6] the C6 runs " + target + (restarted >= 0 ? ", the panel restarted after it" : ""));
      await call("c6_update_source", { path: "" });
      return;
    }
    if (started && restarted < 0 && s.latest === target) throw new Failed("C6 install ended on {version}, not {target} (the panel's log names why; the panel itself is installed, the C6 can be installed later from its C6 update)", { version: s.current || new Message("no version"), target });
    if (restarted >= 0) throw new Failed("the panel restarted after the C6 install, the C6 runs {version}, not {target}", { version: s.current || new Message("no version"), target });
  }
  throw new Failed("C6 install: not done within {seconds} s", { seconds: r.install_s });
}
function busesBox(page, build, b, choices, pinRow, full = true) {
  const users = busUsers(build, choices);
  const needed = Object.keys(users).filter((slot) => !slotFixed(b, slot) && busMissing(b, slot).length);
  if (!full && !needed.length) return;
  head(page, full ? t("Buses for your devices") : t("Buses your packages need"));
  if (!full) note(page, t("A ticked package uses a bus the board does not have: set its pins here."));
  const rank = (spec) => (SLOT_ORDER.includes(spec.section) ? SLOT_ORDER.indexOf(spec.section) : SLOT_ORDER.length);
  const others = [];
  for (const [slot, spec] of Object.entries(index.rules.slots).sort(([, x], [, y]) => rank(x) - rank(y))) {
    if (!slotKnown(slot)) continue;
    if (!full && !needed.includes(slot)) continue;
    const title = slotTitle(slot);
    if (slotFixed(b, slot)) {
      const boardUsers = users[slot] || [];
      const [, fixedBody] = optBox(page, title, [t("the board's, read-only"), boardUsers.length ? t("used by {packages}", { packages: boardUsers.join(", ") }) : t("not used by a ticked package"), boardSlotPins(b, slot).join(", ")].join("; "), false);
      for (const key of spec.pins) {
        if (!(spec.board + key in b)) continue;
        const wrap = document.createElement("label");
        wrap.className = "row";
        wrap.append(key.toUpperCase());
        const input = document.createElement("input");
        input.type = "text";
        input.value = b[spec.board + key];
        input.disabled = true;
        wrap.append(input);
        fixedBody.append(wrap);
      }
      note(fixedBody, t("Set by the board file, not changeable here."));
      continue;
    }
    const keys = slotKeys(slot);
    const given = keys.filter((key) => get(spec.section, `${slot}.${key}`) !== undefined);
    const used = users[slot] || [];
    if (!used.length && !given.length && !busesAdded.has(slot)) {
      others.push([slot, title]);
      continue;
    }
    const missing = used.length ? busMissing(b, slot) : [];
    const detail = (used.length ? t("used by {packages}", { packages: used.join(", ") }) : t("not used by a ticked package")) + "; "
      + (given.length ? given.map((key) => `${key} ${get(spec.section, `${slot}.${key}`)}`).join(", ") : t("not set"));
    const [box, body] = optBox(page, title, detail, missing.length > 0 || (slot in busesOpen ? busesOpen[slot] : busesAdded.has(slot)));
    box.addEventListener("toggle", () => (busesOpen[slot] = box.open));
    if (missing.length) note(body, t("Needed by {packages}: {pins}.", { packages: used.join(", "), pins: missing.map((key) => key.toUpperCase()).join(" / ") }), "error");
    if (spec.section === SPI_SECTION && keys.includes("lines")) spiRows(body, slot, spec, keys, pinRow);
    else for (const key of keys) slotRow(body, slot, spec, key, pinRow);
    if (!used.length) button(body, t("Remove"), () => {
      for (const key of keys) set(spec.section, `${slot}.${key}`, null);
      busesAdded.delete(slot);
      delete busesOpen[slot];
      render();
    }, false, "small-button ghost");
  }
  if (!full) return;
  if (others.length) {
    const wrap = document.createElement("label");
    wrap.className = "row";
    wrap.append(rowText(t("Set up another bus or port")));
    const select = document.createElement("select");
    select.append(new Option(t("choose..."), ""));
    for (const [slot, title] of others) select.append(new Option(title, slot));
    select.addEventListener("change", () => {
      if (!select.value) return;
      busesAdded.add(select.value);
      render();
    });
    wrap.append(select);
    page.append(wrap);
  }
  const free = freePins(b, build.info.catalog, null, null);
  if (free) {
    const open = others.filter(([slot]) => index.rules.slots[slot].section === SPI_SECTION);
    const hardwareOpen = open.filter(([slot]) => !index.rules.slots[slot].software).length;
    const byPins = Math.floor(free.length / 3);
    const hardware = Math.min(hardwareOpen, byPins);
    const software = Math.min(open.length - hardwareOpen, byPins - hardware);
    note(page, t("Free pins: {pins}. SPI buses that can still be set up: {hardware} hardware, {software} software (a bus takes 3 pins, each device on it one more for its chip select).", { pins: free.length, hardware, software }));
  }
  note(page, t("A bus appears here when a package you tick uses it; the board's own buses are fixed with their pins. The SPI pin fields follow the data lines: 1 = CLK, MOSI, MISO; 2 = CLK, D0, D1; 4 = CLK, D0, D1, D2, D3."));
}
function boardBox(page, build, b) {
  head(page, t("Installed with the firmware (from your board)"));
  if (!index.boards[get(FLASHER, "board")]) {
    note(page, t("Choose a board first (step {step}).", { step: stepTitles()[0] }), "muted");
    return;
  }
  let names;
  try {
    names = corePlan(b, build)[0];
  } catch (err) {
    note(page, shown(err), "error");
    return;
  }
  const title = (name) => build.info.titles?.[name] || name;
  const items = names.filter((name) => name in index.rules.core).map((name) => {
    const spec = index.rules.core[name];
    const key = spec.feature || (spec.model_package ? spec.model_key || spec.when[0] : null);
    const detail = [key && b[key] ? String(b[key]) : "", spec.bus_key && b[spec.bus_key] ? slotTitle(b[spec.bus_key]) : ""];
    return [title(name), detail.filter(Boolean).join(", ")];
  });
  for (const name of boardAudio(b, build, true, names)[1]) items.push([title(name), ""]);
  const grid = document.createElement("div");
  grid.className = "tiles";
  for (const [text, detail] of items) {
    const cell = document.createElement("div");
    cell.className = "tile fixed";
    cell.append("✓ " + text);
    if (detail) {
      const small = document.createElement("small");
      small.textContent = " " + detail;
      cell.append(small);
    }
    grid.append(cell);
  }
  page.append(grid);
  note(page, items.length ? t("Fixed. Pins, addresses and buses of these come from the board file.") : t("Nothing: the board file names no hardware the build has a corepackage for."));
}
function tile(grid, title, hints, on, disabled, toggle) {
  const cell = document.createElement("div");
  cell.className = "tile" + (on ? " on wide" : "") + (disabled ? " off" : "");
  const top = document.createElement("label");
  top.className = "thead";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = on;
  input.disabled = disabled;
  input.addEventListener("change", () => toggle(input.checked));
  const text = document.createElement("span");
  const strong = document.createElement("strong");
  strong.textContent = title;
  text.append(strong);
  if (hints.length) {
    const small = document.createElement("small");
    small.textContent = hints.join("; ");
    text.append(small);
  }
  top.append(input, text);
  cell.append(top);
  grid.append(cell);
  if (!on) return null;
  const opts = document.createElement("div");
  opts.className = "opts";
  cell.append(opts);
  return opts;
}
function tileLine(parent, label = "") {
  const line = document.createElement("div");
  line.className = "line";
  if (label) {
    const lab = document.createElement("span");
    lab.textContent = label;
    line.append(lab);
  }
  parent.append(line);
  return line;
}
function infoRow(parent, label, entries) {
  const wrap = document.createElement("div");
  wrap.className = "row";
  wrap.append(rowText(label));
  const select = document.createElement("select");
  for (const entry of entries) select.append(new Option(entry));
  wrap.append(select);
  parent.append(wrap);
}
function busText(b, slot) {
  const title = slotTitle(slot);
  if (!index.rules.slots[slot]) return title;
  return slotFixed(b, slot) ? t("{bus}, the board's ({pins})", { bus: title, pins: boardSlotPins(b, slot).join(", ") }) : t("{bus}, yours", { bus: title });
}
function busRow(parent, b, section, l, label) {
  const wrap = document.createElement("label");
  wrap.className = "row";
  wrap.append(rowText(label));
  const select = document.createElement("select");
  const slots = l.choices.split(",").map((x) => x.trim()).filter(Boolean);
  const current = get(section, l.path) || l.default;
  for (const value of slots.includes(current) ? slots : [...slots, current]) select.append(new Option(busText(b, slotOf(value) || value), value));
  select.value = current;
  select.addEventListener("change", () => {
    set(section, l.path, select.value === l.default ? null : select.value);
    render();
  });
  wrap.append(select);
  parent.append(wrap);
  const slot = slotOf(current);
  const missing = busMissing(b, slot);
  if (missing.length) note(parent, t("{bus} has no {pins} yet: set them under Buses for your devices.", { bus: slotTitle(slot), pins: missing.map((key) => key.toUpperCase()).join(" / ") }), "error");
}
function featuresOf(build, name) {
  return (build.info.features[name] ?? "").split(";").filter(Boolean).map((f) => f.split("="));
}
function featureMissing(build, b, feature) {
  const [, hard] = treeRead(build.tree);
  const core = coreNames(build, b);
  const missing = new Set();
  for (const group of (feature[3] || "").split(",").map((x) => x.trim()).filter(Boolean)) {
    const lacks = group.split("|").map((dep) => [...hardwareNeeds(hard, dep)].filter((need) => !core.includes(need)));
    if (lacks.every((list) => list.length > 0)) for (const need of lacks[0]) missing.add(hardwareTitles()[need] || need);
  }
  return [...missing].sort();
}
function featuresOn(build, name) {
  const stored = get("package " + name, FEATURES_PATH);
  const ids = stored === undefined ? null : String(stored).replace(/;+$/, "").split(",").map((x) => x.trim());
  return featuresOf(build, name).filter((f) => (ids ? ids.includes(f[0]) : f[1] === "1"));
}
function featureSelections(build, b) {
  const out = [];
  const core = coreNames(build, b);
  for (const name of listedNames()) {
    if (core.includes(name)) continue;
    const on = featuresOn(build, name);
    const usable = on.filter((f) => !featureMissing(build, b, f).length);
    if (usable.length !== on.length) out.push([name, usable.map((f) => f[0]).join(",") + ";"]);
  }
  return out;
}
function featuresLine(parent, build, b, name) {
  const features = featuresOf(build, name);
  if (!features.length) return;
  const section = "package " + name;
  const stored = get(section, FEATURES_PATH);
  const chosen = stored === undefined
    ? new Set(features.filter((f) => f[1] === "1").map((f) => f[0]))
    : new Set(String(stored).replace(/;+$/, "").split(",").map((x) => x.trim()).filter(Boolean));
  const line = tileLine(parent, t("Features"));
  const boxes = [];
  for (const f of features) {
    const label = document.createElement("label");
    label.className = "ft";
    const box = document.createElement("input");
    box.type = "checkbox";
    const missing = featureMissing(build, b, f);
    box.disabled = missing.length > 0;
    box.checked = !box.disabled && chosen.has(f[0]);
    box.addEventListener("change", () => {
      set(section, FEATURES_PATH, boxes.filter(([, input]) => input.checked).map(([id]) => id).join(",") + ";");
      renderSummary();
    });
    boxes.push([f[0], box]);
    label.append(box, rowText(missing.length ? t("{feature} (not on this board: {hardware})", { feature: f[2] || f[0], hardware: missing.join(", ") }) : f[2] || f[0]));
    line.append(label);
  }
}
function packageOptions(opts, build, b, c, choices, storages, pinRow) {
  const section = "package " + c.name;
  const lines = (build.info.catalog[c.name] || []).filter((l) => !securityOption(l));
  const shown = new Set();
  const take = (list) => {
    for (const l of list) shown.add(l.path);
    return list;
  };
  featuresLine(opts, build, b, c.name);
  const buses = take(lines.filter(busLine));
  for (const l of buses) {
    const kind = { [SPI_SECTION]: t("SPI bus"), [I2C_SECTION]: t("I2C bus") }[index.rules.slots[slotOf(l.choices.split(",")[0].trim())]?.section] || readable(l.path);
    busRow(opts, b, section, l, buses.length > 1 ? `${kind} (${l.path})` : kind);
  }
  const tip = (input, l) => {
    if (input?.parentElement) input.parentElement.title = l.path;
    return input;
  };
  if (c.name === SD_STORAGE) {
    const board = sdCorePaths();
    take(lines.filter((l) => board.has(l.path)));
    if (buses.length) note(opts, t("The card needs its SPI bus alone: nothing else may use that bus."));
    for (const l of take(lines.filter((x) => x.type === "pin" && x.path.endsWith(".cs_pin")))) tip(pinRow(opts, t("Chip select"), section, section, l.path), l);
    for (const l of take(lines.filter((x) => x.path.endsWith(".mhz")))) tip(row(opts, t("Speed (MHz, default {value})", { value: l.default }), section, l.path), l);
  }
  for (const l of take(lines.filter(mustSet))) tip(optionRow(opts, c.name, l, pinRow, readable(l.path)), l);
  for (const l of take(lines.filter((l) => l.type === "pin" && l.default === "?"))) tip(optionRow(opts, c.name, l, pinRow, readable(l.path)), l);
  const lists = take(lines.filter((l) => l.type === "usb_list"));
  for (const l of lists) {
    const input = tip(row(opts, `${readable(l.path)} (VID:PID, VID:PID ...)`, section, l.path), l);
    const preset = String(l.default ?? "").trim();
    if (preset && preset !== "-") input.placeholder = t("build default: {value}", { value: preset });
  }
  if (lists.length) note(opts, t("Optional for most devices: the USB host passes each device to the right driver by its interface type. With both lists empty, every device is accepted."));
  if (c.name === USB_HOST) {
    take(lines.filter((l) => l.path.endsWith(USB_FULL_SPEED_ONLY)));
    usbPorts(opts, build, b);
  }
  if (c.name === USB_WIFI) {
    infoRow(opts, t("Your adapter"), USB_WIFI_CHIPS.map(([chip, file]) => `${chip} (${file})`));
    note(opts, t("For information: the supported chips; each needs its firmware file."));
    for (const l of take(lines.filter((x) => x.path.endsWith(FIRMWARE_PATH)))) {
      storageRow(opts, t("Firmware folder"), storages, get(section, l.path), "", (v) => set(section, l.path, v));
      note(opts, t("Holds the firmware file named above."));
    }
  }
  if (c.name === USB_ETHERNET) {
    infoRow(opts, t("Supported"), USB_ETHERNET_CHIPS);
    note(opts, t("For information: these adapters work, no firmware file needed."));
  }
  if (c.name === GAMES) {
    storageRow(opts, t("Core folder"), storages, get(STORAGE, "install"), CORE_FOLDER, (v) => set(STORAGE, "install", v));
    note(opts, storages.length ? t("The system cores are installed here as files.") : t("No storage with a file system on this panel: the cores need one (the board's SD slot, USB storage or the external SPI flash with a file system)."), storages.length ? "explain" : "error");
  }
  const other = lines.filter((l) => !shown.has(l.path));
  const line = tileLine(opts);
  const safeLabel = document.createElement("label");
  safeLabel.className = "toggle safe";
  const safe = document.createElement("input");
  safe.type = "checkbox";
  safe.checked = packagesKeptSafe().has(c.name);
  safe.addEventListener("change", () => {
    const kept = packagesKeptSafe();
    if (safe.checked) kept.add(c.name);
    else kept.delete(c.name);
    const now = packagesSelected();
    if (safe.checked) now.add(c.name);
    packagesListSet(choices, now, kept);
  });
  const track = document.createElement("span");
  track.className = "track";
  const safeText = document.createElement("span");
  safeText.textContent = t("keep in safe mode");
  safeLabel.append(safe, track, safeText);
  line.append(safeLabel);
  if (!other.length) return;
  const open = moreOpen.has(c.name);
  button(line, open ? t("fewer options") : t("more options ({count})", { count: other.length }), () => {
    if (open) moreOpen.delete(c.name);
    else moreOpen.add(c.name);
    render();
  }, false, "small-button ghost");
  if (open) for (const l of other) optionRow(opts, c.name, l, pinRow);
}
function flashToggle(on) {
  const spec = flashSpec();
  set(FLASHER, FLASH_TILE, on ? "1" : null);
  if (!on) {
    const from = flashSlot();
    for (const key of FLASH_KEYS) set(spec.section, `${from}.${key}`, null);
    set(FLASHER, FLASH_BUS, null);
  }
  render();
}
function flashOptions(opts, b, pinRow) {
  const spec = flashSpec();
  const slot = flashSlot();
  const path = (key) => `${slot}.${key}`;
  const busPins = spec.pins.filter((key) => !FLASH_KEYS.includes(key));
  if (spiSlots().length > 1) row(opts, t("SPI bus"), spec.section, "", { choices: spiSlots().filter((s) => !index.rules.slots[s].software), onChange: flashMove }).value = slot;
  if (slotFixed(b, slot)) note(opts, t("On the board's {bus} ({pins}).", { bus: slotTitle(slot), pins: boardSlotPins(b, slot).join(", ") }));
  else if (!busPins.some((key) => get(spec.section, path(key)) !== undefined)) note(opts, t("Needs the pins of the {bus}: set them under Buses for your devices.", { bus: slotTitle(slot) }), "error");
  pinRow(opts, t("Chip select"), spec.section, slot, path("cs"));
  if (spec.keys.includes("mhz")) row(opts, t("Speed (MHz)"), spec.section, path("mhz"));
  const sizeRow = (label, key) => {
    if (!spec.keys.includes(key)) return;
    const stored = Number(get(spec.section, path(key)));
    const input = row(opts, label, spec.section, path(key), {
      onChange: (v) => {
        const text = v.trim();
        const mb = Number(text);
        if (text && (!Number.isFinite(mb) || mb < 0)) return status(t("{label}: a number of MB", { label }), "error");
        set(spec.section, path(key), text ? String(Math.round(mb * 1024)) : null);
        render();
      },
    });
    input.value = get(spec.section, path(key)) !== undefined && Number.isFinite(stored) ? String(stored / 1024) : "";
  };
  sizeRow(t("File system size (MB), mounted as {mount}; 0: none", { mount: FLASH_MOUNT }), "fs");
  sizeRow(t("Package partition size (MB), {partition}; 0: none", { partition: FLASH_PARTITION }), "pkg");
  if (spec.keys.includes("excl")) {
    row(opts, t("Alone on the bus (1 / 0)"), spec.section, path("excl"), { choices: ["1", "0"], empty: t("not set"), onChange: (v) => (set(spec.section, path("excl"), v), render()) });
    note(opts, t("1: nothing else may use this SPI bus, the flash is read and written in the background. 0: other devices may share the bus, the flash then works in small steps between them."));
  }
  if (spec.keys.includes("fmt")) row(opts, t("Format ({choices})", { choices: index.rules.key_help.fmt || "fmt" }), spec.section, path("fmt"));
}
function needsOf(build, hard, name, choices, core) {
  const all = withDeps(build, [name], core, hard);
  return choices.map((c) => c.name).filter((dep) => dep !== name && all.has(dep));
}
function neededBy(build, choices, selected, core) {
  const [, hard] = treeRead(build.tree);
  const titles = Object.fromEntries(choices.map((c) => [c.name, c.title]));
  const users = {};
  for (const name of selected) if (name in titles) for (const dep of needsOf(build, hard, name, choices, core)) (users[dep] ||= []).push(titles[name]);
  return users;
}
function listDrop(build, choices, removed, core) {
  const [, hard] = treeRead(build.tree);
  const tiles = new Set(choices.map((c) => c.name));
  const entries = listEntries();
  const left = entries.filter((e) => tiles.has(entryName(e)) || !needsOf(build, hard, entryName(e), choices, core).some((dep) => removed.has(dep)));
  if (left.length !== entries.length) set("packages", "list", left.join(",") || index.rules.packages.empty);
}
function usbDevices(build) {
  const [, hard] = treeRead(build.tree);
  return new Set((build.info.packages || []).map((c) => c.name).filter((name) => name !== USB_HOST && withDeps(build, [name], new Set(), hard).has(USB_HOST)));
}
function packageItems(build, b, choices) {
  const selected = packagesSelected();
  const core = coreNames(build, b);
  const advised = recommended(build, b);
  const users = neededBy(build, choices, selected, core);
  const builtIn = coreNames(build, board(true)).some(cameraSensor);
  const items = choices.filter((c) => c.name !== CSI_CAMERA && !(builtIn && cameraSensor(c.name))).map((c) => {
    const missing = c.needs.filter((need) => !core.includes(need.name));
    let note = "";
    let kind = "";
    if (missing.length) [note, kind] = [t("Needs {hardware}: not on this board", { hardware: missing.map((need) => hardwareTitles()[need.name] || need.label).join(", ") }), "off"];
    else if (users[c.name]) [note, kind] = [t("Needed by {packages}", { packages: users[c.name].join(", ") }), ""];
    else if (c.name === SD_STORAGE) [note, kind] = [t("On an SPI adapter"), ""];
    else if (advised.has(c.name)) [note, kind] = [t("Recommended"), "rec"];
    return { key: c.name, title: c.title, group: c.group, on: selected.has(c.name) || !!users[c.name], off: missing.length > 0, locked: !!users[c.name], note, kind, choice: c };
  });
  if (flashSpec()) items.push({ key: FLASH_TITLE, title: FLASH_TITLE, group: FLASH_GROUP, on: !!(flashTicked() || flashStored()), off: false, note: "", kind: "", flash: true });
  const own = coreNames(build, board(true));
  for (const c of build.info.packages || []) {
    if (c.group !== FLASH_GROUP || !own.includes(c.name)) continue;
    const camera = c.name.startsWith("csi_");
    items.push({ key: c.name, title: c.title, group: c.group, on: core.includes(c.name), off: false, locked: !camera, note: t("From the board"), kind: "", choice: c, board: true });
  }
  return items.sort((x, y) => Number(x.off) - Number(y.off) || x.title.toLowerCase().localeCompare(y.title.toLowerCase()));
}
function cameraSensor(name) {
  const prefix = index.rules.core?.[CSI_CAMERA]?.model_package;
  return !!prefix && name.startsWith(prefix) && name !== CSI_CAMERA;
}
function setupFill(parent, build, b, item, choices, pinRow) {
  if (item.flash) return flashOptions(parent, b, pinRow);
  packageOptions(parent, build, b, item.choice, choices, storagesOf(build, b), pinRow);
  const camera = cameraSensor(item.key) && choices.find((c) => c.name === CSI_CAMERA);
  if (camera) packageOptions(parent, build, b, camera, choices, storagesOf(build, b), pinRow);
}
function setupNeeded(build, b, item) {
  if (!item.on || item.flash || item.board) return 0;
  const section = "package " + item.key;
  let count = item.key === GAMES && !get(STORAGE, "install") ? 1 : 0;
  if (cameraSensor(item.key)) count += setupNeeded(build, b, { key: CSI_CAMERA, on: true });
  for (const l of build.info.catalog[item.key] || []) {
    if (securityOption(l) || get(section, l.path) !== undefined) continue;
    if (mustSet(l) && !presetOf(item.key, l)) count++;
    else if (l.type === "pin" && l.default === "?" && !presetOf(item.key, l)) count++;
  }
  return count;
}
function packageToggle(build, b, choices, item, on) {
  if (item.flash) return flashToggle(on);
  if (item.board) {
    if (!item.locked) set(FLASHER, "camera", on ? null : "off");
    return render();
  }
  const now = packagesSelected();
  const kept = packagesKeptSafe();
  if (on) {
    now.add(item.key);
    for (const dep of needsOf(build, treeRead(build.tree)[1], item.key, choices, coreNames(build, b))) now.add(dep);
  } else {
    if (item.key === USB_HOST) set(FLASHER, USB_FS_KEY, null);
    now.delete(item.key);
    kept.delete(item.key);
    moreOpen.delete(item.key);
    set("package " + item.key, FEATURES_PATH, null);
    for (const l of build.info.catalog[item.key] || []) if (!securityOption(l)) set("package " + item.key, l.path, null);
    if (setupOpen === item.key) setupOpen = null;
  }
  if (cameraSensor(item.key) && choices.some((c) => c.name === CSI_CAMERA)) {
    if (on) now.add(CSI_CAMERA);
    else if (![...now].some(cameraSensor)) {
      now.delete(CSI_CAMERA);
      kept.delete(CSI_CAMERA);
      set("package " + CSI_CAMERA, FEATURES_PATH, null);
      for (const l of build.info.catalog[CSI_CAMERA] || []) if (!securityOption(l)) set("package " + CSI_CAMERA, l.path, null);
    }
  }
  packagesListSet(choices, now, kept);
  if (on) addressesDefault(build);
  else listDrop(build, choices, new Set([item.key]), coreNames(build, b));
  if (on && setupNeeded(build, b, { ...item, on: true })) setupOpen = item.key;
  render();
}
function packageBrowser(page, build, b, choices, pinRow) {
  const items = packageItems(build, b, choices);
  const search = packageSearch.trim().toLowerCase();
  const groups = PACKAGE_GROUPS.filter((g) => items.some((i) => i.group === g));
  if (!groups.includes(packageGroup) && packageGroup !== TICKED) packageGroup = groups[0];
  const shell = document.createElement("div");
  shell.className = "pkg-browser";
  const nav = document.createElement("nav");
  nav.className = "pkg-nav";
  const find = document.createElement("input");
  find.type = "search";
  find.placeholder = t("Search");
  find.value = packageSearch;
  find.addEventListener("input", () => {
    packageSearch = find.value;
    const at = find.selectionStart;
    render();
    const again = document.querySelector(".pkg-nav input[type=search]");
    again?.focus();
    again?.setSelectionRange(at, at);
  });
  nav.append(find);
  const entry = (key, label, on, all) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pkg-cat" + (!search && packageGroup === key ? " current" : "");
    const name = document.createElement("span");
    name.textContent = label;
    const count = document.createElement("span");
    count.className = "count" + (on ? " some" : "");
    count.textContent = all === null ? String(on) : `${on}/${all}`;
    btn.append(name, count);
    btn.addEventListener("click", () => {
      packageGroup = key;
      packageSearch = "";
      render();
    });
    nav.append(btn);
  };
  for (const g of groups) {
    const inGroup = items.filter((i) => i.group === g);
    entry(g, groupTitles()[g] || g, inGroup.filter((i) => i.on).length, inGroup.length);
  }
  const ticked = items.filter((i) => i.on);
  const sep = document.createElement("hr");
  nav.append(sep);
  entry(TICKED, t("Ticked"), ticked.length, null);
  const reset = document.createElement("button");
  reset.type = "button";
  reset.className = "pkg-reset";
  reset.textContent = t("Back to recommended");
  reset.addEventListener("click", () => {
    for (const name of listedNames()) {
      set("package " + name, FEATURES_PATH, null);
      for (const l of build.info.catalog[name] || []) if (!securityOption(l)) set("package " + name, l.path, null);
    }
    const before = packagesSelected();
    const advised = recommended(build, b);
    packagesListSet(choices, advised, new Set());
    listDrop(build, choices, new Set([...before].filter((name) => !advised.has(name))), coreNames(build, b));
    set(FLASHER, USB_FS_KEY, null);
    addressesDefault(build);
    setupOpen = null;
    render();
  });
  nav.append(reset);
  const pane = document.createElement("div");
  pane.className = "pkg-pane";
  const shown = search
    ? items.filter((i) => i.title.toLowerCase().includes(search) || i.key.includes(search))
    : packageGroup === TICKED ? ticked : items.filter((i) => i.group === packageGroup);
  const cards = document.createElement("div");
  cards.className = "pkg-cards";
  if (!search && packageGroup === FLASH_GROUP) {
    const devices = usbDevices(build);
    const sectionOf = (key) => DRIVER_SECTIONS.find(([, test]) => test(key, devices))[0];
    for (const [name] of DRIVER_SECTIONS) {
      const inSection = shown.filter((i) => sectionOf(i.key) === name);
      if (!inSection.length) continue;
      const [box, body] = optBox(pane, driverSectionTitles()[name], `${inSection.filter((i) => i.on).length}/${inSection.length}`, driverSectionsOpen.has(name));
      box.addEventListener("toggle", () => (box.open ? driverSectionsOpen.add(name) : driverSectionsOpen.delete(name)));
      const cardOf = (item) => packageCard(build, b, choices, item, pinRow, false);
      if (name === "USB") usbSection(body, build, b, choices, inSection, cardOf);
      else if (name === "Gamepad UI") gamepadUiSection(body, build, inSection, cardOf);
      else cardsOf(body, inSection, cardOf);
    }
  } else for (const item of shown) cards.append(packageCard(build, b, choices, item, pinRow, search || packageGroup === TICKED));
  if (!shown.length) {
    const empty = document.createElement("p");
    empty.className = "pkg-empty";
    empty.textContent = search ? t("No package matches.") : t("Nothing ticked yet.");
    pane.append(empty);
  }
  pane.append(cards);
  shell.append(nav, pane);
  page.append(shell);
  setupDialog(build, b, choices, items, pinRow);
}
function cardsOf(parent, items, cardOf) {
  const grid = document.createElement("div");
  grid.className = "pkg-cards";
  for (const item of items) grid.append(cardOf(item));
  parent.append(grid);
  return grid;
}
function dependents(parent) {
  const box = document.createElement("div");
  box.className = "pkg-deps";
  parent.append(box);
  return box;
}
function usbSection(body, build, b, choices, items, cardOf) {
  const host = items.find((i) => i.key === USB_HOST);
  const devices = items.filter((i) => i !== host);
  const [, hard] = treeRead(build.tree);
  const core = coreNames(build, b);
  const parentOf = (key) => (hard[key] || []).find((dep) => devices.some((i) => i.key === dep)) || USB_HOST;
  const also = (item) => {
    const own = (hard[item.key] || []).filter((dep) => !/^(lib_|comp_)|\|/.test(dep) && !core.includes(dep) && dep !== parentOf(item.key) && dep !== USB_HOST);
    return item.note || !own.length ? item : { ...item, note: t("Also needs {packages}", { packages: own.map((dep) => build.info.titles?.[dep] || dep).join(", ") }) };
  };
  note(body, t("Every USB device runs through USB host. Ticking a device turns USB host on."));
  if (host) {
    cardsOf(body, [host], cardOf).classList.add("base");
    if (host.on) usbPorts(body, build, b);
  }
  const branch = (parent, key) => {
    const own = devices.filter((i) => parentOf(i.key) === key);
    const box = dependents(parent);
    const single = own.filter((i) => !devices.some((d) => parentOf(d.key) === i.key));
    if (single.length) cardsOf(box, single.map(also), cardOf);
    for (const item of own.filter((i) => !single.includes(i))) {
      cardsOf(box, [also(item)], cardOf);
      branch(box, item.key);
    }
  };
  if (devices.length) branch(body, USB_HOST);
}
function usbPorts(parent, build, b) {
  const box = document.createElement("div");
  box.className = "usb-ports";
  parent.append(box);
  const speed = (build.info.catalog[USB_HOST] || []).find((l) => l.path.endsWith(USB_FULL_SPEED_ONLY));
  if (speed) {
    const section = "package " + USB_HOST;
    head(box, t("High-speed port"));
    cardGrid(box, t("High-speed port"), [
      { value: "false", title: t("High speed (480 Mbit/s)"), detail: t("For USB sticks, cameras and dongles. Behind a hub on this port only high-speed devices run: no keyboards, gamepads or USB speakers."), tags: [] },
      { value: "true", title: t("Full speed (12 Mbit/s)"), detail: t("Every device runs, also keyboards, gamepads and USB speakers behind a hub. USB sticks are slow, cameras that need high speed do not run."), tags: [] },
    ], coreNorm(get(section, speed.path) ?? speed.default), (v) => (set(section, speed.path, v === coreNorm(speed.default) ? null : v), render()));
  }
  const own = String(ownBoard()[USB_FS_KEY] ?? USB_FS_PINS_BUILD).toUpperCase();
  const current = String(b[USB_FS_KEY] ?? USB_FS_PINS_BUILD).toUpperCase();
  const used = new Set([...(index.rules.board_pins[get(FLASHER, "board")] || []), ...Object.keys(userPins(pinPathsOf(build.info.catalog))).map(Number)]);
  const details = {
    "24_25": t("Both ports are USB hosts (dual host). For keyboards, gamepads, receivers and USB speakers. The chip's own USB console (USB-JTAG) uses the same pins and is off after the install."),
    "26_27": t("Both ports are USB hosts (dual host). For keyboards, gamepads, receivers and USB speakers."),
    NONE: t("Only the high-speed port is a USB host. The chip's own USB console (USB-JTAG) stays usable."),
  };
  const items = Object.keys(USB_FS_PINS).filter((key) => key === own || key === current || !USB_FS_GPIOS[key].some((n) => used.has(n))).map((key) => ({
    value: key, title: key === "NONE" ? t("Off") : t("On, {pins}", { pins: "GPIO" + USB_FS_GPIOS[key].join("/") }), detail: details[key], tags: key === own ? [t("Default")] : [],
  }));
  head(box, t("Full-speed port"));
  cardGrid(box, t("Full-speed port"), items, current, (v) => (set(FLASHER, USB_FS_KEY, v === own ? null : v), render()));
}
function gamepadUiSection(body, build, pads, cardOf) {
  const [, hard] = treeRead(build.tree);
  note(body, t("Shows the gamepad and its pressed buttons on the panel's screen. The gamepad itself works without it."));
  const groups = new Set(pads.flatMap((i) => (hard[i.key] || []).filter((group) => group.includes("|"))));
  for (const group of groups) note(body, t("Needs one of: {packages}", { packages: group.split("|").map((name) => build.info.titles?.[name] || name).join(", ") }));
  cardsOf(body, pads, cardOf);
}
function packageCard(build, b, choices, item, pinRow, withGroup) {
  const card = document.createElement("div");
  card.className = "pkg-card" + (item.on ? " on" : "") + (item.off ? " off" : "");
  const main = document.createElement("label");
  main.className = "pkg-main";
  const sw = document.createElement("span");
  sw.className = "toggle pkg-switch";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = item.on;
  input.disabled = (item.off && !item.on) || !!item.locked;
  input.addEventListener("change", () => packageToggle(build, b, choices, item, input.checked));
  const track = document.createElement("span");
  track.className = "track";
  sw.append(input, track);
  const text = document.createElement("span");
  text.className = "pkg-text";
  const title = document.createElement("strong");
  title.textContent = item.title;
  text.append(title);
  const metaText = [withGroup ? groupTitles()[item.group] || item.group : "", item.note].filter(Boolean).join(" · ");
  if (metaText) {
    const meta = document.createElement("small");
    meta.className = "pkg-meta " + item.kind;
    meta.textContent = metaText;
    text.append(meta);
  }
  main.title = [item.title, metaText].filter(Boolean).join(" - ");
  main.append(sw, text);
  card.append(main);
  if (item.on && !item.board) {
    const probe = document.createElement("div");
    setupFill(probe, build, b, item, choices, pinRow);
    if (probe.childNodes.length) {
      const need = setupNeeded(build, b, item);
      const open = document.createElement("button");
      open.type = "button";
      open.className = "pkg-set " + (need ? "warn" : "ok");
      open.innerHTML = icon("gear") + (need ? `<span>${need}</span>` : "");
      if (need) open.title = need > 1 ? t("{title}: {count} values to set", { title: item.title, count: need }) : t("{title}: {count} value to set", { title: item.title, count: need });
      else open.title = t("Settings of {title}", { title: item.title });
      open.setAttribute("aria-label", open.title);
      open.addEventListener("click", () => {
        setupOpen = item.key;
        render();
      });
      card.append(open);
    }
  }
  return card;
}
function setupDialog(build, b, choices, items, pinRow) {
  let dlg = document.getElementById("pkg-setup");
  if (!dlg) {
    dlg = document.createElement("dialog");
    dlg.id = "pkg-setup";
    dlg.className = "pkg-dialog flasher";
    dlg.addEventListener("close", () => {
      if (!setupOpen) return;
      setupOpen = null;
      render();
    });
    document.body.append(dlg);
  }
  const item = items.find((i) => i.key === setupOpen && i.on);
  if (!item) {
    setupOpen = null;
    if (dlg.open) dlg.close();
    return;
  }
  const keep = dlg.querySelector(".pkg-dialog-body")?.scrollTop || 0;
  const head = document.createElement("header");
  const title = document.createElement("h3");
  title.textContent = item.title;
  const close = document.createElement("button");
  close.type = "button";
  close.className = "pkg-close";
  close.setAttribute("aria-label", t("Close"));
  close.textContent = "×";
  close.addEventListener("click", () => dlg.close());
  head.append(title, close);
  const body = document.createElement("div");
  body.className = "pkg-dialog-body";
  setupFill(body, build, b, item, choices, pinRow);
  const foot = document.createElement("footer");
  const need = setupNeeded(build, b, item);
  const state = document.createElement("span");
  state.className = "chip " + (need ? "warn" : "ok");
  state.textContent = need ? t("{count} still to set", { count: need }) : t("Ready");
  const done = document.createElement("button");
  done.type = "button";
  done.className = "button";
  done.textContent = t("Done");
  done.addEventListener("click", () => dlg.close());
  foot.append(state, done);
  dlg.replaceChildren(head, body, foot);
  if (!dlg.open) dlg.showModal();
  body.scrollTop = keep;
}

function confirmRow(parent, text, on, change) {
  const label = document.createElement("label");
  label.className = "confirm";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = on;
  input.addEventListener("change", () => change(input.checked));
  const words = document.createElement("b");
  words.textContent = text;
  label.append(input, words);
  parent.append(label);
}
function nextState() {
  $("next").disabled = busy || step === LAST_STEP || (step === 0 && !!index && c6Written(board()) && !c6Reached);
}
function wayPage() {
  const box = document.createElement("div");
  const title = document.createElement("h3");
  title.className = "step-title";
  title.textContent = t("How do you want to install P4NOS?");
  box.append(title);
  note(box, t("Two ways. Choose the one that fits your device, the next steps follow from it."), "step-lead");
  const choose = (next, file) => {
    if (next !== way) {
      if (way && index) status("", "");
      [step, alphaRead, updateShown, updateBuild] = [0, false, null, null];
    }
    way = next;
    wayFile = file;
    render();
  };
  cardGrid(box, t("How do you want to install P4NOS?"), [
    { value: false, icon: "usb", title: t("Over USB"), detail: t("For a new board or a fresh start. The board is connected to this computer with a USB cable. Everything on it is erased."),
      tags: [t("Chrome or Edge on a computer"), t("USB cable")] },
    { value: true, icon: "file", title: t("With an update file"), detail: t("For a device that already runs P4NOS or official ESPHome. This page makes a file and saves it. You then give the file to the device, without a cable."),
      tags: [t("Every browser, phone too"), t("No cable")] },
  ], wayFile || (way === WAY_USB ? false : undefined), (file) => file !== wayFile || !way ? choose(file ? null : WAY_USB, file) : null);
  if (wayFile) {
    head(box, t("What runs on the device now?"));
    const steps = (next) => t("{count} steps", { count: WAY_STEPS[next].length });
    cardGrid(box, t("What runs on the device now?"), [
      { value: WAY_PANEL, icon: "refresh", title: "P4NOS", detail: t("The panel gets the new version. Its settings stay."), tags: [steps(WAY_PANEL)] },
      { value: WAY_ESPHOME, icon: "swap", title: t("Official ESPHome"), detail: t("The device changes to P4NOS. ESPHome is gone afterwards. Network, passwords and packages come from what you enter here."), tags: [steps(WAY_ESPHOME)] },
    ], way, (next) => choose(next, true));
    note(box, t("Nothing yet, or something else? Then install over USB."));
  }
  const foot = document.createElement("div");
  foot.className = "foot";
  foot.append(document.createElement("span"));
  button(foot, t("Continue"), () => ((wayOpen = false), render(), window.scrollTo(0, 0)), !way, "");
  $("alpha").replaceChildren(box, foot);
}
function alphaPage() {
  const points = [
    way === WAY_PANEL ? [t("The settings of the panel stay."), t("The panel checks the file before it writes anything. If the update fails after that, you may have to install P4NOS again over USB.")]
      : way === WAY_ESPHOME ? [t("ESPHome on the device is replaced."), t("There is no way back over the network. To get ESPHome back, you flash it over USB.")]
      : [t("Everything on the board is erased."), t("The installer deletes the whole flash first. What was on it is gone unless you have your own copy.")],
    [t("Coprocessor firmware (ESP32-C6): only with a serial connection to it."), t("On many boards an ESP32-C6 sits next to the ESP32-P4 and does Wi-Fi and Bluetooth. For this coprocessor we also develop a firmware of our own: it takes the Bluetooth work off the P4, so Bluetooth gamepads and audio run better beside demanding apps such as the emulators. The firmware works, but writing it to the coprocessor is still being tested. If that fails, Wi-Fi and Bluetooth are gone until you flash the coprocessor over its own serial pins. If you cannot reach them, leave its firmware as it is.")],
    [t("Tested on few boards so far."), t("Not every board and display on the list has been tried by us. We are looking for people who test on other boards and send a log with what they find.")],
    [t("Things will change."), t("A new version can need a new installation. Save your settings before.")],
    [t("No warranty."), t("You use P4NOS at your own risk and as it is. We are not liable for damaged devices, lost data or anything else that follows from using it. Do not use it where a failure can hurt people or property.")],
    [t("A private project."), t("P4NOS is not a product of Espressif, ESPHome, Home Assistant or a board maker.")],
  ];
  const beta = [
    t("Built, still to be tested: firmware updates over the network (OTA)"),
    t("Built, still to be tested: switching from official ESPHome to P4NOS over the network (OTA)"),
    t("More tests of the safe mode"),
    t("A lot of bug fixing and testing"),
    t("More tests on devices we do not own. Several with different displays and chip revisions are covered already"),
    t("Better docs and READMEs"),
    t("Done: the official ESPHome changes up to 24 December 2026 are merged"),
  ];
  const list = (items) => {
    const ul = document.createElement("ul");
    for (const [head, text] of items) {
      const item = document.createElement("li");
      item.dir = "auto";
      const strong = document.createElement("b");
      strong.textContent = head;
      item.append(...(head ? [strong, " "] : []), text);
      ul.append(item);
    }
    return ul;
  };
  const box = document.createElement("div");
  box.className = "alpha";
  const title = document.createElement("h2");
  const mark = document.createElement("span");
  mark.textContent = "ALPHA";
  const words = document.createElement("b");
  words.textContent = t("For developers and testers, not for everyday use");
  title.append(mark, words);
  box.append(title);
  note(box, t("P4NOS is an early test version. It works on the boards we have tried, but it has not been tested widely enough to be called ready. Install it only if you can find your way with ESP32 boards, serial connections and logs, and if you can bring a board back yourself."), "");
  const next = document.createElement("h3");
  next.textContent = t("On the way to beta");
  box.append(list(points), next, list(beta.map((text) => ["", text])));
  const foot = document.createElement("div");
  foot.className = "foot";
  button(foot, t("Back"), () => ((wayOpen = true), render(), window.scrollTo(0, 0)), false, "ghost");
  const start = button(foot, t("Accept and start the setup"), () => {
    alphaAccepted = way;
    render();
    window.scrollTo(0, 0);
  }, !alphaRead, "");
  confirmRow(box, way === WAY_PANEL ? t("I have read this. I know that I install an alpha version at my own risk.")
    : way === WAY_ESPHOME ? t("I have read this. I know that ESPHome is replaced and that I install an alpha version at my own risk.")
    : t("I have read this. I know that the flash is erased and that I install an alpha version at my own risk."), alphaRead, (on) => {
    alphaRead = on;
    start.disabled = !on;
  });
  $("alpha").replaceChildren(box, foot);
}
function render() {
  const ready = !wayOpen && alphaAccepted === way;
  document.querySelector("main").classList.toggle("alone", !ready);
  sourceBox();
  $("alpha").style.display = ready ? "none" : "";
  for (const id of ["band", "step", "logbar", "foot", "summary"]) $(id).style.display = ready ? "" : "none";
  if (!ready) {
    if (wayOpen) wayPage();
    else alphaPage();
    textDirections();
    return;
  }
  const titles = stepTitles().map(shown);
  const at = WAY_STEPS[way].indexOf(step);
  const steps = WAY_STEPS[way].map((n) => titles[n]);
  $("steps").replaceChildren(...steps.map((name, i) => {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    const state = i < at ? "done" : i === at ? "current" : "open";
    button.className = "crumb " + state;
    if (i === at) button.setAttribute("aria-current", "step");
    button.disabled = busy;
    const mark = document.createElement("i");
    mark.innerHTML = icon(fileWay() && WAY_STEPS[way][i] === LAST_STEP ? "file" : STEP_ICONS[WAY_STEPS[way][i]]);
    const text = document.createElement("span");
    const label = document.createElement("strong");
    label.textContent = name;
    const small = document.createElement("small");
    small.textContent = i === at ? t("in progress") : t("step {number}", { number: i + 1 });
    text.append(label, small);
    button.append(mark, text);
    button.title = name;
    button.addEventListener("click", () => stepTo(i));
    li.append(button);
    return li;
  }));
  $("step-fill").style.width = (at / (steps.length - 1)) * 100 + "%";
  $("step-count").textContent = t("Step {number} of {count}: {title}", { number: at + 1, count: steps.length, title: steps[at] });
  $("step-title").textContent = steps[at];
  $("expert-switch").hidden = !EXPERT_STEPS.includes(step);
  $("expert").checked = expert;
  $("step-lead").textContent = stepLeads()[step];
  $("lang").disabled = busy;
  $("load").disabled = busy;
  $("back").disabled = busy;
  nextState();
  $("next").hidden = step === LAST_STEP;
  const page = $("page");
  page.replaceChildren();
  if (step !== 3) {
    setupOpen = null;
    const dlg = document.getElementById("pkg-setup");
    if (dlg?.open) dlg.close();
  }
  if (stepInfo()[step]) infoBox(page, ...stepInfo()[step]);
  renderSummary();
  if (index && shownBuild()) stepPage(page, shownBuild());
  textDirections();
}
function stepPage(page, build) {
  const catalog = build.info.catalog;
  if (step === 0) {
    head(page, t("Select a board"));
    boardGroups(page, get(FLASHER, "board"), (v) => ((c6Reached = c6Reached && v === get(FLASHER, "board")), set(FLASHER, "board", v), set(FLASHER, "camera", null), set(FLASHER, USB_FS_KEY, null), c6Drop(),index.boards[v]?.display_model && set(FLASHER, "display", null), displayPinsDrop(build), index.boards[v] && networkStore(networkSettings(), interfacesOf(board())), render()));
    if (boardFacts(get(FLASHER, "board") || "").psram_mb === 16) {
      const box = document.createElement("div");
      box.className = "alpha c6";
      note(box, t("A board with 16 MB PSRAM is limited: not as many apps and services can run at the same time as with 32 MB. Install only what you need."), "");
      page.append(box);
    }
    boardInfo(page);
    const own = ownBoard();
    head(page, t("Display"));
    if (own.display_model) {
      note(page, t("Display: {model} (board + display combo, part of the board)", { model: boardModel(get(FLASHER, "board")) }));
    } else if (get(FLASHER, "board")) {
      note(page, t("The board has no display of its own: choose the connected display."));
      const offered = displayChoices(build);
      const current = get(FLASHER, "display");
      cardGrid(page, t("Display"), displaysSorted(current && !offered.includes(current) ? [...offered, current] : offered).map(displayCard), current, (v) => (set(FLASHER, "display", v), displayPinsDrop(build), render()));
      if (way !== WAY_PANEL) displayPinRows(page, build);
    } else note(page, t("Choose a board first."));
    if (way !== WAY_PANEL) row(page, t("Rotation (empty: the board's {rotation})", { rotation: own.lvgl_rotation || "0" }), FLASHER, "rotation", { choices: ROTATIONS });
    languageSection(page, build);
    if (way === WAY_PANEL) cameraSection(page);
    c6Section(page);
    note(page, t("Photos by the makers: Guition, Waveshare, Elecrow, DFRobot, Raspberry Pi (CC BY-SA 4.0), Ebyte, Luckfox, BuyDisplay, Amelin, Espressif, VIEWE, Adafruit, Makerfabs, Olimex, OSPTEK, LilyGO, M5Stack, Seeed Studio"), "muted credits");
  } else if (step === 1) {
    head(page, t("Hostname"));
    for (const [key, limit, onOff] of index.rules.identity) {
      if (key === "ap_pw") continue;
      row(page, onOff ? t("{key} (on / off)", { key }) : t("{key} (up to {max})", { key, max: limit }), "identity", key, onOff ? { choices: ["on", "off"] } : {});
    }
    head(page, t("Security"));
    row(page, t("Fallback access point password (8+)"), "identity", "ap_pw", { secret: true });
    for (const [pkg, lines] of Object.entries(catalog).sort()) {
      for (const line of lines.filter((l) => l.type === "secret" || /\.(username|user)$/.test(l.path))) {
        const secret = line.type === "secret";
        const input = row(page, `${pkg} ${line.path}`, "package " + pkg, line.path, { secret });
        if (!secret) continue;
        const gen = document.createElement("button");
        gen.type = "button";
        gen.className = "small-button ghost gen";
        gen.textContent = t("Generate {option}", { option: line.path });
        gen.addEventListener("click", () => {
          const key = randomKey();
          set("package " + pkg, line.path, key);
          input.value = key;
          input.reveal();
        });
        page.append(gen);
      }
    }
  } else if (step === 2) {
    networkStep(page);
  } else if (step === 3) {
    const b = board();
    presets = boardPresets(build, b);
    const pinRow = (parent, label, section, owner, key, preset = null, anyPin = false) => {
      const current = get(section, key) ?? preset ?? undefined;
      const free = freePins(b, catalog, owner, key, current);
      const keep = (v) => (set(section, key, v === "" || v === preset ? null : v), render());
      if (!free) return row(parent, label, section, key, { fallback: preset ?? "", onChange: keep });
      const choices = [...pinChoices(free, current), ...(anyPin ? expanderPins(build, b, owner, key) : [])];
      if (EXPANDER_PIN.test(current ?? "") && !choices.includes(current)) choices.push(current);
      return row(parent, label, section, key, { choices, text: (c) => pinText(build, c), empty: t("choose a free pin..."), fallback: preset ?? "", onChange: keep });
    };
    boardBox(page, build, b);
    const rules = index.rules.packages;
    const tiles = new Set();
    const known = rules && build.info.packages;
    if (known) packagesDefault(build);
    const choices = known ? packageChoices(build, b) : [];
    if (!known) {
      note(page, t("The release data has no package choices: export it again with flasher.py export."), "error");
    } else {
      for (const c of choices) tiles.add(c.name);
      head(page, t("Packages"));
      packageBrowser(page, build, b, choices, pinRow);
      const extra = listEntries().filter((e) => e !== rules.empty && !choices.some((c) => c.name === entryName(e)));
      if (extra.length) note(page, t("Also in the loaded list, kept as written: {packages}", { packages: extra.join(", ") }), "muted");
    }
    busesBox(page, build, b, choices, pinRow);
    if (known) {
      head(page, t("Package repository"));
      {
        const repoLabel = document.createElement("label");
        repoLabel.className = "module";
        const repoBox = document.createElement("input");
        repoBox.type = "checkbox";
        repoBox.checked = defaultRepoOn();
        repoBox.addEventListener("change", () => set(FLASHER, rules.repository_key, repoBox.checked ? "1" : "0"));
        const repoTitle = document.createElement("strong");
        repoTitle.textContent = shown(rules.repository_label);
        const repoSmall = document.createElement("small");
        repoSmall.textContent = fileWay() ? t("{url}; off: no packages are installed, the list stays saved on the panel", { url: rules.repository.url })
          : t("{url}; off: no package install after the flash, the list stays saved on the panel", { url: rules.repository.url });
        repoLabel.append(repoBox, repoTitle, repoSmall);
        page.append(repoLabel);
      }
    }
    for (const name of listedNames().filter((n) => !tiles.has(n))) {
      const features = (build.info.features[name] ?? "").split(";").filter(Boolean).map((f) => f.split("="));
      if (features.length) row(page, t("{name} features ({features}; end with ;)", { name, features: features.map((f) => f[0]).join(", ") }), "package " + name, FEATURES_PATH);
    }
    head(page, t("Time zone"));
    const zone = row(page, t("Time zone"), FLASHER, "zone", {
      list: index.zones.map((z) => z[0]),
      onChange: (v) => {
        zoneSet(v);
        zoneShow();
      },
    });
    const zoneShow = () => {
      const name = zoneName();
      zone.value = name || "";
      zone.placeholder = name === null ? t("the loaded file's own rule") : "";
    };
    zoneShow();
    {
      const ticked = new Set(listedNames().filter((n) => tiles.has(n)));
      const installs = new Set([...packagesWithDeps(build, b), ...boardAudio(b, build)[1]]);
      head(page, t("Options of the board's and the dependency packages"));
      note(page, t("Prefilled with the board file's values, else the build's defaults. A value you change here replaces the board's."), "muted");
      const shown = new Set(displayPinRowsOf(build).map(([section, path]) => `${section}\t${path}`));
      for (const [pkg, lines] of Object.entries(catalog).sort()) {
        if (!installs.has(pkg) || ticked.has(pkg)) continue;
        const lineList = lines.filter((l) => !securityOption(l) && !shown.has(`package ${pkg}\t${l.path}`)).sort((x, y) => Number(!!y.basic) - Number(!!x.basic));
        if (!lineList.length) continue;
        const fromBoard = Object.keys(presets[pkg] || {}).length;
        const count = lineList.length;
        const [, body] = optBox(page, build.info.titles?.[pkg] || pkg, (count === 1 ? t("{count} option", { count }) : t("{count} options", { count })) + (fromBoard ? t(", {count} from the board", { count: fromBoard }) : ""), false);
        for (const l of lineList) optionRow(body, pkg, l, pinRow);
      }
    }
  } else if (step === 4) {
    storageStep(page, build);
  } else if (fileWay()) {
    updateStep(page, build);
  } else {
    const check = document.createElement("button");
    check.type = "button";
    check.className = "ghost";
    check.textContent = t("Check");
    check.addEventListener("click", () => {
      packagesDefault(build);
      const problems = checkAll(build);
      for (const pr of problems) log("problem: " + pr);
      const count = problems.length;
      status(count ? (count === 1 ? t("{count} problem", { count }) : t("{count} problems", { count })) + ": " + shown(joined(problems, "; ")) : t("no problems"), count ? "error" : "ok");
    });
    const planButton = document.createElement("button");
    planButton.type = "button";
    planButton.className = "ghost";
    planButton.textContent = t("Plan");
    planButton.addEventListener("click", async () => {
      try {
        packagesDefault(build);
        const p = await plan(build, board());
        log("corepackages: " + p.names);
        const planned = restoreNames(packagesListMerge(sections, p.audio[1], p.audio[2]), build.tree);
        const repo = index.rules.packages?.repository;
        const store = storeOf(build, board());
        if (!store) log(`package store: ${storeTitles()[storeKey()] || storeKey()}: its storage is not there any more`);
        const disk = store && store.path ? `package_disk_forget {path: ${store.path}}, package_disk_create {path: ${store.path}, size_mb: ${store.sizeMb}}, package_default_store {store: ${DISK_STORES.join(" / ")}} until the panel names ${store.path}` : "";
        if (!store) log(`package store: ${storeTitles()[storeKey()] || storeKey()}: its storage is not there any more`);
        else if (store.driver) log(`package store: ${storeText(store)}\n  package_default_store {store: 0}, repository, network, ${index.rules.packages?.restore_command} ${store.driver} (installed first, internal: ${realPackages(store.first).join(",")}), ${disk}, then one restore of the rest`);
        else if (store.path) log(`package store: ${storeText(store)}\n  ${disk}, then one restore of the whole list`);
        else log(`package store: ${storeText(store)}\n  package_default_store {store: 0}, then one restore of the whole list`);
        if (p.language) log(`panel language: ${LANGUAGE_COMMAND} ${p.language.path} (${p.language.name}), folder ${p.language.folder?.value || "none"}, ` + (p.language.folder?.driver ? `after its storage driver ${p.language.folder.driver}, before the one restore` : "right after the first boot" + (p.language.folder?.nvs ? ", kept inside the panel when the storage is not there" : "")));
        if (gamesFolder()) log("package_install_dir before the restore that brings " + GAMES + " (also sent when the restore is not run): " + gamesFolder());
        if (!planned.length) log("package install: none (no package list)");
        else if (repo && defaultRepoOn()) log(`package repository after the network: ${index.rules.packages.repository_command} ${repo.name} ${repo.url} (${index.rules.packages.repository_exists}: ${index.rules.packages.repository_enable} ${repo.name})\npackage install after it, one call: ${planned.join(",")}`);
        else log("package install: not run, the panel needs a package repository; list: " + planned.join(","));
        log("board buses:\n" + p.buses + "board pins:\n" + p.boardPins + "corepackage options:\n" + p.options);
        const calls = networkRpcs(board());
        log("network after the first boot:" + (calls.length ? "\n" + calls.map((c, i) => `  ${i + 1}. ${callText(c)}`).join("\n") : " none"));
      } catch (err) {
        status(shown(err), "error");
      }
    });
    const flash = document.createElement("button");
    flash.type = "button";
    flash.textContent = t("Connect and flash");
    const c6Open = c6Problems(board());
    const flashState = () => (flash.disabled = busy || !("serial" in navigator) || sourceProblems().length > 0 || c6Open.length > 0);
    flashState();
    flash.addEventListener("click", flashRun);
    sourceConfirm(page, flashState);
    const actions = document.createElement("p");
    actions.className = "actions";
    actions.append(check, planButton, flash);
    for (const problem of c6Open) note(page, shown(problem), "error");
    page.append(actions);
    if (!("serial" in navigator)) note(page, t("This browser has no Web Serial: use Chrome or Edge on a desktop."), "error");
    const phases = document.createElement("div");
    phases.className = "phases";
    for (const [key, title] of barTitles(languagePlace(build, board())?.driver)) {
      if (key === LANGUAGE_BAR && !languageFor(build, board())?.file) continue;
      if (key === C6_BAR && !c6Written(board())) continue;
      const line = document.createElement("div");
      line.className = key === ERASE_BAR ? "phase wait" : "phase";
      line.id = "bar-" + key.replace(/ /g, "-");
      line.innerHTML = key === ERASE_BAR
        ? '<span class="title"></span><span class="state"><span class="spinner" aria-hidden="true"></span><span class="text" role="status"></span></span>'
        : '<span class="title"></span><span class="track"><span class="fill"></span></span><span class="text"></span>';
      line.querySelector(".title").textContent = title;
      phases.append(line);
    }
    page.append(phases);
  }
  renderSummary();
}

$("lang").addEventListener("change", async () => {
  stored(PAGE_LANGUAGE_KEY, $("lang").value);
  await pageLanguageSet($("lang").value);
  render();
});
$("expert").addEventListener("change", () => ((expert = $("expert").checked), render()));
function stepTo(at) {
  if (at < 0) wayOpen = true;
  else step = WAY_STEPS[way][Math.min(at, WAY_STEPS[way].length - 1)];
  updateShown = null;
  render();
}
$("back").addEventListener("click", () => stepTo(WAY_STEPS[way].indexOf(step) - 1));
$("next").addEventListener("click", () => stepTo(WAY_STEPS[way].indexOf(step) + 1));
function saveAs(parts, name, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(parts, { type }));
  a.download = name;
  a.click();
  URL.revokeObjectURL(a.href);
}
$("save").addEventListener("click", () => {
  if (index && shownBuild()) packagesDefault(shownBuild());
  const language = index && shownBuild() && languageFor(shownBuild(), board());
  if (language) set(FLASHER, LANGUAGE, language.code);
  saveAs([improvWrite(sections)], (get("identity", "name") || "settings") + ".improv", "text/plain");
});
$("load").addEventListener("click", () => $("load-file").click());
$("load-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  sections = improvRead(await file.text());
  c6Reached = false;
  updateShown = null;
  event.target.value = "";
  const name = get(FLASHER, "board");
  if (index?.boards[name]) c6Drop();
  if (index && name && !index.boards[name]) status(t("loaded {file}; its board {board} is not in the list any more: choose the board in step 1", { file: file.name, board: name }), "error");
  else status(t("loaded {file}", { file: file.name }), "ok");
  render();
});

function shownBuild() {
  return builds[index?.builds.find((b) => builds[b.name])?.name];
}
function rangeMessage([low, high]) {
  if (!low && high !== null) return new Message("below {next}", { next: revText(high + 1) });
  return high === null ? new Message("{revision} and above", { revision: revText(low) }) : new Message("{revision} up to below {next}", { revision: revText(low), next: revText(high + 1) });
}
function marked(parent, text) {
  parent.dir = "auto";
  for (const part of text.split(/(\*\*.+?\*\*|`.+?`)/)) {
    const tag = part.startsWith("**") ? "b" : part.startsWith("`") ? "code" : null;
    if (!tag) {
      parent.append(part);
      continue;
    }
    const el = document.createElement(tag);
    el.textContent = part.replace(/^(\*\*|`)|(\*\*|`)$/g, "");
    parent.append(el);
  }
  return parent;
}
function updateUse(page) {
  const list = (title, items) => {
    const box = document.createElement("div");
    const name = document.createElement("h5");
    name.textContent = title;
    const ol = document.createElement("ol");
    for (const text of items) ol.append(marked(document.createElement("li"), text));
    box.append(name, ol);
    return box;
  };
  const grid = document.createElement("div");
  grid.className = "use";
  head(page, t("What to do with the file"));
  page.append(grid);
  if (way === WAY_PANEL) {
    grid.append(list(t("On the panel"), [
      t("Copy the file to a storage of the panel: SD card, USB stick or a network share."),
      t("Open **Settings > System > Updates**."),
      t("Under **Update from a file**: choose the file, **Check file**, then **Update now**."),
      t("Turn on **Restore my packages afterwards**, so that the panel installs your packages again by itself. Then **Start update**."),
    ]), list(t("Or in the browser"), [
      t("On the panel, open **Settings > System > Updates** and turn on **Restore my packages afterwards**, so that it installs your packages again by itself."),
      t("Open the web page of the panel."),
      t("In the card **Packages** choose **Upload update file** and pick the file."),
      t("Confirm. The panel restarts by itself."),
    ]));
    note(page, t("Does the panel refuse the file? Check board, display, language and camera here; with a built-in camera also try the other answer. If it still does not fit, install once over USB."));
    marked(note(page, ""), t("No **Updates** in the settings? Then the P4NOS on the panel is too old for an update file: install once over USB."));
    return;
  }
  grid.append(list(t("In the browser"), [
    t("Open the web page of your ESPHome device."),
    t("Under **OTA Update** choose the file and start the upload."),
  ]), list(t("Or with the ESPHome command"), ["`esphome upload my-device.yaml --file p4nos-update-....bin`"]));
  marked(note(page, ""), t("The file only fits when your ESPHome configuration has `flash_size: 16MB` or more and the device was flashed over USB with it. ESPHome's default is 4MB: then the device refuses the file, install over USB instead."));
  note(page, t("The device restarts several times and sets itself up. Leave it switched on. It then connects with the network you entered and installs your packages."));
  marked(note(page, ""), t("**The file holds your passwords: do not pass it on.**"));
}
function updateStep(page, build) {
  head(page, t("Which chip revision does the device have?"));
  marked(note(page, "", "find"), way === WAY_PANEL
    ? t("You find it on the panel: **Settings > System > Network and system**, line **Chip**, for example `ESP32-P4 v1.3`. A panel without a display writes it into its log: `ESP32 Chip: ESP32-P4 rev1.3`.")
    : t("You find it in the log of your ESPHome device, near the top: `ESP32 Chip: ESP32-P4 rev1.3`. ESPHome writes this line since version 2026.1."));
  const ranges = effectiveRanges(index.builds);
  const offered = index.builds.filter((b) => builds[b.name]).sort((a, b) => a.min - b.min);
  cardGrid(page, t("Which chip revision does the device have?"), offered.map((b) => ({ value: b.name, title: shown(rangeMessage(ranges[b.name])), detail: "", tags: [] })), updateBuild, (name) => {
    if (busy) return;
    updateBuild = name;
    updateShown = null;
    render();
  });
  const open = way !== WAY_PANEL ? [] : !index.boards[get(FLASHER, "board")] ? [new Message("no board chosen")] : [...displayProblems(build), ...languageProblems(build, board())];
  for (const problem of open) note(page, shown(problem), "error");
  const actions = document.createElement("p");
  actions.className = "actions";
  const create = button(actions, t("Create update file"), updateCreate, false, "");
  const state = () => (create.disabled = busy || !builds[updateBuild] || open.length > 0 || sourceProblems().length > 0);
  state();
  sourceConfirm(page, state);
  page.append(actions);
  if (updateShown) note(page, shown(updateShown[1]), "status " + updateShown[0]);
  updateUse(page);
}
async function updateCreate() {
  const build = builds[updateBuild];
  const show = (kind, text) => ((updateShown = [kind, text]), render());
  busy = true;
  show("busy", new Message("The files of the build are loaded..."));
  let result;
  try {
    const [problems, file, name] = waySettings(() => {
      const b = board();
      if (way === WAY_ESPHOME) {
        packagesDefault(build);
        haKeyFill(build, b);
      }
      const found = checkAll(build, !!c6Choice());
      return [found, found.length ? null : updateFile(build, b),
        ["p4nos-update", get(FLASHER, "board"), b.display_model, build.info.firmware_id.toString(16).padStart(8, "0")].filter(Boolean).join("-").toLowerCase() + ".bin"];
    });
    if (problems.length) result = ["error", joined(problems, "; ")];
    else {
      const parts = await file;
      saveAs(parts, name, "application/octet-stream");
      result = ["ok", new Message("{file}, {size} MB: saved", { file: name, size: (parts.reduce((n, p) => n + p.length, 0) / 1048576).toFixed(1) })];
    }
  } catch (err) {
    result = ["error", err];
  }
  busy = false;
  show(...result);
}
function buildsText() {
  const ranges = effectiveRanges(index.builds);
  const list = index.builds.map((b) => [b.name + " ", rangeMessage(ranges[b.name])]);
  return list.length ? joined(list, ", ") : new Message("none");
}

await configRead();
await pageLanguageStart();
render();
try {
  index = await (await fetch(DATA + "index.json", { cache: "no-store" })).json();
  index.rules = packagesSource(audioRules(index.rules));
  index.builds = [];
  const entries = (await (await repoFetch(BUILDS_LIST)).json()).builds || {};
  const listed = Object.keys(entries);
  const loaded = await Promise.allSettled(listed.map((name) => loadBuild(name)));
  const failed = listed.filter((name, i) => loaded[i].status === "rejected");
  for (const [i, r] of loaded.entries()) if (r.status === "rejected") log(`build ${listed[i]}: not loaded: ${r.reason?.message || r.reason}`);
  const unknown = [];
  index.builds = listed.map((name) => {
    const revision = entries[name].chip_revision;
    if (revision && Number.isInteger(revision.min) && Number.isInteger(revision.max))
      return { name, chip_id: builds[name]?.info.chip_id ?? P4_CHIP_ID, min: revision.min, max: revision.max };
    if (builds[name]) {
      const { chip_id, min, max } = builds[name].info;
      return { name, chip_id, min, max };
    }
    unknown.push(name);
    return null;
  }).filter(Boolean);
  if (unknown.length) throw new Failed("the chip revisions of {builds} are unknown (neither {list} nor its files could be read); reload the page in a few minutes", { builds: unknown.join(", "), list: BUILDS_LIST });
  if (!index.builds.length) throw new Failed("no build of {list} could be loaded", { list: source.builds + BUILDS_LIST });
  if (failed.length) status(t("Not loaded: {builds}", { builds: failed.join(", ") }), "error");
} catch (err) {
  status(t("The release data could not be loaded: {error}", { error: err }), "error");
}
render();
