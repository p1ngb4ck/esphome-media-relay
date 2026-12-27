# ESPHome Media Relay

Home Assistant integration that plays live TV, cameras, Home Assistant media and dashboards on ESP32-P4
touch panels. It is made for panels with [P4NOS](https://p4nos.vmzone.de) and works with other ESPHome panels that use the same components.

**Alpha:** it runs on our own panels and has seen little testing elsewhere. Please report what does not work.

## What you need

- Home Assistant 2025.8 or newer with ffmpeg (Home Assistant OS and Container have it).
- A panel with P4NOS that is already connected to Home Assistant (Settings → Devices & services → ESPHome).
- For dashboards and the browser on the panel: about 800 MB of free disk space. The integration installs Chromium itself on Home Assistant OS
  and Container.

## Install

1. Open the repository in [HACS](https://hacs.xyz) with this button:

   [![Open this repository in HACS on your Home Assistant.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=p1ngb4ck&repository=esphome-media-relay&category=integration)

   Or by hand: in HACS open the menu at the top right → **Custom repositories** and add
   `https://github.com/p1ngb4ck/esphome-media-relay` with the type **Integration**.
2. Download **ESPHome Media Relay** there and restart Home Assistant.
3. Settings → Devices & services → **Add integration** → **ESPHome Media Relay** → **Video panel**, then pick your panel.

Without HACS: copy `custom_components/esphome_media_relay` into `<config>/custom_components/` and restart Home Assistant.

The panel is now a media player in Home Assistant. Play something on it from the media browser. TV receivers (Enigma2) and playlists are
further entries of the same integration.

## Put P4NOS on a board from Home Assistant

The integration can bring the web installer of P4NOS with it: **Add integration** → **ESPHome Media Relay** → **P4NOS installer**. Administrators
then find it in the sidebar.

- It needs Home Assistant opened over **HTTPS** and Chrome or Edge, on the computer the board is connected to. Browsers allow access to USB only
  there. With plain `http://` the page says so and links to the [website](https://p4nos.vmzone.de).
- Firmware and packages come from the repositories in its settings. The P4NOS ones are filled in; enter your own to install your own builds. The
  installer shows a source that is not the original one and asks before it writes.
- The installer's page can be opened without a login while it is switched on. It holds nothing secret, only the addresses of the repositories.

## Contacts for the panel's phone

The Phone app can show contacts kept in Home Assistant, sent by a ready-made automation: [docs/phone-contacts.md](docs/phone-contacts.md).

## How it works

Each panel is one media player in Home Assistant, for pictures and sound:

- **Pictures**: ffmpeg on the Home Assistant host turns the source into an AVI of panel-sized MJPEG
  and PCM — the same kind of file the panel plays from SD — and streams it to the panel, which plays
  it through its file playback.
- **Sound** without pictures, announcements (TTS), volume and the player controls go to the
  panel's own audio player through its media player's `extended_api_services` actions, its
  sound converted for it as Home Assistant does for any ESPHome media player. That player stays
  internal: the panel is one media player in Home Assistant — also for Music Assistant. Its cover
  art shows on the panel (direct display output): the browsed item's thumbnail, the cover embedded
  in a local file or the cover image next to it, fitted and turned with Pillow. A panel without
  those actions (older firmware) plays its sound on a media player entity set up with it.

The panel says on connect what picture it wants — the framebuffer turned like LVGL with
`display_id`, the canvas upright with `canvas_id` — so there is no size or rotation to set up.

Both share the panel's speaker, so starting one stops the other.

## Sources

- **Home Assistant media**: everything in the media browser — local media, DLNA, Jellyfin/Plex
  through their integrations, radio stations, …
- **Cameras**: every camera entity with a stream.
- **Enigma2 receivers** (OpenWebif): channels and bouquets.
- **M3U / IPTV playlists**: network addresses (http, https, rtsp, rtmp, srt, udp, rtp).

Sound or pictures is told by the media's type, else by the file name or the type the server
sends.

## Use

- Each panel is one `media_player` on the panel's ESPHome device: play from the media browser, with
  `media_player.play_media`, `tts.speak` or in automations. While no picture plays it shows the
  audio player's state, title and volume.
- Seeking works in video files and in sound on the panel's own audio player: the relay starts it
  again from the new position (ffmpeg `-ss`).
- A queue: `play_media` with `enqueue` (add, next, play, replace) — from the media browser, Music
  Assistant or automations — plays videos and sound one after another. A video stopped on the panel
  (its stop, or a tap) stops the queue there; play goes on from where it was stopped.
- Next / previous: through the queue when it holds more than one item, else the next channel of the
  same bouquet, playlist group or the cameras (around the end of the list), or the next file of the
  folder it was played from (videos and sound alike).
- The panel's own LVGL dropdown lists every channel source and camera.
- A dashboard (a Home Assistant dashboard path, or any URL) shows on the panel while its "Dashboard"
  switch (an ESPHome switch) is on and nothing else plays — without that switch, whenever nothing
  else plays. Two fingers held for a second turn the switch off. Touches work in it, and its sound (the page's own and that of anything embedded in it)
  plays on the panel's speaker — captured inside Chromium, so no sound system is needed on the
  host. Light or dark: the panel's options set it, or leave it to the panel's own "Dashboard
  theme" select (an ESPHome select with options Light and Dark), followed whenever it changes.
  For a Home Assistant dashboard the setup offers to create a Home
  Assistant user for it (local network only, read-only or user group, listed under Settings →
  People → Users, removed with the panel) — only when you tick it.
- Audio output: with an `audio_router` select named "Audio output" on the panel (or one set in its
  options) the player's sound modes are the router's outputs. The panel's options set the output
  selected whenever it comes online; an Enigma2 receiver's or a playlist's options set the output its
  channels play on, a single playlist entry its own with `audio-output="<name>"` in its `#EXTINF`
  line. When such a channel stops, the output selected before comes back (unless it was changed
  meanwhile).
- Screencasts: a panel with `screen_capture:` (target `relay` or `both`) sends its screencast here
  (MJPEG pictures and the microphone's PCM, as the panel takes them); ffmpeg saves it. The panel's
  options set the folder (empty: the first media folder's `screencasts/`, so the media browser shows
  them), the file name (strftime, `{panel}` the panel's name) and the format: Matroska or AVI keep the
  pictures and sound as they come, MP4 makes H.264 and AAC of them. No dashboard while one runs.
  Live: `GET /api/esphome_media_relay/cast/live?panel=<name|entry id|address>&save=0|1` (an administrator's long-lived token as
  Bearer) gives a panel's screencast as MJPEG while it runs (a browser, VLC, or `devctl cast --mode
  live`). Opened before the cast starts, `save` decides whether it is saved too (`save=0`: live only).
- Browser: the panel's "Browser" connection (first on its Remote-Desktop page, one per panel) shows a
  normal browser of this host -- tabs, address bar, menus -- full screen. The relay runs it as the only
  program of a VNC server of its own (Xvnc, on 127.0.0.1 only) at the panel's size and shows that as
  a VNC desktop; keys, mouse and touches go to it, the close key or two fingers held end it. The
  panel's options (and its Settings > SPICE desktop) pick the browser (Chromium, Google Chrome,
  Firefox), its start page, its profile folder and how long it keeps running after the panel left
  it (its tabs kept meanwhile). Its profile folder (logins, cookies, bookmarks) is made the first time,
  one per panel and browser in `<config>/esphome_media_relay/browser/`, or the one set in the options:
  [docs/browser-profile.md](docs/browser-profile.md). No sound (as any VNC desktop).
  A panel with two interfaces (Ethernet and Wi-Fi) is known at every address its ESPHome device has (its
  mDNS announcement and `<name>.local`), not only at the one Home Assistant keeps for it.

## Testing a panel

A panel's options (Settings → Devices & services → ESPHome Media Relay → the panel → Configure → **Test the
panel**) or the panel itself (its Settings → **Tests**) run the tests picked:

- **Stream / decoder**: synthetic pages as full frames at several JPEG qualities — pictures/s drawn,
  decode time, size.
- **Network**: echo round trips, then as much as the panel takes.
- **Dashboard**: Chromium's screencast of a moving page at several qualities — pictures/s on the panel.
- **TV / AVI**: the panel's own fps and quality on ffmpeg's test picture with a tone — how fast the host
  encodes, what the panel decodes, whether its sound runs dry.
- **Sound**: a quiet tone as PCM in the direct stream — how much arrived in time.
- **Input**: a page on the panel that shows what arrives: tap, swipe, two fingers, keys (Back too),
  typing, mouse. Two fingers or Back held end it.

Each ends in a line in plain words; from the figures come settings to suggest (TV and dashboard
frame rate and quality), taken only when ticked — in Home Assistant, or on the panel's results page
when started there. Nothing else plays on the panel meanwhile. Figures the panel reports itself (stream
statistics) are not sent by the current `stream_receiver`; tests that need them are skipped. The dashboard
and input tests need
Chromium. The panel's Tests page needs, in its YAML, the `homeassistant.event` it sends and the
`relay_test_done` action it is told the last run with (see the example configuration).

## Measuring the direct stream

`esphome_media_relay.benchmark` (with a response) sends synthetic pictures to a panel as JPEG rectangles —
each frame whole or as a grid of tiles, at each JPEG quality given — as fast as the panel takes them
(or at `fps`), and returns per step what the panel received and drew: kbit/s, rectangles/s, frames
drawn/s, rectangles skipped, time waiting for a free buffer, decode+draw time per rectangle and per
frame. It needs the panel's stream statistics, which the current `stream_receiver` does not send; its
pictures stop while it runs.

```yaml
action: esphome_media_relay.benchmark
data:
  entity_id: media_player.panel_player
  grids: [1, 2, 4]
  qualities: [50, 70, 85]
  seconds: 5
response_variable: result
```

## Dashboards and browser: the programs behind them

- For a dashboard on the panel, Chromium: on Home Assistant OS and Container the integration
  installs Alpine's Chromium itself the first time a dashboard is shown, into
  `<config>/.esphome_media_relay/chromium` (some 800 MB, kept across updates). Elsewhere it uses the
  system's (`chromium` / `chromium-browser` / `google-chrome`), or one Playwright installed.
- For the panel's Browser, a VNC server and a browser: on Home Assistant OS and Container the
  integration installs Alpine's TigerVNC (and Firefox, when picked) into the same tree the first
  time. Elsewhere the system's: `Xtigervnc` (Debian / Raspberry Pi OS: `tigervnc-standalone-server`)
  or `Xvnc`, and `chromium` / `google-chrome` / `firefox`.

On Home Assistant OS and Container the browsers run as a user without rights of its own (`nobody`) and open no local
files. Where the configuration folder is closed to other users they run as root as before, and the log says so. Elsewhere they run as Home Assistant's own user: whoever uses the panel's Browser can open the files that
user can read.

## Worker (optional)

Chromium and ffmpeg can run on another machine, the worker, which sends to the panels directly:
dashboards, videos and TV, and (configurable) the panels' sound. Per task: Auto (measured), always on
the worker, or always here. Anything it can't take, or while it is away, plays here. Install it with
Docker or systemd and add it as **ESPHome Media Relay worker**. See [worker/README.md](worker/README.md).

## For developers: the panel side

A panel with P4NOS has all of this already. It is only needed in an ESPHome configuration of your own.

```yaml
api:
  custom_services: true

media_player:
  - platform: speaker
    id: panel_audio
    internal: true
    extended_api_services: {}
  - platform: stream_receiver
    id: tv_stream
    internal: true
    port: 5000
    lvgl_id: lvgl_ui
    canvas_id: video_canvas
    channels: {}

keyboard_layouts:
  relay: true

runtime_language:
  relay: true
```

`extended_api_services` gives Home Assistant the actions `media_play_audio`, `media_audio_command`,
`media_set_volume`, `media_cover` and the "Media status" text sensor the relay reads (stream port, audio state,
volume). The relay link: whenever the panel's ESPHome device comes online, the relay calls its
`relay_link_set` action with this Home Assistant's internal URL, a token of the panel's own (made once, kept in
its entry) and its stream port; the panel keeps them and sends its requests with that token.

What the panel's components ask the relay for:

| Component | Requests | Served from |
|---|---|---|
| `keyboard_layouts` (`relay: true`) | `/keyboard`, `/keyboard?layout=<name>` | the installed keyboard layouts |
| `runtime_language` (`relay: true`) | `/language`, `/language?name=<name>` | `<config>/esphome_media_relay/language/<name>.yaml` |
| `cert_store` (`relay: true`) | `/cert?name=<name>` | `<config>/esphome_media_relay/cert/<name>` |
| `screen_capture` (`relay: true`) | `/cast` | screencasts, saved as the panel's options say |
| media player (`extended_api_services`) | `/cover` | the playing sound's cover art |
| `stream_receiver` (`channels`) | `/channels`, `/play`, `/stop` | the channel sources and cameras |
