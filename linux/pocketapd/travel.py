"""Travel-router functions of the daemon: clock, captive portal / internet check, several known uplink WLANs,
MAC cloning. Mixed into the Daemon (uses self.s, self.r, self.log, self.ap, self.sta)."""
import email.utils
import hashlib
import http.client
import ipaddress
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import ap, netcheck, netinfo

LOGIN_URL = "http://neverssl.com"   # never https: a login page can only step in front of an unencrypted one
NEVERSSL = LOGIN_URL + "/"
CHECK_URL = "http://connectivitycheck.gstatic.com/generate_204"
CHECK_URLS = (NEVERSSL, CHECK_URL, "http://www.msftconnecttest.com/connecttest.txt")
MAC_RE = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
TZ_RE = re.compile(r"[A-Za-z]+(?:[/_+-][A-Za-z0-9_+-]+)*")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class DirectOpener:
    """Fetches over one port with the DNS servers of that network: what the board can reach on another way (LAN) or
    with a DNS server left over from the last network says nothing about this WLAN."""

    def __init__(self, dev, servers=None):
        self.dev, self.servers = dev, servers or []

    def _address(self, host):
        for srv in self.servers:
            r = netcheck.dns_query(srv, host, 3)
            if r and r[1]:
                return r[1][0]
        if self.servers:
            raise OSError("Name nicht aufgelöst")
        return host

    def open(self, req, timeout=6):
        u = urllib.parse.urlsplit(req.full_url)
        so = self._connect(u, timeout)
        c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
        c.sock = so
        try:
            c.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers={"User-Agent": "PocketAP", "Connection": "close"})
            r = c.getresponse()
            body = r.read(4096)
            return _Answer(r.status, r.headers, body)
        finally:
            c.close()

    def _connect(self, u, timeout):
        so = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            so.settimeout(timeout)
            so.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, self.dev.encode() + b"\0")
            so.connect((self._address(u.hostname), u.port or 80))
            return so
        except BaseException:
            so.close()
            raise


class _Answer:
    def __init__(self, status, headers, body):
        self.status, self.headers, self._body = status, headers, body

    def read(self, n=-1):
        return self._body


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
        if code >= 500:
            continue   # the server has a problem, that says nothing about the WLAN
        date = _date(headers.get("Date"))
        if url == NEVERSSL:
            host = urllib.parse.urlsplit(headers.get("Location") or "").hostname or ""
            if 300 <= code < 400 and (host == "neverssl.com" or host.endswith(".neverssl.com")) or code == 200 and b"neverssl" in body.lower():
                return "online", "", date
        if url == CHECK_URL and code == 204 or url != CHECK_URL and code == 200 and body.strip() == b"Microsoft Connect Test":
            return "online", "", date
        portal = headers.get("Location") or _meta_refresh(body) or url
        return "captive", portal, date
    return "offline", "", None


def ip_in(ip, network):
    try:
        return ipaddress.ip_address(ip.split("%")[0]) in network
    except ValueError:
        return False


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
        if self.state != "RUNNING" or 0 <= now - self._net_check < self.net_wait():
            return None
        self._net_check = now
        if check is None and self.several():
            # every source on its own; one without a router is offline at once, without waiting for answers
            check = lambda: self.choose_source(lambda i, dns: internet_check(DirectOpener(i, dns), 4))
        state, portal, date = (check or internet_check)()
        before = self.net["state"]
        if state != before:
            self.net = {"state": state, "portal": portal, "checked": now, "since": now}
            self.log({"online": "Internet erreichbar", "offline": "Kein Internet",
                      "captive": f"Das WLAN verlangt eine Anmeldung (Login-Seite): {portal}"}[state])
            self.notify_event({"online": "Internet wieder da", "offline": "Internet weg",
                               "captive": "WLAN verlangt eine Anmeldung"}[state])
        else:
            self.net.update(checked=now, portal=portal)
        self.net["ssid"] = self.client_ssid() if state != "offline" else ""
        if date and state != "offline":
            self.set_clock(date, "Internet")
        if state != before:
            self._rules_t = 0.0   # DNS servers and firewall now, not in a minute
        return state

    def client_ssid(self):
        """Name of the WLAN PocketAP is connected to, or ""."""
        for n, e in self.sta.active.items():
            if e.get("up"):
                return e["now"]
        for n, *_ in ap.stas_of(self.effective()):
            code, out = self.r.run(["iw", "dev", n, "link"])
            m = re.search(r"SSID: (.*)", out or "") if code == 0 else None
            if m:
                return m.group(1).strip()
        return ""

    # ------------------------------------------------------------ login page of the WLAN
    LOGIN_TIME = 600     # s the PC on the USB cable gets the router for logging in
    _login_at = 0.0      # when the user pressed "Jetzt anmelden" (monotonic)

    def login_start(self):
        """The user wants to log in: the PC on the USB cable needs PocketAP as its router for that. Nothing is
        confirmed automatically, the terms of the WLAN are accepted by the user."""
        self._login_at = time.monotonic()
        self.login_until = self._login_at + self.LOGIN_TIME
        self._net_check = 0.0
        return {"url": LOGIN_URL, "ready": False}

    def login_ready(self, ip):
        """Can the device [ip] open the login page now? A PC on the USB cable only after it has renewed its lease with
        the router in it (dnsmasq writes the end of the lease); a device that has a fixed address is not in the list."""
        if self.net["state"] == "online":
            return True
        usb = next((n for n in self.ap.nets if n.usb and ip_in(ip, n.network)), None)
        if not usb:
            return True      # own WLAN, LAN: they always have the router
        if not self.ap.gate:
            return False
        since = time.monotonic() - self.ap.gate_at
        if since > ap.USB_LEASE / 2 + 15:
            return True      # by now every PC has asked
        for l in (self.r.read(f"{self.rundir}/dnsmasq.leases") or "").splitlines():
            f = l.split()
            if len(f) > 2 and f[2] == ip and f[0].isdigit():
                return int(f[0]) - ap.USB_LEASE >= time.time() - since - 1
        return since > 8

    def net_wait(self):
        """s until the next check: often while something is about to change."""
        if self.net["state"] == "captive":
            return 5 if time.monotonic() < self.login_until else 20
        if self.several():
            return 8 if self.net["state"] != "online" else 20 if len(ap.roles_of(self.effective())[2]) > 1 else self.NET_EVERY
        return self.NET_EVERY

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
