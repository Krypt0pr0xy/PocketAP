"""Travel-router functions of the daemon: clock, captive portal / internet check, several known uplink WLANs,
MAC cloning. Mixed into the Daemon (uses self.s, self.r, self.log, self.ap, self.sta)."""
import email.utils
import hashlib
import re
import threading
import time
import urllib.request

from . import ap, netinfo

CHECK_URL = "http://connectivitycheck.gstatic.com/generate_204"
CHECK_URLS = (CHECK_URL, "http://www.msftconnecttest.com/connecttest.txt")
MAC_RE = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
TZ_RE = re.compile(r"[A-Za-z]+(?:[/_+-][A-Za-z0-9_+-]+)*")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def internet_check(opener=None, timeout=6):
    """("online" | "captive" | "offline", portal URL, Date header epoch or None). A hotel WLAN with a login page
    answers the check URL with a redirect or its own page instead of the empty 204."""
    opener = opener or urllib.request.build_opener(_NoRedirect)
    for url in CHECK_URLS:
        try:
            r = opener.open(urllib.request.Request(url, headers={"User-Agent": "PocketAP"}), timeout=timeout)
            code, headers, body = r.status, r.headers, r.read(4096)
        except urllib.error.HTTPError as e:   # 30x without redirect handler lands here
            code, headers, body = e.code, e.headers, b""
        except Exception:
            continue
        date = _date(headers.get("Date"))
        if url == CHECK_URL and code == 204 or url != CHECK_URL and code == 200 and body.strip() == b"Microsoft Connect Test":
            return "online", "", date
        portal = headers.get("Location") or _meta_refresh(body) or url
        return "captive", portal, date
    return "offline", "", None


def _date(v):
    try:
        return email.utils.parsedate_to_datetime(v).timestamp() if v else None
    except (TypeError, ValueError):
        return None


def _meta_refresh(body):
    m = re.search(rb"""url=['"]?([^'" >]+)""", body or b"", re.I)
    return m.group(1).decode("latin-1") if m else ""


def stable_mac(seed, key):
    """Random-looking but fixed MAC per WLAN/location: locally administered, unicast."""
    h = bytearray(hashlib.sha256(f"{seed}/{key}".encode()).digest()[:6])
    h[0] = (h[0] & 0xFC) | 0x02
    return ":".join(f"{b:02x}" for b in h)


def pick_wifi(candidates, visible, failed, now, retry=600):
    """First known WLAN (in the saved order) that is in range and did not fail in the last [retry] s.
    candidates: [(ssid, psk)], visible: {ssid: signal}, failed: {ssid: time}."""
    for ssid, psk in candidates:
        if ssid in visible and now - failed.get(ssid, 0) >= retry:
            return ssid, psk
    return None


