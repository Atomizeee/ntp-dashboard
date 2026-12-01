import dataclasses
import http.client
import http.server
import json
import tempfile
import threading
import unittest

from app import notify
from app.config import Config
from app.server import make_server


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(**kw):
    clock, sent = Clock(), []
    a = notify.Alerts(sent.append, clock=clock, **kw)
    clock.t += notify.STARTUP_GRACE_S + 1
    return a, clock, sent


def feed(a, clock, level, seconds, step=10, title="t"):
    for _ in range(int(seconds // step)):
        clock.t += step
        a.observe(level, title, ["detail"])


class AlertLogic(unittest.TestCase):
    def test_short_problem_is_never_announced(self):
        a, c, sent = make(delay_s=120)
        feed(a, c, "warn", 60)
        feed(a, c, "ok", 120)
        self.assertEqual(sent, [])

    def test_problem_then_recovery(self):
        a, c, sent = make(delay_s=120)
        feed(a, c, "warn", 200)
        self.assertEqual([m["kind"] for m in sent], ["problem"])
        feed(a, c, "warn", 600)          # still broken: no repeat by default
        self.assertEqual(len(sent), 1)
        feed(a, c, "ok", 60)
        self.assertEqual([m["kind"] for m in sent], ["problem", "recovered"])
        feed(a, c, "ok", 600)
        self.assertEqual(len(sent), 2)

    def test_escalation_is_sent_at_once(self):
        a, c, sent = make(delay_s=60)
        feed(a, c, "warn", 100)
        feed(a, c, "bad", 10)
        self.assertEqual([m["level"] for m in sent], ["warn", "bad"])

    def test_repeat_reminders(self):
        a, c, sent = make(delay_s=60, repeat_s=600)
        feed(a, c, "bad", 1500)
        self.assertEqual(len(sent), 3)   # at 60 s, 660 s, 1260 s

    def test_min_level_bad_ignores_warnings(self):
        a, c, sent = make(delay_s=30, min_level="bad")
        feed(a, c, "warn", 300)
        self.assertEqual(sent, [])
        feed(a, c, "bad", 60)
        self.assertEqual(len(sent), 1)

    def test_flapping_does_not_recover_early(self):
        a, c, sent = make(delay_s=30)
        feed(a, c, "warn", 60)
        feed(a, c, "ok", 10)             # healthy for less than the hold time
        feed(a, c, "warn", 20)
        feed(a, c, "ok", 10)
        self.assertEqual([m["kind"] for m in sent], ["problem"])

    def test_nothing_during_startup_or_unknown(self):
        clock, sent = Clock(), []
        a = notify.Alerts(sent.append, delay_s=0, clock=clock)
        feed(a, clock, "bad", 30)
        self.assertEqual(sent, [])
        clock.t += 100
        feed(a, clock, "unknown", 300)
        self.assertEqual(sent, [])

    def test_recovery_can_be_switched_off(self):
        a, c, sent = make(delay_s=30, recovery=False)
        feed(a, c, "bad", 60)
        feed(a, c, "ok", 60)
        self.assertEqual([m["kind"] for m in sent], ["problem"])


class Receiver(http.server.BaseHTTPRequestHandler):
    got = []

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        Receiver.got.append((self.path, dict(self.headers), self.rfile.read(n)))
        self.send_response(200 if self.path != "/fail" else 500)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


class Channels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rx = http.server.HTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=cls.rx.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.rx.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.rx.shutdown()

    def setUp(self):
        Receiver.got.clear()

    def cfg(self, **kw):
        return dataclasses.replace(Config(), server_name="Rack", notify_link="https://dash.example", **kw)

    MSG = {"kind": "problem", "level": "bad", "title": "Lost GPS", "details": ["GPS fix: none"], "since_s": 180}

    def test_ntfy(self):
        s = notify.Sender(self.cfg(notify_ntfy_url=self.base + "/topic", notify_ntfy_token="tk"))
        self.assertEqual(s.deliver(self.MSG), {"ntfy": "ok"})
        path, h, body = Receiver.got[0]
        self.assertEqual(path, "/topic")
        self.assertEqual(h["Authorization"], "Bearer tk")
        self.assertEqual(h["Priority"], "high")
        self.assertIn(b"GPS fix: none", body)
        self.assertIn(b"https://dash.example", body)

    def test_webhook_json(self):
        s = notify.Sender(self.cfg(notify_webhook_url=self.base + "/hook"))
        s.deliver(self.MSG)
        data = json.loads(Receiver.got[0][2])
        self.assertEqual((data["server"], data["event"], data["level"]), ("Rack", "problem", "bad"))

    def test_one_broken_channel_does_not_stop_the_other(self):
        s = notify.Sender(self.cfg(notify_ntfy_url=self.base + "/fail", notify_webhook_url=self.base + "/hook"))
        r = s.deliver(self.MSG)
        self.assertNotEqual(r["ntfy"], "ok")
        self.assertEqual(r["webhook"], "ok")
        self.assertEqual(s.last["results"], r)

    def test_unreachable_channel_reports_error(self):
        s = notify.Sender(self.cfg(notify_webhook_url="http://127.0.0.1:9/x"))
        self.assertNotEqual(s.deliver(self.MSG)["webhook"], "ok")

    def test_no_channels(self):
        self.assertEqual(notify.Sender(self.cfg()).channels, [])
        self.assertEqual(notify.Sender(self.cfg(notify_smtp_host="h")).channels, [])   # needs a recipient too


class FakeSmtp(threading.Thread):
    """Just enough SMTP (no TLS, no login) to receive one message."""

    def __init__(self):
        super().__init__(daemon=True)
        import socket
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.mail = b""

    def run(self):
        conn, _ = self.sock.accept()
        f = conn.makefile("rwb")
        f.write(b"220 fake\r\n"); f.flush()
        data = False
        while True:
            line = f.readline()
            if not line:
                break
            if data:
                if line == b".\r\n":
                    data = False
                    f.write(b"250 queued\r\n"); f.flush()
                else:
                    self.mail += line
                continue
            cmd = line[:4].upper()
            if cmd == b"DATA":
                data = True
                f.write(b"354 go\r\n")
            elif cmd == b"QUIT":
                f.write(b"221 bye\r\n"); f.flush()
                break
            elif cmd == b"EHLO":
                f.write(b"250 fake\r\n")
            else:
                f.write(b"250 ok\r\n")
            f.flush()
        conn.close()
        self.sock.close()


class Email(unittest.TestCase):
    def test_email_round_trip(self):
        srv = FakeSmtp()
        srv.start()
        cfg = dataclasses.replace(Config(), server_name="Rack", notify_smtp_host="127.0.0.1", notify_smtp_port=srv.port,
                                  notify_smtp_security="none", notify_email_to="me@example.com", notify_email_from="dash@example.com")
        s = notify.Sender(cfg)
        self.assertEqual(s.channels, ["email"])
        self.assertEqual(s.deliver(Channels.MSG), {"email": "ok"})
        srv.join(5)
        self.assertIn(b"Subject: Rack: Alert: Lost GPS", srv.mail)
        self.assertIn(b"To: me@example.com", srv.mail)
        self.assertIn(b"GPS fix: none", srv.mail)


class StubMonitor:
    def __init__(self, sender):
        self.notifier = sender

    def public_view(self):
        return {}

    def time_info_public(self):
        return {}

    def status(self):
        return {}


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rx = http.server.HTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=cls.rx.serve_forever, daemon=True).start()
        d = tempfile.mkdtemp()
        cfg = dataclasses.replace(Config(), auth_user="admin", auth_password="pw12345678", data_dir=d, listen_host="127.0.0.1",
                                  listen_port=0, server_name="Rack", notify_webhook_url=f"http://127.0.0.1:{cls.rx.server_address[1]}/hook")
        cls.srv = make_server(StubMonitor(notify.Sender(cfg)), cfg)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.rx.shutdown()

    def req(self, method, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, headers=headers or {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), data

    def test_install_files_open_without_login(self):
        for p in ("/manifest.webmanifest", "/sw.js", "/offline.html", "/icons/icon-192.png", "/icons/icon-512.png",
                  "/icons/maskable-512.png", "/icons/apple-touch-icon.png"):
            self.assertEqual(self.req("GET", p)[0], 200, p)
        st, h, body = self.req("GET", "/manifest.webmanifest")
        m = json.loads(body)
        self.assertEqual((m["name"], m["display"], m["start_url"]), ("Rack", "standalone", "/"))
        self.assertTrue(any(i["purpose"] == "maskable" for i in m["icons"]))
        self.assertIn("manifest", h["content-type"])
        self.assertEqual(self.req("GET", "/icons/../app.js")[0], 302)  # still the login redirect: no path tricks

    def test_test_alert_needs_login_and_works(self):
        self.assertEqual(self.req("POST", "/api/notify/test")[0], 401)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("POST", "/login", body="username=admin&password=pw12345678", headers={"Content-Type": "application/x-www-form-urlencoded"})
        cookie = c.getresponse().getheader("Set-Cookie").split(";")[0]
        st, _, body = self.req("POST", "/api/notify/test", {"Cookie": cookie})
        self.assertEqual((st, json.loads(body)), (200, {"webhook": "ok"}))
        self.assertEqual(self.req("POST", "/api/notify/test", {"Cookie": cookie, "Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"})[0], 403)


if __name__ == "__main__":
    unittest.main()
