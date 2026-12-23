"""Network security check of the uplink (netcheck.py): WLAN encryption, fake hotspots, ARP spoofing,
DNS manipulation, HTTPS interception, IPv6 routers, the shield in the firewall and the risk stage with advice."""
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import unittest

from pocketapd import ap, netcheck as nc
from .test_travel import NETS, TravelApiTest, make

SCAN = """BSS 02:11:22:33:44:55(on wlan1) -- associated
\tfreq: 2437
\tcapability: ESS Privacy ShortSlotTime (0x0411)
\tsignal: -45.00 dBm
\tSSID: Hotel Gast
\tRSN:\t * Version: 1
\t\t * Group cipher: CCMP
\t\t * Pairwise ciphers: CCMP
\t\t * Authentication suites: PSK
\t\t * Capabilities: 1-PTKSA-RC 1-GTKSA-RC (0x0000)
BSS 02:66:77:88:99:00(on wlan1)
\tfreq: 2412
\tcapability: ESS ShortSlotTime (0x0401)
\tsignal: -60.00 dBm
\tSSID: Hotel Gast
BSS 02:aa:aa:aa:aa:01(on wlan1)
\tfreq: 5180
\tcapability: ESS Privacy (0x0011)
\tsignal: -70.00 dBm
\tSSID: Nachbar
\tRSN:\t * Version: 1
\t\t * Pairwise ciphers: CCMP
\t\t * Authentication suites: SAE
BSS 02:aa:aa:aa:aa:02(on wlan1)
\tcapability: ESS Privacy (0x0011)
\tSSID: Firma
\tRSN:\t * Version: 1
\t\t * Pairwise ciphers: CCMP
\t\t * Authentication suites: IEEE 802.1X
BSS 02:aa:aa:aa:aa:03(on wlan1)
\tcapability: ESS Privacy (0x0011)
\tSSID: Alt
BSS 02:aa:aa:aa:aa:04(on wlan1)
\tcapability: ESS Privacy (0x0011)
\tSSID: Mixed
\tRSN:\t * Version: 1
\t\t * Pairwise ciphers: TKIP
\t\t * Authentication suites: PSK SAE
\tWPA:\t * Version: 1
\t\t * Group cipher: TKIP
"""

GOOD_DNS = lambda srv, name: (0, sorted(nc.DNS_KNOWN[name])[:1]) if name in nc.DNS_KNOWN else (3, [])


def answer(tid, name, ips, rcode=0):
    """A DNS answer packet with compression pointers, as a router sends it."""
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", 1, 1)
    an = b"".join(b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + socket.inet_aton(ip) for ip in ips)
    return struct.pack(">HHHHHH", tid, 0x8180 | rcode, 1, len(ips), 0, 0) + q + an


