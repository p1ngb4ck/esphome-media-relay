"""How the relay and its worker talk: one websocket (/ws) with JSON requests ({"id", "op", ...},
answered {"id", "ok", ...} or {"id", "ok": false, "error"}) and events ({"event", ...}), all
with the worker's token (Authorization: Bearer). A relayed source goes as a POST to /feed/<sid>;
/sink takes what the relay sends to measure the network to the worker; the panel's audio player
fetches /audio/<key>.<format> (the key is the secret).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

PROTOCOL = 1
DEFAULT_PORT = 8765
WS_PATH = "/ws"
FEED_PATH = "/feed/"
SINK_PATH = "/sink"
AUDIO_PATH = "/audio/"

# Requests
OP_HELLO = "hello"
OP_PROBE_PANEL = "probe_panel"
OP_PROBE_ENCODE = "probe_encode"
OP_PROBE_URL = "probe_url"
OP_DASHBOARD_ATTACH = "dashboard_attach"
OP_DASHBOARD_SETTINGS = "dashboard_settings"
OP_DASHBOARD_DETACH = "dashboard_detach"
OP_DASHBOARD_CLOSE = "dashboard_close"
OP_SESSION_START = "session_start"
OP_SESSION_STOP = "session_stop"
OP_AUDIO_CREATE = "audio_create"
OP_AUDIO_DROP = "audio_drop"

# Events
EV_DASHBOARD_CLOSE = "dashboard_close_request"  # held closed on the panel
EV_DASHBOARD_ENDED = "dashboard_ended"  # its connection to the panel ended
EV_SESSION_STARTED = "session_started"  # the first picture went out
EV_SESSION_DURATION = "session_duration"
EV_SESSION_PICTURE = "session_picture"  # the panel wants another picture
EV_SESSION_ENDED = "session_ended"
EV_SESSION_SEEK = "session_seek"
EV_AUDIO_DURATION = "audio_duration"


@dataclass
class PanelRef:
    """What the worker knows of a panel: where it is and what its link needs."""

    id: str
    name: str
    address: str
    port: int
    tap_to_stop: bool = True
    sample_rate: str = "device"

    @classmethod
    def of(cls, panel: Any) -> PanelRef:
        return cls(panel.id, panel.name, panel.address, panel.port, panel.tap_to_stop, panel.sample_rate)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PanelRef:
        return cls(**{key: data[key] for key in cls.__dataclass_fields__ if key in data})

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)
