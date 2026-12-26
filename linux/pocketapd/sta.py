"""Wi-Fi client (role "sta"): a Wi-Fi interface joins an existing network and is the uplink (WAN).
With NetworkManager through nmcli, otherwise with wpa_supplicant and the first DHCP client found."""
import functools
import hashlib
import os
import re
import shutil
import time

from . import netinfo


FREQ_24 = " ".join(str(2407 + 5 * ch) for ch in range(1, 14))   # 2.4 GHz, channels 1-13


@functools.lru_cache(maxsize=64)
def _psk(ssid, psk):
    return hashlib.pbkdf2_hmac("sha1", psk.encode(), ssid.encode(), 4096, 32).hex()


def wpa_conf(ssid, psk, ctrl_dir, nets=None, low=False):
    """wpa_supplicant config. SSID as hex and the PSK pre-computed: no quoting problems.
    [nets]: several WLANs [(ssid, psk)], the first is preferred. [low]: only 2.4 GHz with narrow channels, which
    takes the least power (some sticks break down on the USB power of a laptop otherwise)."""
    nets = nets or [(ssid, psk)]
    lines = [f"ctrl_interface={ctrl_dir}", "update_config=0"]
    if low:
        lines += [f"freq_list={FREQ_24}", "disable_scan_offload=1"]
    for i, (name, key) in enumerate(nets):
        lines += ["network={", f"  ssid={name.encode().hex()}", "  scan_ssid=1", f"  priority={len(nets) - i}"]
        lines += [f"  psk={_psk(name, key)}", "  key_mgmt=WPA-PSK"] if key else ["  key_mgmt=NONE"]
        if low:
            lines += [f"  freq_list={FREQ_24}", f"  scan_freq={FREQ_24}", "  disable_ht40=1", "  disable_vht=1"]
        lines.append("}")
    return "\n".join(lines) + "\n"


def wrong_key(log):
    """wpa_supplicant log: the router refused the password, and no connection worked since. Returns its name (True if
    the log does not say it), or ""."""
    log = log[log.rfind("CTRL-EVENT-CONNECTED") + 1:]
    m = re.findall(r'SSID-TEMP-DISABLED id=\d+ ssid="(.*)" auth_failures=\d+ duration=\d+ reason=WRONG_KEY', log)
    return _unescape(m[-1]) if m else "reason=WRONG_KEY" in log or "4-Way Handshake failed" in log


def _unescape(s):
    """SSID as wpa_cli prints it (\\xc3\\xbc for ü)."""
    b = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]), s.encode())
    return b.replace(b'\\"', b'"').replace(b"\\\\", b"\\").decode("utf-8", "replace")


NETWORKD_DIR = "/run/systemd/network"
DHCP_CLIENTS = (  # (binary, start args, release args); {i} = interface, {p} = pid file
    ("dhcpcd", ["-4", "-L", "-b", "{i}"], ["-k", "{i}"]),
    ("dhclient", ["-4", "-nw", "-pf", "{p}", "{i}"], ["-r", "-pf", "{p}", "{i}"]),
    ("udhcpc", ["-i", "{i}", "-b", "-p", "{p}"], None),
)


