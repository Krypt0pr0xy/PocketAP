"""Android phone with USB tethering as internet source, several sources with order and change-over."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from pocketapd import daemon, netinfo, phone, setup
from pocketapd.runner import SimRunner
from pocketapd.settings import Settings


class UsbTree:
    """A fake /sys/bus/usb/devices."""

    def __init__(self, d):
        self.d = d
        self.n = 0

    def add(self, path, vendor, product="0001", name="", parts=(), cls="00"):
        """parts: [(class, subclass, protocol, interface text, driver, net, mac)]"""
        self.n += 1
        w = lambda p, **f: (os.makedirs(p, exist_ok=True), [open(f"{p}/{k}", "w").write(v + "\n") for k, v in f.items()])
        w(f"{self.d}/{path}", idVendor=vendor, idProduct=product, product=name, bDeviceClass=cls, devnum=str(self.n))
        for i, (c, s, p, text, drv, net, mac) in enumerate(parts):
            q = f"{self.d}/{path}:1.{i}"
            w(q, bInterfaceClass=c, bInterfaceSubClass=s, bInterfaceProtocol=p, interface=text)
            if drv:
                os.makedirs(f"{self.d}/drivers/{drv}", exist_ok=True)
                os.symlink(f"{self.d}/drivers/{drv}", f"{q}/driver")
            if net:
                w(f"{q}/net/{net}", address=mac)

    def remove(self, path):
        for n in os.listdir(self.d):
            if n == path or n.startswith(path + ":"):
                shutil.rmtree(f"{self.d}/{n}")


MTP = ("ff", "ff", "00", "MTP", "", "", "")
ADB = ("ff", "42", "01", "ADB Interface", "", "", "")
RNDIS = lambda net: ("e0", "01", "03", "RNDIS Communications Control", "rndis_host", net, "0e:11:22:33:44:55")
NCM = lambda net: ("02", "0d", "00", "", "cdc_ncm", net, "a6:11:22:33:44:55")
ECM = lambda net: ("02", "06", "00", "", "cdc_ether", net, "02:11:22:33:44:55")


class DetectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = UsbTree(self.tmp.name)

    def find(self):
        return [(p["kind"], p["iface"]) for p in phone.find_phones(self.tmp.name)]

    def test_all_three_drivers_and_any_name(self):
        for i, (part, net) in enumerate(((RNDIS("usb1"), "usb1"), (NCM("enx0e1122334455"), "enx0e1122334455"), (ECM("eth7"), "eth7"))):
            self.t.add(f"1-{i + 1}", "18d1", name="Pixel", parts=[part])
            self.assertIn(("android", net), self.find())

    def test_tethering_off(self):
        self.t.add("1-1", "04e8", name="Galaxy", parts=[MTP])
        self.t.add("1-2", "ffff", name="Unbekannt", parts=[ADB])
        self.assertEqual(self.find(), [("android", ""), ("android", "")])

    def test_unknown_maker_with_made_up_address(self):
        self.t.add("1-1", "abcd", name="Handy", parts=[NCM("usb1")])
        self.assertEqual(self.find(), [("android", "usb1")])

    def test_other_devices_are_no_phones(self):
        self.t.add("usb1", "1d6b", cls="09")
        self.t.add("1-1", "05e3", name="Hub", cls="09")
        self.t.add("1-1.1", "0bda", "8153", "USB LAN", [("02", "06", "00", "", "cdc_ether", "eth1", "00:e0:4c:68:00:01")])
        self.t.add("1-1.2", "0bda", "8156", "USB LAN 2.5", [("02", "0d", "00", "", "cdc_ncm", "eth2", "00:e0:4c:68:00:02")])
        self.t.add("1-1.3", "2357", "012d", "TP-Link", [("ff", "ff", "ff", "", "rtw88_8822bu", "wlan0", "cc:ba:bd:00:00:01")])
        self.t.add("1-1.4", "0781", "5567", "USB-Stick", [("08", "06", "50", "", "usb-storage", "", "")])
        self.t.add("1-1.5", "04a9", "3218", "Kamera", [("06", "01", "01", "", "", "", "")])
        self.assertEqual(self.find(), [])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.found = []
        self.orig = netinfo.wifi_ifaces
        netinfo.wifi_ifaces = lambda *a: ["wlan0"]
        self.addCleanup(setattr, netinfo, "wifi_ifaces", self.orig)

    def make(self, answers=None, **kw):
        s = Settings(f"{self.d}/settings.json")
        s.update(dict({"rnsEnabled": False, "smbEnabled": False, "mode": "tether", "knownWifis": [{"ssid": "Zug", "psk": ""}],
                       "ifaceRoles": {"eth0": {"role": "lan", "ip": "10.10.0.1/24"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}}}, **kw))
        r = SimRunner(answers or {})
        r.files["/sys/class/net/wlan0/ifindex"] = "5"
        dm = daemon.Daemon(s, r, f"{self.d}/run", f"{self.d}/state", "")
        dm._restart_async = dm.switch
        dm.find_phones = lambda: [dict(p) for p in self.found]
        dm.start()
        self.assertEqual(dm.state, "RUNNING", dm.error)
        return dm, r

    def android(self, iface="usb1", num=7):
        self.found = [{"kind": "android", "name": "Pixel", "iface": iface, "id": f"1-1/{num}"}]

    @staticmethod
    def router(iface, gw):
        return {f"ip -j route show default dev {iface}": (0, json.dumps([{"dst": "default", "gateway": gw, "dev": iface}]))}


class AndroidTest(Base):
    def nft(self, r):
        return r.files[f"{self.d}/run/nat.nft"]

    def test_phone_is_the_uplink_by_itself(self):
        dm, r = self.make()
        self.assertFalse(dm.watch_phone())
        self.android("")
        self.assertFalse(dm.watch_phone(), "nichts umzuschalten")
        self.assertEqual(dm.status()["phones"][0]["text"], "USB-Tethering am Handy einschalten")
        self.android("enx0e1122334455")
        r.calls.clear()
        self.assertTrue(dm.watch_phone())
        self.assertIn('oifname { "enx0e1122334455", "wlan0" } masquerade', self.nft(r))
        self.assertIn(["dhcpcd", "-4", "-L", "-b", "enx0e1122334455"], r.calls)
        self.assertEqual([n.iface for n in dm.ap.nets], ["eth0", "usb0"], "Laptop und LAN-Buchse gleichzeitig")
        self.assertFalse([c for c in r.calls if c[:2] == ["ip", "addr"] and c[-1] in ("usb0", "eth0")], "laufende Netze unberührt")
        self.assertNotIn("enx0e1122334455", dm.s["ifaceRoles"], "nichts dauerhaft gespeichert")
        # tethering off and on again: new name, by itself
        self.android("")
        self.assertTrue(dm.watch_phone())
        self.assertIn(["dhcpcd", "-k", "enx0e1122334455"], r.calls)
        self.android("usb2")
        self.assertTrue(dm.watch_phone())
        self.assertIn(["dhcpcd", "-4", "-L", "-b", "usb2"], r.calls)
        self.found = []
        self.assertTrue(dm.watch_phone())
        self.assertEqual(dm.status()["phones"], [])

    def test_never_the_port_to_the_pc(self):
        dm, r = self.make()
        self.android("usb0")
        self.assertFalse(dm.watch_phone())
        self.assertEqual(dm.effective()["ifaceRoles"]["usb0"]["role"], "lan")
        self.assertFalse([c for c in r.calls if c[0] == "dhcpcd" and c[-1] == "usb0"])

    def test_socket_gives_no_dhcp_unless_it_is_lan(self):
        for roles, nets in (({}, ["usb0"]), ({"eth0": {"role": "wan"}}, ["usb0"]), ({"eth0": {"role": "lan", "ip": "10.10.0.1/24"}}, ["eth0", "usb0"])):
            with self.subTest(roles=roles):
                dm, r = self.make(ifaceRoles=roles)
                self.assertEqual([n.iface for n in dm.ap.nets], nets)
                self.assertEqual("interface=eth0" in r.files[f"{self.d}/run/dnsmasq.conf"], "eth0" in nets)
                dm.stop()

    def test_router_only_when_online_on_both_ports(self):
        dm, r = self.make()
        c = lambda: r.files[f"{self.d}/run/dnsmasq.conf"]
        for i in ("eth0", "usb0"):
            self.assertIn(f"tag:{i},option:router", c())
        dm.net["state"] = "online"
        dm.watch_gate(1000)
        self.assertNotIn("option:router", c())

    def test_normal_mode(self):
        """Also without the mode "WLAN -> USB": the phone joins the uplink, cable without a role stays one."""
        dm, r = self.make({"ip -j route show default": (0, json.dumps([{"dev": "eth0", "gateway": "10.0.0.1"}]))}, mode="normal",
                          ifaceRoles={"wlan0": {"role": "ap"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}})
        self.android()
        dm.watch_phone()
        self.assertIn('oifname { "eth0", "usb1" } masquerade', self.nft(r))
        self.assertEqual(dm.ap.iface, "wlan0")
        self.assertNotIn("usb1", dm.service_ifaces(), "keine Dienste im Netz des Handys")
        self.found = []
        dm.watch_phone()
        self.assertNotIn("usb1", self.nft(r))

    def test_suggestion_and_web_gui_data(self):
        ports = [{"name": "usb1", "kind": "USB", "bus": "usb", "phone": "android", "ips": []}, {"name": "usb0", "kind": "USB", "bus": "platform", "ips": []},
                 {"name": "eth0", "kind": "ETHERNET", "ips": []}]
        roles, why = setup.suggest(ports)
        self.assertEqual((roles["usb1"]["role"], roles["usb0"]["role"], roles["eth0"]["role"]), ("wan", "lan", "lan"))

    def test_hints(self):
        dm, r = self.make()
        self.android()
        dm.watch_phone()
        self.assertIn("wartet auf eine Adresse", dm.phone_state()[0]["text"])
        r.answers.update(self.router("usb1", "192.168.42.129"))
        self.assertIn("wird geprüft", dm.phone_state()[0]["text"])
        dm.choose_source(lambda i, dns: ("online", "", None))
        dm.net["state"] = "online"
        self.assertEqual(dm.phone_state()[0]["text"], "Android-Handy verbunden, online")


class IPhoneTest(Base):
    """iPhone: programs, pairing ("Trust"), personal hotspot, online – every step with its hint."""
    UDID = "00008110-000A1B2C3D4E"
    NOT = (1, f"ERROR: Device {UDID} is not paired with this host\n")
    ASK = (1, f"ERROR: Please accept the trust dialog on the screen of device {UDID}, then attempt to pair again.\n")
    CODE = (1, f"ERROR: Could not validate with device {UDID} because a passcode is set. Please enter the passcode on the device and retry.\n")
    NO = (1, f"ERROR: Device {UDID} said that the user denied the trust dialog.\n")
    GONE = (1, "No device found.\n")
    OK = (0, f"SUCCESS: Validated pairing with device {UDID}\n")

    def iphone(self, iface=""):
        self.found = [{"kind": "iphone", "name": "iPhone", "iface": iface, "id": "1-1/9"}]

    def look(self, dm, r, validate, pair=None):
        r.answers["idevicepair validate"] = validate
        r.answers["idevicepair pair"] = pair or validate
        dm._pair_next, dm._pair_busy = 0.0, False
        self.assertTrue(dm.watch_iphone())
        for _ in range(100):
            if not dm._pair_busy:
                break
            time.sleep(0.01)
        return dm.phone_state()[0]

    def test_detection(self):
        with tempfile.TemporaryDirectory() as d:
            t = UsbTree(d)
            t.add("1-1", "05ac", "12a8", "iPhone", [("ff", "fd", "01", "Apple USB Ethernet", "ipheth", "enx1", "02:00:00:00:00:01")])
            t.add("1-2", "05ac", "12a8", "iPhone")
            t.add("1-3", "05ac", "0250", "Tastatur", [("03", "01", "01", "", "usbhid", "", "")])
            self.assertEqual([(p["kind"], p["iface"]) for p in phone.find_phones(d)], [("iphone", "enx1"), ("iphone", "")])

    def test_messages_of_idevicepair(self):
        for (code, out), want in ((self.OK, "paired"), (self.NOT, "trust"), (self.ASK, "trust"), (self.CODE, "locked"), (self.NO, "denied"), (self.GONE, "absent"),
                                  ((0, f"SUCCESS: Paired with device {self.UDID}"), "paired")):
            self.assertEqual(phone.pairing(code, out), want, out)

    def test_every_step(self):
        dm, r = self.make()
        self.iphone()
        dm.watch_phone()
        dm._tools = set()
        self.assertEqual(dm.phone_state()[0]["state"], "tools")
        self.assertFalse(dm.watch_iphone(), "ohne Programme nichts aufrufen")
        dm._tools = {"usbmuxd", "idevicepair"}
        self.assertEqual(self.look(dm, r, self.GONE)["state"], "connecting")
        self.assertIn(["systemctl", "start", "usbmuxd"], r.calls)
        self.assertEqual(self.look(dm, r, self.NOT, self.ASK)["text"], "iPhone entsperren und ‚Vertrauen‘ antippen")
        self.assertIn(["idevicepair", "pair"], r.calls, "löst die Frage am iPhone aus")
        self.assertEqual(self.look(dm, r, self.CODE)["state"], "trust")
        self.assertEqual(self.look(dm, r, self.NO)["state"], "denied")
        self.assertEqual(self.look(dm, r, self.OK)["text"], "Persönlichen Hotspot einschalten")
        self.iphone("enx1")
        dm.watch_phone()
        self.assertEqual(dm.phone_state()[0]["text"], "Persönlichen Hotspot einschalten", "Schnittstelle da, Hotspot aus")
        self.assertIn(["dhcpcd", "-4", "-L", "-b", "enx1"], r.calls)
        r.files["/sys/class/net/enx1/carrier"] = "1"
        r.answers.update(self.router("enx1", "172.20.10.1"))
        dm.choose_source(lambda i, dns: ("online", "", None))
        dm.net["state"] = "online"
        self.assertEqual(dm.phone_state()[0]["text"], "iPhone verbunden, online")
        r.calls.clear()
        dm._pair_next = 0
        self.assertFalse(dm.watch_iphone(), "online: nicht mehr nachfragen")
        # unplugged and back: paired already, no question
        self.found = []
        dm.watch_phone()
        dm.watch_iphone()
        self.iphone()
        dm.watch_phone()
        r.calls.clear()
        self.look(dm, r, self.OK)
        self.assertNotIn(["idevicepair", "pair"], r.calls)

    def test_not_asked_all_the_time(self):
        dm, r = self.make()
        self.iphone()
        dm.watch_phone()
        self.look(dm, r, self.NOT)
        self.assertFalse(dm.watch_iphone())
        self.assertGreater(dm._pair_next - time.monotonic(), 3)

    def test_leftover_role_of_a_network_card(self):
        dm, r = self.make(ifaceRoles={"eth1": {"role": "lan", "ip": "10.11.0.1/24"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}})
        self.iphone("eth1")
        dm.watch_phone()
        self.assertNotIn("eth1", [n.iface for n in dm.ap.nets], "kein DHCP-Server im Netz des iPhones")
        self.assertIn('"eth1"', r.files[f"{self.d}/run/nat.nft"])


class SourcesTest(Base):
    """Several internet sources: order of the user, change-over when one fails, and back."""

    def setUp(self):
        super().setUp()
        self.dm, self.r = self.make({**self.router("usb1", "192.168.42.129"), **self.router("wlan0", "172.16.0.1"),
                                     "dhcpcd -4 -U usb1": (0, "domain_name_servers='192.168.42.129'\n"), "dhcpcd -4 -U wlan0": (0, "domain_name_servers='172.16.0.1'\n")})
        self.android()
        self.dm.watch_phone()
        self.dm.sta.active["wlan0"]["up"] = True
        self.state = {"usb1": "online", "wlan0": "online"}
        self.asked = []

    def choose(self):
        self.asked = []

        def check(i, dns):
            self.asked.append((i, dns))
            return self.state[i], "", None
        return self.dm.choose_source(check)[0]

    def routes(self):
        return [c for c in self.r.calls if c[:2] == ["ip", "route"] and "5" in c]

    def test_order_failure_and_return(self):
        self.r.calls.clear()
        self.assertEqual(self.choose(), "online")
        self.assertEqual(self.dm.source, "usb1", "Handy vor WLAN")
        self.assertEqual(self.asked, [("usb1", ["192.168.42.129"])], "die Reserve wird nicht unnötig benutzt")
        self.assertEqual(self.routes(), [["ip", "route", "replace", "default", "via", "192.168.42.129", "dev", "usb1", "metric", "5"]])
        self.assertEqual(self.dm.uplink_servers(), ["192.168.42.129"])
        self.r.calls.clear()
        self.state["usb1"] = "offline"
        self.assertEqual(self.choose(), "online")
        self.assertEqual(self.dm.source, "wlan0")
        self.assertEqual([c[2:3] + c[7:8] for c in self.routes()], [["del", "usb1"], ["replace", "wlan0"]])
        self.assertEqual(self.dm.uplink_servers(), ["172.16.0.1"], "DNS der neuen Quelle")
        self.r.calls.clear()
        self.assertEqual(self.choose(), "online")
        self.assertEqual(self.routes(), [], "nichts zu ändern")
        self.state["usb1"] = "online"
        self.choose()
        self.assertEqual(self.dm.source, "usb1", "zurück zur bevorzugten")

    def test_order_can_be_changed(self):
        self.dm.apply_settings({"uplinkOrder": ["wifi", "phone", "cable"]})
        self.dm.sta.active["wlan0"]["up"] = True
        self.choose()
        self.assertEqual(self.dm.source, "wlan0")
        self.assertIn("in Reserve", self.dm.phone_state()[0]["text"])
        self.assertFalse(self.dm.apply_settings({"uplinkOrder": ["wifi", "quatsch"]}))

    def test_login_page_only_if_nothing_better(self):
        self.state = {"usb1": "captive", "wlan0": "online"}
        self.choose()
        self.assertEqual(self.dm.source, "wlan0")
        self.state["wlan0"] = "offline"
        self.assertEqual(self.choose(), "captive")
        self.assertEqual(self.dm.source, "usb1")

    def test_lost_wlan_is_skipped(self):
        self.state["usb1"] = "offline"
        self.dm.sta.active["wlan0"]["up"] = False
        self.assertEqual(self.choose(), "offline")
        self.assertEqual([a[0] for a in self.asked], ["usb1"])

    def test_unplugged_source_is_noticed_at_once(self):
        self.choose()
        self.dm._net_check = 9e9
        self.r.simulate = False
        try:
            self.assertTrue(self.dm.watch_source())      # /sys/class/net/usb1 does not exist here
        finally:
            self.r.simulate = True
        self.assertEqual(self.dm._net_check, 0.0)
        self.assertIsNone(self.dm.source)

    def test_stop_cleans_up(self):
        self.choose()
        self.r.calls.clear()
        self.dm.stop()
        self.assertIn(["ip", "route", "del", "default", "via", "192.168.42.129", "dev", "usb1", "metric", "5"], self.r.calls)
        self.assertIn(["dhcpcd", "-k", "usb1"], self.r.calls)
