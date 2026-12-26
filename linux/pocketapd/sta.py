"""Wi-Fi client (role "sta"): a Wi-Fi interface joins an existing network and is the uplink (WAN).
With NetworkManager through nmcli, otherwise with wpa_supplicant and the first DHCP client found."""
import hashlib
import os
import shutil
import time


def wpa_conf(ssid, psk, ctrl_dir):
    """wpa_supplicant config. SSID as hex and the PSK pre-computed: no quoting problems."""
    lines = [f"ctrl_interface={ctrl_dir}", "update_config=0", "network={", f"  ssid={ssid.encode().hex()}", "  scan_ssid=1"]
    if psk:
        key = hashlib.pbkdf2_hmac("sha1", psk.encode(), ssid.encode(), 4096, 32).hex()
        lines += [f"  psk={key}", "  key_mgmt=WPA-PSK"]
    else:
        lines.append("  key_mgmt=NONE")
    return "\n".join(lines + ["}"]) + "\n"


def wrong_key(log):
    """wpa_supplicant log: the router refused the password, and no connection worked since."""
    log = log[log.rfind("CTRL-EVENT-CONNECTED") + 1:]
    return "reason=WRONG_KEY" in log or "4-Way Handshake failed" in log


DHCP_CLIENTS = (  # (binary, start args, release args); {i} = interface, {p} = pid file
    ("dhcpcd", ["-4", "-b", "{i}"], ["-k", "{i}"]),
    ("dhclient", ["-4", "-nw", "-pf", "{p}", "{i}"], ["-r", "-pf", "{p}", "{i}"]),
    ("udhcpc", ["-i", "{i}", "-b", "-p", "{p}"], None),
)


class Station:
    def __init__(self, runner, rundir, log):
        self.r, self.rundir, self.log = runner, rundir, log
        self.tries = {}    # iface -> number of connects started (the command line waits for the result of its own)
        self.problem = {}  # iface -> "password": the router refuses it (kept until new data or a connection)
        self.active = {}  # iface -> {"how": "nm"|"wpa", "dhcp": entry or None, "proc": Popen}

    def start(self, defs, nm, macs=None):
        """defs: [(iface, ssid, psk)]; macs: {iface: MAC to use (cloned or random)}."""
        macs = macs or {}
        for iface, ssid, psk in defs:
            if not ssid:
                self.log(f"WLAN-Client {iface}: kein Netzwerkname gesetzt")
                continue
            self.problem.pop(iface, None)
            self.tries[iface] = self.tries.get(iface, 0) + 1
            self.r.run(["iw", "dev", iface, "set", "power_save", "off"])  # faster, no drop-outs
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
            conf = f"{self.rundir}/wpa-{iface}.conf"
            self.r.write(conf, wpa_conf(ssid, psk, f"{self.rundir}/wpa"), 0o600)
            self.r.run(["ip", "link", "set", iface, "up"])
            seen = len(self.r.read(f"{self.rundir}/wpa-{iface}.log") or "")   # older attempts do not count
            proc = self.r.spawn(["wpa_supplicant", "-i", iface, "-c", conf, "-D", "nl80211,wext"], f"{self.rundir}/wpa-{iface}.log")
            entry = {"how": "wpa", "proc": proc, "dhcp": None, "lost": time.time(), "interval": 5, "ssid": ssid, "log": seen, "index": self._index(iface)}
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

    def _index(self, iface):
        """Kernel number of the interface: a stick that logged in again after a crash gets a new one."""
        return (self.r.read(f"/sys/class/net/{iface}/ifindex") or "").strip()

    def _refused(self, iface, ssid):
        if self.problem.get(iface) != "password":
            self.problem[iface] = "password"
            self.log(f"WLAN-Client {iface}: „{ssid}“ lehnt das Passwort ab")

    def _cli(self, iface, *cmd):
        return self.r.run(["wpa_cli", "-p", f"{self.rundir}/wpa", "-i", iface, *cmd], timeout=5)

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
                continue   # stick is gone: wait until it is back
            code, out = self._cli(iface, "status")
            if code != 0:
                continue
            if "wpa_state=COMPLETED" in out:
                e["lost"] = None
                self.problem.pop(iface, None)
            else:
                if e["lost"] is None:
                    e["lost"] = now
                if wrong_key((self.r.read(f"{self.rundir}/wpa-{iface}.log") or "")[e["log"]:]):
                    self._refused(iface, e["ssid"])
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
        if gone:
            self.log("WLAN-Client getrennt")
        self.active = {i: e for i, e in self.active.items() if i not in gone}