class Station:
    def __init__(self, runner, rundir, log):
        self.r, self.rundir, self.log = runner, rundir, log
        self.tries = {}    # iface -> number of connects started (the command line waits for the result of its own)
        self.problem = {}  # iface -> "password": the router refuses it (kept until new data or a connection)
        self.refused = {}  # iface -> name of the WLAN that refused the password
        self.active = {}  # iface -> {"how": "nm"|"wpa", "dhcp": entry or None, "proc": Popen}

    def _one_dhcp(self, iface, client):
        """Exactly one program asks for an address: our DHCP client, or systemd-networkd if there is none."""
        code, out = self.r.run(["systemctl", "is-active", "systemd-networkd"])
        if code != 0 or out.strip() != "active":
            return False
        rule = "[Link]\nUnmanaged=yes\n" if client else \
            "[Link]\nRequiredForOnline=no\n\n[Network]\nDHCP=ipv4\nIPv6AcceptRA=yes\nLinkLocalAddressing=ipv6\n\n[DHCPv4]\nRouteMetric=600\n"
        self.r.write(f"{NETWORKD_DIR}/00-pocketap-{iface}.network", f"[Match]\nName={iface}\n\n{rule}")
        self.r.run(["networkctl", "reload"])
        return True

    def start(self, defs, nm, macs=None, opts=None):
        """defs: [(iface, ssid, psk)]; macs: {iface: MAC to use (cloned or random)}; opts: {iface: {"nets": all known
        WLANs, "low": save power}} – these ports always get their own wpa_supplicant, NetworkManager keeps off."""
        macs, opts, nm_runs = macs or {}, opts or {}, nm
        for iface, ssid, psk in defs:
            if not ssid:
                self.log(f"WLAN-Client {iface}: kein Netzwerkname gesetzt")
                continue
            self.problem.pop(iface, None)
            self.tries[iface] = self.tries.get(iface, 0) + 1
            self.r.run(["iw", "dev", iface, "set", "power_save", "off"])  # faster, no drop-outs
            opt = opts.get(iface) or {}
            nm = nm_runs and not opt
            if nm:
                entry = {"how": "nm"}
                code, st = self.r.run(["nmcli", "-g", "GENERAL.STATE", "device", "show", iface])
                if code == 0 and st.split()[:1] == ["10"]:   # unmanaged: hand it over for as long as it is needed
                    self.r.run(["nmcli", "device", "set", iface, "managed", "yes"])
                    entry["unmanaged"] = True
                    if not self.r.simulate:
                        time.sleep(2)
                con = f"pocketap-{iface}"
                self.r.run(["nmcli", "connection", "delete", con])
                # everything in the profile from the start (one connect, not two); powersave 2 = off, otherwise
                # NetworkManager switches it on again with every connection
                cmd = ["nmcli", "connection", "add", "save", "no", "type", "wifi", "con-name", con, "ifname", iface, "ssid", ssid,
                       "802-11-wireless.powersave", "2"]
                if macs.get(iface):
                    cmd += ["802-11-wireless.cloned-mac-address", macs[iface]]
                if psk:
                    cmd += ["802-11-wireless-security.key-mgmt", "wpa-psk", "802-11-wireless-security.psk", psk]
                code, out = self.r.run(cmd)
                if code == 0:
                    code, out = self.r.run(["nmcli", "--wait", "25", "connection", "up", con])
                self.active[iface] = entry
                # NetworkManager's words for "the 4-way handshake failed": it asks for another password
                if code != 0 and psk and "Secrets were required" in out:
                    self._refused(iface, ssid)
                else:
                    self.log(f"WLAN-Client {iface} → „{ssid}“: " + ("verbunden" if code == 0 else f"Fehler: {out.strip()[-160:]}"))
                continue
            nm_had = False
            if nm_runs:
                code, st = self.r.run(["nmcli", "-g", "GENERAL.STATE", "device", "show", iface])
                nm_had = not (code == 0 and st.split()[:1] == ["10"])
                if nm_had:
                    self.r.run(["nmcli", "device", "set", iface, "managed", "no"])
            client = next((c for c in DHCP_CLIENTS if self.r.simulate or shutil.which(c[0])), None)
            networkd = self._one_dhcp(iface, client)
            conf = f"{self.rundir}/wpa-{iface}.conf"
            self.r.write(conf, wpa_conf(ssid, psk, f"{self.rundir}/wpa", opt.get("nets"), opt.get("low")), 0o600)
            if opt.get("low"):
                self._one_antenna(iface)
            awake = self._keep_awake(iface)
            self.r.run(["ip", "link", "set", iface, "up"], timeout=15)
            if opt.get("low"):
                self._limit(iface)
            seen = len(self.r.read(f"{self.rundir}/wpa-{iface}.log") or "")   # older attempts do not count
            proc = self.r.spawn(["wpa_supplicant", "-i", iface, "-c", conf, "-D", "nl80211,wext"], f"{self.rundir}/wpa-{iface}.log")
            entry = {"how": "wpa", "proc": proc, "dhcp": None, "lost": time.time(), "interval": 5, "ssid": ssid, "log": seen, "index": self._index(iface)}
            pid = f"{self.rundir}/dhcp-{iface}.pid"
            entry.update(awake=awake, networkd=networkd, nm_had=nm_had, low=opt.get("low"), up=False, now="")
            if client:
                b, args, rel = client
                self.r.run([b] + [a.format(i=iface, p=pid) for a in args])
                entry["dhcp"] = (b, rel, pid)
            else:
                self.r.run(["networkctl", "reconfigure", iface])  # systemd-networkd does DHCP itself
            self.active[iface] = entry
            names = [n for n, _ in opt.get("nets") or [(ssid, psk)]]
            self.log(f"WLAN-Client {iface} sucht " + ", ".join(f"„{n}“" for n in names[:5]) + (" …" if len(names) > 5 else ""))

    MONITOR = "pa-mon"
    awake = True

    def _keep_awake(self, iface):
        """rtw88 sticks: the driver switches the chip off whenever the WLAN is idle (searching, connection lost) and has
        to load the firmware again to wake it – the step where they crash ("failed to leave ips state"). The kernel does
        not call a device with a monitor interface idle, so an unused one keeps the chip on (mac80211,
        __ieee80211_recalc_idle). "iw … power_save off" has no influence on this."""
        if not self.awake or not netinfo.driver(iface).startswith(("rtw88", "rtw_")):
            return False
        phy = (self.r.read(f"/sys/class/net/{iface}/phy80211/name") or "").strip()
        if not phy:
            return False
        code, out = self.r.run(["iw", "phy", phy, "interface", "add", self.MONITOR, "type", "monitor", "flags", "none"])
        if code == 0:
            code, out = self.r.run(["ip", "link", "set", self.MONITOR, "up"], timeout=15)
        self.log(f"WLAN-Client {iface}: Chip bleibt wach" if code == 0 else f"WLAN-Client {iface}: Wachhalten nicht möglich ({out.strip()[-80:]})")
        return code == 0

    def _one_antenna(self, iface):
        phy = (self.r.read(f"/sys/class/net/{iface}/phy80211/name") or "").strip()
        if phy:
            self.r.run(["iw", "phy", phy, "set", "antenna", "1", "1"])   # only works while the port is off; not every chip can

    def _limit(self, iface):
        self.r.run(["iw", "dev", iface, "set", "txpower", "limit", "1000"])   # 10 dBm

    def _index(self, iface):
        """Kernel number of the interface: a stick that logged in again after a crash gets a new one."""
        return (self.r.read(f"/sys/class/net/{iface}/ifindex") or "").strip()

    def _refused(self, iface, ssid):
        if self.problem.get(iface) != "password":
            self.problem[iface] = "password"
            self.refused[iface] = ssid
            self.log(f"WLAN-Client {iface}: „{ssid}“ lehnt das Passwort ab")

    def _cli(self, iface, *cmd):
        return self.r.run(["wpa_cli", "-p", f"{self.rundir}/wpa", "-i", iface, *cmd], timeout=5)

    def dns(self, iface):
        """DNS servers our DHCP client got on this port."""
        e = self.active.get(iface) or {}
        if (e.get("dhcp") or ("",))[0] == "dhcpcd":
            code, out = self.r.run(["dhcpcd", "-4", "-U", iface], timeout=5)
            m = re.search(r"^(?:new_)?domain_name_servers='?([^'\n]*)", out, re.M) if code == 0 else None
            return re.findall(r"\d+\.\d+\.\d+\.\d+", m.group(1)) if m else []
        return []

    SCAN_STEPS = ((60, 5), (300, 30), (float("inf"), 120))  # s without connection -> s between two searches

    def watch(self, now=None):
        """Every few seconds. Without connection the searches get rarer: each one wakes the chip from its idle
        state, which is exactly where some sticks crash. Returns the ports that need a new start (stick was gone)."""
        now = time.time() if now is None else now
        again = []
        for iface, e in self.active.items():
            if e["how"] != "wpa":
                if iface in self.problem:
                    code, st = self.r.run(["nmcli", "-g", "GENERAL.STATE", "device", "show", iface])
                    if code == 0 and st.split()[:1] == ["100"]:
                        self.problem.pop(iface)
                continue
            idx = self._index(iface)
            if idx and (idx != e["index"] or e["proc"].poll() is not None):
                again.append(iface)
                continue
            if not idx and not self.r.simulate:
                if e["up"]:
                    e["up"], e["lost"] = False, now
                    self.log(f"WLAN-Client {iface}: Stick ist weg")
                continue   # wait until it is back
            code, out = self._cli(iface, "status")
            if code != 0:
                continue
            if "wpa_state=COMPLETED" in out:
                if not e["up"]:
                    e["up"] = True
                    e["now"] = _unescape(next((l[5:] for l in out.splitlines() if l.startswith("ssid=")), e["ssid"]))
                    self.log(f"WLAN-Client {iface}: verbunden mit „{e['now']}“")
                    if e["low"]:
                        self._limit(iface)   # the country rules of the access point may have reset it
                e["lost"] = None
                self.problem.pop(iface, None)
            else:
                if e["up"]:
                    e["up"] = False
                    self.log(f"WLAN-Client {iface}: Verbindung verloren, sucht weiter")
                if e["lost"] is None:
                    e["lost"] = now
                bad = wrong_key((self.r.read(f"{self.rundir}/wpa-{iface}.log") or "")[e["log"]:])
                if bad:
                    self._refused(iface, bad if isinstance(bad, str) else e["ssid"])
            want = 5 if e["lost"] is None else next(s for t, s in self.SCAN_STEPS if now - e["lost"] < t)
            if want != e["interval"]:
                e["interval"] = want
                self._cli(iface, "scan_interval", str(want))
        return again

    def stop(self, only=None):
        """[only]: just these interfaces (roles switched while running), else all."""
        gone = {i: e for i, e in self.active.items() if only is None or i in only}
        for iface, e in gone.items():
            if e["how"] == "nm":
                self.r.run(["nmcli", "connection", "delete", f"pocketap-{iface}"])
                if e.get("unmanaged"):
                    self.r.run(["nmcli", "device", "set", iface, "managed", "no"])
                continue
            if e.get("dhcp"):
                b, rel, pid = e["dhcp"]
                if rel:
                    self.r.run([b] + [a.format(i=iface, p=pid) for a in rel])
                elif not self.r.simulate:
                    try:
                        with open(pid) as f:
                            os.kill(int(f.read().strip()), 15)
                    except (OSError, ValueError):
                        pass
            p = e.get("proc")
            if p:
                p.terminate()
                try:
                    p.wait(5)
                except Exception:
                    p.kill()
            self.r.run(["ip", "addr", "flush", "dev", iface])
            if e.get("awake"):
                self.r.run(["iw", "dev", self.MONITOR, "del"])
            if e.get("networkd"):
                self.r.remove(f"{NETWORKD_DIR}/00-pocketap-{iface}.network")
                self.r.run(["networkctl", "reload"])
            if e.get("nm_had"):
                self.r.run(["nmcli", "device", "set", iface, "managed", "yes"])
        if gone:
            self.log("WLAN-Client getrennt")
        self.active = {i: e for i, e in self.active.items() if i not in gone}
