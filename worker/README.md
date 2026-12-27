# ESPHome Media Relay worker

The worker runs the heavy parts of ESPHome Media Relay on another machine: Chromium for the panels' dashboards,
ffmpeg for videos and TV, and (if you want) the conversion of the panels' sound. It sends to the panels
directly. The relay in Home Assistant stays in charge: it decides what plays where, starts it on the
worker and hears how it went. Whatever the worker can't do, or while it is away, plays on the relay as
before.

Only the worker needs installing. The relay side is the ESPHome Media Relay integration in Home Assistant; it
starts everything of its own.

## What it needs

- Linux (x86-64 or ARM64) on the same network as the panels. The panels must reach it, because they
  fetch their sound from it. The worker must reach them, and Home Assistant must reach the worker.
- Chromium, ffmpeg, Python 3.11 or newer with aiohttp and Pillow. The Docker image brings all of these.
- One port, 8765 by default (TCP: websocket and HTTP).
- A token: any long random string, which you also enter in Home Assistant.

  ```sh
  python3 -c "import secrets; print(secrets.token_urlsafe(24))"
  ```

## Install with Docker

From the `media-relay-worker` folder (the one with `relay_core`, `Dockerfile` and `compose.yaml`):

1. Put the token into `media-relay-worker.env`: `MEDIA_RELAY_WORKER_TOKEN=...`
2. Build and start it:

   ```sh
   docker compose up -d --build
   docker compose logs -f
   ```

   The log shows `Relay connected from ...` once Home Assistant connects.

`compose.yaml` uses the host's network (`network_mode: host`), so the panels reach the worker by the
host's address, and it gives Chromium 1 GB of shared memory. The worker keeps Chromium's profile in the
volume `media-relay-worker-data`.

To build from the esphome-media-relay repository instead:

```sh
docker build -f worker/Dockerfile --build-arg CORE=custom_components/esphome_media_relay/relay_core -t media-relay-worker .
docker run -d --name media-relay-worker --restart unless-stopped --network host --shm-size 1g \
  -e MEDIA_RELAY_WORKER_TOKEN=... -v media-relay-worker-data:/data media-relay-worker
```

## Install with systemd (no Docker)

On Debian or Ubuntu, as root:

```sh
apt install chromium ffmpeg python3 python3-aiohttp python3-pil fonts-dejavu-core fonts-noto-core
useradd --system --home-dir /var/lib/media-relay-worker --shell /usr/sbin/nologin media-relay-worker
mkdir -p /opt/media-relay-worker
cp -r relay_core /opt/media-relay-worker/
echo "MEDIA_RELAY_WORKER_TOKEN=..." > /etc/media-relay-worker.env
chmod 600 /etc/media-relay-worker.env
cp media-relay-worker.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now media-relay-worker
journalctl -u media-relay-worker -f
```

Without the distribution's Chromium, Playwright's works too (`python -m playwright install chromium`).
The worker finds it under `~/.cache/ms-playwright` or `PLAYWRIGHT_BROWSERS_PATH`.

## Start it by hand (to try it)

```sh
cd media-relay-worker          # the folder holding relay_core
python3 -m relay_core.worker --token ...   [--port 8765] [--data-dir ~/.media_relay_worker] [--ffmpeg /path/to/ffmpeg] [--debug]
```

`MEDIA_RELAY_WORKER_TOKEN` can stand in for `--token`.

## Connect Home Assistant

1. **Settings → Devices & services → Add integration → ESPHome Media Relay → ESPHome Media Relay worker**.
2. Enter the worker's address, its port (8765) and the token. Home Assistant checks them by connecting.
3. Once it connects, the relay measures by itself:
   - the network from Home Assistant to the worker;
   - the network from the relay and from the worker to every panel not in use;
   - how fast each machine encodes a panel's pictures.

   The panels show nothing else during the measurement, which takes a few seconds per panel.

## Settings (the worker entry's options)

Each task has one of three modes:

| Task | Default | |
|---|---|---|
| Dashboards | Auto | Chromium on the worker |
| Videos and TV | Auto | ffmpeg on the worker, also for Home Assistant's own media |
| Sound for the panels' audio players | Always here | converted on the worker, fetched from it by the panel |

The modes:

- **Auto** gives the task on a panel to the worker where the measurements say it does better.
- **Always on the worker** sends it to the worker whenever the worker is connected.
- **Always here** never sends it to the worker.

**Measure now** measures again and shows the results, with what Auto decides for each panel. Use it
after changing the network, or after adding a panel.

When every task is on Auto and the worker does better at nothing, it is rejected: it stays connected
but takes nothing over.

### What Auto asks of the worker

- **Dashboards:** Chromium on the worker, and at least 80 % of the relay's own throughput to the panel
  (5 Mbit/s or more).
- **Videos and TV:** encoding at least 1.2× real time and 10 % faster than the relay, plus 10 Mbit/s or
  more to the panel.
- **Sound:** 2 Mbit/s or more to the panel.

## Sources only Home Assistant can open

Videos from Home Assistant's media sources, cameras or anything else the worker can't reach itself go
to the worker as they are. The relay reads them (`ffmpeg -c copy`, no re-encoding) and streams them to
the worker, which transcodes them in real time. This needs at least 5 Mbit/s from Home Assistant to the
worker; below that they play on the relay. Sound the worker can't open itself always plays on the
relay.

## When the worker goes away

Everything it showed comes back to the relay: dashboards at once, videos with the next play. When it
returns, the dashboards move back to it.

## Security

Every request needs the token (`Authorization: Bearer`). The sound URLs a panel fetches carry a random
key of their own. The worker takes one relay at a time; a new connection replaces the old one. It does not
start without a token of your own (`change-me` is refused).

The connection between Home Assistant and the worker is not encrypted, and Home Assistant's dashboard token
goes over it. The worker belongs in a trusted network, or behind TLS (a TLS or VPN tunnel between the two
machines). Never open its port to the internet: whoever has the token can make it open any address.

In the Docker image the worker runs as a user without rights of its own, and Chromium without its own sandbox
(a container does not allow it by default). With systemd it runs as the user `media-relay-worker`, with
Chromium's sandbox.
