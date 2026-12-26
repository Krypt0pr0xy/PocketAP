import http.cookiejar
import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from pocketapd import daemon, web
from pocketapd.runner import SimRunner
from pocketapd.settings import Settings

WEBUI = os.path.join(os.path.dirname(__file__), "..", "..", "webui")


class Client:
    def __init__(self, base):
        self.base = base
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, raw=None, header=True):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if header:
            req.add_header("X-PocketAP", "1")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.op.open(req, timeout=10) as r:
                b = r.read()
                return r.status, (json.loads(b) if r.headers.get_content_type() == "application/json" else b)
        except urllib.error.HTTPError as e:
            b = e.read()
            try:
                return e.code, json.loads(b)
            except ValueError:
                return e.code, b


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        os.makedirs(f"{d}/share/Ferien")
        open(f"{d}/share/notiz.txt", "w").write("hallo")
        open(f"{d}/geheim.txt", "w").write("nicht teilen")
        s = Settings(f"{d}/settings.json")
        s.update({"shareDir": f"{d}/share", "adminPassword": "admin12345", "smbPassword": "foto1234", "rnsEnabled": False})
        r = SimRunner(daemon.demo_answers())
        cls.restarts = []
        cls.d = daemon.Daemon(s, r, f"{d}/run", f"{d}/state", WEBUI, restart=lambda: cls.restarts.append(1))
        cls.srv = web.serve(cls.d, 0, "::1")
        cls.base = f"http://[::1]:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.tmp.cleanup()

    def admin(self):
        c = Client(self.base)
        self.assertEqual(c.call("POST", "/api/login", {"user": "admin", "password": "admin12345"})[1]["role"], "admin")
        return c

    def test_gui_and_info_are_public(self):
        c = Client(self.base)
        code, body = c.call("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"PocketAP", body)
        self.assertEqual(c.call("GET", "/app.js")[0], 200)
        self.assertEqual(c.call("GET", "/../../etc/passwd")[0], 200)  # falls back to index.html, no file access
        self.assertIn(b"<!DOCTYPE html>", c.call("GET", "/../../etc/passwd")[1])
        self.assertEqual(c.call("GET", "/api/info")[1]["platform"], "linux")
        self.assertIsNone(c.call("GET", "/api/me")[1]["role"])

    def test_home_screen_app(self):
        """iPhone/Android home screen: manifest and icons without login, right types; the chat port has its own."""
        import urllib.request
        from PIL import Image

        def get(base, path):
            with urllib.request.urlopen(base + path) as r:
                return r.headers["Content-Type"], r.read()
        html = get(self.base, "/")[1].decode()
        for tag in ('rel="manifest" href="manifest.webmanifest"', 'rel="apple-touch-icon" href="img/apple-touch-icon.png"',
                    'name="apple-mobile-web-app-capable" content="yes"', 'apple-mobile-web-app-status-bar-style', 'name="theme-color"'):
            self.assertIn(tag, html)
        ct, body = get(self.base, "/manifest.webmanifest")
        self.assertTrue(ct.startswith("application/manifest+json"), ct)
        m = json.loads(body)
        self.assertEqual((m["name"], m["display"], m["start_url"]), ("PocketAP", "standalone", "/"))
        for ic in m["icons"]:
            ct, body = get(self.base, "/" + ic["src"])
            self.assertTrue(ct.startswith("image/"), (ic["src"], ct))
            if ic["type"] == "image/png":
                im = Image.open(io.BytesIO(body))
                self.assertEqual(f"{im.width}x{im.height}", ic["sizes"])
        ct, body = get(self.base, "/img/apple-touch-icon.png")
        im = Image.open(io.BytesIO(body))
        self.assertEqual((ct, im.size, im.mode), ("image/png", (180, 180), "RGB"), "iOS: quadratisch, ohne Transparenz")
        chat = web.serve(self.d, 0, "::1", chat=True)
        try:
            cb = f"http://[::1]:{chat.server_port}"
            self.assertIn('href="chat.webmanifest"', get(cb, "/")[1].decode())
            m = json.loads(get(cb, "/chat.webmanifest")[1])
            self.assertEqual(m["name"], "PocketAP Chat")
            for ic in m["icons"]:
                self.assertTrue(get(cb, "/" + ic["src"])[0].startswith("image/"), ic["src"])
            self.assertIn(b"PocketAP Chat", get(cb, "/manifest.webmanifest")[1], "Haupt-Manifest nicht auf dem Chat-Port")
        finally:
            chat.shutdown()
            chat.server_close()

    def test_roles(self):
        c = Client(self.base)
        self.assertEqual(c.call("GET", "/api/status")[0], 401)
        self.assertEqual(c.call("POST", "/api/login", {"user": "admin", "password": "falsch"})[0], 401)
        self.assertEqual(c.call("POST", "/api/login", {"user": "pocket", "password": "foto1234"})[1]["role"], "files")
        self.assertEqual(c.call("GET", "/api/files")[0], 200)
        self.assertEqual(c.call("GET", "/api/status")[0], 401)       # share user is no admin
        self.assertEqual(c.call("GET", "/api/settings")[0], 401)     # passwords stay hidden
        a = self.admin()
        self.assertEqual(a.call("GET", "/api/status")[1]["platform"], "linux")
        self.assertEqual(a.call("GET", "/api/settings")[1]["smbPassword"], "foto1234")

    def test_logout_invalidates_token(self):
        a = self.admin()
        cookie = [c for c in a.op.handlers if isinstance(c, urllib.request.HTTPCookieProcessor)][0].cookiejar
        tok = next(c.value for c in cookie if c.name == "pa")
        self.assertEqual(a.call("POST", "/api/logout", {})[0], 200)
        thief = Client(self.base)
        req = urllib.request.Request(self.base + "/api/status", headers={"Cookie": f"pa={tok}"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            thief.op.open(req, timeout=5)
        self.assertEqual(e.exception.code, 401)

    def test_users(self):
        a = self.admin()
        self.assertEqual(a.call("POST", "/api/users", {"name": "max", "password": "kurz"})[0], 400)
        self.assertEqual(a.call("POST", "/api/users", {"name": "admin", "password": "langgenug1"})[0], 400)
        code, j = a.call("POST", "/api/users", {"name": "max", "password": "max-pass1", "display": "Max Mustermann"})
        self.assertEqual(code, 200, j)
        self.assertEqual([(u["name"], u["display"]) for u in j["users"]], [("max", "Max Mustermann")])
        self.assertNotIn("max-pass1", json.dumps(a.call("GET", "/api/settings")[1]))
        u = Client(self.base)
        self.assertEqual(u.call("POST", "/api/login", {"user": "max", "password": "max-pass1"})[1]["role"], "user")
        self.assertEqual(u.call("GET", "/api/me")[1]["user"], "max")
        self.assertEqual(u.call("GET", "/api/files")[0], 200)
        self.assertEqual(u.call("GET", "/api/status")[0], 401)
        self.assertEqual(u.call("GET", "/api/users")[0], 401)
        self.assertEqual(u.call("GET", "/api/mesh/conversations")[0], 409)  # Reticulum off
        # own password; old sessions end
        self.assertEqual(u.call("POST", "/api/me/password", {"old": "falsch", "password": "neues-pass2"})[0], 403)
        self.assertEqual(u.call("POST", "/api/me/password", {"old": "max-pass1", "password": "neues-pass2"})[0], 200)
        self.assertEqual(u.call("GET", "/api/files")[0], 401)
        self.assertEqual(u.call("POST", "/api/login", {"user": "max", "password": "neues-pass2"})[0], 200)
        # deleted user is logged out at once
        self.assertEqual(a.call("DELETE", "/api/users?name=max")[1]["users"], [])
        self.assertEqual(u.call("GET", "/api/files")[0], 401)
        self.assertEqual(u.call("POST", "/api/login", {"user": "max", "password": "neues-pass2"})[0], 401)

    def test_mutations_need_header(self):
        a = self.admin()
        self.assertEqual(a.call("POST", "/api/stop", {}, header=False)[0], 403)
        self.assertEqual(a.call("POST", "/api/login", {"user": "admin", "password": "admin12345"}, header=False)[0], 403)

    def test_files_roundtrip_and_traversal(self):
        a = self.admin()
        st, j = a.call("GET", "/api/files")
        self.assertEqual([f["name"] for f in j["files"]], ["Ferien", "notiz.txt"])
        self.assertEqual(a.call("PUT", "/api/file?path=Ferien/bild%20eins.jpg", raw=b"x" * 5000)[0], 200)
        st, j = a.call("GET", "/api/files?path=Ferien")
        self.assertEqual((j["path"], j["files"][0]["name"], j["files"][0]["size"]), ("Ferien", "bild eins.jpg", 5000))
        st, b = a.call("GET", "/api/file?path=Ferien/bild%20eins.jpg")
        self.assertEqual(b, b"x" * 5000)
        self.assertEqual(a.call("GET", "/api/file?path=../geheim.txt")[0], 403)
        self.assertEqual(a.call("GET", "/api/files?path=../")[0], 403)
        self.assertEqual(a.call("PUT", "/api/file?path=../boese.txt", raw=b"x")[0], 403)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "boese.txt")))
        self.assertEqual(a.call("POST", "/api/mkdir?path=Neu/Unter")[0], 200)
        self.assertEqual(a.call("DELETE", "/api/file?path=Neu")[0], 200)
        self.assertEqual(a.call("DELETE", "/api/file?path=")[0], 403)
        self.assertEqual(a.call("DELETE", "/api/file?path=Ferien/bild%20eins.jpg")[0], 200)

    def test_read_only_for_share_user(self):
        a = self.admin()
        a.call("POST", "/api/settings", {"readOnly": True})
        try:
            u = Client(self.base)
            u.call("POST", "/api/login", {"user": "pocket", "password": "foto1234"})
            self.assertTrue(u.call("GET", "/api/files")[1]["readOnly"])
            self.assertEqual(u.call("PUT", "/api/file?path=x.txt", raw=b"x")[0], 403)
            self.assertEqual(a.call("PUT", "/api/file?path=admin.txt", raw=b"x")[0], 200)  # admin may
            a.call("DELETE", "/api/file?path=admin.txt")
        finally:
            a.call("POST", "/api/settings", {"readOnly": False})

    def test_no_login_mode(self):
        a = self.admin()
        a.call("POST", "/api/settings", {"webAuth": False})
        try:
            c = Client(self.base)
            self.assertEqual(c.call("GET", "/api/me")[1]["role"], "files")
            self.assertEqual(c.call("GET", "/api/files")[0], 200)
            self.assertEqual(c.call("GET", "/api/status")[0], 401)
        finally:
            a.call("POST", "/api/settings", {"webAuth": True})

    def test_start_stop_settings_and_rns_restart(self):
        a = self.admin()
        a.call("POST", "/api/start", {})
        for _ in range(50):
            if a.call("GET", "/api/status")[1]["state"] == "RUNNING":
                break
            time.sleep(0.05)
        st = a.call("GET", "/api/status")[1]
        self.assertEqual(st["state"], "RUNNING")
        self.assertEqual(st["ap"]["iface"], "wlan0")
        self.assertEqual(len(st["ap"]["clientList"]), 2)
        self.assertEqual({e["name"] for e in st["endpoints"]}, {"wlan0", "usb0"})  # never eth0 (uplink)
        code, j = a.call("POST", "/api/settings", {"ssid": "Ferienhaus", "passphrase": "kurz"})
        self.assertEqual(j["changed"], ["ssid"])
        a.call("POST", "/api/settings", {"rnsDisplayName": "Hütte"})
        time.sleep(1.3)
        self.assertEqual(self.restarts, [1])
        a.call("POST", "/api/stop", {})
        time.sleep(0.5)
        self.assertEqual(a.call("GET", "/api/status")[1]["state"], "STOPPED")
        self.assertEqual(a.call("GET", "/api/mesh/conversations")[0], 409)  # Reticulum off

    def test_logs_and_dns_events(self):
        a = self.admin()
        a.call("POST", "/api/start", {})
        time.sleep(0.3)
        self.d.r.files[f"{self.d.rundir}/dnsmasq.log"] = ("query[A] ads.doubleclick.net from 192.168.49.23\n"
                                                         "config ads.doubleclick.net is 0.0.0.0\n"
                                                         "query[A] www.srf.ch from 192.168.49.23\n")
        self.d.poll()
        j = a.call("GET", "/api/logs")[1]
        self.assertEqual([(c["host"], c["blocked"]) for c in j["conns"]][:2], [("www.srf.ch", False), ("ads.doubleclick.net", True)])
        self.assertEqual(j["traffic"][0]["blocked"], 1)
        a.call("POST", "/api/stop", {})


    def test_speed_and_hardware(self):
        c = Client(self.base)
        for m, p in (("GET", "/api/hardware"), ("GET", "/api/speed/down?mb=1"), ("POST", "/api/speed/internet")):
            self.assertEqual(c.call(m, p, {} if m == "POST" else None)[0], 401, p)   # admin only
        a = self.admin()
        code, body = a.call("GET", "/api/speed/down?mb=3")
        self.assertEqual((code, len(body)), (200, 3 * 1024 * 1024))
        self.assertEqual(a.call("GET", "/api/speed/down?mb=2")[1][:64], body[:64])     # same random block, no gzip
        code, r = a.call("POST", "/api/speed/up", raw=b"x" * 500000)
        self.assertEqual((code, r["bytes"]), (200, 500000))
        self.assertIn("t", a.call("GET", "/api/speed/ping")[1])
        code, hw = a.call("GET", "/api/hardware")
        self.assertEqual(code, 200)
        for k in ("board", "cpu", "temps", "mem", "disk", "net", "wifi", "usbProblems"):
            self.assertIn(k, hw)
        self.assertGreater(hw["mem"]["total"], 0)
        self.assertTrue(a.call("GET", "/api/info")[1]["features"]["speedtest"])
        from pocketapd import hwinfo
        orig = hwinfo.internet_speed
        hwinfo.internet_speed = lambda: {"down": 93.5, "up": 41.2, "ping": 12.0}
        try:
            self.assertEqual(a.call("POST", "/api/speed/internet", {})[1]["down"], 93.5)
            hwinfo.internet_speed = lambda: (_ for _ in ()).throw(OSError("offline"))
            code, r = a.call("POST", "/api/speed/internet", {})
            self.assertEqual(code, 502)
            self.assertIn("Internet nicht erreichbar", r["error"])
        finally:
            hwinfo.internet_speed = orig

    def test_unread_body_does_not_break_next_request(self):
        """POST with a body the handler ignores, then another request on the same connection."""
        import http.client
        a = self.admin()
        jar = next(h.cookiejar for h in a.op.handlers if hasattr(h, "cookiejar"))
        cookie = "; ".join(f"{c.name}={c.value}" for c in jar)
        conn = http.client.HTTPConnection("::1", self.srv.server_port, timeout=10)
        try:
            conn.request("POST", "/api/speed/ping", body=b'{"x": 1}', headers={"X-PocketAP": "1", "Cookie": cookie, "Content-Type": "application/json"})
            r = conn.getresponse(); r.read()
            conn.request("GET", "/api/speed/ping", headers={"Cookie": cookie})
            r2 = conn.getresponse()
            self.assertEqual(r2.status, 200, r2.read()[:200])
        except (ConnectionError, http.client.HTTPException):
            pass   # closed connection is fine; a garbled next request is not
        finally:
            conn.close()

    def test_chat_port(self):
        """Own port for the chat: only login, chat accounts and the mesh API; own cookie; chat accounts stay out of the main GUI."""
        chat = web.serve(self.d, 0, "::1", chat=True)
        try:
            base = f"http://[::1]:{chat.server_port}"
            c = Client(base)
            self.assertIn(b"PocketAP Chat", c.call("GET", "/")[1])
            self.assertIn(b"PocketAP Chat", c.call("GET", "/app.js")[1])          # admin GUI files are not served there
            self.assertEqual(c.call("GET", "/chat.js")[0], 200)
            self.assertEqual(c.call("POST", "/api/login", {"user": "pocket", "password": "foto1234"})[0], 401)  # share user: no chat
            code, j = c.call("POST", "/api/chat/signup", {"name": "erika", "password": "erika-pass1", "display": "Erika Musterfrau"})
            self.assertEqual(code, 200, j)
            me = c.call("GET", "/api/me")[1]
            self.assertEqual((me["role"], me["user"], me["display"], me["chat"]), ("user", "erika", "Erika Musterfrau", True))
            self.assertEqual(c.call("GET", "/api/files")[0], 404)                 # nothing but the chat
            self.assertEqual(c.call("GET", "/api/status")[0], 404)
            self.assertEqual(c.call("GET", "/api/mesh/status")[0], 409)          # Reticulum is off in this test
            self.assertEqual(c.call("POST", "/api/chat/signup", {"name": "erika", "password": "other-pw1"})[0], 409)
            self.assertEqual(c.call("POST", "/api/chat/signup", {"name": "admin", "password": "other-pw1"})[0], 400)
            self.assertEqual(c.call("POST", "/api/chat/signup", {"name": "x y", "password": "other-pw1"})[0], 400)
            self.assertEqual(c.call("POST", "/api/chat/signup", {"name": "moritz", "password": "kurz"})[0], 400)
            # main GUI: chat account refused, no Samba account, the chat cookie is no login there
            m = Client(self.base)
            code, j = m.call("POST", "/api/login", {"user": "erika", "password": "erika-pass1"})
            self.assertEqual(code, 403)
            self.assertIn("nur für den Chat", j["error"])
            self.assertNotIn("erika", [u["name"] for u in self.d.s.file_users()])
            self.assertEqual(Client(self.base).call("POST", "/api/chat/signup", {"name": "max", "password": "max-pass12"})[0], 403)
            a = self.admin()
            users = {u["name"]: u for u in a.call("GET", "/api/users")[1]["users"]}
            self.assertTrue(users["erika"]["chatOnly"])
            # admin may switch sign-up off
            self.d.s.update({"chatSignup": False})
            self.assertEqual(Client(base).call("POST", "/api/chat/signup", {"name": "max", "password": "max-pass12"})[0], 403)
            self.assertFalse(Client(base).call("GET", "/api/me")[1]["signup"])
            self.assertEqual(c.call("POST", "/api/logout", {})[0], 200)
            self.assertIsNone(c.call("GET", "/api/me")[1]["role"])
        finally:
            self.d.s.update({"chatSignup": True})
            for n in ("erika",):
                try:
                    self.d.s.delete_user(n)
                except LookupError:
                    pass
            chat.shutdown()
            chat.server_close()

    def test_chat_signup_only_from_pocket_networks(self):
        h = web.Handler.__new__(web.Handler)
        h.server = self.srv
        from pocketapd import ap
        nets = [ap.Net("wlan0", "192.168.49.1/24", "192.168.49.1", "fd00:1:2:49", "ap")]
        orig = getattr(self.d.ap, "nets", [])
        self.d.ap.nets = nets
        try:
            for ip, ok in (("192.168.49.23", True), ("::ffff:192.168.49.23", True), ("fd00:1:2:49::5", True),
                           ("::1", True), ("10.0.0.20", False), ("2a02:168::1", False)):
                h.client_address = (ip, 1)
                self.assertEqual(h._from_pocket_net(), ok, ip)
        finally:
            self.d.ap.nets = orig


if __name__ == "__main__":
    unittest.main()
