export const BUILDS_REPO = "https://raw.githubusercontent.com/p1ngb4ck/esp32-op4kos/main/";
export const BUILDS_LIST = "BUILDS.json";
export const BUILD_INFO = "build-info.json";
export const FIRMWARE = "build/firmware.ota.bin";
export const FACTORY = "build/firmware.factory.bin";
export const TABLE = "build/partition_table/partition-table.bin";
export const MANIFEST = "component_libs/manifest.json";
export const PACKAGES = "build/packages";
export const TREE = "build/packages/packages.tree";
export const APP_MAGIC = 0xe9;
export const HEADER_BYTES = 24;
export const PACKAGE_GROUPS = ["Drivers", "Services", "Apps", "Sensors", "Developer"];
export const PACKAGE_HARDWARE = { display_dsi: "display", esp32_hosted: "Wi-Fi coprocessor" };
const TITLE_SORTED = ["Drivers", "Services"];
const LIBRARY_SERVICES = ["web_file_browser", "web_packages", "web_publishing", "web_settings"];
const LINE_BREAK = new RegExp("\r\n|[\n\r\v\f\x1c\x1d\x1e\x85" + String.fromCharCode(0x2028, 0x2029) + "]");

export function imageRevisions(header) {
  if (header.length < HEADER_BYTES || header[0] !== APP_MAGIC) throw new Error("not an app image (no 0xE9 header)");
  const view = new DataView(header.buffer, header.byteOffset, header.byteLength);
  return [view.getUint16(12, true), view.getUint16(15, true), view.getUint16(17, true)];
}

export function revisionText(rev) {
  return "v" + Math.floor(rev / 100) + "." + (rev % 100);
}

export function effectiveRanges(builds) {
  const ranges = {};
  for (const b of builds) {
    const higher = builds.filter((o) => o.chip_id === b.chip_id && o.min > b.min).map((o) => o.min);
    ranges[b.name] = [b.min, higher.length ? Math.min(...higher) - 1 : null];
  }
  return ranges;
}

export function inRange(revision, [low, high]) {
  return low <= revision && (high === null || revision <= high);
}

export function buildsFor(builds, chipId, revision) {
  const ranges = effectiveRanges(builds);
  return builds.filter((b) => b.chip_id === chipId && inRange(revision, ranges[b.name]));
}

export function rangeText([low, high]) {
  return high === null ? `${revisionText(low)} and above` : `${revisionText(low)} up to below ${revisionText(high + 1)}`;
}

export function treeRead(text) {
  const order = [];
  const hard = {};
  for (const line of text.split(LINE_BREAK)) {
    if (!line.trim()) continue;
    const at = line.indexOf("\t");
    const name = (at < 0 ? line : line.slice(0, at)).trim();
    const deps = at < 0 ? "" : line.slice(at + 1);
    order.push(name);
    hard[name] = deps.split(";")[0].split(",").map((d) => d.trim()).filter(Boolean);
  }
  return [order, hard];
}

export function optionsCatalog(manifest) {
  const catalog = {};
  for (const item of manifest) {
    const lines = [];
    for (const line of item.options || []) {
      const f = line.split("\t");
      if (f.length >= 5 && (f[4] === "1" || f[4] === "2")) lines.push({ path: f[0], type: f[1], default: f[2], choices: f[3], basic: f[4] === "2" });
    }
    if (lines.length) catalog[item.package] = lines;
  }
  return catalog;
}

export function displayModels(manifest) {
  const models = {};
  for (const item of manifest) {
    if (!item.package.startsWith("dsi_")) continue;
    for (const line of item.options || []) {
      const f = line.split("\t");
      if (f.length >= 3 && f[0].endsWith("_model.0.model")) models[f[2]] = item.package;
    }
  }
  return models;
}

export function installablePackages(manifest) {
  return manifest.filter((item) => !item.core && !item.package.startsWith("comp_") && !item.package.startsWith("lib_")).map((item) => item.package).sort();
}

export function packageFeatures(manifest, name) {
  const item = manifest.find((i) => i.package === name);
  if (!item) return [];
  return (item.features || "").split(";").filter(Boolean).map((f) => f.split("="));
}

