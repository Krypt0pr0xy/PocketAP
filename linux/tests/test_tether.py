"""Operating mode "WLAN -> USB": board on the USB cable of a laptop, Wi-Fi stick as client."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from pocketapd import daemon, dhcp, netinfo, sta, tether
from pocketapd.runner import Runner, SimRunner
from pocketapd.settings import Settings

KNOWN = [{"ssid": "WIFIonICE", "psk": ""}, {"ssid": "Zuhause", "psk": "geheim123"}]
SAVED = {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.names = ["wlan0"]
        self.orig = netinfo.wifi_ifaces
        tether.TetherMixin.DEMO_STICK = None
        netinfo.wifi_ifaces = lambda *a: list(self.names)

    def tearDown(self):
        netinfo.wifi_ifaces = self.orig
        tether.TetherMixin.DEMO_STICK = "wlan0"
        self.tmp.cleanup()

    def make(self, answers=None, files=None, start=True, **kw):
        s = Settings(f"{self.d}/settings.json")
        s.update(dict({"rnsEnabled": False, "smbEnabled": False, "mode": "tether", "knownWifis": KNOWN, "ifaceRoles": SAVED}, **kw))
        r = SimRunner(answers or {})
        r.files.update(files or {})
        r.files.setdefault("/sys/class/net/wlan0/ifindex", "5")
        dm = daemon.Daemon(s, r, f"{self.d}/run", f"{self.d}/state", "")
        dm._restart_async = dm.switch
        if start:
            dm.start()
            self.assertEqual(dm.state, "RUNNING", dm.error)
        return dm, r


class TetherModeTest(Base):
    def test_roles_of_the_mode(self):
        dm, r = self.make()
        self.assertEqual([n.iface for n in dm.ap.nets], ["usb0"])
        self.assertIsNone(dm.ap.iface, "kein eigenes WLAN")
        self.assertEqual(list(dm.sta.active), ["wlan0"])
        self.assertIn('oifname { "wlan0" } masquerade', r.files[f"{self.d}/run/nat.nft"])
        self.assertEqual(dm.s["ifaceRoles"], SAVED, "gespeicherte Rollen bleiben")
        self.assertEqual({p["name"]: p["role"] for p in dm.ports()}.get("wlan0", "sta"), "sta")
        dm.apply_settings({"mode": "normal"})
        self.assertEqual(dm.ap.iface, "wlan0", "wieder wie vorher")
        self.assertEqual(dm.sta.active, {})

    def test_survives_power_loss(self):
        """The mode is on the card before the command returns; a new start (reboot) goes on with it."""
        synced = []
        orig, os.fsync = os.fsync, lambda fd: synced.append(fd)
        try:
            self.make(start=False)
        finally:
            os.fsync = orig
        self.assertGreaterEqual(len(synced), 2, "Datei und Ordner")
        s = Settings(f"{self.d}/settings.json")
        self.assertEqual((s["mode"], s["autostart"]), ("tether", True))
        with open(os.path.join(os.path.dirname(__file__), "..", "packaging", "pocketapd.service")) as f:
            unit = [l for l in f if not l.startswith("#")]
        self.assertFalse([l for l in unit if "network-online" in l], "wartet beim Hochfahren nicht auf ein Netz")

    def test_all_known_wlans_with_priority(self):
        dm, r = self.make()
        conf = r.files[f"{self.d}/run/wpa-wlan0.conf"]
        a, b = conf.split("network={")[1:]
        self.assertIn(b"WIFIonICE".hex(), a)
        self.assertIn("key_mgmt=NONE", a)
        self.assertIn("priority=2", a)
        self.assertIn(b"Zuhause".hex(), b)
        self.assertIn("priority=1", b)
        self.assertNotIn("geheim123", conf)
        self.assertEqual(len([c for c in r.calls if c[0] == "wpa_supplicant"]), 1, "ein einziger")

    def test_low_power(self):
        g = tether.GOVERNOR
        files = {g: "schedutil", g.replace("scaling_governor", "scaling_available_governors"): "powersave performance schedutil",
                 "/sys/class/net/eth0/carrier": "0"}
        ports = netinfo.list_ports
        netinfo.list_ports = lambda r: [{"name": "eth0", "kind": "ETHERNET", "up": False, "ips": []}]
        try:
            dm, r = self.make(files=files)
            conf = r.files[f"{self.d}/run/wpa-wlan0.conf"]
            for x in ("disable_ht40=1", "disable_vht=1", "freq_list=2412 "):
                self.assertIn(x, conf)
            self.assertIn(["iw", "dev", "wlan0", "set", "power_save", "off"], r.calls)
            self.assertIn(["iw", "dev", "wlan0", "set", "txpower", "limit", "1000"], r.calls)
            self.assertEqual(r.files[g], "powersave")
            self.assertIn(["ip", "link", "set", "eth0", "down"], r.calls)
            r.calls.clear()
            dm.apply_settings({"lowPower": False})
            self.assertEqual(r.files[g], "schedutil")
            self.assertIn(["ip", "link", "set", "eth0", "up"], r.calls)
            self.assertNotIn("freq_list", r.files[f"{self.d}/run/wpa-wlan0.conf"])
            dm.apply_settings({"lowPower": True})
            dm.stop()
            self.assertEqual(r.files[g], "schedutil")
        finally:
            netinfo.list_ports = ports

    def test_after_a_crash_everything_is_still_undone(self):
        g = tether.GOVERNOR
        dm, r = self.make({"systemctl is-active iwd.service": (0, "active")},
                          {g: "schedutil", g.replace("scaling_governor", "scaling_available_governors"): "powersave schedutil"})
        self.assertEqual(r.files[g], "powersave")
        r.answers.clear()
        dm2 = daemon.Daemon(Settings(f"{self.d}/settings.json"), r, f"{self.d}/run", f"{self.d}/state", "")   # kill -9, new start
        dm2.start()
        dm2.stop()
        self.assertEqual(r.files[g], "schedutil")
        self.assertIn(["systemctl", "start", "iwd.service"], r.calls)
        self.assertFalse([f for f in r.files if f.endswith(("low-power.json", "stopped-services.json"))])

    def test_socket_with_a_cable_stays_on(self):
        r = SimRunner()
        r.files["/sys/class/net/eth0/carrier"] = "1"
        tether.LowPower(r, print).apply(True, ["eth0"])
        self.assertEqual(r.calls, [])

    def test_stick_under_any_name(self):
        self.names = []
        dm, r = self.make()
        self.assertEqual(dm.sta.active, {})
        self.assertEqual([n.iface for n in dm.ap.nets], ["usb0"], "usb0 geht auch ohne Stick")
        self.assertFalse(dm.watch_tether())
        r.calls.clear()
        self.names = ["wlan24"]
        self.assertTrue(dm.watch_tether())
        self.assertEqual(list(dm.sta.active), ["wlan24"])
        self.names = []                              # unplugged: nothing is torn down
        self.assertFalse(dm.watch_tether())
        self.names = ["wlan25"]
        self.assertTrue(dm.watch_tether())
        self.assertEqual(list(dm.sta.active), ["wlan25"])
        self.assertFalse([c for c in r.calls if "usb0" in c and c[:2] in (["ip", "addr"], ["ip", "link"])], "usb0 unberührt")

    def test_same_stick_comes_back(self):
        dm, r = self.make()
        r.files["/sys/class/net/wlan0/ifindex"] = "9"
        self.assertEqual(dm.watch_sta(1000), ["wlan0"])
        r.files["/sys/class/net/wlan0/ifindex"] = "10"
        self.assertIsNone(dm.watch_sta(1003))
        self.assertEqual(dm.watch_sta(1006), ["wlan0"], "nach 5 s wieder")

    def test_nobody_else_touches_the_stick(self):
        dm, r = self.make({"nmcli -t -f RUNNING general": (0, "running"), "nmcli -g GENERAL.STATE device show wlan0": (0, "30 (disconnected)"),
                           "systemctl is-active iwd.service": (0, "active"), "NetworkManager --print-config": (0, "wifi.backend=iwd"),
                           "systemctl is-active systemd-networkd": (0, "active")})
        self.assertIn(["nmcli", "device", "set", "wlan0", "managed", "no"], r.calls)
        self.assertIn(["systemctl", "stop", "iwd.service"], r.calls)
        self.assertFalse([c for c in r.calls if c[:3] == ["nmcli", "connection", "add"]])
        f = "/run/systemd/network/00-pocketap-wlan0.network"
        self.assertIn("Unmanaged=yes", r.files[f], "nur ein DHCP-Client")
        dm.stop()
        self.assertNotIn(f, r.files)
        self.assertIn(["nmcli", "device", "set", "wlan0", "managed", "yes"], r.calls)
        self.assertIn(["systemctl", "start", "iwd.service"], r.calls)

    def test_networkd_asks_when_there_is_no_client(self):
        r = SimRunner({"systemctl is-active systemd-networkd": (0, "active")})
        orig, dhcp.DHCP_CLIENTS = dhcp.DHCP_CLIENTS, ()
        try:
            sta.Station(r, "/run/pa", lambda t: None).start([("wlan0", "Hotel", "")], False)
        finally:
            dhcp.DHCP_CLIENTS = orig
        self.assertIn("DHCP=ipv4", r.files["/run/systemd/network/00-pocketap-wlan0.network"])

    def test_connect(self):
        dm, r = self.make()
        dm.connect_known("Neu", "neues-pw-1")
        self.assertEqual([w["ssid"] for w in dm.s["knownWifis"]], ["Neu", "WIFIonICE", "Zuhause"])
        dm.connect_known("Zuhause")
        self.assertEqual(dm.s["knownWifis"][0], KNOWN[1])
        old = dm.sta.active["wlan0"]["proc"]
        dm.connect_known("Zuhause")                  # again: a new try
        self.assertIsNotNone(old.poll())
        with self.assertRaises(ValueError):
            dm.connect_known("Fremd")
        with self.assertRaises(ValueError):
            dm.connect_known("Kurz", "123")

    def test_no_rescue_wlan_and_no_second_search(self):
        dm, r = self.make(rescueAp=True)
        self.assertIsNone(dm.watch_rescue(time.time() + 5000))
        self.assertIsNone(dm.watch_uplink(time.time() + 5000, scan=lambda i: self.fail("sucht")))
        self.assertIsNone(dm.rescue)

    def test_connected_and_lost(self):
        dm, r = self.make()
        key = f"wpa_cli -p {self.d}/run/wpa -i wlan0 status"
        r.answers[key] = (0, "ssid=Caf\\xc3\\xa9\nwpa_state=COMPLETED\n")
        dm.sta.watch()
        self.assertEqual((dm.sta.active["wlan0"]["up"], dm.sta.active["wlan0"]["now"]), (True, "Café"))
        r.answers[key] = (0, "wpa_state=SCANNING\n")
        dm.sta.watch()
        self.assertFalse(dm.sta.active["wlan0"]["up"])

    def test_starts_again_after_an_error(self):
        dm, r = self.make(start=False)
        dm.state = "ERROR"
        self.assertFalse(dm.watch_error(1000))
        self.assertFalse(dm.watch_error(1020))
        self.assertTrue(dm.watch_error(1031))
        self.assertEqual(dm.state, "RUNNING")
        self.assertFalse(dm.watch_error(1100))

    def test_only_one_change_at_a_time(self):
        """Switching roles and a new DNS server at the same moment: never two dnsmasq."""
        import threading
        dm, r = self.make()
        alive, most = [], []
        spawn = r.spawn

        def slow(args, log=None):
            p = spawn(args, log)
            if args[0] == "dnsmasq":
                alive.append(p)
                time.sleep(0.02)
                most.append(sum(1 for x in alive if x.poll() is None))
            return p
        r.spawn = slow
        ts = [threading.Thread(target=dm.ap.restart_dnsmasq, args=([f"10.0.0.{i}"],)) for i in range(8)]
        ts += [threading.Thread(target=dm.apply_settings, args=({"ifaceRoles": dict(SAVED, eth0={"role": "lan", "ip": f"10.{20 + i}.0.1/24"})},)) for i in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(max(most), 1)
        self.assertEqual(dm.state, "RUNNING")

    def test_hanging_command_does_not_block(self):
        t = time.time()
        self.assertEqual(Runner().run(["sleep", "30"], timeout=1)[0], 124)
        self.assertLess(time.time() - t, 5)
        self.assertEqual(Runner().run(["cat"], input="ü"), (0, "ü"))


class StickStateTest(Base):
    NEW = "[ 10.0] usb 1-1: new high-speed USB device number 5 using musb-hdrc\n"
    BAD = "[ 20.0] rtw88_8822bu 1-1:1.0: mac power on failed\n"
    IPS = "[ 22.0] rtw88_8822bu 1-1:1.0: failed to leave ips state\n"
    FW = "[ 21.0] rtw88_8822bu 1-1:1.0: failed to download firmware\n"

    def test_every_state(self):
        dm, r = self.make()
        key = f"wpa_cli -p {self.d}/run/wpa -i wlan0 status"
        st = lambda: dm.status()["wifi"]["state"]
        self.assertEqual(st(), "search")
        self.assertIn("WIFIonICE", dm.wifi_state()["text"])
        r.answers[key] = (0, "ssid=WIFIonICE\nwpa_state=COMPLETED\n")
        dm.watch_sta()
        self.assertEqual(st(), "connected")
        dm.net["state"] = "captive"
        self.assertEqual(st(), "captive")
        dm.net["state"] = "online"
        self.assertEqual((st(), dm.wifi_state()["ssid"]), ("online", "WIFIonICE"))
        dm.ap.nat_error = "x"
        self.assertEqual(st(), "connected", "ohne Weiterleitung nicht online")
        dm.ap.nat_error = ""
        r.answers[key] = (0, "wpa_state=SCANNING\n")
        r.files[f"{self.d}/run/wpa-wlan0.log"] = 'wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=1 ssid="Zuhause" auth_failures=1 duration=10 reason=WRONG_KEY\n'
        dm.watch_sta()
        self.assertEqual((st(), dm.wifi_state()["text"]), ("password", "Passwort falsch für „Zuhause“"))
        self.names = []
        self.assertEqual(st(), "none")
        self.names = ["wlan0"]
        dm.apply_settings({"knownWifis": []})
        self.assertEqual(st(), "setup")
        dm.apply_settings({"mode": "normal", "ifaceRoles": {"usb0": SAVED["usb0"]}})
        self.assertIsNone(dm.status()["wifi"])

    def test_detection(self):
        h = netinfo.stick_hangs
        self.assertTrue(h(self.NEW + self.BAD + self.FW + self.FW))
        self.assertTrue(h(self.NEW + self.IPS * 2 + "[ 9.0] rtw88_8822bu 1-1:1.0: invalid fw checksum\n"))
        self.assertFalse(h(self.NEW + self.BAD + self.IPS), "ein Fehlstart kommt vor")
        self.assertFalse(h(self.NEW + self.BAD * 4 + self.NEW), "neu eingesteckt")
        self.assertFalse(h(""))
        self.assertEqual([p["kind"] for p in netinfo.usb_problems(self.NEW + self.FW, 30)], ["stick"])

    def test_hands_off_until_replugged(self):
        dm, r = self.make({"dmesg": (0, self.NEW + self.BAD * 3)})
        self.assertTrue(dm.watch_stuck())
        self.assertEqual(dm.status()["wifi"], {"state": "stuck", "text": "Stick hängt – bitte neu einstecken", "ssid": "", "iface": "wlan0"})
        self.assertEqual(dm.sta.active, {}, "kein wpa_supplicant mehr")
        self.assertEqual([n.iface for n in dm.ap.nets], ["usb0"], "usb0 läuft weiter")
        r.calls.clear()
        for t in range(2000, 2100, 4):
            dm.watch_sta(t)
            dm.watch_tether()
            dm.watch_stuck()
        self.assertFalse([c for c in r.calls if c[0] in ("wpa_supplicant", "iw") or c[:3] == ["ip", "link", "set"]], "nicht weiter probieren")
        self.assertNotIn("authorized", " ".join(" ".join(c) for c in r.calls) + " ".join(r.files))
        r.answers["dmesg"] = (0, self.NEW + self.BAD * 3 + self.NEW)
        r.files["/sys/class/net/wlan0/ifindex"] = "8"
        self.assertFalse(dm.watch_stuck())
        self.assertFalse(dm.stuck)
        self.assertEqual(list(dm.sta.active), ["wlan0"])

    def test_connected_stick_is_never_called_stuck(self):
        dm, r = self.make({"dmesg": (0, self.BAD * 4), "wpa_cli": (0, "ssid=WIFIonICE\nwpa_state=COMPLETED\n")})
        dm.watch_sta()
        dm.net["state"] = "online"
        self.assertIsNone(dm.watch_stuck())
        dm.net["state"] = "offline"
        self.assertTrue(dm.watch_stuck(), "meldet sich noch verbunden, aber nichts geht mehr")

    def test_chip_is_kept_awake(self):
        """rtw88: a monitor interface before the client goes up, so that the chip never gets idle; others do not need it."""
        orig = netinfo.driver
        netinfo.driver = lambda n, *a: "rtw88_8822bu"
        try:
            dm, r = self.make(files={"/sys/class/net/wlan0/phy80211/name": "phy3"})
            add = ["iw", "phy", "phy3", "interface", "add", "pa-mon", "type", "monitor", "flags", "none"]
            up = ["ip", "link", "set", "pa-mon", "up"]
            order = [r.calls.index(x) for x in (add, up, ["ip", "link", "set", "wlan0", "up"])]
            self.assertEqual(order, sorted(order))
            self.assertIn(["iw", "phy", "phy3", "set", "antenna", "1", "1"], r.calls)
            r.calls.clear()
            dm.apply_settings({"stickAwake": False})
            self.assertIn(["iw", "dev", "pa-mon", "del"], r.calls)
            self.assertNotIn(add, r.calls)
        finally:
            netinfo.driver = orig
        with tempfile.TemporaryDirectory() as d:
            for n in ("wlan0", "pa-mon", "pa-scan"):
                os.makedirs(f"{d}/{n}/wireless")
            self.assertEqual(self.orig(d), ["wlan0"], "Hilfs-Schnittstellen sind keine Anschlüsse")

    def test_own_wlan_does_not_fight_a_crashed_stick(self):
        dm, r = self.make({"dmesg": (0, self.NEW + self.BAD + self.FW)}, mode="normal")
        dm.ap.procs["hostapd"].returncode = 1
        dm.stuck = True
        dm._wifi_check = 0
        r.calls.clear()
        dm.watch_wifi()
        self.assertEqual(dm.error, "Stick hängt – bitte neu einstecken")
        self.assertFalse(r.commands("hostapd"))


class GateTest(Base):
    """The PC gets router and DNS server only when PocketAP is online."""

    def tags(self, r):
        c = r.files[f"{self.d}/run/dnsmasq.conf"]
        return "tag:usb0,option:router" in c, "tag:usb0,option:dns-server" in c

    def test_gate_follows_the_internet(self):
        dm, r = self.make({"dhcpcd -4 -U wlan0": (0, "domain_name_servers='172.16.0.1 172.16.0.2'\n")})
        self.assertEqual(self.tags(r), (True, True), "nach dem Start: kein Router, kein DNS")
        self.assertIn(",120\n", r.files[f"{self.d}/run/dnsmasq.conf"], "kurze Lease")
        r.calls.clear()
        dm.net["state"] = "online"
        self.assertTrue(dm.watch_gate(1000))
        self.assertEqual(self.tags(r), (False, False))
        self.assertIn("server=172.16.0.1", r.files[f"{self.d}/run/dnsmasq.conf"], "DNS des WLANs")
        pulse = [c for c in r.calls if c[0] == "sh"]
        self.assertEqual(len(pulse), 1)
        self.assertRegex(pulse[0][2], r"^ip link set usb0 down; sleep 2; ip link set usb0 up")
        self.assertIsNone(dm.watch_gate(1002))
        # short break of the WLAN: nothing changes; longer: the router goes away
        dm.net["state"] = "offline"
        self.assertIsNone(dm.watch_gate(1010))
        self.assertTrue(dm.ap.gate)
        dm.watch_gate(1030)
        self.assertFalse(dm.ap.gate)
        self.assertEqual(self.tags(r), (True, True))

    def test_login_page_keeps_it_closed(self):
        dm, r = self.make()
        dm.net["state"] = "captive"
        dm.watch_gate(1000)
        self.assertFalse(dm.ap.gate)

    def test_login_opens_it_for_the_pc(self):
        dm, r = self.make()
        now = time.monotonic()
        dm.net["state"] = "captive"
        dm.watch_gate(now)
        self.assertFalse(dm.login_ready("192.168.7.10"))
        self.assertTrue(dm.login_ready("192.168.49.5"), "Geräte im eigenen WLAN haben den Router schon")
        self.assertEqual(dm.login_start()["url"], "http://neverssl.com")
        self.assertEqual(dm.net_wait(), 5, "prüft jetzt oft")
        self.assertTrue(dm.watch_gate())
        lease = f"{self.d}/run/dnsmasq.leases"
        r.files[lease] = f"{int(time.time()) + 60} aa:bb:cc:00:00:01 192.168.7.10 laptop *\n"      # before: half used up
        self.assertFalse(dm.login_ready("192.168.7.10"), "hat den Router noch nicht")
        r.files[lease] = f"{int(time.time()) + 121} aa:bb:cc:00:00:01 192.168.7.10 laptop *\n"
        self.assertTrue(dm.login_ready("192.168.7.10"))
        r.files[lease] = ""
        self.assertFalse(dm.login_ready("192.168.7.77"))
        dm.ap.gate_at -= 80
        self.assertTrue(dm.login_ready("192.168.7.77"), "spätestens nach der Lease-Zeit")
        # not confirmed: closed again after 10 minutes
        dm.watch_gate(time.monotonic() + 601)
        self.assertFalse(dm.ap.gate)
        # confirmed -> online: stays open, no second break of the link
        dm.login_start()
        dm.watch_gate()
        r.calls.clear()
        dm.net["state"] = "online"
        self.assertIsNone(dm.watch_gate())
        self.assertTrue(dm.ap.gate)
        self.assertEqual(r.calls, [])
        # the login runs out later
        dm.net["state"], dm.login_until = "captive", 0
        dm.watch_gate()
        self.assertFalse(dm.ap.gate)

    def test_ssh_is_not_cut(self):
        dm, r = self.make({"ss -Htn state established src 192.168.7.2:22": (0, "0 0 192.168.7.2:22 192.168.7.10:50123\n")})
        dm.net["state"] = "online"
        dm.watch_gate(1000)
        self.assertTrue(dm.ap.gate)
        self.assertFalse([c for c in r.calls if c[0] == "sh"])

    def test_refused_firewall_is_not_online(self):
        dm, r = self.make({"nft -f": (1, "Error: syntax error, unexpected fwd")})
        dm.net["state"] = "online"
        self.assertIsNone(dm.watch_gate(1000))
        self.assertFalse(dm.ap.gate, "kein Gateway ohne Weiterleitung")
        self.assertIn("unexpected fwd", dm.status()["error"])
        r.answers.clear()
        dm.watch_nat()
        self.assertTrue(dm.watch_gate(1002))
        self.assertIsNone(dm.status()["error"])

    def test_not_connected_is_offline_at_once(self):
        dm, r = self.make()
        self.assertEqual(dm.watch_internet(time.time()), "offline")

    def test_other_networks_are_unchanged(self):
        from pocketapd import ap
        n = ap.Net("eth1", "10.10.0.0/24", "10.10.0.1", "fd00:1:2:3")
        c = ap.dnsmasq_conf([n], "/run/pa", gate=False)
        self.assertNotIn("option:router", c)
        self.assertIn("12h", c)


@unittest.skipUnless(os.geteuid() == 0 and shutil.which("dnsmasq") and shutil.which("dhcpcd") and shutil.which("nft"), "root, dnsmasq, dhcpcd nötig")
class RealUsbNetworkTest(unittest.TestCase):
    """Two network namespaces: the board with real dnsmasq and firewall, the PC with a real DHCP client."""

    def sh(self, cmd, ns=None):
        p = subprocess.run((["ip", "netns", "exec", ns] if ns else []) + ["sh", "-c", cmd], capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def setUp(self):
        self.a, self.b = f"paA{os.getpid()}", f"paB{os.getpid()}"
        if self.sh(f"ip netns add {self.a} && ip netns add {self.b}")[0]:
            self.skipTest("keine Netz-Namensräume")
        self.addCleanup(self.sh, f"ip netns del {self.a}; ip netns del {self.b}")
        self.sh(f"ip link add usb0 netns {self.a} type veth peer name pc0 netns {self.b}")
        self.sh("ip link set lo up; ip link set usb0 up", self.a)
        self.sh("ip link set pc0 up", self.b)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from pocketapd import ap
        ns = self.a

        class R(Runner):
            """Everything in the namespace of the board; the port has the mark of a USB gadget."""
            def run(self, args, **kw):
                if args[0] in ("nmcli", "systemctl", "networkctl", "rfkill"):
                    return 1, ""
                return super().run(["ip", "netns", "exec", ns, *args], **kw)

            def spawn(self, args, log_path=None):
                return super().spawn(["ip", "netns", "exec", ns, *args], log_path)

            def read(self, path, default=""):
                return "DEVTYPE=gadget\n" if path.endswith("usb0/uevent") else super().read(path, default)
        self.ap = ap.AccessPoint(R(), self.tmp.name, lambda t: None)
        self.ap.iface_exists = lambda n: True
        os.makedirs(self.tmp.name, exist_ok=True)

    def start(self, **kw):
        s = dict(Settings(f"{self.tmp.name}/s.json").get(), apEnabled=False, ifaceRoles={"usb0": {"role": "lan", "ip": "192.168.7.2/24"}, "up0": {"role": "wan"}}, **kw)
        self.assertTrue(self.ap.start(s, seed="m"), self.ap.error)
        self.addCleanup(self.ap.stop)
        self.assertEqual(self.ap.nat_error, "")

    def lease(self):
        out = self.sh("dhcpcd -4 -T -t 15 pc0", self.b)[1]
        return {k: v.strip("'") for k, _, v in (l.partition("=") for l in out.splitlines()) if k.startswith("new_")}

    def test_pc_gets_the_router_only_when_online(self):
        self.start()
        d = self.lease()
        self.assertTrue(d.get("new_ip_address", "").startswith("192.168.7."), d)
        self.assertEqual(d["new_dhcp_lease_time"], "120")
        self.assertNotIn("new_routers", d)
        self.assertNotIn("new_domain_name_servers", d)
        self.ap.set_gate(True)
        time.sleep(4)
        d = self.lease()
        self.assertEqual((d.get("new_routers"), d.get("new_domain_name_servers")), ("192.168.7.2", "192.168.7.2"))
        self.assertIn("192.168.7.2/24", self.sh("ip -4 addr show usb0", self.a)[1])
        self.assertIn("UP", self.sh("ip -br link show usb0", self.a)[1])
        self.ap._pulsed = 0
        self.ap.set_gate(False)
        time.sleep(4)
        self.assertNotIn("new_routers", self.lease())

    def test_address_survives_crash_stop_and_restart(self):
        """192.168.7.2 answers all the time: crash (kill -9), start, normal stop, start."""
        self.start()
        self.sh("ip addr add 192.168.7.9/24 dev pc0", self.b)
        mon = subprocess.Popen(["ip", "netns", "exec", self.a, "ip", "-4", "-o", "monitor", "address"], stdout=subprocess.PIPE, text=True)
        ping = subprocess.Popen(["ip", "netns", "exec", self.b, "ping", "-i", "0.1", "-c", "110", "-W", "1", "192.168.7.2"], stdout=subprocess.PIPE, text=True)
        try:
            from pocketapd import ap
            for p in self.ap.procs.values():
                p.kill()
                p.wait()
            again = ap.AccessPoint(self.ap.r, self.tmp.name, lambda t: None)    # knows nothing of the crashed one
            again.iface_exists = lambda n: True
            self.ap.stop = lambda: None
            self.ap = again
            self.start()
            self.assertIn("dnsmasq", self.ap.procs)
            again.stop()
            self.assertIn("192.168.7.2/24", self.sh("ip -4 addr show usb0", self.a)[1])
            self.start()
            out = ping.communicate(timeout=30)[0]
        finally:
            mon.terminate()
            log = mon.communicate()[0]
        self.assertIn(" 0% packet loss", out)
        self.assertNotIn("Deleted", log)

    def test_ipv6_router_too(self):
        self.sh("sysctl -qw net.ipv6.conf.pc0.accept_ra=2", self.b)
        self.start()
        time.sleep(6)
        self.assertNotIn("default", self.sh("ip -6 route show dev pc0", self.b)[1])
        self.ap.set_gate(True)
        for _ in range(20):
            time.sleep(1)
            if "default" in self.sh("ip -6 route show dev pc0", self.b)[1]:
                break
        else:
            self.fail("kein IPv6-Router nach dem Öffnen")
        self.ap._pulsed = 0
        self.ap.set_gate(False)
        for _ in range(45):
            time.sleep(1)
            if "default" not in self.sh("ip -6 route show dev pc0", self.b)[1]:
                return
        self.fail("IPv6-Router bleibt")


WPA = shutil.which("wpa_supplicant") or os.environ.get("WPA_SUPPLICANT", "")


class RealWpaTest(unittest.TestCase):
    @unittest.skipUnless(WPA and os.path.exists(WPA) and os.geteuid() == 0, "wpa_supplicant fehlt")
    def test_configuration_is_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            with open(f"{d}/w.conf", "w") as f:
                f.write(sta.wpa_conf("a", "", f"{d}/ctl", [("WIFIonICE", ""), ('Ü"\\', "geheim123")], low=True))
            name = f"pat{os.getpid() % 10000}"
            if subprocess.run(["ip", "link", "add", name, "type", "dummy"], capture_output=True).returncode:
                self.skipTest("kein Netz-Recht")
            try:
                subprocess.run(["ip", "link", "set", name, "up"])
                p = subprocess.Popen([WPA, "-i", name, "-c", f"{d}/w.conf", "-D", "wired"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                time.sleep(1.5)
                p.terminate()
                out = p.communicate(timeout=10)[0]
                self.assertNotIn("Line ", out)
                self.assertNotIn("Failed to read", out)
            finally:
                subprocess.run(["ip", "link", "del", name])
