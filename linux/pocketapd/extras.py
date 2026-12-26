"""More travel-router functions mixed into the Daemon: VPN (WireGuard, OpenVPN) with kill switch, remote access
(Tailscale, ZeroTier), DNS over TLS, Tor, UPnP, QoS, uplink priority, device rules and data usage, status LEDs,
push button, notifications (ntfy), HTTPS certificate, backup/restore/reset, optional packages."""
import ipaddress
import json
import os
import re
import shutil
import threading
import time
import urllib.request

from . import ap, netinfo
from .settings import DEFAULTS, DOT_PROVIDERS

WG_IF, OVPN_IF = "pa-wg", "pa-ovpn"
STUB_PORT = 5453
TOR_TRANS, TOR_DNS = 9040, 9053
MOBILE_DRIVERS = ("rndis_host", "ipheth", "cdc_ncm", "cdc_mbim", "qmi_wwan", "huawei_cdc_ncm", "cdc_ether", "option")
PACKAGES = {  # what can be installed from the web GUI: package -> binary that shows it is there
    "wireguard-tools": "wg-quick", "openvpn": "openvpn", "tor": "tor", "stubby": "stubby",
    "miniupnpd-nftables": "miniupnpd", "iproute2": "tc", "iphone": "idevicepair",
}
SETS = {"iphone": ["usbmuxd", "libimobiledevice-utils"]}   # name in PocketAP -> packages
ARCH_SETS = {"iphone": ["usbmuxd", "libimobiledevice"]}
ARCH_NAMES = {"miniupnpd-nftables": "miniupnpd"}   # Debian package name -> Arch package name
WG_KEEP = {"interface": {"address", "privatekey", "listenport", "mtu", "dns"},
           "peer": {"publickey", "presharedkey", "allowedips", "endpoint", "persistentkeepalive"}}
OVPN_DROP = re.compile(r"\s*(script-security|up|down|route-up|route-pre-down|ipchange|client-connect|client-disconnect|"
                       r"learn-address|tls-verify|auth-user-pass-verify|plugin|management\S*|log|log-append|daemon|dev|"
                       r"dev-type|writepid|cd|chroot|user|group|status|auth-user-pass|setenv)\b", re.I)


def clean_wireguard(text):
    """wg-quick config without commands (PostUp & co. would run as root) and without DNS (dnsmasq uses it).
    Returns (config, [dns servers])."""
    out, dns, sec = [], [], None
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ";")):
            continue
        m = re.fullmatch(r"\[(\w+)\]", s)
        if m:
            sec = m.group(1).lower()
            if sec not in WG_KEEP:
                raise ValueError(f"Unbekannter Abschnitt [{m.group(1)}]")
            out.append(f"[{m.group(1).capitalize()}]")
            continue
        if "=" not in s or sec is None:
            raise ValueError(f"Zeile nicht verstanden: {s[:40]}")
        k, v = (x.strip() for x in s.split("=", 1))
        if any(ord(c) < 32 for c in v) or k.lower() not in WG_KEEP[sec]:
            continue
        if k.lower() == "dns":
            dns += [x.strip() for x in v.split(",") if _is_ip(x.strip())]
            continue
        out.append(f"{k} = {v}")
    if "[Interface]" not in out or "[Peer]" not in out or not any(l.lower().startswith("privatekey") for l in out):
        raise ValueError("WireGuard-Datei braucht [Interface] mit PrivateKey und [Peer]")
    return "\n".join(out) + "\n", dns


def clean_openvpn(text):
    """.ovpn without lines that run programs or change PocketAP's own settings."""
    out = [l for l in (text or "").splitlines() if not OVPN_DROP.match(l) and not any(ord(c) < 32 and c != "\t" for c in l)]
    if not any(l.strip().startswith("remote ") for l in out):
        raise ValueError("OpenVPN-Datei ohne „remote“-Zeile")
    return "\n".join(out) + "\n"


def stubby_conf(provider):
    lines = ["resolution_type: GETDNS_RESOLUTION_STUB", "dns_transport_list:", "  - GETDNS_TRANSPORT_TLS",
             "tls_authentication: GETDNS_AUTHENTICATION_REQUIRED", "tls_query_padding_blocksize: 128",
             "round_robin_upstreams: 1", "idle_timeout: 10000", "listen_addresses:", f"  - 127.0.0.1@{STUB_PORT}",
             "upstream_recursive_servers:"]
    for addr, name in DOT_PROVIDERS[provider]:
        lines += [f"  - address_data: {addr}", f'    tls_auth_name: "{name}"']
    return "\n".join(lines) + "\n"