class ParseTest(unittest.TestCase):
    def test_wifi_security_and_twin(self):
        b = {x["ssid"] + x["bssid"][-2:]: x for x in nc.parse_bss(SCAN)}
        self.assertEqual(b["Hotel Gast55"]["sec"], "wpa2")
        self.assertTrue(b["Hotel Gast55"]["associated"])
        self.assertEqual(b["Hotel Gast00"]["sec"], "open")
        self.assertEqual(b["Nachbar01"]["sec"], "wpa3")
        self.assertEqual(b["Firma02"]["sec"], "enterprise")
        self.assertEqual(b["Alt03"]["sec"], "wep")
        self.assertEqual(b["Mixed04"]["sec"], "wpa2/wpa3")
        self.assertTrue(b["Mixed04"]["weak"], "TKIP")
        self.assertFalse(b["Hotel Gast55"]["weak"])
        bss = list(b.values())
        tw = nc.twins(bss, b["Hotel Gast55"])
        self.assertEqual([t["bssid"] for t in tw], ["02:66:77:88:99:00"])
        self.assertEqual(nc.twins(bss, b["Nachbar01"]), [])
        self.assertEqual(nc.parse_bss(""), [])

    def test_dns_packets(self):
        tid, pkt = nc.dns_packet("one.one.one.one", tid=0x1234)
        self.assertEqual(pkt[:2], b"\x12\x34")
        self.assertIn(b"\x03one\x03one\x03one\x03one\x00", pkt)
        self.assertEqual(nc.parse_dns(answer(0x1234, "one.one.one.one", ["1.1.1.1", "1.0.0.1"]), 0x1234), (0, ["1.1.1.1", "1.0.0.1"]))
        self.assertIsNone(nc.parse_dns(answer(0x9999, "x.y", ["1.2.3.4"]), 0x1234), "fremde ID")
        self.assertEqual(nc.parse_dns(answer(7, "nx.example.com", [], rcode=3), 7), (3, []))
        self.assertIsNone(nc.parse_dns(b"\0\1", 1))

    def test_real_udp_dns(self):
        """Own resolver against a small DNS server on localhost that lies about dns.google."""
        so = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]

        def serve():
            for _ in range(2):
                buf, addr = so.recvfrom(512)
                tid = struct.unpack(">H", buf[:2])[0]
                name = ".".join(p.decode() for p in _labels(buf[12:]))
                so.sendto(answer(tid, name, ["10.0.0.66"]), addr)
        threading.Thread(target=serve, daemon=True).start()
        try:
            self.assertEqual(nc.dns_query("127.0.0.1", "dns.google", timeout=2, port=port), (0, ["10.0.0.66"]))
            lv, txt = nc.check_dns(["127.0.0.1"], query=lambda s, n: nc.dns_query(s, n, 2, port) if n == "dns.google" else None)
        finally:
            so.close()
        self.assertEqual(lv, "bad")
        self.assertIn("dns.google → 10.0.0.66", txt)
        self.assertIsNone(nc.dns_query("127.0.0.1", "dns.google", timeout=0.3, port=port), "niemand antwortet")


def _labels(b):
    i, out = 0, []
    while b[i]:
        out.append(b[i + 1:i + 1 + b[i]])
        i += b[i] + 1
    return out


