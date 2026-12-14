"""rtl_tcp server for an RTL-SDR stick on the USB port (Debian package rtl-sdr)."""
import re
import time

from . import netinfo

# USB ids of all RTL2832U devices known to librtlsdr (same list as the app's device_filter.xml)
RTL_IDS = {("0bda", "2832"), ("0bda", "2838"), ("0413", "6680"), ("0413", "6f0f"), ("0458", "707f"), ("0ccd", "00a9"), ("0ccd", "00b3"), ("0ccd", "00b4"), ("0ccd", "00b5"), ("0ccd", "00b7"), ("0ccd", "00b8"), ("0ccd", "00b9"), ("0ccd", "00c0"), ("0ccd", "00c6"), ("0ccd", "00d3"), ("0ccd", "00d7"), ("0ccd", "00e0"), ("1554", "5020"), ("15f4", "0131"), ("15f4", "0133"), ("185b", "0620"), ("185b", "0650"), ("185b", "0680"), ("1b80", "d393"), ("1b80", "d394"), ("1b80", "d395"), ("1b80", "d397"), ("1b80", "d398"), ("1b80", "d39d"), ("1b80", "d3a4"), ("1b80", "d3a8"), ("1b80", "d3af"), ("1b80", "d3b0"), ("1d19", "1101"), ("1d19", "1102"), ("1d19", "1103"), ("1d19", "1104"), ("1f4d", "a803"), ("1f4d", "b803"), ("1f4d", "c803"), ("1f4d", "d286"), ("1f4d", "d803")}

TUNERS = ("E4000", "FC0012", "FC0013", "FC2580", "R820T", "R828D")


def find_stick(devices=None):
    for v, p, name in (devices if devices is not None else netinfo.usb_devices()):
        if (v, p) in RTL_IDS:
            return name or f"{v}:{p}"
    return None


class RtlTcp:
    def __init__(self, runner, rundir, log):
        self.r, self.rundir, self.log = runner, rundir, log
        self.proc = None
        self.port = None
        self.stick = None
        self.tuner = None
        self._pos = 0

    def start(self, s, devices=None):
        self.stick = find_stick(devices)
        if not self.stick:
            self.log("rtl_tcp: kein RTL-SDR-Stick angeschlossen")
            return False
        self.port = s["rtlPort"]
        self.r.write(f"{self.rundir}/rtl_tcp.log", "")
        self._pos = 0
        # "::" = IPv4 and IPv6; which interfaces may connect is enforced by nftables (see ap.nft_ruleset)
        self.proc = self.r.spawn(["rtl_tcp", "-a", "::", "-p", str(self.port)], f"{self.rundir}/rtl_tcp.log")
        self.log(f"rtl_tcp läuft auf Port {self.port} ({self.stick})")
        return True

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except Exception:
                self.proc.kill()
            self.proc = None
            self.log("rtl_tcp beendet")

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def state(self):
        """{stick, tuner, client, note} from the rtl_tcp output."""
        text = self.r.read(f"{self.rundir}/rtl_tcp.log")
        client = None
        for line in text.splitlines():
            m = re.search(r"Found (.+?) tuner", line)
            if m:
                self.tuner = m.group(1).split()[-1]  # "Rafael Micro R820T" -> R820T
            m = re.search(r"client accepted! (\S+)", line)
            if m:
                client = m.group(1)
            if "Signal caught" in line or "all threads dead" in line or "comm recv bye" in line:
                client = None
        note = None
        if self.proc is None:
            note = None if find_stick() or self.r.simulate else "Kein RTL-SDR-Stick angeschlossen"
        elif not self.running:
            note = "rtl_tcp beendet (Stick abgezogen?)"
        return {"stick": self.tuner or self.stick, "client": client, "bytesPerSec": 0, "note": note}
