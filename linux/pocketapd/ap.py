"""Access point with hostapd, DHCP/DNS (incl. blocklist) with dnsmasq, NAT for IPv4 and IPv6 with
nftables. Everything that is changed is remembered and undone in stop(): when PocketAP stops, the
system is as before."""
import functools
import hashlib
import ipaddress
import json
import os
import re
import threading
import time
import zlib

from . import blocklist, netinfo

VIRTUAL_AP = "uap0"
GUEST_IF = "pa-guest"    # second network (guests) on the AP radio


def _guest_bssid(mac, seed):
    """BSSID of the guest network: the AP's MAC, locally administered, last byte changed (most chips
    accept a second BSS only with a MAC next to their own)."""
    try:
        b = [int(x, 16) for x in mac.split(":")]
        assert len(b) == 6
    except (ValueError, AssertionError, AttributeError):
        b = list(hashlib.sha256(seed.encode()).digest()[:6])
    b[0] = (b[0] & 0xFC) | 0x02
    b[5] = (b[5] + 1) & 0xFF
    return ":".join(f"{x:02x}" for x in b)


def ula_prefix(seed, subnet="49"):
    """Stable unique local IPv6 /64 (RFC 4193), derived from the machine id; one subnet per PocketAP network."""
    h = hashlib.sha256(seed.encode()).digest()
    return f"fd{h[0]:02x}:{h[1]:02x}{h[2]:02x}:{h[3]:02x}{h[4]:02x}:{subnet}"


class Net:
    """A network PocketAP runs itself: Wi-Fi AP or LAN port, with DHCP, DNS (filter) and NAT."""

    def __init__(self, iface, network, gw, ula=None, kind="lan"):
        self.iface, self.network, self.gw, self.ula, self.kind = iface, ipaddress.ip_network(network, strict=False), gw, ula, kind
        self.usb = False   # the cable to a PC, which usually has internet of its own: see dnsmasq_conf(gate)

    def __repr__(self):
        return f"Net({self.iface}, {self.network})"


from .dhcp import NETWORKD_DIR  # noqa: E402


def roles_of(s):
    """(ap iface or None, [(lan iface, ip_interface)], [wan ifaces], [services ifaces], [off ifaces])"""
    r = s.get("ifaceRoles") or {}
    by = lambda role: [n for n, x in sorted(r.items()) if x.get("role") == role]
    lans = [(n, ipaddress.ip_interface(r[n]["ip"])) for n in by("lan")]
    return (by("ap") or [None])[0], lans, by("wan") + by("sta"), by("services"), by("off")


def stas_of(s):
    """[(iface, ssid, psk)] of the Wi-Fi client ports (role "sta", part of the WAN ports)."""
    r = s.get("ifaceRoles") or {}
    return [(n, x.get("ssid", ""), x.get("psk", "")) for n, x in sorted(r.items()) if x.get("role") == "sta"]


def phy_caps(text):
    """Wi-Fi chip abilities from `iw phy <phy> info`: {1: {"ht": int, "vht": bool, "sgi80": bool}, 2: {...}}
    (band 1 = 2.4 GHz, band 2 = 5 GHz)."""
    out, band = {}, None
    for line in (text or "").splitlines():
        m = re.match(r"\s*Band (\d+):", line)
        if m:
            band = int(m.group(1))
            out[band] = {"ht": 0, "vht": False, "sgi80": False}
            continue
        if band is None:
            continue
        m = re.match(r"\s*Capabilities: 0x([0-9a-fA-F]+)", line)
        if m and not out[band]["ht"]:
            out[band]["ht"] = int(m.group(1), 16)
        if "VHT Capabilities" in line:
            out[band]["vht"] = True
        if "short GI (80 MHz)" in line:
            out[band]["sgi80"] = True
    return out


def _ht_capab(ht, ch, five):
    """hostapd ht_capab from the chip's HT capability bits: 40 MHz doubles the speed (what the chip can)."""
    if not ht & 0x02:
        return ""
    f = ["[HT40+]" if five or ch <= 7 else "[HT40-]"]
    f += [x for bit, x in ((0x01, "[LDPC]"), (0x20, "[SHORT-GI-20]"), (0x40, "[SHORT-GI-40]"), (0x80, "[TX-STBC]")) if ht & bit]
    if (ht >> 8) & 3 == 1:
        f.append("[RX-STBC1]")
    if ht & 0x800:
        f.append("[MAX-AMSDU-7935]")
    if not five and ht & 0x1000:
        f.append("[DSSS_CCK-40]")
    return "".join(f)


def hostapd_conf(iface, s, channel=None, ctrl_dir="/run/pocketap/hostapd", caps=None, guest=None):
    """[caps] = phy_caps() of the chip: wide channels (40/80 MHz) where the chip supports them.
    With [channel] (Wi-Fi uplink on the same chip) the AP stays at 20 MHz, the uplink sets the channel."""
    five = s["band5GHz"]
    ch = channel or (36 if five else 6)
    if channel:
        five = channel > 14
    lines = [
        f"interface={iface}", "driver=nl80211", f"ctrl_interface={ctrl_dir}",
        f"ssid={s['ssid']}", "utf8_ssid=1", f"country_code={s['country']}", "ieee80211d=1",
        f"hw_mode={'a' if five else 'g'}", f"channel={ch}", "ieee80211n=1", "wmm_enabled=1",
        "auth_algs=1", "wpa=2", f"wpa_passphrase={s['passphrase']}", *_security(s.get("apSecurity", "wpa2")),
        "rsn_pairwise=CCMP", f"ignore_broadcast_ssid={1 if s.get('apHidden') else 0}",
    ]
    if s.get("apIsolate"):
        lines.append("ap_isolate=1")
    c = (caps or {}).get(2 if five else 1) if not channel else None
    ht = _ht_capab(c["ht"], ch, five) if c else ""
    if ht:
        lines.append(f"ht_capab={ht}")
    if five:
        lines.append("ieee80211ac=1")
        seg = {36: 42, 40: 42, 44: 42, 48: 42, 149: 155, 153: 155, 157: 155, 161: 155}.get(ch)
        if c and c["vht"] and ht and seg:
            lines += ["vht_oper_chwidth=1", f"vht_oper_centr_freq_seg0_idx={seg}"]
            if c["sgi80"]:
                lines.append("vht_capab=[SHORT-GI-80]")
    if guest:
        # second network on the same radio: own name and password, devices isolated from each other
        lines += [f"bss={guest['iface']}", f"bssid={guest['bssid']}", f"ctrl_interface={ctrl_dir}", f"ssid={guest['ssid']}", "utf8_ssid=1",
                  "wpa=2", f"wpa_passphrase={guest['passphrase']}", *_security(s.get("apSecurity", "wpa2")),
                  "rsn_pairwise=CCMP", "ap_isolate=1"]
    return "\n".join(lines) + "\n"