class CheckTest(unittest.TestCase):
    def test_dns_check(self):
        self.assertEqual(nc.check_dns(["192.168.1.1"], query=GOOD_DNS)[0], "ok")
        lie = lambda s, n: (0, ["192.168.1.1"])
        lv, txt = nc.check_dns(["192.168.1.1"], query=lie)
        self.assertEqual(lv, "bad")
        self.assertIn("falsche Adressen", txt)
        typo = lambda s, n: GOOD_DNS(s, n) if n in nc.DNS_KNOWN else (0, ["10.1.1.1"])
        lv, txt = nc.check_dns(["192.168.1.1"], query=typo)
        self.assertEqual(lv, "warn")
        self.assertIn("nicht vorhandene Namen", txt)
        self.assertEqual(nc.check_dns(["192.168.1.1"], query=lambda s, n: None)[0], "warn")
        self.assertEqual(nc.check_dns([], query=GOOD_DNS)[0], "warn")

    def test_tls_check(self):
        ok = lambda h: ("ok", "Google Trust Services")
        self.assertEqual(nc.check_tls(True, check=ok)[0], "ok")
        mitm = lambda h: ("bad", "self-signed certificate in certificate chain") if h != "www.wikipedia.org" else ("ok", "")
        lv, txt = nc.check_tls(True, check=mitm)
        self.assertEqual(lv, "bad")
        self.assertIn("abgefangen", txt)
        self.assertIn("www.google.com", txt)
        clock = lambda h: ("bad", "certificate is not yet valid")
        self.assertEqual(nc.check_tls(False, check=clock)[0], "warn", "falsche Uhr ist kein Angriff")
        self.assertEqual(nc.check_tls(True, check=clock)[0], "bad")
        self.assertEqual(nc.check_tls(True, check=lambda h: ("fail", "timeout"))[0], "warn")

    @unittest.skipUnless(shutil.which("openssl"), "openssl fehlt")
    def test_real_tls_interception(self):
        """A server with a self-made certificate (like an intercepting proxy) is recognised."""
        d = tempfile.mkdtemp()
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "2",
                        "-subj", "/CN=www.google.com", "-keyout", f"{d}/k.pem", "-out", f"{d}/c.pem"], capture_output=True, check=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(f"{d}/c.pem", f"{d}/k.pem")
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def serve():
            c, _ = srv.accept()
            try:
                ctx.wrap_socket(c, server_side=True).close()
            except (ssl.SSLError, OSError):
                c.close()
        threading.Thread(target=serve, daemon=True).start()
        orig = socket.create_connection
        try:
            socket.create_connection = lambda a, timeout=None: orig(("127.0.0.1", port), timeout)
            st, why = nc.tls_check("www.google.com", timeout=3)
        finally:
            socket.create_connection = orig
            srv.close()
            shutil.rmtree(d)
        self.assertEqual(st, "bad")
        self.assertIn("self", why)

    def test_risk_stages(self):
        it = lambda **lv: [{"id": k, "level": v, "title": "", "text": ""} for k, v in lv.items()]
        r = nc.assess(it(wifi="ok", gateway="ok", dns="ok", tls="ok", shield="info"), known=True)
        self.assertEqual((r["stage"], r["label"]), (1, "Gering"))
        need = {a["id"]: a["need"] for a in r["advice"]}
        self.assertEqual(need["vpn"], "nicht nötig")
        self.assertEqual(need["tor"], "optional")
        r = nc.assess(it(wifi="ok", gateway="ok", dns="ok", tls="ok", shield="ok"), known=False)
        self.assertEqual(r["stage"], 2)
        self.assertEqual({a["id"]: a["need"] for a in r["advice"]}["vpn"], "empfohlen")
        r = nc.assess(it(wifi="bad", gateway="ok", dns="ok", tls="ok"), known=False)
        self.assertEqual(r["stage"], 4, "offenes WLAN ohne VPN")
        r = nc.assess(it(wifi="warn", gateway="ok", dns="ok", tls="ok"), known=False, vpn=True, kill=True, shield=True)
        self.assertEqual((r["stage"], r["protected"]), (3, 1))
        need = {a["id"]: a["need"] for a in r["advice"]}
        self.assertEqual((need["vpn"], need["kill"], need["shield"]), ("aktiv", "aktiv", "aktiv"))
        r = nc.assess(it(wifi="ok", tls="bad"), known=True)
        self.assertEqual(r["stage"], 4)
        need = {a["id"]: a["need"] for a in r["advice"]}
        self.assertEqual((need["vpn"], need["kill"], need["dot"]), ("nötig", "nötig", "nötig"))
        self.assertIn("Anonymität", next(a["text"] for a in r["advice"] if a["id"] == "tor"))


def route(dev, gw):
    return 0, json.dumps([{"dst": "default", "gateway": gw, "dev": dev}])


def neigh(*entries):
    return 0, json.dumps([{"dst": ip, "dev": "wlan1", "lladdr": mac, "state": ["REACHABLE"]} for ip, mac in entries])


class DaemonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ans = {"ip -j route show default": route("wlan1", "10.0.0.1"),
                    "ip -j neigh show 10.0.0.1": neigh(("10.0.0.1", "02:00:00:00:00:01")),
                    "ip -j neigh show dev wlan1": neigh(("10.0.0.1", "02:00:00:00:00:01"), ("10.0.0.7", "02:00:00:00:00:07")),
                    "iw dev wlan1 link": (0, "Connected to 02:11:22:33:44:55 (on wlan1)\n\tSSID: Hotel Gast\n"),
                    "iw dev wlan1 scan dump": (0, SCAN),
                    "nmcli -t -g IP4.DNS,IP6.DNS device show wlan1": (0, "10.0.0.1\n")}
        self.dm, self.r = make(self.tmp.name, self.ans)
        self.dm.state = "RUNNING"
        self.dm.net = {"state": "online", "portal": "", "checked": 0, "since": 0}
        self.sent = []
        self.dm.notify_event = self.sent.append

    def tearDown(self):
        self.tmp.cleanup()

    def items(self):
        return {i["id"]: i for i in self.dm.netcheck["items"]}

    def test_hotel_wifi_with_fake_hotspot(self):
        r = self.dm.run_netcheck(dns=GOOD_DNS, tls=lambda h: ("ok", ""))
        it = self.items()
        self.assertEqual(r["uplink"]["ssid"], "Hotel Gast")
        self.assertEqual(it["wifi"]["level"], "ok")
        self.assertIn("WPA2", it["wifi"]["title"])
        self.assertEqual(it["twin"]["level"], "bad")
        self.assertIn("02:66:77:88:99:00", it["twin"]["text"])
        self.assertEqual(it["gateway"]["level"], "ok")
        self.assertEqual((it["dns"]["level"], it["tls"]["level"]), ("ok", "ok"))
        self.assertEqual(it["shield"]["level"], "warn", "1 anderes Gerät sieht PocketAP")
        self.assertEqual(r["risk"]["stage"], 4)
        self.assertEqual(self.sent, ["Netz unsicher: Möglicher Fake-Hotspot"])
        self.dm.run_netcheck(dns=GOOD_DNS, tls=lambda h: ("ok", ""))
        self.assertEqual(len(self.sent), 1, "gleiche Warnung nur einmal")

    def test_open_wifi_turns_shield_on_in_firewall(self):
        self.ans["iw dev wlan1 link"] = (0, "Connected to 02:66:77:88:99:00\n\tSSID: Hotel Gast\n")
        self.ans["iw dev wlan1 scan dump"] = (0, SCAN.replace(" -- associated", "").replace("02:66:77:88:99:00(on wlan1)", "02:66:77:88:99:00(on wlan1) -- associated"))
        r = self.dm.run_netcheck(dns=GOOD_DNS, tls=lambda h: ("ok", ""))
        self.assertEqual(self.items()["wifi"]["level"], "bad")
        self.assertTrue(r["shield"])
        x = self.dm.firewall_extra(self.dm.s.get())
        self.assertEqual(x["shield"], ([139, 445, 8080, 8443], ["wlan1"]))
        t = ap.nft_ruleset(NETS(), {"nat": True}, ["wlan1"], ({1234}, ["wlan0"]), None, x)
        self.assertIn('iifname { "wlan1" } tcp dport { 139, 445, 8080, 8443 } drop', t)
        if shutil.which("nft") and os.geteuid() == 0:
            with tempfile.NamedTemporaryFile("w", suffix=".nft") as f:
                f.write(t)
                f.flush()
                p = subprocess.run(["nft", "-c", "-f", f.name], capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)
        self.dm.s.update({"uplinkShield": "off"})
        self.assertNotIn("shield", self.dm.firewall_extra(self.dm.s.get()))
        self.dm.s.update({"uplinkShield": "on"})
        self.assertIn("shield", self.dm.firewall_extra(self.dm.s.get()))

    def test_shield_auto_by_location(self):
        up = self.dm.nc_uplink()
        self.assertFalse(self.dm.shield_active(up=up), "ohne gespeicherte Standorte und verschlüsselt: offen")
        self.dm.s.update({"sites": [{"name": "Zuhause", "roles": {}, "gatewayMac": "02:00:00:00:00:99"}]})
        self.assertTrue(self.dm.shield_active(up=up), "fremder Router")
        self.dm.s.update({"sites": [{"name": "Zuhause", "roles": {}, "gatewayMac": "02:00:00:00:00:01"}]})
        self.assertFalse(self.dm.shield_active(up=up), "zuhause")
        self.dm.net["state"] = "captive"
        self.assertTrue(self.dm.shield_active(up=up), "Login-Seite = Hotel")

    def test_arp_spoofing(self):
        now = 1000.0
        self.assertEqual(self.dm.watch_security(now), "new")
        self.assertEqual(self.dm.watch_security(now + 30), "full")
        self.assertEqual(self.items()["gateway"]["level"], "ok")
        self.assertEqual(self.dm.watch_security(now + 60), "quick")
        # another device answers for the router
        self.ans["ip -j neigh show 10.0.0.1"] = neigh(("10.0.0.1", "02:00:00:00:00:07"))
        self.assertEqual(self.dm.watch_security(now + 90), "alarm")
        g = self.items()["gateway"]
        self.assertEqual(g["level"], "bad")
        self.assertIn("02:00:00:00:00:01", g["text"])
        self.assertIn("ARP-Spoofing", g["text"])
        self.assertIn("Router-Adresse hat sich geändert", self.sent[-1])
        self.assertEqual(self.dm.netcheck["risk"]["stage"], 4)
        self.assertEqual(self.dm.watch_security(now + 120), "quick", "Alarm nur einmal")

    def test_router_mac_shared(self):
        self.ans["ip -j neigh show dev wlan1"] = neigh(("10.0.0.1", "02:00:00:00:00:01"), ("10.0.0.7", "02:00:00:00:00:01"))
        self.dm.run_netcheck(dns=GOOD_DNS, tls=lambda h: ("ok", ""))
        self.assertEqual(self.items()["gateway"]["level"], "warn")
        self.assertIn("10.0.0.7", self.items()["gateway"]["text"])

    def test_dns_lies_but_dot_protects_and_ipv6(self):
        self.ans["ip -j -6 route show default dev wlan1"] = (0, json.dumps([{"gateway": "fe80::1"}, {"gateway": "fe80::66"}]))
        self.dm.s.update({"dnsMode": "dot"})
        self.dm.run_netcheck(dns=lambda s, n: (0, ["10.0.0.1"]), tls=lambda h: ("ok", ""))
        it = self.items()
        self.assertEqual(it["dns"]["level"], "warn")
        self.assertIn("geschützt", it["dns"]["text"])
        self.assertEqual(it["ipv6"]["level"], "warn")
        self.assertEqual({a["id"]: a["need"] for a in self.dm.netcheck["risk"]["advice"]}["dot"], "aktiv")

    def test_captive_and_wired(self):
        self.dm.net["state"] = "captive"
        self.dm.run_netcheck()
        self.assertNotIn("tls", self.items())
        self.assertIn("nach der Anmeldung", self.items()["dns"]["title"])
        self.ans["ip -j route show default"] = route("eth0", "192.168.1.1")
        self.dm.net["state"] = "online"
        self.dm.run_netcheck()
        self.assertIn("Kabel", self.items()["wifi"]["title"])
        self.assertEqual(self.items()["tls"]["level"], "ok", "Demo: kein echtes Netz im Test")

    def test_no_uplink(self):
        self.ans["ip -j route show default"] = (0, "[]")
        r = self.dm.run_netcheck()
        self.assertEqual(r["level"], "unknown")
        self.assertEqual(self.dm.status()["netcheck"]["stage"], 0)

    def test_uplink_dns_sources(self):
        self.assertEqual(nc.uplink_dns(self.r, "wlan1"), ["10.0.0.1"])
        self.ans.pop("nmcli -t -g IP4.DNS,IP6.DNS device show wlan1")
        self.r.files["/etc/resolv.conf"] = "nameserver 127.0.0.53\nnameserver 192.168.1.1\n"
        self.assertEqual(nc.uplink_dns(self.r, "wlan1"), ["192.168.1.1"])


class NetcheckApiTest(TravelApiTest):
    def test_endpoints(self):
        code, r = self.call("POST", "/api/netcheck")
        self.assertEqual((code, r["running"]), (200, True))
        for _ in range(50):
            code, r = self.call("GET", "/api/netcheck")
            if not r["running"]:
                break
            time.sleep(0.1)
        self.assertEqual(code, 200)
        self.assertFalse(r["running"])
        code, t = self.call("GET", "/api/travel")
        self.assertIn("netcheck", t)
        code, st = self.call("GET", "/api/status")
        self.assertIn("stage", st["netcheck"])
        code, r = self.call("POST", "/api/settings", {"uplinkShield": "nope"})
        self.assertNotEqual(r.get("settings", {}).get("uplinkShield"), "nope")
        code, r = self.call("POST", "/api/settings", {"uplinkShield": "on"})
        self.assertEqual(r["settings"]["uplinkShield"], "on")
        self.call("POST", "/api/settings", {"uplinkShield": "auto"})


del TravelApiTest
