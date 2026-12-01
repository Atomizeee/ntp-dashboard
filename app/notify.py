"""Alerts: tell someone when the server stops being healthy, and when it recovers.

Channels (any mix): ntfy (phone push through the ntfy app), a JSON webhook (Slack-style tools, Home
Assistant, n8n ...) and email. All use the Python standard library only.

The decision logic (`Alerts`) is separate from the sending (`Sender`), so it can be tested with a fake
clock. A problem must last NOTIFY_DELAY_S before anyone is told, so a short wobble does not wake you.
"""
from __future__ import annotations

import json
import logging
import queue
import smtplib
import ssl
import threading
import time
import urllib.request
from email.message import EmailMessage
from typing import Callable, List, Optional

log = logging.getLogger("notify")

RANK = {"ok": 0, "warn": 1, "bad": 2}
RECOVERY_HOLD_S = 30.0     # healthy this long before "recovered" is sent
STARTUP_GRACE_S = 45.0     # nothing is sent while the first readings arrive


class Alerts:
    """Turns a stream of (level, title, details) readings into at most a few messages."""

    def __init__(self, send: Callable[[dict], None], min_level: str = "warn", delay_s: float = 120.0,
                 repeat_s: float = 0.0, recovery: bool = True, clock=time.monotonic):
        self.send, self.min_rank = send, RANK.get(min_level, 1)
        self.delay_s, self.repeat_s, self.recovery, self._clock = delay_s, repeat_s, recovery, clock
        self._t0 = clock()
        self._bad_since: Optional[float] = None   # when the current problem began
        self._ok_since: Optional[float] = None
        self._notified_rank = 0                    # highest level already announced for this problem
        self._last_sent = 0.0
        self._problem_title = ""

    def observe(self, level: str, title: str, details: List[str]) -> None:
        now = self._clock()
        if now - self._t0 < STARTUP_GRACE_S or level not in RANK:
            return                                 # "unknown" (still connecting) says nothing
        rank = RANK[level]
        if rank >= self.min_rank:
            self._ok_since = None
            if self._bad_since is None:
                self._bad_since = now
            held = now - self._bad_since
            escalated = rank > self._notified_rank > 0
            due_again = self.repeat_s > 0 and self._notified_rank and now - self._last_sent >= self.repeat_s
            if (not self._notified_rank and held >= self.delay_s) or escalated or due_again:
                self._notified_rank = max(rank, self._notified_rank)
                self._last_sent = now
                self._problem_title = title
                self.send({"kind": "problem", "level": level, "title": title, "details": details,
                           "since_s": held})
        else:
            if self._ok_since is None:
                self._ok_since = now
            if self._notified_rank and now - self._ok_since >= RECOVERY_HOLD_S:
                if self.recovery:
                    self.send({"kind": "recovered", "level": "ok", "title": title, "details": details,
                               "since_s": now - (self._bad_since or now)})
                self._bad_since, self._notified_rank = None, 0
            elif not self._notified_rank:
                self._bad_since = None             # a problem that cleared before the delay: never announced


# ---------------------------------------------------------------- sending