def _security(mode):
    """wpa2: WPA2-PSK (all devices) · wpa3: SAE only (needs protected management frames) · mixed: both."""
    if mode == "wpa3":
        return ["wpa_key_mgmt=SAE", "ieee80211w=2", "sae_require_mfp=1", "sae_pwe=2"]
    if mode == "mixed":
        return ["wpa_key_mgmt=WPA-PSK SAE", "ieee80211w=1", "sae_pwe=2"]
    return ["wpa_key_mgmt=WPA-PSK"]


USB_LEASE = 120   # s: the PC asks again after half of it and learns that the internet is there (or gone)


def dnsmasq_conf(nets, rundir, block_file=None, servers=None, gate=True):
    """DHCP + DNS for every PocketAP network. Router and DNS server sent to the clients are dnsmasq's own
    address on the network the request came in on (dnsmasq default).
    [gate] False: PocketAP is not online. A PC on the USB cable then gets an address, but no router and no DNS
    server – Windows would prefer the board and lose the internet it has over its own WLAN."""
    lines = [f"interface={n.iface}" for n in nets]
    lines += ["bind-dynamic", "domain-needed", "bogus-priv"]
    for n in nets:
        hosts = list(n.network.hosts())
        first, last = hosts[min(9, len(hosts) - 1)], hosts[max(-55, -len(hosts))]
        lines.append(f"dhcp-range={first},{last},{n.network.netmask},{f'{USB_LEASE}' if n.usb else '12h'}")
        if n.usb and not gate:
            lines += [f"dhcp-option=tag:{n.iface},option:router", f"dhcp-option=tag:{n.iface},option:dns-server"]
            if n.ula:
                lines += [f"ra-param={n.iface},0,0", f"dhcp-option=tag:{n.iface},option6:dns-server"]
    lines += [f"dhcp-leasefile={rundir}/dnsmasq.leases", "dhcp-authoritative", "log-queries",
              f"log-facility={rundir}/dnsmasq.log", f"pid-file={rundir}/dnsmasq.pid", "cache-size=1000"]
    if nets:
        lines.append(f"address=/pocketap.lan/{nets[0].gw}")
    v6 = [n for n in nets if n.ula]
    if v6:
        lines.append("enable-ra")
        lines += [f"dhcp-range=::,constructor:{n.iface},ra-stateless,64,12h" for n in v6]
        lines.append(f"address=/pocketap.lan/{v6[0].ula}::1")
    if servers:
        # own DNS servers (or the local DNS-over-TLS stub) instead of the uplink's
        lines.append("no-resolv")
        lines += [f"server={x}" for x in servers]
    if block_file:
        lines.append(f"conf-file={block_file}")
    return "\n".join(lines) + "\n"


def nft_ruleset(nets, s, wan=None, protect=None, flow=None, x=None):
    """NAT of the PocketAP networks to the uplink: the WAN interfaces if set, otherwise every other
    interface. [protect] = (ports, allowed ifaces): those TCP ports are only reachable from the
    PocketAP interfaces, never from the uplink. [x] = extras (all optional):
    vpn: tunnel interface, kill: only through the tunnel (open while a login page waits: captive),
    guest: guest interfaces (internet only), blocked: MACs without internet, forwards: port forwarding
    [{"proto","port","ip","toPort"}], tor: (TransPort, DNSPort) for all devices, dnsForce: DNS of the devices
    always to PocketAP, acct: client IPs with byte counters."""
    x = x or {}
    pocket = sorted({n.iface for n in nets})
    q = lambda names: "{ " + ", ".join(f'"{i}"' for i in sorted(names)) + " }"
    vpn = x.get("vpn")
    kill = bool(x.get("kill")) and not x.get("captive")
    outs = sorted(set(wan or []) | ({vpn} if vpn else set())) if wan else None
    out = f'oifname "{vpn}"' if vpn and kill else f"oifname {q(outs)}" if outs else f"oifname != {q(pocket)}" if pocket else ""
    guest = sorted(set(x.get("guest") or []) & set(pocket))
    rules = ["table inet pocketap {"]
    flow = sorted(set(flow or [])) if s["nat"] and pocket and not x.get("tor") and not x.get("noflow") else []
    if flow:
        # fast path: after the first packets a connection bypasses the rule set (much less CPU per packet,
        # matters on single-core boards like the BeagleBone)
        rules += ["  flowtable fast {", f"    hook ingress priority 0; devices = {q(flow)};", "  }"]
    fw = [f for f in x.get("forwards") or [] if f.get("ip")]
    tor = x.get("tor")
    own = sorted(set(pocket) - set(guest))
    web80 = int(x.get("web80") or 0) if own else 0
    if pocket and (fw or tor or x.get("dnsForce") or web80):
        rules += ["  chain prerouting {", "    type nat hook prerouting priority dstnat; policy accept;"]
        if web80:
            # http://<PocketAP> without a port shows the web GUI, also when another web server has port 80
            # (the BeagleBone images come with nginx)
            rules.append(f"    iifname {q(own)} fib daddr type local tcp dport 80 redirect to :{web80}")
        up = f"iifname {q(wan)}" if wan else f"iifname != {q(pocket + ['lo'])}"
        for f in fw:
            for proto in (["tcp", "udp"] if f["proto"] == "both" else [f["proto"]]):
                rules.append(f"    {up} {proto} dport {int(f['port'])} dnat ip to {f['ip']}:{int(f.get('toPort') or f['port'])}")
        if tor:
            rules.append(f"    iifname {q(pocket)} udp dport 53 redirect to :{int(tor[1])}")
            rules.append(f"    iifname {q(pocket)} tcp dport 53 redirect to :{int(tor[1])}")
            for n in nets:
                rules.append(f'    iifname "{n.iface}" ip daddr != {n.gw} meta l4proto tcp redirect to :{int(tor[0])}')
        elif x.get("dnsForce"):
            rules.append(f"    iifname {q(pocket)} udp dport 53 redirect to :53")
            rules.append(f"    iifname {q(pocket)} tcp dport 53 redirect to :53")
        rules.append("  }")
    rules += ["  chain postrouting {", "    type nat hook postrouting priority srcnat; policy accept;"]
    if s["nat"] and pocket:
        for n in nets:
            rules.append(f"    ip saddr {n.network} {out} masquerade")
            if n.ula:
                rules.append(f"    ip6 saddr {n.ula}::/64 {out} masquerade")
    rules += ["  }", "  chain forward {", "    type filter hook forward priority filter; policy accept;"]
    acct = sorted(set(x.get("acct") or []))
    if acct and pocket:
        rules.append("    jump acct")
    if pocket and s["nat"]:
        # smaller packets where the way needs it (hotel networks, VPN), otherwise some pages hang
        rules.append("    tcp flags syn tcp option maxseg size set rt mtu")
    if pocket:
        blocked = sorted(set(m.lower() for m in x.get("blocked") or []))
        if blocked:
            rules.append(f"    iifname {q(pocket)} ether saddr {{ {', '.join(blocked)} }} drop")
        if fw or x.get("upnp"):
            rules.append("    ct status dnat accept")
        if tor:
            rules.append(f"    iifname {q(pocket)} drop")   # everything goes through Tor (IPv6 and UDP not)
        if guest:
            rules.append(f"    iifname {q(guest)} oifname {q(pocket)} drop")
            rules.append(f"    iifname {q(pocket)} oifname {q(guest)} ct state established,related accept")
            rules.append(f"    iifname {q(pocket)} oifname {q(guest)} drop")
        if len(pocket) > 1:
            rules.append(f"    iifname {q(pocket)} oifname {q(pocket)} accept")
        if s["nat"]:
            if flow:
                rules.append("    meta l4proto { tcp, udp } ct state established flow add @fast")
            rules.append(f"    iifname {q(pocket)} {out} accept")
            rules.append(f"    iifname {q(pocket)} drop")
            rules.append(f"    oifname {q(pocket)} ct state established,related accept")
            rules.append(f"    oifname {q(pocket)} drop")
        else:
            rules += [f"    iifname {q(pocket)} drop", f"    oifname {q(pocket)} drop"]
    rules += ["  }"]
    if acct and pocket:
        rules.append("  chain acct {")
        for ip in acct:
            fam = "ip6" if ":" in ip else "ip"
            rules.append(f'    {fam} saddr {ip} counter comment "up {ip}"')
            rules.append(f'    {fam} daddr {ip} counter comment "down {ip}"')
        rules.append("  }")
    inp = []
    sh = x.get("shield")
    if sh and sh[0] and sh[1]:
        # PocketAP in a foreign network: web GUI, HTTPS and files not reachable from the uplink
        inp.append(f"    iifname {q(sh[1])} tcp dport {{ {', '.join(str(int(p)) for p in sh[0])} }} drop")
    if protect and protect[0]:
        ports = ", ".join(str(p) for p in sorted(protect[0]))
        allowed = ", ".join(f'"{i}"' for i in sorted(set(protect[1]) | {"lo"}))
        inp.append(f"    tcp dport {{ {ports} }} iifname != {{ {allowed} }} drop")
    if guest:
        # guests: DHCP, DNS (and Tor) on PocketAP itself, nothing else (no web GUI, no files)
        allow = "53, 67, 68" + (f", {int(tor[0])}, {int(tor[1])}" if tor else "")
        inp += [f"    iifname {q(guest)} udp dport {{ {allow} }} accept", f"    iifname {q(guest)} tcp dport {{ {allow} }} accept",
                f"    iifname {q(guest)} meta l4proto {{ icmp, ipv6-icmp }} accept", f"    iifname {q(guest)} drop"]
    if inp:
        rules += ["  chain input {", "    type filter hook input priority filter; policy accept;"] + inp + ["  }"]
    rules.append("}")
    return "\n".join(rules) + "\n"


