"""Command line "pocketap": real program against a running (simulated) service over the local socket."""
import json
import os
import pty
import re
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from pocketapd import cli, daemon, web
from pocketapd.runner import SimRunner
from pocketapd.settings import Settings

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ROLES = {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}}
PW = "geheim-9876"


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.d = self.tmp.name
        os.makedirs(f"{d}/share/Ferien")
        s = Settings(f"{d}/settings.json")
        s.update({"shareDir": f"{d}/share", "adminPassword": "admin12345", "rnsEnabled": False, "ifaceRoles": ROLES})
        self.r = SimRunner(daemon.demo_answers())
        self.dm = daemon.Daemon(s, self.r, f"{d}/run", f"{d}/state", "", restart=lambda: None)
        self.dm.start()
        self.sock = f"{d}/run/control.sock"
        self.srv = web.serve_control(self.dm, self.sock)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.dm.stop()
        self.tmp.cleanup()

    def env(self):
        return dict(os.environ, PYTHONPATH=ROOT, POCKETAP_SOCKET=self.sock, LC_ALL="C.UTF-8")

    def run_(self, *args, inp="", code=0):
        p = subprocess.run([sys.executable, "-m", "pocketapd.cli", *args], input=inp, capture_output=True, text=True, env=self.env(), timeout=60)
        self.assertEqual(p.returncode, code, (args, p.stdout, p.stderr))
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout

    def js(self, *args, **kw):
        return json.loads(self.run_(*args, "--json", **kw))

    # ------------------------------------------------------------ reading
    def test_status(self):
        out = self.run_("status")
        self.assertIn("läuft", out)
        self.assertIn("http://192.168.7.2:8080", out)
        self.assertEqual(self.js("status")["state"], "RUNNING")
        self.dm.stop()
        self.assertIn("gestoppt", self.run_("status", code=1))

    def test_every_page_of_the_web_gui(self):
        for c in (["ports"], ["devices"], ["hardware"], ["usage"], ["packages"], ["users", "list"], ["vpn", "status"], ["files", "ls"], ["setup"],
                  ["sites", "list"], ["security", "--check"], ["wifi", "known"], ["wifi", "scan", "--iface", "wlan1"], ["settings", "get"], ["logs"]):
            with self.subTest(c=c):
                self.run_(*c)
                if c != ["logs"]:
                    self.js(*c)
        self.assertEqual(self.js("api", "GET", "/api/info")["platform"], "linux")

    def test_every_api_function_can_be_reached(self):
        """New functions of the web GUI must also come to the command line."""
        with open(os.path.join(ROOT, "pocketapd", "cli.py")) as f:
            src = f.read()
        left = {"/api/login", "/api/logout", "/api/me", "/api/me/password", "/api/chat/signup",       # login of the browser
                "/api/speed/ping", "/api/speed/down", "/api/speed/up",                                # browser <-> PocketAP
                "/api/scan", "/api/devices/probe", "/api/time"}                                       # with: pocketap api
        for n in dir(web.Handler):
            m = re.match(r"api_(get|post|put|delete)_(.+)", n)
            if m:
                url = "/api/" + m.group(2).replace("_", "/")
                if url not in left and not url.startswith("/api/mesh/"):
                    self.assertIn(url, src, f"{n} fehlt in der Kommandozeile")

    def test_help_everywhere(self):
        """--help for every command, without a running service."""
        self.assertIn("wifi", self.run_("--help"))
        todo, n = [([], cli.parser())], 0
        while todo:
            path, p = todo.pop()
            for a in p._subparsers._group_actions if p._subparsers else []:
                for name, sp in a.choices.items():
                    todo.append((path + [name], sp))
            self.assertTrue(p.description, path)
            self.assertIn("usage: pocketap", p.format_help())
            n += 1
        self.assertGreater(n, 50)
        self.assertIn("Passwort", self.run_("wifi", "connect", "--help"))

    # ------------------------------------------------------------ exit codes
    def test_exit_codes(self):
        self.run_("gibtsnicht", code=2)
        self.run_("role", "eth9", "lan", code=2)
        self.run_("role", "eth0", "ap", code=2)
        self.run_("settings", "get", "gibtsnicht", code=2)
        self.run_("settings", "set", "webPort", "abc", code=2)
        self.run_("settings", "set", "webPort", "99999999", code=1)
        self.run_("role", "eth1", "lan", "--ip", "8.8.8.8/24", code=1)
        self.assertEqual(self.js("wifi", "forget", "Nirgends", code=1)["code"], 1)

    def test_service_not_running(self):
        self.sock = f"{self.d}/keiner.sock"
        self.assertIn("läuft nicht", self.js("status", code=3)["error"])
        s = socket.socket(socket.AF_UNIX)
        s.bind(self.sock)      # file left behind by a crash
        s.close()
        self.run_("ports", code=3)

    # ------------------------------------------------------------ ports
    def test_role(self):
        self.assertEqual(self.js("role", "eth1", "lan"), {"port": "eth1", "role": "lan", "ip": "10.10.0.1/24"})
        self.assertEqual(self.dm.s["ifaceRoles"]["eth1"], {"role": "lan", "ip": "10.10.0.1/24"})
        self.run_("role", "eth1", "lan", "--ip", "10.20.0.1/24")
        self.assertEqual(self.dm.s["ifaceRoles"]["eth1"]["ip"], "10.20.0.1/24")
        self.run_("role", "wlan1", "ap")
        self.assertNotIn("wlan0", self.dm.s["ifaceRoles"], "nur ein eigenes WLAN")
        self.assertEqual(self.dm.ap.iface, "wlan1")
        self.run_("role", "wlan1", "auto")
        self.assertNotIn("wlan1", self.dm.s["ifaceRoles"])
        self.assertEqual(self.dm.s["ifaceRoles"]["usb0"], ROLES["usb0"], "andere Anschlüsse unverändert")
        self.run_("role", "eth1", "off")
        self.assertEqual(self.dm.state, "RUNNING")

    # ------------------------------------------------------------ Wi-Fi
    def links(self, ssid, after=1.0, iface="wlan1"):
        """The simulated stick is connected a moment after the command."""
        orig = self.dm.ports
        t0 = []

        def ports():
            ps = orig()
            for p in ps:
                if p["name"] == iface and p["role"] == "sta":
                    t0.append(time.time())
                    if time.time() - t0[0] > after:
                        p["link"] = {"ssid": ssid, "signal": -50}
            return ps
        self.dm.ports = ports

    def test_wifi_connect(self):
        self.links("Hotel")
        d = self.js("wifi", "connect", "Hotel", "--iface", "wlan1", inp=PW + "\n")
        self.assertEqual((d["connected"], d["ssid"]), (True, "Hotel"))
        self.assertEqual(self.dm.s["ifaceRoles"]["wlan1"], {"role": "sta", "ssid": "Hotel", "psk": PW})
        self.assertNotIn(PW, "\n".join(self.dm.logs))
        self.assertIn("Hotel", self.run_("wifi", "known"))
        # again: the saved password is used
        self.run_("wifi", "connect", "Hotel")
        self.run_("wifi", "disconnect")
        self.assertEqual(self.dm.s["ifaceRoles"]["wlan1"], {"role": "off"})
        self.run_("wifi", "disconnect", code=1)
        self.run_("wifi", "forget", "Hotel")
        self.assertEqual(self.dm.s["knownWifis"], [])

    def test_wrong_wifi_password(self):
        t = threading.Timer(1.5, lambda: self.dm.sta.problem.update(wlan1="password"))
        t.start()
        self.assertIn("Passwort falsch", self.js("wifi", "connect", "Hotel", "--iface", "wlan1", inp=PW + "\n", code=4)["error"])
        # corrected: the old message does not count any more
        self.links("Hotel")
        self.run_("wifi", "connect", "Hotel", "--ask", inp="richtig-123\n")

    def test_wifi_not_found_and_bad_input(self):
        self.run_("wifi", "connect", "Weg", "--iface", "wlan1", "--timeout", "2", inp=PW + "\n", code=5)
        self.run_("wifi", "connect", "Weg", "--iface", "eth0", inp=PW + "\n", code=2)
        self.run_("wifi", "connect", "Kurz", "--iface", "wlan1", inp="kurz\n", code=2)

    def test_own_wlan_is_not_cut_without_asking(self):
        self.run_("wifi", "connect", "Hotel", "--iface", "wlan0", inp=PW + "\n", code=2)
        self.assertEqual(self.dm.s["ifaceRoles"]["wlan0"]["role"], "ap")

    def test_mode_tether(self):
        self.assertEqual(self.js("mode")["mode"], "normal")
        self.assertEqual(self.js("mode", "tether"), {"mode": "tether", "lowPower": True, "uplinkOrder": ["cable", "phone", "wifi"]})
        self.assertEqual([n.iface for n in self.dm.ap.nets], ["usb0"])
        self.assertIn("keine – verbinden mit", self.run_("mode"))
        out = self.run_("status")
        self.assertIn("kein WLAN gewählt", out)
        self.assertIn("noch kein Internet", out)
        # connect: the simulated wpa_supplicant is connected at once
        self.r.answers[f"wpa_cli -p {self.d}/run/wpa -i wlan0 status"] = (0, "ssid=Hotel\nwpa_state=COMPLETED\n")
        self.links("Hotel", iface="wlan0")
        d = self.js("wifi", "connect", "Hotel", inp=PW + "\n")
        self.assertTrue(d["connected"])
        self.assertEqual(self.dm.s["knownWifis"], [{"ssid": "Hotel", "psk": PW}])
        self.assertEqual(self.dm.s["ifaceRoles"], ROLES, "gespeicherte Rollen unverändert")
        self.assertNotIn(PW, "\n".join(self.dm.logs))
        self.assertEqual(self.js("mode", "--order", "Handy,WLAN,Kabel")["uplinkOrder"], ["phone", "wifi", "cable"])
        self.run_("mode", "--order", "handy", code=2)
        self.assertEqual(self.js("role", "eth0", "lan")["ip"], "10.10.0.1/24")
        self.assertEqual([n.iface for n in self.dm.ap.nets], ["eth0", "usb0"])
        self.run_("role", "eth0", "auto")
        self.assertEqual([n.iface for n in self.dm.ap.nets], ["usb0"])
        self.dm.s.update({"ifaceRoles": ROLES})
        self.dm.phones = [{"kind": "android", "name": "Pixel", "iface": "", "id": "1"}]
        self.assertIn("USB-Tethering am Handy einschalten", self.run_("status"))
        self.dm.phones = []
        for c in (["role", "wlan0", "ap"], ["wifi", "disconnect"]):
            self.assertIn("mode normal", self.js(*c, code=2)["error"])
        self.assertFalse(self.js("mode", "--low-power", "off")["lowPower"])
        self.run_("mode", "normal")
        self.assertEqual(self.dm.ap.iface, "wlan0")
        self.run_("mode", "quatsch", code=2)

    def test_login_page(self):
        self.assertIn("Keine Anmeldung", self.run_("login"))
        self.dm.net = {"state": "captive", "portal": "https://login.wifionice.de/", "checked": 0, "since": 0, "ssid": "WIFIonICE"}
        out = self.run_("status")
        self.assertIn("Anmeldung im WLAN ‚WIFIonICE‘ nötig. Öffne http://neverssl.com", out)
        self.dm.ap.gate = True
        self.assertEqual(self.js("login")["url"], "http://neverssl.com")
        self.assertGreater(self.dm.login_until, time.monotonic())

    # ------------------------------------------------------------ passwords
    def test_passwords_never_shown_or_accepted_as_argument(self):
        self.dm.s.update({"passphrase": PW, "ifaceRoles": dict(ROLES, wlan1={"role": "sta", "ssid": "Hotel", "psk": PW}),
                          "knownWifis": [{"ssid": "Hotel", "psk": PW}]})
        for c in (["settings", "get"], ["settings", "get", "passphrase"], ["settings", "get", "ifaceRoles"], ["ports"], ["status"], ["wifi", "known"],
                  ["api", "GET", "/api/settings"], ["sites", "list"], ["setup"]):
            self.assertNotIn(PW, self.run_(*c), c)
            self.assertNotIn(PW, self.run_(*c, "--json"), c)
        self.assertEqual(self.run_("settings", "get", "passphrase", "--show-secrets").strip(), PW)
        self.run_("settings", "set", "passphrase", "neues-pw-123", code=2)
        self.run_("settings", "set", "knownWifis", json.dumps([{"ssid": "A", "psk": PW}]), code=2)
        self.assertEqual(self.dm.s["passphrase"], PW)
        self.run_("settings", "set", "passphrase", inp="neues-pw-123\n")
        self.assertEqual(self.dm.s["passphrase"], "neues-pw-123")
        self.run_("settings", "set", "knownWifis", "-", inp=json.dumps([{"ssid": "A", "psk": PW}]))
        self.assertNotIn("neues-pw-123", "\n".join(self.dm.logs))

    def terminal(self, args, answers):
        """Runs the command on a real terminal (like SSH or a serial console): [(wait for, type)]."""
        pid, fd = pty.fork()
        if pid == 0:
            os.execve(sys.executable, [sys.executable, "-m", "pocketapd.cli", *args], dict(self.env(), TERM="vt100"))
        out, end, todo = b"", time.time() + 40, list(answers)
        while time.time() < end:
            if select.select([fd], [], [], 0.2)[0]:
                try:
                    b = os.read(fd, 4096)
                except OSError:
                    break
                if not b:
                    break
                out += b
            if todo and todo[0][0].encode() in out:
                time.sleep(0.2)
                os.write(fd, todo.pop(0)[1].encode() + b"\n")
        os.close(fd)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), out.decode()

    def test_hidden_input_on_a_terminal(self):
        self.links("Hotel")
        code, out = self.terminal(["wifi", "connect", "Hotel", "--iface", "wlan1"], [("Passwort für „Hotel“", PW)])
        self.assertEqual(code, 0, out)
        self.assertNotIn(PW, out)
        self.assertIn("Verbunden", out)
        self.assertEqual(self.dm.s["ifaceRoles"]["wlan1"]["psk"], PW)
        code, out = self.terminal(["users", "add", "max", "--display", "Max Mustermann"], [("Passwort für max", "max-pass12"), ("Nochmals", "max-pass12")])
        self.assertEqual(code, 0, out)
        self.assertNotIn("max-pass12", out)
        self.assertTrue(self.dm.s.check_user("max", "max-pass12"))
        code, out = self.terminal(["users", "passwd", "max"], [("Passwort für max", "neu-pass123"), ("Nochmals", "anders-123")])
        self.assertEqual(code, 1)
        self.assertTrue(self.dm.s.check_user("max", "max-pass12"))
        code, out = self.terminal(["stop"], [("[j/N]", "n")])
        self.assertEqual((code, self.dm.state), (1, "RUNNING"))

    def test_foreign_names_cannot_control_the_terminal(self):
        self.assertEqual(cli.clean("Hotel\x1b[2J\x9b31m\u202e"), "Hotel?[2J?31m?")
        self.dm.log("WLAN \x1b]0;boese\x07 gefunden")
        self.assertNotIn("\x1b", self.run_("logs"))

    # ------------------------------------------------------------ start, stop, log, settings
    def test_start_stop(self):
        self.run_("stop", code=2)              # script without --yes
        self.assertEqual(self.dm.state, "RUNNING")
        self.assertEqual(self.js("stop", "--yes"), {"state": "STOPPED"})
        self.assertEqual(self.js("start"), {"state": "RUNNING"})
        self.run_("start")

    def test_logs_follow(self):
        p = subprocess.Popen([sys.executable, "-m", "pocketapd.cli", "logs", "-f", "-n", "1", "--interval", "0.2"], stdout=subprocess.PIPE, text=True, env=self.env())
        try:
            p.stdout.readline()
            for i in range(3):
                self.dm.log("gleiche Meldung")
            self.dm.log("letzte Meldung")
            got = [p.stdout.readline() for _ in range(4)]
            self.assertEqual([x.split(" ", 1)[1].strip() for x in got], ["gleiche Meldung"] * 3 + ["letzte Meldung"])
            p.send_signal(signal.SIGINT)
            self.assertEqual(p.wait(10), 0)
        finally:
            p.kill()
            p.stdout.close()
            p.wait()
        self.assertEqual(cli.new_lines(["a", "b", "c"], ["b", "c", "d", "e"]), ["d", "e"])
        self.assertEqual(cli.new_lines(["a"], ["x", "y"]), ["x", "y"], "Dienst neu gestartet")
        self.assertEqual(cli.new_lines(["a", "b"], ["a", "b"]), [])

    def test_settings(self):
        self.run_("settings", "set", "ssid", "Reise WLAN")
        self.assertEqual(self.run_("settings", "get", "ssid").strip(), "Reise WLAN")
        self.run_("settings", "set", "blocking", "off")
        self.assertIs(self.dm.s["blocking"], False)
        self.run_("settings", "set", "dataLimitMb", "500")
        self.assertEqual(self.js("settings", "get", "dataLimitMb"), {"dataLimitMb": 500})
        self.assertFalse(self.js("settings", "set", "dataLimitMb", "500")["changed"])
        self.run_("settings", "set", "users", "[]", code=2)

    # ------------------------------------------------------------ files, backup, update
    def test_files_and_backup(self):
        f = f"{self.d}/brief ü.txt"
        with open(f, "w") as h:
            h.write("hallo")
        self.run_("files", "put", f, "Ferien")
        self.assertIn("brief ü.txt", self.run_("files", "ls", "Ferien"))
        self.run_("files", "get", "Ferien/brief ü.txt", f"{self.d}/zurueck")
        with open(f"{self.d}/zurueck") as h:
            self.assertEqual(h.read(), "hallo")
        self.run_("files", "rm", "Ferien/brief ü.txt", "--yes")
        self.run_("files", "get", "../settings.json", f"{self.d}/x", code=1)
        b = f"{self.d}/sicherung.json"
        self.run_("backup", b)
        self.assertEqual(os.stat(b).st_mode & 0o777, 0o600)
        self.run_("backup", b, code=2)          # never overwrites
        self.run_("settings", "set", "ssid", "Anders")
        self.run_("restore", b, "--yes")
        self.assertEqual(self.dm.s["ssid"], "PocketAP")

    def test_update_from_file(self):
        f = f"{self.d}/x.deb"
        with open(f, "wb") as h:
            h.write(b"kein paket")
        self.assertIn("keine .deb", self.js("update", "install", f, "--yes", code=1)["error"])
        self.run_("update", "install", f"{self.d}/fehlt.deb", code=2)
        done = []
        self.dm.check_upload = lambda: {"version": "99.0.0", "installed": "0.9.0", "older": False}

        def install(older=False):
            done.append(older)
            self.dm.update = {"state": "failed", "error": "Test"}
            return {"version": "99.0.0"}
        self.dm.install_upload = install
        self.run_("update", "install", f, code=2)      # script without --yes: only checked
        self.assertEqual(done, [])
        self.assertIn("Test", self.js("update", "install", f, "--yes", code=1)["error"])
        self.assertEqual(done, [False])

    # ------------------------------------------------------------ access
    def test_socket_is_only_for_root(self):
        self.assertEqual(os.stat(self.sock).st_mode & 0o777, 0o600)
        if os.geteuid() != 0:
            self.skipTest("nur als root prüfbar")
        os.chmod(self.sock, 0o666)              # even if the file were open to all
        for x in (self.d, f"{self.d}/run"):
            os.chmod(x, 0o755)
        code = ("import socket,os;os.setuid(65534);s=socket.socket(socket.AF_UNIX);s.connect(%r);"
                "s.sendall(b'GET /api/settings HTTP/1.0\\r\\n\\r\\n');print(len(s.recv(100)))" % self.sock)
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertIn(p.stdout.strip(), ("0", ""), p.stderr)

    def test_web_login_is_unchanged(self):
        """The local socket gives no rights to the web GUI."""
        import urllib.error
        import urllib.request
        srv = web.serve(self.dm, 0, "::1")
        try:
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(f"http://[::1]:{srv.server_port}/api/settings")
            self.assertEqual(e.exception.code, 401)
            e.exception.close()
        finally:
            srv.shutdown()
            srv.server_close()


