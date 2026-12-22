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

from tests.cdp import Browser, chromium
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
        self.chat[name] = free_port()
        json.dump({"chatPort": self.chat[name], "rnsEnabled": True, "rnsAutoInterface": False, "rnsTcpPort": rns_port, "rnsConnect": connect,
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
        self.chat = {}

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


    def wait(self, fn, what, timeout=60, every=None):
        deadline, n = time.time() + timeout, 0
        while time.time() < deadline:
            r = fn()
            if r:
                return r
            n += 1
            if every and n % 20 == 1:
                every()
            time.sleep(0.5)
        self.fail(what)

    def chat_user(self, node, name, display):
        """Account created on the chat page of [node] (own port), like a phone in the PocketAP WLAN would."""
        c = Client(f"http://127.0.0.1:{self.chat[node]}")
        code, j = c.call("POST", "/api/chat/signup", {"name": name, "password": f"{name}-pass1", "display": display})
        self.assertEqual(code, 200, j)
        st = self.wait(lambda: (lambda r: r[1] if r[0] == 200 and r[1].get("address") else None)(c.call("GET", "/api/mesh/status")),
                       f"LXMF-Adresse für {name}", 20)
        return c, st["address"]

    def test_chat_page_between_two_nodes(self):
        """Two people on the chat pages of two PocketAPs (and one more on the same PocketAP) write each other."""
        port_a = free_port()
        a, _ = self.node("Alpha", port_a)
        b, _ = self.node("Beta", free_port(), connect=f"127.0.0.1:{port_a}")
        anna, addr_anna = self.chat_user("Alpha", "anna", "Anna")
        ben, addr_ben = self.chat_user("Beta", "ben", "Ben")
        carl, addr_carl = self.chat_user("Alpha", "carl", "Carl")
        page = ben.call("GET", "/")[1]
        self.assertIn(b"PocketAP Chat", page)                                     # the chat page, not the admin GUI
        self.assertEqual(ben.call("GET", "/api/status")[0], 404)                  # nothing else on the chat port
        # the main GUI does not let chat accounts in
        self.assertEqual(Client(b.base).call("POST", "/api/login", {"user": "ben", "password": "ben-pass1"})[0], 403)
        self.assertTrue([u for u in b.call("GET", "/api/users")[1]["users"] if u["name"] == "ben" and u["chatOnly"]])
        # Ben announces, Anna hears him by name
        self.wait(lambda: any(p["hash"] == addr_ben and p["name"] == "Ben" for p in anna.call("GET", "/api/mesh/peers")[1]["peers"]),
                  "Anna hört Ben nicht", every=lambda: ben.call("POST", "/api/mesh/announce", {}))
        code, j = anna.call("POST", "/api/mesh/send", {"to": addr_ben, "content": "Hoi Ben, hier Anna"})
        self.assertEqual(code, 200, j)
        msgs = self.wait(lambda: ben.call("GET", f"/api/mesh/messages?peer={addr_anna}")[1]["messages"], "Ben bekommt nichts", 30)
        self.assertEqual([(m["dir"], m["content"]) for m in msgs], [("in", "Hoi Ben, hier Anna")])
        self.wait(lambda: anna.call("GET", f"/api/mesh/messages?peer={addr_ben}")[1]["messages"][0]["state"] == "delivered",
                  "nicht als zugestellt markiert", 30)
        # reply (Ben knows Anna from her message)
        self.wait(lambda: any(p["hash"] == addr_anna for p in ben.call("GET", "/api/mesh/peers")[1]["peers"]),
                  "Ben hört Anna nicht", every=lambda: anna.call("POST", "/api/mesh/announce", {}))
        self.assertEqual(ben.call("POST", "/api/mesh/send", {"to": addr_anna, "content": "Salü Anna!"})[0], 200)
        msgs = self.wait(lambda: [m for m in anna.call("GET", f"/api/mesh/messages?peer={addr_ben}")[1]["messages"] if m["dir"] == "in"],
                         "Antwort fehlt", 30)
        self.assertEqual(msgs[0]["content"], "Salü Anna!")
        conv = anna.call("GET", "/api/mesh/conversations")[1]["conversations"]
        self.assertEqual((conv[0]["peer"], conv[0]["name"]), (addr_ben, "Ben"))
        # two people on the same PocketAP
        self.wait(lambda: any(p["hash"] == addr_carl for p in anna.call("GET", "/api/mesh/peers")[1]["peers"]),
                  "Carl nicht gehört", every=lambda: carl.call("POST", "/api/mesh/announce", {}))
        self.assertEqual(anna.call("POST", "/api/mesh/send", {"to": addr_carl, "content": "Carl, gleich hier?"})[0], 200)
        msgs = self.wait(lambda: carl.call("GET", f"/api/mesh/messages?peer={addr_anna}")[1]["messages"], "Carl bekommt nichts", 30)
        self.assertEqual(msgs[0]["content"], "Carl, gleich hier?")
        # Anna sees only her own chats, not Carl's or the node's
        self.assertEqual({c["peer"] for c in anna.call("GET", "/api/mesh/conversations")[1]["conversations"]}, {addr_ben, addr_carl})
        self.assertEqual(carl.call("GET", f"/api/mesh/messages?peer={addr_ben}")[1]["messages"], [])

    @unittest.skipUnless(chromium(), "Chromium fehlt")
    def test_chat_page_in_browser(self):
        """The chat page like a phone in the PocketAP WLAN uses it: create account, find Ben, write, get the answer."""
        port_a = free_port()
        self.node("Alpha", port_a)
        self.node("Beta", free_port(), connect=f"127.0.0.1:{port_a}")
        ben, addr_ben = self.chat_user("Beta", "ben", "Ben")
        out = os.environ.get("PA_SHOTS") or os.path.join(self.tmp.name, "shots")
        os.makedirs(out, exist_ok=True)
        b = Browser()
        try:
            for view, (w, h, mobile) in (("phone", (412, 860, True)), ("desktop", (1280, 800, False))):
                with self.subTest(view=view):
                    b.size(w, h, mobile)
                    b.call("Network.clearBrowserCookies") if view == "desktop" else None
                    b.call("Page.navigate", url=f"http://127.0.0.1:{self.chat['Alpha']}/")
                    self.assertTrue(b.wait("!!document.querySelector('#auth')"), "Anmeldung fehlt")
                    b.errors.clear()
                    user = "anna" if view == "phone" else "dora"
                    b.js("document.querySelector('[data-mode=signup]').click()")
                    time.sleep(0.3)
                    b.js(f"document.querySelector('[name=user]').value = '{user}'; document.querySelector('[name=display]').value = '{user.title()}';"
                         f"document.querySelector('[name=password]').value = '{user}-pass1'; document.querySelector('#auth button[type=submit]').click()")
                    self.assertTrue(b.wait("!!document.querySelector('.chatside')", 60), b.js("document.body.innerText.slice(0, 300)"))
                    self.assertTrue(b.wait("document.querySelector('#myAddr')?.title.length === 32", 60), "eigene Adresse fehlt")
                    me = b.js("document.querySelector('#myAddr').title")
                    # Ben announces; he shows up under "In der Nähe gehört"
                    self.wait(lambda: b.js("[...document.querySelectorAll('#peers .item')].some(e => e.textContent.includes('Ben'))"),
                              "Ben nicht in der Liste", every=lambda: ben.call("POST", "/api/mesh/announce", {}))
                    b.screenshot(os.path.join(out, f"web_chat_list_{view}.png"))
                    b.js(f"document.querySelector('[data-peer=\"{addr_ben}\"]').click()")
                    self.assertTrue(b.wait("!!document.querySelector('#text')"))
                    b.js(f"document.querySelector('#text').value = 'Hoi Ben, {user} hier'; document.querySelector('#compose button').click()")
                    self.assertTrue(b.wait("[...document.querySelectorAll('.bubble.out')].some(e => e.textContent.includes('hier'))", 60), "Nachricht nicht angezeigt")
                    msgs = self.wait(lambda: ben.call("GET", f"/api/mesh/messages?peer={me}")[1]["messages"], "Ben bekommt nichts", 30)
                    self.assertEqual(msgs[0]["content"], f"Hoi Ben, {user} hier")
                    self.assertTrue(b.wait("document.querySelector('.bubble.out .meta')?.textContent.includes('zugestellt')", 60), "nicht zugestellt")
                    self.wait(lambda: any(p["hash"] == me for p in ben.call("GET", "/api/mesh/peers")[1]["peers"]), "Ben hört sie nicht", 60,
                              every=lambda: b.js("document.querySelector('[data-act=announce]')?.click()"))
                    self.assertEqual(ben.call("POST", "/api/mesh/send", {"to": me, "content": "Salü zurück!"})[0], 200)
                    self.assertTrue(b.wait("[...document.querySelectorAll('.bubble.in')].some(e => e.textContent.includes('Salü zurück!'))", 60), "Antwort fehlt")
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth + 1"), "seitlich abgeschnitten")
                    b.screenshot(os.path.join(out, f"web_chat_{view}.png"))
                    self.assertEqual(b.errors, [])
                    b.js("document.querySelector('[data-act=logout]')?.click() || document.querySelector('[data-act=close]')?.click()")
                    time.sleep(0.5)
                    b.js("document.querySelector('[data-act=logout]')?.click()")
                    self.assertTrue(b.wait("!!document.querySelector('#auth')"), "Abmelden")
        finally:
            b.close()


if __name__ == "__main__":
    unittest.main()
