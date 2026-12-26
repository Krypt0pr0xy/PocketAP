"""Operating mode "tether" (WLAN -> USB): the Wi-Fi stick is the client of a known WLAN, the PC on the USB cable
gets the internet. Made for a board that lives from the USB power of a laptop: plug in, done.

The mode lies over the saved port roles (run_settings) and does not change them: back in "normal" everything is as
before. One wpa_supplicant with all known WLANs runs as long as the stick is plugged in and chooses by itself."""
import os
import time

from . import netcheck, netinfo, setup
from .runner import Memo

GOVERNOR = "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"


class LowPower:
    """Saves USB power: slow processor clock, network socket without a cable off. Restored afterwards."""

    def __init__(self, runner, log, rundir="/run/pocketap"):
        self.r, self.log = runner, log
        self.memo = Memo(runner, f"{rundir}/low-power.json")
        old = self.memo.load()
        self.governor = old.get("governor")
        self.eth = [i for i in old.get("eth", []) if isinstance(i, str)]

    def _save(self):
        self.memo.save({"governor": self.governor, "eth": self.eth} if self.governor or self.eth else {})

    def apply(self, on, ethernet):
        """[ethernet]: ports that may be switched off when no cable is plugged in."""
        if not on:
            return self.restore()
        if self.governor is None and "powersave" in (self.r.read(GOVERNOR.replace("scaling_governor", "scaling_available_governors")) or ""):
            self.governor = (self.r.read(GOVERNOR) or "").strip()
            self._set("powersave")
        for i in ethernet:
            # a cable is plugged in: somebody uses it (SSH), so it stays on
            if i not in self.eth and (self.r.read(f"/sys/class/net/{i}/carrier") or "").strip() == "0":
                self.r.run(["ip", "link", "set", i, "down"])
                self.eth.append(i)
        self._save()

    def _set(self, value):
        try:
            self.r.write(GOVERNOR, value)
        except OSError as e:
            self.log(f"Prozessortakt: {e.strerror}")

    def restore(self):
        if self.governor:
            self._set(self.governor)
        self.governor = None
        for i in self.eth:
            self.r.run(["ip", "link", "set", i, "up"])
        self.eth = []
        self._save()


