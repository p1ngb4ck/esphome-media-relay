# ESPHome Media Relay

Turns an ESP32-P4 touch panel into a media player of Home Assistant that also shows pictures: live TV, cameras, videos and your dashboards. It is
made for panels with [P4NOS](https://p4nos.vmzone.de).

**Alpha:** it runs on our own panels and has seen little testing elsewhere. Please [report](https://github.com/p1ngb4ck/esphome-media-relay/issues)
what does not work.

![The panel in Home Assistant's media browser](docs/images/media-browser.png)

## What you can do with it

- **Play on the panel** whatever Home Assistant's media browser offers: your own videos and music, radio stations, cameras, spoken messages.
- **Watch TV**: channels of a TV receiver with Enigma2 (VU+, Dreambox and others) or of an IPTV playlist, also from a list on the panel.
- **Show a dashboard** full screen on the panel and use it with your fingers, a keyboard or a mouse.
- **Use a browser on the panel**: a normal one with tabs, started from the panel's Remote-Desktop app.
- **Record the panel's screen** and find the recording in the media browser.
- **Telegram calls** from the panel, and WhatsApp and Facebook messages on it: [for people who want to set that up](docs/settings.md).
- **Install P4NOS** on a new board from Home Assistant.

## What you need

- A panel with P4NOS that is already connected to Home Assistant (Settings → Devices & services → **ESPHome**). On the panel the packages
  **Media Relay** and **Media player** are installed. Dashboards also need **Dashboard**, the browser **Remote-Desktop**, and recordings
  **Screen capture**.
- Home Assistant 2025.8 or newer.
- For dashboards and the browser: about 1 GB of free disk space and a computer with some power to spare. A Raspberry Pi 4 or 5 is fine.

With Home Assistant OS and Container everything else comes by itself. If you installed Home Assistant in another way, see
[Home Assistant without OS or Container](#home-assistant-without-os-or-container).

## Install

1. Open the repository in [HACS](https://hacs.xyz) with this button and choose **Download**:

   [![Open this repository in HACS on your Home Assistant.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=p1ngb4ck&repository=esphome-media-relay&category=integration)

   Or by hand: in HACS open the menu at the top right → **Custom repositories** and add
   `https://github.com/p1ngb4ck/esphome-media-relay` with the type **Integration**.
2. Restart Home Assistant.
3. Settings → Devices & services → **Add integration** → **ESPHome Media Relay** → **Panel**, and pick your panel.
4. A form with settings opens. You can leave everything as it is and choose **Submit**.

Without HACS: copy the folder `custom_components/esphome_media_relay` of this repository into the folder `custom_components` of your Home Assistant
configuration, then go on with step 2.

![The form with the panel's settings](docs/images/panel-settings.png)

## Play something

Open **Media** in Home Assistant's sidebar. First pick the panel at the bottom right, where it says "Web browser". Then choose something to play:
**Cameras**, your channels, or **Media sources** with everything else. The picture is fitted to the panel by itself.

- **Stop**: in Home Assistant, or with a tap on the panel.
- **Next and previous** change the channel, or the file of the same folder.
- **Automations**: the panel is a normal media player. `media_player.play_media` and spoken messages (`tts.speak`) work as with any other.

## TV channels

Add the integration once more and choose what you have:

- **TV receiver (Enigma2)**: the address of the receiver's web interface, for example `http://192.168.0.20`.
- **Playlist (M3U, IPTV)**: the address of the playlist, or the path of a playlist file on the computer of Home Assistant. Its entries may be
  `http`, `https`, `rtsp`, `rtmp`, `srt`, `udp` and `rtp` addresses.

The channels appear in the media browser once the panel is picked there, and on the panel in the Media app under **TV**.

## Show a dashboard

1. Settings → Devices & services → ESPHome Media Relay → the gear beside your panel → **Settings**.
2. Enter the dashboard as its path, for example `/lovelace/0`. That is the part of the address behind your Home Assistant's name when the dashboard
   is open. The address of any other web page works too.
3. For a dashboard of Home Assistant the next step offers a user of its own for the panel, so it needs no password of yours. Tick **Create this
   user**. Choose the group **User** if you want to switch things on the dashboard. With **Read-only** the panel only shows it.
4. Switch on **Dashboard** on the panel, or the switch of the same name in Home Assistant.

![A dashboard as the panel shows it](docs/images/dashboard.png)

The dashboard fills the whole screen. **To close it, hold two fingers on the screen for a second**, or hold the Back key of a keyboard or remote.
While a video plays, the dashboard waits and comes back afterwards.

The first time takes several minutes on Home Assistant OS and Container, because the integration installs a browser for it. Home Assistant's log says
when it starts and when it is done.

Keyboard and mouse work with a P4NOS from January 2027 or newer. Older ones send only touches.

## The browser on the panel

In the panel's **Remote-Desktop** app choose **Browser**. It runs on the computer of Home Assistant and keeps its logins and bookmarks there. Which
browser, its start page and how long it stays open are in the panel's settings under **Browser**. It needs a P4NOS from January 2027 or newer.

**To leave it, hold two fingers on the screen**, or hold the Back key. On Home Assistant OS and Container the first start takes several minutes,
because the browser is installed then. The panel tells you to try again later.

Anyone at the panel can use what you are logged in to there: [what to know about its profile](docs/browser-profile.md).

## Record the panel's screen

On the panel open Settings → **Screen capture** and set the target to Media Relay. A recording started on the panel is then saved in the folder
`screencasts` of your media folder and shows up in the media browser.

## Put P4NOS on a board from Home Assistant

**Add integration** → **ESPHome Media Relay** → **P4NOS installer**. Administrators then find the installer in the sidebar.

It needs Home Assistant opened over **HTTPS**, in Chrome or Edge, on the computer the board is plugged into: browsers allow access to USB only then.
If that does not fit, use the same installer on the [P4NOS website](https://p4nos.vmzone.de). If you build P4NOS yourself, enter your own
repositories in its settings.

## Contacts for the panel's phone

The Phone app can show contacts kept in Home Assistant, sent by a ready-made automation: [docs/phone-contacts.md](docs/phone-contacts.md).

## Worker (optional)

If your Home Assistant computer is too slow for videos or dashboards, a second computer can do that work: [worker/README.md](worker/README.md).

## If something does not work

| What you see | What to do |
|---|---|
| The panel is not in the list | It must be connected in the ESPHome integration first, and switched on. |
| The panel's own lists (TV, Home Assistant media) stay empty | The panel has to reach Home Assistant at its local address. Check Settings → System → **Network** → Home Assistant URL. |
| The picture stutters | Settings of the panel → **TV, videos and cameras**: a higher number for the picture quality. A cable instead of Wi-Fi helps most. |
| The dashboard stays away | Look at Settings → System → **Logs**. The first time, the browser for it is still being installed. |
| The log says the browser cannot get to a folder | Home Assistant Container only: run `chmod o+x` on the folder the log names. |
| The dashboard shows a login page | Settings of the panel: enter the dashboard as a path (`/lovelace/0`) and let the next step create its user. |
| A TV receiver has no channels | Check its address and the name of the bouquet. It has to be written exactly as on the receiver. |

**Test the panel** (the gear beside your panel → **Test the panel**) checks network, picture, sound and touch one after the other and suggests
better settings.

Still stuck? Open an [issue](https://github.com/p1ngb4ck/esphome-media-relay/issues) with what you did, what you saw and the lines from the log.

## Home Assistant without OS or Container

There the integration uses the programs of your system. Install `ffmpeg`, for dashboards also `chromium`, and for the browser on the panel also a
VNC server. On Debian and Raspberry Pi OS:

```sh
sudo apt install ffmpeg chromium tigervnc-standalone-server
```

## More

- [All settings and what the panel can do in detail](docs/settings.md)
- [How it works, its ports and files, and your own ESPHome configurations](docs/technical.md)
- [The browser's profile](docs/browser-profile.md)
- [Contacts for the panel's phone](docs/phone-contacts.md)
- [The worker](worker/README.md)
