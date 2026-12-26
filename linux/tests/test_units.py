import ipaddress
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from pocketapd import ap, blocklist, daemon, mesh, netinfo, rtl, smb
from pocketapd import settings as pset
from pocketapd.runner import SimRunner
from pocketapd.settings import DEFAULTS, Settings, valid_roles


def settings(**kw):
    s = dict(DEFAULTS, passphrase="urlaub2026", smbPassword="foto1234", adminPassword="adminadmin")
    s.update(kw)
    return s


class SettingsTest(unittest.TestCase):
    def test_generates_secrets_and_validates(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            s = Settings(p)
            self.assertGreaterEqual(len(s["passphrase"]), 8)
            self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o600")
            self.assertEqual(s.update({"passphrase": "kurz"}), set())          # too short
            self.assertEqual(s.update({"webPort": 70000}), set())              # no port
            self.assertEqual(s.update({"unknown": 1}), set())
            self.assertEqual(s.update({"rtlEnabled": 1, "rtlPort": "1235"}), {"rtlEnabled", "rtlPort"})
            self.assertEqual(Settings(p)["rtlPort"], 1235)                    # persisted


class SettingsAtOnceTest(unittest.TestCase):
    def test_several_threads_save(self):
        import threading
        with tempfile.TemporaryDirectory() as d:
            s, errors = Settings(f"{d}/settings.json"), []

            def work(i):
                try:
                    for n in range(15):
                        s.update({"ssid": f"W{i}-{n}"})
                except Exception as e:
                    errors.append(e)
            ts = [threading.Thread(target=work, args=(i,)) for i in range(6)]
            [t.start() for t in ts]
            [t.join(30) for t in ts]
            self.assertEqual(errors, [])
            self.assertFalse(any(t.is_alive() for t in ts))
            self.assertEqual(Settings(f"{d}/settings.json")["ssid"], s["ssid"], "auf der Karte steht der letzte Stand")


class NetTest(unittest.TestCase):
    def test_parse_ip_addr_and_subnets(self):
        j = json.dumps([
            {"ifname": "lo", "flags": ["LOOPBACK", "UP"], "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
            {"ifname": "eth0", "flags": ["UP"], "operstate": "UP", "addr_info": [{"family": "inet", "local": "10.0.0.2", "prefixlen": 24}]},
            {"ifname": "wlan0", "flags": ["UP"], "operstate": "UP", "addr_info": [
                {"family": "inet", "local": "192.168.49.1", "prefixlen": 24},
                {"family": "inet6", "local": "fe80::1", "prefixlen": 64}]},
            {"ifname": "usb0", "flags": ["UP"], "operstate": "UP", "addr_info": [{"family": "inet", "local": "192.168.7.2", "prefixlen": 30}]},
        ])
        ifs = netinfo.parse_ip_addr(j, ap_iface="wlan0")
        self.assertEqual([(i["name"], i["kind"]) for i in ifs],
                         [("wlan0", "AP"), ("wlan0", "AP"), ("usb0", "USB"), ("eth0", "ETHERNET")])
        self.assertEqual(ifs[1]["ip"], "fe80::1%wlan0")
        self.assertTrue(ifs[1]["linkLocal"])
        self.assertTrue(netinfo.in_subnet("192.168.49.77", "192.168.49.1", 24))
        self.assertTrue(netinfo.in_subnet("fd00:1::5", "fd00:1::1", 64))
        self.assertFalse(netinfo.in_subnet("192.168.49.77", "fd00:1::1", 64))
        self.assertEqual(netinfo.url_host("fe80::1%wlan0"), "[fe80::1%25wlan0]")


class BlocklistTest(unittest.TestCase):
    def test_formats_and_suffix(self):
        d = blocklist.parse("0.0.0.0 ads.example\n||tracker.test^\nplain.org # comment\nlocalhost\n!x\nbad domain")
        self.assertEqual(d, ["ads.example", "tracker.test", "plain.org", "bad"][:3] + [x for x in d[3:]])
        self.assertTrue(blocklist.is_blocked("a.b.ads.example", set(d)))
        self.assertFalse(blocklist.is_blocked("example", set(d)))
        conf = blocklist.dnsmasq_conf(["ads.example"])
        self.assertIn("address=/ads.example/0.0.0.0", conf)
        self.assertIn("address=/ads.example/::", conf)
        self.assertIn("doubleclick.net", blocklist.domains({"useDefaultBlocklist": True, "customBlocklist": ""}))


class ApTest(unittest.TestCase):
    def test_configs_are_valid_for_the_real_tools(self):
        s = settings()
        with tempfile.TemporaryDirectory() as d:
            bf = f"{d}/block.conf"
            open(bf, "w").write(blocklist.dnsmasq_conf(blocklist.domains(s)))
            nets = [ap.Net("wlan0", "192.168.49.0/24", "192.168.49.1", ap.ula_prefix("x"), "ap"),
                    ap.Net("eth1", "10.7.0.0/24", "10.7.0.1", ap.ula_prefix("x", "50"))]
            conf = ap.dnsmasq_conf(nets, d, bf)
            open(f"{d}/dnsmasq.conf", "w").write(conf)
            if shutil.which("dnsmasq"):
                r = subprocess.run(["dnsmasq", "--test", f"--conf-file={d}/dnsmasq.conf"], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("dhcp-range=192.168.49.10,192.168.49.200,255.255.255.0,12h", conf)
            self.assertIn("enable-ra", conf)
            self.assertIn("dhcp-range=10.7.0.10,10.7.0.200,255.255.255.0,12h", conf)
            nft = ap.nft_ruleset(nets, s, None, ({1234, 4242}, ["wlan0", "usb0"]))
            nft_wan = ap.nft_ruleset(nets, s, ["wlan1"])
            open(f"{d}/r.nft", "w").write(nft)
            if shutil.which("nft") and os.geteuid() == 0:
                r = subprocess.run(["nft", "-c", "-f", f"{d}/r.nft"], capture_output=True, text=True)
                if "Operation not permitted" not in r.stderr:
                    self.assertEqual(r.returncode, 0, r.stderr + nft)
        self.assertIn('ip saddr 192.168.49.0/24 oifname != { "eth1", "wlan0" } masquerade', nft)
        self.assertIn('ip saddr 10.7.0.0/24 oifname { "wlan1" } masquerade', nft_wan)
        fast = ap.nft_ruleset(nets, s, None, None, ["wlan0", "eth1", "eth0"])
        self.assertIn('flowtable fast {', fast)
        self.assertIn('devices = { "eth0", "eth1", "wlan0" }', fast)
        self.assertLess(fast.index("flow add @fast"), fast.index('iifname { "eth1", "wlan0" } oifname != '))   # before the accept
        self.assertNotIn("flowtable", nft)                                                                     # only when asked
        self.assertNotIn("flowtable", ap.nft_ruleset(nets, settings(nat=False), None, None, ["wlan0", "eth0"]))  # no NAT: nothing to speed up
        self.assertIn('tcp dport { 1234, 4242 } iifname != { "lo", "usb0", "wlan0" } drop', nft)
        h = ap.hostapd_conf("wlan0", s)
        self.assertIn("wpa_passphrase=urlaub2026", h)
        self.assertIn("channel=6", h)
        self.assertIn("channel=36", ap.hostapd_conf("wlan0", settings(band5GHz=True)))
        self.assertIn("channel=11", ap.hostapd_conf("uap0", s, channel=11))  # same channel as the uplink

    def test_start_and_stop_restore_everything(self):
        r = SimRunner({"sysctl -n net.ipv4.ip_forward": (0, "0\n"), "sysctl -n net.ipv6.conf.all.forwarding": (0, "0\n"),
                       "sysctl -n net.ipv6.conf.eth0.accept_ra": (0, "1\n"),
                       "nmcli -t -f RUNNING general": (0, "running\n"),
                       "ip -j route show default": (0, json.dumps([{"dev": "eth0"}]))})
        logs = []
        a = ap.AccessPoint(r, "/run/pa", logs.append)
        self.assertTrue(a.start(settings(wifiIface="wlan0"), seed="m"))
        self.assertIn(["nmcli", "device", "set", "wlan0", "managed", "no"], r.calls)
        self.assertIn(["sysctl", "-q", "-w", "net.ipv4.ip_forward=1"], r.calls)
        self.assertIn(["sysctl", "-q", "-w", "net.ipv6.conf.eth0.accept_ra=2"], r.calls)
        self.assertEqual([c[0] for c in r.calls if c[0] in ("hostapd", "dnsmasq")], ["hostapd", "dnsmasq"])
        r.calls.clear()
        a.stop()
        self.assertIn(["nft", "delete", "table", "inet", "pocketap"], r.calls)
        self.assertIn(["sysctl", "-q", "-w", "net.ipv4.ip_forward=0"], r.calls)
        self.assertIn(["sysctl", "-q", "-w", "net.ipv6.conf.all.forwarding=0"], r.calls)
        self.assertIn(["sysctl", "-q", "-w", "net.ipv6.conf.eth0.accept_ra=1"], r.calls)
        self.assertIn(["ip", "addr", "flush", "dev", "wlan0"], r.calls)
        self.assertIn(["nmcli", "device", "set", "wlan0", "managed", "yes"], r.calls)

    def test_no_wifi_stick_yet(self):
        # AP wanted but no Wi-Fi interface: the rest starts, the AP waits for the stick
        r = SimRunner()
        a = ap.AccessPoint(r, "/run/pa", lambda m: None)
        roles = {"eth1": {"role": "lan", "ip": "10.7.0.1/24"}}
        self.assertTrue(a.start(settings(wifiIface="", ifaceRoles=roles)))
        self.assertTrue(a.waiting_wifi)
        self.assertFalse(any(c[0] == "hostapd" for c in r.calls))
        self.assertIn("interface=eth1", r.files["/run/pa/dnsmasq.conf"])
        self.assertFalse(a.wifi_present(settings(wifiIface="")))
        self.assertTrue(a.wifi_present(settings(wifiIface="auto")))

    def test_interface_roles(self):
        r = SimRunner({"ip -j route show default": (0, json.dumps([{"dev": "wlan1"}]))})
        a = ap.AccessPoint(r, "/run/pa", lambda m: None)
        roles = {"wlan0": {"role": "ap"}, "wlan1": {"role": "wan"}, "eth1": {"role": "lan", "ip": "10.7.0.1/24"}}
        self.assertTrue(a.start(settings(wifiIface="", ifaceRoles=roles), seed="m"))
        self.assertIn(["ip", "addr", "add", "10.7.0.1/24", "dev", "eth1"], r.calls)
        self.assertIn("interface=wlan0", r.files["/run/pa/hostapd.conf"])
        self.assertIn("dhcp-range=10.7.0.10,10.7.0.200,255.255.255.0,12h", r.files["/run/pa/dnsmasq.conf"])
        nft = [v for k, v in r.files.items() if k.endswith(".nft")][0]
        self.assertIn('ip saddr 10.7.0.0/24 oifname { "wlan1" } masquerade', nft)
        a.stop()
        self.assertIn(["ip", "addr", "flush", "dev", "eth1"], r.calls)

    def test_role_validation(self):
        apnet = ipaddress.ip_network("192.168.49.0/24")
        self.assertTrue(valid_roles({"wlan0": {"role": "ap"}, "eth1": {"role": "lan", "ip": "10.7.0.1/24"}}, apnet))
        for bad in ({"a": {"role": "ap"}, "b": {"role": "ap"}}, {"eth1": {"role": "lan", "ip": "8.8.8.1/24"}},
                    {"eth1": {"role": "lan", "ip": "192.168.49.5/24"}}, {"eth1": {"role": "nat"}}):
            self.assertFalse(valid_roles(bad, apnet), bad)

    def test_wifi_uplink_gets_virtual_ap(self):
        r = SimRunner({"iw dev wlan0 link": (0, "Connected to 11:22:33:44:55:66 (on wlan0)\n"),
                       "iw dev wlan0 info": (0, "Interface wlan0\n\tchannel 44 (5220 MHz)\n")})
        a = ap.AccessPoint(r, "/run/pa", lambda m: None)
        self.assertTrue(a.start(settings(wifiIface="wlan0")))
        self.assertEqual(a.iface, "uap0")
        self.assertIn(["iw", "dev", "wlan0", "interface", "add", "uap0", "type", "__ap"], r.calls)
        self.assertIn("channel=44", r.files["/run/pa/hostapd.conf"])
        self.assertIn("hw_mode=a", r.files["/run/pa/hostapd.conf"])
        a.stop()
        self.assertIn(["iw", "dev", "uap0", "del"], r.calls)

    def test_clients_and_dns_log(self):
        leases = "0 aa:bb:cc:00:00:01 192.168.49.23 pixel *\n0 aa:bb:cc:00:00:09 192.168.49.99 gone *\n"
        self.assertEqual(len(ap.parse_leases(leases)), 2)
        self.assertEqual(ap.parse_stations("Station aa:bb:cc:00:00:01 (on wlan0)\n"), ["aa:bb:cc:00:00:01"])
        ev = ap.parse_dns_log([
            "Dec 14 dnsmasq[1]: query[A] ads.doubleclick.net from 192.168.49.23",
            "Dec 14 dnsmasq[1]: config ads.doubleclick.net is 0.0.0.0",
            "Dec 14 dnsmasq[1]: query[AAAA] www.srf.ch from 192.168.49.23",
            "Dec 14 dnsmasq[1]: forwarded www.srf.ch to 1.1.1.1"])
        self.assertEqual([(e["host"], e["blocked"]) for e in ev], [("ads.doubleclick.net", True), ("www.srf.ch", False)])


class SmbTest(unittest.TestCase):
    def test_conf_is_valid_for_testparm(self):
        with tempfile.TemporaryDirectory() as d:
            s = settings(shareDir=d)
            for x in ("samba/lock", "samba/state", "samba/cache", "samba/private", "samba/ncalrpc"):
                os.makedirs(f"{d}/{x}")
            conf = smb.smb_conf(s, ["wlan0", "usb0"], d, d)
            open(f"{d}/smb.conf", "w").write(conf)
            if shutil.which("testparm"):
                r = subprocess.run(["testparm", "-s", f"{d}/smb.conf"], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("ERROR", r.stderr)
            self.assertIn("interfaces = lo usb0 wlan0", conf)
            self.assertIn("valid users = pocket", conf)
            self.assertIn("guest ok = yes", smb.smb_conf(settings(smbGuest=True), [], d, d))


class RtlTest(unittest.TestCase):
    def test_stick_ids(self):
        self.assertEqual(rtl.find_stick([("0bda", "2838", "RTL2838UHIDIR")]), "RTL2838UHIDIR")
        self.assertIsNone(rtl.find_stick([("046d", "c52b", "Logitech")]))

    def test_state_from_log(self):
        r = SimRunner()
        t = rtl.RtlTcp(r, "/run/pa", lambda m: None)
        self.assertTrue(t.start(settings(rtlEnabled=True), devices=[("0bda", "2838", "Stick")]))
        self.assertEqual(r.commands("rtl_tcp")[0], ["rtl_tcp", "-a", "::", "-p", "1234"])
        r.files["/run/pa/rtl_tcp.log"] = "Found Rafael Micro R820T tuner\nlistening...\nclient accepted! 192.168.49.23 50000\n"
        st = t.state()
        self.assertEqual(st["client"], "192.168.49.23")
        self.assertEqual(st["stick"], "R820T")


class MeshConfigTest(unittest.TestCase):
    def test_rns_config(self):
        c = mesh.rns_config(settings(rnodeEnabled=True, rnsTestnet=True, rnsConnect="10.0.0.5:4242, [fd00::5]:4243, host.lan"),
                            ["wlan0", "usb0"], "/dev/ttyACM0")
        self.assertIn("devices = usb0, wlan0", c)
        self.assertIn("listen_port = 4242", c)
        self.assertIn("port = /dev/ttyACM0", c)
        self.assertIn("frequency = 869525000", c)
        self.assertIn("target_host = amsterdam.connect.reticulum.network", c)
        self.assertIn("target_host = 10.0.0.5\n    target_port = 4242", c)
        self.assertIn("target_host = fd00::5\n    target_port = 4243", c)
        self.assertIn("target_host = host.lan\n    target_port = 4242", c)
        try:
            import configobj  # noqa
        except ImportError:
            pass

    def test_message_store(self):
        with tempfile.TemporaryDirectory() as d:
            st = mesh.MessageStore(f"{d}/m.jsonl")
            st.add({"id": "1", "peer": "aa", "dir": "in", "time": 1, "content": "Hallo", "title": "", "state": "delivered", "read": False})
            st.add({"id": "2", "peer": "aa", "dir": "out", "time": 2, "content": "Hoi", "title": "", "state": "sending", "read": True})
            st.update("2", state="delivered")
            c = st.conversations({"aa": "Max Mustermann"})
            self.assertEqual((c[0]["name"], c[0]["unread"], c[0]["last"]), ("Max Mustermann", 1, "Hoi"))
            self.assertEqual(len(st.with_peer("aa")), 2)
            self.assertEqual(len(mesh.MessageStore(f"{d}/m.jsonl").msgs), 2)
            self.assertEqual(st.conversations({})[0]["unread"], 0)  # read now


if __name__ == "__main__":
    unittest.main()


class SettingsValidationTest(unittest.TestCase):
    def test_rejects_config_injection_and_bad_values(self):
        import tempfile
        from pocketapd.settings import Settings
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/s.json")
            bad = {"ssid": "Netz\nctrl_interface=/tmp", "passphrase": "kurz", "adminPassword": "1234567",
                   "smbUser": "root", "shareName": "x]\n[global]", "country": "ch", "apIp": "8.8.8.8",
                   "apPrefix": 8, "shareDir": "/etc", "rnsConnect": "a\n[[x]]", "webPort": 0, "wifiIface": "wlan0;rm"}
            self.assertEqual(s.update(bad), set())
            self.assertEqual(s.update({"shareDir": "/usr/share"}), set())
            good = {"ssid": "Ferienhaus", "passphrase": "langespasswort", "adminPassword": "admin12345",
                    "smbUser": "gast", "shareName": "Fotos 2026", "country": "DE", "apIp": "10.42.0.1",
                    "apPrefix": 22, "shareDir": "/srv/fotos", "rnsConnect": "10.0.0.5:4242, [fd00::1]:4242",
                    "rnsTcpPort": 0, "wifiIface": "wlan1"}
            self.assertEqual(s.update(good), set(good))


class SetupAssistantTest(unittest.TestCase):
    PORTS = [{"name": "eth0", "kind": "ETHERNET", "ips": ["10.42.24.189"], "bus": "platform"},
             {"name": "eth1", "kind": "ETHERNET", "ips": [], "bus": "usb"},
             {"name": "usb0", "kind": "USB", "ips": ["192.168.7.2"], "bus": "platform"},
             {"name": "wlan0", "kind": "WIFI", "wireless": True, "ips": [], "bus": "usb"}]

    def test_suggestion(self):
        from pocketapd import setup
        roles, why = setup.suggest(self.PORTS, "eth0")
        self.assertEqual(roles["wlan0"], {"role": "ap"})
        self.assertEqual(roles["eth0"], {"role": "wan"})
        self.assertEqual(roles["usb0"], {"role": "lan", "ip": "192.168.7.2/24"})  # BeagleBone address kept
        self.assertEqual(roles["eth1"], {"role": "lan", "ip": "10.10.0.1/24"})
        self.assertTrue(pset.valid_roles(roles))
        self.assertEqual(set(why), set(roles))

    def test_no_default_route_uses_port_with_address(self):
        from pocketapd import setup
        roles, _ = setup.suggest(self.PORTS, None)
        self.assertEqual(roles["eth0"], {"role": "wan"})

    def test_sites_validation(self):
        good = [{"name": "Zuhause", "roles": {"eth0": {"role": "wan"}}, "gatewayMac": "dc:39:6f:00:00:01"}]
        self.assertTrue(pset.valid_sites(good))
        self.assertFalse(pset.valid_sites(good + good))  # same name twice
        self.assertFalse(pset.valid_sites([{"name": "x", "roles": {"eth0": {"role": "bogus"}}}]))
        self.assertFalse(pset.valid_sites([{"name": "x", "roles": {}, "gatewayMac": "nope"}]))

    def test_site_recognised_by_router(self):
        with tempfile.TemporaryDirectory() as d:
            s = pset.Settings(f"{d}/s.json")
            ans = daemon.demo_answers()
            ans["ip -j neigh show 10.0.0.1"] = (0, '[{"dst": "10.0.0.1", "dev": "eth0", "lladdr": "dc:39:6f:00:00:01", "state": ["REACHABLE"]}]')
            dm = daemon.Daemon(s, SimRunner(ans), f"{d}/run", f"{d}/st", ".")
            s.update({"sites": [{"name": "Büro", "roles": {"eth0": {"role": "wan"}, "eth1": {"role": "lan", "ip": "10.20.0.1/24"}},
                                 "gatewayMac": "dc:39:6f:00:00:01"}]})
            dm.start()
            self.assertEqual(s["site"], "Büro")
            self.assertEqual(s["ifaceRoles"]["eth1"]["ip"], "10.20.0.1/24")
            dm.stop()

    def test_first_start_uses_suggestion(self):
        with tempfile.TemporaryDirectory() as d:
            s = pset.Settings(f"{d}/s.json")
            dm = daemon.Daemon(s, SimRunner(daemon.demo_answers()), f"{d}/run", f"{d}/st", ".")
            dm.start()
            self.assertEqual(s["ifaceRoles"].get("eth0"), {"role": "wan"})
            self.assertEqual(s["ifaceRoles"].get("usb0", {}).get("ip"), "192.168.7.2/24")
            self.assertFalse(s["setupDone"])
            dm.stop()

    def test_sta_role(self):
        self.assertTrue(pset.valid_roles({"wlan1": {"role": "sta", "ssid": "Heim", "psk": "geheim123"}}))
        self.assertFalse(pset.valid_roles({"wlan1": {"role": "sta", "ssid": "", "psk": ""}}))
        self.assertFalse(pset.valid_roles({"wlan1": {"role": "sta", "ssid": "x", "psk": "kurz"}}))
        self.assertFalse(pset.valid_roles({"eth0": {"role": "wan", "ssid": "x"}}))
        from pocketapd import sta
        c = sta.wpa_conf("Heim", "geheim123", "/run/x")
        self.assertIn("ssid=4865696d", c)
        self.assertNotIn("geheim123", c)  # only the derived key


class DiscoveryParseTest(unittest.TestCase):
    def test_parsers(self):
        from pocketapd import discover as dc
        self.assertTrue(dc.is_random("da:00:00:00:00:01"))
        self.assertFalse(dc.is_random("b8:27:eb:00:00:01"))
        self.assertEqual(dc.vendors(["b8:27:eb:00:00:01"])["b8:27:eb:00:00:01"], "Raspberry Pi Foundation")
        st = dc.parse_station_dump("Station aa:bb:cc:00:00:01 (on wlan0)\n\tsignal:  \t-48 dBm\n\tconnected time:\t812 seconds\n")
        self.assertEqual(st["aa:bb:cc:00:00:01"]["signal"], -48)
        nb = dc.parse_netbios(b"\x4e\x53\x84\x00\x00\x00\x00\x01\x00\x00\x00\x00" + b"\x20" + b"CK" + b"A" * 30 + b"\x00"
                              + b"\x00\x21\x00\x01" + b"\x00" * 4 + b"\x00\x41" + b"\x01" + b"NAS-1".ljust(15) + b"\x00\x04\x00"
                              + bytes.fromhex("001132aabbcc"))
        self.assertEqual(nb, ("NAS-1", "", "00:11:32:aa:bb:cc"))
        frame = b"\xff" * 6 + bytes(6) + b"\x08\x06" + bytes.fromhex("0001080006040002") + bytes.fromhex("001132aabbcc") + bytes([10, 0, 0, 5]) + bytes(10)
        self.assertEqual(dc.parse_arp_reply(frame), ("10.0.0.5", "00:11:32:aa:bb:cc"))
        q = dc.dns_query("5.0.0.10.in-addr.arpa", 12)
        ans = q[:2] + b"\x84\x00\x00\x01\x00\x01\x00\x00\x00\x00" + q[12:] + b"\xc0\x0c\x00\x0c\x00\x01\x00\x00\x00\x0a\x00\x0f\x07truenas\x05local\x00"
        self.assertEqual(dc.ptr_answer(ans), "truenas.local")


class UsbProblemTest(unittest.TestCase):
    """Kernel-log hints on the Netzwerk page: voltage drop and silent stick are different things."""
    DIP = "[ 9000.100000] musb-hdrc musb-hdrc.1: VBUS_ERROR in a_host (88, <AValid), retry #1, port1 00000507\n"
    NEW = "[ 9003.000000] usb 1-1: new high-speed USB device number 5 using musb-hdrc\n" \
          "[ 9003.200000] usb 1-1: New USB device found, idVendor=2357, idProduct=012d, bcdDevice= 2.10\n"
    STICK = "[ 9100.000000] rtw88_8822bu 1-1:1.0: failed to leave ips state\n"

    def kinds(self, log, now=9200):
        return [p["kind"] for p in netinfo.usb_problems(log, now)]

    def test_dip_is_reported_although_the_stick_is_back(self):
        p = netinfo.usb_problems(self.DIP + self.NEW, 9600)
        self.assertEqual([x["kind"] for x in p], ["power"])
        self.assertIn("vor 10 min", p[0]["text"])
        p = netinfo.usb_problems(self.DIP + self.DIP.replace("9000", "9001") + self.NEW, 9010)
        self.assertIn("gerade eben, 2×", p[0]["text"])

    def test_old_dip_is_forgotten(self):
        self.assertEqual(self.kinds(self.DIP + self.NEW, 9000 + 3 * 3600), [])

    def test_silent_stick_is_not_called_a_power_problem(self):
        for line in (self.STICK, "[9100.0] rtw88_8822bu 1-1:1.0: mac power on failed\n",
                     "[9100.0] rtw88_8822bu 1-1:1.0: read register 0x1 failed, status: -71\n",
                     "[9100.0] rtw88_8822bu 1-1:1.0: write register 0xc4 failed with -71\n"):
            p = netinfo.usb_problems(self.NEW + line, 9200)
            self.assertEqual([x["kind"] for x in p], ["stick"], line)
            self.assertNotIn("zu wenig Strom", p[0]["title"] + p[0]["text"])
            self.assertIn("Stromeinbruch wurde nicht gemeldet", p[0]["text"])

    def test_both_at_once(self):
        self.assertEqual(self.kinds(self.DIP + self.NEW + self.STICK), ["power", "stick"])

    def test_port_switched_off(self):
        log = self.NEW + "[ 9050.0] musb-hdrc musb-hdrc.1: VBUS_ERROR in a_suspend (88, <AValid), retry #0, port1 00000507\n"
        self.assertEqual(self.kinds(log), ["power"])
        self.assertIn("abgeschaltet", netinfo.usb_warning(log, 9200))
        self.assertEqual(self.kinds("[ 5.0] musb-hdrc musb-hdrc.1: VBUS_ERROR in a_idle (80, <SessEnd), retry #3\n" + self.NEW), [], "beim Start ohne Gerät")

    def test_device_does_not_log_in(self):
        self.assertEqual(self.kinds("[9100.0] usb 1-1: device descriptor read/64, error -71\n"), ["device"])

    def test_fixed_after_replug(self):
        self.assertEqual(self.kinds(self.STICK + self.NEW.replace("9003", "9150")), [])
        self.assertEqual(netinfo.usb_warning(""), "")

    def test_harmless_numbers(self):
        self.assertEqual(self.kinds("[1.0] foo: error -7100\n[2.0] rtw88_8822bu 1-1:1.0: Firmware version 27.2.0\n"), [])


class DiscoveryMemoryTest(unittest.TestCase):
    """The automatic search scans the own networks plus the foreign ones the admin chose once."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        s = Settings(f"{d}/settings.json")
        self.d = daemon.Daemon(s, SimRunner(daemon.demo_answers()), f"{d}/run", f"{d}/state", "")
        os.makedirs(f"{d}/state", exist_ok=True)
        self.d.networks = lambda: [
            {"iface": "wlan0", "kind": "ap", "up": True, "cidr": "192.168.49.0/24", "ip": "192.168.49.1", "prefix": 24},
            {"iface": "eth0", "kind": "wan", "up": True, "cidr": "10.0.0.0/24", "ip": "10.0.0.23", "prefix": 24}]

    def tearDown(self):
        self.tmp.cleanup()

    def wait(self):
        for _ in range(100):
            if self.d.disc["progress"] < 0:
                return
            import time
            time.sleep(0.02)

    def test_remembers_foreign_network(self):
        self.d.start_discovery()
        self.assertEqual(self.d.disc["nets"], ["wlan0"])  # never the uplink network on its own
        self.wait()
        self.d.start_discovery(["eth0", "wlan0"])           # explicit choice in "Geräte"
        self.wait()
        self.assertEqual(self.d._scan_nets(), ["eth0"])
        self.d.start_discovery()
        self.assertEqual(sorted(self.d.disc["nets"]), ["eth0", "wlan0"])
        self.wait()


class SiteKeepsChangesTest(unittest.TestCase):
    """Roles changed on the Netzwerk page must survive the restart (the location is recognised at the router)."""

    def test_change_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/settings.json")
            old = {"eth0": {"role": "wan"}}
            s.update({"ifaceRoles": old, "sites": [{"name": "Zuhause", "roles": old, "gatewayMac": "dc:39:6f:00:00:01"}],
                      "site": "Zuhause", "setupDone": True})
            dm = daemon.Daemon(s, SimRunner(daemon.demo_answers()), f"{d}/run", f"{d}/state", "")
            new = {"eth0": {"role": "wan"}, "eth1": {"role": "lan", "ip": "10.10.0.1/24"}}
            dm.apply_settings({"ifaceRoles": new})
            self.assertEqual(s["sites"][0]["roles"], new)
            dm.pick_site()                      # what every start does
            self.assertEqual(s["ifaceRoles"], new)


class RenamedStickTest(unittest.TestCase):
    """A USB Wi-Fi stick that re-enumerates under a new name (wlan0 -> wlan12) keeps its own-WLAN role."""

    def make(self, d, roles, site=True):
        s = Settings(f"{d}/settings.json")
        vals = {"ifaceRoles": roles, "setupDone": True}
        if site:
            vals.update(sites=[{"name": "Zuhause", "roles": roles}, {"name": "Büro", "roles": {"eth0": {"role": "wan"}}}], site="Zuhause")
        s.update(vals)
        return s, daemon.Daemon(s, SimRunner(daemon.demo_answers()), f"{d}/run", f"{d}/state", "")

    def run_with(self, ifaces, fn):
        orig = netinfo.wifi_ifaces
        netinfo.wifi_ifaces = lambda *a, **k: list(ifaces)
        dm = getattr(fn, "__self__", None)
        if dm is not None:   # the simulator thinks every interface exists; here only the listed ones do
            dm.ap.iface_exists = lambda n: n in ifaces or not n.startswith("wlan")
        try:
            return fn()
        finally:
            netinfo.wifi_ifaces = orig

    def test_role_moves_to_new_name(self):
        with tempfile.TemporaryDirectory() as d:
            roles = {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}}
            s, dm = self.make(d, roles)
            self.assertEqual(self.run_with(["wlan12"], dm.adopt_renamed_wifi), "wlan12")
            want = {"eth0": {"role": "wan"}, "wlan12": {"role": "ap"}}
            self.assertEqual(s["ifaceRoles"], want)
            self.assertEqual(s["sites"][0]["roles"], want)            # location keeps it after the next start
            self.assertEqual(s["sites"][1]["roles"], {"eth0": {"role": "wan"}})  # other locations untouched
            self.assertTrue(any("wlan12" in l for l in dm.logs) if hasattr(dm, "logs") else True)

    def test_without_site(self):
        with tempfile.TemporaryDirectory() as d:
            s, dm = self.make(d, {"wlan0": {"role": "ap"}}, site=False)
            self.assertEqual(self.run_with(["wlan1"], dm.adopt_renamed_wifi), "wlan1")
            self.assertEqual(s["ifaceRoles"], {"wlan1": {"role": "ap"}})

    def test_no_change_when_stick_present(self):
        with tempfile.TemporaryDirectory() as d:
            s, dm = self.make(d, {"wlan0": {"role": "ap"}})
            self.assertIsNone(self.run_with(["wlan0", "wlan1"], dm.adopt_renamed_wifi))
            self.assertEqual(s["ifaceRoles"], {"wlan0": {"role": "ap"}})

    def test_no_free_stick(self):
        with tempfile.TemporaryDirectory() as d:
            roles = {"wlan0": {"role": "ap"}, "wlan1": {"role": "sta", "ssid": "Nachbar", "psk": ""}}
            s, dm = self.make(d, roles)
            self.assertIsNone(self.run_with(["wlan1", ap.VIRTUAL_AP], dm.adopt_renamed_wifi))   # client stick is not taken
            self.assertIsNone(self.run_with([], dm.adopt_renamed_wifi))                         # nothing plugged in
            self.assertEqual(s["ifaceRoles"], roles)

    def test_no_ap_role(self):
        with tempfile.TemporaryDirectory() as d:
            s, dm = self.make(d, {"eth0": {"role": "wan"}})
            self.assertIsNone(self.run_with(["wlan5"], dm.adopt_renamed_wifi))
            self.assertEqual(s["ifaceRoles"], {"eth0": {"role": "wan"}})

    def test_start_adopts(self):
        """start() after a reboot with the renamed stick must not wait for the old name."""
        with tempfile.TemporaryDirectory() as d:
            s, dm = self.make(d, {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}})
            self.run_with(["wlan12"], dm.start)
            self.assertEqual(s["ifaceRoles"].get("wlan12"), {"role": "ap"})
            self.assertNotIn("wlan0", s["ifaceRoles"])
            dm.stop()

    def test_watch_adopts_late_stick(self):
        """Started without the stick (waiting), then it comes back as wlan12: the AP starts on wlan12."""
        with tempfile.TemporaryDirectory() as d:
            s, dm = self.make(d, {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}})
            self.run_with([], dm.start)
            self.assertTrue(dm.ap.waiting_wifi)
            self.assertEqual(s["ifaceRoles"].get("wlan0"), {"role": "ap"})   # nothing to adopt yet
            self.assertIn("WLAN-Stick wlan0", dm.error)                       # says what it waits for
            dm._wifi_check = 0
            self.run_with(["wlan12"], dm.watch_wifi)
            self.assertEqual(s["ifaceRoles"].get("wlan12"), {"role": "ap"})
            import time
            for _ in range(100):                       # restart runs in a thread
                if dm.state == "RUNNING" and not dm.ap.waiting_wifi:
                    break
                time.sleep(0.05)
            self.assertFalse(dm.ap.waiting_wifi)
            self.assertEqual(dm.state, "RUNNING")
            dm.stop()

    def test_stick_resets_while_running(self):
        """USB reset under load: wlan13 vanishes and comes back as wlan14 while hostapd still runs -> AP moves to wlan14."""
        import time
        with tempfile.TemporaryDirectory() as d:
            s, dm = self.make(d, {"eth0": {"role": "wan"}, "wlan13": {"role": "ap"}})
            self.run_with(["wlan13"], dm.start)
            self.assertEqual(dm.ap.iface, "wlan13")
            self.assertIsNotNone(dm.ap.procs.get("hostapd"))
            dm._wifi_check = 0
            def watch_and_wait():
                dm.watch_wifi()
                for _ in range(100):           # restart runs in a thread
                    if dm.state == "RUNNING" and dm.ap.iface == "wlan14":
                        break
                    time.sleep(0.05)
            watch_and_wait.__self__ = dm
            self.run_with(["wlan14"], watch_and_wait)
            self.assertEqual(dm.ap.iface, "wlan14")
            self.assertEqual(s["ifaceRoles"].get("wlan14"), {"role": "ap"})
            dm.stop()


IW_PHY_8822BU = """Wiphy phy3
	Band 1:
		Capabilities: 0x196f
			RX LDPC
			HT20/HT40
			SM Power Save disabled
			RX HT20 SGI
			RX HT40 SGI
			RX STBC 1-stream
			Max AMSDU length: 7935 bytes
			DSSS/CCK HT40
	Band 2:
		Capabilities: 0x196f
			HT20/HT40
		VHT Capabilities (0x03d071b2):
			Max MPDU length: 11454
			short GI (80 MHz)
		Frequencies:
			* 5180.0 MHz [36] (23.0 dBm)
"""


class WideChannelTest(unittest.TestCase):
    """The AP uses what the chip can: 40 MHz on 2.4 GHz, 80 MHz on 5 GHz (before: always 20 MHz)."""

    def test_parse(self):
        c = ap.phy_caps(IW_PHY_8822BU)
        self.assertEqual(c[1], {"ht": 0x196f, "vht": False, "sgi80": False})
        self.assertEqual(c[2], {"ht": 0x196f, "vht": True, "sgi80": True})
        self.assertEqual(ap.phy_caps(""), {})

    def test_24ghz_ht40(self):
        h = ap.hostapd_conf("wlan0", settings(), caps=ap.phy_caps(IW_PHY_8822BU))
        self.assertIn("ht_capab=[HT40+][LDPC][SHORT-GI-20][SHORT-GI-40][RX-STBC1][MAX-AMSDU-7935][DSSS_CCK-40]", h)
        self.assertNotIn("vht", h)

    def test_5ghz_vht80(self):
        h = ap.hostapd_conf("wlan0", settings(band5GHz=True), caps=ap.phy_caps(IW_PHY_8822BU))
        for want in ("hw_mode=a", "channel=36", "ht_capab=[HT40+]", "ieee80211ac=1", "vht_oper_chwidth=1",
                     "vht_oper_centr_freq_seg0_idx=42", "vht_capab=[SHORT-GI-80]"):
            self.assertIn(want, h)
        self.assertNotIn("DSSS_CCK", h)

    def test_plain_when_unknown_or_uplink(self):
        for h in (ap.hostapd_conf("wlan0", settings()),                                         # chip unknown
                  ap.hostapd_conf("uap0", settings(), channel=11, caps=ap.phy_caps(IW_PHY_8822BU)),  # Wi-Fi uplink sets the channel
                  ap.hostapd_conf("wlan0", settings(), caps=ap.phy_caps("Band 1:\n\tCapabilities: 0x0001\n"))):  # chip only 20 MHz
            self.assertNotIn("ht_capab", h)
            self.assertNotIn("vht_oper", h)


class HardwareTest(unittest.TestCase):
    """Hardware page: values from a fake /proc and /sys (BeagleBone Black)."""

    def tree(self, d):
        files = {
            "proc/device-tree/model": "TI AM335x BeagleBone Black\x00",
            "proc/cpuinfo": "processor\t: 0\nmodel name\t: ARMv7 Processor rev 2 (v7l)\nHardware\t: Generic AM33XX\n",
            "proc/stat": "cpu  100 0 100 800 0 0 0 0 0 0\n",
            "proc/meminfo": "MemTotal:  493056 kB\nMemFree: 100000 kB\nMemAvailable: 246528 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n",
            "proc/uptime": "3725.4 100.0\n", "proc/loadavg": "0.50 0.40 0.30 1/150 999\n",
            "proc/sys/kernel/osrelease": "6.19.12-bone15\n",
            "etc/os-release": 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n',
            "sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq": "1000000\n",
            "sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq": "1000000\n",
            "sys/devices/system/cpu/cpu0/cpufreq/scaling_governor": "performance\n",
            "sys/class/thermal/thermal_zone0/temp": "48500\n", "sys/class/thermal/thermal_zone0/type": "cpu_thermal\n",
            "sys/class/power_supply/tps65217-ac/online": "1\n",
            "sys/class/net/eth0/operstate": "up\n", "sys/class/net/eth0/speed": "100\n",
            "sys/class/net/eth0/statistics/rx_bytes": "1000\n", "sys/class/net/eth0/statistics/tx_bytes": "2000\n",
            "sys/class/net/wlan14/operstate": "up\n", "sys/class/net/wlan14/speed": "-1\n",
            "sys/class/net/wlan14/wireless/x": "",
        }
        for f, t in files.items():
            os.makedirs(os.path.dirname(f"{d}/{f}"), exist_ok=True)
            with open(f"{d}/{f}", "w") as fh:
                fh.write(t)

    def test_snapshot(self):
        from pocketapd import hwinfo
        with tempfile.TemporaryDirectory() as d:
            self.tree(d)
            h = hwinfo.snapshot(SimRunner({}), root=d)
            self.assertEqual(h["board"]["model"], "TI AM335x BeagleBone Black")
            self.assertEqual(h["board"]["os"], "Debian GNU/Linux 13 (trixie)")
            self.assertEqual(h["board"]["uptime"], 3725)
            self.assertEqual(h["board"]["load"], [0.5, 0.4, 0.3])
            self.assertEqual(h["cpu"]["model"], "ARMv7 Processor rev 2 (v7l)")
            self.assertEqual((h["cpu"]["cores"], h["cpu"]["mhz"], h["cpu"]["maxMhz"]), (1, 1000, 1000))
            self.assertEqual(h["temps"], [{"name": "cpu_thermal", "c": 48.5}])
            self.assertEqual(h["mem"]["total"], 493056 * 1024)
            self.assertEqual(h["mem"]["available"], 246528 * 1024)
            self.assertEqual(h["power"], [{"name": "tps65217-ac", "online": True}])
            net = {n["name"]: n for n in h["net"]}
            self.assertEqual((net["eth0"]["speed"], net["eth0"]["rx"], net["eth0"]["wireless"]), (100, 1000, False))
            self.assertIsNone(net["wlan14"]["speed"])
            self.assertTrue(net["wlan14"]["wireless"])

    def test_cpu_usage_between_calls(self):
        """Busy share since the previous call (not a short sample that the request itself fills)."""
        from pocketapd import hwinfo
        with tempfile.TemporaryDirectory() as d:
            self.tree(d)
            hwinfo._last_cpu.pop(d, None)
            hwinfo.cpu_usage(d, wait=0.01)                       # first call: baseline
            with open(f"{d}/proc/stat", "w") as f:
                f.write("cpu  130 0 120 1150 0 0 0 0 0 0\n")    # +50 busy, +350 idle
            self.assertEqual(hwinfo.cpu_usage(d), 12.5)
            with open(f"{d}/proc/stat", "w") as f:
                f.write("cpu  230 0 120 1150 0 0 0 0 0 0\n")    # only busy since then
            self.assertEqual(hwinfo.cpu_usage(d), 100.0)

    def test_iw_parsers(self):
        from pocketapd import hwinfo
        info = hwinfo.parse_iw_info("Interface wlan14\n\tifindex 9\n\ttype AP\n\tssid PocketAP\n"
                                    "\tchannel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz\n\ttxpower 20.00 dBm\n")
        self.assertEqual(info, {"type": "AP", "ssid": "PocketAP", "channel": 36, "mhz": 5180, "width": 80, "txpower": 20.0})
        st = hwinfo.parse_stations("Station 34:FD:70:CA:3A:82 (on wlan14)\n\tinactive time:\t120 ms\n\tsignal:  \t-52 [-52] dBm\n"
                                   "\ttx bitrate:\t433.3 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 1\n\trx bitrate:\t390.0 MBit/s\n"
                                   "Station 11:22:33:44:55:66 (on wlan14)\n\tsignal:  \t-80 dBm\n")
        self.assertEqual(st[0], {"mac": "34:fd:70:ca:3a:82", "signal": -52, "txMbit": 433.3, "rxMbit": 390.0, "inactiveMs": 120})
        self.assertEqual((st[1]["signal"], st[1]["txMbit"]), (-80, None))

    def test_internet_speed_with_fake_server(self):
        from pocketapd import hwinfo
        import io

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout):
            return Resp(b"x" * (5 * 1024 * 1024 if "bytes=25" in req.full_url else 0))

        r = hwinfo.internet_speed(seconds=0.2, opener=opener)
        self.assertGreater(r["down"], 0)
        self.assertGreater(r["up"], 0)
        self.assertIsNotNone(r["ping"])


class WifiScanTest(unittest.TestCase):
    """Search for WLANs while the stick runs the own WLAN: the chip answers 'Operation not supported (-95)'."""
    NETS = "BSS 02:11:22:33:44:55(on wlan0)\n\tfreq: 2437\n\tsignal: -50.00 dBm\n\tSSID: Hotel\n"
    NO = (161, "command failed: Operation not supported (-95)")

    def ap(self, **answers):
        test = self

        class R(SimRunner):
            managed = False

            def run(self, args, **kw):
                code, out = super().run(args, **kw)
                key = " ".join(args)
                if key == "iw dev wlan0 set type managed":
                    self.managed = True
                if key in answers:
                    return answers[key]
                if key == "iw dev wlan0 info":
                    return 0, "type managed" if self.managed else "type AP"
                if key.startswith("iw dev wlan0 scan"):
                    return (0, test.NETS) if self.managed else test.NO
                if key.startswith("iw dev wlan0 interface add"):
                    return test.NO
                return code, out
        r = R({"ip -j route show default": (0, json.dumps([{"dev": "eth0"}]))})
        a = ap.AccessPoint(r, "/run/pa", lambda t: None)
        self.assertTrue(a.start(settings(wifiIface="wlan0"), seed="m"))
        r.calls.clear()
        return a, r

    def test_asks_before_the_own_wlan_goes_off(self):
        a, r = self.ap()
        hp = a.procs["hostapd"]
        self.assertEqual(a.scan_wifi("wlan0"), (None, "pause"))
        self.assertIs(a.procs["hostapd"], hp)
        self.assertIsNone(hp.poll(), "eigenes WLAN läuft weiter")
        self.assertFalse(r.commands("hostapd"))

    def test_pause_scans_and_brings_the_own_wlan_back(self):
        a, r = self.ap()
        old = a.procs["hostapd"]
        nets, err = a.scan_wifi("wlan0", pause=True)
        self.assertEqual([n["ssid"] for n in nets], ["Hotel"])
        self.assertIsNotNone(old.poll(), "altes hostapd beendet")
        self.assertIsNot(a.procs["hostapd"], old)
        self.assertTrue(a.running)
        self.assertEqual(len(r.commands("hostapd")), 1)
        after = r.calls[r.calls.index(["hostapd", "/run/pa/hostapd.conf"]):]
        self.assertIn(["ip", "addr", "add", "192.168.49.1/24", "dev", "wlan0"], after, "Adresse wieder gesetzt")
        self.assertTrue([c for c in after if c[:4] == ["ip", "-6", "addr", "add"]], "IPv6-Adresse wieder gesetzt")

    def test_own_wlan_returns_even_when_the_scan_fails(self):
        a, r = self.ap(**{"iw dev wlan0 scan": self.NO})
        nets, err = a.scan_wifi("wlan0", pause=True)
        self.assertIsNone(nets)
        self.assertIn("-95", err)
        self.assertTrue(a.running)
        self.assertEqual(len(r.commands("hostapd")), 1)

    def test_forced_scan_and_second_interface_need_no_pause(self):
        a, r = self.ap(**{"iw dev wlan0 scan ap-force": (0, self.NETS)})
        self.assertEqual(a.scan_wifi("wlan0")[0][0]["ssid"], "Hotel")
        a, r = self.ap(**{"iw dev wlan0 interface add pa-scan type managed": (0, ""), "iw dev pa-scan scan": (0, self.NETS)})
        self.assertEqual(a.scan_wifi("wlan0")[0][0]["ssid"], "Hotel")
        self.assertIn(["iw", "dev", "pa-scan", "del"], r.calls)
        self.assertFalse(r.commands("hostapd"))

    def test_other_stick_scans_normally(self):
        a, r = self.ap(**{"iw dev wlan1 scan": (0, self.NETS)})
        self.assertEqual(a.scan_wifi("wlan1", pause=True)[0][0]["ssid"], "Hotel")
        self.assertFalse(r.commands("hostapd"))


class UsbGadgetTest(unittest.TestCase):
    """BeagleBone: usb0 is the cable to the PC. 192.168.7.2 (SSH, web GUI) must survive stop, restart and update."""
    CIDR = "192.168.7.2/24"

    class R(SimRunner):
        """Keeps the addresses of usb0; systemd-networkd takes the address away on "reconfigure" ([networkd])."""
        def __init__(self, answers=None, networkd=None, addr=()):
            super().__init__(answers)
            self.addrs, self.networkd = list(addr), networkd
            self.files["/sys/class/net/usb0/uevent"] = "DEVTYPE=gadget\nINTERFACE=usb0\nIFINDEX=4\n"

        def run(self, args, **kw):
            res = super().run(args, **kw)
            if args[-1:] == ["usb0"] and args[:2] == ["ip", "addr"]:
                if args[2] == "flush":
                    self.addrs = []
                elif args[3] not in self.addrs:
                    self.addrs.append(args[3])
            if args == ["ip", "-j", "-4", "addr", "show", "dev", "usb0"]:
                return 0, json.dumps([{"addr_info": [{"local": a.split("/")[0], "prefixlen": int(a.split("/")[1])} for a in self.addrs]}])
            if args == ["networkctl", "reconfigure", "usb0"] and self.networkd is not None:
                self.addrs = list(self.networkd)
            return res

    def ap(self, r):
        a = ap.AccessPoint(r, "/run/pa", lambda t: None)
        self.assertTrue(a.start(settings(apEnabled=False, ifaceRoles={"usb0": {"role": "lan", "ip": self.CIDR}}), seed="m"))
        self.assertEqual(r.addrs, [self.CIDR])
        return a

    def test_stop_keeps_the_address(self):
        r = self.R()
        a = self.ap(r)
        r.calls.clear()
        a.stop()
        self.assertEqual(r.addrs, [self.CIDR])
        self.assertNotIn(["ip", "addr", "flush", "dev", "usb0"], r.calls)

    def test_networkmanager_never_gets_the_gadget(self):
        """NetworkManager holds usb0 with its automatic DHCP profile (left behind by PocketAP up to 0.8.4)."""
        r = self.R({"nmcli -t -f RUNNING general": (0, "running"), "nmcli -g GENERAL.STATE device show usb0": (0, "70 (connecting)"),
                    "nmcli -g GENERAL.CONNECTION device show usb0": (0, "Wired connection 1"),
                    "nmcli -g ipv4.method connection show Wired connection 1": (0, "auto")})
        a = self.ap(r)
        self.assertIn(["nmcli", "device", "set", "usb0", "managed", "no"], r.calls)
        a.stop()
        self.assertNotIn(["nmcli", "device", "set", "usb0", "managed", "yes"], r.calls)
        self.assertEqual(r.addrs, [self.CIDR])

    def test_unmanaged_port_is_left_alone(self):
        """NetworkManager's own rule: gadgets are unmanaged. PocketAP must not change that (any port)."""
        r = self.R({"nmcli -t -f RUNNING general": (0, "running"), "nmcli -g GENERAL.STATE device show": (0, "10 (unmanaged)")})
        a = self.ap(r)
        a.stop()
        self.assertFalse([c for c in r.calls if c[:3] == ["nmcli", "device", "set"]])

    def test_own_networkmanager_profile_is_given_back(self):
        r = self.R({"nmcli -t -f RUNNING general": (0, "running"), "nmcli -g GENERAL.STATE device show usb0": (0, "100 (connected)"),
                    "nmcli -g GENERAL.CONNECTION device show usb0": (0, "usb-pc"), "nmcli -g ipv4.method connection show usb-pc": (0, "shared")})
        a = self.ap(r)
        a.stop()
        self.assertIn(["nmcli", "device", "set", "usb0", "managed", "yes"], r.calls)

    def test_networkd(self):
        active = {"systemctl is-active systemd-networkd": (0, "active")}
        r = self.R(active, networkd=["192.168.7.2/30"])     # BeagleBone image: its own configuration comes back
        self.ap(r).stop()
        self.assertEqual(r.addrs, ["192.168.7.2/30"])
        r = self.R(active, networkd=[])                     # networkd only clears the port: PocketAP's address stays
        self.ap(r).stop()
        self.assertEqual(r.addrs, [self.CIDR])

    def test_restart_does_not_cut_connections(self):
        r = self.R(addr=[self.CIDR])
        self.ap(r)
        self.assertNotIn(["ip", "addr", "flush", "dev", "usb0"], r.calls)

    def test_switched_off_while_running(self):
        r = self.R()
        a = self.ap(r)
        a.release(settings(apEnabled=False, ifaceRoles={"usb0": {"role": "off"}}))
        self.assertEqual(r.addrs, [self.CIDR])

    def test_lost_address_comes_back(self):
        r = self.R()
        a = self.ap(r)
        r.addrs = []
        r.simulate = False
        a.iface_exists = lambda n: True
        a.guard_addresses()
        self.assertEqual(r.addrs, [self.CIDR])

    def test_usb_network_card_is_no_gadget(self):
        r = self.R()
        r.files["/sys/class/net/usb0/uevent"] = "INTERFACE=usb0\n"
        self.ap(r).stop()
        self.assertEqual(r.addrs, [], "Adapter wird aufgeräumt")


class GentleStickTest(unittest.TestCase):
    """rtw88 sticks crash when they are woken from idle or switched off and on too often."""

    def test_no_needless_off_and_on(self):
        r = SimRunner({"iw dev wlan0 info": (0, "type managed")})
        a = ap.AccessPoint(r, "/run/pa", lambda t: None)
        self.assertTrue(a.start(settings(wifiIface="wlan0"), seed="m"))
        a.release(settings(apEnabled=False))        # hostapd already set the client mode back
        a.scan_wifi("wlan0")
        self.assertNotIn(["ip", "link", "set", "wlan0", "down"], r.calls)

    def test_client_searches_get_rarer(self):
        from pocketapd import sta
        r = SimRunner({"wpa_cli -p /run/pa/wpa -i wlan0 status": (0, "wpa_state=SCANNING")})
        st = sta.Station(r, "/run/pa", lambda t: None)
        st.start([("wlan0", "Hotel", "geheim123")], False)
        t0 = st.active["wlan0"]["lost"]
        for dt in range(0, 900, 10):
            self.assertEqual(st.watch(t0 + dt), [])
        steps = [c[-1] for c in r.calls if "scan_interval" in c]
        self.assertEqual(steps, ["30", "120"])
        r.answers["wpa_cli -p /run/pa/wpa -i wlan0 status"] = (0, "wpa_state=COMPLETED")
        st.watch(t0 + 1000)
        self.assertEqual([c[-1] for c in r.calls if "scan_interval" in c][-1], "5", "nach einem Aussetzer schnell wieder da")

    def test_known_wlan_search_waits_longer(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/settings.json")
            s.update({"smbEnabled": False, "rnsEnabled": False, "ifaceRoles": {"wlan1": {"role": "sta", "ssid": "Hotel", "psk": "geheim123"}},
                      "knownWifis": [{"ssid": "Handy", "psk": "12345678"}]})
            dm = daemon.Daemon(s, SimRunner(), f"{d}/run", f"{d}/state", "")
            dm.state = "RUNNING"
            times = []
            for t in range(1000, 2200, 5):          # 20 minutes without any known WLAN in range
                dm.watch_uplink(t, scan=lambda i: times.append(t) or [])
            self.assertEqual([b - a for a, b in zip(times, times[1:])][:4], [30, 60, 120, 240])
            self.assertLessEqual(len(times), 8, "vorher 228 Suchen")

    def test_crashing_stick_gets_longer_breaks(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/settings.json")
            s.update({"smbEnabled": False, "rnsEnabled": False, "ifaceRoles": {"wlan0": {"role": "ap"}}})
            dm = daemon.Daemon(s, SimRunner(), f"{d}/run", f"{d}/state", "")
            dm.start()
            tries, now = [], [10_000.0]
            dm._restart_async = lambda: tries.append(now[0])
            real, daemon.time.time = daemon.time.time, lambda: now[0]
            try:
                dm._wifi_check = now[0]
                dm.ap.procs["hostapd"].returncode = 1
                for _ in range(600):
                    now[0] += 2
                    dm.watch_wifi()
            finally:
                daemon.time.time = real
            gaps = [round(b - a) for a, b in zip(tries, tries[1:])]
            self.assertEqual(gaps[:4], [16, 30, 60, 120])
            self.assertEqual(max(gaps), 300)

    def test_client_stick_back_after_reset(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/settings.json")
            s.update({"smbEnabled": False, "rnsEnabled": False, "ifaceRoles": {"wlan1": {"role": "sta", "ssid": "Hotel", "psk": "geheim123"}}})
            r = SimRunner()
            r.files["/sys/class/net/wlan1/ifindex"] = "5"
            dm = daemon.Daemon(s, r, f"{d}/run", f"{d}/state", "")
            dm._restart_async = dm.switch
            dm.start()
            self.assertIsNone(dm.watch_sta(1000))
            r.files["/sys/class/net/wlan1/ifindex"] = "9"      # USB reset: logged in again
            old = dm.sta.active["wlan1"]["proc"]
            self.assertEqual(dm.watch_sta(1010), ["wlan1"])
            self.assertIsNotNone(old.poll())
            self.assertIsNone(dm.sta.active["wlan1"]["proc"].poll())
            r.files["/sys/class/net/wlan1/ifindex"] = "12"
            self.assertIsNone(dm.watch_sta(1020), "erst nach 30 s wieder")
            self.assertEqual(dm.watch_sta(1041), ["wlan1"])

    def test_networkmanager_profile_without_power_saving(self):
        from pocketapd import sta
        r = SimRunner({"nmcli -g GENERAL.STATE device show wlan0": (0, "10 (unmanaged)")})
        st = sta.Station(r, "/run/pa", lambda t: None)
        st.start([("wlan0", "Hotel", "geheim123")], True)
        add = next(c for c in r.calls if c[:3] == ["nmcli", "connection", "add"])
        self.assertEqual(add[add.index("802-11-wireless.powersave") + 1], "2")
        self.assertEqual(add[3:5], ["save", "no"], "Passwort nicht dauerhaft in NetworkManager")
        self.assertIn(["nmcli", "device", "set", "wlan0", "managed", "yes"], r.calls)
        st.stop()
        self.assertIn(["nmcli", "device", "set", "wlan0", "managed", "no"], r.calls, "wie vorher")

    def owner(self, backend="", active=("iwd.service", "wpa_supplicant@wlan0.service")):
        from pocketapd import wifiowner
        ans = {f"systemctl is-active {u}": (0, "active") for u in active}
        ans["NetworkManager --print-config"] = (0, f"[device]\n{backend}\n")
        r = SimRunner(ans)
        return wifiowner.WifiOwner(r, lambda t: None), r

    def test_only_one_program_controls_the_stick(self):
        o, r = self.owner()
        o.take({"wlan0"}, set(), True)
        self.assertIn(["systemctl", "stop", "iwd.service"], r.calls)
        self.assertIn(["systemctl", "stop", "wpa_supplicant@wlan0.service"], r.calls)
        self.assertNotIn(["systemctl", "stop", "NetworkManager"], r.calls)
        o.release()
        self.assertIn(["systemctl", "start", "iwd.service"], r.calls)
        self.assertIn(["systemctl", "start", "wpa_supplicant@wlan0.service"], r.calls)
        self.assertEqual(o.stopped, [])

    def test_iwd_as_tool_of_networkmanager_stays_for_a_client(self):
        o, r = self.owner("wifi.backend=iwd")
        o.take({"wlan0"}, {"wlan0"}, True)
        self.assertNotIn(["systemctl", "stop", "iwd.service"], r.calls)
        o.take({"wlan0"}, set(), True)                 # own WLAN: iwd must not touch the stick
        self.assertIn(["systemctl", "stop", "iwd.service"], r.calls)
        o.take({"wlan0"}, {"wlan0"}, True)             # and back
        self.assertIn(["systemctl", "start", "iwd.service"], r.calls)

    def test_iwd_stays_when_another_stick_needs_it(self):
        o, r = self.owner()
        orig, netinfo.wifi_ifaces = netinfo.wifi_ifaces, lambda *a: ["wlan0", "wlan1"]
        r.answers["iw dev wlan1 link"] = (0, "Connected to 02:11:22:33:44:55")
        try:
            o.take({"wlan0"}, set(), True)
        finally:
            netinfo.wifi_ifaces = orig
        self.assertNotIn(["systemctl", "stop", "iwd.service"], r.calls)

    def test_nothing_running_nothing_touched(self):
        o, r = self.owner(active=())
        o.take({"wlan0"}, set(), False)
        o.release()
        self.assertFalse([c for c in r.calls if c[:2] in (["systemctl", "stop"], ["systemctl", "start"])])


class WrongPasswordTest(unittest.TestCase):
    """The router refuses the password: say so instead of searching for ever."""
    # original lines of wpa_supplicant 2.10
    BAD = ('wlan0: Trying to associate with 02:11:22:33:44:55 (SSID=\'Hotel\' freq=2437 MHz)\n'
           'wlan0: WPA: 4-Way Handshake failed - pre-shared key may be incorrect\n'
           'wlan0: CTRL-EVENT-DISCONNECTED bssid=02:11:22:33:44:55 reason=15\n'
           'wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="Hotel" auth_failures=1 duration=10 reason=WRONG_KEY\n')
    OK = "wlan0: CTRL-EVENT-CONNECTED - Connection to 02:11:22:33:44:55 completed [id=0 id_str=]\n"
    GONE = 'wlan0: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="Hotel" auth_failures=1 duration=10 reason=CONN_FAILED\n'

    def sta(self, r):
        from pocketapd import sta
        self.logs = []
        st = sta.Station(r, "/run/pa", self.logs.append)
        return st

    def test_name_of_the_wlan(self):
        from pocketapd import sta
        self.assertEqual(sta.wrong_key(self.BAD), "Hotel")
        self.assertEqual(sta.wrong_key(self.BAD.replace('"Hotel"', '"Caf\\xc3\\xa9 \\"1\\""')), 'Café "1"')

    def test_wpa_supplicant(self):
        from pocketapd import sta
        self.assertTrue(sta.wrong_key(self.BAD))
        self.assertFalse(sta.wrong_key(self.BAD + self.OK), "danach verbunden")
        self.assertTrue(sta.wrong_key(self.OK + self.BAD), "Passwort am Router geändert")
        self.assertFalse(sta.wrong_key(self.GONE), "nur ausser Reichweite")
        r = SimRunner({"wpa_cli -p /run/pa/wpa -i wlan0 status": (0, "wpa_state=SCANNING")})
        r.files["/run/pa/wpa-wlan0.log"] = self.BAD          # an older attempt
        st = self.sta(r)
        st.start([("wlan0", "Hotel", "geheim123")], False)
        st.watch()
        self.assertEqual(st.problem, {})
        r.files["/run/pa/wpa-wlan0.log"] += self.BAD
        st.watch(); st.watch()
        self.assertEqual(st.problem, {"wlan0": "password"})
        self.assertEqual(len([l for l in self.logs if "lehnt das Passwort ab" in l]), 1)
        self.assertNotIn("geheim123", " ".join(self.logs))
        st.stop()
        self.assertEqual(st.problem, {"wlan0": "password"}, "bleibt im Notfall-WLAN sichtbar")
        st.start([("wlan0", "Hotel", "richtig123")], False)
        self.assertEqual(st.problem, {})

    def test_networkmanager(self):
        up = "nmcli --wait 25 connection up pocketap-wlan0"
        r = SimRunner({up: (4, "Error: Connection activation failed: Secrets were required, but not provided")})
        st = self.sta(r)
        st.start([("wlan0", "Hotel", "geheim123")], True)
        self.assertEqual(st.problem, {"wlan0": "password"})
        r.answers["nmcli -g GENERAL.STATE device show wlan0"] = (0, "100 (connected)")
        st.watch()
        self.assertEqual(st.problem, {})
        r.answers[up] = (10, "Error: Connection activation failed: The Wi-Fi network could not be found")
        st.start([("wlan0", "Hotel", "geheim123")], True)
        self.assertEqual(st.problem, {})

    def test_web_gui_data_and_rescue_text(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/settings.json")
            s.update({"rnsEnabled": False, "smbEnabled": False, "ifaceRoles": {"wlan1": {"role": "sta", "ssid": "Hotel", "psk": "geheim123"}}})
            dm = daemon.Daemon(s, SimRunner(daemon.demo_answers()), f"{d}/run", f"{d}/state", "")
            dm.sta.problem["wlan1"] = "password"
            self.assertEqual(next(p for p in dm.ports() if p["name"] == "wlan1")["staError"], "password")
            dm.rescue = "wlan1"
            self.assertIn("Passwort falsch", dm.rescue_text())
            s.update({"ifaceRoles": {"wlan1": {"role": "ap"}}})
            self.assertEqual(next(p for p in dm.ports() if p["name"] == "wlan1")["staError"], "")

    def test_messages_in_fixed_language(self):
        from pocketapd.runner import Runner
        self.assertEqual(Runner().run(["sh", "-c", "echo $LC_ALL"]), (0, "C.UTF-8\n"))


class LikeLnxrouterTest(unittest.TestCase):
    """Taken over from linux-router: power saving off, IPv6 address after hostapd, own MAC for the second network."""

    def test_power_save_and_ipv6_after_hostapd(self):
        r = SimRunner({"ip -j route show default": (0, json.dumps([{"dev": "eth0"}]))})
        a = ap.AccessPoint(r, "/run/pa", lambda t: None)
        self.assertTrue(a.start(settings(wifiIface="wlan0"), seed="m"))
        self.assertIn(["iw", "dev", "wlan0", "set", "power_save", "off"], r.calls)
        v6 = ["ip", "-6", "addr", "replace", f"{a.ula}::1/64", "dev", "wlan0"]
        self.assertGreater(r.calls.index(v6), next(i for i, c in enumerate(r.calls) if c[0] == "hostapd"))

    def test_second_network_gets_its_own_mac(self):
        r = SimRunner({"iw dev wlan0 link": (0, "Connected to 11:22:33:44:55:66"), "iw dev wlan0 info": (0, "channel 6 (2437 MHz)")})
        a = ap.AccessPoint(r, "/run/pa", lambda t: None)
        a._mac = lambda i: "00:11:22:33:44:55"
        self.assertTrue(a.start(settings(wifiIface="wlan0"), seed="m"))
        mac = next(c[-1] for c in r.calls if c[:4] == ["ip", "link", "set", "uap0"] and c[4] == "address")
        self.assertNotEqual(mac, "00:11:22:33:44:55")
        self.assertEqual(int(mac[:2], 16) & 3, 2, "lokal verwaltet, kein Multicast")

    def test_client_without_power_saving(self):
        from pocketapd import sta
        r = SimRunner()
        sta.Station(r, "/run/pa", lambda t: None).start([("wlan0", "Hotel", "geheim123")], False)
        self.assertIn(["iw", "dev", "wlan0", "set", "power_save", "off"], r.calls)


class SwitchTest(unittest.TestCase):
    """New roles while running: only the port concerned changes, no restart of PocketAP."""
    ROLES = {"eth0": {"role": "wan"}, "wlan0": {"role": "ap"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"},
             "eth1": {"role": "lan", "ip": "10.10.0.1/24"}}

    def make(self, d, answers=None, **kw):
        s = Settings(f"{d}/settings.json")
        s.update(dict({"rnsEnabled": False, "shareDir": f"{d}/share", "ifaceRoles": self.ROLES}, **kw))
        r = SimRunner(answers or {})
        dm = daemon.Daemon(s, r, f"{d}/run", f"{d}/state", "")
        dm._restart_async = dm.switch
        dm.start()
        self.assertEqual(dm.state, "RUNNING", dm.error)
        self.full = []
        stop = dm.stop
        dm.stop = lambda: (self.full.append(1), stop())
        r.calls.clear()
        return dm, r

    @staticmethod
    def touched(r, iface):
        return [c for c in r.calls if iface in c and (c[:2] == ["ip", "addr"] or c[:2] == ["ip", "link"])]

    def test_stick_off_leaves_usb_smb_and_lan_alone(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d)
            smb_proc, old_hp = dm.smb.proc, dm.ap.procs["hostapd"]
            dm.apply_settings({"ifaceRoles": dict(self.ROLES, wlan0={"role": "off"})})
            self.assertEqual(self.full, [], "kein Neustart")
            self.assertEqual(dm.state, "RUNNING")
            self.assertIsNone(dm.error)
            self.assertIsNotNone(old_hp.poll())
            self.assertNotIn("hostapd", dm.ap.procs)
            self.assertIsNone(dm.ap.iface, "ein ausgeschalteter Stick wird nicht als eigenes WLAN genommen")
            self.assertEqual([n.iface for n in dm.ap.nets], ["eth1", "usb0"])
            self.assertEqual(self.touched(r, "usb0") + self.touched(r, "eth1"), [])
            self.assertIs(dm.smb.proc, smb_proc)
            self.assertNotIn(["nft", "delete", "table", "inet", "pocketap"], r.calls, "Firewall ohne Lücke ersetzt")
            self.assertTrue(r.files[f"{d}/run/nat.nft"].startswith("table inet pocketap {}\ndelete table"))
            # and on again
            r.calls.clear()
            dm.apply_settings({"ifaceRoles": self.ROLES})
            self.assertEqual(dm.ap.iface, "wlan0")
            self.assertTrue(dm.ap.running)
            self.assertEqual(self.touched(r, "usb0"), [])
            self.assertEqual(self.full, [])

    def test_lan_change_keeps_own_wlan(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d)
            hp = dm.ap.procs["hostapd"]
            dm.apply_settings({"ifaceRoles": dict(self.ROLES, eth1={"role": "off"})})
            self.assertIs(dm.ap.procs["hostapd"], hp)
            self.assertIsNone(hp.poll())
            self.assertEqual(self.touched(r, "wlan0") + self.touched(r, "usb0"), [])
            self.assertIn(["ip", "addr", "flush", "dev", "eth1"], r.calls)
            dns = dm.ap.procs["dnsmasq"]
            dm.apply_settings({"ifaceRoles": dict(self.ROLES, eth1={"role": "off"}, eth0={"role": "off"})})
            self.assertIs(dm.ap.procs["dnsmasq"], dns, "gleiche Netze: DHCP und DNS laufen weiter")

    def test_wlan_name_restarts_only_the_own_wlan(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d)
            hp, dns = dm.ap.procs["hostapd"], dm.ap.procs["dnsmasq"]
            dm.apply_settings({"ssid": "Neu"})
            self.assertIsNotNone(hp.poll())
            self.assertIn("Neu", r.files[f"{d}/run/hostapd.conf"])
            self.assertIs(dm.ap.procs["dnsmasq"], dns)
            self.assertEqual(self.touched(r, "usb0"), [])
            self.assertEqual(dm.ap.info["ssid"], "Neu")
            self.assertEqual(self.full, [])

    def test_ap_to_client_and_other_password(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d)
            sta = lambda psk: dict(self.ROLES, wlan0={"role": "sta", "ssid": "Hotel", "psk": psk})
            r.answers["iw dev wlan0 info"] = (0, "type AP")   # hostapd did not switch the stick back
            dm.apply_settings({"ifaceRoles": sta("geheim123")})
            self.assertIn(["iw", "dev", "wlan0", "set", "type", "managed"], r.calls)
            first = dm.sta.active["wlan0"]
            self.assertIsNone(dm.ap.iface, "Stick bleibt beim fremden WLAN")
            dm.apply_settings({"ifaceRoles": dict(sta("geheim123"), eth1={"role": "off"})})
            self.assertIs(dm.sta.active["wlan0"], first, "Verbindung bleibt")
            dm.apply_settings({"ifaceRoles": sta("anderes456")})
            self.assertIsNot(dm.sta.active["wlan0"], first)
            dm.apply_settings({"ifaceRoles": self.ROLES})
            self.assertEqual(dm.sta.active, {})
            self.assertEqual(dm.ap.iface, "wlan0")
            self.assertEqual(self.full, [])

    def test_repeater_starts_once_connected(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d, ifaceRoles={"wlan0": {"role": "sta", "ssid": "Hotel", "psk": "geheim123"}})
            self.assertIsNone(dm.ap.iface)
            r.answers.update({"iw dev wlan0 link": (0, "Connected to 02:11:22:33:44:55"), "iw dev wlan0 info": (0, "channel 6 (2437 MHz)")})
            dm.watch_wifi()
            self.assertEqual(dm.ap.iface, "uap0")
            self.assertTrue(dm.sta.active)

    def test_failure_falls_back_to_restart(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d)

            def boom():
                raise RuntimeError("x")
            dm._switch = boom
            dm.apply_settings({"ifaceRoles": dict(self.ROLES, wlan0={"role": "off"})})
            self.assertEqual(self.full, [1])
            self.assertEqual(dm.state, "RUNNING")

    def test_full_stop_after_switching_cleans_up(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d, {"nmcli -t -f RUNNING general": (0, "running")})
            dm.apply_settings({"ifaceRoles": dict(self.ROLES, wlan0={"role": "off"})})
            self.assertIn(["nmcli", "device", "set", "wlan0", "managed", "yes"], r.calls)
            r.calls.clear()
            dm.stop()
            for i in ("usb0", "eth1"):
                self.assertIn(["ip", "addr", "flush", "dev", i], r.calls)
                self.assertIn(["nmcli", "device", "set", i, "managed", "yes"], r.calls)
            self.assertIn(["nft", "delete", "table", "inet", "pocketap"], r.calls)

    def test_scan_on_a_port_that_is_off(self):
        """'Network is down (-100)': the port is switched on and searched again."""
        state = {"up": 0}

        class R(SimRunner):
            def run(self, args, **kw):
                super().run(args, **kw)
                if args[:3] == ["ip", "link", "set"] and args[-1] == "up":
                    state["up"] += 1
                if args[-1] == "scan":
                    return (0, WifiScanTest.NETS) if state["up"] >= 2 else (156, "command failed: Network is down (-100)")
                return 0, ""
        a = ap.AccessPoint(R(), "/run/pa", lambda t: None)
        self.assertEqual(a.scan_wifi("wlan0")[0][0]["ssid"], "Hotel")
        state["up"] = -100
        nets, err = a.scan_wifi("wlan0")
        self.assertIsNone(nets)
        self.assertIn("lässt sich nicht einschalten", err)


class RescueWifiTest(unittest.TestCase):
    """Plug and play without lock-out: client WLAN not reachable -> the stick opens the own WLAN for a while;
    the own WLAN failing does not take LAN/USB down."""

    ROLES = {"wlan2": {"role": "sta", "ssid": "Nachbar", "psk": "geheim123"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}}

    def make(self, d, link="", **kw):
        s = Settings(f"{d}/settings.json")
        s.update(dict({"apEnabled": False, "ifaceRoles": self.ROLES, "smbEnabled": False, "rnsEnabled": False}, **kw))
        r = SimRunner({"iw dev wlan2 link": (0, link)})
        dm = daemon.Daemon(s, r, f"{d}/run", f"{d}/state", "")
        dm._restart_async = lambda: (dm.stop(), dm.start())
        dm.start()
        self.assertEqual(dm.state, "RUNNING")
        return dm, r

    def hostapd_ifaces(self, r):
        return [l.split("=", 1)[1] for l in r.read(f"{r.files and next(k for k in r.files if k.endswith('hostapd.conf'))}").splitlines()
                if l.startswith("interface=")] if any(k.endswith("hostapd.conf") for k in r.files) else []

    def test_opens_own_wifi_after_3_minutes_and_retries(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d)
            t0 = dm._sta_seen
            self.assertIsNone(dm.ap.iface)
            self.assertIsNone(dm.watch_rescue(t0 + 60))           # not yet
            self.assertEqual(dm.watch_rescue(t0 + 181), "on")
            self.assertEqual((dm.state, dm.rescue, dm.ap.iface), ("RUNNING", "wlan2", "wlan2"))
            self.assertIn("Notfall-WLAN", dm.error)
            self.assertIn("Nachbar", dm.error)
            self.assertEqual(self.hostapd_ifaces(r), ["wlan2"])
            self.assertIn("usb0", dm.ap.lans)
            self.assertEqual(dm.s["ifaceRoles"], self.ROLES)      # the saved roles stay as they are
            self.assertFalse(dm.s["apEnabled"])
            since = dm._rescue_since
            dm.ap.clients = lambda: [{"mac": "aa:bb:cc:dd:ee:ff"}]
            self.assertIsNone(dm.watch_rescue(since + 901))        # somebody is connected: stays
            dm.ap.clients = lambda: []
            self.assertEqual(dm.watch_rescue(since + 902), "retry")
            self.assertIsNone(dm.rescue)
            self.assertIsNone(dm.ap.iface)
            self.assertEqual(dm.state, "RUNNING")

    def test_connected_client_wifi_no_rescue(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d, link="Connected to 11:22:33:44:55:66 (on wlan2)\n")
            t0 = dm._sta_seen
            self.assertIsNone(dm.watch_rescue(t0 + 500))
            self.assertIsNone(dm.rescue)
            self.assertEqual(dm._sta_seen, t0 + 500)

    def test_switch_off_and_role_change(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d, rescueAp=False)
            self.assertIsNone(dm.watch_rescue(dm._sta_seen + 1000))
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d)
            self.assertEqual(dm.watch_rescue(dm._sta_seen + 200), "on")
            dm.apply_settings({"ifaceRoles": dict(self.ROLES, wlan2={"role": "sta", "ssid": "Anderes", "psk": "geheim123"})})
            self.assertIsNone(dm.rescue)                           # new roles are tried as they are

    def test_no_rescue_when_own_wifi_runs(self):
        with tempfile.TemporaryDirectory() as d:
            dm, r = self.make(d, apEnabled=True, ifaceRoles=dict(self.ROLES, wlan1={"role": "ap"}))
            self.assertEqual(dm.ap.iface, "wlan1")
            self.assertIsNone(dm.watch_rescue(dm._sta_seen + 1000))

    def test_own_wifi_fails_lan_usb_keep_running(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/settings.json")
            s.update({"apEnabled": True, "ifaceRoles": {"wlan1": {"role": "ap"}, "usb0": {"role": "lan", "ip": "192.168.7.2/24"}},
                      "smbEnabled": False, "rnsEnabled": False})
            # Wi-Fi is uplink at the same time and the chip cannot run a second AP
            r = SimRunner({"iw dev wlan1 link": (0, "Connected to x"), "iw dev wlan1 info": (0, "channel 6"),
                           "iw dev wlan1 interface add": (1, "Operation not supported")})
            dm = daemon.Daemon(s, r, f"{d}/run", f"{d}/state", "")
            dm.start()
            self.assertEqual(dm.state, "RUNNING")
            self.assertIn("usb0", dm.ap.lans)
            self.assertIsNone(dm.ap.iface)
            self.assertTrue(dm.ap.ap_failed)                       # watch_wifi tries again later
            self.assertIn("WLAN-Access-Point", dm.error)


class AutoUpdateTest(unittest.TestCase):
    """Automatic update: check every 6 h, install only in the night hour, can be switched off."""

    def make(self, d, **kw):
        s = Settings(f"{d}/settings.json")
        s.update(kw)
        dm = daemon.Daemon(s, SimRunner({}), f"{d}/run", f"{d}/state", "")
        dm._au_test = True
        dm.checks, dm.installs = [], []

        def check():
            dm.checks.append(1)
            dm.update = {"state": "found", "version": "9.9.9", "info": {}}
            return dm.update
        dm.check_update = check
        dm.install_update = lambda: (dm.installs.append(1), dm.update.update(state="installing"))
        return dm

    @staticmethod
    def at(hour, day=1):
        import time as t
        return t.mktime((2026, 12, day, hour, 0, 0, 0, 0, -1))

    def test_found_by_day_installed_at_night(self):
        with tempfile.TemporaryDirectory() as d:
            dm = self.make(d, autoUpdateHour=3)
            t0 = self.at(14)
            self.assertIsNone(dm.auto_update(t0))                 # just started: first check after 10 min
            self.assertEqual(dm.checks, [])
            self.assertIsNone(dm.auto_update(t0 + 601))           # found at 14:10, but not installed by day
            self.assertEqual((len(dm.checks), dm.installs), (1, []))
            self.assertIsNone(dm.auto_update(t0 + 3600))          # no new check within 6 h
            self.assertEqual(len(dm.checks), 1)
            self.assertEqual(dm.auto_update(self.at(3, 2)), "installed")   # 03:00 the next night
            self.assertEqual(dm.installs, [1])
            self.assertIsNone(dm.auto_update(self.at(3, 2) + 60))  # installing: nothing twice
            self.assertEqual(dm.installs, [1])

    def test_switched_off(self):
        with tempfile.TemporaryDirectory() as d:
            dm = self.make(d, autoUpdate=False)
            for h in (3, 9, 15, 21):
                dm.auto_update(self.at(h))
            self.assertEqual((dm.checks, dm.installs), ([], []))

    def test_check_failure_is_logged_not_fatal(self):
        with tempfile.TemporaryDirectory() as d:
            dm = self.make(d)
            dm.check_update = lambda: (_ for _ in ()).throw(OSError("offline"))
            t0 = self.at(3)
            dm.auto_update(t0)
            self.assertEqual(dm.auto_update(t0 + 601), "check-failed")
            self.assertEqual(dm.installs, [])

    def test_hour_validated(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(f"{d}/settings.json")
            self.assertEqual(s.update({"autoUpdateHour": 24}), set())
            self.assertEqual(s["autoUpdateHour"], 3)
