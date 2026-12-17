"""Two demo daemons with real Reticulum: B connects to A over TCP, LXMF message A -> B via the web API.
Needs RNS + LXMF (Debian: vendored in the package; here via PYTHONPATH). Skipped otherwise."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from tests.test_web import Client

try:
    import RNS  # noqa: F401
    import LXMF  # noqa: F401
    HAVE_RNS = True
except ImportError:
    HAVE_RNS = False

ROOT = os.path.join(os.path.dirname(__file__), "..")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(HAVE_RNS, "Reticulum nicht installiert")
class MeshTest(unittest.TestCase):
    def node(self, name, rns_port, connect=""):
        d = os.path.join(self.tmp.name, name)
        os.makedirs(d)
        web = free_port()
        json.dump({"rnsEnabled": True, "rnsAutoInterface": False, "rnsTcpPort": rns_port, "rnsConnect": connect,
                   "rnsDisplayName": name, "rnsPropagation": False, "adminPassword": "admin12345", "apEnabled": False,
                   "shareDir": f"{d}/share"}, open(f"{d}/settings.json", "w"))
        env = dict(os.environ, POCKETAP_RNS_INSTANCE_PORT=str(free_port()), PYTHONPATH=os.pathsep.join(
            [ROOT] + sys.path))
        p = subprocess.Popen([sys.executable, "-m", "pocketapd", "--demo", "--config", f"{d}/settings.json",
                              "--state", f"{d}/state", "--run", f"{d}/run", "--port", str(web), "--webui",
                              os.path.join(ROOT, "..", "webui")], env=env, cwd=ROOT,
                             stdout=open(f"{d}/out.log", "w"), stderr=subprocess.STDOUT)
        self.procs.append(p)
        c = Client(f"http://127.0.0.1:{web}")
        for _ in range(100):
            try:
                if c.call("POST", "/api/login", {"user": "admin", "password": "admin12345"})[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        for _ in range(100):
            st = c.call("GET", "/api/status")[1]
            if st.get("mesh", {}).get("address"):
                return c, st["mesh"]["address"]
            time.sleep(0.1)
        self.fail(open(f"{d}/out.log").read())

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.terminate()
            p.wait(10)
        self.tmp.cleanup()

    def test_lxmf_between_two_nodes(self):
        port_a = free_port()
        a, addr_a = self.node("Alpha", port_a)
        b, addr_b = self.node("Beta", free_port(), connect=f"127.0.0.1:{port_a}")
        # B announces itself; A learns name and path
        deadline = time.time() + 60
        while time.time() < deadline:
            b.call("POST", "/api/mesh/announce", {})  # not too often: RNS ingress control holds announce bursts
            for _ in range(10):
                peers = a.call("GET", "/api/mesh/peers")[1]["peers"]
                if any(p["hash"] == addr_b for p in peers):
                    break
                time.sleep(0.5)
            else:
                continue
            break
        else:
            self.fail("Announce von Beta nicht empfangen")
        self.assertEqual([p["name"] for p in peers if p["hash"] == addr_b], ["Beta"])
        code, j = a.call("POST", "/api/mesh/send", {"to": addr_b, "content": "Grüezi vom Alpha"})
        self.assertEqual(code, 200, j)
        deadline = time.time() + 30
        while time.time() < deadline:
            msgs = b.call("GET", f"/api/mesh/messages?peer={addr_a}")[1]["messages"]
            if msgs:
                break
            time.sleep(0.5)
        self.assertEqual([(m["dir"], m["content"]) for m in msgs], [("in", "Grüezi vom Alpha")])
        for _ in range(40):
            out = a.call("GET", f"/api/mesh/messages?peer={addr_b}")[1]["messages"]
            if out[0]["state"] == "delivered":
                break
            time.sleep(0.5)
        self.assertEqual(out[0]["state"], "delivered")
        convs = b.call("GET", "/api/mesh/conversations")[1]["conversations"]
        self.assertEqual(convs[0]["peer"], addr_a)
        self.assertEqual(a.call("POST", "/api/mesh/send", {"to": "zz", "content": "x"})[0], 400)
        # a user on B gets an own LXMF address and own chats
        code, j = b.call("POST", "/api/users", {"name": "anna", "password": "anna-pass1"})
        self.assertEqual(code, 200, j)
        u = Client(b.base)
        self.assertEqual(u.call("POST", "/api/login", {"user": "anna", "password": "anna-pass1"})[0], 200)
        for _ in range(50):
            st = u.call("GET", "/api/mesh/status")
            if st[0] == 200:
                break
            time.sleep(0.2)
        addr_u = st[1]["address"]
        self.assertNotIn(addr_u, (addr_a, addr_b))
        self.assertEqual(u.call("GET", "/api/mesh/conversations")[1]["conversations"], [])
        deadline = time.time() + 60
        while time.time() < deadline:
            if any(p["hash"] == addr_u for p in a.call("GET", "/api/mesh/peers")[1]["peers"]):
                break
            time.sleep(0.5)
            if int(deadline - time.time()) % 10 == 0:
                u.call("POST", "/api/mesh/announce", {})
        self.assertEqual(a.call("POST", "/api/mesh/send", {"to": addr_u, "content": "Hallo Anna"})[0], 200)
        deadline = time.time() + 30
        while time.time() < deadline:
            msgs = u.call("GET", f"/api/mesh/messages?peer={addr_a}")[1]["messages"]
            if msgs:
                break
            time.sleep(0.5)
        self.assertEqual([m["content"] for m in msgs], ["Hallo Anna"])
        # not in the admin's (node) chat of B
        self.assertEqual([m["content"] for m in b.call("GET", f"/api/mesh/messages?peer={addr_a}")[1]["messages"]],
                         ["Grüezi vom Alpha"])


if __name__ == "__main__":
    unittest.main()
