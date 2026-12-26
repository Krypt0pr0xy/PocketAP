"""Only one program may control a Wi-Fi stick. Debian images (BeagleBone) can run NetworkManager, iwd and
wpa_supplicant at the same time; all of them scan and switch the stick on and off, and some chips (rtw88) crash
from that. While PocketAP uses a stick, the others are stopped; afterwards they run again as before."""
from . import netinfo
from .runner import Memo


class WifiOwner:
    def __init__(self, runner, log, rundir="/run/pocketap"):
        self.r, self.log = runner, log
        self.memo = Memo(runner, f"{rundir}/stopped-services.json")
        self.stopped = [u for u in self.memo.load().get("units", []) if isinstance(u, str)]   # systemd units PocketAP stopped

    def _active(self, unit):
        code, out = self.r.run(["systemctl", "is-active", unit])
        return code == 0 and out.strip() == "active"

    def nm_uses_iwd(self):
        code, out = self.r.run(["NetworkManager", "--print-config"])
        return code == 0 and any(l.replace(" ", "") == "wifi.backend=iwd" for l in out.splitlines())

    def _others_connected(self, ours):
        """Another stick (not PocketAP's) is online: its service must not be stopped."""
        for i in netinfo.wifi_ifaces():
            if i in ours or i == "uap0" or i.startswith("pa-"):
                continue
            code, out = self.r.run(["iw", "dev", i, "link"])
            if code == 0 and "Connected to" in out:
                return i
        return None

    def _stop(self, unit):
        if unit not in self.stopped and self._active(unit):
            self.r.run(["systemctl", "stop", unit])
            self.stopped.append(unit)
            self.memo.save({"units": self.stopped})
            self.log(f"{unit} angehalten – sonst steuern mehrere Programme denselben WLAN-Stick")

    def _start(self, unit):
        if unit in self.stopped:
            self.stopped.remove(unit)
            self.memo.save({"units": self.stopped} if self.stopped else {})
            self.r.run(["systemctl", "start", unit])

    def take(self, ours, clients, nm):
        """[ours]: Wi-Fi ports with a job in PocketAP, [clients]: those that join a WLAN, [nm]: NetworkManager runs."""
        if not ours:
            return self.release()
        for i in sorted(ours):
            self._stop(f"wpa_supplicant@{i}.service")
        for u in [u for u in list(self.stopped) if u.startswith("wpa_supplicant@") and u[15:-8] not in ours]:
            self._start(u)
        if clients and nm and self.nm_uses_iwd():
            self._start("iwd.service")     # here iwd is NetworkManager's own tool: one chain, no rivals
        elif self._active("iwd.service"):
            other = self._others_connected(ours)
            if other:
                self.log(f"iwd läuft weiter, weil {other} darüber verbunden ist – bei Aussetzern von {', '.join(sorted(ours))} iwd abschalten")
            else:
                self._stop("iwd.service")

    def release(self):
        for u in list(self.stopped):
            self._start(u)
