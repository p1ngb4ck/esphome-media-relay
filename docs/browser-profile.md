# Browser: the profile

The panel's **Browser** connection runs a normal browser on the Home Assistant host (esphome_media_relay starts a VNC
server, Xvnc, with only the browser in it, and shows it on the panel as a remote desktop). Its logins, cookies,
bookmarks, history and settings live in a **profile folder** that stays across sessions and restarts.

## 1. Where it is

- **Profile folder empty** (the default): esphome_media_relay uses one folder per panel and browser and makes it the
  first time the Browser starts:
  `<config>/esphome_media_relay/browser/<panel's entry id>/<browser>`, e.g.
  `/config/esphome_media_relay/browser/01JC.../chromium` (Home Assistant OS / Container) or
  `/home/homeassistant/.homeassistant/esphome_media_relay/browser/01JC.../firefox` (Core).
  Switching the browser gives it its own folder; the other one stays.
- **Profile folder set** in the panel's ESPHome Media Relay options in Home Assistant: that folder, made when it is
  missing. It must be writable by the user Home Assistant runs as, and be empty or hold a browser profile. On the
  panel (Settings > SPICE desktop > Browser) only a folder below `<config>/esphome_media_relay/browser` is taken.

Where Home Assistant runs as root (Home Assistant OS / Container) the browser runs as the user `nobody`, and the
profile folder is given to that user. Only the browser's user (and root) can read it.

esphome_media_relay never empties or deletes a profile folder.

One profile per panel: a browser keeps its profile locked while it runs, so a second panel set to the same
folder is refused while the first one's Browser runs.

## 2. Using an existing profile (optional)

You can copy a profile of the same browser from a computer into the panel's folder:
- Chromium / Chrome: the contents of the profile's user data folder (Linux `~/.config/chromium`, Windows
  `%LOCALAPPDATA%\Google\Chrome\User Data`). Firefox: the contents of one profile folder (`about:profiles` shows it).
- Close the browser on the computer first, and copy while the panel's Browser is not running.
- Saved passwords usually do not come along: browsers encrypt them with the computer's own keyring. Cookies,
  bookmarks, history and extensions do.
- A profile of a newer browser version than the host's may be refused by the older one.

## 3. Things to know

- The folder holds your sessions and cookies: anyone with access to Home Assistant's configuration (and its
  backups) can use them. Use accounts you are fine having on the panel, or exclude the folder from backups.
- On Home Assistant OS / Container the browser opens no local files and shows no file dialogs (no uploads from the
  host). Elsewhere it runs as Home Assistant's own user: whoever uses the panel's Browser can open the
  files that user can read.
- It grows with the browser's cache (some hundred MB is normal). To start over: stop the Browser on the panel,
  empty the folder yourself.
- The browser runs on the host only while the panel uses it and for "Keep running after closing" minutes after
  (tabs stay open in between); then it ends, the profile stays.
