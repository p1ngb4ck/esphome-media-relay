"""What the relay and its worker share: the panel's sound settings."""

from __future__ import annotations

# The sound's rate: the panel's audio output's own, or one preferred where the output takes it.
RATE_DEVICE = "device"
SAMPLE_RATES = {RATE_DEVICE: "Device default", "prefer_48000": "Prefer 48 kHz", "prefer_44100": "Prefer 44.1 kHz"}
PREFERRED_RATES = {"prefer_48000": 48000, "prefer_44100": 44100}
# The sound's channels: the source's, or its left or right channel alone.
CHANNELS_STEREO = "stereo"
CHANNELS_LEFT = "mono_left"
CHANNELS_RIGHT = "mono_right"
CHANNEL_MODES = {CHANNELS_STEREO: "Stereo", CHANNELS_LEFT: "Mono (left)", CHANNELS_RIGHT: "Mono (right)"}
AUTO = "auto"