export function hardwareNeeds(hard, name, known = {}, path = new Set()) {
  if (name in known) return known[name];
  if (path.has(name)) return new Set();
  path.add(name);
  const needs = new Set(name in PACKAGE_HARDWARE ? [name] : []);
  for (const group of hard[name] || []) {
    let shared = null;
    for (const dep of group.split("|")) {
      const own = hardwareNeeds(hard, dep, known, path);
      shared = shared === null ? new Set(own) : new Set([...shared].filter((item) => own.has(item)));
    }
    for (const item of shared || []) needs.add(item);
  }
  path.delete(name);
  if (!path.size) known[name] = needs;
  return needs;
}

export function packageGroup(name, section, start, fallback = "Apps") {
  if (section === "Libraries") {
    if (name.startsWith("gamepad_")) return "Apps";
    if (name === "bt_audio") return "Drivers";
    return LIBRARY_SERVICES.includes(name) ? "Services" : null;
  }
  if (section === "" || section === fallback) return start === "ui" ? "Apps" : "Services";
  return PACKAGE_GROUPS.includes(section) ? section : null;
}

export function audioRules(rules) {
  const audio = Object.entries(rules.board_audio || {}).map(([name, spec]) => [name, {
    when: spec.when, prefix: "", else_normal: true, soft: true, options: spec.options.map(([key, path]) => [key, "=" + path]),
  }]);
  return { ...rules, core: { ...rules.core, ...Object.fromEntries(audio) } };
}

export function packageChoices(manifest, tree, rules, excluded = []) {
  const [, hard] = treeRead(tree);
  const core = Object.keys(rules.core || {}).filter((name) => !rules.core[name].else_normal);
  const skip = new Set([...excluded, ...core]);
  const entries = Object.fromEntries(manifest.map((item) => [item.package, item]));
  const fallback = rules.packages.default_section || "Apps";
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const choices = [];
  for (const name of installablePackages(manifest)) {
    if (skip.has(name)) continue;
    const item = entries[name];
    const marker = rules.core?.[name]?.normal_option;
    if (marker && !(item.options || []).some((line) => {
      const f = line.split("\t");
      return f.length >= 5 && f[0].endsWith(marker) && (f[4] === "1" || f[4] === "2");
    })) continue;
    const section = item.section || "";
    const start = "start" in item ? item.start : "";
    const group = packageGroup(name, section, start, fallback);
    if (!group) continue;
    const reach = hardwareNeeds(hard, name);
    const needs = Object.entries(PACKAGE_HARDWARE).filter(([dep]) => reach.has(dep)).map(([dep, label]) => ({ name: dep, label })).sort((a, b) => cmp(a.label, b.label));
    choices.push({ name, title: item.title || name, section: section || fallback, group, start, needs });
  }
  const key = (c) => (TITLE_SORTED.includes(c.group) ? c.title.toLowerCase() : c.name);
  return choices.sort((a, b) => PACKAGE_GROUPS.indexOf(a.group) - PACKAGE_GROUPS.indexOf(b.group) || cmp(key(a), key(b)));
}

export function packageFiles(listing) {
  const files = {};
  for (const file of listing) {
    const stem = file.split("_")[0].replaceAll("-", "_");
    if (file.endsWith(".ipk") && !(stem in files)) files[stem] = file;
  }
  return files;
}

export function listingOf(meta) {
  const prefix = PACKAGES + "/";
  return Object.keys(meta.files || {}).filter((rel) => rel.startsWith(prefix) && !rel.slice(prefix.length).includes("/")).map((rel) => rel.slice(prefix.length));
}

export function buildLanguages(languages, manifest) {
  const packages = new Set(manifest.map((item) => item.package));
  return languages.filter((item) => !item.font || packages.has(item.font));
}

export function corepackageFiles(manifest, tree, listing, rules, fonts = []) {
  const candidates = new Set([...Object.keys(rules.core).filter((name) => name !== "ui_layout"), ...fonts]);
  const [order, hard] = treeRead(tree);
  const prefixes = [...Object.values(rules.core).filter((spec) => spec.model_package).map((spec) => spec.model_package), "ui_layout_"];
  const wanted = new Set(order.filter((n) => candidates.has(n) || prefixes.some((p) => n.startsWith(p))));
  for (const name of [...wanted]) {
    if (!manifest.some((item) => item.package === name)) continue;
    for (const feature of packageFeatures(manifest, name))
      for (const d of (feature.length > 3 ? feature[3] : "").split(",")) if (d.trim()) wanted.add(d.trim());
  }
  const queue = [...wanted];
  while (queue.length)
    for (const group of hard[queue.pop()] || [])
      for (const dep of group.split("|"))
        if (!wanted.has(dep)) {
          wanted.add(dep);
          queue.push(dep);
        }
  const files = packageFiles(listing);
  return [wanted, Object.fromEntries(Object.entries(files).filter(([n]) => wanted.has(n)))];
}

