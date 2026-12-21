"""PocketAP daemon: owns AP, Samba, rtl_tcp and Reticulum, serves the web GUI."""
import argparse
import collections
import hashlib
import json
import os
import shutil
import signal
import sys
import threading
import time
import urllib.request

from . import VERSION, ap, netinfo, rtl, scan, smb, web
from .mesh import Mesh
from .runner import Runner, SimRunner
from .settings import RNS_KEYS, Settings

UPDATE_URL = "https://raw.githubusercontent.com/Krypt0pr0xy/PocketAP/apk/linux-version.json"
AP_KEYS = {"apEnabled", "wifiIface", "ssid", "passphrase", "band5GHz", "country", "apIp", "apPrefix", "ipv6", "nat",
           "serveUsb", "serveEthernet", "ifaceRoles"}
SMB_KEYS = {"smbEnabled", "smbUser", "smbPassword", "smbGuest", "shareName", "readOnly", "shareDir"}
RTL_KEYS = {"rtlEnabled", "rtlPort"}
BLOCK_KEYS = {"blocking", "useDefaultBlocklist", "customBlocklist"}


class Daemon:
    def __init__(self, settings, runner, rundir, statedir, webui, restart=None):
        self.s = settings
        self.r = runner
        self.rundir, self.statedir, self.webui = rundir, statedir, webui
        self.logs = collections.deque(maxlen=400)
        self.conns = collections.deque(maxlen=400)
        self.lock = threading.RLock()
        self.state = "STOPPED"
        self.error = None
        self.ap = ap.AccessPoint(runner, rundir, self.log)
        self.smb = smb.Samba(runner, rundir, statedir, self.log)
        self.rtl = rtl.RtlTcp(runner, rundir, self.log)
        self.mesh = Mesh(statedir, self.log)
        self.scan_state = {"progress": -1, "hosts": []}
        self.traffic = {}
        self.restart = restart or self._reexec
        self.restart_pending = False
        self.update = {"state": "idle"}
        self._stop = threading.Event()

    # ------------------------------------------------------------ log
    def log(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        self.logs.append(line)
        print(line, flush=True)

    # ------------------------------------------------------------ services
    def service_ifaces(self, s=None):
        """Interfaces with the PocketAP services (web, SMB, rtl_tcp, Reticulum): AP, LAN ports, role
        "services", and without a role USB/Ethernet as set by serveUsb/serveEthernet. Never WAN or off."""
        s = s or self.s.get()
        ap_role, lans, wan, svc, off = ap.roles_of(s)
        roles = s.get("ifaceRoles") or {}
        out = set(n for n, _ in lans) | set(svc)
        if self.ap.iface:
            out.add(self.ap.iface)
        for n in netinfo.list_interfaces(self.r, self.ap.iface):
            if n["name"] in roles:
                continue
            if n["kind"] == "USB" and s["serveUsb"] or n["kind"] == "ETHERNET" and s["serveEthernet"]:
                out.add(n["name"])
        return sorted(out - set(wan) - set(off))

    def start(self):
        with self.lock:
            if self.state in ("RUNNING", "STARTING"):
                return
            self.state, self.error = "STARTING", None
            s = self.s.get()
            self.log("Starte PocketAP …")
            protect = ({p for p, on in ((s["rtlPort"], s["rtlEnabled"]), (s["rnsTcpPort"], s["rnsEnabled"] and s["rnsTcpPort"])) if on}, [])
            _ap, lans, _wan, _svc, _off = ap.roles_of(s)
            if s["apEnabled"] or lans:
                ok = self.ap.start(s, protect=(protect[0], self.service_ifaces(s)), seed=self._seed())
                if not ok:
                    self.state, self.error = "ERROR", self.ap.error
                    self.log(f"Fehler: {self.ap.error}")
                    return
            ifaces = self.service_ifaces(s)
            if s["smbEnabled"]:
                try:
                    self.smb.start(s, ifaces, self.s.users())
                except Exception as e:
                    self.log(f"SMB: {e}")
            if s["rtlEnabled"]:
                self.rtl.start(s)
            self.state = "RUNNING"
            self.error = "Warte auf WLAN-Schnittstelle (USB-Stick)" if self.ap.waiting_wifi else None
            self.log("PocketAP aktiv")

    # ------------------------------------------------------------ users
    def sync_users(self, changed_pw=None):
        """After a user change: LXMF accounts and (if running) Samba accounts."""
        users = self.s.users()
        try:
            self.mesh.set_accounts({u["name"]: u.get("display") or u["name"] for u in users})
        except Exception as e:
            self.log(f"LXMF-Konten: {e}")
        if self.smb.running:
            try:
                self.smb.sync_users(self.s.get(), users, changed_pw or {})
            except Exception as e:
                self.log(f"SMB-Benutzer: {e}")

    def stop(self):
        with self.lock:
            if self.state == "STOPPED":
                return
            self.rtl.stop()
            self.smb.stop()
            self.ap.stop()
            self.state, self.error = "STOPPED", None
            self.log("PocketAP gestoppt – alle Änderungen zurückgesetzt")

    def _seed(self):
        return self.r.read("/etc/machine-id", "pocketap").strip() or "pocketap"

    def apply_settings(self, values):
        changed = self.s.update(values)
        if not changed:
            return changed
        running = self.state == "RUNNING"
        if running and changed & (AP_KEYS | SMB_KEYS | RTL_KEYS):
            self.log("Einstellungen geändert – Dienste werden neu gestartet")
            threading.Thread(target=lambda: (self.stop(), self.start()), daemon=True).start()
        elif running and changed & BLOCK_KEYS:
            self.ap.update_blocklist(self.s.get())
            self.log("Sperrliste übernommen")
        if changed & RNS_KEYS:
            self.restart_pending = True
            self.log("Reticulum-Einstellungen geändert – PocketAP startet neu")
            threading.Thread(target=self._delayed_restart, daemon=True).start()
        return changed

    def _delayed_restart(self):
        time.sleep(1.0)
        self.restart()

    def _reexec(self):
        self.stop()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    # ------------------------------------------------------------ status
    def endpoints(self):
        s = self.s.get()
        ifaces = set(self.service_ifaces(s)) if self.state == "RUNNING" else set()
        return [n for n in netinfo.list_interfaces(self.r, self.ap.iface) if n["name"] in ifaces and n["up"]]

    def status(self):
        s = self.s.get()
        clients = self.ap.clients() if self.ap.iface else []
        st = {
            "state": self.state, "error": self.error, "platform": "linux",
            "upstream": self.upstream(),
            "ap": dict(self.ap.info, clients=[c["name"] or c["ip"] or c["mac"] for c in clients], clientList=clients),
            "endpoints": self.endpoints(),
            "smb": {"running": self.smb.running, "port": self.smb.port, "sessions": self.smb.sessions() if self.smb.running else 0},
            "rtl": self.rtl.state() if s["rtlEnabled"] else {"stick": rtl.find_stick(), "client": None, "bytesPerSec": 0, "note": None},
            "mesh": self.mesh.status() if s["rnsEnabled"] else {"running": False},
            "restartPending": self.restart_pending,
        }
        return st

    def upstream(self):
        wan = ap.roles_of(self.s.get())[2]
        if wan:
            return ", ".join(f"{netinfo.KIND_LABEL.get(netinfo.classify(w), w)} ({w})" for w in wan)
        dev = netinfo.default_uplink(self.r)
        if not dev:
            return "offline"
        return f"{netinfo.KIND_LABEL.get(netinfo.classify(dev), dev)} ({dev})"

    def poll(self):
        """Every 2 s: DNS log -> connection log and traffic per client."""
        for e in self.ap.dns_events():
            self.conns.append(e)
            t = self.traffic.setdefault(e["client"], {"ip": e["client"], "requests": 0, "blocked": 0, "hosts": collections.Counter()})
            t["requests"] += 1
            t["blocked"] += 1 if e["blocked"] else 0
            t["hosts"][e["host"]] += 1

    def loop(self):
        while not self._stop.wait(2):
            try:
                self.poll()
                self.watch_wifi()
            except Exception as e:
                self.log(f"poll: {e}")

    _wifi_check = 0

    def watch_wifi(self):
        """USB Wi-Fi sticks come and go (late driver, re-connects): start the AP when the stick appears,
        restart it when hostapd ends because the stick vanished. At most every 15 s."""
        s = self.s.get()
        if self.state != "RUNNING" or not s["apEnabled"] or time.time() - self._wifi_check < 15:
            return
        hp = self.ap.procs.get("hostapd")
        died = hp is not None and hp.poll() is not None
        if not (self.ap.waiting_wifi or died):
            return
        self._wifi_check = time.time()
        if self.ap.waiting_wifi and not self.ap.wifi_present(s):
            return
        self.log("WLAN-Stick erkannt – Access Point startet" if self.ap.waiting_wifi
                 else "Access Point ausgefallen (WLAN-Stick getrennt?) – Neustart")
        threading.Thread(target=lambda: (self.stop(), self.start()), daemon=True).start()

    def traffic_list(self):
        return [{"ip": t["ip"], "requests": t["requests"], "blocked": t["blocked"],
                 "top": [{"host": h, "count": c} for h, c in t["hosts"].most_common(5)]}
                for t in sorted(self.traffic.values(), key=lambda t: -t["requests"])]

    # ------------------------------------------------------------ scan
    def start_scan(self, target_ip=None):
        if self.scan_state["progress"] >= 0:
            return
        eps = [e for e in self.endpoints() if not e["v6"]]
        ep = next((e for e in eps if e["ip"] == target_ip), eps[0] if eps else None)
        if not ep:
            raise ValueError("Keine IPv4-Schnittstelle aktiv")
        self.scan_state = {"progress": 0, "hosts": [], "target": ep["ip"]}

        def run():
            def prog(p):
                self.scan_state["progress"] = p
            hosts = scan.scan(ep["ip"], ep["prefix"], prog)
            self.scan_state = {"progress": -1, "hosts": hosts, "target": ep["ip"]}
            self.log(f"Netzwerkscan: {len(hosts)} Gerät(e) gefunden")
        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------ update (.deb from the apk branch)
    def check_update(self):
        with urllib.request.urlopen(UPDATE_URL + f"?t={int(time.time())}", timeout=10) as r:
            j = json.load(r)
        newer = _vtuple(j.get("version", "0")) > _vtuple(VERSION) or (
            j.get("version") == VERSION and int(j.get("buildId", 0)) > _build_id())
        self.update = {"state": "found" if newer else "current", "version": j.get("version"), "info": j}
        return self.update

    def install_update(self):
        j = self.update.get("info") or self.check_update().get("info")
        url = j["url"]
        if not url.startswith("https://"):
            raise ValueError("unsichere URL")
        path = f"{self.rundir}/update.deb"
        self.update = {"state": "loading", "version": j.get("version")}
        h = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
            while True:
                b = r.read(65536)
                if not b:
                    break
                h.update(b)
                f.write(b)
        if h.hexdigest() != j.get("sha256"):
            os.remove(path)
            self.update = {"state": "failed", "error": "SHA-256 stimmt nicht"}
            raise ValueError("SHA-256 stimmt nicht")
        self.log(f"Update {j.get('version')} wird installiert, PocketAP startet neu")
        self.update = {"state": "installing", "version": j.get("version")}
        # the package restarts the service: run the installer outside of this process.
        # apt-get also installs new dependencies, dpkg is the fallback.
        cmd = ["apt-get", "install", "-y", "--allow-downgrades", path] if shutil.which("apt-get") else ["dpkg", "-i", path]
        if shutil.which("systemd-run"):
            self.r.run(["systemd-run", "--unit", f"pocketap-update-{int(time.time())}", "--collect",
                        "--setenv=DEBIAN_FRONTEND=noninteractive"] + cmd)
        else:
            self.r.spawn(cmd, f"{self.rundir}/update.log")


def _vtuple(v):
    return tuple(int(x) if x.isdigit() else 0 for x in str(v).split("."))


def _build_id():
    try:
        with open(os.path.join(os.path.dirname(__file__), "BUILD_ID")) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def main(argv=None):
    ap_ = argparse.ArgumentParser(prog="pocketapd", description="PocketAP für Linux")
    ap_.add_argument("--config", default="/etc/pocketap/settings.json")
    ap_.add_argument("--state", default="/var/lib/pocketap")
    ap_.add_argument("--run", default="/run/pocketap")
    ap_.add_argument("--webui", default=os.environ.get("POCKETAP_WEBUI", "/usr/share/pocketap/webui"))
    ap_.add_argument("--port", type=int, default=None, help="Port des Web-GUI (Standard aus den Einstellungen)")
    ap_.add_argument("--demo", action="store_true", help="Demo ohne Systemänderungen (Befehle werden nur simuliert)")
    ap_.add_argument("--info", action="store_true", help="Zugangsdaten und Adressen anzeigen")
    a = ap_.parse_args(argv)

    settings = Settings(a.config)
    if a.info:
        s = settings.get()
        print(f"PocketAP {VERSION}\nWLAN: {s['ssid']} / {s['passphrase']}\nWeb-GUI: http://{s['apIp']}:{s['webPort']}  "
              f"(Benutzer admin, Passwort {s['adminPassword']})\nSMB: {s['smbUser']} / {s['smbPassword']}")
        return 0
    if os.geteuid() != 0 and not a.demo:
        print("pocketapd braucht Root (oder --demo)", file=sys.stderr)
        return 1
    runner = SimRunner(demo_answers()) if a.demo else Runner()
    if a.demo:
        runner.files[f"{a.run}/dnsmasq.leases"] = ("0 aa:bb:cc:00:00:01 192.168.49.23 pixel-8 *\n"
                                                   "0 aa:bb:cc:00:00:02 192.168.49.57 macbook-air *\n")
    os.makedirs(a.run, exist_ok=True)
    d = Daemon(settings, runner, a.run, a.state, a.webui)
    d.log(f"PocketAP {VERSION} für Linux" + (" (Demo)" if a.demo else ""))
    s = settings.get()
    # Reticulum first, from the main thread (it installs signal handlers)
    d.mesh.wanted = {u["name"]: u.get("display") or u["name"] for u in settings.users()}
    if s["rnsEnabled"]:
        ap_role = ap.roles_of(s)[0]
        d.mesh.start(s, d.service_ifaces(s) + ([ap.VIRTUAL_AP] if s["apEnabled"] else []) +
                     ([ap_role] if ap_role else [s["wifiIface"]] if s["wifiIface"] != "auto" else netinfo.wifi_ifaces()[:1]))

    def shutdown(*_):
        d._stop.set()
        d.stop()
        os._exit(0)
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    srv = web.serve(d, a.port or s["webPort"])
    d.log(f"Web-GUI auf Port {srv.server_port}")
    if s["autostart"]:
        threading.Thread(target=d.start, daemon=True).start()
    threading.Thread(target=d.loop, daemon=True).start()
    while True:
        time.sleep(3600)


def demo_answers():
    """Answers of the simulated system for --demo (GUI tryout, screenshots)."""
    addr = [
        {"ifname": "eth0", "flags": ["UP"], "operstate": "UP", "addr_info": [
            {"family": "inet", "local": "10.0.0.23", "prefixlen": 24}]},
        {"ifname": "wlan0", "flags": ["UP"], "operstate": "UP", "addr_info": [
            {"family": "inet", "local": "192.168.49.1", "prefixlen": 24},
            {"family": "inet6", "local": "fd5a:1c2b:3d4e:49::1", "prefixlen": 64},
            {"family": "inet6", "local": "fe80::1", "prefixlen": 64}]},
        {"ifname": "usb0", "flags": ["UP"], "operstate": "UP", "addr_info": [
            {"family": "inet", "local": "192.168.7.2", "prefixlen": 30}]},
        {"ifname": "wlan1", "flags": ["BROADCAST"], "operstate": "DOWN", "addr_info": []},
        {"ifname": "eth1", "flags": ["BROADCAST"], "operstate": "DOWN", "addr_info": []},
    ]
    return {
        "ip -j addr": (0, json.dumps(addr)),
        "ip -j route show default": (0, json.dumps([{"dst": "default", "dev": "eth0"}])),
        "iw dev wlan0 station dump": (0, "Station aa:bb:cc:00:00:01 (on wlan0)\nStation aa:bb:cc:00:00:02 (on wlan0)\n"),
    }


if __name__ == "__main__":
    sys.exit(main())
