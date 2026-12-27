# Third party parts

The code of this integration is under the MIT licence (see `LICENSE`). These parts come from others.

## In this repository

| Part | From | Licence |
|---|---|---|
| `relay_core/page.py`: token login, screencast and touch, adapted | [Portall](https://github.com/youkorr/esphome_esp-video), Copyright (c) 2024-2026 youkorr | MIT, the same text as in `LICENSE` |
| `keyboard/*.kbl`: keyboard layouts, converted | [xkeyboard-config](https://gitlab.freedesktop.org/xkeyboard-config/xkeyboard-config) | the notices in `licenses/xkeyboard-config.txt` |
| `desktop/keys.py`: key code table | [keycodemapdb](https://gitlab.com/keycodemap/keycodemapdb) | 3-clause BSD, `licenses/keycodemapdb.txt` |
| `flasher/flasher/esptool-js/bundle.js`: writes to the board | [esptool-js](https://github.com/espressif/esptool-js) 0.7.1 with the stubs of [esp-flasher-stub](https://github.com/espressif/esp-flasher-stub), [pako](https://github.com/nodeca/pako) and [atob-lite](https://github.com/hughsk/atob-lite) | Apache 2.0; Apache 2.0 or MIT; MIT and zlib; MIT. Texts beside it in `LICENSE` and `THIRD_PARTY.txt` |
| `flasher/flasher/boards/*.webp`: photos of boards and panels, changed | [Waveshare](https://github.com/waveshareteam); Guition | Apache 2.0; Guition with permission, not under the licence of this repository. List in `CREDITS.txt` beside them |

## Installed by Home Assistant, not part of this repository

| Package | Licence |
|---|---|
| [mutagen](https://github.com/quodlibet/mutagen) | GPL-2.0-or-later |
| [py-tgcalls](https://github.com/pytgcalls/pytgcalls), [ntgcalls](https://github.com/pytgcalls/ntgcalls) | LGPL-3.0 |
| [pyrogrammod](https://github.com/PyrogramMod/PyrogramMod) | LGPL-3.0 |
| [segno](https://github.com/heuer/segno) | BSD |

ffmpeg, Chromium, Firefox and TigerVNC are used as programs of the host, or installed there from the packages of Alpine Linux, under
their own licences.