class Sender:
    """Delivers a message on every configured channel from one background thread, so a slow mail
    server cannot hold up the monitoring loop."""

    def __init__(self, cfg):
        self.cfg, self.name = cfg, cfg.server_name
        self._q: "queue.Queue[dict]" = queue.Queue(maxsize=50)
        self.last: Optional[dict] = None
        self._started = False

    @property
    def channels(self) -> List[str]:
        c = self.cfg
        out = []
        if c.notify_ntfy_url:
            out.append("ntfy")
        if c.notify_webhook_url:
            out.append("webhook")
        if c.notify_smtp_host and c.notify_email_to:
            out.append("email")
        return out

    def start(self) -> None:
        if self.channels and not self._started:
            self._started = True
            threading.Thread(target=self._run, name="notify", daemon=True).start()

    def __call__(self, msg: dict) -> None:
        try:
            self._q.put_nowait(msg)
        except queue.Full:
            log.warning("alert queue is full, dropping a message")

    def _run(self) -> None:
        while True:
            self.deliver(self._q.get())

    def deliver(self, msg: dict) -> dict:
        """Send now on all channels. Returns {channel: 'ok' | error text}."""
        results = {}
        for ch, fn in (("ntfy", self._ntfy), ("webhook", self._webhook), ("email", self._email)):
            if ch not in self.channels:
                continue
            try:
                fn(msg)
                results[ch] = "ok"
            except Exception as e:  # one broken channel must not stop the others
                results[ch] = f"{e.__class__.__name__}: {e}"[:200]
                log.warning("alert via %s failed: %s", ch, results[ch])
        self.last = {"ts": time.time(), "title": msg["title"], "kind": msg["kind"], "results": results}
        return results

    # -- text
    def _subject(self, msg: dict) -> str:
        mark = {"recovered": "Recovered", "test": "Test"}.get(msg["kind"], "Problem" if msg["level"] == "warn" else "Alert")
        return f"{self.name}: {mark}: {msg['title']}" if msg["kind"] != "test" else f"{self.name}: test message"

    def _body(self, msg: dict) -> str:
        lines = [msg["title"]] + [d for d in msg["details"] if d]
        if msg["kind"] == "problem" and msg.get("since_s", 0) >= 60:
            lines.append(f"Lasting about {int(msg['since_s'] // 60)} min.")
        if self.cfg.notify_link:
            lines.append(self.cfg.notify_link)
        return "\n".join(lines)

    # -- channels
    def _post(self, url, data: bytes, headers: dict) -> None:
        req = urllib.request.Request(url, data=data, headers=dict({"User-Agent": "ntp-dashboard"}, **headers), method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read(1024)

    def _ntfy(self, msg: dict) -> None:
        prio = {"bad": "high", "warn": "default"}.get(msg["level"], "low")
        tags = {"recovered": "white_check_mark", "test": "bell"}.get(msg["kind"], "rotating_light" if msg["level"] == "bad" else "warning")
        h = {"Title": self._subject(msg).encode("utf-8").decode("latin-1", "replace"), "Priority": prio, "Tags": tags}
        if self.cfg.notify_link:
            h["Click"] = self.cfg.notify_link
        if self.cfg.notify_ntfy_token:
            h["Authorization"] = "Bearer " + self.cfg.notify_ntfy_token
        self._post(self.cfg.notify_ntfy_url, self._body(msg).encode(), h)

    def _webhook(self, msg: dict) -> None:
        body = {"server": self.name, "event": msg["kind"], "level": msg["level"], "title": msg["title"],
                "details": msg["details"], "text": self._subject(msg) + "\n" + self._body(msg), "time": int(time.time())}
        self._post(self.cfg.notify_webhook_url, json.dumps(body).encode(), {"Content-Type": "application/json"})

    def _email(self, msg: dict) -> None:
        c = self.cfg
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = self._subject(msg), c.notify_email_from or c.notify_smtp_user or "ntp-dashboard@localhost", c.notify_email_to
        m.set_content(self._body(msg))
        ctx = ssl.create_default_context()
        if c.notify_smtp_security == "ssl":
            s = smtplib.SMTP_SSL(c.notify_smtp_host, c.notify_smtp_port, timeout=15, context=ctx)
        else:
            s = smtplib.SMTP(c.notify_smtp_host, c.notify_smtp_port, timeout=15)
            if c.notify_smtp_security == "starttls":
                s.starttls(context=ctx)
        with s:
            if c.notify_smtp_user:
                s.login(c.notify_smtp_user, c.notify_smtp_password)
            s.send_message(m)


def make_alerts(cfg) -> "tuple[Sender, Alerts]":
    sender = Sender(cfg)
    return sender, Alerts(sender, cfg.notify_min_level, cfg.notify_delay_s, cfg.notify_repeat_s, cfg.notify_recovery)
