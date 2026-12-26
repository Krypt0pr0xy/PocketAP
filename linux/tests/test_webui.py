"""Web GUI test in a real (headless) browser: every menu and sub-menu on desktop and phone.

Checks per page: no JavaScript error, the expected title, no horizontal scrolling (nothing cut off at
the side), content present. Interactions: port sheet with role change, settings dialog, setup
assistant (and that the theme stays intact), network map, the Android app mode (WebView bridge).

Screenshots of every page go to $PA_SHOTS (e.g. docs/menus to refresh the documentation),
otherwise to a temporary folder. Skipped when no Chromium is installed.
"""
import os
import re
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
MORE = {"files": "Dateien", "security": "Sicherheit", "speed": "Speedtest", "hw": "Hardware", "travel": "Unterwegs", "rules": "Regeln",
        "system": "System", "log": "Log"}
BASE_ROLES = {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}}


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
        roles = dict(BASE_ROLES)
        # the location is recognised at the demo router and loads its roles at start
        s.update({"shareDir": f"{d}/share", "adminPassword": "admin12345", "rnsEnabled": False, "setupDone": True, "ifaceRoles": roles,
                  "sites": [{"name": "Zuhause", "roles": roles, "gatewayMac": "dc:39:6f:00:00:01"}], "site": "Zuhause"})
        cls.d = daemon.Daemon(s, SimRunner(daemon.demo_answers()), f"{d}/run", f"{d}/state", WEBUI, restart=lambda: None)
        cls.d.start()
        # hardware page: a BeagleBone Black (fake /proc and /sys) instead of the machine running the test
        from pocketapd import hwinfo
        from .test_units import HardwareTest
        os.makedirs(f"{d}/hw")
        HardwareTest.tree(None, f"{d}/hw")
        cls.hw_orig = hwinfo.snapshot
        hwinfo.snapshot = lambda runner, share="", root="": dict(cls.hw_orig(runner, share, f"{d}/hw"), wifi=[
            {"name": "wlan0", "type": "AP", "ssid": "PocketAP", "channel": 36, "mhz": 5180, "width": 80, "txpower": 23.0, "driver": "rtw88_8822bu",
             "stations": [{"mac": "aa:bb:cc:00:00:01", "signal": -48, "txMbit": 433.3, "rxMbit": 390.0, "inactiveMs": 40}]}])
        cls.srv = web.serve(cls.d, 0, "::1")
        cls.base = f"http://[::1]:{cls.srv.server_port}/"
        cls.out = os.environ.get("PA_SHOTS") or f"{d}/shots"
        os.makedirs(cls.out, exist_ok=True)
        cls.b = Browser()

    @classmethod
    def tearDownClass(cls):
        from pocketapd import hwinfo
        hwinfo.snapshot = cls.hw_orig
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.d.stop()
        cls.tmp.cleanup()

    # ---------------------------------------------------------------- helpers
    def open(self, view, android=False):
        b = self.b
        w, h, mobile = VIEWS[view]
        b.size(w, h, mobile)
        if getattr(self.__class__, "_and_script", None):
            b.call("Page.removeScriptToEvaluateOnNewDocument", identifier=self.__class__._and_script)
            self.__class__._and_script = None
        if android:
            r = b.call("Page.addScriptToEvaluateOnNewDocument", source="window.PocketAndroid = {vpn: v => window.__vpn = v, "
                       "checkUpdate: () => window.__upd = 1, quit: () => window.__quit = 1, tetherSettings: () => {}}")
            self.__class__._and_script = (r or {}).get("identifier")
        b.call("Page.navigate", url=self.base)
        b.wait("!!document.querySelector('#login, header.top h1')")
        if b.js("localStorage.getItem('pa.lang')"):
            b.js("localStorage.removeItem('pa.lang')")
            b.call("Page.reload")
            b.wait("!!document.querySelector('#login, header.top h1')")
        if b.js("!!document.querySelector('#login')"):
            b.js("document.querySelector('input[name=user]').value = 'admin';"
                 "document.querySelector('input[name=password]').value = 'admin12345';"
                 "document.querySelector('#login button:not(.eye)').click()")
        self.assertTrue(b.wait("!!document.querySelector('header.top h1')"),
                        f"Login fehlgeschlagen: {b.js('document.body.innerText.slice(0, 300)')!r} {b.errors}")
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

    def test_role_problems_and_apply(self):
        """A WLAN client without a name is shown as problem and cannot be applied; a valid change is
        applied and stays (also after the restart, the location is recognised at the router)."""
        self.view = "desktop"
        self.open("desktop")
        b = self.b
        self.tab("ports")
        b.wait("document.querySelectorAll('.pt[data-port]').length >= 3")
        self.click(".pt[data-port='wlan1']")
        self.click("[data-setrole='wlan1:sta']")
        self.assertIn("WLAN-Name fehlt", b.js("document.querySelector('.savebar').textContent"))
        self.assertTrue(b.js("document.querySelector('[data-act=saveRoles]').disabled"), "Übernehmen trotz Fehler möglich")
        self.assertTrue(b.js("!!document.querySelector('.pt.bad[data-port=wlan1]')"))
        self.click("[data-act=dropRoles]")
        self.click(".pt[data-port='eth1']")
        self.click("[data-setrole='eth1:off']")
        self.click("[data-act=saveRoles]")
        self.assertTrue(b.wait("!document.querySelector('.savebar')"), "Leiste bleibt nach Übernehmen")
        time.sleep(1.5)  # restart of the services (location recognised again)
        self.assertEqual(self.d.s["ifaceRoles"].get("eth1"), {"role": "off"})
        self.assertEqual(self.d.s["sites"][0]["roles"].get("eth1"), {"role": "off"})
        b.call("Page.reload")
        self.assertTrue(b.wait("document.querySelector('.pt[data-port=eth1] b')?.textContent === 'eth1 · Aus'"), "Änderung zurückgesetzt")
        self.assertEqual(b.errors, [])

    # ---------------------------------------------------------------- roles in detail
    def reset_roles(self, roles=None):
        roles = dict(roles or BASE_ROLES)
        self.d.apply_settings({"ifaceRoles": roles})
        time.sleep(1.2)   # restart of the services
        self.assertEqual(self.d.s["ifaceRoles"], roles)

    def ports_page(self, view="desktop"):
        self.view = view
        self.open(view)
        self.tab("ports")
        self.assertTrue(self.b.wait("document.querySelectorAll('.pt[data-port]').length >= 3"), "Anschlüsse fehlen")

    def set_field(self, port, field, value):
        sel = f'[data-rolefield="{port}:{field}"]'
        self.b.js(f"(() => {{ const i = document.querySelector({sel!r}); i.value = {value!r};"
                  " i.dispatchEvent(new Event('change', {bubbles: true})); })()")
        time.sleep(0.3)

    def bar(self):
        return self.b.js("document.querySelector('.savebar')?.textContent || ''")

    def apply_disabled(self):
        return self.b.js("document.querySelector('[data-act=saveRoles]')?.disabled")

    def test_roles_lan_checks(self):
        """Own network on a port: wrong format, public range and overlaps are explained, not sent."""
        self.ports_page()
        self.click(".pt[data-port='eth1']")
        self.click("[data-setrole='eth1:lan']")
        self.assertFalse(self.apply_disabled(), f"freies Netz vorgeschlagen, aber gesperrt: {self.bar()}")
        for value, msg in [("abc", "Format"), ("10.0.0.1/8", "Format"), ("8.8.8.1/24", "private Netze"),
                           ("192.168.49.5/24", "eigenen WLAN"), ("192.168.7.1/24", "überschneidet sich mit usb0")]:
            with self.subTest(ip=value):
                self.set_field("eth1", "ip", value)
                self.assertIn(msg, self.bar())
                self.assertTrue(self.apply_disabled(), f"{value}: Übernehmen möglich")
                self.assertTrue(self.b.js("!!document.querySelector('.pt.bad[data-port=eth1]')"))
        self.set_field("eth1", "ip", "10.20.0.1/24")
        self.assertFalse(self.apply_disabled(), self.bar())
        self.click("[data-act=saveRoles]")
        self.assertTrue(self.b.wait("!document.querySelector('.savebar')"), "Leiste bleibt nach Übernehmen")
        time.sleep(1.2)
        self.assertEqual(self.d.s["ifaceRoles"].get("eth1"), {"role": "lan", "ip": "10.20.0.1/24"})
        self.assertEqual(self.b.errors, [])
        self.reset_roles()

    def test_roles_wifi_client(self):
        """WLAN client: password length is checked, a complete entry is applied."""
        self.ports_page("phone")
        self.click(".pt[data-port='wlan1']")
        self.click("[data-setrole='wlan1:sta']")
        self.set_field("wlan1", "ssid", "Nachbar")
        self.set_field("wlan1", "psk", "123")
        self.assertIn("8–63", self.bar())
        self.assertTrue(self.apply_disabled())
        self.assertEqual(self.squeezed(), [], "Leiste mit Fehler gequetscht (Handy)")
        self.b.screenshot(os.path.join(self.out, "web_ports_problem_phone.png"))
        self.set_field("wlan1", "psk", "geheim123")
        self.assertFalse(self.apply_disabled(), self.bar())
        self.click("[data-act=saveRoles]")
        self.assertTrue(self.b.wait("!document.querySelector('.savebar')"), "Leiste bleibt nach Übernehmen")
        time.sleep(1.2)
        self.assertEqual(self.d.s["ifaceRoles"].get("wlan1"), {"role": "sta", "ssid": "Nachbar", "psk": "geheim123"})
        self.assertEqual(self.b.errors, [])
        self.reset_roles()

    # ---------------------------------------------------------------- travel router pages
    def fill(self, sel, value):
        self.b.js(f"(() => {{ const i = document.querySelector({sel!r}); i.value = {value!r};"
                  " i.dispatchEvent(new Event('change', {bubbles: true})); })()")
        time.sleep(0.5)

    def submit(self, form, values):
        js = "".join(f"f.querySelector('[name={k}]').value = {v!r};" for k, v in values.items())
        self.b.js(f"(() => {{ const f = document.querySelector('#{form}'); {js} f.requestSubmit(); }})()")
        time.sleep(0.6)

    def test_travel_page(self):
        """Known WLANs: add, order, remove; login page banner on Start and Unterwegs; clock card."""
        self.view = "phone"
        self.open("phone")
        b = self.b
        self.d.s.update({"knownWifis": []})
        self.tab("travel")
        self.check_page("Unterwegs", "travel")
        self.submit("rWifiAdd", {"ssid": "Hotel Lobby", "psk": ""})
        self.submit("rWifiAdd", {"ssid": "Handy", "psk": "12345678"})
        self.assertEqual([w["ssid"] for w in self.d.s["knownWifis"]], ["Hotel Lobby", "Handy"])
        self.submit("rWifiAdd", {"ssid": "Kurz", "psk": "123"})
        self.assertEqual(len(self.d.s["knownWifis"]), 2, "zu kurzes Passwort angenommen")
        self.click("[data-act=rWifiUp][data-i='1']")
        self.assertEqual([w["ssid"] for w in self.d.s["knownWifis"]], ["Handy", "Hotel Lobby"])
        self.click("[data-act=rWifiDel][data-i='0']")
        self.assertEqual([w["ssid"] for w in self.d.s["knownWifis"]], ["Hotel Lobby"])
        self.assertIn("Uhrzeit von PocketAP", b.js("document.querySelector('main').innerText"))
        self.assertEqual(b.errors, [])

    def test_login_page_notice(self):
        """WLAN with a login page: notice on every page, "Jetzt anmelden" opens the page only when this computer has the
        router, blocked window -> link, gone by itself when online, back when the login has run out."""
        b, d = self.b, self.d
        captive = {"state": "captive", "portal": "https://login.wifionice.de/", "checked": time.time(), "since": time.time(), "ssid": "WIFIonICE"}
        ready = []
        d.login_ready = lambda ip: bool(ready)
        try:
            for view in ("phone", "desktop"):
                self.view = view
                d.net, d.login_until = dict(captive), 0
                ready.clear()
                self.open(view)
                self.assertTrue(b.wait("!!document.querySelector('.loginbar')"), "Hinweis fehlt")
                text = b.js("document.querySelector('.loginbar').innerText").replace("\n", " ")
                self.assertIn("Anmeldung im WLAN ‚WIFIonICE‘ nötig. Öffne http://neverssl.com und bestätige dort die Nutzung. Danach hast du Internet.", text)
                for tab in ("ports", "map", "files", "security", "travel", "rules", "system", "log", "overview"):
                    self.tab(tab)
                    self.assertTrue(b.js("!!document.querySelector('.loginbar')"), f"fehlt auf {tab}")
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth + 1"), tab)
                self.assertEqual(b.js("document.querySelector('#loginUrl').textContent"), "http://neverssl.com")
                b.screenshot(os.path.join(self.out, f"web_login_{view}.png"))
                blocked = view == "phone"
                b.js(f"window.__op = []; window.open = u => {{ window.__op.push(u); return {'null' if blocked else '{}'}; }}; 1")
                self.click("[data-act=loginNow]")
                time.sleep(2)
                self.assertEqual(b.js("window.__op.length"), 0, "zu früh geöffnet")
                self.assertGreater(d.login_until, time.monotonic(), "Gateway nicht freigegeben")
                self.assertIn("übernimmt", b.js("document.querySelector('.loginbar').innerText"))
                ready.append(1)
                self.assertTrue(b.wait("window.__op.length === 1", 10))
                self.assertEqual(b.js("window.__op[0]"), "http://neverssl.com")
                self.assertTrue(b.wait("!!document.querySelector('#loginLink')"))
                self.assertEqual(b.js("document.querySelector('#loginLink').getAttribute('href')"), "http://neverssl.com")
                self.assertEqual("blockiert" in b.js("document.querySelector('.loginbar').innerText"), blocked)
                d.net = {"state": "online", "portal": "", "checked": time.time(), "since": time.time(), "ssid": "WIFIonICE"}
                self.assertTrue(b.wait("!document.querySelector('.loginbar')", 10), "Hinweis bleibt stehen")
                self.assertTrue(b.wait("document.querySelector('#netState')?.textContent === 'online'"))
                d.net = dict(captive)
                self.assertTrue(b.wait("!!document.querySelector('.loginbar [data-act=loginNow]')", 10), "kommt nicht wieder")
            self.assertEqual(b.errors, [])
        finally:
            del d.login_ready
            d.net = {"state": "online", "portal": "", "checked": time.time(), "since": time.time()}

    def test_network_security(self):
        """Unterwegs: risk stage, findings, what is needed (VPN, DNS, shield, Tor); check again; shield via advice."""
        self.view = "phone"
        self.open("phone")
        b = self.b
        self.d.s.update({"uplinkShield": "auto"})
        r = self.d.run_netcheck()
        self.assertTrue(r.get("risk"), r)
        self.tab("travel")
        self.assertTrue(b.wait("document.querySelector('main').innerText.includes('Risiko:')"), "Risiko fehlt")
        txt = b.js("document.querySelector('main').innerText").lower()
        for want in ("netzwerk-sicherheit", "stufe", "was du brauchst", "vpn", "tor", "router unverändert"):
            self.assertIn(want, txt)
        self.assertEqual(b.js("document.querySelectorAll('.riskbar i').length"), 4)
        b.screenshot(os.path.join(self.out, "web_netcheck_phone.png"))
        self.click("[data-act=rNcRun]")
        self.assertTrue(b.wait("!document.querySelector('[data-act=rNcRun]').disabled", 20), "Prüfung endet nicht")
        if b.js("!!document.querySelector('[data-act=rAdvice][data-k=shield]')"):
            self.click("[data-act=rAdvice][data-k=shield]")
            time.sleep(0.6)
            self.assertEqual(self.d.s["uplinkShield"], "on")
        self.d.s.update({"uplinkShield": "auto"})
        # stage 3+ -> banner on Start
        self.d.netcheck = dict(self.d.netcheck, risk=dict(self.d.netcheck["risk"], stage=4))
        self.tab("overview")
        self.assertTrue(b.wait("document.querySelector('main').innerText.includes('Unsicheres Netz')"), "Banner fehlt")
        self.click(".banner [data-tab=travel]")
        self.assertTrue(b.wait("document.querySelector('header.top h1')?.textContent === 'Unterwegs'"))
        self.d.run_netcheck()
        self.assertEqual(b.errors, [])

    def test_iphone_home_screen_hint(self):
        """iPhone in Safari: hint 'Zum Home-Bildschirm' on Start, gone after Ok; not when opened from the home screen."""
        ua = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
              "Version/18.0 Mobile/15E148 Safari/604.1")
        b = self.b
        orig = b.js("navigator.userAgent")
        b.call("Network.setUserAgentOverride", userAgent=ua)
        try:
            self.view = "phone"
            self.open("phone")
            b.js("localStorage.removeItem('pa.a2hs')")
            b.call("Page.reload")
            self.assertTrue(b.wait("!!document.querySelector('nav.bottom')"))
            self.tab("overview")
            self.assertTrue(b.wait("document.querySelector('main')?.innerText.includes('Zum Home-Bildschirm')"), "Hinweis fehlt")
            self.assertEqual(b.js("document.querySelector('meta[name=theme-color]').content.toLowerCase()"),
                             b.js("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim().toLowerCase()"))
            self.click("[data-act=a2hsHide]")
            self.assertFalse(b.js("document.querySelector('main').innerText.includes('Zum Home-Bildschirm')"))
            b.call("Page.reload")
            self.assertTrue(b.wait("!!document.querySelector('header.top h1')"))
            self.assertFalse(b.js("document.querySelector('main').innerText.includes('Zum Home-Bildschirm')"), "bleibt weg")
            self.assertEqual(b.errors, [])
        finally:
            b.call("Network.setUserAgentOverride", userAgent=orig)
            b.js("localStorage.removeItem('pa.a2hs')")

    def test_wifi_scan_on_the_own_wlan_stick(self):
        """The stick runs the own WLAN: with connected devices ask first, then search and show the WLANs."""
        from pocketapd import web as w
        cls = next(c for c in vars(w).values() if isinstance(c, type) and hasattr(c, "_wifi_scan"))
        orig, seen = cls._wifi_scan, []

        def scan(h, iface, pause):
            seen.append((iface, pause))
            return orig(h, iface, pause) if pause else {"networks": [], "needPause": True, "clients": 2}
        cls._wifi_scan = scan
        try:
            self.ports_page("phone")
            self.click(".pt[data-port='wlan0']")
            self.click("[data-setrole='wlan0:sta']")
            self.click("[data-act=wifiScan]")
            self.assertTrue(self.b.wait("document.querySelector('.dialog')?.innerText.includes('10 Sekunden')"), "keine Rückfrage")
            self.assertEqual(seen, [("wlan0", False)])
            self.click(".dialog [data-confirm]")
            self.assertTrue(self.b.wait("document.querySelectorAll('.witem').length === 2"), "keine WLANs")
            self.assertEqual(seen[-1], ("wlan0", True))
            self.assertFalse(self.b.js("!!document.querySelector('.dialog')"))
            self.assertEqual(self.b.errors, [])
        finally:
            cls._wifi_scan = orig
            self.reset_roles()

    def test_show_password(self):
        """Eye button in password fields: shows and hides, keeps focus and text, stays open across the refresh."""
        b = self.b
        for view in ("desktop", "phone"):
            self.ports_page(view)
            self.click(".pt[data-port='wlan1']")
            self.click("[data-setrole='wlan1:sta']")
            sel = "[data-rolefield='wlan1:psk']"
            typ = lambda: b.js(f"document.querySelector(\"{sel}\").type")
            self.assertEqual(typ(), "password")
            self.assertEqual(b.js("[...document.querySelectorAll('input[type=password]')].filter(i => !i.closest('.pw')).length"), 0)
            self.set_field("wlan1", "psk", "geheim123")
            self.click(f".pw:has({sel}) .eye")
            self.assertEqual(typ(), "text")
            self.assertEqual(b.js("document.querySelector('.eye').title"), "Passwort verbergen")
            self.assertEqual(b.js(f"document.querySelector(\"{sel}\").value"), "geheim123")
            b.js("document.querySelector('#sheet').__old = 1")
            self.assertTrue(b.wait("!document.querySelector('#sheet').__old", 10), "keine Aktualisierung")
            self.assertEqual(typ(), "text", "nach der Aktualisierung wieder verdeckt")
            b.screenshot(os.path.join(self.out, f"web_password_{view}.png"))
            # a real click keeps the typed text and the focus
            r = b.js(f"(() => {{ const i = document.querySelector(\"{sel}\"); i.scrollIntoView({{block: 'center'}}); i.focus({{preventScroll: true}}); const q = i.parentElement.querySelector('.eye').getBoundingClientRect();"
                     " const f = i.getBoundingClientRect(); return [q.x + q.width / 2, q.y + q.height / 2, q.width, q.right <= f.right + 1]; })()")
            self.assertGreaterEqual(r[2], 40, "Knopf zu klein zum Tippen")
            self.assertTrue(r[3], "Knopf ausserhalb des Feldes")
            for t in ("mousePressed", "mouseReleased"):
                b.call("Input.dispatchMouseEvent", type=t, x=r[0], y=r[1], button="left", clickCount=1)
            self.assertEqual(typ(), "password")
            self.assertTrue(b.js(f"document.activeElement === document.querySelector(\"{sel}\")"), "Fokus verloren")
            b.js("document.activeElement.blur()")
            self.click("[data-act=dropRoles]")
        self.assertEqual(b.errors, [])
        self.reset_roles()
        # login: Enter in the password field logs in (and does not press the eye)
        b.js("fetch('/api/logout', {method: 'POST', headers: {'X-PocketAP': '1'}}).then(() => 1)")
        b.call("Page.reload")
        self.assertTrue(b.wait("!!document.querySelector('#login .pw .eye')"), "kein Auge beim Anmelden")
        b.js("document.querySelector('input[name=user]').value = 'admin'; const p = document.querySelector('input[name=password]'); p.value = 'admin12345'; p.focus(); 1")
        for t in ("keyDown", "keyUp"):
            b.call("Input.dispatchKeyEvent", type=t, key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r" if t == "keyDown" else "")
        self.assertTrue(b.wait("!!document.querySelector('header.top h1')"), "Enter meldet nicht an")

    def test_dialog_fits_the_screen(self):
        """Settings dialog in the app: not collapsed, inside the screen also on low screens, everything reachable by scrolling."""
        b = self.b
        with open(os.path.join(WEBUI, "style.css")) as f:
            css = f.read()
        rule = css[css.index(".dialog {"):]
        self.assertNotRegex(re.sub(r"/\*.*?\*/", "", rule[:rule.index("}")], flags=re.S), r"\d[dsl]?vh", "vh ist im Android-WebView unzuverlässig")
        self.view = "phone"
        self.open("phone", android=True)
        for h in (900, 480):
            b.size(412, h, True)
            b.js("document.documentElement.style.setProperty('--sat', '30px'); document.documentElement.style.setProperty('--sab', '24px'); 1")
            self.click("header.top [data-act=settings]")
            r = b.js("(() => { const d = document.querySelector('.dialog'), q = d.getBoundingClientRect(); d.scrollTop = 1e6;"
                     " const l = [...d.querySelectorAll('button')].pop().getBoundingClientRect();"
                     " return [q.top, q.bottom, q.height, innerHeight, l.bottom <= q.bottom + 1, d.scrollHeight]; })()")
            self.assertGreaterEqual(r[0], 30, r)
            self.assertLessEqual(r[1], r[3] - 24, r)
            self.assertGreaterEqual(r[2], min(r[5], h - 90), f"zusammengefallen: {r}")
            self.assertTrue(r[4], "letzter Knopf nicht erreichbar")
            b.screenshot(os.path.join(self.out, f"web_settings_app_{h}.png"))
            self.click("[data-act=closeDialog]")
        self.assertEqual(b.errors, [])

    def test_wrong_wifi_password(self):
        """Client WLAN with a refused password: 'Passwort falsch' on the tile and in the port sheet, gone while editing."""
        self.d.s.update({"ifaceRoles": dict(BASE_ROLES, wlan1={"role": "sta", "ssid": "Hotel", "psk": "geheim123"})})
        self.d.sta.problem["wlan1"] = "password"
        try:
            self.ports_page("phone")
            tile = "document.querySelector(\".pt[data-port='wlan1']\").innerText"
            self.assertTrue(self.b.wait(f"{tile}.includes('Passwort falsch')"), "Hinweis fehlt")
            self.assertNotIn("sucht", self.b.js(tile))
            self.click(".pt[data-port='wlan1']")
            self.assertIn("lehnt das Passwort ab", self.b.js("document.querySelector('#sheet').innerText"))
            self.b.screenshot(os.path.join(self.out, "web_wrong_password_phone.png"))
            self.set_field("wlan1", "psk", "anderes456")
            self.assertNotIn("lehnt das Passwort ab", self.b.js("document.querySelector('#sheet').innerText"))
            self.click("[data-act=dropRoles]")
            self.assertEqual(self.b.errors, [])
        finally:
            self.d.sta.problem.clear()
            self.reset_roles()

    def test_update_from_file(self):
        """Settings: choose a .deb, the check runs, a question with the version, then install; a foreign file is refused."""
        b = self.b
        done = []
        self.d.check_upload = lambda: {"version": "99.0.0", "installed": "0.9.0", "older": False}
        self.d.install_upload = lambda older=False: done.append(older) or {"version": "99.0.0"}
        f = os.path.join(self.tmp.name, "PocketAP.deb")
        with open(f, "wb") as h:
            h.write(b"!<arch>\n" + b"x" * 5000)

        def choose():
            self.click("header.top [data-act=settings]")
            root = b.call("DOM.getDocument")["root"]["nodeId"]
            node = b.call("DOM.querySelector", nodeId=root, selector="[data-updfile]")["nodeId"]
            b.call("DOM.setFileInputFiles", files=[f], nodeId=node)
        try:
            self.view = "phone"
            self.open("phone")
            choose()
            self.assertTrue(b.wait("document.querySelector('.dialog')?.innerText.includes('99.0.0 installieren')"),
                            f"Rückfrage fehlt: {b.js('document.querySelector(`.dialog`)?.innerText')!r} {b.errors} {self.d.update}")
            self.assertEqual(done, [])
            self.assertEqual(os.path.getsize(self.d._upload_path()), 5008)
            self.click(".dialog [data-confirm]")
            self.assertTrue(b.wait("document.querySelector('.dialog')?.innerText.includes('Wird installiert')"))
            self.assertEqual(done, [False])
            self.click(".dialog .actions [data-act=closeDialog]")
            del self.d.check_upload
            choose()
            self.assertTrue(b.wait("document.querySelector('.dialog')?.innerText.includes('beschädigte .deb')"), "Fehler fehlt")
            self.assertEqual(b.errors, [])
        finally:
            for n in ("check_upload", "install_upload"):
                self.d.__dict__.pop(n, None)

    def test_tether_mode(self):
        """Netzwerk page: switch to WLAN -> USB (with a question), add a WLAN, prefer another, delete, back."""
        b = self.b
        self.d.s.update({"knownWifis": []})
        try:
            self.ports_page("phone")
            self.click("[data-mode2=tether]")
            self.assertTrue(b.wait("document.querySelector('.dialog')?.innerText.includes('PC am USB-Kabel')"))
            self.click(".dialog [data-confirm]")
            self.assertTrue(b.wait("!!document.querySelector('#tetherWifi')", 15), "Modus nicht umgeschaltet")
            self.assertEqual(self.d.s["mode"], "tether")
            self.submit("tetherWifi", {"ssid": "WIFIonICE", "psk": ""})
            self.submit("tetherWifi", {"ssid": "Zuhause", "psk": "geheim123"})
            self.assertEqual([w["ssid"] for w in self.d.s["knownWifis"]], ["Zuhause", "WIFIonICE"])
            self.submit("tetherWifi", {"ssid": "Kurz", "psk": "123"})
            self.assertEqual(len(self.d.s["knownWifis"]), 2)
            self.assertTrue(b.wait("!!document.querySelector('[data-act=tetherUse]')"))
            self.click("[data-act=tetherUse][data-i='1']")
            time.sleep(0.6)
            self.assertEqual(self.d.s["knownWifis"][0]["ssid"], "WIFIonICE")
            self.click("[data-act=wifiScan]")
            self.assertTrue(b.wait("document.querySelectorAll('[data-act=tetherPick]').length === 2"))
            self.click("[data-act=tetherPick][data-ssid=Heimnetz]")
            self.assertEqual(b.js("document.querySelector('#tetherWifi [name=ssid]').value"), "Heimnetz")
            b.screenshot(os.path.join(self.out, "web_tether_phone.png"))
            self.assertEqual(self.squeezed(), [])
            b.js("document.activeElement.blur()")
            self.click("[data-act=tetherDel][data-i='1']")
            time.sleep(0.6)
            self.assertEqual(len(self.d.s["knownWifis"]), 1)
            self.click("[data-mode2=normal]")
            self.assertTrue(b.wait("!document.querySelector('#tetherWifi')", 15))
            self.assertEqual(self.d.s["mode"], "normal")
            self.assertEqual(b.errors, [])
        finally:
            self.d.apply_settings({"mode": "normal", "knownWifis": []})
            time.sleep(1)

    def test_phone_as_source(self):
        """Phone on the USB socket: hint to turn on tethering on Start and Netzwerk, its tile is an internet source; order; LAN socket."""
        b, d = self.b, self.d
        d.s.update({"mode": "tether", "knownWifis": [{"ssid": "Zug", "psk": ""}]})
        orig, roles = d.ports, d.s["ifaceRoles"]
        try:
            d.phones = [{"kind": "android", "name": "Pixel", "iface": "", "id": "1"}]
            self.view = "phone"
            self.open("phone")
            self.assertTrue(b.wait("document.querySelector('main').innerText.includes('USB-Tethering am Handy einschalten')"), "Hinweis auf Start fehlt")
            d.phones[0]["iface"] = "usb1"
            d.source, d.net = "usb1", dict(d.net, state="online")
            d.ports = lambda: orig() + [{"name": "usb1", "kind": "USB", "bus": "usb", "phone": "android", "label": "Android-Handy", "role": "wan", "up": True, "ips": ["192.168.42.5"],
                                         "roleIp": "", "ssid": "", "psk": "", "cloneMac": "", "staError": "", "wireless": False, "driver": "rndis_host", "speed": None, "carrier": True, "apCapable": False}]
            self.tab("ports")
            self.assertTrue(b.wait("document.querySelector('main').innerText.includes('Android-Handy verbunden, online')"))
            tile = b.js("document.querySelector(\".pt[data-port='usb1']\").innerText")
            self.assertIn("Internet holen", tile)
            self.assertNotIn("PC-Netz", tile)
            b.screenshot(os.path.join(self.out, "web_tether_handy_phone.png"))
            b.js("(() => { const s = document.querySelector('[data-order]'); s.value = 'phone,wifi,cable'; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
            time.sleep(0.6)
            self.assertEqual(d.s["uplinkOrder"], ["phone", "wifi", "cable"])
            b.js("document.querySelector('[data-tetheth]').click()")
            time.sleep(1.2)
            self.assertEqual(d.s["ifaceRoles"]["eth0"], {"role": "lan", "ip": "10.10.0.1/24"})
            self.assertEqual(self.squeezed(), [])
            self.assertEqual(b.errors, [])
        finally:
            d.ports, d.phones, d.source = orig, [], None
            d.net = dict(d.net, state="online")
            d.apply_settings({"mode": "normal", "knownWifis": [], "ifaceRoles": roles, "uplinkOrder": ["cable", "phone", "wifi"]})
            time.sleep(1.2)

    def test_rules_page(self):
        """Block a device, times, port forwarding, guest WLAN switch."""
        self.view = "desktop"
        self.open("desktop")
        b = self.b
        self.d.s.update({"deviceRules": [], "portForwards": []})
        self.tab("rules")
        self.check_page("Regeln", "rules")
        self.assertTrue(b.wait("!!document.querySelector('[data-rule$=\":block\"]')"), "keine Geräte")
        mac = b.js("document.querySelector('[data-rule$=\":block\"]').dataset.rule.split(/:(?=[a-z]+$)/)[0]")
        b.js(f"document.querySelector('[data-rule=\"{mac}:block\"]').click()")
        time.sleep(0.8)
        self.assertEqual(self.d.s["deviceRules"][0]["mac"], mac)
        self.assertTrue(self.d.s["deviceRules"][0]["block"])
        self.assertIn(mac, self.d.blocked_macs(self.d.s.get()))
        self.fill(f'[data-rule="{mac}:from"]', "20:00")
        r = self.d.s["deviceRules"][0]
        self.assertEqual((r["from"], r["to"]), ("20:00", "07:00"), "Ende automatisch gesetzt")
        self.fill(f'[data-rule="{mac}:limitMb"]', "500")
        self.assertEqual(self.d.s["deviceRules"][0]["limitMb"], 500)
        self.assertTrue(b.wait("document.querySelector('main').innerText.includes('gesperrt')"))
        self.click(f"[data-act=rRuleDel][data-mac='{mac}']")
        self.assertEqual(self.d.s["deviceRules"], [])
        self.submit("rFwdAdd", {"name": "Server", "proto": "tcp", "port": "2222", "ip": "192.168.49.80", "toPort": "22"})
        self.assertEqual(self.d.s["portForwards"], [{"name": "Server", "proto": "tcp", "port": 2222, "ip": "192.168.49.80", "toPort": 22}])
        self.assertIn("TCP 2222 → 192.168.49.80:22", b.js("document.querySelector('main').innerText"))
        self.submit("rFwdAdd", {"name": "", "proto": "tcp", "port": "80", "ip": "8.8.8.8", "toPort": ""})
        self.assertEqual(len(self.d.s["portForwards"]), 1, "öffentliche Ziel-IP angenommen")
        self.click("[data-act=rFwdDel][data-i='0']")
        self.assertEqual(self.d.s["portForwards"], [])
        self.assertEqual(b.errors, [])

    def test_system_page_and_english(self):
        self.view = "phone"
        self.open("phone")
        b = self.b
        self.tab("system")
        self.check_page("System", "system")
        self.assertTrue(b.js("!!document.querySelector('a[href=\"/api/backup\"]')"))
        self.click("[data-act=rLang][data-lang=en]")
        self.assertTrue(b.wait("document.querySelector('header.top h1')?.textContent === 'System'"))
        nav = b.js("document.querySelector('nav.bottom').innerText")
        for want in ("Home", "Network", "Devices", "More"):
            self.assertIn(want, nav)
        self.assertIn("Backup", b.js("document.querySelector('main').innerText"))
        self.click("nav.bottom [data-tab=ports]")
        self.assertTrue(b.wait("document.querySelector('main').innerText.toLowerCase().includes('internet comes from')"), "Netzwerk nicht übersetzt")
        b.screenshot(os.path.join(self.out, "web_ports_english_phone.png"))
        self.click("[data-tab=more]")
        b.js("localStorage.setItem('pa.lang', 'de')")
        b.call("Page.reload")
        self.assertTrue(b.wait("document.querySelector('nav.bottom')?.innerText.includes('Geräte')"), "zurück auf Deutsch")
        self.assertEqual(b.errors, [])

    def test_mac_clone(self):
        """Uplink with the MAC of a device in the own WLAN (hotel allows one device)."""
        self.ports_page("desktop")
        self.click(".pt[data-port='eth0']")
        self.set_field("eth0", "macmode", "own")
        self.assertIn("MAC-Adresse", self.bar())
        self.assertTrue(self.apply_disabled())
        self.assertTrue(self.b.wait("!!document.querySelector('[data-clonemac]')"), "keine Geräte zum Übernehmen")
        mac = self.b.js("document.querySelector('[data-clonemac]').dataset.clonemac")
        self.click("[data-clonemac]")
        self.assertFalse(self.apply_disabled(), self.bar())
        self.click("[data-act=saveRoles]")
        self.assertTrue(self.b.wait("!document.querySelector('.savebar')"))
        time.sleep(1.2)
        self.assertEqual(self.d.s["ifaceRoles"]["eth0"], {"role": "wan", "mac": mac})
        self.click(".pt[data-port='eth0']")
        self.assertEqual(self.b.js("document.querySelector('[data-rolefield=\"eth0:macmode\"]').value"), "own")
        self.assertEqual(self.b.errors, [])
        self.reset_roles()

    def test_sheet_no_flicker(self):
        """The fade-in of the port sheet and the savebar plays once, not again on every refresh."""
        self.ports_page("phone")
        b = self.b
        self.click(".pt[data-port='wlan1']")
        self.click("[data-setrole='wlan1:sta']")
        self.assertEqual(b.js("document.querySelector('#sheet').style.animationName"), "none",
                         "Sheet blendet nach Rollenwahl erneut ein")
        b.js("document.querySelector('#sheet').__old = 1")
        self.assertTrue(b.wait("!document.querySelector('#sheet').__old", 10), "keine Aktualisierung")
        self.assertEqual(b.js("document.querySelector('#sheet').style.animationName"), "none", "Sheet flackert")
        self.assertEqual(b.js("document.querySelector('.savebar').style.animationName"), "none", "Leiste flackert")
        self.click("[data-act=dropRoles]")
        self.click(".pt[data-port='eth1']")
        self.assertEqual(b.js("document.querySelector('#sheet').style.animationName"), "", "neues Sheet ohne Einblenden")
        self.click(".pt[data-port='eth1']")
        self.assertEqual(b.errors, [])
        self.reset_roles()

    def test_details_stay_open(self):
        """'Angeschlossene USB-Geräte' and 'Technische Details' stay open across refreshes."""
        self.ports_page("phone")
        b = self.b
        self.click("details.usbs summary")
        self.assertTrue(b.js("document.querySelector('details.usbs').open"))
        b.js("document.querySelector('details.usbs').__old = 1")
        self.assertTrue(b.wait("!document.querySelector('details.usbs').__old", 10), "keine Aktualisierung")
        self.assertTrue(b.js("document.querySelector('details.usbs').open"), "USB-Liste klappt wieder zu")
        self.click(".pt[data-port='eth0']")
        self.click("#sheet details.tech summary")
        b.js("document.querySelector('#sheet').__old = 1")
        self.assertTrue(b.wait("!document.querySelector('#sheet').__old", 10), "keine Aktualisierung")
        self.assertTrue(b.js("document.querySelector('#sheet details.tech').open"), "Technische Details klappen zu")
        self.click(".pt[data-port='eth0']")
        self.click("details.usbs summary")
        b.js("document.querySelector('details.usbs').__old = 1")
        self.assertTrue(b.wait("!document.querySelector('details.usbs').__old", 10))
        self.assertFalse(b.js("document.querySelector('details.usbs').open"), "zugeklappt bleibt zu")
        self.assertEqual(b.errors, [])

    def test_roles_move_ap(self):
        """Own WLAN on another stick: the old one is released automatically, no conflict."""
        self.ports_page()
        self.click(".pt[data-port='wlan1']")
        self.click("[data-setrole='wlan1:ap']")
        self.assertNotIn("Nur ein eigenes WLAN", self.bar())
        self.assertFalse(self.apply_disabled(), self.bar())
        self.click("[data-act=saveRoles]")
        self.assertTrue(self.b.wait("!document.querySelector('.savebar')"))
        time.sleep(1.2)
        r = self.d.s["ifaceRoles"]
        self.assertEqual(r.get("wlan1"), {"role": "ap"})
        self.assertNotIn("wlan0", r)
        self.reset_roles()

    def test_roles_unplugged_port(self):
        """A port with a saved role that is not plugged in is shown (not silently waited for) and can be removed."""
        self.reset_roles({**BASE_ROLES, "wlan7": {"role": "sta", "ssid": "Alt", "psk": ""}})
        self.ports_page()
        self.assertTrue(self.b.wait("!!document.querySelector('.pt[data-port=wlan7]')"), "nicht eingesteckter Anschluss fehlt")
        self.assertIn("nicht eingesteckt", self.b.js("document.querySelector('.pt[data-port=wlan7]').textContent"))
        self.assertEqual(self.squeezed(), [])
        self.b.screenshot(os.path.join(self.out, "web_ports_unplugged_desktop.png"))
        self.click(".pt[data-port='wlan7']")
        self.assertEqual(self.b.errors, [])
        self.click("[data-setrole='wlan7:auto']")
        self.click("[data-act=saveRoles]")
        self.assertTrue(self.b.wait("!document.querySelector('.savebar')"))
        time.sleep(1.2)
        self.assertNotIn("wlan7", self.d.s["ifaceRoles"])
        self.assertEqual(self.d.s["ifaceRoles"], BASE_ROLES)
        self.assertEqual(self.b.errors, [])

    def test_search_and_usb_warning(self):
        """'Neu suchen' runs without errors; a USB power problem is shown on the Netzwerk page."""
        from pocketapd import netinfo
        orig = netinfo.usb_problems
        netinfo.usb_problems = lambda text, now=None: [{"kind": "power", "title": "USB: zu wenig Strom", "text": "Anschluss abgeschaltet."},
                                                       {"kind": "stick", "title": "WLAN-Stick antwortet nicht", "text": "Aus- und wieder einstecken."}]
        try:
            self.ports_page("phone")
            self.assertTrue(self.b.wait("!!document.querySelector('.warnbox')"), "USB-Warnung fehlt")
            self.assertIn("zu wenig Strom", self.b.js("document.querySelector('.warnbox').textContent"))
            self.assertIn("WLAN-Stick antwortet nicht", self.b.js("document.querySelectorAll('.warnbox')[1].textContent"))
            self.click("[data-act=reloadPorts]")
            self.assertTrue(self.b.wait("document.querySelectorAll('.pt[data-port]').length >= 3"))
            self.assertEqual(self.squeezed(), [])
            self.assertEqual(self.b.errors, [])
        finally:
            netinfo.usb_problems = orig

    def test_more_back_button(self):
        """Pages behind 'Mehr' have a back button to the list (phone)."""
        self.view = "phone"
        self.open("phone")
        self.tab("log")
        self.click("header.top .back")
        self.assertTrue(self.b.wait("!!document.querySelector('.morelist')"), "Zurück führt nicht zu Mehr")
        self.assertEqual(self.b.errors, [])

    def test_wizard_save_once(self):
        """First setup: the assistant opens by itself once, saving marks the setup done and it stays closed."""
        self.d.apply_settings({"setupDone": False})
        try:
            self.view = "desktop"
            self.b.size(*VIEWS["desktop"])
            self.b.call("Page.navigate", url=self.base)
            self.b.js("sessionStorage.clear()")
            self.open("desktop")
            self.assertTrue(self.b.wait("!!document.querySelector('[data-act=wizSave]')"), "Assistent öffnet nicht")
            self.click("[data-act=wizSave]")
            self.assertTrue(self.b.wait("document.querySelector('header.top h1')?.textContent === 'Start'"), "nach Speichern nicht auf Start")
            time.sleep(1.5)
            self.assertTrue(self.d.s["setupDone"])
            self.b.call("Page.reload")
            time.sleep(1.5)
            self.assertFalse(self.b.js("!!document.querySelector('[data-act=wizSave]')"), "Assistent öffnet wieder")
            self.assertEqual(self.b.errors, [])
        finally:
            self.d.apply_settings({"setupDone": True})
            self.reset_roles()

    def test_speedtest(self):
        """Speed test in 'Mehr': this device <-> PocketAP measured in the browser, internet test from PocketAP."""
        from pocketapd import hwinfo
        orig = hwinfo.internet_speed
        hwinfo.internet_speed = lambda: {"down": 93.5, "up": 41.2, "ping": 12.0}
        try:
            for view in VIEWS:
                with self.subTest(view=view):
                    self.view = view
                    self.open(view)
                    self.tab("speed")
                    self.click("[data-act=speedLocal]")
                    self.assertTrue(self.b.wait("!document.querySelector('[data-act=speedLocal]').disabled", 30), "Test endet nicht")
                    vals = self.b.js("[...document.querySelectorAll('.gauge .gv b')].slice(0, 3).map(e => e.textContent)")
                    self.assertTrue(all(v not in ("–", "0.0") for v in vals), f"keine Messwerte: {vals}")
                    self.click("[data-act=speedNet]")
                    self.assertTrue(self.b.wait("document.querySelectorAll('.gauge .gv b')[3]?.textContent === '93.5'"), "Internet-Test")
                    self.assertEqual(self.squeezed(), [])
                    self.assertFalse(self.b.js("document.documentElement.scrollWidth > innerWidth + 1"))
                    self.b.screenshot(os.path.join(self.out, f"web_speed_done_{view}.png"))
                    self.assertEqual(self.b.errors, [])
        finally:
            hwinfo.internet_speed = orig

    def test_hardware_page(self):
        def go(view):
            self.open(view)
            self.tab("hw")
            self.check_page("Hardware", "hw")
            text = self.b.js("document.querySelector('main').innerText")
            for want in ("BeagleBone Black", "Prozessor", "48.5 °C", "Arbeitsspeicher", "80 MHz breit", "433.3", "Anschlüsse"):
                self.assertIn(want, text)
            time.sleep(3)   # second sample: traffic per port
            self.assertIn("Mbit/s", self.b.js("document.querySelector('main').innerText"))
            self.assertEqual(self.b.errors, [])
        self.run_views(go)
