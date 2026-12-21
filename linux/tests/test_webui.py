"""Web GUI test in a real (headless) browser: every menu and sub-menu on desktop and phone.

Checks per page: no JavaScript error, the expected title, no horizontal scrolling (nothing cut off at
the side), content present. Interactions: port sheet with role change, settings dialog, setup
assistant (and that the theme stays intact), network map, the Android app mode (WebView bridge).

Screenshots of every page go to $PA_SHOTS (e.g. docs/menus to refresh the documentation),
otherwise to a temporary folder. Skipped when no Chromium is installed.
"""
import os
import tempfile
import time
import unittest

from pocketapd import daemon, web
from pocketapd.runner import SimRunner
from pocketapd.settings import Settings

from .cdp import Browser, chromium

WEBUI = os.path.join(os.path.dirname(__file__), "..", "..", "webui")
VIEWS = {"desktop": (1440, 900, False), "phone": (412, 900, True)}
# tab id -> title; tabs behind "Mehr" are opened from there like a user would
MAIN = {"overview": "Start", "ports": "Netzwerk", "map": "Geräte", "more": "Mehr"}
MORE = {"files": "Dateien", "security": "Sicherheit", "log": "Log"}


@unittest.skipUnless(chromium(), "Chromium fehlt")
class WebGuiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        os.makedirs(f"{d}/share/Ferien")
        with open(f"{d}/share/notiz.txt", "w") as f:
            f.write("hallo")
        s = Settings(f"{d}/settings.json")
        roles = {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}}
        # the location is recognised at the demo router and loads its roles at start
        s.update({"shareDir": f"{d}/share", "adminPassword": "admin12345", "rnsEnabled": False, "setupDone": True, "ifaceRoles": roles,
                  "sites": [{"name": "Zuhause", "roles": roles, "gatewayMac": "dc:39:6f:00:00:01"}], "site": "Zuhause"})
        cls.d = daemon.Daemon(s, SimRunner(daemon.demo_answers()), f"{d}/run", f"{d}/state", WEBUI, restart=lambda: None)
        cls.d.start()
        cls.srv = web.serve(cls.d, 0, "::1")
        cls.base = f"http://[::1]:{cls.srv.server_port}/"
        cls.out = os.environ.get("PA_SHOTS") or f"{d}/shots"
        os.makedirs(cls.out, exist_ok=True)
        cls.b = Browser()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.d.stop()
        cls.tmp.cleanup()

    # ---------------------------------------------------------------- helpers
    def open(self, view, android=False):
        b = self.b
        w, h, mobile = VIEWS[view]
        b.size(w, h, mobile)
        if android:
            b.call("Page.addScriptToEvaluateOnNewDocument", source="window.PocketAndroid = {vpn: v => window.__vpn = v, "
                   "checkUpdate: () => window.__upd = 1, quit: () => window.__quit = 1, tetherSettings: () => {}}")
        b.call("Page.navigate", url=self.base)
        b.wait("!!document.querySelector('#login, header.top h1')")
        if b.js("!!document.querySelector('#login')"):
            b.js("document.querySelector('input[name=user]').value = 'admin';"
                 "document.querySelector('input[name=password]').value = 'admin12345';"
                 "document.querySelector('#login button').click()")
        self.assertTrue(b.wait("!!document.querySelector('header.top h1')"), "Login fehlgeschlagen")
        b.errors.clear()

    def click(self, selector):
        self.assertTrue(self.b.js(f"!!document.querySelector({selector!r})"), f"{selector} fehlt")
        self.b.js(f"document.querySelector({selector!r}).click()")
        time.sleep(0.4)

    def tab(self, tid):
        nav = "aside.side" if self.view == "desktop" else "nav.bottom"
        if tid in MORE:
            self.click(f"{nav} [data-tab=more]")
            self.click(f".morelist [data-tab={tid}]")
        else:
            self.click(f"{nav} [data-tab={tid}]")

    def check_page(self, title, shot):
        b = self.b
        self.assertTrue(b.wait(f"document.querySelector('header.top h1')?.textContent === {title!r}"),
                        f"Titel {title!r} erwartet, ist {b.js('document.querySelector(\"header.top h1\")?.textContent')!r}")
        self.assertTrue(b.wait("document.querySelector('main')?.children.length > 0"), f"{title}: leer")
        time.sleep(0.6)  # data loaded, map settled a bit
        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth + 1"), f"{title}: seitlich abgeschnitten ({self.view})")
        self.assertEqual(b.errors, [], f"{title}: JavaScript-Fehler")
        self.assertNotIn("Lade …", b.js("document.querySelector('main').innerText"), f"{title}: Daten nicht geladen")
        self.assertEqual(self.squeezed(), [], f"{title}: Text gequetscht ({self.view})")
        b.screenshot(os.path.join(self.out, f"web_{shot}_{self.view}.png"))

    def squeezed(self):
        """Texts squeezed into a narrow column (one word per line) next to buttons or images."""
        return self.b.js("""[...document.querySelectorAll('main *, .savebar *')].filter(e => {
            const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
            if (own.length < 25 || getComputedStyle(e).display === 'none') return false;
            const r = e.getBoundingClientRect(), lh = parseFloat(getComputedStyle(e).lineHeight) || 18;
            return r.width > 0 && r.width < 120 && r.height > lh * 3.5;
        }).map(e => e.textContent.trim().slice(0, 40))""")

    # ---------------------------------------------------------------- tests
    def run_views(self, fn):
        for view in VIEWS:
            with self.subTest(view=view):
                self.view = view
                fn(view)

    def test_all_menus(self):
        def go(view):
            self.open(view)
            nav = "aside.side" if view == "desktop" else "nav.bottom"
            self.assertEqual(self.b.js(f"document.querySelectorAll('{nav} [data-tab]').length"), 4, "4 Hauptmenüs")
            for tid, title in MAIN.items():
                self.tab(tid)
                self.check_page(title, tid)
            for tid, title in MORE.items():
                self.tab(tid)
                self.check_page(title, tid)
                self.assertTrue(self.b.js("!!document.querySelector('header.top .back')"), "Zurück-Knopf fehlt")
        self.run_views(go)

    def test_network_page(self):
        def go(view):
            self.open(view)
            self.tab("ports")
            b = self.b
            self.assertTrue(b.wait("document.querySelectorAll('.pt[data-port]').length >= 3"), "Anschlüsse fehlen")
            flow = b.js("document.querySelector('.flow').textContent")
            self.assertIn("Internet kommt von", flow)
            self.assertIn("usb0 · PC-Netz", flow)
            self.assertIn("wlan0 · Eigenes WLAN", flow)
            self.click(".pt[data-port='eth1']")
            self.assertTrue(b.wait("!!document.querySelector('#sheet')"), "Auswahl „wofür?“ fehlt")
            self.check_page("Netzwerk", "ports_sheet")
            self.click("[data-setrole='eth1:lan']")
            self.assertTrue(b.wait("!!document.querySelector('.savebar')"), "Speicherleiste fehlt")
            self.assertTrue(b.js("!!document.querySelector('[data-rolefield=\"eth1:ip\"]')"), "Netz-Feld fehlt")
            self.click("[data-act=dropRoles]")
            self.assertFalse(b.js("!!document.querySelector('.savebar')"))
        self.run_views(go)

    def test_assistant_keeps_theme(self):
        def go(view):
            self.open(view)
            bg = self.b.js("getComputedStyle(document.body).backgroundColor")
            self.tab("ports")
            self.click("[data-act=wizOpen][data-wizmode=edit]")
            self.check_page("Einrichtung", "setup")
            self.assertEqual(self.b.js("document.querySelectorAll('.step').length"), 5, "5 Schritte")
            self.assertEqual(self.b.js("getComputedStyle(document.body).backgroundColor"), bg, "Design verändert")
            self.assertIn(self.b.js("localStorage.getItem('pa.mode') || 'DARK'"), ("SYSTEM", "LIGHT", "DARK"))
        self.run_views(go)

    def test_settings_dialog(self):
        def go(view):
            self.open(view)
            self.click("[data-act=settings]")
            self.assertTrue(self.b.wait("!!document.querySelector('.dialog')"))
            self.b.screenshot(os.path.join(self.out, f"web_settings_{view}.png"), full=False)
            self.click("[data-style=TERMINAL]")
            self.assertEqual(self.b.js("localStorage.getItem('pa.style')"), "TERMINAL")
            self.click("[data-style=STANDARD]")
            self.click(".dialog [data-act=closeDialog].btn")
            self.assertEqual(self.b.errors, [])
        self.run_views(go)

    def test_map(self):
        def go(view):
            self.open(view)
            self.tab("map")
            self.assertTrue(self.b.wait("document.querySelectorAll('.gsvg .node').length >= 3"), "Netzkarte leer")
            self.assertEqual(self.b.errors, [])
        self.run_views(go)

    def test_android_app_mode(self):
        self.view = "phone"
        self.open("phone", android=True)
        self.tab("security")
        self.check_page("Sicherheit", "security_android")
        self.click("[data-vpn]")
        self.assertTrue(self.b.js("window.__vpn"), "VPN-Schalter ruft die App nicht auf")
        self.click("[data-act=settings]")
        self.assertFalse(self.b.js("!!document.querySelector('[data-act=logout]')"), "Abmelden in der App")
        self.click("[data-act=andQuit]")
        self.assertEqual(self.b.js("window.__quit"), 1)
