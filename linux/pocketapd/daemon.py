"""PocketAP daemon: owns AP, Samba, rtl_tcp and Reticulum, serves the web GUI."""
import argparse
import collections
import hashlib
import ipaddress
import json
import os
import shutil
import signal
import sys
import threading
import time
import urllib.request

from . import VERSION, ap, debsign, discover, extras, netcheck, netinfo, phone, rtl, scan, setup, smb, sta, tether, travel, web, wifiowner
from .mesh import Mesh
from .runner import Runner, SimRunner
from .settings import RNS_KEYS, Settings

UPDATE_URL = "https://raw.githubusercontent.com/Krypt0pr0xy/PocketAP/apk/linux-version.json"
AP_KEYS = {"mode", "lowPower", "stickAwake", "apEnabled", "wifiIface", "ssid", "passphrase", "band5GHz", "country", "apIp", "apPrefix", "ipv6", "nat",
           "serveUsb", "serveEthernet", "ifaceRoles", "rescueAp", "apSecurity", "apHidden", "apIsolate", "txPower",
           "guestEnabled", "guestSsid", "guestPassphrase", "guestIp", "vpnEnabled", "vpnType", "vpnKill", "vpnUser", "vpnPass",
           "dnsMode", "dnsServers", "dnsProvider", "dnsForce", "torEnabled", "upnpEnabled", "qosEnabled", "qosDown", "qosUp"}
# of these, a change while running only touches the port or WLAN concerned (Daemon.switch), no restart
SWITCH_KEYS = {"mode", "lowPower", "stickAwake", "apEnabled", "wifiIface", "ssid", "passphrase", "band5GHz", "country", "serveUsb", "serveEthernet", "ifaceRoles",
               "rescueAp", "apSecurity", "apHidden", "apIsolate", "txPower", "guestEnabled", "guestSsid", "guestPassphrase", "guestIp"}
RULE_KEYS = {"deviceRules", "portForwards", "usagePerDevice", "uplinkShield"}
SMB_KEYS = {"smbEnabled", "smbUser", "smbPassword", "smbGuest", "shareName", "readOnly", "shareDir"}
RTL_KEYS = {"rtlEnabled", "rtlPort"}
BLOCK_KEYS = {"blocking", "useDefaultBlocklist", "customBlocklist"}