def torrc(nets, datadir, rundir):
    lines = [f"DataDirectory {datadir}", "VirtualAddrNetworkIPv4 10.192.0.0/10", "AutomapHostsOnResolve 1",
             f"Log notice file {rundir}/tor.log", "AvoidDiskWrites 1"]
    for n in nets:
        lines += [f"TransPort {n.gw}:{TOR_TRANS}", f"DNSPort {n.gw}:{TOR_DNS}"]
    return "\n".join(lines) + "\n"


def upnp_conf(wan, nets):
    lines = [f"ext_ifname={wan}"] + [f"listening_ip={n.iface}" for n in nets] + [
        "port=0", "enable_natpmp=yes", "enable_upnp=yes", "secure_mode=yes", "system_uptime=yes",
        "upnp_table_name=pa_upnp", "upnp_nat_table_name=pa_upnp", "upnp_forward_chain=forward",
        "upnp_nat_chain=prerouting", "upnp_nat_postrouting_chain=postrouting"]
    lines += [f"allow 1024-65535 {n.network} 1024-65535" for n in nets] + ["deny 0-65535 0.0.0.0/0 0-65535"]
    return "\n".join(lines) + "\n"


UPNP_TABLE = """table inet pa_upnp {
  chain forward { type filter hook forward priority -1; policy accept; }
  chain prerouting { type nat hook prerouting priority dstnat - 1; policy accept; }
  chain postrouting { type nat hook postrouting priority srcnat - 1; policy accept; }
}
"""


def in_window(now_hm, frm, to):
    """"HH:MM" inside [frm, to) – also over midnight (20:00–07:00)."""
    if not frm:
        return False
    return frm <= now_hm < to if frm < to else now_hm >= frm or now_hm < to


def route_metrics(routes, kind_of):
    """Default routes [{dev, gateway, metric}] -> [(route, wanted metric)] that need a change:
    Ethernet 100, WLAN 600, mobile 700 (+ order)."""
    base = {"ETHERNET": 100, "WIFI": 600, "MOBILE": 700}
    out, seen = [], {}
    for r in sorted(routes, key=lambda r: r.get("dev", "")):
        k = kind_of(r.get("dev", ""))
        if k not in base or not r.get("gateway"):
            continue
        want = base[k] + seen.get(k, 0)
        seen[k] = seen.get(k, 0) + 1
        if r.get("metric", 0) != want:
            out.append((r, want))
    return out


def _is_ip(v):
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        return False