class WithoutWebGuiTest(unittest.TestCase):
    def test_port_taken(self):
        """Another program has the port of the web GUI: PocketAP runs, "pocketap" works, the web GUI comes later."""
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_INET6) as s:
            s.bind(("::", 0))
            s.listen(1)
            port = s.getsockname()[1]
            env = dict(os.environ, PYTHONPATH=ROOT, POCKETAP_SOCKET=f"{d}/run/control.sock", LC_ALL="C.UTF-8")
            Settings(f"{d}/s.json").update({"rnsEnabled": False})
            p = subprocess.Popen([sys.executable, "-m", "pocketapd", "--demo", "--config", f"{d}/s.json", "--state", f"{d}/st", "--run", f"{d}/run",
                                  "--port", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
            try:
                for _ in range(60):
                    c = subprocess.run([sys.executable, "-m", "pocketapd.cli", "status"], capture_output=True, text=True, env=env)
                    if c.returncode == 0:
                        break
                    time.sleep(0.3)
                self.assertEqual(c.returncode, 0, c.stderr)
                c = subprocess.run([sys.executable, "-m", "pocketapd.cli", "logs"], capture_output=True, text=True, env=env)
                self.assertIn(f"Port {port} geht nicht", c.stdout)
            finally:
                p.terminate()
                p.wait(20)