class TetherMixin:
    DEMO_STICK = "wlan0"   # simulated system without Wi-Fi hardware

    def tether_init(self):
        self.low = LowPower(self.r, self.log, self.rundir)
        self._gate_ok = 0.0
        self._stick = None        # name of the stick (wlan0, wlan24 …); kept while it is unplugged

    def tethering(self, s=None):
        return (s or self.s.get())["mode"] == "tether"

    def effective(self):
        """The settings PocketAP really runs with (port roles of the operating mode)."""
        s = self.s.get()
        return self.run_settings() if self.tethering(s) else s

    def sticks(self):
        """Wi-Fi interfaces, USB sticks first."""
        real = netinfo.wifi_ifaces()
        wl = [i for i in (real or [self.DEMO_STICK] if self.r.simulate and self.DEMO_STICK else real)
              if i != "uap0" and not i.startswith("pa-")]
        return sorted(wl, key=lambda i: ("/usb" not in os.path.realpath(f"/sys/class/net/{i}/device"), i))

    def tether_stick(self):
        wl = self.sticks()
        if self._stick not in wl and wl:
            self._stick = wl[0]
        return self._stick

    def usb_port(self):
        """The USB port to the PC."""
        try:
            names = sorted(os.listdir("/sys/class/net"))
        except OSError:
            names = []
        return next((n for n in names if self.ap.is_gadget(n)), "usb0")

    def tether_settings(self, s):
        usb, stick = self.usb_port(), self.tether_stick()
        old = s["ifaceRoles"].get(usb, {})
        roles = {usb: {"role": "lan", "ip": old["ip"] if old.get("role") == "lan" else setup.GADGET_IP}}
        nets = [(w["ssid"], w.get("psk", "")) for w in s["knownWifis"]]
        if stick:
            roles[stick] = {"role": "sta", "ssid": nets[0][0] if nets else "", "psk": nets[0][1] if nets else "", "nets": nets, "low": s["lowPower"]}
        return dict(s, ifaceRoles=roles, apEnabled=False, nat=True, ipv6=False, rescueAp=False, guestEnabled=False)

    def sta_options(self, s):
        """What the client start needs besides name and password, per port."""
        return {n: {"nets": r["nets"], "low": r.get("low")} for n, r in s["ifaceRoles"].items() if r.get("nets")}

    def low_power(self, s):
        eth = [p["name"] for p in netinfo.list_ports(self.r) if p["kind"] == "ETHERNET" and p["name"] not in s["ifaceRoles"]]
        self.low.apply(self.tethering(s) and s["lowPower"], eth)

    def watch_tether(self):
        """Another stick or the same one under another name: the client moves there."""
        if self.state != "RUNNING" or not self.tethering():
            return False
        stick = self.tether_stick()
        if stick and stick not in (getattr(self, "_run_s", None) or {}).get("ifaceRoles", {}):
            self.log(f"WLAN-Stick {stick} erkannt")
            self._restart_async()
            return True
        return False

    def connect_known(self, ssid, psk=None):
        """Tether mode: this WLAN becomes the preferred one and is connected now. [psk] None: the saved password."""
        if not self.tethering():
            raise ValueError("nur im Modus „WLAN → USB“")
        known = self.s.get()["knownWifis"]
        old = next((w for w in known if w["ssid"] == ssid), None)
        if psk is None:
            if not old:
                raise ValueError("Passwort fehlt")
            psk = old.get("psk", "")
        new = [{"ssid": ssid, "psk": psk}] + [w for w in known if w["ssid"] != ssid]
        if new == known:
            self.reconnect()
        elif not self.apply_settings({"knownWifis": new[:20]}):
            raise ValueError("WLAN-Name oder Passwort ungültig (Passwort 8 bis 63 Zeichen)")

    # ------------------------------------------------------------ router for the PC only when online
    GATE_HOLD = 25     # s: a short break of the WLAN does not take the router away
    login_until = 0.0  # login page: the user pressed "Jetzt anmelden", the PC needs the router for it (travel.py)

    def gate_wanted(self, now):
        """May the PC on the USB cable use PocketAP as its way to the internet?"""
        if self.state != "RUNNING" or self.ap.nat_error or not self.effective()["nat"]:
            return False
        st = self.net["state"]
        if st == "online":
            self._gate_ok = now
            return True
        if st == "captive":
            return now < self.login_until
        return self.ap.gate and now - self._gate_ok < self.GATE_HOLD

    def watch_gate(self, now=None):
        now = time.monotonic() if now is None else now   # the clock of the board jumps when the internet comes
        if self.state != "RUNNING" or not self.lock.acquire(blocking=False):
            return None
        try:
            want = self.gate_wanted(now)
            if want and not self.ap.gate:
                self.ap.servers = self.dns_servers(self.effective())   # known since the WLAN is connected
            return want if want != self.ap.gate and self.ap.set_gate(want) else None
        finally:
            self.lock.release()

    def watch_nat(self):
        """The firewall refused the rules: try again, and say so instead of "online"."""
        if self.state == "RUNNING" and self.ap.nat_error and self.ap.reload_rules(self.firewall_extra(self.effective())):
            self.log("Weiterleitung geladen")

    def uplink_servers(self):
        """The DNS servers of the WLAN (fixed ones like 1.1.1.1 are often blocked there and know no login page)."""
        for n in self.sta.active:
            ips = self.sta.dns(n) or netcheck.uplink_dns(self.r, n)
            if ips:
                return ips[:3]
        return None

    def client_port(self):
        """The stick when it is connected to a WLAN, else None."""
        return next((n for n, e in self.sta.active.items() if e.get("up")), None)

    def reconnect(self):
        """The client starts again with the same data."""
        with self.lock:
            self._stas = {n: None for n in self._stas}
        self._restart_async()
