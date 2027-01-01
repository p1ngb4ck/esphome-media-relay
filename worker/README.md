# The worker: a second computer helps

Without it, the computer of Home Assistant makes the pictures of videos, TV and dashboards for your panels. If that is too much for it, install the
worker on another computer. It then does this work and sends the pictures to the panels itself. Home Assistant stays in charge. When the worker is
switched off, Home Assistant takes over again.

What the panels start themselves (their own TV list and Home Assistant media) and the browser on the panel always stay with Home Assistant.

## What you need

- A computer with Linux (PC or ARM64) in the same network as the panels and Home Assistant, which stays switched on.
- Docker, or Debian / Ubuntu without Docker.
- The same version as in Home Assistant. Update both together.

## Install with Docker

1. Get the repository and go into its folder `worker`:

   ```sh
   git clone https://github.com/p1ngb4ck/esphome-media-relay
   cd esphome-media-relay/worker
   ```

   This is the newest version. If Home Assistant has an older one, run `git checkout` with its number first, for example `git checkout 0.10.12`.

2. Make a token, a long random word only you know:

   ```sh
   python3 -c "import secrets; print(secrets.token_urlsafe(24))"
   ```

   Put it into the file `media-relay-worker.env` in place of `change-me`.
3. Build and start the worker:

   ```sh
   docker compose up -d --build
   ```

`docker compose logs -f` shows what it does. Once Home Assistant is connected, it says `Relay connected from`. To update, run `git pull` and step 3 again.

## Install without Docker

On Debian or Ubuntu, as root, in the folder of the repository (`git clone` as above):

```sh
apt install chromium ffmpeg python3 python3-aiohttp python3-pil fonts-dejavu-core fonts-noto-core
useradd --system --home-dir /var/lib/media-relay-worker --shell /usr/sbin/nologin media-relay-worker
mkdir -p /opt/media-relay-worker
cp -r custom_components/esphome_media_relay/relay_core /opt/media-relay-worker/
cp worker/media-relay-worker.env /etc/media-relay-worker.env
chmod 600 /etc/media-relay-worker.env
cp worker/media-relay-worker.service /etc/systemd/system/
```

Put your token into `/etc/media-relay-worker.env` in place of `change-me`, then start it:

```sh
systemctl daemon-reload
systemctl enable --now media-relay-worker
```

`journalctl -u media-relay-worker -f` shows what it does. To update, copy `relay_core` again and run `systemctl restart media-relay-worker`.

## Connect Home Assistant

1. Settings → Devices & services → **Add integration** → **ESPHome Media Relay** → **Worker**.
2. Enter the worker's address, the port `8765` and the token.

Home Assistant then measures the network and both computers. That takes a few seconds for each panel, and the panels show nothing else meanwhile.

## Who does what

The gear beside the worker's entry has one setting for each task:

| Task | Default |
|---|---|
| Dashboards | Auto |
| Videos and TV | Auto |
| Sound without a picture | Always here |

- **Auto**: the worker takes the task where the measurement says it does it better.
- **Always on the worker**: whenever it is connected.
- **Always here**: never.

**Measure now** measures again and shows what Auto decides for each panel. Use it after you changed the network or added a panel.

## Security

The connection between Home Assistant and the worker is not encrypted, and the login of your dashboard goes over it. Keep the worker in your own
network, or put a VPN between the two computers. Never open its port to the internet.

The worker does not start with the token `change-me`.

## Details

- **Auto** asks for: dashboards: Chromium on the worker and at least 80 % of Home Assistant's own throughput to the panel (5 Mbit/s or more). Videos
  and TV: making the pictures at least 1.2 times as fast as they play and 10 % faster than Home Assistant, and 10 Mbit/s or more to the panel. Sound:
  2 Mbit/s or more to the panel. If the worker does better at nothing, it stays connected and takes nothing over.
- Sources only Home Assistant can open (its media, cameras) are read there and passed on to the worker unchanged. That needs at least 5 Mbit/s
  between the two; below it they play from Home Assistant.
- When the worker goes away, dashboards come back to Home Assistant at once, videos with the next play. When it returns, the dashboards move back.
- It listens on TCP port 8765 and takes one Home Assistant at a time. Every request needs the token; the addresses of sounds the panels fetch carry a
  random key of their own.
- The Docker image uses the host's network, because the panels fetch their sound from the worker. Inside it runs as a user without rights, and
  Chromium without its own sandbox, which a container does not allow. Without Docker it runs as the user `media-relay-worker` with Chromium's sandbox.
- Without Docker it needs Python 3.11 or newer. Without the distribution's Chromium it also uses the one of Playwright (`~/.cache/ms-playwright` or `PLAYWRIGHT_BROWSERS_PATH`).
- To try it by hand, in the folder that holds `relay_core`: `python3 -m relay_core.worker --token ...`, with `--port`, `--data-dir`, `--ffmpeg` and
  `--debug` if needed.
