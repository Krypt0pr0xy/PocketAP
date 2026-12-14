"""Access point with hostapd, DHCP/DNS (incl. blocklist) with dnsmasq, NAT for IPv4 and IPv6 with
nftables. Everything that is changed is remembered and undone in stop(): when PocketAP stops, the
system is as before."""
import hashlib
import ipaddress
import os
import re
import time

from . import blocklist, netinfo

VIRTUAL_AP = "uap0"


def ula_prefix(seed):
    """Stable unique local IPv6 /64 for the AP (RFC 4193), derived from the machine id."""
    h = hashlib.sha256(seed.encode()).digest()
    return f"fd{h[0]:02x}:{h[1]:02x}{h[2]:02x}:{h[3]:02x}{h[4]:02x}:49"


def hostapd_conf(iface, s, channel=None, ctrl_dir="/run/pocketap/hostapd"):
    five = s["band5GHz"]
    ch = channel or (36 if five else 6)
    if channel:
        five = channel > 14
    lines = [
        f"interface={iface}", "driver=nl80211", f"ctrl_interface={ctrl_dir}",
        f"ssid={s['ssid']}", "utf8_ssid=1", f"country_code={s['country']}", "ieee80211d=1",
        f"hw_mode={'a' if five else 'g'}", f"channel={ch}", "ieee80211n=1", "wmm_enabled=1",
        "auth_algs=1", "wpa=2", f"wpa_passphrase={s['passphrase']}", "wpa_key_mgmt=WPA-PSK",
        "rsn_pairwise=CCMP", "ignore_broadcast_ssid=0",
    ]
    if five:
        lines.append("ieee80211ac=1")
    return "\n".join(lines) + "\n"


def dnsmasq_conf(iface, s, rundir, ula=None, block_file=None):
    net = ipaddress.ip_network(f"{s['apIp']}/{s['apPrefix']}", strict=False)
    hosts = list(net.hosts())
    first, last = hosts[min(9, len(hosts) - 1)], hosts[max(-55, -len(hosts))]
    lines = [
        f"interface={iface}", "bind-dynamic", "domain-needed", "bogus-priv",
        f"dhcp-range={first},{last},{net.netmask},12h",
        f"dhcp-option=option:router,{s['apIp']}",
        f"dhcp-option=option:dns-server,{s['apIp']}",
        f"dhcp-leasefile={rundir}/dnsmasq.leases",
        "dhcp-authoritative", "log-queries", f"log-facility={rundir}/dnsmasq.log",
        f"pid-file={rundir}/dnsmasq.pid", "cache-size=1000",
        "address=/pocketap.lan/" + s["apIp"],
    ]
    if ula:
        lines += ["enable-ra", f"dhcp-range=::,constructor:{iface},ra-stateless,64,12h",
                  f"address=/pocketap.lan/{ula}::1"]
    if block_file:
        lines.append(f"conf-file={block_file}")
    return "\n".join(lines) + "\n"


def nft_ruleset(iface, s, ula=None, protect=None):
    """NAT (masquerade) of the AP subnet to every other interface; [protect] = (ports, allowed ifaces):
    those TCP ports are only reachable from the PocketAP interfaces, never from the uplink."""
    net = ipaddress.ip_network(f"{s['apIp']}/{s['apPrefix']}", strict=False)
    rules = ["table inet pocketap {",
             "  chain postrouting {", "    type nat hook postrouting priority srcnat; policy accept;"]
    if s["nat"] and iface:
        rules.append(f'    ip saddr {net} oifname != "{iface}" masquerade')
        if ula:
            rules.append(f'    ip6 saddr {ula}::/64 oifname != "{iface}" masquerade')
    rules += ["  }", "  chain forward {", "    type filter hook forward priority filter; policy accept;"]
    if not iface:
        pass
    elif s["nat"]:
        rules += [f'    iifname "{iface}" accept', f'    oifname "{iface}" ct state established,related accept']
    else:
        rules += [f'    iifname "{iface}" drop', f'    oifname "{iface}" drop']
    rules += ["  }"]
    if protect and protect[0]:
        ports = ", ".join(str(p) for p in sorted(protect[0]))
        allowed = ", ".join(f'"{i}"' for i in sorted(set(protect[1]) | {"lo"}))
        rules += ["  chain input {", "    type filter hook input priority filter; policy accept;",
                  f"    tcp dport {{ {ports} }} iifname != {{ {allowed} }} drop", "  }"]
    rules.append("}")
    return "\n".join(rules) + "\n"


def parse_leases(text):
    out = []
    for line in (text or "").splitlines():
        p = line.split()
        if len(p) >= 4:
            out.append({"mac": p[1], "ip": p[2], "name": "" if p[3] == "*" else p[3]})
    return out


