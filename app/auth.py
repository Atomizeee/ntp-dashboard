"""Authentication for the dashboard.

Three modes, chosen from the settings:

  none   nothing is asked
  basic  the browser's own password pop-up (BASIC_AUTH_USER / BASIC_AUTH_PASS, kept for older setups)
  login  a login page, a signed session cookie and a sign-out button (AUTH_USER / AUTH_PASSWORD[_HASH])

The pieces are small on purpose, so another way to sign in can be added later (OpenID Connect for
Authentik or Google, a TOTP second step): it only has to decide *who the user is* and then call
`Sessions.issue(user)`. Everything after that, the cookie, expiry and sign-out, stays the same.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from http.cookies import SimpleCookie
from typing import Dict, List, Optional, Tuple

log = logging.getLogger("auth")

COOKIE = "ntpdash_session"
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1   # about 16 MiB and 50 ms per check
MAX_PASSWORD = 1024                             # longer input is refused before hashing it


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    """scrypt hash as 'scrypt:N:r:p:salt:hash'. It has no '$' so it is safe in .env files."""
    salt = os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32,
                       maxmem=2 ** 26)
    return f"scrypt:{SCRYPT_N}:{SCRYPT_R}:{SCRYPT_P}:{_b64(salt)}:{_b64(h)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, expected = stored.strip().split(":")
        n, r, p = int(n), int(r), int(p)
        salt_b, exp_b = _unb64(salt), _unb64(expected)
        if scheme != "scrypt" or not (2 ** 10 <= n <= 2 ** 20) or not (1 <= r <= 32) or not (1 <= p <= 16):
            return False
        got = hashlib.scrypt(password.encode()[:MAX_PASSWORD], salt=salt_b, n=n, r=r, p=p, dklen=len(exp_b),
                             maxmem=128 * n * r * 2 + 2 ** 20)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, exp_b)


class PasswordCheck:
    """Checks a user name and password against the configured account."""

    def __init__(self, user: str, password: str = "", password_hash: str = ""):
        if not user or not (password or password_hash):
            raise ValueError("AUTH_USER needs AUTH_PASSWORD or AUTH_PASSWORD_HASH")
        self.user, self._hash = user, password_hash.strip()
        self._plain = hashlib.sha256(password.encode()).digest() if password and not self._hash else None
        if self._hash and not self._hash.startswith("scrypt:"):
            raise ValueError("AUTH_PASSWORD_HASH is not valid. Create one with: python -m app.passwd")

    @property
    def fingerprint(self) -> str:
        """Changes when the user or the password changes, which ends every old session."""
        material = self.user + "\0" + (self._hash or self._plain.hex())
        return hashlib.sha256(material.encode()).hexdigest()[:12]

    def check(self, user: str, password: str) -> bool:
        # Both parts always run, so the time taken does not reveal whether the user name was right.
        user_ok = hmac.compare_digest(user.encode(), self.user.encode())
        password = password[:MAX_PASSWORD]
        if self._hash:
            pw_ok = verify_password(password, self._hash)
        else:
            pw_ok = hmac.compare_digest(hashlib.sha256(password.encode()).digest(), self._plain)
        return user_ok and pw_ok


# ---------------------------------------------------------------- sessions

class Sessions:
    """Stateless signed cookies: base64(payload).base64(HMAC-SHA256). Nothing is stored on the server."""

    def __init__(self, secret: bytes, hours: float, fingerprint: str):
        self._secret, self.max_age, self._fp = secret, int(hours * 3600), fingerprint

    def _sign(self, body: str) -> str:
        return _b64(hmac.new(self._secret, body.encode(), hashlib.sha256).digest())

    def issue(self, user: str, now: Optional[float] = None) -> str:
        now = time.time() if now is None else now
        body = _b64(json.dumps({"u": user, "iat": int(now), "exp": int(now) + self.max_age, "f": self._fp},
                               separators=(",", ":")).encode())
        return body + "." + self._sign(body)

    def verify(self, value: str, now: Optional[float] = None) -> Optional[str]:
        """The user name if the cookie is genuine, current and issued for the present password."""
        now = time.time() if now is None else now
        try:
            body, sig = value.split(".")
            if not hmac.compare_digest(sig, self._sign(body)):
                return None
            data = json.loads(_unb64(body))
            if data["f"] != self._fp or now >= data["exp"] or data["iat"] > now + 60:
                return None
            return str(data["u"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return None


def load_secret(data_dir: str, configured: str = "") -> bytes:
    """AUTH_SECRET if given, else a random key kept in the data volume, so sessions survive restarts."""
    if configured:
        return hashlib.sha256(configured.encode()).digest()
    path = os.path.join(data_dir, "session.key")
    try:
        with open(path, "rb") as f:
            key = f.read()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_bytes(32)
    try:
        os.makedirs(data_dir, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
    except OSError as e:
        log.warning("cannot save the session key (%s): everyone must sign in again after a restart", e)
    return key


# ---------------------------------------------------------------- brute force protection

class LoginLimiter:
    """Slows down guessing: after `free` failures a key waits 30 s, then 60 s, 120 s, up to `max_wait`."""

    def __init__(self, free: int = 5, max_wait: int = 900, window: int = 900, clock=time.monotonic):
        self.free, self.max_wait, self.window, self._clock = free, max_wait, window, clock
        self._fails: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> List[float]:
        fails = [t for t in self._fails.get(key, []) if now - t < self.window]
        if fails:
            self._fails[key] = fails
        else:
            self._fails.pop(key, None)
        return fails

    def wait(self, key: str) -> int:
        """Seconds the key must still wait; 0 when it may try."""
        with self._lock:
            now = self._clock()
            fails = self._recent(key, now)
            if len(fails) < self.free:
                return 0
            pause = min(self.max_wait, 30 * 2 ** (len(fails) - self.free))
            return max(0, int(fails[-1] + pause - now + 0.999))

    def fail(self, key: str) -> None:
        with self._lock:
            now = self._clock()
            if len(self._fails) > 10000:  # a flood of different addresses must not grow memory forever
                for k in list(self._fails)[:5000]:
                    self._fails.pop(k, None)
            self._recent(key, now)
            self._fails.setdefault(key, []).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


class Throttle:
    """At most `limit` requests per `per` seconds for each key (for the pages anyone can open)."""

    def __init__(self, limit: int = 40, per: float = 10.0, clock=time.monotonic):
        self.limit, self.per, self._clock = limit, per, clock
        self._hits: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self._lock:
            now = self._clock()
            if len(self._hits) > 10000:
                self._hits.clear()
            hits = [t for t in self._hits.get(key, []) if now - t < self.per]
            ok = len(hits) < self.limit
            if ok:
                hits.append(now)
            self._hits[key] = hits
            return ok


# ---------------------------------------------------------------- the part the server talks to

def safe_next(value: Optional[str]) -> str:
    """Where to go after signing in. Only paths on this site: never another host (open redirect)."""
    v = (value or "").strip()
    if not v.startswith("/") or v.startswith("//") or "\\" in v or any(ord(c) < 32 for c in v):
        return "/"
    if v.startswith("/login") or v.startswith("/logout"):
        return "/"
    return v[:512]


class Auth:
    def __init__(self, cfg):
        self.cfg = cfg
        self.mode = cfg.auth_mode
        self.limiter = LoginLimiter()
        self.throttle = Throttle()
        self.test_throttle = Throttle(limit=3, per=60.0)
        self.sessions: Optional[Sessions] = None
        self.check: Optional[PasswordCheck] = None
        self._basic = None
        if self.mode == "login":
            self.check = PasswordCheck(cfg.auth_user, cfg.auth_password, cfg.auth_password_hash)
            self.sessions = Sessions(load_secret(cfg.data_dir, cfg.auth_secret), cfg.auth_session_hours,
                                     self.check.fingerprint)
            if not cfg.auth_password_hash:
                log.warning("AUTH_PASSWORD is stored as plain text in your settings. For a hash, run: python -m app.passwd")
            if cfg.basic_auth_user:
                log.warning("AUTH_USER is set, so BASIC_AUTH_USER is ignored")
        elif self.mode == "basic":
            self._basic = "Basic " + base64.b64encode(
                f"{cfg.basic_auth_user}:{cfg.basic_auth_pass}".encode()).decode()

    @property
    def required(self) -> bool:
        return self.mode != "none"

    def identify(self, headers) -> Optional[str]:
        """The signed-in user name, '' when no sign-in is needed, None when the request is not signed in."""
        if self.mode == "none":
            return ""
        if self.mode == "basic":
            got = headers.get("Authorization", "")
            if hmac.compare_digest(got.encode(), self._basic.encode()):
                return self.cfg.basic_auth_user
            return None
        raw = headers.get("Cookie", "")
        if COOKIE not in raw:
            return None
        try:
            jar = SimpleCookie(raw)
        except Exception:  # a malformed Cookie header from a client we do not control
            return None
        morsel = jar.get(COOKIE)
        return self.sessions.verify(morsel.value) if morsel else None

    def attempt(self, ip: str, user: str, password: str) -> Tuple[Optional[str], int]:
        """Try to sign in. Returns (cookie value, 0) on success, (None, seconds to wait) when locked
        out, and (None, 0) for a wrong user name or password."""
        user_key = "user:" + user.lower()[:64]
        wait = max(self.limiter.wait("ip:" + ip), self._user_wait(user_key))
        if wait:
            return None, wait
        if self.check.check(user, password):
            self.limiter.reset("ip:" + ip)
            return self.sessions.issue(self.check.user), 0
        self.limiter.fail("ip:" + ip)
        self.limiter.fail(user_key)
        log.warning("failed sign-in for %r from %s", user[:40], ip)
        return None, 0

    def _user_wait(self, key: str) -> int:
        # A user name is guarded more loosely than an address, so that someone guessing from far away
        # cannot lock the real owner out of their own dashboard for long.
        with self.limiter._lock:
            n = len(self.limiter._recent(key, self.limiter._clock()))
        return 300 if n >= 30 else 0

    def cookie_header(self, value: str, secure: bool) -> str:
        flags = "Path=/; HttpOnly; SameSite=Lax" + ("; Secure" if secure else "")
        return f"{COOKIE}={value}; Max-Age={self.sessions.max_age}; {flags}"

    def clear_cookie_header(self, secure: bool) -> str:
        return f"{COOKIE}=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax" + ("; Secure" if secure else "")
