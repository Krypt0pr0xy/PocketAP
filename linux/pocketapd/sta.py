"""Wi-Fi client (role "sta"): a Wi-Fi interface joins an existing network and is the uplink (WAN).
With NetworkManager through nmcli, otherwise with wpa_supplicant and the first DHCP client found."""
import hashlib
import os
import shutil


def wpa_conf(ssid, psk, ctrl_dir):
    """wpa_supplicant config. SSID as hex and the PSK pre-computed: no quoting problems."""
    lines = [f"ctrl_interface={ctrl_dir}", "update_config=0", "network={", f"  ssid={ssid.encode().hex()}", "  scan_ssid=1"]
    if psk:
        key = hashlib.pbkdf2_hmac("sha1", psk.encode(), ssid.encode(), 4096, 32).hex()
        lines += [f"  psk={key}", "  key_mgmt=WPA-PSK"]
    else:
        lines.append("  key_mgmt=NONE")
    return "\n".join(lines + ["}"]) + "\n"


DHCP_CLIENTS = (  # (binary, start args, release args); {i} = interface, {p} = pid file
    ("dhcpcd", ["-4", "-b", "{i}"], ["-k", "{i}"]),
    ("dhclient", ["-4", "-nw", "-pf", "{p}", "{i}"], ["-r", "-pf", "{p}", "{i}"]),
    ("udhcpc", ["-i", "{i}", "-b", "-p", "{p}"], None),
)


class Station:
    def __init__(self, runner, rundir, log):
        self.r, self.rundir, self.log = runner, rundir, log
        self.active = {}  # iface -> {"how": "nm"|"wpa", "dhcp": entry or None, "proc": Popen}

    def start(self, defs, nm, macs=None):
        """defs: [(iface, ssid, psk)]; macs: {iface: MAC to use (cloned or random)}."""
        macs = macs or {}
        for iface, ssid, psk in defs:
            if not ssid:
                self.log(f"WLAN-Client {iface}: kein Netzwerkname gesetzt")
                continue
            self.r.run(["iw", "dev", iface, "set", "power_save", "off"])  # faster, no drop-outs
            if nm:
                cmd = ["nmcli", "--wait", "25", "device", "wifi", "connect", ssid, "ifname", iface, "name", f"pocketap-{iface}"]
                if psk:
                    cmd[7:7] = ["password", psk]
                code, out = self.r.run(cmd)
                if macs.get(iface):
                    # NetworkManager sets its own MAC per connection: clone it there and reconnect
                    self.r.run(["nmcli", "connection", "modify", f"pocketap-{iface}", "802-11-wireless.cloned-mac-address", macs[iface]])
                    code, out = self.r.run(["nmcli", "--wait", "25", "connection", "up", f"pocketap-{iface}"])
                self.active[iface] = {"how": "nm"}
                self.log(f"WLAN-Client {iface} → „{ssid}“: " + ("verbunden" if code == 0 else f"Fehler: {out.strip()[-160:]}"))
                continue
            conf = f"{self.rundir}/wpa-{iface}.conf"
            self.r.write(conf, wpa_conf(ssid, psk, f"{self.rundir}/wpa"), 0o600)
            self.r.run(["ip", "link", "set", iface, "up"])
            proc = self.r.spawn(["wpa_supplicant", "-i", iface, "-c", conf, "-D", "nl80211,wext"], f"{self.rundir}/wpa-{iface}.log")
            entry = {"how": "wpa", "proc": proc, "dhcp": None}
            pid = f"{self.rundir}/dhcp-{iface}.pid"
            for b, args, rel in DHCP_CLIENTS:
                if self.r.simulate or shutil.which(b):
                    self.r.run([b] + [a.format(i=iface, p=pid) for a in args])
                    entry["dhcp"] = (b, rel, pid)
                    break
            else:
                self.r.run(["networkctl", "reconfigure", iface])  # systemd-networkd does DHCP itself
            self.active[iface] = entry
            self.log(f"WLAN-Client {iface} verbindet mit „{ssid}“")

    def stop(self, only=None):
        """[only]: just these interfaces (roles switched while running), else all."""
        gone = {i: e for i, e in self.active.items() if only is None or i in only}
        for iface, e in gone.items():
            if e["how"] == "nm":
                self.r.run(["nmcli", "connection", "delete", f"pocketap-{iface}"])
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
        if gone:
            self.log("WLAN-Client getrennt")
        self.active = {i: e for i, e in self.active.items() if i not in gone}