export function infoRevisions(chipRevision, low, high) {
  const ok = chipRevision && Number.isInteger(chipRevision.min) && Number.isInteger(chipRevision.max);
  return ok ? [chipRevision.min, chipRevision.max] : [low, high];
}

export function buildInfo(name, { manifest, tree, header, listing, wifiSavedMax = null, chipRevision = null, languages = [] }, rules) {
  const [chipId, imageLow, imageHigh] = imageRevisions(header);
  const [low, high] = infoRevisions(chipRevision, imageLow, imageHigh);
  rules = audioRules(rules);
  languages = buildLanguages(languages, manifest);
  const [wanted, files] = corepackageFiles(manifest, tree, listing, rules, languages.map((item) => item.font).filter(Boolean));
  const core = {};
  for (const item of manifest) if (wanted.has(item.package)) core[item.package] = { features: "features" in item ? item.features : "", options: "options" in item ? item.options : [], marked: !!(item.board || item.core) };
  const features = {};
  for (const item of manifest) if (item.features) features[item.package] = item.features;
  const titles = Object.fromEntries(manifest.map((item) => [item.package, item.title || item.package]));
  return {
    name, chip_id: chipId, min: low, max: high, catalog: optionsCatalog(manifest), displays: displayModels(manifest),
    installable: installablePackages(manifest), core, packages: packageChoices(manifest, tree, rules), features, titles, languages, files,
    wifi_saved_max: wifiSavedMax, firmware_id: firmwareId(manifest),
  };
}

export function firmwareId(manifest) {
  const ids = new Set(manifest.map((item) => item.abi));
  const [id] = ids;
  if (ids.size !== 1 || !Number.isInteger(id)) throw new Error("the build's package manifest names no single firmware id");
  return id;
}

const UPDATE_SECTOR = 4096;
const UPDATE_FILE_MAGIC = 0x46555345;
const UPDATE_FILE_END_MAGIC = 0x45555345;
const UPDATE_FILE_VERSION = 1;
const UPDATE_NAMES_MAX = 3072;
const UPDATE_SETUP_MAX = 128 * 1024;

export async function updateFileOf({ id, min, max, firmware, table, tree, names, bundle, diskNeed, setup }) {
  const sectors = (size) => Math.ceil(size / UPDATE_SECTOR) * UPDATE_SECTOR;
  const list = new TextEncoder().encode(names.join(","));
  const settings = new TextEncoder().encode(setup);
  if (list.length > UPDATE_NAMES_MAX) throw new Error(`the names of the corepackages take ${list.length} bytes, ${UPDATE_NAMES_MAX} fit`);
  if (settings.length > UPDATE_SETUP_MAX) throw new Error(`the settings take ${settings.length} bytes, ${UPDATE_SETUP_MAX} fit`);
  if (!names.length) tree = bundle = new Uint8Array(0);
  const tail = new Uint8Array(sectors(tree.length) + sectors(bundle.length)).fill(0xff);
  tail.set(tree);
  tail.set(bundle, sectors(tree.length));
  const head = new Uint8Array(168);
  const view = new DataView(head.buffer);
  [UPDATE_FILE_MAGIC, UPDATE_FILE_VERSION, id, firmware.length, tree.length, bundle.length, diskNeed, list.length, settings.length].forEach((n, i) => view.setUint32(4 * i, n, true));
  view.setUint16(36, min, true);
  view.setUint16(38, max, true);
  let at = 40;
  for (const part of [firmware, tail, table, settings]) {
    head.set(new Uint8Array(await crypto.subtle.digest("SHA-256", part)), at);
    at += 32;
  }
  const end = new Uint8Array(8);
  new DataView(end.buffer).setUint32(0, UPDATE_FILE_END_MAGIC, true);
  new DataView(end.buffer).setUint32(4, firmware.length, true);
  return [firmware, head, list, settings, table, tail, end];
}

export async function sha256Hex(data) {
  const digest = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