class ExtrasMixin:
    def extras_init(self):
        self.vpn = {"state": "off", "since": 0, "error": "", "dns": []}
        self.remote = {"tailscale": None, "zerotier": None}
        self.procs_x = {}            # name -> Popen (stubby, tor, openvpn, miniupnpd, gpiomon)
        self.usage = self._load_usage()
        self._last_counters = {}
        self._blocked = None
        self._acct = None
        self._rules_t = 0.0
        self._leds = {}
        self._dns_mode = None
        self._limit_warned = ""
        self.tool_jobs = {}

    # ------------------------------------------------------------ helpers
    def _cfgdir(self):
        d = os.path.join(self.statedir, "vpn")
        if not self.r.simulate:
            os.makedirs(d, mode=0o700, exist_ok=True)
        return d

    def has_tool(self, b):
        t = getattr(self, "_tools", None)   # tests: the tools "installed"
        if t is not None:
            return b in t
        return self.r.simulate or shutil.which(b) is not None

    def tools(self):
        return {p: self.has_tool(b) for p, b in PACKAGES.items()} | {
            "tailscale": self.has_tool("tailscale"), "zerotier": self.has_tool("zerotier-cli")}

    def install_package(self, name):
        if name not in PACKAGES:
            raise ValueError("Paket nicht erlaubt")
        if shutil.which("pacman") and not shutil.which("apt-get"):   # Arch Linux
            cmd = ["pacman", "-S", "--needed", "--noconfirm", *ARCH_SETS.get(name, [ARCH_NAMES.get(name, name)])]
        else:
            cmd = ["apt-get", "install", "-y", "--no-install-recommends", *SETS.get(name, [name])]
        self.log(f"Installiere {name} …")
        self.tool_jobs[name] = time.time()
        if shutil.which("systemd-run") and not self.r.simulate:
            self.r.run(["systemd-run", "--unit", f"pocketap-pkg-{name}-{int(time.time())}", "--collect",
                        "--setenv=DEBIAN_FRONTEND=noninteractive"] + cmd)
        else:
            self.r.spawn(cmd, f"{self.rundir}/pkg-{name}.log")

    def _spawn_x(self, name, args, log):
        self._stop_x(name)
        self.procs_x[name] = self.r.spawn(args, log)

    def _stop_x(self, name):
        p = self.procs_x.pop(name, None)
        if p is not None:
            p.terminate()
            try:
                p.wait(5)
            except Exception:
                p.kill()

    # ------------------------------------------------------------ VPN
    def save_vpn_config(self, kind, text):
        if kind == "wireguard":
            conf, dns = clean_wireguard(text)
            path = os.path.join(self._cfgdir(), f"{WG_IF}.conf")
            self.r.write(os.path.join(self._cfgdir(), "wg-dns.json"), json.dumps(dns), 0o600)
        elif kind == "openvpn":
            conf = clean_openvpn(text)
            path = os.path.join(self._cfgdir(), "pa.ovpn")
        else:
            raise ValueError("unbekannter VPN-Typ")
        self.r.write(path, conf, 0o600)
        self.log(f"VPN-Konfiguration ({kind}) gespeichert")
        return True

    def vpn_config_present(self, kind=None):
        kind = kind or self.s["vpnType"]
        name = f"{WG_IF}.conf" if kind == "wireguard" else "pa.ovpn"
        path = os.path.join(self._cfgdir(), name)
        return bool(self.r.read(path)) if self.r.simulate else os.path.exists(path)

    def vpn_iface(self, s=None):
        s = s or self.s.get()
        if not s["vpnEnabled"] or not self.vpn_config_present(s["vpnType"]):
            return None
        return WG_IF if s["vpnType"] == "wireguard" else OVPN_IF

    def start_vpn(self, s):
        iface = self.vpn_iface(s)
        if not iface:
            self.vpn = dict(self.vpn, state="off", error="" if not s["vpnEnabled"] else "Keine VPN-Konfiguration hochgeladen")
            return None
        d = self._cfgdir()
        if s["vpnType"] == "wireguard":
            if not self.has_tool("wg-quick"):
                self.vpn = dict(self.vpn, state="error", error="wireguard-tools fehlt (unter System installieren)")
                return iface
            self.r.run(["wg-quick", "down", f"{d}/{WG_IF}.conf"])
            code, out = self.r.run(["wg-quick", "up", f"{d}/{WG_IF}.conf"], timeout=30)
            try:
                dns = json.loads(self.r.read(f"{d}/wg-dns.json", "[]"))
            except ValueError:
                dns = []
            self.vpn = {"state": "up" if code == 0 else "error", "since": time.time(), "dns": dns,
                        "error": "" if code == 0 else out.strip()[-200:]}
        else:
            if not self.has_tool("openvpn"):
                self.vpn = dict(self.vpn, state="error", error="openvpn fehlt (unter System installieren)")
                return iface
            args = ["openvpn", "--config", f"{d}/pa.ovpn", "--dev", OVPN_IF, "--dev-type", "tun", "--script-security", "1",
                    "--connect-retry-max", "0", "--verb", "3"]
            if s["vpnUser"]:
                self.r.write(f"{d}/ovpn-auth", f"{s['vpnUser']}\n{s['vpnPass']}\n", 0o600)
                args += ["--auth-user-pass", f"{d}/ovpn-auth"]
            self.r.write(f"{self.rundir}/openvpn.log", "")
            self._spawn_x("openvpn", args, f"{self.rundir}/openvpn.log")
            self.vpn = {"state": "connecting", "since": time.time(), "dns": [], "error": ""}
        self.log(f"VPN ({s['vpnType']}): {self.vpn['state']}" + (f" – {self.vpn['error']}" if self.vpn["error"] else ""))
        return iface

    def stop_vpn(self):
        if self.vpn.get("state") == "off":
            return
        self.r.run(["wg-quick", "down", f"{self._cfgdir()}/{WG_IF}.conf"]) if self.has_tool("wg-quick") else None
        self._stop_x("openvpn")
        self.vpn = {"state": "off", "since": 0, "error": "", "dns": []}

    def vpn_status(self):
        st = dict(self.vpn, iface=self.vpn_iface())
        if st["iface"] == WG_IF and st["state"] == "up" and self.has_tool("wg"):
            code, out = self.r.run(["wg", "show", WG_IF, "latest-handshakes"])
            hs = [int(x) for x in re.findall(r"\s(\d+)\s*$", out, re.M)] if code == 0 else []
            st["handshake"] = max(hs) if hs else 0
            st["ok"] = bool(st["handshake"]) and time.time() - st["handshake"] < 180
        elif st["iface"] == OVPN_IF:
            log = self.r.read(f"{self.rundir}/openvpn.log")[-20000:]
            st["ok"] = "Initialization Sequence Completed" in log
            if st["ok"] and self.vpn["state"] == "connecting":
                self.vpn["state"] = "up"
            m = re.findall(r"AUTH_FAILED|Cannot resolve host address[^\n]*|TLS Error[^\n]*", log)
            if m and not st["ok"]:
                st["error"] = m[-1][:160]
        return st

    # ------------------------------------------------------------ remote access
    def apply_remote(self, s, nets):
        if self.has_tool("tailscale"):
            if s["tailscaleEnabled"]:
                routes = ",".join(str(n.network) for n in nets if n.kind != "guest")
                args = ["tailscale", "up", "--accept-dns=false", "--timeout=20s", f"--advertise-routes={routes}"]
                if s["tailscaleKey"]:
                    args.append(f"--auth-key={s['tailscaleKey']}")
                code, out = self.r.run(args, timeout=30)
                url = re.search(r"https://login\.tailscale\.com/\S+", out or "")
                self.remote["tailscale"] = {"login": url.group(0) if url else "", "error": "" if code == 0 or url else out.strip()[-160:]}
            elif self.remote.get("tailscale") is not None:
                self.r.run(["tailscale", "down"])
                self.remote["tailscale"] = None
        if self.has_tool("zerotier-cli"):
            code, out = self.r.run(["zerotier-cli", "-j", "listnetworks"])
            try:
                joined = {n["nwid"] for n in json.loads(out or "[]")} if code == 0 else set()
            except ValueError:
                joined = set()
            want = s["zerotierNetwork"]
            for nw in joined - {want}:
                self.r.run(["zerotier-cli", "leave", nw])
            if want and want not in joined:
                self.r.run(["zerotier-cli", "join", want])

    def remote_status(self):
        out = {"tools": {"tailscale": self.has_tool("tailscale"), "zerotier": self.has_tool("zerotier-cli")}}
        if self.has_tool("tailscale") and self.s["tailscaleEnabled"]:
            code, txt = self.r.run(["tailscale", "status", "--json"])
            try:
                j = json.loads(txt) if code == 0 else {}
            except ValueError:
                j = {}
            out["tailscale"] = dict(self.remote.get("tailscale") or {}, state=j.get("BackendState", ""),
                                    ips=(j.get("Self") or {}).get("TailscaleIPs", []),
                                    name=(j.get("Self") or {}).get("DNSName", ""))
        if self.has_tool("zerotier-cli") and self.s["zerotierNetwork"]:
            code, txt = self.r.run(["zerotier-cli", "-j", "listnetworks"])
            try:
                n = next((x for x in json.loads(txt or "[]") if x.get("nwid") == self.s["zerotierNetwork"]), {})
            except ValueError:
                n = {}
            out["zerotier"] = {"status": n.get("status", ""), "ips": n.get("assignedAddresses", []), "name": n.get("name", "")}
        return out

    # ------------------------------------------------------------ DNS
    def dns_servers(self, s):
        """DNS servers for dnsmasq: None = the uplink's. While a login page waits the uplink's DNS is needed."""
        if s["torEnabled"]:
            return None
        up = self.uplink_servers() if self.several() else None
        if self.net.get("state") == "captive":
            self._dns_mode = "captive"
            return up
        if s["dnsMode"] == "dot":
            self._dns_mode = "dot"
            return [f"127.0.0.1#{STUB_PORT}"]
        if s["dnsMode"] == "custom" and s["dnsServers"].strip():
            self._dns_mode = "custom"
            return [x for x in re.split(r"[ ,]+", s["dnsServers"].strip()) if x]
        if self.vpn_iface(s):
            # with the VPN, DNS goes through the tunnel too (no DNS leak to the hotel's server)
            self._dns_mode = "vpn"
            return self.vpn.get("dns") or [a for a, _ in DOT_PROVIDERS["quad9"]]
        self._dns_mode = "auto"
        return up

    def start_dns(self, s):
        if s["dnsMode"] != "dot":
            self._stop_x("stubby")
            return
        if not self.has_tool("stubby"):
            self.log("DNS über TLS: stubby fehlt (unter System installieren) – DNS des Anbieters unverschlüsselt")
            self._dot_missing = True
            return
        self._dot_missing = False
        self.r.write(f"{self.rundir}/stubby.yml", stubby_conf(s["dnsProvider"]))
        self._spawn_x("stubby", ["stubby", "-C", f"{self.rundir}/stubby.yml"], f"{self.rundir}/stubby.log")

    # ------------------------------------------------------------ Tor, UPnP, QoS
    def start_tor(self, s, nets):
        if not s["torEnabled"]:
            self._stop_x("tor")
            return
        if not self.has_tool("tor"):
            self.log("Tor fehlt (unter System installieren)")
            return
        dd = os.path.join(self.statedir, "tor")
        if not self.r.simulate:
            os.makedirs(dd, mode=0o700, exist_ok=True)
        self.r.write(f"{self.rundir}/torrc", torrc(nets, dd, self.rundir))
        self._spawn_x("tor", ["tor", "-f", f"{self.rundir}/torrc"], f"{self.rundir}/tor.out")
        self.log("Tor: alle Geräte surfen über das Tor-Netz (Webseiten laden langsamer)")

    def tor_status(self):
        if not self.s["torEnabled"]:
            return None
        log = self.r.read(f"{self.rundir}/tor.log")[-8000:]
        m = re.findall(r"Bootstrapped (\d+)%", log)
        return {"progress": int(m[-1]) if m else 0, "running": "tor" in self.procs_x, "tool": self.has_tool("tor")}

    def uplinks(self, s=None):
        s = s or self.effective()
        wan = ap.roles_of(s)[2]
        if wan:
            return wan
        d = netinfo.default_uplink(self.r)
        return [d] if d else []

    def start_upnp(self, s, nets):
        self._stop_x("miniupnpd")
        self.r.run(["nft", "delete", "table", "inet", "pa_upnp"])
        if not s["upnpEnabled"]:
            return
        ups = self.uplinks(s)
        if not ups or not self.has_tool("miniupnpd"):
            self.log("UPnP: " + ("kein Uplink" if not ups else "miniupnpd fehlt (unter System installieren)"))
            return
        self.r.write(f"{self.rundir}/upnp.nft", UPNP_TABLE)
        self.r.run(["nft", "-f", f"{self.rundir}/upnp.nft"])
        self.r.write(f"{self.rundir}/miniupnpd.conf", upnp_conf(ups[0], [n for n in nets if n.kind != "guest"]))
        self._spawn_x("miniupnpd", ["miniupnpd", "-d", "-f", f"{self.rundir}/miniupnpd.conf"], f"{self.rundir}/miniupnpd.log")

    def start_qos(self, s, nets):
        self.stop_qos()
        if not s["qosEnabled"] or not (s["qosUp"] or s["qosDown"]):
            return
        if not self.has_tool("tc"):
            self.log("QoS: tc fehlt (Paket iproute2)")
            return
        done = []
        for up in self.uplinks(s)[:1]:
            if s["qosUp"]:
                code, out = self.r.run(["tc", "qdisc", "replace", "dev", up, "root", "cake", "bandwidth", f"{s['qosUp']}mbit", "nat"])
                if code != 0:
                    self.log(f"QoS: {out.strip()[:120]}")
                    return
                done.append(up)
        if s["qosDown"]:
            for n in nets:
                code, _ = self.r.run(["tc", "qdisc", "replace", "dev", n.iface, "root", "cake", "bandwidth", f"{s['qosDown']}mbit", "besteffort"])
                if code == 0:
                    done.append(n.iface)
        self._qos = done
        self.log(f"QoS (cake) auf {', '.join(done)}")

    def stop_qos(self):
        for d in getattr(self, "_qos", []):
            self.r.run(["tc", "qdisc", "del", "dev", d, "root"])
        self._qos = []

    # ------------------------------------------------------------ uplink priority
    def fix_route_metrics(self):
        if not self.s["uplinkPriority"] or self.several():
            return []
        code, out = self.r.run(["ip", "-j", "route", "show", "default"])
        try:
            routes = json.loads(out or "[]") if code == 0 else []
        except ValueError:
            return []
        changed = []
        for r, want in route_metrics(routes, self.uplink_kind):
            base = ["default", "via", r["gateway"], "dev", r["dev"]]
            self.r.run(["ip", "route", "add"] + base + ["metric", str(want)] + (["proto", r["protocol"]] if r.get("protocol") else []))
            self.r.run(["ip", "route", "del"] + base + (["metric", str(r["metric"])] if "metric" in r else []))
            changed.append((r["dev"], want))
        return changed

    def uplink_kind(self, dev):
        if not self.r.simulate:
            try:
                drv = os.path.basename(os.readlink(f"/sys/class/net/{dev}/device/driver"))
            except OSError:
                drv = ""
            if drv in MOBILE_DRIVERS:
                return "MOBILE"
        return netinfo.classify(dev)

    # ------------------------------------------------------------ devices: rules and data usage
    def _load_usage(self):
        try:
            with open(os.path.join(self.statedir, "usage.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"day": "", "month": "", "dev": {}, "total": {"day": 0, "month": 0}}

    def _save_usage(self):
        if self.r.simulate:
            return
        try:
            p = os.path.join(self.statedir, "usage.json")
            with open(p + ".tmp", "w") as f:
                json.dump(self.usage, f)
            os.replace(p + ".tmp", p)
        except OSError:
            pass

    def account(self, clients, counters, now=None):
        """Adds the byte counters since the last call to the devices (by MAC) and the totals."""
        now = time.time() if now is None else now
        day, month = time.strftime("%Y-%m-%d", time.localtime(now)), time.strftime("%Y-%m", time.localtime(now))
        u = self.usage
        if u.get("month") != month:
            u["month"] = month
            u["total"]["month"] = 0
            for d in u["dev"].values():
                d["month"] = 0
        if u.get("day") != day:
            u["day"] = day
            u["total"]["day"] = 0
            for d in u["dev"].values():
                d["day"] = 0
        mac_of = {c["ip"]: c["mac"].lower() for c in clients if c.get("ip") and c.get("mac")}
        tot = self.uplink_bytes()
        if tot is not None:
            last = getattr(self, "_last_uplink", None)
            if last is not None:
                delta = tot - last if tot >= last else tot
                u["total"]["day"] += delta
                u["total"]["month"] += delta
            self._last_uplink = tot
        for ip, (up, down) in counters.items():
            last = self._last_counters.get(ip, (0, 0))
            du, dd = max(0, up - last[0]) if up >= last[0] else up, max(0, down - last[1]) if down >= last[1] else down
            mac = mac_of.get(ip)
            if mac and (du or dd):
                d = u["dev"].setdefault(mac, {"day": 0, "month": 0, "name": ""})
                d["day"] += du + dd
                d["month"] += du + dd
                n = next((c.get("name") for c in clients if c.get("mac", "").lower() == mac and c.get("name")), "")
                if n:
                    d["name"] = n
        self._last_counters = dict(counters)
        return u

    def uplink_bytes(self):
        """Bytes in + out of the uplinks (interface statistics: exact also with the fast path)."""
        if self.r.simulate:
            return getattr(self, "_fake_uplink", None)
        n = 0
        for up in self.uplinks():
            for f in ("rx_bytes", "tx_bytes"):
                v = self.r.read(f"/sys/class/net/{up}/statistics/{f}").strip()
                n += int(v) if v.isdigit() else 0
        return n

    def per_device(self, s):
        """Data per device needs counters in the firewall, which the fast path (flowtable) would skip."""
        return s["usagePerDevice"] or any(r.get("limitMb") for r in s["deviceRules"])

    def blocked_macs(self, s, now=None):
        now = time.time() if now is None else now
        hm = time.strftime("%H:%M", time.localtime(now))
        out = set()
        for r in s["deviceRules"]:
            mac = r["mac"].lower()
            used = self.usage["dev"].get(mac, {}).get("day", 0)
            if r.get("block") or in_window(hm, r.get("from", ""), r.get("to", "")) \
                    or r.get("limitMb") and used >= r["limitMb"] * 1_000_000:
                out.add(mac)
        return out

    def firewall_extra(self, s, clients=None):
        x = {"blocked": sorted(self.blocked_macs(s)), "forwards": s["portForwards"], "dnsForce": s["dnsForce"],
             "captive": self.net.get("state") == "captive"}
        if s["webPort"] != 80:
            x["web80"] = s["webPort"]
        v = self.vpn_iface(s)
        if v:
            x["vpn"], x["kill"] = v, s["vpnKill"]
        if s["torEnabled"]:
            x["tor"] = (TOR_TRANS, TOR_DNS)
        if s["upnpEnabled"]:
            x["upnp"] = True
        sh = self.shield_rule(s) if hasattr(self, "shield_rule") else None
        if sh:
            x["shield"] = sh
        if self.per_device(s):
            x["acct"] = sorted({c["ip"] for c in (clients or []) if c.get("ip")})
            x["noflow"] = True
        else:
            x["acct"] = []
        return x

    def rules_tick(self, now=None):
        """Every minute: data usage, blocked devices (rules, times, limits), counters for new devices, VPN
        watchdog, LEDs, uplink order; the firewall is reloaded only when something changed."""
        now = time.time() if now is None else now
        if self.state != "RUNNING" or now - self._rules_t < 60:
            return None
        self._rules_t = now
        s = self.effective()
        clients = self.ap.clients() if self.ap.nets else []
        self.account(clients, self.ap.counters() if self.ap.nets else {}, now)
        if int(now) % 300 < 60:
            self._save_usage()
        x = self.firewall_extra(s, clients)
        key = (tuple(x["blocked"]), tuple(x["acct"]), x.get("captive"), repr(x.get("shield")))
        changed = key != (self._blocked, self._acct, getattr(self, "_captive", None), getattr(self, "_shield", None))
        if changed and self.ap.nets:
            new = set(x["blocked"]) - set(self._blocked or ())
            for m in new:
                name = next((r.get("name") for r in s["deviceRules"] if r["mac"] == m), "") or m
                self.log(f"Gerät {name}: Internet gesperrt (Regel, Zeit oder Limit)")
            self.ap.reload_rules(x)
        self._blocked, self._acct, self._captive = tuple(x["blocked"]), tuple(x["acct"]), x.get("captive")
        self._shield = repr(x.get("shield"))
        lim = s["dataLimitMb"]
        if lim and self.usage["total"]["month"] >= lim * 1_000_000 and self._limit_warned != self.usage["month"]:
            self._limit_warned = self.usage["month"]
            self.log(f"Datenlimit: diesen Monat schon {self.usage['total']['month'] // 1_000_000} MB (Limit {lim} MB)")
            self.notify_event(f"Datenlimit erreicht: {self.usage['total']['month'] // 1_000_000} MB diesen Monat")
        # DNS mode: back to DNS over TLS / VPN DNS once the login page is done
        want = self.dns_servers(s)
        if want != self.ap.servers and self.ap.nets and not (want is None and self.several()):
            self.ap.restart_dnsmasq(want)
            self.log("DNS: " + (", ".join(want) if want else "vom Uplink"))
        st = self.vpn_status() if self.vpn_iface(s) else None
        if st and s["vpnType"] == "wireguard" and st["state"] == "up" and not self.ap.iface_exists(WG_IF):
            self.log("VPN-Schnittstelle weg – VPN startet neu")
            self.start_vpn(s)
        self.fix_route_metrics()
        self.update_leds()
        return changed

    # ------------------------------------------------------------ LEDs and button
    def led_names(self):
        if self.r.simulate:
            return getattr(self, "_fake_leds", [])
        try:
            return sorted(n for n in os.listdir("/sys/class/leds") if re.fullmatch(r"beaglebone:green:usr[0-3]", n))
        except OSError:
            return []

    def _led(self, name, mode):
        """mode: on | off | blink"""
        base = f"/sys/class/leds/{name}"
        if name not in self._leds:
            self._leds[name] = (self.r.read(f"{base}/trigger") or "")
        if mode == "blink":
            self.r.write(f"{base}/trigger", "timer")
        else:
            self.r.write(f"{base}/trigger", "none")
            self.r.write(f"{base}/brightness", "1" if mode == "on" else "0")

    def led_plan(self):
        """usr1 internet (blinks: login page), usr2 own WLAN (blinks: rescue WLAN), usr3 VPN (blinks: not connected).
        usr0 keeps its heartbeat."""
        n = self.net.get("state")
        inet = "on" if n == "online" else "blink" if n == "captive" else "off"
        wifi = "blink" if getattr(self, "rescue", None) else "on" if self.ap.iface else "off"
        v = self.vpn_status() if self.vpn_iface() else None
        vpn = "off" if not v else "on" if v.get("ok") else "blink"
        return {"usr1": inet, "usr2": wifi if self.state == "RUNNING" else "off", "usr3": vpn}

    def update_leds(self):
        names = self.led_names()
        if not names or not self.s["ledStatus"]:
            return None
        plan = self.led_plan()
        cur = getattr(self, "_led_state", {})
        for n in names:
            k = n.rsplit(":", 1)[-1]
            if k in plan and cur.get(k) != plan[k]:
                self._led(n, plan[k])
        self._led_state = plan
        return plan

    def restore_leds(self):
        for n, trig in self._leds.items():
            m = re.search(r"\[(\S+)\]", trig)
            self.r.write(f"/sys/class/leds/{n}/trigger", m.group(1) if m else "none")
        self._leds, self._led_state = {}, {}

    def start_button(self):
        spec = self.s["buttonGpio"]
        self._stop_x("gpiomon")
        if not spec or not self.has_tool("gpiomon"):
            return
        chip, line = spec.split(":")
        p = self.r.spawn(["gpiomon", "-c", f"gpiochip{chip}", "-b", "pull-up", "-e", "both", line], f"{self.rundir}/gpiomon.log")
        self.procs_x["gpiomon"] = p
        threading.Thread(target=self._button_loop, args=(p,), daemon=True).start()

    def _button_loop(self, p):
        down = None
        for raw in iter(p.stdout.readline, b"") if getattr(p, "stdout", None) else []:
            line = raw.decode(errors="replace").lower()
            if "fall" in line:
                down = time.time()
            elif "ris" in line and down:
                self.button_pressed(time.time() - down)
                down = None

    def button_pressed(self, seconds):
        """Short: own WLAN now (rescue WLAN). 10 s or more: network back to automatic (roles and location cleared)."""
        if seconds >= 10:
            self.log("Knopf (lang): Netzwerk zurück auf automatisch")
            self.apply_settings({"ifaceRoles": {}, "site": ""})
            return "reset"
        stas = [n for n, ssid, _ in ap.stas_of(self.effective()) if ssid]
        if stas and not getattr(self, "rescue", None):
            self.rescue, self._rescue_since = stas[0], time.time()
            self.log(f"Knopf: Notfall-WLAN auf {stas[0]}")
            self._restart_async()
            return "rescue"
        self.log("Knopf: PocketAP startet neu")
        self._restart_async()
        return "restart"

    # ------------------------------------------------------------ notifications
    def notify(self, text, opener=None):
        url = self.s["ntfyUrl"]
        if not url:
            return False
        try:
            req = urllib.request.Request(url, data=text.encode(), headers={"Title": "PocketAP", "Tags": "satellite"})
            (opener or urllib.request.urlopen)(req, timeout=10).read()
            return True
        except Exception as e:
            self.logs.append(time.strftime("%H:%M:%S ") + f"Benachrichtigung: {getattr(e, 'reason', e)}")
            return False

    # ------------------------------------------------------------ HTTPS
    def tls_files(self):
        d = os.path.join(os.path.dirname(self.s.path) or ".", "tls")
        cert, key = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
        if not (os.path.exists(cert) and os.path.exists(key)):
            os.makedirs(d, mode=0o700, exist_ok=True)
            s = self.s.get()
            san = f"DNS:pocketap.lan,DNS:localhost,IP:{s['apIp']},IP:127.0.0.1"
            code, out = self.r.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                                    "-days", "3650", "-nodes", "-keyout", key, "-out", cert, "-subj", "/CN=pocketap.lan",
                                    "-addext", f"subjectAltName={san}"])
            if code != 0:
                raise OSError(f"Zertifikat: {out.strip()[:120]}")
            os.chmod(key, 0o600)
            self.log("HTTPS: eigenes Zertifikat erstellt")
        return cert, key

    def tls_fingerprint(self):
        if self.r.simulate:
            return ""
        try:
            cert, _ = self.tls_files()
        except OSError:
            return ""
        code, out = self.r.run(["openssl", "x509", "-in", cert, "-noout", "-fingerprint", "-sha256"])
        return out.split("=", 1)[-1].strip() if code == 0 else ""

    # ------------------------------------------------------------ backup / restore / reset
    def backup(self):
        data = {"pocketap": 1, "settings": self.s.get(), "vpn": {}}
        d = self._cfgdir()
        for name in (f"{WG_IF}.conf", "wg-dns.json", "pa.ovpn"):
            t = self.r.read(os.path.join(d, name))
            if t:
                data["vpn"][name] = t
        return data

    def restore(self, data):
        if not isinstance(data, dict) or data.get("pocketap") != 1 or not isinstance(data.get("settings"), dict):
            raise ValueError("Keine PocketAP-Sicherung")
        st = dict(data["settings"])
        users = st.pop("users", [])
        if not isinstance(users, list) or not all(isinstance(u, dict) and re.fullmatch(r"[a-z_][a-z0-9_-]{0,23}", str(u.get("name", "")))
                                                   and str(u.get("pw", "")).startswith("pbkdf2$") for u in users):
            raise ValueError("Benutzer in der Sicherung ungültig")
        changed = self.s.update({k: v for k, v in st.items() if k in DEFAULTS})
        self.s.replace_users([{k: u[k] for k in ("name", "pw", "display", "chatOnly") if k in u} for u in users])
        for name, text in (data.get("vpn") or {}).items():
            if name in (f"{WG_IF}.conf", "wg-dns.json", "pa.ovpn") and isinstance(text, str):
                self.r.write(os.path.join(self._cfgdir(), name), text, 0o600)
        self.log(f"Sicherung eingespielt ({len(changed)} Einstellungen) – PocketAP startet neu")
        threading.Thread(target=self._delayed_restart, daemon=True).start()
        return sorted(changed)

    def factory_reset(self):
        """All settings back to the start, new WLAN and share passwords; the admin password and web port stay
        so the GUI stays reachable. VPN files and data usage are deleted."""
        keep = {k: self.s[k] for k in ("adminPassword", "webPort")}
        self.s.reset(keep)
        d = self._cfgdir()
        for name in (f"{WG_IF}.conf", "wg-dns.json", "pa.ovpn", "ovpn-auth"):
            p = os.path.join(d, name)
            self.r.remove(p) if self.r.simulate else (os.remove(p) if os.path.exists(p) else None)
        self.usage = {"day": "", "month": "", "dev": {}, "total": {"day": 0, "month": 0}}
        self._save_usage()
        self.log("Werkseinstellungen – PocketAP startet neu")
        threading.Thread(target=self._delayed_restart, daemon=True).start()
