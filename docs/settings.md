# Settings in detail

Settings → Devices & services → **ESPHome Media Relay** → the gear beside an entry. What you leave empty keeps its default.

## The panel in Home Assistant

Each panel has these entities on its ESPHome device:

- a **media player** for pictures and sound. The panel's own audio player is hidden, because this one stands for both.
- a camera **Camera stream**, if the panel has a camera and its live stream is installed.
- a select **Keyboard layout** for a keyboard at the panel.

**What plays.** Everything in Home Assistant's media browser, also what other integrations add to it, such as DLNA, Jellyfin or Plex. For music the
panel shows the cover: the one of the media browser, the one inside the file, or the picture beside it.

**Queue.** `media_player.play_media` with `enqueue` (`add`, `next`, `play`, `replace`) puts videos and sound one after another, also from the media
browser and Music Assistant. A video stopped on the panel stops the queue there. Play goes on from where it was stopped.

**Next and previous** go through the queue if it holds more than one item. Else they take the next channel of the same bouquet or playlist group, the
next camera, or the next file of the folder.

**Seeking** works in video files and in sound. Channels and other entries of a playlist cannot be seeked.

Picture and sound share the panel's speaker, so starting one stops the other.

## Dashboard

| Setting | Default | |
|---|---|---|
| Dashboard to show on the panel | empty | a path of this Home Assistant (`/lovelace/0`) or any address |
| Light or dark | the panel's own | as the panel's setting "Dashboard theme" says, or always one of them |
| Picture quality | 90 | |
| Pictures per second at most | 0 | 0: no limit |
| Keep the page open | 10 minutes | an open page is back at once |

It shows while the panel's switch **Dashboard** is on and nothing else plays. Its sound plays on the panel.

Two fingers held or a key held close it. The panel's Settings → **Dashboard** say which key and how long.

The user made for a dashboard can only log in from your local network. It is listed under Settings → People → Users and is removed with the panel's
entry. Without it, choose one of your users in the same step.

If the dashboard's browser ends unexpectedly, the dashboard closes and the log says so. Switch it off and on again to show it.

## TV, videos and cameras

| Setting | Default | |
|---|---|---|
| Pictures per second | 25 | |
| Picture quality | 7 | 2 is best, 31 is smallest |
| A tap on the panel stops playback | on | |

Every camera of Home Assistant is in the list. One without a live stream says so when you choose it.

## Sound and audio outputs

If the panel has a select "Audio output" (speaker, Bluetooth, USB), its outputs are the media player's **sound modes**. You can set:

- for a panel, the output it takes after it starts,
- for a TV receiver or a playlist, the output its channels play on,
- for a single playlist entry, its own with `audio-output="<name>"` in its `#EXTINF` line.

When such a channel stops, the output from before comes back, unless it was changed meanwhile.

## Browser

| Setting | Default | |
|---|---|---|
| Which browser | Chromium | or Firefox; Google Chrome only where you installed it yourself |
| Start page | an empty page | |
| Keep it running after it was closed | 10 minutes | its tabs stay open meanwhile |
| Folder for its logins and bookmarks | empty | one folder for each panel and browser: [the profile](browser-profile.md) |

It has no sound. Each panel has a browser of its own. Two fingers or the Back key held leave it. The panel's own settings have the same fields.

## Screencasts

| Setting | Default | |
|---|---|---|
| Folder | empty | `screencasts` in your first media folder |
| File name | `{panel}_%Y-%m-%d_%H-%M-%S` | `{panel}` becomes the panel's name |
| Format | Matroska | Matroska and AVI keep picture and sound as they come. MP4 plays everywhere, but making it takes computing time |

The dashboard waits while a recording runs.

## WhatsApp and Facebook Messenger

For people with an app of their own in Meta's developer portal. Messages that arrive there reach the panel's Messenger.

1. Enter a verify token of your choice and the app's secret here.
2. In Meta's portal enter Home Assistant's external address followed by `/api/esphome_media_relay/meta_webhook` as the callback, and the same verify
   token.

To send from the panel you need a script `script.p4_messenger_out` of your own that hands the message to Meta. Without it the log says that a message
was not sent.

## Telegram account

The panel's Messenger logs in to Telegram itself and does not need this entry. It is for **calls**: a phone call from the panel can go to a Telegram
contact, with the picture of the panel's camera.

1. Get an API ID and an API hash for yourself at [my.telegram.org](https://my.telegram.org) under **API development tools**.
2. **Add integration** → **ESPHome Media Relay** → **Telegram account**, and enter them.
3. Scan the QR code with Telegram on your phone: Settings → Devices → **Link Desktop Device**.
4. Calls are off at first. Switch them on with the gear beside the entry, and choose the panel that rings.

To send files from the panel, enter the login of the panel's web page there too, if it has one.

Home Assistant is then logged in with your own Telegram account. The login stays listed in Telegram under Settings → Devices, also after you removed
the entry. End it there.

## Test the panel

**Test the panel**, or Settings → **Tests** on the panel itself, run the tests you pick. Nothing else plays on the panel meanwhile.

| Test | What it does |
|---|---|
| Stream / decoder | how many full pictures per second the panel draws, at several qualities |
| Network | how long a message takes there and back, and how much the panel can receive |
| Dashboard | a moving page at several qualities |
| TV / AVI | a test picture with a tone: how fast Home Assistant's computer makes it. The panel gives no figures of its own for it |
| Sound | a quiet tone, and how much of it arrived in time |
| Input | shows what arrives: taps, swipes, two fingers, keys, text, mouse. Two fingers or the Back key held end it |

Dashboard and Input need the browser for dashboards. Each test ends with a sentence that says what it found. Suggested settings are only taken if you tick them. Stream and Sound need a P4NOS from
January 2027 or newer.

## Removing it

Removing a panel's entry removes the user and the login of its dashboard. These stay until you delete them yourself: the browsers' profiles
(`esphome_media_relay/browser` in your configuration folder), the installed browser (`.esphome_media_relay`, about 800 MB) and your screencasts.
