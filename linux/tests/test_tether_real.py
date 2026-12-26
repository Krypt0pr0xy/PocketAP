"""The whole way of the mode "WLAN -> USB" in three network namespaces:
PC -- usb0 -- board (PocketAP with real dnsmasq and firewall) -- wlan7 -- foreign WLAN with a login page.

Changes nothing on the machine that runs the test: all network settings are inside the namespaces, all files in a
temporary folder, no DHCP client that could write /etc/resolv.conf (the PC only asks in test mode, the board gets a
script), power saving off (it would change the processor clock), and only processes started here are ended."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
BOARD = '''
import signal, sys, threading, time
from pocketapd import daemon, netinfo, runner, web
from pocketapd.settings import Settings
d = sys.argv[1]
netinfo.wifi_ifaces = lambda *a: ["wlan7"]
read = runner.Runner.read
runner.Runner.read = lambda s, p, x="": "DEVTYPE=gadget\\n" if p.endswith("usb0/uevent") else read(s, p, x)
daemon.Daemon.set_clock = lambda *a: False
s = Settings(d + "/s.json")
s.update({"mode": "tether", "lowPower": False, "knownWifis": [{"ssid": "WIFIonICE", "psk": ""}], "smbEnabled": False,
          "rnsEnabled": False, "ledStatus": False, "autoUpdate": False, "shareDir": d + "/share", "blocking": False})
s.update({"ifaceRoles": {"eth0": {"role": "lan", "ip": "10.10.0.1/24"}}})
import os
daemon.Daemon.find_phones = staticmethod(lambda: [{"kind": "android", "name": "Pixel", "iface": "usb1" if os.path.exists(d + "/tethering") else "", "id": "1-1/5"}]
                                         if os.path.exists(d + "/handy") else [])
dm = daemon.Daemon(s, runner.Runner(), d + "/run", d + "/state", d)
web.serve_control(dm, d + "/run/control.sock")
end = threading.Event()
signal.signal(signal.SIGTERM, lambda *a: end.set())
dm.start()
for f in (dm.loop, dm.net_loop):
    threading.Thread(target=f, daemon=True).start()
end.wait()
dm._stop.set()
dm.stop()
'''
WLAN = '''
import http.server, os, sys
f = sys.argv[1]
class H(http.server.BaseHTTPRequestHandler):
    def answer(self, code, body, **h):
        self.send_response(code)
        for k, v in h.items(): self.send_header(k, v)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/bestaetigen": open(f, "w").close()
        if os.path.exists(f): self.answer(200, b"<title>NeverSSL</title> von " + self.client_address[0].encode())
        else: self.answer(302, b"", Location="https://login.wifionice.de/")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer((sys.argv[2], 80), H).serve_forever()
'''
# the DHCP client of the board: a fixed address of the foreign WLAN
DHCP = '''for i in "$@"; do :; done
case $i in wlan7) n=172.16.0; m=1003;; *) n=192.168.42; m=1004;; esac
case "$*" in
  *-U*) echo "domain_name_servers='$n.1'";;
  *-k*) ip addr flush dev $i;;
  *) ip addr replace $n.55/24 dev $i; ip route replace default via $n.1 dev $i metric $m;;
esac'''
STUBS = {"wpa_supplicant": "exec sleep 600", "dhcpcd": DHCP, "dmesg": "exit 0", "iw": "exit 0", "rfkill": "exit 0",
         **{n: "exit 1" for n in ("systemctl", "nmcli", "networkctl", "timedatectl", "resolvectl", "NetworkManager", "hwclock", "date")}}


@unittest.skipUnless(os.geteuid() == 0 and all(shutil.which(x) for x in ("dnsmasq", "dhcpcd", "nft", "curl", "ip")), "root, dnsmasq, dhcpcd, nft, curl nötig")
class TetherEndToEndTest(unittest.TestCase):
    def sh(self, cmd, ns, timeout=60):
        p = subprocess.run(["ip", "netns", "exec", ns, "sh", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout + p.stderr

    def spawn(self, ns, args, name, **env):
        with open(f"{self.d}/{name}.log", "wb") as f:
            p = subprocess.Popen(["ip", "netns", "exec", ns, *args], stdout=f, stderr=f, env=dict(os.environ, **env))

        def end():
            p.terminate()
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.addCleanup(end)

    def setUp(self):
        self.pc, self.board, self.wlan, self.phone, self.lan = (f"{x}{os.getpid()}" for x in ("paPC", "paBB", "paWL", "paPH", "paLA"))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.d = self.tmp.name
        for n in (self.pc, self.board, self.wlan, self.phone, self.lan):
            if subprocess.run(["ip", "netns", "add", n], capture_output=True).returncode:
                self.skipTest("keine Netz-Namensräume")
            self.addCleanup(subprocess.run, ["ip", "netns", "del", n], capture_output=True)
        for a, b, other in (("usb0", "pc0", self.pc), ("wlan7", "ap0", self.wlan), ("usb1", "rn0", self.phone), ("eth0", "lan0", self.lan)):
            subprocess.run(["ip", "link", "add", a, "netns", self.board, "type", "veth", "peer", "name", b, "netns", other], check=True)
        self.sh("ip link set lo up", self.board)
        self.sh("ip addr add 172.16.0.1/24 dev ap0; ip link set ap0 up", self.wlan)
        self.sh("ip addr add 192.168.42.1/24 dev rn0; ip link set rn0 up", self.phone)
        self.sh("ip link set pc0 up", self.pc)
        self.sh("ip link set lan0 up", self.lan)
        for x in ("bin", "share"):
            os.makedirs(f"{d}/{x}")
        for name, text in dict(STUBS, wpa_cli=f"cat {d}/wpa-state 2>/dev/null || echo wpa_state=SCANNING").items():
            with open(f"{d}/bin/{name}", "w") as f:
                f.write(f"#!/bin/sh\n{text}\n")
            os.chmod(f"{d}/bin/{name}", 0o755)
        self.ok = f"{d}/angemeldet"
        self.spawn(self.wlan, ["dnsmasq", "-k", "-C", "/dev/null", "--interface=ap0", "--bind-interfaces", "--no-resolv", "--no-hosts",
                               "--address=/neverssl.com/172.16.0.1", f"--pid-file={d}/wl.pid"], "wlan")
        self.spawn(self.wlan, [sys.executable, "-c", WLAN, self.ok, "172.16.0.1"], "http")
        open(f"{d}/immer", "w").close()
        self.spawn(self.phone, ["dnsmasq", "-k", "-C", "/dev/null", "--interface=rn0", "--bind-interfaces", "--no-resolv", "--no-hosts",
                                "--address=/neverssl.com/192.168.42.1", f"--pid-file={d}/ph.pid"], "phone")
        self.spawn(self.phone, [sys.executable, "-c", WLAN, f"{d}/immer", "192.168.42.1"], "http2")
        self.spawn(self.board, [sys.executable, "-c", BOARD, d], "board", PYTHONPATH=ROOT, PATH=f"{d}/bin:{os.environ['PATH']}")

    def cli(self, *args):
        p = subprocess.run([sys.executable, "-m", "pocketapd.cli", *args, "--json"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PYTHONPATH=ROOT, POCKETAP_SOCKET=f"{self.d}/run/control.sock"))
        return json.loads(p.stdout or "{}")

    def until(self, what, f, seconds=60):
        end = time.time() + seconds
        while time.time() < end:
            v = f()
            if v:
                return v
            time.sleep(1)
        with open(f"{self.d}/board.log") as h:
            self.fail(f"{what}\n{h.read()[-3000:]}\n{self.cli('status')}")

    def lease(self, ns=None, port="pc0"):
        """What the DHCP server offers the PC now (test mode: configures nothing)."""
        out = self.sh(f"dhcpcd -4 -T -t 10 {port}", ns or self.pc)[1]
        return {k[4:]: v.strip("'") for k, _, v in (l.partition("=") for l in out.splitlines()) if k.startswith("new_")}

    def state(self):
        return (self.cli("status").get("wifi") or {}).get("state")

    def test_laptop_gets_internet_through_the_board(self):
        # 1. no WLAN in range: the PC has an address and nothing that could disturb its own internet
        self.until("PocketAP startet nicht", lambda: self.state() == "search")
        d = self.lease()
        self.assertTrue(d["ip_address"].startswith("192.168.7."), d)
        self.assertNotIn("routers", d)
        self.assertNotIn("domain_name_servers", d)
        # 2. WLAN found, login page in front
        with open(f"{self.d}/wpa-state", "w") as f:
            f.write("ssid=WIFIonICE\nwpa_state=COMPLETED\n")
        self.until("Anmeldeseite nicht erkannt", lambda: self.state() == "captive")
        self.assertEqual(self.cli("status")["net"]["ssid"], "WIFIonICE")
        self.assertNotIn("routers", self.lease(), "Gateway erst nach „Jetzt anmelden“")
        # 3. the user wants to log in: router and DNS for the PC, the page is reachable, nothing is confirmed by itself
        self.assertEqual(self.cli("login")["url"], "http://neverssl.com")
        d = self.until("kein Gateway zum Anmelden", lambda: next((x for x in [self.lease()] if x.get("routers") == "192.168.7.2"), None), 20)
        self.assertEqual(d["domain_name_servers"], "192.168.7.2")
        self.sh(f"ip addr replace {d['ip_address']}/24 dev pc0; ip route replace default via {d['routers']}", self.pc)
        dns = subprocess.run(["ip", "netns", "exec", self.pc, sys.executable, "-c",
                              "from pocketapd import netcheck; print(netcheck.dns_query('192.168.7.2', 'neverssl.com'))"],
                             capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=ROOT)).stdout
        self.assertIn("172.16.0.1", dns, "der PC bekommt die Antworten des WLAN-DNS")

        def page(path="/"):
            return self.sh(f"curl -s -m 5 -i --resolve neverssl.com:80:172.16.0.1 http://neverssl.com{path}", self.pc)[1]
        self.assertIn("login.wifionice.de", page())
        self.assertFalse(os.path.exists(self.ok))
        # 4. confirmed: online by itself, traffic goes through the NAT of the board
        self.assertIn("NeverSSL", page("/bestaetigen"))
        self.until("nicht online nach der Anmeldung", lambda: self.state() == "online", 25)
        self.assertRegex(page(), re.escape("NeverSSL</title> von 172.16.0.55"))
        self.assertEqual(self.lease()["routers"], "192.168.7.2")
        # 5. login has run out
        os.remove(self.ok)
        self.cli("internet")
        self.until("abgelaufene Anmeldung nicht erkannt", lambda: self.state() == "captive", 15)
        # 6. WLAN lost for longer: the router goes away again, the board stays reachable
        os.remove(f"{self.d}/wpa-state")
        self.until("Verbindungsverlust nicht erkannt", lambda: self.state() == "search", 20)
        self.until("Gateway bleibt ohne Internet", lambda: "routers" not in self.lease(), 60)
        self.assertIn("192.168.7.2/", self.sh("ip -4 addr show usb0", self.board)[1])

    def test_phone_for_laptop_and_socket_with_change_over(self):
        """Phone with tethering: internet for the PC on USB and a device on eth0 at once; phone out: the WLAN takes over; back again."""
        flag = lambda n, on=True: open(f"{self.d}/{n}", "w").close() if on else os.remove(f"{self.d}/{n}")
        phone = lambda: (self.cli("status").get("phones") or [{}])[0]
        self.until("PocketAP startet nicht", lambda: self.state() == "search")
        self.assertNotIn("routers", self.lease(self.lan, "lan0"), "auch an eth0 kein Router ohne Internet")
        flag("handy")
        self.until("Handy nicht erkannt", lambda: phone().get("text") == "USB-Tethering am Handy einschalten", 15)
        flag("tethering")
        self.until("nicht online über das Handy", lambda: phone().get("state") == "online", 40)

        def device(ns, port):
            d = self.until(f"kein Gateway an {port}", lambda: next((x for x in [self.lease(ns, port)] if x.get("routers")), None), 20)
            self.sh(f"ip addr flush dev {port}; ip addr add {d['ip_address']}/24 dev {port}; ip route replace default via {d['routers']}", ns)
            return d["routers"]
        self.assertEqual((device(self.pc, "pc0"), device(self.lan, "lan0")), ("192.168.7.2", "10.10.0.1"))
        page = lambda ns, ip: self.sh(f"curl -s -m 5 http://{ip}/", ns)[1]
        for ns in (self.pc, self.lan):
            self.assertIn("von 192.168.42.55", page(ns, "192.168.42.1"))
        # the WLAN is there too, but in reserve
        open(self.ok, "w").close()
        with open(f"{self.d}/wpa-state", "w") as f:
            f.write("ssid=WIFIonICE\nwpa_state=COMPLETED\n")
        time.sleep(12)
        self.assertEqual(self.cli("status")["source"], "usb1")
        # tethering off
        flag("tethering", False)
        self.until("kein Wechsel auf das WLAN", lambda: self.cli("status")["source"] == "wlan7", 40)
        for ns in (self.pc, self.lan):
            self.assertIn("von 172.16.0.55", page(ns, "172.16.0.1"))
        self.assertTrue(self.cli("status")["usbInternet"], "der Laptop behält sein Gateway beim Wechsel")
        # and on again
        flag("tethering")
        self.until("nicht zurück zum Handy", lambda: self.cli("status")["source"] == "usb1", 40)
        self.assertIn("von 192.168.42.55", page(self.pc, "192.168.42.1"))


if __name__ == "__main__":
    unittest.main()
