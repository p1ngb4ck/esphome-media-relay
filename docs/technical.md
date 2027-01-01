# How it works

For people who build their own ESPHome configuration, run a firewall or want to know what happens. To use a panel you do not need this page.

## Pictures and sound

- **Videos, TV and cameras:** ffmpeg on Home Assistant's computer turns the source into an AVI of MJPEG pictures in the panel's size and sound, and
  streams it to the panel. The panel's JPEG decoder (hardware) shows the pictures.
- **Dashboards:** a Chromium without a window on Home Assistant's computer opens the page in the panel's size. Each changed picture goes to the panel
  as a JPEG, which its decoder writes straight into the screen's memory. Touches, keys and mouse go back to the page. The page's sound is captured
  inside Chromium.
- **Sound without a picture**, spoken messages and the volume go to the panel's own audio player, converted as Home Assistant does for any ESPHome
  media player. The cover shows on the panel. A panel without such a player uses a media player entity you choose.
- **The browser on the panel:** a VNC server (Xvnc) with the browser as its only program. It listens on `127.0.0.1` only. When the panel asks for
  its browser, a port opens for one connection, from that panel's address only, with a password made anew each time the browser starts.

The panel says by itself which picture size it wants and how it is turned. Nothing has to be set up for that.

## Ports

| From | To | Port | For |
|---|---|---|---|
| Home Assistant | panel | 6053 | ESPHome |
| Home Assistant | panel | 5000 | pictures, and back: touches, keys, mouse |
| Home Assistant | panel | 554 | the panel's camera |
| Home Assistant | panel | 80 | files of messages (Telegram) |
| Home Assistant | panel | UDP 5060 | calls |
| panel | Home Assistant | 8123 | the panel's lists and requests, sound |
| panel | Home Assistant | a free port for each connection | screencasts, the browser |
| panel | Home Assistant | UDP 5062, TCP 5063 | calls through Telegram. Open only while that is switched on |
| Home Assistant, panel | worker | 8765 | the worker |
| worker | panel | 5000 | pictures |
| worker | Home Assistant | 8123 | the dashboard's page |
| Home Assistant | TV receiver | 8001 and its web interface | channels |

The panel uses Home Assistant's **local address** from Settings → System → Network.

## Programs and files

On Home Assistant OS and Container the integration installs Chromium, and for the panel's browser TigerVNC (and Firefox, if chosen), when they are
first needed. They go into `<config>/.esphome_media_relay/chromium` (about 800 MB), stay across updates and are installed anew when the system below
Home Assistant changes its release. Elsewhere it uses the system's: `chromium`, `chromium-browser` or `google-chrome`, or one installed by Playwright,
and `Xtigervnc` or `Xvnc`.

| Folder | What |
|---|---|
| `<config>/.esphome_media_relay/chromium` | the installed programs |
| `<config>/esphome_media_relay/browser` | the browsers' profiles |
| `<config>/esphome_media_relay/keyboard`, `language`, `cert` | keyboard layouts, languages and certificates the panels fetch |
| `<config>/esphome_media_relay/telegram` | the Telegram login |

**Security.**

- On Home Assistant OS and Container the browsers run as the user `nobody`, who has no rights of its own, and open no local files. They never run as
  root: if `nobody` cannot get to the browser or its profile, the browser does not start and the log names the folder. `chmod o+x` on that folder
  lets it through without letting it read anything else.
- A Container that does not run as root cannot install the browser. Dashboards and the browser on the panel then need the worker or another
  installation.
- Elsewhere they run as Home Assistant's own user, or as `nobody` if Home Assistant runs as root. Whoever uses the browser on the panel can open
  the files that user can read.
- Chromium for the dashboards is controlled over a pipe and opens no port.
- Each panel has a token of its own for its requests.
- The P4NOS installer's page can be opened without a login while it is switched on. It holds only the addresses of the repositories. It shows a
  source that is not the original one and asks before it writes.

## Your own ESPHome configuration

A panel with P4NOS has all of this already. The components come from
[github.com/p1ngb4ck/esphome](https://github.com/p1ngb4ck/esphome) (`external_components`).

```yaml
api:
  custom_services: true
  actions:
    - action: relay_link_set
      variables:
        url: string
        token: string
        port: int
      then:
        - lambda: |-
            relay_link::global_relay_link->on_set(url.str(), token.str(), port);

http_request:

text_sensor:

relay_link:

lvgl:
  id: lvgl_ui
  resume_on_input: false
  video_output:
    canvases: [video_canvas]
  pages:
    - id: video_page
      widgets:
        - canvas:
            id: video_canvas
            width: 100%
            height: 100%
            external_buffer: true

media_player:
  - platform: speaker
    id: panel_audio
    internal: true
    # its pipelines and speaker as usual
  - platform: stream_receiver
    id: tv_stream
    internal: true
    port: 5000
    lvgl_id: lvgl_ui

media_player_extended_api:
  - media_player_id: panel_audio
    lvgl_id: lvgl_ui
```

- `media_player_extended_api` gives Home Assistant the actions `media_play_audio`, `media_audio_command`, `media_set_volume` and `media_cover`, and
  the text sensor "Media status" that this integration reads.
- `relay_link_set`: whenever the panel comes online, the integration calls it with Home Assistant's local address, the panel's token and its stream
  port.
- A switch named **Dashboard** says whether the dashboard shows. Without it the dashboard shows whenever nothing else plays. A select **Dashboard
  theme** with the options Light and Dark sets its colours.
- The relay link keeps the channel list: `relay_link.channels.*` actions.
- `browser:` with `relay: true` connects the `remote_desktop` component to the browser on Home Assistant's computer.

What the panel's components ask for, below `/api/esphome_media_relay`:

| Component | Requests |
|---|---|
| `relay_link` | `/channels`, `/play`, `/stop`, `/browse`, `/image`, `/options` |
| `media_player_extended_api` | `/cover` |
| `browser` | `/desktop` |
| `screen_capture` (`relay: true`) | `/cast` |
| `keyboard_layouts` (`relay: true`) | `/keyboard`, `/keyboard?layout=<name>` |
| `runtime_language` (`relay: true`) | `/language`, `/language?name=<name>` |
| `cert_store` (`relay: true`) | `/cert?name=<name>` |

Languages are files `<name>.yaml` in the folder above. `screen_capture` sends with the target `relay` or `both`. A panel with Ethernet and Wi-Fi is
known at all the addresses its ESPHome device has. For tests started on the panel it sends the event `esphome.relay_test`, and the actions
`relay_test_step` and `relay_test_done` tell it the results.

`/audio` serves the sound Home Assistant converted for a panel. The requests are described at the top of
[panel_api.py](../custom_components/esphome_media_relay/panel_api.py).

## A running screencast, live

`GET /api/esphome_media_relay/cast/live?panel=<name, entry id or address>&save=0|1` with an administrator's long-lived token (`Authorization: Bearer`)
gives a panel's screencast as MJPEG while it runs, for a browser or VLC. Opened before the recording starts, `save=0` means that it is only shown and
not saved.

## Measuring

The action `esphome_media_relay.benchmark` sends test pictures to a panel, whole or as a grid of tiles, at each quality given, as fast as the panel
takes them (or at `fps`). It answers with what the panel received and drew. It needs a P4NOS from January 2027 or newer.

```yaml
action: esphome_media_relay.benchmark
data:
  entity_id: media_player.kitchen_panel
  grids: [1, 2, 4]
  qualities: [50, 70, 85]
  seconds: 5
response_variable: result
```
