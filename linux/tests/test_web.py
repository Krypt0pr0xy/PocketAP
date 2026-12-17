import http.cookiejar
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
        self.assertEqual(a.call("POST", "/api/users", {"name": "anna", "password": "kurz"})[0], 400)
        self.assertEqual(a.call("POST", "/api/users", {"name": "admin", "password": "langgenug1"})[0], 400)
        code, j = a.call("POST", "/api/users", {"name": "anna", "password": "anna-pass1", "display": "Anna"})
        self.assertEqual(code, 200, j)
        self.assertEqual([(u["name"], u["display"]) for u in j["users"]], [("anna", "Anna")])
        self.assertNotIn("anna-pass1", json.dumps(a.call("GET", "/api/settings")[1]))
        u = Client(self.base)
        self.assertEqual(u.call("POST", "/api/login", {"user": "anna", "password": "anna-pass1"})[1]["role"], "user")
        self.assertEqual(u.call("GET", "/api/me")[1]["user"], "anna")
        self.assertEqual(u.call("GET", "/api/files")[0], 200)
        self.assertEqual(u.call("GET", "/api/status")[0], 401)
        self.assertEqual(u.call("GET", "/api/users")[0], 401)
        self.assertEqual(u.call("GET", "/api/mesh/conversations")[0], 409)  # Reticulum off
        # own password; old sessions end
        self.assertEqual(u.call("POST", "/api/me/password", {"old": "falsch", "password": "neues-pass2"})[0], 403)
        self.assertEqual(u.call("POST", "/api/me/password", {"old": "anna-pass1", "password": "neues-pass2"})[0], 200)
        self.assertEqual(u.call("GET", "/api/files")[0], 401)
        self.assertEqual(u.call("POST", "/api/login", {"user": "anna", "password": "neues-pass2"})[0], 200)
        # deleted user is logged out at once
        self.assertEqual(a.call("DELETE", "/api/users?name=anna")[1]["users"], [])
        self.assertEqual(u.call("GET", "/api/files")[0], 401)
        self.assertEqual(u.call("POST", "/api/login", {"user": "anna", "password": "neues-pass2"})[0], 401)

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


if __name__ == "__main__":
    unittest.main()