class Daemon(travel.TravelMixin, extras.ExtrasMixin, netcheck.NetCheckMixin, tether.TetherMixin, phone.PhoneMixin):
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
        self.sta = sta.Station(runner, rundir, self.log)
        self.owner = wifiowner.WifiOwner(runner, self.log, rundir)
        self.found = {}  # ip -> host from the last device discovery (ARP, mDNS, NetBIOS, UPnP, ports)
        self.disc = {"progress": -1, "time": 0, "nets": []}
        self.traffic = {}
        self.restart = restart or self._reexec
        self.restart_pending = False
        self.update = {"state": "idle"}
        self._stop = threading.Event()
        self.travel_init()
        self.extras_init()
        self.netcheck_init()
        self.tether_init()
        self.phone_init()

    # ------------------------------------------------------------ log
    def log(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        self.logs.append(line)
        print(line, flush=True)

    # ------------------------------------------------------------ services
    def service_ifaces(self, s=None):
        """Interfaces with the PocketAP services (web, SMB, rtl_tcp, Reticulum): AP, LAN ports, role
        "services", and without a role USB/Ethernet as set by serveUsb/serveEthernet. Never WAN or off."""
        s = s or self.effective()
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
            try:
                if not self.tethering():
                    self.pick_site()
                    self.adopt_renamed_wifi()
            except Exception as e:
                self.log(f"Standort: {e}")
            s = self.run_settings()
            self.log("Starte PocketAP …")
            protect = self._protect(s)
            _ap, lans, _wan, _svc, _off = ap.roles_of(s)
            stas = [] if self.stuck else ap.stas_of(s)
            self.own_wifi(s)
            try:
                self.apply_macs(s)
            except Exception as e:
                self.log(f"MAC: {e}")
            if stas:
                self.sta.start(stas, self.ap._nm(), {n: self.mac_for(n, s["ifaceRoles"][n]) for n, *_ in stas}, self.sta_options(s))
            self._stas = self._sta_state(s)
            s = self.check_guest(s)
            try:
                self.start_vpn(s)
                self.start_dns(s)
            except Exception as e:
                self.log(f"VPN/DNS: {e}")
            extra, servers = self.firewall_extra(s), self.dns_servers(s)
            self._blocked, self._acct, self._rules_t = tuple(extra["blocked"]), (), 0.0
            if s["apEnabled"] or lans:
                ok = self.ap.start(s, protect=(protect[0], self.service_ifaces(s)), seed=self._seed(), extra=extra, servers=servers)
                if not ok and s["apEnabled"]:
                    # the own WLAN cannot start: LAN and USB still run, so PocketAP stays reachable
                    err = self.ap.error
                    self.log(f"Eigenes WLAN: {err} – LAN und USB laufen ohne")
                    s2 = dict(s, apEnabled=False, ifaceRoles={n: x for n, x in s["ifaceRoles"].items() if x.get("role") != "ap"})
                    ok = self.ap.start(s2, protect=(protect[0], self.service_ifaces(s2)), seed=self._seed(), extra=extra, servers=servers)
                    self.ap.ap_failed, self.ap.error = ok, f"WLAN-Access-Point: {err}"
                if not ok:
                    self.sta.stop()
                    self.state, self.error = "ERROR", self.ap.error
                    self.log(f"Fehler: {self.ap.error}")
                    return
            self._run_s = s
            ifaces = self.service_ifaces(s)
            if s["smbEnabled"]:
                try:
                    self.smb.start(s, ifaces, self.s.file_users())
                except Exception as e:
                    self.log(f"SMB: {e}")
            if s["rtlEnabled"]:
                self.rtl.start(s)
            for f in (self.start_tor, self.start_upnp, self.start_qos):
                try:
                    f(s, self.ap.nets)
                except Exception as e:
                    self.log(f"{f.__name__}: {e}")
            threading.Thread(target=self._remote_safe, args=(s, list(self.ap.nets)), daemon=True).start()
            self.serve_phones(s)
            self.low_power(s)
            self.state = "RUNNING"
            self._wifi_check = time.time()
            self.error = self.wifi_wait_text() if self.ap.waiting_wifi else self.ap.error if self.ap.ap_failed else None
            if self.rescue:
                self.error = self.rescue_text()
            self._sta_seen = time.time()
            self.log("PocketAP aktiv")

    def own_wifi(self, s):
        """No other program controls the sticks PocketAP uses (iwd, a second wpa_supplicant)."""
        clients = {n for n, ssid, _ in ap.stas_of(s) if ssid}
        own = ap.roles_of(s)[0] or (self.ap._pick_iface(s) if s["apEnabled"] else None)
        try:
            self.owner.take(clients | ({own} if own else set()), clients, self.ap._nm() and not self.tethering(s))
        except Exception as e:
            self.log(f"WLAN-Dienste: {e}")

    @staticmethod
    def _protect(s):
        return ({p for p, on in ((s["rtlPort"], s["rtlEnabled"]), (s["rnsTcpPort"], s["rnsEnabled"] and s["rnsTcpPort"])) if on}, [])

    _stas = {}
    _rep_tried = False   # own WLAN next to the connected client WLAN was tried

    def _sta_state(self, s):
        """{iface: (ssid, psk, MAC)} of the client WLANs."""
        if self.stuck:
            return {}   # hands off the crashed stick
        return {n: (ssid, psk, self.mac_for(n, s["ifaceRoles"][n]), repr((self.sta_options(s).get(n), s["stickAwake"]))) for n, ssid, psk in ap.stas_of(s)}

    def switch(self):
        """New roles or WLAN settings while running: only the ports concerned change. The other networks,
        their devices, SMB transfers and the web GUI go on. If that fails, a normal restart."""
        with self.lock:
            if self.state != "RUNNING":
                self.stop()
                self.start()
                return
            t0 = time.time()
            try:
                if not self.tethering():
                    self.adopt_renamed_wifi()
                ok = self._switch()
            except Exception as e:
                self.log(f"Umschalten: {e}")
                ok = False
            if not ok:
                self.log("Umschalten nicht möglich – Dienste werden neu gestartet")
                self.stop()
                self.start()
                return
            self._wifi_check = time.time()
            self.error = self.rescue_text() if self.rescue else self.wifi_wait_text() if self.ap.waiting_wifi else \
                self.ap.error if self.ap.ap_failed else None
            self.log(f"Umgeschaltet in {time.time() - t0:.1f} s – die übrigen Netze liefen weiter")

    def _switch(self):
        s = self.check_guest(self.run_settings())
        old_nets, old_ups = [repr(n) for n in self.ap.nets], self.uplinks(self._run_s) if getattr(self, "_run_s", None) else None
        new = self._sta_state(s)
        gone = [n for n in self._stas if self._stas[n] != new.get(n)]
        fresh = [n for n in new if self._stas.get(n) != new[n]]
        # own WLAN as second network on a client stick: follows the channel of the client WLAN
        if gone or fresh:
            self._sta_seen, self._rep_tried = time.time(), False
        self.ap.release(s, restart_ap=self.ap.virtual and self.ap.phys in gone + fresh)
        self.own_wifi(s)
        self.sta.stop(only=gone)
        cloned = {n for n, r in s["ifaceRoles"].items() if r.get("role") in ("wan", "sta") and self.mac_for(n, r)}
        self.restore_macs(only=set(self.orig_mac) - cloned)
        self.apply_macs(s)

        def connect():
            if fresh:
                self.sta.start([x for x in ap.stas_of(s) if x[0] in fresh], self.ap._nm(), {n: new[n][2] for n in fresh},
                               self.sta_options(s))
                self._sta_seen = time.time()
            self._stas = new

        def networks():
            extra, servers = self.firewall_extra(s), self.dns_servers(s)
            self._blocked, self._acct, self._rules_t = tuple(extra["blocked"]), (), 0.0
            return self.ap.start(s, protect=(self._protect(s)[0], self.service_ifaces(s)), seed=self._seed(),
                                 extra=extra, servers=servers, switch=True)
        # connecting can take 25 s: the own networks first, unless the own WLAN shares a stick with the client
        shared = s["apEnabled"] and not ap.roles_of(s)[0]
        if shared:
            connect()
        if not networks():
            return False
        if not shared:
            connect()
        self._run_s = s
        ifaces, wan = self.service_ifaces(s), ap.roles_of(s)[2]
        if s["smbEnabled"]:
            have = set(self.smb.ifaces or [])
            if not self.smb.running or set(ifaces) - have or have & set(wan):
                self.smb.stop()
                self.smb.start(s, ifaces, self.s.file_users())
        if [repr(n) for n in self.ap.nets] != old_nets or self.uplinks(s) != old_ups:
            for f in (self.start_tor, self.start_upnp, self.start_qos):
                try:
                    f(s, self.ap.nets)
                except Exception as e:
                    self.log(f"{f.__name__}: {e}")
            threading.Thread(target=self._remote_safe, args=(s, list(self.ap.nets)), daemon=True).start()
        self.serve_phones(s)
        self.low_power(s)
        self._nc_quick = self._net_check = 0.0   # new uplink: check internet and network security now
        return True

    # ------------------------------------------------------------ rescue WLAN
    rescue = None        # Wi-Fi client interface that runs the own WLAN instead (client WLAN not reachable)
    _sta_seen = 0.0      # last time a client WLAN was connected (or the start)
    _rescue_since = 0.0
    RESCUE_AFTER = 180   # s without client WLAN (and no own WLAN) until the rescue WLAN opens
    RESCUE_RETRY = 900   # s in the rescue WLAN until the client WLAN is tried again (only if nobody is connected)

    def run_settings(self):
        """Settings for the start: with the rescue WLAN, the client port runs the own WLAN instead."""
        s = self.s.get()
        if self.tethering(s):
            return self.with_phones(self.tether_settings(s))
        return self.with_phones(self._run_settings(s))

    def _run_settings(self, s):
        if self.sta_pick:
            roles = dict(s["ifaceRoles"])
            for n, (ssid, psk) in self.sta_pick.items():
                if roles.get(n, {}).get("role") == "sta":
                    roles[n] = dict(roles[n], ssid=ssid, psk=psk)
            s = dict(s, ifaceRoles=roles)
        if not self.rescue:
            return s
        roles = {n: x for n, x in s["ifaceRoles"].items() if x.get("role") != "ap"}
        roles[self.rescue] = {"role": "ap"}
        return dict(s, apEnabled=True, ifaceRoles=roles)

    def rescue_text(self):
        st = dict((n, (ssid, psk)) for n, ssid, psk in ap.stas_of(self.s.get()))
        ssid = st.get(self.rescue, ("",))[0]
        why = "Passwort falsch" if self.sta.problem.get(self.rescue) == "password" else "nicht erreichbar"
        return (f"Notfall-WLAN: „{ssid}“: {why} – {self.rescue} öffnet solange das eigene WLAN "
                f"„{self.s['ssid']}“. Neuer Versuch alle {self.RESCUE_RETRY // 60} Minuten, wenn niemand verbunden ist.")

    def sta_connected(self, iface):
        code, out = self.r.run(["iw", "dev", iface, "link"])
        return code == 0 and "Connected to" in out

    def watch_rescue(self, now=None):
        """Plug and play without lock-out: if the client WLAN is not reachable and no own WLAN runs, the
        client port opens the own WLAN for a while. Returns "on" / "retry" when it switched."""
        now = time.time() if now is None else now
        s = self.s.get()
        if self.state != "RUNNING" or self.tethering(s):
            return None
        if self.rescue:
            if not s["rescueAp"] or self.rescue not in [n for n, *_ in ap.stas_of(s)]:
                self.rescue = None
                return None
            if now - self._rescue_since < self.RESCUE_RETRY or self.ap.clients():
                return None
            self.log("Notfall-WLAN: neuer Versuch mit dem fremden WLAN")
            self.rescue = None
            self._restart_async()
            return "retry"
        stas = [n for n, ssid, _ in ap.stas_of(s) if ssid and self.ap.iface_exists(n)]
        if not s["rescueAp"] or not stas or self.ap.iface:
            return None
        if any(self.sta_connected(n) for n in stas):
            self._sta_seen = now
            return None
        if now - self._sta_seen < self.RESCUE_AFTER:
            return None
        self.rescue, self._rescue_since = stas[0], now
        self.log(f"Notfall-WLAN: kein fremdes WLAN seit {self.RESCUE_AFTER // 60} Minuten – {stas[0]} öffnet das eigene WLAN „{s['ssid']}“")
        self._restart_async()
        return "on"

    def _restart_async(self):
        threading.Thread(target=self.switch, daemon=True).start()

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
                self.smb.sync_users(self.s.get(), [u for u in users if not u.get("chatOnly")], changed_pw or {})
            except Exception as e:
                self.log(f"SMB-Benutzer: {e}")

    def stop(self):
        with self.lock:
            if self.state == "STOPPED":
                return
            self.rtl.stop()
            self.smb.stop()
            for name in ("tor", "stubby", "miniupnpd"):
                self._stop_x(name)
            self.stop_qos()
            self.ap.stop()
            self.stop_vpn()
            self.r.run(["nft", "delete", "table", "inet", "pa_upnp"]) if self.s["upnpEnabled"] else None
            self.sta.stop()
            self.stop_phones()
            self.restore_macs()
            self.owner.release()
            self.low.restore()
            self.restore_leds()
            self._save_usage()
            self.state, self.error = "STOPPED", None
            self.log("PocketAP gestoppt – alle Änderungen zurückgesetzt")

    def _seed(self):
        return self.r.read("/etc/machine-id", "pocketap").strip() or "pocketap"

    def apply_settings(self, values):
        changed = self.s.update(values)
        if not changed:
            return changed
        if "ifaceRoles" in changed and "site" not in values and self.s["site"]:
            # roles changed on the Netzwerk page: keep the active location up to date, otherwise
            # the next start (location recognised at the router) would load its old roles again
            sites = [dict(x, roles=self.s["ifaceRoles"]) if x["name"] == self.s["site"] else x for x in self.s["sites"]]
            self.s.update({"sites": sites})
        running = self.state == "RUNNING"
        if changed & {"ifaceRoles", "apEnabled", "rescueAp", "mode"}:
            self.rescue = None   # new roles: try them as they are
            self.sta_pick, self.sta_failed = {}, {}
        if "ifaceRoles" in changed:
            self.remember_wifi(self.s["ifaceRoles"])
        if "timezone" in changed:
            self.apply_timezone(self.s["timezone"])
        if running and changed & RULE_KEYS and not changed & (AP_KEYS | SMB_KEYS | RTL_KEYS):
            self._rules_t, self._blocked = 0.0, None
            self.ap.reload_rules(self.firewall_extra(self.effective(), self.ap.clients() if self.ap.nets else []))
            self.log("Geräte-Regeln und Port-Weiterleitungen übernommen")
        if "buttonGpio" in changed:
            self.start_button()
        if "ledStatus" in changed and not self.s["ledStatus"]:
            self.restore_leds()
        if running and changed & {"tailscaleEnabled", "tailscaleKey", "zerotierNetwork"}:
            threading.Thread(target=self._remote_safe, args=(self.effective(), list(self.ap.nets)), daemon=True).start()
        if changed & {"httpsPort"}:
            self.restart_pending = True
            threading.Thread(target=self._delayed_restart, daemon=True).start()
        heavy = changed & (AP_KEYS | SMB_KEYS | RTL_KEYS)
        if "knownWifis" in changed and self.tethering():
            heavy |= {"mode"}   # the client knows them all
        if running and heavy and heavy <= SWITCH_KEYS:
            self.log("Anschlüsse geändert – wird umgeschaltet")
            self._restart_async()
        elif running and heavy:
            self.log("Einstellungen geändert – Dienste werden neu gestartet")
            threading.Thread(target=lambda: (self.stop(), self.start()), daemon=True).start()
        elif running and changed & BLOCK_KEYS:
            self.ap.update_blocklist(self.s.get())
            self.log("Sperrliste übernommen")
        if changed & (RNS_KEYS | {"chatPort"}):
            self.restart_pending = True
            self.log("Reticulum-Einstellungen geändert – PocketAP startet neu")
            threading.Thread(target=self._delayed_restart, daemon=True).start()
        return changed

    def _remote_safe(self, s, nets):
        try:
            self.apply_remote(s, nets)
        except Exception as e:
            self.log(f"Fernzugriff: {e}")

    def check_guest(self, s):
        """The guest WLAN needs its own network that does not overlap the others."""
        if not s["guestEnabled"]:
            return s
        try:
            g = ipaddress.ip_interface(s["guestIp"]).network
            nets = [ipaddress.ip_network(f"{s['apIp']}/{s['apPrefix']}", strict=False)] + [i.network for _, i in ap.roles_of(s)[1]]
        except ValueError:
            return dict(s, guestEnabled=False)
        if any(g.overlaps(n) for n in nets):
            self.log(f"Gäste-WLAN: Netz {g} überschneidet sich mit einem anderen Netz – Gäste-WLAN aus")
            return dict(s, guestEnabled=False)
        return s

    def _delayed_restart(self):
        time.sleep(1.0)
        self.restart()

    def _reexec(self):
        self.stop()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    # ------------------------------------------------------------ status
    def endpoints(self):
        s = self.effective()
        ifaces = set(self.service_ifaces(s)) if self.state == "RUNNING" else set()
        return [n for n in netinfo.list_interfaces(self.r, self.ap.iface) if n["name"] in ifaces and n["up"]]

    def status(self):
        s = self.s.get()
        clients = self.ap.clients() if self.ap.iface else []
        st = {
            "state": self.state, "error": self.error or (f"Keine Weiterleitung ins Internet: {self.ap.nat_error}" if self.ap.nat_error else None),
            "usbInternet": self.ap.gate, "wifi": self.wifi_state(), "phones": self.phone_state(), "source": self.source or "", "platform": "linux", "mode": s["mode"],
            "upstream": self.upstream(),
            "ap": dict(self.ap.info, clients=[c["name"] or c["ip"] or c["mac"] for c in clients], clientList=clients),
            "endpoints": self.endpoints(),
            "smb": {"running": self.smb.running, "port": self.smb.port, "sessions": self.smb.sessions() if self.smb.running else 0},
            "rtl": self.rtl.state() if s["rtlEnabled"] else {"stick": rtl.find_stick(), "client": None, "bytesPerSec": 0, "note": None},
            "mesh": self.mesh.status() if s["rnsEnabled"] else {"running": False},
            "restartPending": self.restart_pending,
            "net": self.net,
            "time": self.time_status(),
            "uplinkWifi": {n: p[0] for n, p in self.sta_pick.items()},
            "vpn": self.vpn_status() if s["vpnEnabled"] else None,
            "dns": self._dns_mode,
            "tor": self.tor_status(),
            "usage": self.usage["total"],
            "netcheck": {k: self.netcheck.get(k) for k in ("level", "checked", "running", "shield")}
                        | {"stage": (self.netcheck.get("risk") or {}).get("stage", 0)},
        }
        return st

    def upstream(self):
        wan = ap.roles_of(self.effective())[2]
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

    def net_loop(self):
        """Slow checks with network access (own thread, they may take seconds)."""
        while not self._stop.wait(5):
            try:
                self.watch_internet()
                self.watch_uplink()
                self.watch_security()
            except Exception as e:
                self.log(f"Netz-Prüfung: {e}")

    def loop(self):
        while not self._stop.wait(2):
            try:
                self.poll()
                self.watch_wifi()
                self.watch_tether()
                self.watch_phone()
                self.watch_iphone()
                self.watch_source()
                self.watch_gate()
                self.watch_rescue()
                self.auto_update()
                self.rules_tick()
                self._ticks = getattr(self, "_ticks", 0) + 1
                if self._ticks % (2 if self.tethering() else 5) == 0:
                    self.watch_sta()
                if self._ticks % 5 == 0:
                    self.update_leds()
                    self.watch_nat()
                    self.watch_error()
                    self.watch_stuck()
                    if self.state == "RUNNING" and self.lock.acquire(blocking=False):
                        try:
                            self.ap.guard_addresses()
                        finally:
                            self.lock.release()
            except Exception as e:
                self.log(f"poll: {e}")

    _au_check = 0.0   # time of the last automatic check (0 = not yet)
    AU_EVERY = 6 * 3600

    def auto_update(self, now=None):
        """Automatic update: looks every 6 h (first 10 min after the start) and installs a new version in the
        night hour [autoUpdateHour] (local time), so the short restart does not disturb. Returns what it did."""
        s = self.s.get()
        if not s["autoUpdate"] or self.r.simulate and not getattr(self, "_au_test", False):
            return None
        now = time.time() if now is None else now
        if not self._au_check:
            self._au_check = now - self.AU_EVERY + 600
        if self.update.get("state") in ("loading", "installing"):
            return None
        if now - self._au_check >= self.AU_EVERY:
            self._au_check = now
            try:
                self.check_update()
            except Exception as e:
                self.log(f"Automatisches Update: Suche fehlgeschlagen ({getattr(e, 'reason', e)})")
                return "check-failed"
            if self.update.get("state") == "found":
                self.log(f"Automatisches Update: Version {self.update.get('version')} gefunden, Installation um {s['autoUpdateHour']}:00 Uhr")
        if self.update.get("state") == "found" and time.localtime(now).tm_hour == s["autoUpdateHour"]:
            self.log(f"Automatisches Update auf {self.update.get('version')}")
            try:
                self.install_update()
            except Exception as e:
                self.log(f"Automatisches Update fehlgeschlagen: {e}")
                return "install-failed"
            return "installed"
        return None

    _wifi_check = 0

    def watch_wifi(self):
        """USB Wi-Fi sticks come and go (late driver, re-connects): start the AP when the stick appears,
        restart it when hostapd ends because the stick vanished. At most every 15 s."""
        s = self.run_settings()
        wait = max(120 if self.ap.ap_failed else 15, self._retry_wait)
        if self._retry_wait and time.time() - self._wifi_check > self._retry_wait + 600:
            self._retry_wait = wait = 0   # ran well for 10 minutes: start from the beginning
        if self.state == "RUNNING" and s["apEnabled"] and not self.ap.iface and not self.ap.ap_failed and not self._rep_tried \
                and not ap.roles_of(s)[0] and any(self.sta_connected(n) for n in self._stas):
            # the client WLAN is connected now: own WLAN next to it, on the same channel (once per client WLAN)
            self._rep_tried = True
            return self._restart_async()
        if self.state != "RUNNING" or not s["apEnabled"] or time.time() - self._wifi_check < wait:
            return
        if self.stuck:
            self.error = self.STUCK_TEXT
            return
        hp = self.ap.procs.get("hostapd")
        # stick gone (USB reset): hostapd may keep running on the vanished interface
        died = hp is not None and (hp.poll() is not None or bool(self.ap.iface) and not self.ap.iface_exists(self.ap.iface))
        if not (self.ap.waiting_wifi or died or self.ap.ap_failed):
            return
        self._wifi_check = time.time()
        if self.ap.waiting_wifi and not self.ap.wifi_present(s) and not self.adopt_renamed_wifi():
            return
        # a stick that crashes again and again gets longer and longer breaks
        self._retry_wait = min(300, max(15, self._retry_wait * 2))
        self.log("WLAN-Stick erkannt – Access Point startet" if self.ap.waiting_wifi
                 else "Access Point: neuer Versuch" if self.ap.ap_failed else "Access Point ausgefallen (WLAN-Stick getrennt?) – neuer Versuch")
        self._restart_async()

    _retry_wait = 0       # s until the own WLAN may be started again
    _sta_retry = (0.0, 0)  # (time, wait) of the last new start of a client WLAN

    def watch_sta(self, now=None):
        """The client stick was gone (USB reset) and is back: connect again, with growing breaks."""
        now = time.time() if now is None else now
        if self.state != "RUNNING" or not self.sta.active or not self.lock.acquire(blocking=False):
            return None
        was = self.client_port()
        try:
            again = self.sta.watch(now)
            if self.client_port() != was:
                self._net_check = 0.0   # connected or lost: check the internet now
        finally:
            self.lock.release()
        t, wait = self._sta_retry
        if not again or now - t < wait:
            return None
        # a board on USB power loses its stick now and then: back quickly there
        first, most = (5, 60) if self.tethering() else (30, 300)
        self._sta_retry = (now, first if now - t > wait + 600 else min(most, max(first, wait * 2)))
        self.log(f"WLAN-Client {', '.join(again)}: Stick war weg – verbinde neu")
        for i in again:
            self._stas.pop(i, None)
        self.sta.stop(only=again)
        self._restart_async()
        return again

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

    def wifi_networks(self, iface, pause=False):
        """WLANs in range. {"networks"} or {"needPause", "clients"}: only possible when the own WLAN goes off for
        some seconds."""
        with self.lock:   # not while PocketAP starts or stops
            nets, err = self.ap.scan_wifi(iface, pause)
        if nets is None and err == "pause":
            return {"networks": [], "needPause": True, "clients": len(self.ap.clients())}
        if nets is None:
            raise ValueError(f"WLAN-Suche nicht möglich: {err}")
        return {"networks": nets[:40]}

    # ------------------------------------------------------------ setup assistant, locations
    def ports(self):
        """Network ports with hardware facts and their configured role."""
        roles = self.effective()["ifaceRoles"]
        phones = {x["iface"]: x["kind"] for x in self.phones if x["iface"]}
        return [dict(p, phone=phones.get(p["name"], ""), label={"android": "Android-Handy", "iphone": "iPhone"}.get(phones.get(p["name"]), netinfo.KIND_LABEL[p["kind"]]), role=roles.get(p["name"], {}).get("role", "auto"),
                     roleIp=roles.get(p["name"], {}).get("ip", ""), ssid=roles.get(p["name"], {}).get("ssid", ""),
                     psk=roles.get(p["name"], {}).get("psk", ""),
                     staTry=self.sta.tries.get(p["name"], 0),
                     staError=self.sta.problem.get(p["name"], "") if roles.get(p["name"], {}).get("role") == "sta" else "",
                     cloneMac=roles.get(p["name"], {}).get("mac", ""), **netinfo.port_details(p["name"], self.r))
                for p in netinfo.list_ports(self.r)]

    def gateway(self):
        """(ip, mac, iface) of the router of the default route, or Nones."""
        code, out = self.r.run(["ip", "-j", "route", "show", "default"])
        try:
            r = json.loads(out)[0] if code == 0 and out.strip() else {}
        except (ValueError, IndexError):
            r = {}
        ip, dev = r.get("gateway"), r.get("dev")
        mac = None
        if ip:
            code, out = self.r.run(["ip", "-j", "neigh", "show", ip])
            mac = next((m for _d, i, m in discover.parse_neigh(out if code == 0 else "") if i == ip), None)
        return ip, mac, dev

    def suggestion(self, ports=None):
        s = self.s.get()
        ports = ports if ports is not None else self.ports()
        dev = self.gateway()[2]
        own = set(s["ifaceRoles"]) | {self.ap.iface} | set(self.ap.lans)
        if dev in own and s["ifaceRoles"].get(dev, {}).get("role") not in ("wan", "sta"):
            dev = None  # our own network, not an uplink
        ap_net = ipaddress.ip_network(f"{s['apIp']}/{s['apPrefix']}", strict=False)
        # addresses PocketAP put on its ports do not count as "got an address"
        clean = [dict(p, ips=[] if p["name"] in own and s["ifaceRoles"].get(p["name"], {}).get("role") in ("ap", "lan") else p["ips"]) for p in ports]
        return setup.suggest(clean, dev, ap_net)

    def pick_site(self):
        """Before every start: a saved location whose router is on the uplink is loaded; without any
        configuration (first start) the suggestion of the assistant is used."""
        s = self.s.get()
        _ip, mac, _dev = self.gateway()
        hit = next((x for x in s["sites"] if mac and x.get("gatewayMac") == mac), None)
        if hit and hit["name"] != s["site"]:  # same location: the current roles are the newest
            self.s.update({"ifaceRoles": hit["roles"], "site": hit["name"]})
            self.log(f"Standort „{hit['name']}“ erkannt (Router {mac}) – Einstellungen geladen")
        elif not s["ifaceRoles"] and not s["sites"] and not s["setupDone"]:
            roles, why = self.suggestion()
            if roles and self.s.update({"ifaceRoles": roles}):
                self.log("Erster Start: " + "; ".join(f"{n}: {w}" for n, w in why.items()))

    def wifi_wait_text(self):
        """Why the own WLAN does not run yet, in plain words (shown in the status)."""
        want = ap.roles_of(self.s.get())[0]
        t = f"Eigenes WLAN wartet auf den WLAN-Stick {want} – nicht eingesteckt" if want else \
            "Eigenes WLAN wartet auf einen WLAN-Stick – keiner eingesteckt"
        hint = self.ap.wifi_hint()
        return f"{t}. {hint}" if hint else t

    def adopt_renamed_wifi(self):
        """USB Wi-Fi sticks get a new name after a re-connect (wlan0 -> wlan12). If the interface with the
        role "Eigenes WLAN" is missing but another Wi-Fi interface without a role is there, the role moves
        to it (also in the active location). Returns the new name or None."""
        s = self.s.get()
        roles = dict(s.get("ifaceRoles") or {})
        old = ap.roles_of(s)[0]
        present = [i for i in netinfo.wifi_ifaces() if i != ap.VIRTUAL_AP]
        if not old or old in present:
            return None
        free = [i for i in present if roles.get(i, {}).get("role", "auto") == "auto"]
        if not free:
            return None
        new = free[0]
        roles[new] = roles.pop(old)
        vals = {"ifaceRoles": roles}
        if s["site"]:
            vals["sites"] = [dict(x, roles=roles) if x["name"] == s["site"] else x for x in s["sites"]]
        if not self.s.update(vals):
            return None
        self.log(f"WLAN-Stick heißt jetzt {new} (vorher {old}) – eigenes WLAN läuft auf {new}")
        return new

    def save_site(self, name, roles, remember=True):
        s = self.s.get()
        mac = self.gateway()[1] if remember else ""
        sites = [x for x in s["sites"] if x["name"] != name]
        if mac:  # one location per router
            sites = [x for x in sites if x.get("gatewayMac") != mac]
        sites.append({"name": name, "roles": roles, "gatewayMac": mac or ""})
        if not self.s.update({"sites": sites}) and not any(x["name"] == name for x in self.s["sites"]):
            raise ValueError("Standort ungültig")
        return mac

    # ------------------------------------------------------------ devices (network map)
    def networks(self):
        """IPv4 networks of the machine for the map: PocketAP networks (AP, LAN, services) and uplinks."""
        s = self.effective()
        _ap, lans, wan, svc, off = ap.roles_of(s)
        served = set(self.service_ifaces(s)) if self.state == "RUNNING" else set()
        up = set(wan) or ({netinfo.default_uplink(self.r)} - {None})
        out, seen = [], set()
        for n in netinfo.list_interfaces(self.r, self.ap.iface):
            if n["v6"] or n["name"] in seen or n["name"] in off or n["kind"] == "OTHER" and n["name"] not in served | up:
                continue
            seen.add(n["name"])
            if n["name"] == self.ap.iface and self.state == "RUNNING":
                kind, label = "ap", s["ssid"]
            elif n["name"] in up:
                kind, label = ("sta" if any(x[0] == n["name"] for x in ap.stas_of(s)) else "wan"), "Uplink"
            elif n["name"] in {x for x, _ in lans} and self.state == "RUNNING":
                kind, label = "lan", "LAN"
            elif n["name"] in served:
                kind, label = "services", netinfo.KIND_LABEL[n["kind"]]
            else:
                kind, label = "other", netinfo.KIND_LABEL[n["kind"]]
            out.append({"iface": n["name"], "kind": kind, "label": label, "ip": n["ip"], "prefix": n["prefix"],
                        "cidr": str(ipaddress.ip_network(f"{n['ip']}/{n['prefix']}", strict=False)), "up": n["up"]})
        return out

    def devices(self):
        nets = self.networks()
        ipnets = [(n, ipaddress.ip_network(n["cidr"])) for n in nets]

        def net_of(ip):
            try:
                a = ipaddress.ip_address(ip)
            except ValueError:
                return None
            return next((n["iface"] for n, net in ipnets if a in net), None)
        hosts = {}

        def add(key, **kv):
            h = hosts.setdefault(key, {"ip": "", "mac": "", "foundBy": []})
            for k, v in kv.items():
                if k == "foundBy":
                    h["foundBy"] += [x for x in v if x not in h["foundBy"]]
                elif v not in (None, "", []) and not h.get(k):
                    h[k] = v
            return h
        own = {n["ip"] for n in nets}
        for ip, f in self.found.items():
            if net_of(ip) and ip not in own:
                add(ip, **f)
        code, out = self.r.run(["ip", "-j", "-4", "neigh"])
        for dev, ip, mac in discover.parse_neigh(out if code == 0 else ""):
            if net_of(ip) and ip not in own:
                add(ip, ip=ip, mac=mac, iface=net_of(ip), foundBy=["ARP-Tabelle"])
        stations = {}
        if self.ap.iface:
            code, out = self.r.run(["iw", "dev", self.ap.iface, "station", "dump"])
            stations = discover.parse_station_dump(out) if code == 0 else {}
        by_mac = {h["mac"]: k for k, h in hosts.items() if h["mac"]}
        for c in (self.ap.clients() if self.ap.nets else []):
            mac = c["mac"].lower()
            key = c["ip"] or by_mac.get(mac) or mac
            add(key, ip=c["ip"], mac=mac, iface=c["iface"], dhcpName=c["name"], foundBy=["DHCP"] if c["ip"] else ["WLAN"])
        for mac, w in stations.items():
            key = by_mac.get(mac) or next((k for k, h in hosts.items() if h["mac"] == mac), None)
            if key:
                hosts[key]["wifi"] = w
        missing = [h["mac"] for h in hosts.values() if h["mac"] and not h.get("vendor")]
        vend = discover.vendors(missing) if missing else {}
        gw_ip = None
        code, out = self.r.run(["ip", "-j", "route", "show", "default"])
        try:
            r0 = json.loads(out)[0] if code == 0 and out.strip() else {}
            gw_ip = r0.get("gateway")
        except (ValueError, IndexError):
            pass
        traffic = {t["ip"]: t["requests"] for t in self.traffic.values()}
        res = []
        for h in hosts.values():
            if h["mac"] and not h.get("vendor"):
                h["vendor"] = vend.get(h["mac"], "")
            h["randomMac"] = discover.is_random(h["mac"])
            h["gateway"] = bool(gw_ip) and h["ip"] == gw_ip
            h["dns"] = traffic.get(h["ip"], 0)
            res.append(h)
        res.sort(key=lambda h: tuple(int(x) for x in h["ip"].split(".")) if h["ip"] else (999, h["mac"]))
        return {"nets": nets, "hosts": res, "gateway": gw_ip, "progress": self.disc["progress"], "scanned": self.disc["time"],
                "scannedNets": self.disc["nets"], "self": {"name": "PocketAP" if self.r.simulate else os.uname().nodename, "ips": sorted(own)}}

    def _scan_nets(self, nets=None):
        """Networks the admin let PocketAP scan (kept across restarts, used by the automatic search)."""
        path = os.path.join(self.statedir, "scan-nets.json")
        try:
            if nets is None:
                with open(path) as f:
                    return [str(x) for x in json.load(f)][:16]
            with open(path, "w") as f:
                json.dump(nets, f)
        except (OSError, ValueError):
            pass
        return nets or []

    def start_discovery(self, ifaces=None):
        if self.disc["progress"] >= 0:
            return
        # default: the own networks plus those the admin scanned before (e.g. the uplink network at home)
        before = set(self._scan_nets())
        nets = [n for n in self.networks() if n["up"] and (n["iface"] in ifaces if ifaces else n["kind"] in ("ap", "lan", "services") or n["iface"] in before)]
        if not nets:
            raise ValueError("Kein aktives IPv4-Netz zum Scannen")
        self.disc = {"progress": 0, "time": self.disc["time"], "nets": [n["iface"] for n in nets]}
        if ifaces:  # an explicit choice replaces the remembered foreign networks
            self._scan_nets(sorted(n["iface"] for n in nets if n["kind"] not in ("ap", "lan", "services")))

        def run():
            def prog(p):
                self.disc["progress"] = min(99, p)
            try:
                found = discover.scan(nets, prog) if not self.r.simulate else demo_found()
                for n in nets:  # forget devices of the scanned networks that did not answer any more
                    net = ipaddress.ip_network(n["cidr"])
                    self.found = {ip: h for ip, h in self.found.items() if ipaddress.ip_address(ip) not in net}
                self.found.update(found)
                self.log(f"Geräte-Erkennung: {len(found)} Gerät(e) in {', '.join(n['iface'] for n in nets)}")
            except Exception as e:
                self.log(f"Geräte-Erkennung: {e}")
            self.disc = {"progress": -1, "time": int(time.time()), "nets": [n["iface"] for n in nets]}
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
        arch = _is_arch()
        if arch:  # Arch Linux: own package (.pkg.tar.zst) next to the .deb
            j = dict(j, **(j.get("arch") or {}))
            if not (j.get("arch") or {}).get("url"):
                raise ValueError("kein Arch-Paket für dieses Update")
        url = j["url"]
        if not url.startswith("https://"):
            raise ValueError("unsichere URL")
        path = f"{self.rundir}/update.pkg.tar.zst" if arch else f"{self.rundir}/update.deb"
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
        self._run_installer(path, j.get("version"), arch)

    UPLOAD_MAX = 60 * 1024 * 1024

    def _upload_path(self):
        return f"{self.rundir}/update-upload.deb"

    def check_upload(self):
        """A .deb brought by the admin (update without internet): signature, package name, version. ValueError if
        it is not PocketAP's own, unchanged package. The file is deleted then."""
        path = self._upload_path()
        try:
            if _is_arch():
                raise ValueError("Update aus einer Datei geht nur mit .deb-Paketen (Debian, Raspberry Pi OS, Ubuntu)")
            with open(path, "rb") as f:
                debsign.verify(f.read(self.UPLOAD_MAX + 1), self.update_keys)
            code, out = self.r.run(["dpkg-deb", "-f", path, "Package", "Version", "Architecture"])
            kv = dict(l.split(": ", 1) for l in out.splitlines() if ": " in l) if code == 0 else {}
            if kv.get("Package") not in ("pocketap", "pocketap-iphone") or not kv.get("Version"):
                raise ValueError("das ist kein PocketAP-Paket")
            if kv["Package"] == "pocketap-iphone":
                arch = self.r.run(["dpkg", "--print-architecture"])[1].strip()
                if kv.get("Architecture") != arch:
                    raise ValueError(f"das iPhone-Paket ist für {kv.get('Architecture')}, dieses Gerät braucht {arch}")
                return {"kind": "iphone", "version": kv["Version"], "installed": "ja" if self.iphone_tools() else "", "older": False}
        except OSError:
            raise ValueError("keine Datei hochgeladen")
        except ValueError:
            os.remove(path)
            raise
        v = kv["Version"]
        return {"kind": "pocketap", "version": v, "installed": VERSION, "older": _vtuple(v) < _vtuple(VERSION)}

    update_keys = None   # tests: other public keys

    def install_upload(self, older=False):
        info = self.check_upload()   # again: the file that is installed is the one that was checked
        if info["older"] and not older:
            raise ValueError(f"Version {info['version']} ist älter als die installierte {VERSION}")
        if info["kind"] == "iphone":
            self.update = {"state": "installing", "version": info["version"], "kind": "iphone"}
            threading.Thread(target=self._install_iphone, daemon=True).start()
            return info
        # without internet: no optional extra packages, those could not be loaded
        self._run_installer(self._upload_path(), info["version"], extra=["--no-install-recommends"])
        return info

    def _install_iphone(self):
        """The packages inside the (signed) iPhone package, without internet. PocketAP goes on running."""
        d = os.path.join(self.statedir, "iphone-pakete")
        try:
            self.r.run(["rm", "-rf", d])
            os.makedirs(self.statedir, exist_ok=True)
            code, out = self.r.run(["dpkg-deb", "-x", self._upload_path(), d], timeout=120)
            debs = [os.path.join(p, f) for p, _, fs in os.walk(d) for f in sorted(fs) if f.endswith(".deb")]
            if code != 0 or not debs:
                raise ValueError(out.strip()[-200:] or "Paket ist leer")
            self.log(f"iPhone-Unterstützung wird installiert ({len(debs)} Pakete)")
            code, out = self.r.run(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--no-install-recommends", *debs], timeout=900)
            if code != 0:
                raise ValueError(next((l for l in out.splitlines() if l.startswith("E:")), out.strip()[-200:]))
            self.r.run(["udevadm", "control", "--reload"])
            self._pair_next = 0.0
            self.update = {"state": "done", "kind": "iphone", "version": VERSION}
            self.log("iPhone-Unterstützung installiert")
        except (OSError, ValueError) as e:
            self.update = {"state": "failed", "error": f"iPhone-Unterstützung: {e}"}
            self.log(self.update["error"])
        finally:
            self.r.run(["rm", "-rf", d, self._upload_path()])

    def _run_installer(self, path, version, arch=False, extra=()):
        self.log(f"Update {version} wird installiert, PocketAP startet neu")
        self.update = {"state": "installing", "version": version}
        # the package restarts the service: run the installer outside of this process.
        # apt-get also installs new dependencies, dpkg is the fallback.
        if arch:
            cmd = ["pacman", "-U", "--noconfirm", path]
        else:
            cmd = ["apt-get", "install", "-y", "--allow-downgrades", *extra, path] if shutil.which("apt-get") else ["dpkg", "-i", path]
        if shutil.which("systemd-run"):
            self.r.run(["systemd-run", "--unit", f"pocketap-update-{int(time.time())}", "--collect",
                        "--setenv=DEBIAN_FRONTEND=noninteractive"] + cmd)
        else:
            self.r.spawn(cmd, f"{self.rundir}/update.log")

        def still_here():
            # the package restarts PocketAP: if this process still runs after 5 minutes, it was not installed
            if not self._stop.wait(300) and self.update.get("state") == "installing":
                self.update = {"state": "failed", "error": "nicht installiert (Details: journalctl -u 'pocketap-update-*')"}
                self.log(f"Update {version} wurde nicht installiert")
        if not self.r.simulate:
            threading.Thread(target=still_here, daemon=True).start()


def _is_arch():
    """Arch Linux and derivatives (pacman, no apt)."""
    return shutil.which("pacman") is not None and shutil.which("apt-get") is None and shutil.which("dpkg") is None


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

    # first of all the local socket for the command "pocketap": it works even if the web GUI does not start
    try:
        web.serve_control(d, f"{a.run}/control.sock")
    except OSError as e:
        d.log(f"Kommandozeile (pocketap): {e}")

    def web_gui():
        port = a.port or d.s["webPort"]
        try:
            srv_ = web.serve(d, port)
        except OSError as e:
            d.log(f"Web-GUI: Port {port} geht nicht ({e.strerror or e}) – neuer Versuch alle 30 s, Bedienung solange mit „pocketap“")
            return None
        d.log(f"Web-GUI auf Port {srv_.server_port}")
        return srv_

    def web_gui_later():
        while not d._stop.wait(30):
            if web_gui():
                return
    srv = web_gui()
    if srv is None:
        threading.Thread(target=web_gui_later, daemon=True).start()
    main_port = srv.server_port if srv else s["webPort"]
    if s["chatPort"] and s["rnsEnabled"] and s["chatPort"] != main_port:
        try:
            chat = web.serve(d, s["chatPort"], chat=True)
            d.log(f"Chat (Reticulum) auf Port {chat.server_port}")
        except OSError as e:
            d.log(f"Chat-Port {s['chatPort']}: {e}")
    if s["httpsPort"] and s["httpsPort"] not in (main_port, s["chatPort"]) and not d.r.simulate:
        try:
            tls = web.serve(d, s["httpsPort"], tls=d.tls_files(), sessions=srv.sessions if srv else None)
            d.log(f"Web-GUI (HTTPS) auf Port {tls.server_port}")
        except (OSError, ValueError) as e:
            d.log(f"HTTPS-Port {s['httpsPort']}: {e}")
    try:
        d.start_button()
    except Exception as e:
        d.log(f"Knopf: {e}")
    if s["autostart"]:
        threading.Thread(target=d.start, daemon=True).start()
    threading.Thread(target=d.loop, daemon=True).start()
    if not d.r.simulate:
        threading.Thread(target=d.net_loop, daemon=True).start()
    while True:
        time.sleep(3600)


def demo_found():
    """Discovery result of the demo system (GUI tryout, screenshots)."""
    h = lambda ip, mac, iface, **kv: (ip, dict({"ip": ip, "mac": mac, "iface": iface, "foundBy": ["ARP"], "openPorts": []}, **kv))
    return dict([
        h("192.168.49.23", "aa:bb:cc:00:00:01", "wlan0", mdns="Pixel-8.local", randomMac=True),
        h("192.168.49.57", "aa:bb:cc:00:00:02", "wlan0", mdns="MacBook-Air.local", openPorts=[22, 445, 5000, 7000]),
        h("192.168.49.80", "b8:27:eb:12:34:56", "wlan0", vendor="Raspberry Pi Foundation", hostname="octopi", openPorts=[22, 80]),
        h("192.168.49.91", "24:0a:c4:aa:bb:cc", "wlan0", vendor="Espressif", mdns="shelly-plug.local", openPorts=[80]),
        h("192.168.49.104", "00:1b:a9:11:22:33", "wlan0", vendor="Brother Industries", netbios="BRN001BA9", openPorts=[80, 631, 9100]),
        h("10.0.0.1", "dc:39:6f:00:00:01", "eth0", vendor="AVM", upnp={"name": "FRITZ!Box 7590", "model": "AVM FRITZ!Box", "server": ""},
          openPorts=[53, 80, 443]),
        h("10.0.0.12", "00:11:32:aa:bb:cc", "eth0", vendor="Synology", netbios="DISKSTATION", openPorts=[80, 139, 445, 5000, 5001]),
        h("10.0.0.20", "54:bf:64:00:00:20", "eth0", vendor="Dell", netbios="BUERO-PC", openPorts=[139, 445, 3389]),
        h("10.0.0.31", "a4:77:33:00:00:31", "eth0", vendor="Google", upnp={"name": "Wohnzimmer TV", "model": "Google Chromecast", "server": ""},
          openPorts=[8008, 8009]),
    ])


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
        "iw dev wlan0 station dump": (0, "Station aa:bb:cc:00:00:01 (on wlan0)\n\tsignal:  \t-48 dBm\n\tconnected time:\t812 seconds\n"
                                         "\trx bytes:\t18234567\n\ttx bytes:\t90234567\n\ttx bitrate:\t433.3 MBit/s\n"
                                         "Station aa:bb:cc:00:00:02 (on wlan0)\n\tsignal:  \t-63 dBm\n\tconnected time:\t95 seconds\n"),
        "ip -j route show default": (0, json.dumps([{"dst": "default", "gateway": "10.0.0.1", "dev": "eth0"}])),
        "ip -j neigh show 10.0.0.1": (0, json.dumps([{"dst": "10.0.0.1", "dev": "eth0", "lladdr": "dc:39:6f:00:00:01", "state": ["REACHABLE"]}])),
    }


if __name__ == "__main__":
    sys.exit(main())
