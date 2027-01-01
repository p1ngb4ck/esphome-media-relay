# Built from the repository's root: compose.yaml beside this file does it.
FROM debian:trixie-slim
ARG CORE=custom_components/esphome_media_relay/relay_core
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        chromium ffmpeg python3 python3-aiohttp python3-pil \
        fonts-dejavu-core fonts-noto-core fonts-noto-color-emoji ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --system --create-home --shell /usr/sbin/nologin media-relay-worker \
    && install -d -o media-relay-worker -g media-relay-worker /data
WORKDIR /app
COPY ${CORE} /app/relay_core
# Chromium's own sandbox does not start with a container's default rights.
ENV MEDIA_RELAY_NO_SANDBOX=1
USER media-relay-worker
VOLUME /data
EXPOSE 8765
ENTRYPOINT ["python3", "-m", "relay_core.worker", "--data-dir", "/data"]