def parse_stations(text):
    return [m.lower() for m in re.findall(r"Station ([0-9a-fA-F:]{17})", text or "")]


_Q = re.compile(r"query\[(\w+)\] (\S+) from (\S+)")
_B = re.compile(r"config (\S+) is (0\.0\.0\.0|::)$")


def parse_dns_log(lines, now=None):
    """dnsmasq log -> [{time, client, host, type, blocked}] (blocked: answered from the blocklist)."""
    out = []
    last = {}
    for line in lines:
        m = _Q.search(line)
        if m:
            rec = {"time": now or time.time(), "client": m.group(3), "host": m.group(2).lower(),
                   "type": m.group(1), "blocked": False}
            out.append(rec)
            last[rec["host"]] = rec
            continue
        b = _B.search(line)
        if b and b.group(1).lower() in last:
            last[b.group(1).lower()]["blocked"] = True
    return out


class AccessPoint:
    def __init__(self, runner, rundir, log):
        self.r = runner
        self.rundir = rundir
        self.log = log
        self.procs = {}
        self.iface = None
        self.virtual = False
        self.nm_unmanaged = None
        self.sysctl_old = {}
        self.ula = None
        self.error = None
        self.info = {}
        self._dns_pos = 0

    # -------------------------------------------------------------- helpers
    def _pick_iface(self, s):
        if s["wifiIface"] != "auto":
            return s["wifiIface"]
        wl = [i for i in netinfo.wifi_ifaces() if i != VIRTUAL_AP]
        return wl[0] if wl else ("wlan0" if self.r.simulate else None)

    def _station_channel(self, iface):
        """Channel if [iface] is connected to a Wi-Fi network as client (uplink), else None."""
        code, out = self.r.run(["iw", "dev", iface, "link"])
        if code != 0 or "Connected to" not in out:
            return None
        code, info = self.r.run(["iw", "dev", iface, "info"])
        m = re.search(r"channel (\d+)", info)
        return int(m.group(1)) if m else None

    def _sysctl(self, key, value):
        code, old = self.r.run(["sysctl", "-n", key])
        if code == 0 and key not in self.sysctl_old:
            self.sysctl_old[key] = old.strip()
        self.r.run(["sysctl", "-q", "-w", f"{key}={value}"])

    def _nm(self):
        code, out = self.r.run(["nmcli", "-t", "-f", "RUNNING", "general"])
        return code == 0 and "running" in out

    # -------------------------------------------------------------- start / stop
    def start(self, s, protect=None, seed="pocketap"):
        self.error = None
        phys = self._pick_iface(s)
        if not phys:
            self.error = "Keine WLAN-Schnittstelle gefunden"
            return False
        chan = self._station_channel(phys)
        if chan:
            # Wi-Fi is the uplink: second (virtual) interface for the AP on the same channel
            code, out = self.r.run(["iw", "dev", phys, "interface", "add", VIRTUAL_AP, "type", "__ap"])
            if code != 0:
                self.error = f"WLAN ist Uplink und der Chip kann keinen zweiten AP: {out.strip()[:120]}"
                return False
            self.iface, self.virtual = VIRTUAL_AP, True
            self.log(f"WLAN {phys} ist Uplink (Kanal {chan}): AP läuft parallel auf {VIRTUAL_AP}")
        else:
            self.iface, self.virtual = phys, False
        iface = self.iface
        if self._nm():
            self.r.run(["nmcli", "device", "set", iface, "managed", "no"])
            self.nm_unmanaged = iface
        self.r.run(["rfkill", "unblock", "wlan"])
        self.r.run(["ip", "addr", "flush", "dev", iface])
        self.r.run(["ip", "addr", "add", f"{s['apIp']}/{s['apPrefix']}", "dev", iface])
        self.ula = ula_prefix(seed) if s["ipv6"] else None
        if self.ula:
            self.r.run(["ip", "-6", "addr", "add", f"{self.ula}::1/64", "dev", iface])
        self.r.run(["ip", "link", "set", iface, "up"])

        os.makedirs(self.rundir, exist_ok=True) if not self.r.simulate else None
        hp = f"{self.rundir}/hostapd.conf"
        self.r.write(hp, hostapd_conf(iface, s, chan, f"{self.rundir}/hostapd"), 0o600)
        bf = f"{self.rundir}/blocklist.conf"
        self.r.write(bf, blocklist.dnsmasq_conf(blocklist.domains(s)) if s["blocking"] else "")
        dp = f"{self.rundir}/dnsmasq.conf"
        self.r.write(dp, dnsmasq_conf(iface, s, self.rundir, self.ula, bf))
        self.r.write(f"{self.rundir}/dnsmasq.log", "")
        self._dns_pos = 0

        self._sysctl("net.ipv4.ip_forward", 1 if s["nat"] else 0)
        if self.ula and s["nat"]:
            uplink = netinfo.default_uplink(self.r)
            if uplink:  # forwarding on would stop router advertisements on the uplink otherwise
                self._sysctl(f"net.ipv6.conf.{uplink}.accept_ra", 2)
            self._sysctl("net.ipv6.conf.all.forwarding", 1)
        self.r.run(["nft", "delete", "table", "inet", "pocketap"])
        self.r.write(f"{self.rundir}/nat.nft", nft_ruleset(iface, s, self.ula, (protect[0], list(protect[1]) + [iface]) if protect else None))
        code, out = self.r.run(["nft", "-f", f"{self.rundir}/nat.nft"])
        if code != 0:
            self.log(f"nftables: {out.strip()[:200]}")

        self.procs["hostapd"] = self.r.spawn(["hostapd", hp], f"{self.rundir}/hostapd.log")
        self.procs["dnsmasq"] = self.r.spawn(["dnsmasq", "--keep-in-foreground", f"--conf-file={dp}"],
                                             f"{self.rundir}/dnsmasq.out")
        if not self.r.simulate:
            time.sleep(1.5)
            for name, p in self.procs.items():
                if p.poll() is not None:
                    tail = self.r.read(f"{self.rundir}/{'hostapd.log' if name == 'hostapd' else 'dnsmasq.out'}")[-300:]
                    self.error = f"{name} beendet: {tail.strip().splitlines()[-1] if tail.strip() else 'unbekannter Fehler'}"
                    self.stop()
                    return False
        self.info = {"ssid": s["ssid"], "passphrase": s["passphrase"], "ip": s["apIp"], "iface": iface,
                     "ipv6": f"{self.ula}::1" if self.ula else ""}
        self.log(f"Access Point „{s['ssid']}“ aktiv auf {iface} ({s['apIp']})")
        return True

    def update_blocklist(self, s):
        """New blocklist: rewrite the file, dnsmasq reloads on SIGHUP is not enough for conf-file -> restart."""
        if "dnsmasq" not in self.procs:
            return
        self.r.write(f"{self.rundir}/blocklist.conf", blocklist.dnsmasq_conf(blocklist.domains(s)) if s["blocking"] else "")
        p = self.procs.pop("dnsmasq")
        p.terminate()
        try:
            p.wait(5)
        except Exception:
            p.kill()
        self.procs["dnsmasq"] = self.r.spawn(["dnsmasq", "--keep-in-foreground", f"--conf-file={self.rundir}/dnsmasq.conf"],
                                             f"{self.rundir}/dnsmasq.out")

    def stop(self):
        for name, p in list(self.procs.items()):
            p.terminate()
            try:
                p.wait(5)
            except Exception:
                p.kill()
        self.procs.clear()
        self.r.run(["nft", "delete", "table", "inet", "pocketap"])
        for k, v in self.sysctl_old.items():
            self.r.run(["sysctl", "-q", "-w", f"{k}={v}"])
        self.sysctl_old.clear()
        if self.iface:
            self.r.run(["ip", "addr", "flush", "dev", self.iface])
            if self.virtual:
                self.r.run(["iw", "dev", self.iface, "del"])
        if self.nm_unmanaged:
            self.r.run(["nmcli", "device", "set", self.nm_unmanaged, "managed", "yes"])
            self.nm_unmanaged = None
        if self.iface:
            self.log("Access Point beendet, Netzwerk-Einstellungen zurückgesetzt")
        self.iface, self.virtual, self.info = None, False, {}

    @property
    def running(self):
        return bool(self.procs) and all(p.poll() is None for p in self.procs.values())

    def clients(self):
        if not self.iface:
            return []
        leases = parse_leases(self.r.read(f"{self.rundir}/dnsmasq.leases"))
        code, out = self.r.run(["iw", "dev", self.iface, "station", "dump"])
        macs = set(parse_stations(out)) if code == 0 else None
        res = [l for l in leases if macs is None or l["mac"].lower() in macs]
        known = {l["mac"].lower() for l in leases}
        for m in sorted(macs or []):
            if m not in known:
                res.append({"mac": m, "ip": "", "name": ""})
        return res

    def dns_events(self):
        """New dnsmasq log lines since the last call."""
        path = f"{self.rundir}/dnsmasq.log"
        if self.r.simulate:
            text = self.r.read(path)
            new, self._dns_pos = text[self._dns_pos:], len(text)
            return parse_dns_log(new.splitlines())
        try:
            with open(path, errors="replace") as f:
                f.seek(self._dns_pos)
                new = f.read()
                self._dns_pos = f.tell()
        except OSError:
            return []
        return parse_dns_log(new.splitlines())
