"""Is the network PocketAP is connected to (hotel WLAN, foreign router) safe?

Checks of the uplink, in plain words: encryption of the WLAN, a second access point with the same name but
weaker security (fake hotspot), the router's MAC changing or shared by several addresses (ARP spoofing),
DNS answers that are faked or redirected, HTTPS connections that are intercepted (certificate not valid),
several IPv6 routers, and whether the PocketAP services can be reached from that network. Runs when the
uplink changes and every 30 minutes; the router's MAC is watched every 30 s.

Shield (setting uplinkShield): web GUI, HTTPS and SMB are dropped on the uplink interfaces – always ("on"),
never ("off") or in foreign networks ("auto": login page seen, open WLAN, or saved locations exist and the
router is none of them)."""
import json
import os
import random
import re
import socket
import ssl
import struct
import threading
import time

from . import discover

TLS_HOSTS = ("www.google.com", "www.cloudflare.com", "www.wikipedia.org")
# names with well-known fixed addresses: other answers mean the DNS server lies
DNS_KNOWN = {"one.one.one.one": {"1.1.1.1", "1.0.0.1"}, "dns.google": {"8.8.8.8", "8.8.4.4"}}
LEVELS = ("ok", "info", "warn", "bad")


# ------------------------------------------------------------------ WLAN (iw scan dump)
def parse_bss(text):
    """`iw dev X scan dump` -> [{bssid, ssid, freq, signal, sec, weak, associated}].
    sec: open | wep | wpa | wpa2 | wpa2/wpa3 | wpa3 | enterprise; weak: TKIP in use."""
    out, cur, block = [], None, ""
    for line in (text or "").splitlines():
        m = re.match(r"BSS ([0-9a-f:]{17})", line)
        if m:
            cur = {"bssid": m.group(1), "ssid": "", "freq": 0, "signal": -100, "privacy": False, "rsn": "", "wpa": False,
                   "associated": "associated" in line}
            out.append(cur)
            block = ""
            continue
        if cur is None:
            continue
        s = line.strip()
        if re.match(r"^\S", line.replace("\t", "", 1)) and not line.startswith("\t\t"):
            block = ""
        if s.startswith("SSID:"):
            cur["ssid"] = s[5:].strip()
        elif s.startswith("freq:"):
            m = re.search(r"\d+", s)
            cur["freq"] = int(m.group()) if m else 0
        elif s.startswith("signal:"):
            m = re.search(r"-?\d+(\.\d+)?", s)
            cur["signal"] = int(float(m.group())) if m else -100
        elif s.startswith("capability:"):
            cur["privacy"] = "Privacy" in s
        elif s.startswith("RSN:"):
            block = "rsn"
            cur["rsn"] += s + "\n"
        elif s.startswith("WPA:"):
            block = "wpa"
            cur["wpa"] = True
        elif block == "rsn" and s.startswith("*"):
            cur["rsn"] += s + "\n"
        elif block == "wpa" and "TKIP" in s:
            cur["wpaTkip"] = True
    res = []
    for b in out:
        rsn = b.pop("rsn")
        auth = re.search(r"Authentication suites:(.*)", rsn)
        auth = auth.group(1).split() if auth else []
        if rsn:
            if "IEEE" in auth or "802.1X" in " ".join(auth):
                sec = "enterprise"
            elif "SAE" in auth and "PSK" in auth:
                sec = "wpa2/wpa3"
            elif "SAE" in auth or "OWE" in auth:
                sec = "wpa3"
            else:
                sec = "wpa2"
        elif b["wpa"]:
            sec = "wpa"
        elif b["privacy"]:
            sec = "wep"
        else:
            sec = "open"
        pair = re.search(r"Pairwise ciphers:(.*)", rsn)
        weak = sec == "wpa" or bool(pair and "CCMP" not in pair.group(1) and "GCMP" not in pair.group(1))
        res.append({"bssid": b["bssid"], "ssid": b["ssid"], "freq": b["freq"], "signal": b["signal"], "sec": sec,
                    "weak": weak, "associated": b["associated"]})
    return res


SEC_RANK = {"open": 0, "wep": 1, "wpa": 2, "wpa2": 3, "wpa2/wpa3": 4, "wpa3": 5, "enterprise": 5}
SEC_LABEL = {"open": "offen (unverschlüsselt)", "wep": "WEP (geknackt)", "wpa": "WPA (veraltet)", "wpa2": "WPA2",
             "wpa2/wpa3": "WPA2/WPA3", "wpa3": "WPA3", "enterprise": "WPA2/3-Enterprise"}


