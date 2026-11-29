import dataclasses
import http.client
import json
import tempfile
import threading
import unittest

from app import auth
from app.config import Config
from app.server import make_server


class Passwords(unittest.TestCase):
    def test_hash_roundtrip_and_format(self):
        h = auth.hash_password("correct horse")
        self.assertNotIn("$", h)
        self.assertTrue(auth.verify_password("correct horse", h))
        self.assertFalse(auth.verify_password("wrong", h))
        self.assertNotEqual(h, auth.hash_password("correct horse"))  # salted

    def test_bad_hash_never_verifies(self):
        for bad in ("", "x", "scrypt:1:1:1:aa:bb", "scrypt:99999999999:8:1:aa:bb", "md5:1:2:3:4:5"):
            self.assertFalse(auth.verify_password("x", bad))

    def test_account_needs_a_password(self):
        with self.assertRaises(ValueError):
            auth.PasswordCheck("admin")
        with self.assertRaises(ValueError):
            auth.PasswordCheck("admin", password_hash="plain")

    def test_check_plain_and_hashed(self):
        for chk in (auth.PasswordCheck("a", "pw12345678"), auth.PasswordCheck("a", password_hash=auth.hash_password("pw12345678"))):
            self.assertTrue(chk.check("a", "pw12345678"))
            self.assertFalse(chk.check("a", "nope"))
            self.assertFalse(chk.check("b", "pw12345678"))


class SessionCookies(unittest.TestCase):
    def setUp(self):
        self.s = auth.Sessions(b"k" * 32, 1, "fp1")

    def test_roundtrip(self):
        self.assertEqual(self.s.verify(self.s.issue("admin", 1000), 1010), "admin")

    def test_expires(self):
        self.assertIsNone(self.s.verify(self.s.issue("admin", 1000), 1000 + 3600))

    def test_tampered(self):
        c = self.s.issue("admin", 1000)
        body, sig = c.split(".")
        self.assertIsNone(self.s.verify(body + "." + sig[::-1], 1010))
        self.assertIsNone(self.s.verify(auth._b64(b'{"u":"root","iat":1,"exp":9999999999,"f":"fp1"}') + "." + sig, 1010))
        for junk in ("", "a", "a.b", "..", "\x00.\x00"):
            self.assertIsNone(self.s.verify(junk, 1010))

    def test_other_key_or_password_change(self):
        c = self.s.issue("admin", 1000)
        self.assertIsNone(auth.Sessions(b"z" * 32, 1, "fp1").verify(c, 1010))
        self.assertIsNone(auth.Sessions(b"k" * 32, 1, "fp2").verify(c, 1010))


class Limits(unittest.TestCase):
    def test_lockout_grows_and_resets(self):
        t = [0.0]
        lim = auth.LoginLimiter(clock=lambda: t[0])
        for _ in range(5):
            self.assertEqual(lim.wait("ip"), 0)
            lim.fail("ip")
        self.assertEqual(lim.wait("ip"), 30)
        t[0] += 31
        self.assertEqual(lim.wait("ip"), 0)
        lim.fail("ip")
        self.assertEqual(lim.wait("ip"), 60)
        lim.reset("ip")
        self.assertEqual(lim.wait("ip"), 0)

    def test_throttle(self):
        t = [0.0]
        th = auth.Throttle(limit=3, per=10, clock=lambda: t[0])
        self.assertEqual([th.allow("a") for _ in range(4)], [True, True, True, False])
        self.assertTrue(th.allow("b"))
        t[0] = 11
        self.assertTrue(th.allow("a"))

    def test_safe_next(self):
        self.assertEqual(auth.safe_next("/history?x=1"), "/history?x=1")
        for bad in ("//evil.com", "https://evil.com", "/\\evil.com", "evil", "", None, "/login", "/logout", "/a\nb"):
            self.assertEqual(auth.safe_next(bad), "/")


class StubMonitor:
    def public_view(self):
        return {"server_name": "t", "sky": {"lat": 51.0, "lon": 0.0, "sats": []}}

    def time_info_public(self):
        return {"ntp_ms": 1.0, "rtt_ms": None}

    def status(self):
        return {"secret": "status"}

    def time_info(self):
        return {"ntp_ms": 1.0}


class HttpFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cfg = dataclasses.replace(Config(), auth_user="admin", auth_password="pw12345678", data_dir=cls.dir,
                                  listen_host="127.0.0.1", listen_port=0, server_name="Test <b>box</b>")
        cls.srv = make_server(StubMonitor(), cfg)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = dict(headers or {})
        if body is not None:
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), data

    def login(self, pw="pw12345678", extra=None):
        return self.req("POST", "/login", f"username=admin&password={pw}&next=/", extra)

    def test_private_pages_need_login(self):
        st, h, _ = self.req("GET", "/")
        self.assertEqual((st, h["location"]), (302, "/login?next=/"))
        self.assertEqual(self.req("GET", "/api/status")[0], 401)
        self.assertEqual(self.req("GET", "/api/raw")[0], 401)
        self.assertEqual(self.req("GET", "/static/app.js")[0], 302)
        self.assertEqual(self.req("GET", "/healthz")[0], 200)

    def test_login_page_is_escaped_and_public_assets_open(self):
        st, _, body = self.req("GET", "/login")
        self.assertEqual(st, 200)
        self.assertNotIn(b"<b>box</b>", body)
        for p in ("/login-assets/login.css", "/login-assets/login.js", "/login-assets/land.json", "/api/public", "/api/public/time"):
            self.assertEqual(self.req("GET", p)[0], 200, p)
        self.assertEqual(self.req("GET", "/login-assets/../app.js")[0], 302)

    def test_public_view_has_no_private_fields(self):
        _, _, body = self.req("GET", "/api/public")
        self.assertNotIn(b"secret", body)

    def test_wrong_then_right_password(self):
        self.assertEqual(self.login("nope")[0], 401)
        st, h, _ = self.login()
        self.assertEqual((st, h["location"]), (303, "/"))
        cookie = h["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        jar = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(json.loads(self.req("GET", "/api/status", headers=jar)[2]), {"secret": "status"})
        st, h, _ = self.req("POST", "/logout", "", jar)
        self.assertEqual(st, 303)
        self.assertIn("Max-Age=0", h["set-cookie"])

    def test_cross_site_login_refused(self):
        self.assertEqual(self.login(extra={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.login(extra={"Sec-Fetch-Site": "cross-site"})[0], 403)
        # a browser that says same-origin is believed even if a proxy rewrote Host
        self.assertEqual(self.login(extra={"Sec-Fetch-Site": "same-origin", "Origin": "https://dash.example.com"})[0], 303)

    def test_open_redirect_blocked(self):
        st, h, _ = self.req("POST", "/login", "username=admin&password=pw12345678&next=//evil.com")
        self.assertEqual(h["location"], "/")

    def test_lockout_after_failures(self):
        a = auth.Auth(dataclasses.replace(Config(), auth_user="u", auth_password="pw12345678", data_dir=self.dir))
        for _ in range(5):
            self.assertEqual(a.attempt("9.9.9.9", "u", "bad"), (None, 0))
        cookie, wait = a.attempt("9.9.9.9", "u", "pw12345678")
        self.assertIsNone(cookie)
        self.assertGreater(wait, 0)


class Misconfigured(unittest.TestCase):
    def test_user_without_password_stops_the_server(self):
        with self.assertRaises(ValueError):
            auth.Auth(dataclasses.replace(Config(), auth_user="admin", data_dir=tempfile.mkdtemp()))

    def test_password_without_user_does_not_run_open(self):
        with self.assertRaises(ValueError):
            auth.Auth(dataclasses.replace(Config(), auth_password="x", data_dir=tempfile.mkdtemp()))


class PublicPrivacy(unittest.TestCase):
    def test_location_is_rounded_and_satellites_use_it(self):
        from app.monitor import Monitor
        cfg = dataclasses.replace(Config(), data_dir=tempfile.mkdtemp(), login_preview="full")
        m = Monitor.__new__(Monitor)
        import threading as th
        m._lock = th.Lock(); m.cfg = cfg
        gps = {"connected": True, "lat": 51.4812345, "lon": -0.0014321, "sats_used": 1, "sats_seen": 1,
               "satellites": [{"id": "G1", "gnss": "GPS", "used": True, "snr": 40, "az": 90.0, "el": 45.0, "alt_km": 20200.0}]}
        m.status = lambda: {"accuracy": None, "gps": gps, "banner": {"level": "ok", "title": "x"}}
        out = m.public_view()
        self.assertEqual((out["sky"]["lat"], out["sky"]["lon"]), (51.0, 0.0))
        self.assertNotIn("51.48", json.dumps(out))
        cfg2 = dataclasses.replace(cfg, hide_position=True)
        m2 = Monitor.__new__(Monitor); m2._lock = th.Lock(); m2.cfg = cfg2; m2.status = m.status
        self.assertIsNone(m2.public_view()["sky"])


if __name__ == "__main__":
    unittest.main()
