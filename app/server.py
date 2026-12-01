"""Tiny HTTP server: static page + JSON API."""
from __future__ import annotations

import html
import json
import logging
import math
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from . import __version__, agent, ntpq
from .auth import Auth, safe_next
from .chrony import ChronyError, run_chronyc
from .monitor import METRICS

log = logging.getLogger("http")
STATIC = os.path.realpath(os.path.join(os.path.dirname(__file__), "static"))
LOGIN_PAGE = os.path.join(os.path.dirname(__file__), "login.html")
MAX_FORM = 4096
# Files that make the dashboard installable. They hold nothing private, and the browser fetches the
# manifest and service worker without the login cookie, so they must be open.
PWA_FILES = {"/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
             "/offline.html": ("offline.html", "text/html; charset=utf-8")}
for _icon in ("icon-192.png", "icon-512.png", "maskable-512.png", "apple-touch-icon.png"):
    PWA_FILES["/icons/" + _icon] = ("icons/" + _icon, "image/png")
# The only files anyone may fetch before signing in (the sign-in page itself).
PUBLIC_ASSETS = {"/login-assets/login.css": "login.css", "/login-assets/login.js": "login.js",
                 "/login-assets/land.json": "land.json", "/login-assets/favicon.svg": "favicon.svg"}

CSP = ("default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline' https://unpkg.com; "
       "script-src 'self' https://unpkg.com; connect-src 'self'; frame-ancestors 'none'")


