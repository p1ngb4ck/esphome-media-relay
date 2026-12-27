"""The connection to a panel's stream port (relay_core/link.py, shared with the worker)."""

from .relay_core.link import (  # noqa: F401
    CODEC_FLAC,
    CODEC_MP3,
    CODEC_PCM,
    PanelLink,
    Picture,
    RelayError,
    audio_channel_args,
    audio_codec_args,
    channel_setting,
    rate_setting,
)
