"""Configuration, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Tuple

SERVER_TYPES = ("auto", "chrony", "ntpd", "probe")
GPSD_MODES = ("auto", "true", "false")
DEFAULT_REFERENCES = ("time.cloudflare.com", "time.google.com")


def _str(name: str, default: str = "") -> str:
    v = os.environ.get(name)
    return default if v is None or v.strip() == "" else v.strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_str(name, str(default)))
    except ValueError:
        raise SystemExit(f"{name} must be an integer")


def _float(name: str, default: float) -> float:
    try:
        return float(_str(name, str(default)))
    except ValueError:
        raise SystemExit(f"{name} must be a number")


def _bool(name: str, default: bool) -> bool:
    v = _str(name).lower()
    if v == "":
        return default
    return v in ("1", "true", "yes", "on")


def _choice(name: str, default: str, allowed: Tuple[str, ...]) -> str:
    v = _str(name, default).lower()
    if v not in allowed:
        raise SystemExit(f"{name} must be one of: {', '.join(allowed)} (got '{v}')")
    return v


def _list(name: str, default: Tuple[str, ...]) -> Tuple[str, ...]:
    """Unset -> default. Set but empty -> empty list (feature switched off)."""
    v = os.environ.get(name)
    if v is None:
        return default
    return tuple(x for x in v.replace(",", " ").split() if x)


@dataclass(frozen=True)
class Config:
    server_name: str = "NTP server"
    # The machine that runs the NTP daemon. CHRONY_HOST is still accepted as an alias.
    server_host: str = "127.0.0.1"
    # auto = try chrony, then ntpd, then fall back to querying the NTP port only
    server_type: str = "auto"
    # chrony (read with chronyc over UDP; needs bindcmdaddress + cmdallow on the server)
    chrony_port: int = 323
    chronyc_bin: str = "chronyc"
    poll_interval: float = 5.0
    # gpsd (JSON over TCP). auto = show GPS panels only when a GPS is detected.
    gpsd_mode: str = "auto"
    gpsd_host: str = "127.0.0.1"
    gpsd_port: int = 2947
    # direct NTP probe (latency, and the reference for the browser clock comparison)
    ntp_host: str = "127.0.0.1"
    ntp_port: int = 123
    ntp_interval: float = 5.0
    ntp_timeout: float = 1.5
    # optional agent on the chrony server: client list and request counters
    agent_url: str = ""
    agent_token: str = ""
    agent_interval: float = 15.0
    clients_view: str = "full"   # full | masked | count
    # public servers used as an independent cross-check
    reference_servers: Tuple[str, ...] = DEFAULT_REFERENCES
    reference_interval: float = 64.0
    # web server
    listen_host: str = "0.0.0.0"
    listen_port: int = 8080
    basic_auth_user: str = ""   # older option: the browser's own password pop-up
    basic_auth_pass: str = ""
    auth_user: str = ""         # login page with a session cookie
    auth_password: str = ""
    auth_password_hash: str = ""
    auth_secret: str = ""       # optional: signs the session cookie; default is a random key kept in /data
    auth_session_hours: float = 12.0
    auth_cookie_secure: str = "auto"   # auto | true | false
    login_preview: str = "full"   # sign-in page extras: full (globe, satellites, clock) | clock | off
    trust_proxy: bool = False   # believe X-Forwarded-For / X-Forwarded-Proto from a reverse proxy
    # alerts
    notify_min_level: str = "warn"      # warn | bad: lowest level that counts as a problem
    notify_delay_s: float = 120.0       # how long a problem must last before anyone is told
    notify_repeat_s: float = 0.0        # remind again after this long while still broken, 0 = never
    notify_recovery: bool = True
    notify_link: str = ""               # address of this dashboard, added to messages
    notify_ntfy_url: str = ""           # e.g. https://ntfy.sh/my-secret-topic
    notify_ntfy_token: str = ""
    notify_webhook_url: str = ""
    notify_smtp_host: str = ""
    notify_smtp_port: int = 587
    notify_smtp_security: str = "starttls"   # starttls | ssl | none
    notify_smtp_user: str = ""
    notify_smtp_password: str = ""
    notify_email_from: str = ""
    notify_email_to: str = ""
    # history
    data_dir: str = "/data"
    history_days: int = 7
    sample_interval: float = 10.0
    # privacy
    coord_decimals: int = 2
    hide_position: bool = False
    # map
    map_tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    map_tile_url_dark: str = ""   # optional: a real dark tile set; empty = darken the normal tiles
    map_attribution: str = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    debug: bool = False

    # kept so older code and tests that use the previous names keep working
    @property
    def auth_mode(self) -> str:
        """login if any AUTH_* credential is set (an incomplete one is an error, never 'open'), else basic or none."""
        if self.auth_user or self.auth_password or self.auth_password_hash:
            return "login"
        return "basic" if self.basic_auth_user else "none"

    @property
    def chrony_host(self) -> str:
        return self.server_host

    @property
    def gpsd_enabled(self) -> bool:
        return self.gpsd_mode != "false"

    @classmethod
    def from_env(cls) -> "Config":
        host = _str("SERVER_HOST") or _str("CHRONY_HOST", "127.0.0.1")
        refs = _list("REFERENCE_SERVERS", DEFAULT_REFERENCES)[:4]
        gpsd_raw = _str("GPSD_ENABLED", "auto").lower()
        gpsd_raw = {"1": "true", "yes": "true", "on": "true", "0": "false", "no": "false", "off": "false"}.get(gpsd_raw, gpsd_raw)
        if gpsd_raw not in GPSD_MODES:
            raise SystemExit(f"GPSD_ENABLED must be one of: {', '.join(GPSD_MODES)} (got '{gpsd_raw}')")
        return cls(
            server_name=_str("SERVER_NAME", "NTP server"),
            server_host=host,
            server_type=_choice("SERVER_TYPE", "auto", SERVER_TYPES),
            chrony_port=_int("CHRONY_PORT", 323),
            chronyc_bin=_str("CHRONYC_BIN", "chronyc"),
            poll_interval=max(1.0, _float("POLL_INTERVAL", _float("CHRONY_INTERVAL", 5.0))),
            gpsd_mode=gpsd_raw,
            gpsd_host=_str("GPSD_HOST", host),
            gpsd_port=_int("GPSD_PORT", 2947),
            ntp_host=_str("NTP_HOST", host),
            ntp_port=_int("NTP_PORT", 123),
            ntp_interval=max(1.0, _float("NTP_INTERVAL", 5.0)),
            ntp_timeout=max(0.2, _float("NTP_TIMEOUT", 1.5)),
            agent_url=_str("AGENT_URL"),
            agent_token=_str("AGENT_TOKEN"),
            agent_interval=max(5.0, _float("AGENT_INTERVAL", 15.0)),
            clients_view=_choice("CLIENTS_VIEW", "full", ("full", "masked", "count")),
            reference_servers=refs,
            reference_interval=max(32.0, _float("REFERENCE_INTERVAL", 64.0)),
            listen_host=_str("LISTEN_HOST", "0.0.0.0"),
            listen_port=_int("PORT", 8080),
            basic_auth_user=_str("BASIC_AUTH_USER"),
            basic_auth_pass=_str("BASIC_AUTH_PASS"),
            auth_user=_str("AUTH_USER"),
            auth_password=_str("AUTH_PASSWORD"),
            auth_password_hash=_str("AUTH_PASSWORD_HASH"),
            auth_secret=_str("AUTH_SECRET"),
            auth_session_hours=min(24.0 * 90, max(0.1, _float("AUTH_SESSION_HOURS", 12.0))),
            auth_cookie_secure=_choice("AUTH_COOKIE_SECURE", "auto", ("auto", "true", "false")),
            trust_proxy=_bool("TRUST_PROXY", False),
            login_preview=_choice("LOGIN_PREVIEW", "full", ("full", "clock", "off")),
            notify_min_level=_choice("NOTIFY_MIN_LEVEL", "warn", ("warn", "bad")),
            notify_delay_s=max(0.0, _float("NOTIFY_DELAY_S", 120.0)),
            notify_repeat_s=max(0.0, _float("NOTIFY_REPEAT_S", 0.0)),
            notify_recovery=_bool("NOTIFY_RECOVERY", True),
            notify_link=_str("NOTIFY_LINK"),
            notify_ntfy_url=_str("NOTIFY_NTFY_URL"),
            notify_ntfy_token=_str("NOTIFY_NTFY_TOKEN"),
            notify_webhook_url=_str("NOTIFY_WEBHOOK_URL"),
            notify_smtp_host=_str("NOTIFY_SMTP_HOST"),
            notify_smtp_port=_int("NOTIFY_SMTP_PORT", 587),
            notify_smtp_security=_choice("NOTIFY_SMTP_SECURITY", "starttls", ("starttls", "ssl", "none")),
            notify_smtp_user=_str("NOTIFY_SMTP_USER"),
            notify_smtp_password=_str("NOTIFY_SMTP_PASSWORD"),
            notify_email_from=_str("NOTIFY_EMAIL_FROM"),
            notify_email_to=_str("NOTIFY_EMAIL_TO"),
            data_dir=_str("DATA_DIR", "/data"),
            history_days=max(1, _int("HISTORY_DAYS", 7)),
            sample_interval=max(2.0, _float("SAMPLE_INTERVAL", 10.0)),
            coord_decimals=min(6, max(0, _int("COORD_DECIMALS", 2))),
            hide_position=_bool("HIDE_POSITION", False),
            map_tile_url=_str("MAP_TILE_URL", cls.map_tile_url),
            map_tile_url_dark=_str("MAP_TILE_URL_DARK", ""),
            map_attribution=_str("MAP_ATTRIBUTION", cls.map_attribution),
            debug=_bool("DEBUG", False),
        )