def twins(bss, cur):
    """Other access points with the same name but weaker security than the connected one (fake hotspot)."""
    if not cur or not cur.get("ssid"):
        return []
    return [b for b in bss if b["ssid"] == cur["ssid"] and b["bssid"] != cur["bssid"]
            and SEC_RANK[b["sec"]] < SEC_RANK[cur["sec"]]]


# ------------------------------------------------------------------ DNS (own small resolver, UDP)
def dns_packet(name, qtype=1, tid=None):
    tid = random.randint(0, 0xFFFF) if tid is None else tid
    q = b"".join(bytes([len(p)]) + p.encode("ascii") for p in name.strip(".").split(".")) + b"\0"
    return tid, struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0) + q + struct.pack(">HH", qtype, 1)


def _skip_name(buf, i):
    while True:
        n = buf[i]
        if n == 0:
            return i + 1
        if n & 0xC0 == 0xC0:
            return i + 2
        i += n + 1


def parse_dns(buf, tid):
    """Answer -> (rcode, [IPv4 addresses]) or None if it is not the answer to our question."""
    if len(buf) < 12:
        return None
    rid, flags, qd, an, _ns, _ar = struct.unpack(">HHHHHH", buf[:12])
    if rid != tid or not flags & 0x8000:
        return None
    i = 12
    for _ in range(qd):
        i = _skip_name(buf, i) + 4
    ips = []
    for _ in range(an):
        i = _skip_name(buf, i)
        typ, _cls, _ttl, ln = struct.unpack(">HHIH", buf[i:i + 10])
        i += 10
        if typ == 1 and ln == 4:
            ips.append(socket.inet_ntoa(buf[i:i + 4]))
        i += ln
    return flags & 0xF, ips


def dns_query(server, name, timeout=3.0, port=53):
    """(rcode, [ips]) from this DNS server, or None when it does not answer."""
    tid, pkt = dns_packet(name)
    fam = socket.AF_INET6 if ":" in server else socket.AF_INET
    try:
        with socket.socket(fam, socket.SOCK_DGRAM) as so:
            so.settimeout(timeout)
            so.sendto(pkt, (server, port))
            end = time.time() + timeout
            while time.time() < end:
                buf, _ = so.recvfrom(4096)
                r = parse_dns(buf, tid)
                if r is not None:
                    return r
    except (OSError, struct.error, IndexError):
        return None
    return None


def check_dns(servers, query=dns_query):
    """-> (level, text). Known names must give their known addresses; a name that does not exist must not
    get an address (some providers redirect typos to advertising)."""
    if not servers:
        return "warn", "Kein DNS-Server des Netzes gefunden"
    srv = servers[0]
    lied, answered = [], False
    for name, want in DNS_KNOWN.items():
        r = query(srv, name)
        if r is None:
            continue
        answered = True
        if r[1] and not set(r[1]) & want:
            lied.append(f"{name} → {', '.join(r[1][:2])}")
    if not answered:
        return "warn", f"DNS-Server {srv} antwortet nicht"
    if lied:
        return "bad", f"DNS-Server {srv} liefert falsche Adressen ({'; '.join(lied)}) – Anfragen werden umgeleitet oder gefälscht"
    nx = query(srv, f"pa{random.randint(10**8, 10**9)}.example.com")
    if nx and nx[0] == 0 and nx[1]:
        return "warn", f"DNS-Server {srv} leitet nicht vorhandene Namen auf {nx[1][0]} um (Werbung oder Login-Seite)"
    return "ok", f"DNS-Server {srv} antwortet richtig"


