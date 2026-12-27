"""Constants for the ESPHome Media Relay integration."""

from __future__ import annotations

from .relay_core.constants import (  # noqa: F401 -- shared with the worker
    AUTO,
    CHANNEL_MODES,
    CHANNELS_LEFT,
    CHANNELS_RIGHT,
    CHANNELS_STEREO,
    PREFERRED_RATES,
    RATE_DEVICE,
    SAMPLE_RATES,
)

DOMAIN = "esphome_media_relay"

# Config entries are of four kinds: a panel to play on, two kinds of channel source, and the worker.
CONF_TYPE = "type"
TYPE_PANEL = "panel"
TYPE_ENIGMA2 = "enigma2"
TYPE_M3U = "m3u"
TYPE_WORKER = "worker"  # ESPHome Media Relay's worker: Chromium and ffmpeg on another machine
TYPE_TELEGRAM = "telegram"
TYPE_INSTALLER = "installer"
CONF_API_ID = "api_id"
CONF_API_HASH = "api_hash"
CONF_SESSION = "session"
CONF_RING_PANEL = "ring_panel"
CONF_PANEL_WEB_USER = "panel_web_user"
CONF_PANEL_WEB_PASSWORD = "panel_web_password"
CONF_SIP_GATEWAY = "sip_gateway"
CONF_TOKEN = "token"
CONF_WORKER_MEASURE = "measure"

CONF_AUDIO_ENTITY = "audio_entity"
CONF_STREAM_PORT = "stream_port"
CONF_BOUQUET = "bouquet"
CONF_FPS = "fps"
CONF_QUALITY = "quality"
CONF_TAP_TO_STOP = "tap_to_stop"
CONF_AUDIO_CODEC = "audio_codec"
CONF_SAMPLE_RATE = "sample_rate"
CONF_CHANNELS = "channels"
CONF_DASHBOARD = "dashboard"
CONF_DASHBOARD_TOKEN = "dashboard_token"
CONF_LINK_TOKEN = "link_token"
CONF_DASHBOARD_USER = "dashboard_user"  # id of the Home Assistant user made for the dashboard
CONF_DASHBOARD_TOKEN_ID = "dashboard_token_id"  # its token's id when an existing user's (removed with the panel)
CONF_DASHBOARD_EXISTING_USER = "dashboard_existing_user"
CONF_DASHBOARD_GROUP = "dashboard_group"
CONF_DASHBOARD_ACCESS = "dashboard_access"
CONF_DASHBOARD_SCHEME = "dashboard_scheme"  # the dashboard's color scheme; SCHEME_PANEL: the panel's select
CONF_DASHBOARD_QUALITY = "dashboard_quality"  # the highest JPEG quality of its stills
CONF_DASHBOARD_FPS = "dashboard_fps"  # stills per second at most; 0: as many as the panel takes
CONF_DASHBOARD_KEEP = "dashboard_keep"  # minutes its browser page stays after it was last shown
CONF_DESKTOP_QUALITY = "desktop_quality"  # the highest JPEG quality of a remote desktop's pictures
CONF_DESKTOP_FPS = "desktop_fps"  # its pictures per second at most; 0: as many as the panel takes
# The panel's Browser (desktop/browser_host.py): the browser of this host run in a VNC server of its own.
CONF_BROWSER_APP = "browser_app"  # which browser (browser_host.BROWSERS); empty: the first one found
CONF_BROWSER_HOME = "browser_home"  # its start page
CONF_BROWSER_PROFILE = "browser_profile"  # its profile folder; empty: one per panel and browser (made when missing)
CONF_BROWSER_KEEP = "browser_keep"  # minutes it keeps running after the panel left it
# The panel's screencasts taken in (cast.py): the folder, the file name (strftime, {panel}), the format.
CONF_META_VERIFY_TOKEN = "meta_verify_token"
CONF_META_APP_SECRET = "meta_app_secret"
CONF_CAST_DIR = "cast_dir"  # empty: Home Assistant's first media folder's screencasts/
CONF_CAST_NAME = "cast_name"
CONF_CAST_FORMAT = "cast_format"
SCHEME_PANEL = "panel"
SCHEME_LIGHT = "light"
SCHEME_DARK = "dark"
CONF_PANEL = "panel"
CONF_OUTPUT_ENTITY = "output_entity"  # the panel's audio output select; empty: found on its device
CONF_DEFAULT_OUTPUT = "default_output"  # selected whenever the panel comes online
CONF_AUDIO_OUTPUT = "audio_output"  # a source's own output, while one of its channels plays
CONF_HA_SOUND = "ha_sound"  # where Home Assistant media sound plays: HA_SOUND_PANEL or HA_SOUND_PLAYER
HA_SOUND_PANEL = "panel"  # the panel's own player, through this relay
HA_SOUND_PLAYER = "media_player"  # a media player entity: audio_entity, else the panel device's own
MANUAL = "manual"
AUDIO_CODECS = [AUTO, "pcm", "mp3", "flac"]

DEFAULT_PANEL_PORT = 5000
DEFAULT_E2_STREAM_PORT = 8001
DEFAULT_FPS = 25
DEFAULT_QUALITY = 7
DEFAULT_TAP_TO_STOP = True
DEFAULT_DASHBOARD_QUALITY = 90
DEFAULT_DASHBOARD_FPS = 0
DEFAULT_DASHBOARD_KEEP = 10
DEFAULT_DESKTOP_QUALITY = 85
DEFAULT_DESKTOP_FPS = 0
DEFAULT_BROWSER_HOME = "about:blank"
DEFAULT_BROWSER_KEEP = 10

# Media ids of this integration's own items (everything else is a media-source id or a URL).
SCHEME = "relay://"
ID_ROOT = "relay://root"
ID_TV = "relay://tv"
ID_CAMERAS = "relay://cameras"
ID_SOURCE = "relay://source/"  # relay://source/<entry_id>[/<group>]
ID_E2 = "relay://e2/"  # relay://e2/<entry_id>/<service reference>
ID_M3U = "relay://m3u/"  # relay://m3u/<entry_id>/<index>
ID_CAMERA = "relay://camera/"  # relay://camera/<entity_id>

# Dispatcher signal: a relay to a panel (its Panel.id) started or ended.
SIGNAL_SESSION = f"{DOMAIN}_session"
