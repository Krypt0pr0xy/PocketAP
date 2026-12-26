"""DHCP client for the uplink ports: exactly one program asks for an address on a port."""
import os
import re
import shutil
import zlib

NETWORKD_DIR = "/run/systemd/network"
DHCP_CLIENTS = (  # (binary, start args, release args); {i} = interface, {p} = pid file
    ("dhcpcd", ["-4", "-L", "-b", "{i}"], ["-k", "{i}"]),
    ("dhclient", ["-4", "-nw", "-pf", "{p}", "{i}"], ["-r", "-pf", "{p}", "{i}"]),
    ("udhcpc", ["-i", "{i}", "-b", "-p", "{p}"], None),
)


class Dhcp:
    def __init__(self, runner, rundir):
        self.r, self.rundir = runner, rundir

    def start(self, iface):
        """-> entry for stop() and dns(). NetworkManager keeps off, systemd-networkd only does it if there is no client."""
        e = {"client": next((c for c in DHCP_CLIENTS if self.r.simulate or shutil.which(c[0])), None),
             "pid": f"{self.rundir}/dhcp-{iface}.pid", "nm": False, "networkd": False}
        code, out = self.r.run(["nmcli", "-t", "-f", "RUNNING", "general"])
        if code == 0 and "running" in out:
            code, st = self.r.run(["nmcli", "-g", "GENERAL.STATE", "device", "show", iface])
            if not (code == 0 and st.split()[:1] == ["10"]):
                self.r.run(["nmcli", "device", "set", iface, "managed", "no"])
                e["nm"] = True
        code, out = self.r.run(["systemctl", "is-active", "systemd-networkd"])
        if code == 0 and out.strip() == "active":
            # every port its own metric: two default routes with the same one would replace each other
            metric = 600 + zlib.crc32(iface.encode()) % 90
            rule = "[Link]\nUnmanaged=yes\n" if e["client"] else \
                "[Link]\nRequiredForOnline=no\n\n[Network]\nDHCP=ipv4\nIPv6AcceptRA=yes\nLinkLocalAddressing=ipv6\n\n[DHCPv4]\n" + f"RouteMetric={metric}\n"
            self.r.write(f"{NETWORKD_DIR}/00-pocketap-{iface}.network", f"[Match]\nName={iface}\n\n{rule}")
            self.r.run(["networkctl", "reload"])
            e["networkd"] = True
        return e

    def ask(self, iface, e):
        """The port is up: get an address (the client stays and renews it, also after a break)."""
        if e["client"]:
            b, args, _ = e["client"]
            self.r.run([b] + [a.format(i=iface, p=e["pid"]) for a in args])
        else:
            self.r.run(["networkctl", "reconfigure", iface])

    def stop(self, iface, e):
        if e["client"]:
            b, _, rel = e["client"]
            if rel:
                self.r.run([b] + [a.format(i=iface, p=e["pid"]) for a in rel])
            elif not self.r.simulate:
                try:
                    with open(e["pid"]) as f:
                        os.kill(int(f.read().strip()), 15)
                except (OSError, ValueError):
                    pass
        self.r.run(["ip", "addr", "flush", "dev", iface])
        if e["networkd"]:
            self.r.remove(f"{NETWORKD_DIR}/00-pocketap-{iface}.network")
            self.r.run(["networkctl", "reload"])
        if e["nm"]:
            self.r.run(["nmcli", "device", "set", iface, "managed", "yes"])

    def dns(self, iface, e):
        """DNS servers the client got on this port."""
        if (e.get("client") or ("",))[0] == "dhcpcd":
            code, out = self.r.run(["dhcpcd", "-4", "-U", iface], timeout=5)
            m = re.search(r"^(?:new_)?domain_name_servers='?([^'\n]*)", out, re.M) if code == 0 else None
            return re.findall(r"\d+\.\d+\.\d+\.\d+", m.group(1)) if m else []
        return []