class TravelMixin:
    NET_EVERY = 60
    SWITCH_AFTER = 60    # s without connection before the next known WLAN is tried
    OFFLINE_SWITCH = 180  # s connected but without internet (no login page) before trying the next

    def travel_init(self):
        self.net = {"state": "unknown", "portal": "", "checked": 0, "since": 0}
        self.clock = {"fixed": 0}
        self.sta_pick = {}     # iface -> (ssid, psk) chosen from the known WLANs instead of the role's own
        self.sta_failed = {}   # ssid -> time it failed
        self.orig_mac = {}     # iface -> MAC before PocketAP changed it
        self._net_check = 0.0
        self._sta_lost = 0.0
        self._scan_next, self._scan_wait = 0.0, 0
        self._tz_cache = (0, None)

    # ------------------------------------------------------------ clock
    def time_status(self):
        t, cached = self._tz_cache
        if cached and time.time() - t < 30:
            return dict(cached, now=time.time(), fixed=self.clock.get("fixed", 0))
        code, out = self.r.run(["timedatectl", "show"]) if not self.r.simulate else (0, "Timezone=Europe/Zurich\nNTPSynchronized=yes")
        kv = dict(l.split("=", 1) for l in out.splitlines() if "=" in l) if code == 0 else {}
        st = {"now": time.time(), "timezone": kv.get("Timezone", ""), "ntp": kv.get("NTPSynchronized") == "yes",
              "fixed": self.clock.get("fixed", 0)}
        self._tz_cache = (time.time(), st)
        return st

    def set_clock(self, epoch, source):
        """Sets the clock when NTP is not synchronised and it is off by more than a minute."""
        st = self.time_status()
        diff = epoch - time.time()
        if st["ntp"] or abs(diff) < 60:
            return False
        self.r.run(["date", "-u", "-s", "@%d" % int(epoch)])
        self.r.run(["hwclock", "--systohc"])
        self.clock = {"fixed": time.time(), "source": source}
        self._tz_cache = (0, None)
        self.log(f"Uhrzeit gestellt ({source}), lag {abs(int(diff))} s " + ("zurück" if diff > 0 else "vor"))
        return True

    def apply_timezone(self, tz):
        if tz and TZ_RE.fullmatch(tz):
            code, out = self.r.run(["timedatectl", "set-timezone", tz])
            if code != 0:
                self.log(f"Zeitzone {tz}: {out.strip()[:120]}")
            else:
                time.tzset() if hasattr(time, "tzset") else None
                self.log(f"Zeitzone {tz}")
            self.r.run(["timedatectl", "set-ntp", "true"])

    # ------------------------------------------------------------ internet / login page
    def watch_internet(self, now=None, check=None):
        """Every minute while running: online, login page (captive portal) or offline. Also sets the clock
        from the Date header when NTP did not work (board without real-time clock)."""
        now = time.time() if now is None else now
        if self.state != "RUNNING" or now - self._net_check < (20 if self.net["state"] == "captive" else self.NET_EVERY):
            return None
        self._net_check = now
        state, portal, date = (check or internet_check)()
        if state != self.net["state"]:
            self.net = {"state": state, "portal": portal, "checked": now, "since": now}
            self.log({"online": "Internet erreichbar", "offline": "Kein Internet",
                      "captive": f"Das WLAN verlangt eine Anmeldung (Login-Seite): {portal}"}[state])
            self.notify_event({"online": "Internet wieder da", "offline": "Internet weg",
                               "captive": "WLAN verlangt eine Anmeldung"}[state])
        else:
            self.net.update(checked=now, portal=portal)
        if date and state != "offline":
            self.set_clock(date, "Internet")
        return state

    # ------------------------------------------------------------ several known WLANs
    def known_candidates(self, iface, s):
        own = next(((ssid, psk) for n, ssid, psk in ap.stas_of(s) if n == iface and ssid), None)
        out = [own] if own else []
        out += [(w["ssid"], w.get("psk", "")) for w in s.get("knownWifis", []) if (w["ssid"], w.get("psk", "")) not in out]
        return out

    def watch_uplink(self, now=None, scan=None):
        """The client WLAN is gone (or has no internet): connect to the next known WLAN in range."""
        now = time.time() if now is None else now
        s = self.s.get()
        stas = [n for n, ssid, _ in ap.stas_of(s) if ssid and n != getattr(self, "rescue", None)]
        if self.state != "RUNNING" or self.tethering(s) or not stas or len(self.known_candidates(stas[0], s)) < 2:
            return None
        iface = stas[0]
        cur = self.sta_pick.get(iface) or next(((ssid, psk) for n, ssid, psk in ap.stas_of(s) if n == iface), None)
        ok = self.sta_connected(iface)
        bad = not ok or self.net["state"] == "offline" and now - self.net["since"] > self.OFFLINE_SWITCH
        if not bad:
            self._sta_lost = self._scan_next = 0
            return None
        if not self._sta_lost:
            self._sta_lost = now
        if now - self._sta_lost < (self.SWITCH_AFTER if not ok else 0):
            return None
        if cur:
            self.sta_failed[cur[0]] = now
        # nothing found: search again after 30, 60, 120, 300 s, not every 5 s (each search wakes the chip)
        if now < self._scan_next:
            return None
        self._scan_wait = min(300, self._scan_wait * 2 or 30) if self._scan_next else 30
        self._scan_next = now + self._scan_wait
        visible = {n["ssid"]: n["signal"] for n in (scan or self.scan_wifi)(iface)}
        pick = pick_wifi(self.known_candidates(iface, s), visible, self.sta_failed, now)
        if not pick or pick == cur:
            return None
        self.log(f"WLAN-Client {iface}: „{cur[0] if cur else '?'}“ " + ("nicht erreichbar" if not ok else "ohne Internet")
                 + f" – wechsle zu „{pick[0]}“")
        self.sta_pick[iface] = pick
        self._sta_lost = self._scan_next = 0
        self.net["since"] = now
        self._sta_seen = now      # rescue WLAN waits again
        self._restart_async()
        return pick[0]

    def scan_wifi(self, iface):
        self.r.run(["ip", "link", "set", iface, "up"])
        code, out = self.r.run(["iw", "dev", iface, "scan"], timeout=20)
        return netinfo.parse_wifi_scan(out) if code == 0 else []

    def remember_wifi(self, roles):
        """A WLAN entered for the client role is kept in the list of known WLANs (newest first)."""
        known = list(self.s.get().get("knownWifis", []))
        changed = False
        for r in roles.values():
            if r.get("role") == "sta" and r.get("ssid"):
                w = {"ssid": r["ssid"], "psk": r.get("psk", "")}
                if w not in known:
                    known = [w] + [k for k in known if k["ssid"] != w["ssid"]]
                    changed = True
        if changed:
            self.s.update({"knownWifis": known[:20]})

    # ------------------------------------------------------------ MAC
    def mac_for(self, iface, r):
        m = (r or {}).get("mac", "")
        if m == "random":
            ssid = (self.sta_pick.get(iface) or (r.get("ssid"),))[0] or self.s["site"] or iface
            return stable_mac(self._seed(), ssid)
        return m if MAC_RE.fullmatch(m or "") else ""

    def apply_macs(self, s):
        for name, r in s.get("ifaceRoles", {}).items():
            if r.get("role") not in ("wan", "sta"):
                continue
            mac = self.mac_for(name, r)
            if not mac or not self.ap.iface_exists(name):
                continue
            cur = self.r.read(f"/sys/class/net/{name}/address").strip() if not self.r.simulate else ""
            if cur == mac:
                continue
            self.orig_mac.setdefault(name, cur)
            self.r.run(["ip", "link", "set", name, "down"])
            code, out = self.r.run(["ip", "link", "set", name, "address", mac])
            self.r.run(["ip", "link", "set", name, "up"])
            self.log(f"{name}: MAC {mac}" + ("" if code == 0 else f" nicht möglich: {out.strip()[:100]}"))

    def restore_macs(self, only=None):
        names = [n for n in self.orig_mac if only is None or n in only]
        for name in names:
            mac = self.orig_mac.pop(name)
            if mac and self.ap.iface_exists(name):
                self.r.run(["ip", "link", "set", name, "down"])
                self.r.run(["ip", "link", "set", name, "address", mac])
                self.r.run(["ip", "link", "set", name, "up"])

    def notify_event(self, text):
        """Overridden by the notification part (ntfy); default: nothing."""
        n = getattr(self, "notify", None)
        if n:
            threading.Thread(target=n, args=(text,), daemon=True).start()
