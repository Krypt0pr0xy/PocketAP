"""Update from a file without internet: only packages signed by PocketAP, only as admin."""
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from pocketapd import daemon, debsign, web
from pocketapd.runner import Runner, SimRunner
from pocketapd.settings import Settings

try:
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None


def keypair(d, name):
    k = Ed25519PrivateKey.generate()
    with open(f"{d}/{name}.pem", "wb") as f:
        f.write(k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    return f"{d}/{name}.pem", base64.b64encode(k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).decode()


def package(d, name="pocketap", version="99.1.0", key=None, extra=""):
    r = f"{d}/{name}-{version}{extra}"
    os.makedirs(f"{r}/DEBIAN")
    os.makedirs(f"{r}/usr/share/x")
    with open(f"{r}/usr/share/x/f", "w") as f:
        f.write("inhalt" + extra)
    with open(f"{r}/DEBIAN/control", "w") as f:
        f.write(f"Package: {name}\nVersion: {version}\nArchitecture: all\nMaintainer: x <x@example.org>\nDescription: x\n")
    subprocess.run(["dpkg-deb", "-Zxz", "--root-owner-group", "--build", r, r + ".deb"], check=True, capture_output=True)
    if key:
        debsign.sign(r + ".deb", key)
    with open(r + ".deb", "rb") as f:
        return f.read()


class Real(SimRunner):
    """Simulated system, only dpkg-deb is real."""
    def run(self, args, **kw):
        return Runner().run(args) if args[0] == "dpkg-deb" else super().run(args, **kw)


@unittest.skipUnless(Ed25519PrivateKey and shutil.which("dpkg-deb"), "cryptography oder dpkg-deb fehlt")
class UpdateFileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.d = cls.tmp.name
        cls.key, cls.pub = keypair(d, "echt")
        cls.other, _ = keypair(d, "fremd")
        cls.good = package(d, key=cls.key)
        s = Settings(f"{d}/settings.json")
        s.update({"adminPassword": "admin12345", "smbPassword": "foto1234", "rnsEnabled": False})
        s.set_user("max", "max-pass12", "Max Mustermann")
        cls.r = Real()
        os.makedirs(f"{d}/run")
        cls.dm = daemon.Daemon(s, cls.r, f"{d}/run", f"{d}/state", "")
        cls.dm.update_keys = (cls.pub,)
        cls.srv = web.serve(cls.dm, 0, "::1")
        cls.base = f"http://[::1]:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        self.r.calls.clear()
        if os.path.exists(self.dm._upload_path()):
            os.remove(self.dm._upload_path())

    def call(self, path, body, cookie="", headers=None):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=raw, method="POST", headers=headers or {"X-PocketAP": "1", "Cookie": cookie})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read()), (r.headers["Set-Cookie"] or "").split(";")[0]
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), ""

    def login(self, user="admin", pw="admin12345"):
        return self.call("/api/login", {"user": user, "password": pw})[2]

    def installs(self):
        return [c for c in self.r.calls if "install" in c or "-i" in c and "dpkg" in c]

    # ------------------------------------------------------------ signature
    def bad(self, b, text):
        with self.assertRaises(ValueError) as e:
            debsign.verify(b, (self.pub,))
        self.assertIn(text, str(e.exception))

    def test_signature(self):
        debsign.verify(self.good, (self.pub,))
        debsign.verify(self.good, (debsign.PUBLIC_KEYS[0], self.pub))      # key change: old and new
        self.bad(package(self.d, extra="-ohne"), "nicht signiert")
        self.bad(package(self.d, extra="-fremd", key=self.other), "Signatur falsch")
        with self.assertRaises(ValueError):
            debsign.verify(self.good)                                      # not the real PocketAP key

    def test_every_change_is_noticed(self):
        for pos in range(8, len(self.good), 97):
            b = bytearray(self.good)
            b[pos] ^= 1
            with self.assertRaises(ValueError, msg=f"Byte {pos}"):
                debsign.verify(bytes(b), (self.pub,))
        self.bad(self.good[:-10], "beschädigt")
        self.bad(b"PK" + self.good, "keine .deb")
        self.bad(b"", "keine .deb")

    def test_nothing_can_be_added(self):
        """Foreign files in front of, between or behind the signed parts."""
        m = debsign.members(self.good)
        evil = package(self.d, version="99.2.0", extra="-boese")
        me = debsign.members(evil)
        data = evil[me[2][1]:]
        self.bad(self.good + data, "nicht signiert")
        self.bad(self.good[:m[3][1]] + data + self.good[m[3][1]:], "nicht signiert")
        self.bad(evil + (b"\n" if len(evil) % 2 else b"") + self.good[m[3][1]:], "Signatur falsch")

    def test_dpkg_accepts_the_signed_package(self):
        p = f"{self.d}/s.deb"
        with open(p, "wb") as f:
            f.write(self.good)
        self.assertEqual(subprocess.run(["dpkg-deb", "-f", p, "Version"], capture_output=True, text=True).stdout.strip(), "99.1.0")
        self.assertEqual(subprocess.run(["dpkg-deb", "-x", p, f"{self.d}/x"]).returncode, 0)
        self.assertTrue(os.path.exists(f"{self.d}/x/usr/share/x/f"))
        with self.assertRaises(ValueError):
            debsign.sign(p, self.key)

    # ------------------------------------------------------------ API
    def test_only_admin(self):
        for cookie in ("", self.login("max", "max-pass12"), self.login("pocket", "foto1234")):
            self.assertIn(self.call("/api/update/upload", self.good, cookie)[0], (401, 403))
            self.assertIn(self.call("/api/update/install", {"file": True}, cookie)[0], (401, 403))
        self.assertEqual(self.call("/api/update/upload", self.good, headers={"Cookie": self.login()})[0], 403, "fremde Webseite")
        self.assertFalse(os.path.exists(self.dm._upload_path()))
        self.assertEqual(self.installs(), [])

    def test_upload_and_install(self):
        c = self.login()
        code, j, _ = self.call("/api/update/upload", self.good, c)
        self.assertEqual((code, j["version"], j["older"]), (200, "99.1.0", False))
        self.assertEqual(self.installs(), [], "erst nach der Bestätigung")
        code, j, _ = self.call("/api/update/install", {"file": True}, c)
        self.assertEqual((code, j["state"]), (200, "installing"))
        self.assertEqual(self.installs()[0][-1], self.dm._upload_path())

    def test_bad_files_are_refused_and_deleted(self):
        c = self.login()
        for b in (b"kein paket", package(self.d, extra="-ohne2"), package(self.d, extra="-fremd2", key=self.other),
                  package(self.d, name="anderes", key=self.key)):
            code, j, _ = self.call("/api/update/upload", b, c)
            self.assertEqual(code, 400, j)
            self.assertFalse(os.path.exists(self.dm._upload_path()))
            self.assertEqual(self.call("/api/update/install", {"file": True}, c)[0], 400)
        self.assertEqual(self.installs(), [])
        self.assertEqual(self.call("/api/update/upload", b"", c)[0], 413)

    def test_swapped_file_is_noticed(self):
        c = self.login()
        self.call("/api/update/upload", self.good, c)
        with open(self.dm._upload_path(), "wb") as f:
            f.write(package(self.d, extra="-getauscht"))
        self.assertEqual(self.call("/api/update/install", {"file": True}, c)[0], 400)
        self.assertEqual(self.installs(), [])

    def test_older_version_needs_confirmation(self):
        c = self.login()
        old = package(self.d, version="0.1.0", key=self.key)
        self.assertTrue(self.call("/api/update/upload", old, c)[1]["older"])
        code, j, _ = self.call("/api/update/install", {"file": True}, c)
        self.assertEqual(code, 400)
        self.assertIn("älter", j["error"])
        self.assertEqual(self.call("/api/update/install", {"file": True, "older": True}, c)[0], 200)

    def bundle(self, arch, key=None):
        """iPhone package: a signed shell with Debian packages in it."""
        r = f"{self.d}/iph-{arch}-{bool(key)}"
        os.makedirs(f"{r}/usr/share/pocketap-iphone")
        os.makedirs(f"{r}/DEBIAN")
        with open(f"{r}/usr/share/pocketap-iphone/usbmuxd_1_{arch}.deb", "wb") as f:
            f.write(b"x")
        with open(f"{r}/DEBIAN/control", "w") as f:
            f.write(f"Package: pocketap-iphone\nVersion: 20261226\nArchitecture: {arch}\nMaintainer: x <x@example.org>\nDescription: x\n")
        subprocess.run(["dpkg-deb", "-Zxz", "--root-owner-group", "--build", r, r + ".deb"], check=True, capture_output=True)
        if key:
            debsign.sign(r + ".deb", key)
        with open(r + ".deb", "rb") as f:
            return f.read()

    def test_iphone_package(self):
        c = self.login()
        self.r.answers["dpkg --print-architecture"] = (0, "armhf\n")
        self.assertEqual(self.call("/api/update/upload", self.bundle("armhf"), c)[0], 400, "nicht signiert")
        code, j, _ = self.call("/api/update/upload", self.bundle("arm64", self.key), c)
        self.assertEqual(code, 400)
        self.assertIn("armhf", j["error"])
        good = self.bundle("armhf", key=self.key) if not os.path.exists(f"{self.d}/iph-armhf-True") else None
        code, j, _ = self.call("/api/update/upload", good, c)
        self.assertEqual((code, j["kind"]), (200, "iphone"), j)
        self.assertEqual(self.call("/api/update/install", {"file": True}, c)[0], 200)
        for _ in range(100):
            if self.dm.update.get("state") in ("done", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(self.dm.update, dict(self.dm.update, state="done"))
        inst = self.installs()
        self.assertEqual(len(inst), 1)
        self.assertTrue(inst[0][-1].endswith("usbmuxd_1_armhf.deb"))
        self.assertFalse([x for x in self.r.calls if "systemd-run" in x], "PocketAP startet nicht neu")

    def test_no_private_key_in_the_repository(self):
        root = os.path.join(os.path.dirname(__file__), "..", "..")
        out = subprocess.run(["git", "-C", root, "grep", "-lE", "BEGIN (EC |RSA |OPENSSH )?PRIVATE" + " KEY"], capture_output=True, text=True)
        self.assertEqual(out.stdout, "")