def parse_counters(text):
    """`nft -j list chain inet pocketap acct` -> {ip: [up bytes, down bytes]}."""
    import json as _j
    out = {}
    try:
        data = _j.loads(text or "{}").get("nftables", [])
    except ValueError:
        return out
    for item in data:
        r = item.get("rule")
        if not r:
            continue
        c = r.get("comment", "")
        b = next((e["counter"]["bytes"] for e in r.get("expr", []) if "counter" in e), 0)
        if " " in c:
            d, ip = c.split(" ", 1)
            out.setdefault(ip, [0, 0])[0 if d == "up" else 1] = b
    return out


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


def _in(ip, net):
    try:
        return ipaddress.ip_address(ip) in net
    except ValueError:
        return False


def one_at_a_time(f):
    """Several threads (switching roles, internet check, web GUI) change the networks: never two at once, otherwise
    two dnsmasq fight for the same port."""
    @functools.wraps(f)
    def g(self, *a, **kw):
        with self.busy:
            return f(self, *a, **kw)
    return g


class AccessPoint:
    def __init__(self, runner, rundir, log):
        self.busy = threading.RLock()
        self.r = runner
        self.rundir = rundir
        self.log = log
        self.procs = {}
        self.iface = None
        self.virtual = False
        self.ap_failed = False  # hostapd failed while the other networks run (retried by the daemon)
        self.waiting_wifi = False  # AP wanted, but no Wi-Fi interface (USB stick missing or re-connecting)
        self.guest, self.guest_error, self.extra, self.servers, self._nft, self._flow = None, "", {}, None, None, None
        self.nm_unmanaged = []
        self.nd_unmanaged = []
        self.lans = []
        self.nets = []
        self.sysctl_old = {}
        self.ula = None
        self.error = None
        self.info = {}
        self._dns_pos = 0
        self.gate = False          # router and DNS server for the PC on the USB cable (dnsmasq_conf)
        self.gate_at = 0.0         # when it changed (monotonic)
        self._pulsed = 0.0
        self.nat_error = ""        # the firewall rules were refused: no forwarding
        self.phys = None           # Wi-Fi interface of the own WLAN (self.iface can be a second one on top of it)
        self._taken = set()        # ports taken from NetworkManager / systemd-networkd
        self._addr = {}            # iface -> (cidr, ula) that PocketAP put there
        self._hostapd_want = None  # wanted hostapd configuration of the running own WLAN (before fallbacks)

    # -------------------------------------------------------------- helpers
    def _pick_iface(self, s):
        if s["wifiIface"] != "auto":
            return s["wifiIface"]
        wl = [i for i in netinfo.wifi_ifaces() if i != VIRTUAL_AP] or (["wlan0"] if self.r.simulate else [])
        # free sticks first, then the client stick (own WLAN next to it); never one that is off or has another job
        role = lambda i: (s.get("ifaceRoles") or {}).get(i, {}).get("role", "auto")
        return next((i for want in ("auto", "sta") for i in wl if role(i) == want), None)

    def wifi_present(self, s):
        """The Wi-Fi interface for the AP exists (USB sticks can appear late or vanish)."""
        phys = roles_of(s)[0] or self._pick_iface(s)
        return bool(phys) and self.iface_exists(phys)

    def iface_exists(self, name):
        return self.r.simulate or os.path.isdir(f"/sys/class/net/{name}")

    def _phy_caps(self, iface):
        code, info = self.r.run(["iw", "dev", iface, "info"])
        m = re.search(r"wiphy (\d+)", info or "")
        if code != 0 or not m:
            return None
        code, text = self.r.run(["iw", "phy", f"phy{m.group(1)}", "info"])
        return phy_caps(text) if code == 0 else None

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
    def _unmanage(self, iface):
        if iface in self._taken:
            return  # already ours (roles switched while running)
        self._taken.add(iface)
        if self._nm():
            code, st = self.r.run(["nmcli", "-g", "GENERAL.STATE", "device", "show", iface])
            if not (code == 0 and st.split()[:1] == ["10"]):   # 10 = unmanaged: it was never NetworkManager's
                give_back = not self.is_gadget(iface) or self._nm_own_profile(iface)
                self.r.run(["nmcli", "device", "set", iface, "managed", "no"])
                if give_back:
                    self.nm_unmanaged.append(iface)
        code, out = self.r.run(["systemctl", "is-active", "systemd-networkd"])
        if code == 0 and out.strip() == "active":
            # systemd-networkd (BeagleBone images) would put its own address / DHCP server back on the port:
            # a runtime file sorts before /etc/systemd/network and leaves the port to PocketAP until stop
            self.r.write(f"{NETWORKD_DIR}/00-pocketap-{iface}.network", f"[Match]\nName={iface}\n\n[Link]\nUnmanaged=yes\n")
            self.r.run(["networkctl", "reload"])
            self.nd_unmanaged.append(iface)

    def is_gadget(self, iface):
        """The board itself is the USB device (BeagleBone, Pi Zero: usb0 to the PC), not an adapter plugged in."""
        return "DEVTYPE=gadget" in (self.r.read(f"/sys/class/net/{iface}/uevent") or "")

    def _nm_own_profile(self, iface):
        """NetworkManager runs the USB gadget with a profile somebody made (fixed or shared address). Otherwise it
        only holds it because "managed yes" was set once (its own udev rule leaves gadgets alone) and would
        look for a DHCP server on the PC: the address and with it SSH would be gone."""
        code, con = self.r.run(["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", iface])
        if code != 0 or not con.strip():
            return False
        code, m = self.r.run(["nmcli", "-g", "ipv4.method", "connection", "show", con.strip()])
        return code == 0 and m.strip() in ("manual", "shared")

    def _ipv4(self, iface):
        """IPv4 addresses on the port now, as ["192.168.7.2/24"]."""
        code, out = self.r.run(["ip", "-j", "-4", "addr", "show", "dev", iface])
        try:
            return [f"{a['local']}/{a['prefixlen']}" for i in (json.loads(out or "[]") if code == 0 else [])
                    for a in i.get("addr_info", []) if a.get("local")]
        except (ValueError, KeyError, TypeError):
            return []

    @one_at_a_time
    def guard_addresses(self):
        """A LAN port lost PocketAP's address (another network service touched it): put it back."""
        for n in self.nets:
            if n.kind != "lan" or n.iface not in self._addr or not self.iface_exists(n.iface) or self.r.simulate:
                continue
            cidr = self._addr[n.iface][0]
            if cidr not in self._ipv4(n.iface):
                self.log(f"{n.iface}: Adresse {cidr} war weg – wieder gesetzt")
                self._addr.pop(n.iface)
                self._address(n.iface, cidr, n.ula)

    def _free_lan(self, iface):
        """Ends a LAN port. The USB port to the PC keeps its address: SSH over the cable must survive."""
        if not self.is_gadget(iface):
            self.r.run(["ip", "addr", "flush", "dev", iface])

    def _keep_gadgets(self, ports):
        """After giving ports back: a USB gadget port must have an address again. systemd-networkd sets its own
        within a second or two; if nobody does, PocketAP's stays."""
        left = {i: c for i, c in ports.items() if c and self.is_gadget(i) and self.iface_exists(i)}
        for wait in (0, 1, 2):   # networkd may take the address away a moment later
            if wait and left and not self.r.simulate:
                time.sleep(wait)
            for i, cidr in left.items():
                if not self._ipv4(i):
                    self.r.run(["ip", "addr", "replace", cidr, "dev", i])
                    self.r.run(["ip", "link", "set", i, "up"])

    def _manage_again(self, ifaces):
        """Gives ports back to NetworkManager / systemd-networkd."""
        self._taken -= set(ifaces)
        for i in ifaces:
            if i in self.nm_unmanaged:
                self.r.run(["nmcli", "device", "set", i, "managed", "yes"])
                self.nm_unmanaged.remove(i)
        nd = [i for i in ifaces if i in self.nd_unmanaged]
        for i in nd:
            self.r.remove(f"{NETWORKD_DIR}/00-pocketap-{i}.network")
            self.nd_unmanaged.remove(i)
        if nd:
            self.r.run(["networkctl", "reload"])
            for i in nd:
                self.r.run(["networkctl", "reconfigure", i])

    def _end(self, name):
        p = self.procs.pop(name, None)
        if p is not None:
            p.terminate()
            try:
                p.wait(5)
            except Exception:
                p.kill()

    @one_at_a_time
    def release(self, s, restart_ap=False):
        """Before new roles while running: frees only the ports that PocketAP no longer uses; the other
        networks, their devices and downloads go on. [restart_ap]: the own WLAN has to be built up again."""
        ap_role, lan_defs, *_ = roles_of(s)
        freed = []
        want = (ap_role or self._pick_iface(s)) if s["apEnabled"] else None
        # the stick of the own WLAN becomes the client (own WLAN at most next to it, on uap0)
        restart_ap = restart_ap or not self.virtual and self.phys in [n for n, *_ in stas_of(s)]
        if self.iface and (restart_ap or want != self.phys or not self.iface_exists(self.iface)):
            self._end("hostapd")
            self.r.run(["ip", "addr", "flush", "dev", self.iface])
            if self.virtual:
                self.r.run(["iw", "dev", self.iface, "del"])
            else:
                self._station_mode(self.iface)
            freed.append(self.iface)
            self.nets = [n for n in self.nets if n.kind not in ("ap", "guest")]
            self.iface, self.virtual, self.phys, self.guest, self.info, self._hostapd_want = None, False, None, None, {}, None
        lans = {n for n, _ in lan_defs}
        keep = {n: (self._addr.get(n) or ("",))[0] for n in self.lans if n not in lans}
        for n in keep:
            self._free_lan(n)
            freed.append(n)
            self.lans.remove(n)
            self.nets = [x for x in self.nets if x.iface != n]
        for n in freed:
            self._addr.pop(n, None)
        self._manage_again(freed)
        self._keep_gadgets(keep)
        return freed

    @one_at_a_time
    def start(self, s, protect=None, seed="pocketap", extra=None, servers=None, switch=False):
        """Wi-Fi AP (if apEnabled) and LAN ports (role "lan"): addresses, DHCP/DNS, NAT, firewall.
        [extra]: see nft_ruleset (VPN, guests, blocked devices, port forwarding, Tor, counters);
        [servers]: DNS servers for dnsmasq instead of the uplink's.
        [switch]: PocketAP runs already (after release()): only what is different is changed."""
        self.error = None
        old_guest, old_guest_error = self.guest, self.guest_error
        self.extra, self.servers = dict(extra or {}), servers
        self.guest = None
        if not switch:
            self.nm_unmanaged = []
            self.nd_unmanaged = []
            self._taken = set()
            self._addr, self._hostapd_want = {}, None
        self.waiting_wifi = False
        self.ap_failed = False
        ap_role, lan_defs, wan, _svc, _off = roles_of(s)
        nets = []
        chan = None
        phys = (ap_role or self._pick_iface(s)) if s["apEnabled"] else None
        if phys and not self.iface_exists(phys):
            phys = None
        off = s["apEnabled"] and not phys and any(x.get("role") in ("off", "sta") for n, x in (s.get("ifaceRoles") or {}).items()
                                                  if self.iface_exists(n) and n in (netinfo.wifi_ifaces() or ["wlan0"]))
        if s["apEnabled"] and not phys and not off:
            # no stick yet: everything else starts; the daemon starts the AP as soon as one appears
            self.waiting_wifi = True
            self.log("Keine WLAN-Schnittstelle gefunden – Access Point startet, sobald ein WLAN-Stick da ist")
        if phys and phys in [n for n, *_ in stas_of(s)] and not (switch and self.virtual) and not self._station_channel(phys):
            # the stick is the client and not connected (yet): never take it away from the client WLAN
            phys = None
        if phys:
            chan = self._station_channel(phys)
            if switch and self.virtual and self.phys == phys and self.iface:
                pass  # own WLAN next to the client WLAN keeps running
            elif chan:
                # Wi-Fi is the uplink: second (virtual) interface for the AP on the same channel
                code, out = self.r.run(["iw", "dev", phys, "interface", "add", VIRTUAL_AP, "type", "__ap"])
                if code != 0:
                    # not an error of the other networks: they run, the stick stays the client
                    self.log(f"{phys} ist mit einem WLAN verbunden, der Chip kann nicht gleichzeitig ein eigenes WLAN: {out.strip()[:120]}")
                    if ap_role:   # wanted as own WLAN, but something else has connected it: tried again later
                        self.ap_failed = True
                        self.error = f"WLAN-Access-Point: {phys} ist mit einem anderen WLAN verbunden"
                    phys = None
                else:
                    self.iface, self.virtual = VIRTUAL_AP, True
                    self.log(f"WLAN {phys} ist Uplink (Kanal {chan}): AP läuft parallel auf {VIRTUAL_AP}")
            else:
                self.iface, self.virtual = phys, False
        if phys:
            self.phys = phys
            self._unmanage(self.iface)
            self.r.run(["rfkill", "unblock", "wlan"])
            if self.virtual:
                # two networks on one stick need two MACs (many drivers give both the same one)
                own, mac = self._mac(phys), self._mac(self.iface)
                if own and own == mac and self.iface not in self._addr:
                    self.r.run(["ip", "link", "set", self.iface, "down"])
                    self.r.run(["ip", "link", "set", self.iface, "address", _guest_bssid(own, seed)])
            # power saving of the stick costs speed and causes drop-outs
            self.r.run(["iw", "dev", phys, "set", "power_save", "off"])
            self.ula = ula_prefix(seed) if s["ipv6"] else None
            self._address(self.iface, f"{s['apIp']}/{s['apPrefix']}", self.ula)
            nets.append(Net(self.iface, f"{s['apIp']}/{s['apPrefix']}", s["apIp"], self.ula, "ap"))
            if s.get("guestEnabled") and not self.virtual:
                gi = ipaddress.ip_interface(s["guestIp"])
                self.guest = {"iface": GUEST_IF, "ssid": s["guestSsid"], "passphrase": s["guestPassphrase"],
                              "bssid": _guest_bssid(self._mac(self.iface), seed), "ip": str(gi)}
                nets.append(Net(GUEST_IF, gi.network, str(gi.ip), None, "guest"))
                self.extra["guest"] = [GUEST_IF]
        self.lans = []
        for name, ifa in lan_defs:
            if name == self.iface:
                continue
            self._unmanage(name)
            ula = ula_prefix(seed, f"{0x1000 + zlib.crc32(name.encode()) % 0xe000:x}") if s["ipv6"] else None
            self._address(name, str(ifa), ula)
            self.lans.append(name)
            nets.append(Net(name, ifa.network, str(ifa.ip), ula, "lan"))
            nets[-1].usb = self.is_gadget(name) or s.get("mode") == "tether"
            self.log(f"LAN {name}: {ifa} mit DHCP" + (" und NAT" if s["nat"] else ""))
        self.nets = nets
        if not nets:
            if switch:
                self._end("hostapd")
                self._end("dnsmasq")
                self.r.run(["nft", "delete", "table", "inet", "pocketap"])
                self.info = {}
            return True

        os.makedirs(self.rundir, exist_ok=True) if not self.r.simulate else None
        bf = f"{self.rundir}/blocklist.conf"
        self.r.write(bf, blocklist.dnsmasq_conf(blocklist.domains(s)) if s["blocking"] else "")
        dp = f"{self.rundir}/dnsmasq.conf"
        keep_hp, hconf = False, ""
        if self.iface:
            hconf = hostapd_conf(self.iface, s, chan, f"{self.rundir}/hostapd", self._phy_caps(phys), self.guest)
            hp_proc = self.procs.get("hostapd")
            keep_hp = switch and hp_proc is not None and hp_proc.poll() is None and hconf == self._hostapd_want
            if keep_hp and self.guest and not old_guest:
                # the chip could not run the guest WLAN: still so
                nets = self.nets = [n for n in nets if n.kind != "guest"]
                self.extra["guest"] = []
            if keep_hp:
                self.guest, self.guest_error = old_guest, old_guest_error
        elif switch:
            self._end("hostapd")
        dconf = dnsmasq_conf(nets, self.rundir, bf, servers, self.gate)
        dns_proc = self.procs.get("dnsmasq")
        keep_dns = switch and dns_proc is not None and dns_proc.poll() is None and self.r.read(dp) == dconf
        if not keep_dns:
            self._end("dnsmasq")
            self.r.write(dp, dconf)
            self.r.write(f"{self.rundir}/dnsmasq.log", "")
            self._dns_pos = 0

        self._sysctl("net.ipv4.ip_forward", 1 if s["nat"] else 0)
        if s["ipv6"] and s["nat"]:
            # forwarding on would stop router advertisements on the uplink otherwise
            for up in wan or [netinfo.default_uplink(self.r)]:
                if up:
                    self._sysctl(f"net.ipv6.conf.{up}.accept_ra", 2)
            self._sysctl("net.ipv6.conf.all.forwarding", 1)
        if not switch:
            self.r.run(["nft", "delete", "table", "inet", "pocketap"])
        pocket = [n.iface for n in nets]
        prot = (protect[0], list(protect[1]) + pocket) if protect else None
        ups = [u for u in (wan or [netinfo.default_uplink(self.r)]) if u and u not in pocket]
        flow = pocket + ups if ups else []
        self._nft = (s, wan, prot)
        # while running: replaced in one step, open connections stay
        swap = "table inet pocketap {}\ndelete table inet pocketap\n" if switch else ""
        self.r.write(f"{self.rundir}/nat.nft", swap + nft_ruleset(nets, s, wan, prot, flow, self.extra))
        code, out = self.r.run(["nft", "-f", f"{self.rundir}/nat.nft"])
        if code != 0 and flow:
            # kernel without flow offload (nf_flow_table): the normal path
            self.r.run(["nft", "delete", "table", "inet", "pocketap"])
            self.r.write(f"{self.rundir}/nat.nft", nft_ruleset(nets, s, wan, prot, None, self.extra))
            code, out = self.r.run(["nft", "-f", f"{self.rundir}/nat.nft"])
            flow = []
        self.nat_error = "" if code == 0 else out.strip()[:200] or "nft fehlgeschlagen"
        if code != 0:
            self.log(f"Weiterleitung nicht geladen (nftables): {self.nat_error}")
        elif flow:
            self.log(f"Schnelle Weiterleitung (Flowtable) für {', '.join(flow)}")
        self._flow = flow

        if self.iface:
            hp = f"{self.rundir}/hostapd.conf"
            if not keep_hp:
                self._end("hostapd")
                self._hostapd_want = hconf
                self.r.write(hp, hconf, 0o600)
                self.procs["hostapd"] = self.r.spawn(["hostapd", hp], f"{self.rundir}/hostapd.log")
                self._addr.pop(GUEST_IF, None)
        if not keep_hp:
            self.guest_error = ""
        if not keep_dns:
            self.procs["dnsmasq"] = self.r.spawn(["dnsmasq", "--keep-in-foreground", f"--conf-file={dp}"],
                                                 f"{self.rundir}/dnsmasq.out")
        if self.guest and self.r.simulate:
            self._address(GUEST_IF, self.guest["ip"], None)
        if not self.r.simulate and not (keep_dns and (keep_hp or not self.iface)):
            time.sleep(1.5)
            hp_proc = self.procs.get("hostapd")
            if hp_proc is not None and hp_proc.poll() is not None and "ht_capab=" in self.r.read(f"{self.rundir}/hostapd.conf"):
                # the driver refused the wide channel: once more with the plain 20 MHz setting
                self.log("WLAN: breiter Kanal nicht möglich – Access Point mit 20 MHz")
                self.r.write(f"{self.rundir}/hostapd.conf", hostapd_conf(self.iface, s, chan, f"{self.rundir}/hostapd", None, self.guest), 0o600)
                self.procs["hostapd"] = self.r.spawn(["hostapd", f"{self.rundir}/hostapd.conf"], f"{self.rundir}/hostapd.log")
                time.sleep(1.5)
            hp_proc = self.procs.get("hostapd")
            if hp_proc is not None and hp_proc.poll() is not None and self.guest:
                # the chip cannot run a second network: the own WLAN without guests
                self.log("Gäste-WLAN: der WLAN-Chip kann kein zweites Netz – eigenes WLAN ohne Gäste")
                self.guest_error = "Der WLAN-Chip kann kein zweites WLAN gleichzeitig"
                self.guest = None
                nets = [n for n in nets if n.kind != "guest"]
                self.nets = nets
                self.r.write(f"{self.rundir}/hostapd.conf", hostapd_conf(self.iface, s, chan, f"{self.rundir}/hostapd"), 0o600)
                self.procs["hostapd"] = self.r.spawn(["hostapd", f"{self.rundir}/hostapd.conf"], f"{self.rundir}/hostapd.log")
                self.r.write(dp, dnsmasq_conf(nets, self.rundir, bf, servers, self.gate))
                time.sleep(1.5)
            for name, p in list(self.procs.items()):
                if self.procs.get(name) is not p:
                    continue  # replaced meanwhile (dnsmasq restarted after an AP failure)
                if p.poll() is not None:
                    tail = self.r.read(f"{self.rundir}/{'hostapd.log' if name == 'hostapd' else 'dnsmasq.out'}")[-300:]
                    msg = f"{name} beendet: {tail.strip().splitlines()[-1] if tail.strip() else 'unbekannter Fehler'}"
                    if name == "hostapd" and len(nets) > 1:
                        # only the Wi-Fi failed (stick, driver): the other networks keep running
                        self.log(f"Access Point ausgefallen ({msg}) – Internet-Weitergabe, LAN und USB laufen weiter")
                        self.procs.pop("hostapd")
                        self.r.run(["ip", "addr", "flush", "dev", self.iface])
                        self._addr.pop(self.iface, None)
                        if self.virtual:
                            self.r.run(["iw", "dev", self.iface, "del"])
                        nets = [n for n in nets if n.kind not in ("ap", "guest")]
                        self.guest = None
                        self.nets = nets
                        self.iface, self.virtual = None, False
                        self.ap_failed = True
                        self.error = f"WLAN-Access-Point: {self.wifi_hint() or msg}"
                        self.r.write(dp, dnsmasq_conf(nets, self.rundir, bf, servers, self.gate))
                        d = self.procs.pop("dnsmasq")
                        d.terminate()
                        try:
                            d.wait(5)
                        except Exception:
                            d.kill()
                        self.procs["dnsmasq"] = self.r.spawn(["dnsmasq", "--keep-in-foreground", f"--conf-file={dp}"],
                                                             f"{self.rundir}/dnsmasq.out")
                        time.sleep(1.5)
                        if self.procs["dnsmasq"].poll() is None:
                            continue
                        name = "dnsmasq"
                        tail = self.r.read(f"{self.rundir}/dnsmasq.out")[-300:]
                        msg = f"dnsmasq beendet: {tail.strip().splitlines()[-1] if tail.strip() else 'unbekannter Fehler'}"
                    self.error = msg
                    self.stop()
                    return False
        if self.guest and not self.r.simulate:
            self._address(GUEST_IF, self.guest["ip"], None)
        if self.iface and self.ula and not keep_hp:
            # hostapd switched the port off and on for the access point mode: that removed the IPv6 address
            self.r.run(["ip", "-6", "addr", "replace", f"{self.ula}::1/64", "dev", self.iface])
        if self.iface:
            self.info = {"ssid": s["ssid"], "passphrase": s["passphrase"], "ip": s["apIp"], "iface": self.iface,
                         "ipv6": f"{self.ula}::1" if self.ula else ""}
            self.log(f"Access Point „{s['ssid']}“ aktiv auf {self.iface} ({s['apIp']})")
        self.info["lans"] = [{"iface": n.iface, "ip": n.gw, "network": str(n.network), "ipv6": f"{n.ula}::1" if n.ula else ""}
                             for n in nets if n.kind == "lan"]
        self.info["wan"] = wan
        self.info["guest"] = {"ssid": self.guest["ssid"], "passphrase": self.guest["passphrase"], "ip": self.guest["ip"]} \
            if self.guest else None
        self.info["guestError"] = self.guest_error
        if self.iface and s.get("txPower"):
            # dBm -> mBm; "auto" = 0 (driver decides)
            code, out = self.r.run(["iw", "dev", self.iface, "set", "txpower", "fixed", str(int(s["txPower"]) * 100)])
            if code != 0:
                self.log(f"Sendeleistung: {out.strip()[:100]}")
        return True

    @one_at_a_time
    def restart_dnsmasq(self, servers):
        """Other DNS servers (login page done, DNS over TLS, VPN): dnsmasq with the new configuration."""
        self.servers = servers
        if "dnsmasq" not in self.procs:
            return False
        dp, bf = f"{self.rundir}/dnsmasq.conf", f"{self.rundir}/blocklist.conf"
        conf = dnsmasq_conf(self.nets, self.rundir, bf, servers, self.gate)
        if conf == self.r.read(dp):
            return False
        self.r.write(dp, conf)
        d = self.procs.pop("dnsmasq")
        d.terminate()
        try:
            d.wait(5)
        except Exception:
            d.kill()
        self.procs["dnsmasq"] = self.r.spawn(["dnsmasq", "--keep-in-foreground", f"--conf-file={dp}"], f"{self.rundir}/dnsmasq.out")
        return True

    PULSE_PAUSE = 30   # s between two short link breaks

    @one_at_a_time
    def set_gate(self, on):
        """PocketAP is online (or not any more): tell the PC on the USB cable. Its lease is only two minutes; to make
        it ask now, the USB network goes off for two seconds – the PC sees an unplugged cable. Not while somebody
        works over it with SSH: then it notices by itself within a minute."""
        if on == self.gate:
            return False
        self.gate, self.gate_at = on, time.monotonic()
        usb = [n for n in self.nets if n.usb]
        if not usb or not self.restart_dnsmasq(self.servers):
            return False
        self.log("PC am USB-Kabel: " + ("bekommt jetzt das Internet von PocketAP" if on else "kein Internet mehr über PocketAP"))
        for n in usb:
            self._pulse(n)
        return True

    def _pulse(self, n):
        code, out = self.r.run(["ss", "-Htn", "state", "established", "src", f"{n.gw}:22"])
        if code == 0 and out.strip():
            self.log(f"{n.iface}: SSH ist offen, der PC merkt es innerhalb einer Minute")
            return False
        if time.time() - self._pulsed < self.PULSE_PAUSE:
            return False
        self._pulsed = time.time()
        # one shell for off and on: the port never stays off, whatever happens to PocketAP meanwhile
        v6 = f"; ip -6 addr add {n.ula}::1/64 dev {n.iface}" if n.ula else ""
        self.r.spawn(["sh", "-c", f"ip link set {n.iface} down; sleep 2; ip link set {n.iface} up{v6}"])
        return True

    def _mac(self, iface):
        return self.r.read(f"/sys/class/net/{iface}/address").strip() if not self.r.simulate else "02:00:00:00:00:01"

    @one_at_a_time
    def reload_rules(self, extra):
        """New firewall extras (blocked devices, counters, VPN, kill switch) without restarting the networks."""
        if not getattr(self, "_nft", None) or not self.nets:
            return False
        self.extra = dict(extra, guest=[GUEST_IF] if self.guest else [])
        s, wan, prot = self._nft
        self.r.write(f"{self.rundir}/nat.nft", "table inet pocketap {}\ndelete table inet pocketap\n"
                     + nft_ruleset(self.nets, s, wan, prot, getattr(self, "_flow", None), self.extra))
        code, out = self.r.run(["nft", "-f", f"{self.rundir}/nat.nft"])
        if code != 0 and getattr(self, "_flow", None):
            # a port of the fast path is gone (stick unplugged): without fast path
            self._flow = None
            return self.reload_rules(extra)
        self.nat_error = "" if code == 0 else out.strip()[:200] or "nft fehlgeschlagen"
        if code != 0:
            self.log(f"Weiterleitung nicht geladen (nftables): {self.nat_error}")
        return code == 0

    def counters(self):
        code, out = self.r.run(["nft", "-j", "list", "chain", "inet", "pocketap", "acct"])
        return parse_counters(out) if code == 0 else {}

    def _address(self, iface, cidr, ula):
        if self._addr.get(iface) == (cidr, ula):
            return  # unchanged: connected devices notice nothing
        self._addr[iface] = (cidr, ula)
        if self._ipv4(iface) == [cidr]:
            # after an update or restart the address is still there: do not cut the connections over it
            self.r.run(["ip", "addr", "replace", cidr, "dev", iface])
        else:
            self.r.run(["ip", "addr", "flush", "dev", iface])
            self.r.run(["ip", "addr", "add", cidr, "dev", iface])
        if ula:
            self.r.run(["ip", "-6", "addr", "add", f"{ula}::1/64", "dev", iface])
        self.r.run(["ip", "link", "set", iface, "up"])

    # -------------------------------------------------------------- WLAN scan
    SCAN_IF = "pa-scan"

    def scan_wifi(self, iface, pause=False):
        """WLANs in range -> (networks or None, error). Most chips refuse a normal scan while they run the own
        WLAN ("Operation not supported"); then: forced scan, scan with a second interface on the same chip and,
        only with [pause], the own WLAN goes off for some seconds. Error "pause" = only possible with [pause]."""
        nap = (lambda t: None) if self.r.simulate else time.sleep
        own = iface == self.iface and "hostapd" in self.procs
        if not own:
            self._wake(iface, nap)

        def scan(dev, *flags):
            code, out = self.r.run(["iw", "dev", dev, "scan", *flags], timeout=20)
            if code != 0 and "(-16)" in out:   # another scan is running
                nap(3)
                code, out = self.r.run(["iw", "dev", dev, "scan", *flags], timeout=20)
            return netinfo.parse_wifi_scan(out) if code == 0 else None, out.strip()[-120:]
        nets, err = scan(iface)
        for wait in (4, 10):
            if nets is not None or own or "(-100)" not in err:
                break
            # "Network is down": the port was off or the stick logs in again; give it time, no off and on
            nap(wait)
            self._wake(iface, nap)
            nets, err = scan(iface)
        if nets is not None or not own:
            if nets is None and "(-100)" in err:
                err = f"{iface} lässt sich nicht einschalten – Stick aus- und wieder einstecken. " + self.wifi_hint()
            return nets, err.strip()
        nets, _ = scan(iface, "ap-force")
        if nets:
            return nets, ""
        code, _ = self.r.run(["iw", "dev", iface, "interface", "add", self.SCAN_IF, "type", "managed"])
        if code == 0:
            try:
                if self.r.run(["ip", "link", "set", self.SCAN_IF, "up"])[0] == 0:
                    nets, _ = scan(self.SCAN_IF)
            finally:
                self.r.run(["iw", "dev", self.SCAN_IF, "del"])
            if nets:
                return nets, ""
        return self._scan_paused(iface, scan, nap) if pause else (None, "pause")

    def _station_mode(self, iface):
        """Back from access point to client mode. hostapd does that itself when it ends; the port is only switched
        off (the type cannot be changed otherwise) when it did not: every off and on restarts the chip."""
        code, info = self.r.run(["iw", "dev", iface, "info"])
        if "type AP" in (info or ""):
            self.r.run(["ip", "link", "set", iface, "down"])
            self.r.run(["iw", "dev", iface, "set", "type", "managed"])

    def _wake(self, iface, nap):
        """Switches a Wi-Fi port on for a scan (it may be blocked, off or still in access point mode)."""
        self.r.run(["rfkill", "unblock", "wlan"])
        self._station_mode(iface)
        code, _ = self.r.run(["ip", "link", "set", iface, "up"])   # nothing happens if it is on already
        self.r.run(["iw", "dev", iface, "set", "power_save", "off"])
        if code != 0:
            nap(2)

    def _scan_paused(self, iface, scan, nap):
        self.log("WLAN-Suche: eigenes WLAN kurz aus")
        # not in procs meanwhile: the watchdog must not take the pause for a failure
        p = self.procs.pop("hostapd")
        p.terminate()
        try:
            p.wait(5)
        except Exception:
            p.kill()
        try:
            self._station_mode(iface)
            self.r.run(["ip", "link", "set", iface, "up"])
            nap(1)
            nets, err = scan(iface)
            if not nets:
                nap(4)
                again, err2 = scan(iface)
                nets, err = (again, err2) if again is not None else (nets, err)
        finally:
            self.procs["hostapd"] = self.r.spawn(["hostapd", f"{self.rundir}/hostapd.conf"], f"{self.rundir}/hostapd.log")
            nap(1.5)
            # taking the interface down removed the IPv6 address (and the guest interface)
            net = next((n for n in self.nets if n.iface == iface), None)
            self._addr.pop(iface, None)
            self._addr.pop(GUEST_IF, None)
            if net:
                self._address(iface, f"{net.gw}/{net.network.prefixlen}", net.ula)
            if self.guest:
                self._address(GUEST_IF, self.guest["ip"], None)
            self.log("WLAN-Suche fertig, eigenes WLAN wieder an")
        return nets, err

    @one_at_a_time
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

    def wifi_hint(self):
        """Plain-language cause of a Wi-Fi failure from the kernel log (USB sticks without enough power)."""
        try:
            return netinfo.usb_warning(self.r.run(["dmesg"])[1])
        except Exception:
            return ""

    @one_at_a_time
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
        keep = {n: (self._addr.get(n) or ("",))[0] for n in self.lans}
        for lan in self.lans:
            self._free_lan(lan)
        if self.iface:
            self.r.run(["ip", "addr", "flush", "dev", self.iface])
            if self.virtual:
                self.r.run(["iw", "dev", self.iface, "del"])
        self._manage_again(sorted(self._taken))
        self._keep_gadgets(keep)
        if self.iface or self.lans:
            self.log("Netzwerk beendet, Einstellungen zurückgesetzt")
        self.nm_unmanaged, self.lans, self.nets = [], [], []
        self.iface, self.virtual, self.info = None, False, {}
        self.phys, self._addr, self._hostapd_want, self.guest = None, {}, None, None
        self.gate, self.nat_error = False, ""

    @property
    def running(self):
        return bool(self.procs) and all(p.poll() is None for p in self.procs.values())

    def clients(self):
        """Devices in the PocketAP networks: Wi-Fi stations of the AP (with their lease) and LAN leases."""
        if not self.nets:
            return []
        leases = parse_leases(self.r.read(f"{self.rundir}/dnsmasq.leases"))
        macs = None
        if self.iface:
            code, out = self.r.run(["iw", "dev", self.iface, "station", "dump"])
            macs = set(parse_stations(out)) if code == 0 else None
        res = []
        for l in leases:
            net = next((n for n in self.nets if _in(l["ip"], n.network)), None)
            if net is None:
                continue
            if net.kind == "ap" and macs is not None and l["mac"].lower() not in macs:
                continue  # lease of a device that left the Wi-Fi
            res.append(dict(l, iface=net.iface))
        known = {l["mac"].lower() for l in leases}
        for m in sorted(macs or []):
            if m not in known:
                res.append({"mac": m, "ip": "", "name": "", "iface": self.iface})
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