def sanitize(o):
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, dict):
        return {k: sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [sanitize(v) for v in o]
    return o


def make_handler(monitor, cfg):
    auth = Auth(cfg)  # raises ValueError for an incomplete login setting: better to stop than to run open

    class Handler(BaseHTTPRequestHandler):
        server_version = "ntp-dashboard"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            if cfg.debug:
                log.debug("%s " + fmt, self.address_string(), *args)

        def _send(self, code, body: bytes, ctype, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            # Tile servers such as OpenStreetMap refuse requests that carry no Referer.
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.send_header("Content-Security-Policy", CSP)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, code=200):
            body = json.dumps(sanitize(obj), separators=(",", ":")).encode()
            self._send(code, body, "application/json", {"Cache-Control": "no-store"})

        # ---- sign-in helpers
        def _ip(self) -> str:
            if cfg.trust_proxy:  # the right-most entry is the one our own proxy saw
                fwd = [p.strip() for p in self.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
                if fwd:
                    return fwd[-1][:64]
            return self.client_address[0]

        def _secure_cookie(self) -> bool:
            if cfg.auth_cookie_secure != "auto":
                return cfg.auth_cookie_secure == "true"
            return cfg.trust_proxy and self.headers.get("X-Forwarded-Proto", "").lower() == "https"

        def _redirect(self, where, code=302, cookie=None):
            extra = {"Location": where, "Cache-Control": "no-store"}
            if cookie:
                extra["Set-Cookie"] = cookie
            self._send(code, b"", "text/plain", extra)

        def _login_page(self, nxt, error="", code=200, extra=None):
            with open(LOGIN_PAGE, encoding="utf-8") as f:
                page = f.read()
            err = f'<div class="err" role="alert">{html.escape(error)}</div>' if error else ""
            page = (page.replace("{{preview}}", cfg.login_preview).replace("{{version}}", __version__)
                    .replace("{{name}}", html.escape(cfg.server_name)).replace("{{next}}", html.escape(nxt, quote=True))
                    .replace("{{error}}", err))
            self._send(code, page.encode(), "text/html; charset=utf-8", dict({"Cache-Control": "no-store"}, **(extra or {})))

        def _same_origin(self) -> bool:
            """A sign-in or sign-out must come from this site's own page, not from another website."""
            fetch_site = self.headers.get("Sec-Fetch-Site")
            if fetch_site is not None:
                # The browser states it itself, and it stays correct behind a proxy that rewrites Host.
                return fetch_site in ("same-origin", "none")
            origin = self.headers.get("Origin")
            if not origin:
                return True  # command line tools send none; browsers always send it on a POST
            allowed = {self.headers.get("Host", "")}
            if cfg.trust_proxy:
                allowed.add(self.headers.get("X-Forwarded-Host", ""))
            ok = urlparse(origin).netloc in allowed
            if not ok:
                log.warning("sign-in refused: Origin %r does not match Host %r (behind a proxy? set TRUST_PROXY=true "
                            "and pass X-Forwarded-Host)", origin, self.headers.get("Host"))
            return ok

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_FORM:
                self.close_connection = True
                return self._send(413, b"too large\n", "text/plain", {"Connection": "close"})
            body = self.rfile.read(n) if n else b""
            if path == "/api/notify/test":
                if auth.identify(self.headers) is None:
                    return self._json({"error": "login required"}, 401)
                if not self._same_origin():
                    return self._send(403, b"cross-site request refused\n", "text/plain")
                if not monitor.notifier.channels:
                    return self._json({"error": "no alert channel is set up"}, 400)
                if not auth.test_throttle.allow(self._ip()):
                    return self._json({"error": "slow down"}, 429)
                return self._json(monitor.notifier.deliver({"kind": "test", "level": "ok", "title": "This is a test alert",
                                                            "details": [], "since_s": 0}))
            if auth.mode != "login" or path not in ("/login", "/logout"):
                return self._send(404, b"not found\n", "text/plain")
            if not self._same_origin():
                return self._send(403, b"cross-site request refused\n", "text/plain")
            if path == "/logout":
                return self._redirect("/login", 303, auth.clear_cookie_header(self._secure_cookie()))
            form = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
            nxt = safe_next((form.get("next") or ["/"])[0])
            cookie, wait = auth.attempt(self._ip(), (form.get("username") or [""])[0][:200], (form.get("password") or [""])[0])
            if cookie:
                return self._redirect(nxt, 303, auth.cookie_header(cookie, self._secure_cookie()))
            if wait:
                return self._login_page(nxt, f"Too many attempts. Try again in {wait} s.", 429, {"Retry-After": str(wait)})
            self._login_page(nxt, "Wrong user name or password.", 401)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            url = urlparse(self.path)
            path = url.path
            if path == "/healthz":
                return self._send(200, b"ok\n", "text/plain")
            if path in PWA_FILES:
                rel, ctype = PWA_FILES[path]
                with open(os.path.join(STATIC, "pwa", rel), "rb") as f:
                    return self._send(200, f.read(), ctype, {"Cache-Control": "no-cache"})
            if path == "/manifest.webmanifest":
                icons = [{"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                         {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                         {"src": "/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]
                return self._send(200, json.dumps({"name": cfg.server_name, "short_name": cfg.server_name[:12] or "NTP",
                                                   "description": "Time server status", "id": "/", "start_url": "/", "scope": "/",
                                                   "display": "standalone", "background_color": "#0f1218",
                                                   "theme_color": "#12161d", "icons": icons}).encode(),
                                  "application/manifest+json", {"Cache-Control": "no-cache"})
            if auth.mode == "login" and path in PUBLIC_ASSETS:
                return self._public_asset(path)
            if auth.mode == "login" and path in ("/api/public", "/api/public/time"):
                if cfg.login_preview == "off" or not auth.throttle.allow(self._ip()):
                    return self._json({"error": "unavailable"}, 404 if cfg.login_preview == "off" else 429)
                return self._json(monitor.time_info_public() if path.endswith("time") else monitor.public_view())
            if auth.mode == "login" and path == "/login":
                nxt = safe_next((parse_qs(url.query).get("next") or ["/"])[0])
                if auth.identify(self.headers) is not None:
                    return self._redirect(nxt)
                return self._login_page(nxt)
            user = auth.identify(self.headers)
            if user is None:
                if auth.mode == "basic":
                    return self._send(401, b"authentication required\n", "text/plain",
                                      {"WWW-Authenticate": 'Basic realm="NTP dashboard"'})
                if path.startswith("/api/"):
                    return self._json({"error": "login required"}, 401)
                return self._redirect("/login?next=" + quote(self.path, safe="/"))
            try:
                if path == "/api/status":
                    return self._json(monitor.status())
                if path == "/api/time":
                    return self._json(monitor.time_info())
                if path == "/api/config":
                    return self._json({"server_name": cfg.server_name, "tile_url": cfg.map_tile_url, "tile_url_dark": cfg.map_tile_url_dark,
                                       "attribution": cfg.map_attribution, "hide_position": cfg.hide_position,
                                       "history_days": cfg.history_days, "metrics": list(METRICS),
                                       "ntp_host": cfg.ntp_host, "server_host": cfg.server_host,
                                       "references": list(cfg.reference_servers),
                                       "auth": {"mode": auth.mode, "user": user},
                                       "alerts": {"channels": monitor.notifier.channels, "last": monitor.notifier.last}})
                if path == "/api/history":
                    q = parse_qs(url.query)
                    metrics = [m for m in (q.get("metrics", [""])[0]).split(",") if m]
                    try:
                        seconds = int(q.get("range", ["3600"])[0])
                    except ValueError:
                        seconds = 3600
                    return self._json(monitor.history(metrics, seconds))
                if path == "/api/raw":
                    kind = monitor._kind or ("ntpd" if cfg.server_type == "ntpd" else "chrony")
                    if kind == "ntpd" or cfg.server_type == "probe":
                        text = ntpq.raw_dump(cfg.server_host, cfg.ntp_port)
                    else:
                        out = {}
                        for cmd in ("tracking", "sources", "sourcestats", "serverstats"):
                            try:
                                out[cmd] = run_chronyc(cfg, cmd)
                            except ChronyError as e:
                                out[cmd] = f"ERROR: {e}"
                        text = "\n".join(f"$ chronyc -c {k}\n{v}" for k, v in out.items())
                    if cfg.agent_url and cfg.agent_token:
                        try:
                            raw = agent.fetch_raw(cfg.agent_url, cfg.agent_token)
                            text += "\n" + "\n".join(
                                f"\n$ agent: chronyc -c {k}\n{(raw.get(k) or {}).get('csv') or 'ERROR: ' + str((raw.get(k) or {}).get('error'))}"
                                for k in ("clients", "serverstats"))
                        except agent.AgentError as e:
                            text += f"\n\n$ agent\nERROR: {e}"
                    return self._send(200, text.encode(), "text/plain; charset=utf-8", {"Cache-Control": "no-store"})
                return self._static(path)
            except (BrokenPipeError, ConnectionResetError):
                return  # the browser went away; nothing to answer
            except Exception:
                log.exception("request failed: %s", self.path)
                self._json({"error": "internal error"}, 500)

        def _public_asset(self, path):
            full = os.path.join(STATIC, PUBLIC_ASSETS[path])
            if PUBLIC_ASSETS[path] == "land.json" and cfg.login_preview != "full":
                return self._send(404, b"not found\n", "text/plain")
            with open(full, "rb") as f:
                ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith("javascript"):
                    ctype += "; charset=utf-8"
                self._send(200, f.read(), ctype, {"Cache-Control": "no-cache"})

        def _static(self, path):
            if path in ("/", "/index.html"):
                rel = "index.html"
            elif path.startswith("/static/"):
                rel = path[len("/static/"):]
            else:
                return self._send(404, b"not found\n", "text/plain")
            full = os.path.realpath(os.path.join(STATIC, rel))
            if not full.startswith(STATIC + os.sep) or not os.path.isfile(full):
                return self._send(404, b"not found\n", "text/plain")
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            with open(full, "rb") as f:
                self._send(200, f.read(), ctype, {"Cache-Control": "no-cache"})

    return Handler


def make_server(monitor, cfg) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((cfg.listen_host, cfg.listen_port), make_handler(monitor, cfg))
    srv.daemon_threads = True
    return srv