# ------------------------------------------------------------------ HTTPS
def tls_check(host, timeout=6.0):
    """('ok', issuer) | ('bad', reason) when the certificate is not valid | ('fail', reason) without connection."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, 443), timeout=timeout) as so:
            with ctx.wrap_socket(so, server_hostname=host) as t:
                iss = dict(x[0] for x in t.getpeercert().get("issuer", ()))
                return "ok", iss.get("organizationName", "")
    except ssl.SSLCertVerificationError as e:
        return "bad", e.verify_message or str(e)
    except (OSError, ssl.SSLError) as e:
        return "fail", str(e)[:120]


def check_tls(clock_ok, check=tls_check, hosts=TLS_HOSTS):
    res = {h: check(h) for h in hosts}
    bad = {h: r for h, (st, r) in res.items() if st == "bad"}
    ok = [h for h, (st, _r) in res.items() if st == "ok"]
    if bad:
        reason = next(iter(bad.values()))
        if not clock_ok and re.search(r"not yet valid|expired", reason):
            return "warn", "Zertifikate passen nicht zur Uhrzeit von PocketAP – erst die Uhrzeit stellen, dann neu prüfen"
        return "bad", (f"HTTPS wird abgefangen: das Zertifikat von {', '.join(bad)} ist nicht gültig ({reason}). "
                       "Jemand im Netz liest verschlüsselte Verbindungen mit (oder ein Firmen-Proxy).")
    if not ok:
        return "warn", "Keine HTTPS-Verbindung ins Internet möglich"
    return "ok", f"HTTPS-Zertifikate echt ({len(ok)} von {len(hosts)} Seiten geprüft)"


# ------------------------------------------------------------------ helpers
def uplink_dns(runner, dev):
    """DNS servers the uplink network gave us (NetworkManager, systemd-resolved, resolv.conf)."""
    code, out = runner.run(["nmcli", "-t", "-g", "IP4.DNS,IP6.DNS", "device", "show", dev])
    ips = [x for x in re.split(r"[|\n]", out or "") if x.strip()] if code == 0 else []
    if not ips:
        code, out = runner.run(["resolvectl", "dns", dev])
        ips = out.split(":", 1)[1].split() if code == 0 and ":" in out else []
    if not ips:
        for f in ("/run/systemd/resolve/resolv.conf", "/run/NetworkManager/resolv.conf", "/etc/resolv.conf"):
            ips = re.findall(r"^nameserver\s+(\S+)", runner.read(f) or "", re.M)
            if ips:
                break
    return [i.strip() for i in ips if not i.startswith(("127.", "::1")) and "%" not in i]


STAGES = {1: ("Gering", "Bekanntes oder gut geschütztes Netz – normal surfen."),
          2: ("Mittel", "Fremdes Netz: Betreiber und andere Gäste mit dem Passwort können Verkehr sehen, der nicht verschlüsselt ist."),
          3: ("Hoch", "Offenes oder schwach geschütztes Netz: jeder in Reichweite kann mitlesen – nur mit VPN nutzen."),
          4: ("Sehr hoch", "Anzeichen für einen Angriff oder Manipulation im Netz – meiden oder nur mit VPN und Kill-Switch, keine Anmeldungen.")}


def assess(items, known, vpn=False, kill=False, dot=False, shield=False):
    """Risk stage 1–4 of the network and what is needed: VPN, encrypted DNS, the shield, Tor.
    -> {stage, label, text, protected (stage with the protection that is on), advice: [{id, need, text}]}
    need: "nötig" | "empfohlen" | "optional" | "aktiv" | "nicht nötig"."""
    lv = {i["id"]: i["level"] for i in items}
    if "bad" in lv.values():
        stage = 4
    elif lv.get("wifi") in ("bad", "warn") or lv.get("ipv6") == "warn" or lv.get("gateway") == "warn" or lv.get("tls") == "warn":
        stage = 3
    elif not known or lv.get("dns") == "warn" or lv.get("shield") == "warn":
        stage = 2
    else:
        stage = 1
    # the VPN covers everything of the devices except an attack on the VPN itself (blocked by the kill switch)
    prot = stage
    if vpn:
        prot = 1 if kill or stage < 4 else 2
    elif dot and stage == 2 and lv.get("dns") == "warn":
        prot = 2

    def need(on, *by_stage):
        return "aktiv" if on else by_stage[stage - 1]
    advice = [
        {"id": "vpn", "need": need(vpn, "nicht nötig", "empfohlen", "nötig", "nötig"),
         "text": "Verschlüsselt den ganzen Verkehr der Geräte bis zum VPN-Server – schützt vor Mitlesen im WLAN, gefälschtem DNS und ARP-Angriffen."},
        {"id": "kill", "need": need(vpn and kill, "nicht nötig", "optional", "empfohlen", "nötig"),
         "text": "Fällt das VPN aus, geht nichts ungeschützt ins Netz."},
        {"id": "dot", "need": need(dot, "optional", "empfohlen", "empfohlen", "nötig"),
         "text": "Namensauflösung verschlüsselt (DNS über TLS) – das Netz sieht nicht, welche Seiten aufgerufen werden, und kann sie nicht umleiten."},
        {"id": "shield", "need": need(shield, "nicht nötig", "empfohlen", "nötig", "nötig"),
         "text": "Web-GUI und Dateien von PocketAP aus dem fremden Netz sperren."},
        {"id": "tor", "need": "optional",
         "text": "Nur für Anonymität: Webseiten und VPN-Anbieter sehen nicht, wer du bist. Gegen ein unsicheres WLAN reicht ein VPN; Tor ist deutlich langsamer."},
    ]
    return {"stage": stage, "label": STAGES[stage][0], "text": STAGES[stage][1], "protected": prot,
            "protectedLabel": STAGES[prot][0], "advice": advice}


def worst(levels):
    return max(levels, key=LEVELS.index, default="ok")


class NetCheckMixin:
    QUICK_EVERY = 30
    FULL_EVERY = 1800

    def netcheck_init(self):
        self.netcheck = {"level": "unknown", "items": [], "checked": 0, "running": False, "uplink": {}, "shield": False}
        self._nc_key = None
        self._nc_gw = {}          # uplink key -> gateway MAC seen first
        self._nc_quick = 0.0
        self._nc_full = 0.0
        self._nc_due = 0.0
        self._nc_captive = set()  # uplink keys where a login page was seen
        self._nc_open = False
        self._nc_lock = threading.Lock()
        self._nc_alerted = set()

    # ------------------------------------------------------------ uplink facts
    def nc_uplink(self):
        """{iface, kind, wifi, gw, gwMac, key} of the current uplink, {} when there is none."""
        ip, mac, dev = self.gateway()
        if not dev:
            return {}
        own = set(self.ap.lans) | ({self.ap.iface} if self.ap.iface else set())
        if dev in own:
            return {}
        wifi = os.path.isdir(f"/sys/class/net/{dev}/wireless") if not self.r.simulate else dev.startswith("wl")
        ssid = ""
        if wifi:
            code, out = self.r.run(["iw", "dev", dev, "link"])
            m = re.search(r"SSID: (.*)", out or "") if code == 0 else None
            ssid = m.group(1).strip() if m else ""
        return {"iface": dev, "wifi": wifi, "ssid": ssid, "gw": ip or "", "gwMac": mac or "", "key": f"{dev}|{ssid}|{ip}"}

    def shield_active(self, s=None, up=None):
        s = s or self.effective()
        mode = s.get("uplinkShield", "auto")
        if mode in ("on", "off"):
            return mode == "on"
        up = up if up is not None else getattr(self, "_nc_up", {}) or {}
        if not up:
            return False
        if up.get("key") in self._nc_captive or self.net.get("state") == "captive" or self._nc_open:
            return True
        return bool(s["sites"]) and up.get("gwMac", "") not in {x.get("gatewayMac") for x in s["sites"]}

    def shield_rule(self, s):
        """(ports, interfaces) for the firewall, or None."""
        if not self.shield_active(s):
            return None
        ifs = sorted(set(self.uplinks(s)) | ({self._nc_up["iface"]} if getattr(self, "_nc_up", None) else set()))
        ports = {s["webPort"], 445, 139} | ({s["httpsPort"]} if s["httpsPort"] else set())
        return (sorted(ports), ifs) if ifs else None

    # ------------------------------------------------------------ the checks
    def run_netcheck(self, up=None, dns=None, tls=None, scan=None):
        """Full check of the uplink network -> self.netcheck."""
        if not self._nc_lock.acquire(blocking=False):
            return self.netcheck
        try:
            self.netcheck["running"] = True
            s = self.effective()
            if self.r.simulate:   # demo and tests: no real network
                dns = dns or (lambda srv, name: (0, sorted(DNS_KNOWN[name])[:1]) if name in DNS_KNOWN else (3, []))
                tls = tls or (lambda h: ("ok", "Demo"))
            up = up if up is not None else self.nc_uplink()
            self._nc_up = up
            items = []

            def add(i, level, title, text):
                items.append({"id": i, "level": level, "title": title, "text": text})

            if not up:
                self.netcheck = {"level": "unknown", "items": [], "checked": time.time(), "running": False, "uplink": {},
                                 "shield": False}
                return self.netcheck
            vpn = bool(self.vpn_iface(s))
            dot = s["dnsMode"] == "dot" or bool(vpn) or s["torEnabled"]
            # WLAN encryption and fake hotspots
            self._nc_open = False
            if up["wifi"]:
                code, out = self.r.run(["iw", "dev", up["iface"], "scan", "dump"])
                bss = (scan or parse_bss)(out if code == 0 else "")
                cur = next((b for b in bss if b["associated"]), None) or next((b for b in bss if b["ssid"] == up["ssid"]), None)
                if cur:
                    sec = cur["sec"]
                    self._nc_open = sec in ("open", "wep")
                    if sec in ("open", "wep"):
                        add("wifi", "warn" if vpn else "bad", f"WLAN {SEC_LABEL[sec]}",
                            "Alles, was nicht per HTTPS läuft, können andere im WLAN mitlesen."
                            + (" Das VPN schützt den Verkehr der Geräte." if vpn else " VPN einschalten."))
                    elif cur["weak"] or sec == "wpa":
                        add("wifi", "warn", f"WLAN {SEC_LABEL[sec]} mit TKIP", "Veraltete Verschlüsselung, lässt sich angreifen.")
                    else:
                        add("wifi", "ok", f"WLAN verschlüsselt ({SEC_LABEL[sec]})",
                            "Wer das WLAN-Passwort kennt (z. B. andere Hotelgäste), kann bei WPA2 trotzdem mitlesen – ein VPN schützt davor."
                            if sec == "wpa2" and not vpn else "")
                    tw = twins(bss, cur)
                    if tw:
                        add("twin", "bad", "Möglicher Fake-Hotspot",
                            f"Ein zweites WLAN „{cur['ssid']}“ ({tw[0]['bssid']}) ist {SEC_LABEL[tw[0]['sec']]} – sich nur mit dem echten verbinden.")
                else:
                    add("wifi", "info", "WLAN-Verschlüsselung unbekannt", "Keine Scan-Daten vom WLAN-Stick.")
            else:
                add("wifi", "ok", f"Kabel ({up['iface']})", "Kein Funk – niemand liest aus der Luft mit.")
            # router / ARP
            items += self._nc_gateway_items(up)
            # IPv6 routers
            code, out = self.r.run(["ip", "-j", "-6", "route", "show", "default", "dev", up["iface"]])
            try:
                gws = {r.get("gateway") for r in json.loads(out or "[]") if r.get("gateway")} if code == 0 else set()
            except ValueError:
                gws = set()
            if len(gws) > 1:
                add("ipv6", "warn", "Mehrere IPv6-Router", f"{len(gws)} Router melden sich – einer davon könnte ein Angreifer sein.")
            # DNS and HTTPS (only with internet; behind a login page answers are redirected anyway)
            if self.net.get("state") == "captive":
                add("dns", "info", "DNS und HTTPS nach der Anmeldung prüfen", "Die Login-Seite leitet alles um.")
            elif self.net.get("state") == "offline":
                add("dns", "info", "Kein Internet", "DNS und HTTPS können nicht geprüft werden.")
            else:
                lv, txt = check_dns(uplink_dns(self.r, up["iface"]) or [up["gw"]], **({"query": dns} if dns else {}))
                if lv == "bad" and dot:
                    lv, txt = "warn", txt + ". PocketAP fragt verschlüsselt (DoT/VPN) – die Geräte sind geschützt."
                add("dns", lv, {"ok": "DNS echt", "warn": "DNS auffällig", "bad": "DNS manipuliert"}[lv], txt)
                clock_ok = self.time_status().get("ntp") or bool(self.clock.get("fixed"))
                lv, txt = check_tls(clock_ok, **({"check": tls} if tls else {}))
                add("tls", lv, {"ok": "HTTPS echt", "warn": "HTTPS nicht prüfbar", "bad": "HTTPS wird abgefangen"}[lv],
                    txt + (" (Prüfung lief durch das VPN.)" if vpn and lv != "bad" else ""))
            # others in the network and the PocketAP services
            code, out = self.r.run(["ip", "-j", "neigh", "show", "dev", up["iface"]])
            others = {m for _d, ip, m in discover.parse_neigh(out if code == 0 else "") if ip != up["gw"]}
            shield = self.shield_active(s, up)
            known = bool(up.get("gwMac")) and up["gwMac"] in {x.get("gatewayMac") for x in s["sites"]}
            if shield:
                add("shield", "ok", "PocketAP im fremden Netz gesperrt", "Web-GUI, HTTPS und Dateien sind aus diesem Netz nicht erreichbar.")
            elif known:
                add("shield", "info", "PocketAP aus diesem Netz erreichbar", "Bekannter Standort – so gewollt (z. B. Web-GUI vom PC daheim).")
            else:
                add("shield", "warn" if others else "info", "PocketAP aus diesem Netz erreichbar",
                    (f"{len(others)} andere Geräte im Netz sehen PocketAP. " if others else "")
                    + "Web-GUI und Dateien sind nur per Passwort geschützt – „Im fremden Netz sperren“ einschalten.")
            if vpn:
                add("vpn", "ok", "VPN aktiv", "Der Verkehr der Geräte geht verschlüsselt durch das VPN.")
            level = worst(i["level"] for i in items)
            risk = assess(items, known, vpn, vpn and s["vpnKill"], s["dnsMode"] == "dot", shield)
            self.netcheck = {"level": level, "items": items, "risk": risk, "known": known, "checked": time.time(), "running": False, "shield": shield,
                             "uplink": {k: up[k] for k in ("iface", "wifi", "ssid", "gw")}, "vpn": vpn, "dot": dot}
            new_bad = {i["id"] for i in items if i["level"] == "bad"} - self._nc_alerted
            if new_bad:
                t = "; ".join(i["title"] for i in items if i["id"] in new_bad)
                self.log(f"Netzwerk-Sicherheit ({up['ssid'] or up['iface']}): {t}")
                self.notify_event(f"Netz unsicher: {t}")
            self._nc_alerted = {i["id"] for i in items if i["level"] == "bad"}
            return self.netcheck
        finally:
            self.netcheck["running"] = False
            self._nc_lock.release()

    def _nc_gateway_items(self, up):
        out = []
        mac, gw = up.get("gwMac", ""), up.get("gw", "")
        if not mac:
            return [{"id": "gateway", "level": "info", "title": "Router noch nicht gesehen", "text": ""}]
        first = self._nc_gw.setdefault(up["key"], mac)
        if first != mac:
            out.append({"id": "gateway", "level": "bad", "title": "Router-Adresse hat sich geändert",
                        "text": f"Der Router {gw} hatte {first}, jetzt {mac} – typisch für einen Angriff (ARP-Spoofing), "
                                "bei dem sich ein Gerät als Router ausgibt."})
        else:
            code, txt = self.r.run(["ip", "-j", "neigh", "show", "dev", up["iface"]])
            same = [ip for _d, ip, m in discover.parse_neigh(txt if code == 0 else "") if m == mac and ip != gw]
            if same:
                out.append({"id": "gateway", "level": "warn", "title": "Router-Adresse doppelt",
                            "text": f"{', '.join(same[:3])} hat dieselbe MAC wie der Router ({mac}) – möglicher Angriff (ARP-Spoofing)."})
            else:
                out.append({"id": "gateway", "level": "ok", "title": "Router unverändert", "text": f"{gw} · {mac}"})
        return out

    def watch_security(self, now=None):
        """From the slow network thread: new uplink -> full check (after 15 s); the router's MAC every 30 s;
        everything again every 30 minutes."""
        now = time.time() if now is None else now
        if self.state != "RUNNING" or now - self._nc_quick < self.QUICK_EVERY:
            return None
        self._nc_quick = now
        up = self.nc_uplink()
        if self.net.get("state") == "captive" and up:
            self._nc_captive.add(up["key"])
        if (up or {}).get("key") != self._nc_key:
            self._nc_key = (up or {}).get("key")
            self._nc_up = up
            self._nc_open = False
            self._nc_alerted = set()
            self._nc_due = now + 15
            self.netcheck = dict(self.netcheck, level="unknown", items=[], uplink={k: up[k] for k in ("iface", "wifi", "ssid", "gw")} if up else {})
            return "new"
        if not up:
            return None
        if self._nc_due and now >= self._nc_due or now - self._nc_full > self.FULL_EVERY:
            self._nc_due = 0
            self._nc_full = now
            self.run_netcheck(up)
            return "full"
        g = self._nc_gateway_items(up)
        if g[0]["level"] == "bad" and "gateway" not in self._nc_alerted:
            self.run_netcheck(up)
            return "alarm"
        return "quick"
