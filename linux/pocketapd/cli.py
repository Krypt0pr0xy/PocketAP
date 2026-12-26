"""pocketap – PocketAP in the terminal (SSH, serial console). Everything goes through the API of the web GUI, over
the local socket of the running service: no second implementation, and it works without network or web GUI.

Exit codes: 0 ok · 1 refused/failed · 2 wrong usage · 3 service not reachable · 4 wrong Wi-Fi password · 5 timeout"""
import argparse
import getpass
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse

OK, FAILED, USAGE, UNREACHABLE, WRONG_PASSWORD, TIMEOUT = range(6)
SOCKET = os.environ.get("POCKETAP_SOCKET", "/run/pocketap/control.sock")
SECRET = {"passphrase", "guestPassphrase", "smbPassword", "adminPassword", "vpnPass", "tailscaleKey", "psk", "password"}
ROLES = {"wan": "Internet holen (Kabel, Handy)", "lan": "eigenes Netz für Geräte", "ap": "eigenes WLAN",
         "sta": "mit fremdem WLAN verbinden", "off": "nicht benutzen", "auto": "PocketAP entscheidet"}
STATES = {"RUNNING": "läuft", "STARTING": "startet", "STOPPED": "gestoppt", "ERROR": "Fehler"}


class Fail(Exception):
    def __init__(self, msg, code=FAILED):
        super().__init__(msg)
        self.code = code


class Conn(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class Api:
    def __init__(self, path):
        self.path = path

    def open(self, method, url, body=None, timeout=90, size=None):
        h = {"X-PocketAP": "1"}
        if size is not None:
            h["Content-Length"] = str(size)
        elif body is not None:
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        c = Conn(self.path, timeout)
        try:
            c.request(method, url, body=body, headers=h)
            r = c.getresponse()
        except PermissionError:
            raise Fail("Keine Berechtigung – bitte mit sudo: sudo pocketap …", UNREACHABLE)
        except (FileNotFoundError, ConnectionRefusedError):
            raise Fail("Der Dienst pocketapd läuft nicht – starten mit: sudo pocketap start", UNREACHABLE)
        except TimeoutError:
            raise Fail("Zeitüberschreitung", TIMEOUT)
        except (OSError, http.client.HTTPException) as e:
            raise Fail(f"Verbindung zum Dienst abgebrochen ({e or type(e).__name__})", UNREACHABLE)
        if r.status >= 400:
            try:
                msg = json.loads(r.read()).get("error")
            except (ValueError, AttributeError):
                msg = None
            raise Fail(msg or f"HTTP {r.status}")
        return r

    def __call__(self, method, url, body=None, **kw):
        q = kw.pop("query", None)
        if q:
            url += "?" + urllib.parse.urlencode(q)
        raw = self.open(method, url, body, **kw).read()
        try:
            return json.loads(raw)
        except ValueError:
            return {}


# ------------------------------------------------------------------ input and output
def clean(s):
    """Names of foreign WLANs and devices must not control the terminal (escape sequences)."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f‎‏‪-‮⁦-⁩]", "?", str(s))


def mask(x, show=False):
    if show:
        return x
    if isinstance(x, dict):
        return {k: ("********" if v else v) if k in SECRET and isinstance(v, str) else mask(v) for k, v in x.items()}
    return [mask(v) for v in x] if isinstance(x, list) else x


def say(*a):
    print(*(clean(x) for x in a), flush=True)


def note(*a):
    """For people, not for scripts."""
    print(*(clean(x) for x in a), file=sys.stderr, flush=True)


def table(rows, head):
    rows = [[clean("" if c is None else c) for c in r] for r in rows]
    if not rows:
        return
    w = [max(len(r[i]) for r in rows + [head]) for i in range(len(head))]
    for r in [head] + rows:
        print("  ".join(c.ljust(n) for c, n in zip(r, w)).rstrip())


def emit(a, data, human):
    """--json: the data of the API, otherwise [human]() prints for people."""
    if a.json:
        print(json.dumps(mask(data, getattr(a, "show_secrets", False)), ensure_ascii=False, indent=None if a.compact else 1), flush=True)
    else:
        human()


def secret(prompt, confirm=False):
    """A password: hidden on the terminal; from a script one line on standard input. Never an argument (visible in
    the process list and in the history of the shell)."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    try:
        pw = getpass.getpass(prompt + ": ")
        if confirm and getpass.getpass("Nochmals: ") != pw:
            raise Fail("Die Eingaben sind verschieden")
    except EOFError:
        raise Fail("Abgebrochen")
    return pw


def confirm(a, question):
    if a.yes:
        return
    if not sys.stdin.isatty():
        raise Fail(f"{question} – zum Bestätigen --yes angeben", USAGE)
    try:
        if input(clean(question) + " [j/N] ").strip().lower() in ("j", "ja", "y", "yes"):
            return
    except EOFError:
        pass
    raise Fail("Abgebrochen")


def q(s):
    return urllib.parse.quote(s, safe="")


def size(n):
    n = float(n or 0)
    for u in ("B", "kB", "MB", "GB"):
        if n < 1000 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1000


# ------------------------------------------------------------------ status, ports, roles
def cmd_status(api, a):
    st = api("GET", "/api/status")

    def human():
        ap = st.get("ap") or {}
        say("PocketAP:   ", STATES.get(st["state"], st["state"]))
        if st.get("error"):
            say("Hinweis:    ", st["error"])
        say("Internet:   ", f"{st.get('upstream')} ({ {'online': 'online', 'captive': 'Anmeldung nötig', 'offline': 'kein Internet'}.get((st.get('net') or {}).get('state'), 'wird geprüft') })")
        for p in st.get("phones") or []:
            say("Handy:      ", p["text"])
        if st.get("wifi") and not (st["wifi"]["state"] == "none" and st.get("phones")):
            say("WLAN-Stick: ", st["wifi"]["text"])
        if st.get("mode") == "tether":
            say("PC an USB:  ", "bekommt Internet" if st.get("usbInternet") else "nur Zugriff auf PocketAP (noch kein Internet)")
        if (st.get("net") or {}).get("state") == "captive":
            name = f" ‚{st['net']['ssid']}‘" if st["net"].get("ssid") else ""
            say(f"\nAnmeldung im WLAN{name} nötig. Öffne http://neverssl.com und bestätige dort die Nutzung. Danach hast du Internet.")
            say("Am PC am USB-Kabel vorher: pocketap login\n")
        if ap.get("ssid"):
            say("Eigenes WLAN:", f"„{ap['ssid']}“ auf {ap.get('iface')}, {len(ap.get('clientList') or [])} Gerät(e)")
        for e in st.get("endpoints") or []:
            if not e.get("v6"):
                say("Erreichbar: ", f"http://{e['ip']}:{port} ({e['name']})")
        if (st.get("vpn") or {}).get("state"):
            say("VPN:        ", st["vpn"]["state"])
        if (st.get("netcheck") or {}).get("stage"):
            say("Netz-Risiko:", f"Stufe {st['netcheck']['stage']} von 4")
    port = 0 if a.json else api("GET", "/api/settings")["webPort"]
    emit(a, st, human)
    return OK if st["state"] == "RUNNING" else FAILED


def ports_of(api):
    return api("GET", "/api/interfaces")["ports"]


def port_text(p):
    if p["role"] == "sta":
        if p.get("link"):
            return f"verbunden mit „{p['link']['ssid']}“ ({p['link'].get('signal')} dBm)"
        return "Passwort falsch" if p.get("staError") == "password" else f"sucht „{p.get('ssid')}“"
    return "aktiv" if p.get("up") else "aus"


def cmd_ports(api, a):
    d = api("GET", "/api/interfaces")

    def human():
        table([[p["name"], p.get("label"), p["role"], ", ".join(p.get("ips") or []), port_text(p), p.get("driver")] for p in d["ports"]],
              ["ANSCHLUSS", "ART", "ROLLE", "ADRESSE", "ZUSTAND", "TREIBER"])
        for u in d.get("usbProblems") or []:
            say(f"\n{u['title']}: {u['text']}")
    emit(a, d, human)


def set_roles(api, roles, **more):
    r = api("POST", "/api/settings", dict(more, ifaceRoles=roles))
    if r["settings"]["ifaceRoles"] != roles:
        raise Fail("Vom Dienst abgelehnt – Netze (privat, /16 bis /30, ohne Überschneidung) und Angaben prüfen")
    return r


def settle(api, old_log, seconds=45):
    """Waits until the switch that was just started is through."""
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(0.5)
        new = new_lines(old_log, logs(api))
        if any("Umgeschaltet in" in x or "PocketAP aktiv" in x for x in new):
            return
        if api("GET", "/api/status")["state"] == "ERROR":
            break
    st = api("GET", "/api/status")
    if st["state"] in ("ERROR", "STARTING"):
        raise Fail(st.get("error") or "Umschalten dauert zu lange – siehe: pocketap logs", FAILED if st["state"] == "ERROR" else TIMEOUT)


def find_port(ports, name, wifi=False):
    p = next((p for p in ports if p["name"] == name), None)
    if not p:
        raise Fail(f"Anschluss {name} gibt es nicht (siehe: pocketap ports)", USAGE)
    if wifi and not p.get("wireless"):
        raise Fail(f"{name} ist kein WLAN-Anschluss", USAGE)
    return p


def cmd_role(api, a):
    from . import setup
    s, ports = api("GET", "/api/settings"), ports_of(api)
    if a.role not in ("lan", "off", "auto") or not a.port.startswith(("eth", "en")):
        not_tethering(s, "die Anschlüsse sind fest zugeordnet; eth0 kann lan oder off sein")
    roles = s["ifaceRoles"]
    p = find_port([*ports, *({"name": n, "role": r["role"], "wireless": True} for n, r in roles.items() if n not in {x["name"] for x in ports})], a.port)
    if a.role == "sta":
        if not a.ssid:
            raise Fail("Für sta den WLAN-Namen angeben: pocketap role … sta --ssid NAME", USAGE)
        a.name, a.iface, a.open, a.ask = a.ssid, a.port, False, False
        return cmd_connect(api, a)
    if a.role == "ap" and not p.get("wireless"):
        raise Fail(f"{a.port} ist kein WLAN-Anschluss", USAGE)
    new, more = {n: r for n, r in roles.items() if n != a.port}, {}
    if a.role == "ap":
        new = {n: r for n, r in new.items() if r["role"] != "ap"}   # one own WLAN: it moves here
        more["apEnabled"] = True
    if a.role == "lan":
        used = [ipaddress.ip_interface(r["ip"]).network for r in new.values() if r.get("ip")]
        used.append(ipaddress.ip_network(f"{s['apIp']}/{s['apPrefix']}", strict=False))
        old = roles.get(a.port, {}).get("ip")
        new[a.port] = {"role": "lan", "ip": a.ip or old or (setup.GADGET_IP if setup.is_gadget(p) else setup.next_subnet(used))}
    elif a.role != "auto":
        new[a.port] = {"role": a.role}
    apply_roles(api, a, new, roles, more)
    emit(a, {"port": a.port, "role": a.role, "ip": new.get(a.port, {}).get("ip", "")},
         lambda: say(f"{a.port}: {ROLES[a.role]}" + (f" ({new[a.port]['ip']})" if a.role == "lan" else "")))


def apply_roles(api, a, new, old, more=None):
    before, running = logs(api), api("GET", "/api/status")["state"] == "RUNNING"
    r = set_roles(api, new, **(more or {}))
    if running and r["changed"]:
        settle(api, before)
    return bool(r["changed"])


# ------------------------------------------------------------------ Wi-Fi
def wifi_port(ports, name, purpose):
    if name:
        return find_port(ports, name, wifi=True)
    wl = [p for p in ports if p.get("wireless") and p["name"] != "uap0"]
    if not wl:
        raise Fail("Kein WLAN-Stick gefunden")
    for want in (("sta",), ("auto", "off"), ("ap",)):
        hit = [p for p in wl if p["role"] in want]
        if len(hit) == 1:
            return hit[0]
        if hit:
            raise Fail(f"Mehrere WLAN-Anschlüsse: {', '.join(p['name'] for p in hit)} – mit --iface wählen, welcher {purpose} soll", USAGE)
    raise Fail("Kein freier WLAN-Anschluss")


def scan(api, a, iface):
    d = api("GET", "/api/wifi/networks", query={"iface": iface})
    if d.get("needPause"):
        confirm(a, f"{iface} sendet das eigene WLAN. Für die Suche geht es etwa 10 Sekunden aus ({d.get('clients', 0)} Gerät(e) verbunden). Fortfahren?")
        d = api("POST", "/api/wifi/networks", {"iface": iface, "pause": True})
    return d["networks"]


def cmd_scan(api, a):
    p = wifi_port(ports_of(api), a.iface, "suchen")
    nets = scan(api, a, p["name"])

    def human():
        if not nets:
            note("Keine WLANs gefunden")
        table([[n["ssid"] or "(versteckt)", f"{n['signal']} dBm", "5 GHz" if n["freq"] > 4000 else "2,4 GHz", "ja" if n["secure"] else "offen"] for n in nets],
              ["WLAN", "SIGNAL", "BAND", "PASSWORT"])
    emit(a, {"iface": p["name"], "networks": nets}, human)


def cmd_connect(api, a):
    ports = ports_of(api)
    s = api("GET", "/api/settings")
    if s["mode"] == "tether":
        p = next((x for x in ports if x["role"] == "sta"), None)
        if not p:
            raise Fail("Kein WLAN-Stick gefunden")
    else:
        p = wifi_port(ports, a.iface, "sich verbinden")
    iface, roles = p["name"], s["ifaceRoles"]
    running_ap = p["role"] == "ap" or (api("GET", "/api/status").get("ap") or {}).get("iface") == iface
    if running_ap:
        confirm(a, f"{iface} sendet das eigene WLAN; es geht dafür aus. Geräte, die darüber verbunden sind, verlieren die Verbindung. Fortfahren?")
    known = next((w for w in s["knownWifis"] if w["ssid"] == a.name), None)
    if a.open:
        psk = ""
    elif known and not a.ask:
        psk = known.get("psk", "")
        note("Gespeichertes Passwort wird benutzt (neu eingeben: --ask)")
    else:
        psk = secret(f"Passwort für „{clean(a.name)}“ (leer = offenes WLAN)")
        if psk and not 8 <= len(psk) <= 63:
            raise Fail("Ein WLAN-Passwort hat 8 bis 63 Zeichen", USAGE)
    role = {"role": "sta", "ssid": a.name, "psk": psk}
    if roles.get(iface, {}).get("role") == "sta" and roles[iface].get("mac"):
        role["mac"] = roles[iface]["mac"]
    tries = p.get("staTry", 0)
    if s["mode"] == "tether":
        api("POST", "/api/wifi/connect", {"ssid": a.name, "psk": psk})
        changed = True
    else:
        changed = apply_roles(api, a, dict(roles, **{iface: role}), roles)
    if api("GET", "/api/status")["state"] != "RUNNING":
        emit(a, {"iface": iface, "ssid": a.name, "connected": False}, lambda: say("Gespeichert. PocketAP ist gestoppt – starten mit: pocketap start"))
        return OK
    note(f"{iface} verbindet mit „{a.name}“ …")
    end = time.time() + a.timeout
    while time.time() < end:
        x = next((x for x in ports_of(api) if x["name"] == iface), {})
        if (x.get("link") or {}).get("ssid") == a.name:
            emit(a, {"iface": iface, "ssid": a.name, "connected": True, "signal": x["link"].get("signal")}, lambda: say(f"Verbunden mit „{a.name}“"))
            return OK
        if x.get("staError") == "password" and (not changed or x.get("staTry", 0) > tries):
            raise Fail(f"Passwort falsch – „{a.name}“ lehnt es ab", WRONG_PASSWORD)
        time.sleep(1)
    raise Fail(f"Nicht verbunden: „{a.name}“ antwortet nicht (Name richtig? in Reichweite?). PocketAP versucht es weiter.", TIMEOUT)


def not_tethering(s, what):
    if s["mode"] == "tether":
        raise Fail(f"Im Modus „WLAN → USB“ geht das nicht ({what}) – zurück mit: pocketap mode normal", USAGE)


def cmd_mode(api, a):
    """Operating mode: ports as assigned, or "WLAN -> USB" for a board on the USB cable of a laptop."""
    s = api("GET", "/api/settings")
    if a.mode and a.mode != s["mode"]:
        before, running = logs(api), api("GET", "/api/status")["state"] == "RUNNING"
        store(api, "mode", a.mode)
        if running:
            settle(api, before)
    if a.low_power and (a.low_power == "on") != s["lowPower"]:
        store(api, "lowPower", a.low_power == "on")
    if a.order:
        kinds = {"kabel": "cable", "handy": "phone", "wlan": "wifi", "cable": "cable", "phone": "phone", "wifi": "wifi"}
        order = [kinds.get(x.strip().lower()) for x in a.order.split(",")]
        if sorted(map(str, order)) != ["cable", "phone", "wifi"]:
            raise Fail("Alle drei angeben, z. B. --order handy,wlan,kabel", USAGE)
        store(api, "uplinkOrder", order)
    s = api("GET", "/api/settings")

    def human():
        say("Internet von:", " → ".join({"cable": "Kabel", "phone": "Handy", "wifi": "WLAN"}[x] for x in s["uplinkOrder"]))
        say("Betriebsart:", {"tether": "WLAN → USB (Internet für den PC am USB-Kabel)", "normal": "normal (Rollen der Anschlüsse)"}[s["mode"]])
        if s["mode"] == "tether":
            say("Strom sparen:", "an" if s["lowPower"] else "aus")
            say("Bekannte WLANs:", ", ".join(f"„{w['ssid']}“" for w in s["knownWifis"]) or "keine – verbinden mit: pocketap wifi connect NAME")
    emit(a, {"mode": s["mode"], "lowPower": s["lowPower"], "uplinkOrder": s["uplinkOrder"]}, human)


def cmd_disconnect(api, a):
    s = api("GET", "/api/settings")
    not_tethering(s, "der Stick ist hier immer WLAN-Client")
    roles = s["ifaceRoles"]
    stas = [n for n, r in roles.items() if r["role"] == "sta" and a.iface in (None, n)]
    if not stas:
        raise Fail("Kein WLAN-Anschluss ist mit einem fremden WLAN verbunden")
    apply_roles(api, a, {n: {"role": "off"} if n in stas else r for n, r in roles.items()}, roles)
    emit(a, {"disconnected": stas}, lambda: say(f"Getrennt: {', '.join(stas)} (eigenes WLAN darauf: pocketap role {stas[0]} ap)"))


def cmd_known(api, a):
    known = api("GET", "/api/settings")["knownWifis"]
    if a.action == "add":
        pw = "" if a.open else secret(f"Passwort für „{clean(a.name)}“ (leer = offen)")
        known = [w for w in known if w["ssid"] != a.name] + [{"ssid": a.name, "psk": pw}]
    elif a.action == "forget":
        if a.name not in [w["ssid"] for w in known]:
            raise Fail(f"„{a.name}“ ist nicht gespeichert")
        known = [w for w in known if w["ssid"] != a.name]
    if a.action != "list":
        store(api, "knownWifis", known)
    emit(a, {"knownWifis": known}, lambda: table([[i + 1, w["ssid"], "ja" if w.get("psk") else "offen"] for i, w in enumerate(known)], ["VORRANG", "WLAN", "PASSWORT"]))


# ------------------------------------------------------------------ start, stop, log
def cmd_start(api, a):
    try:
        st = api("GET", "/api/status")["state"]
    except Fail as e:
        if e.code != UNREACHABLE or os.geteuid() != 0 or not shutil.which("systemctl") or not os.path.isdir("/run/systemd/system"):
            raise
        note("Dienst pocketapd wird gestartet …")
        p = subprocess.run(["systemctl", "start", "pocketapd"], capture_output=True, text=True)
        if p.returncode != 0:
            raise Fail(p.stderr.strip() or "systemctl start pocketapd ist fehlgeschlagen", UNREACHABLE)
        st = None
    return wait_state(api, a, "RUNNING", None if st == "RUNNING" else "/api/start")


def cmd_stop(api, a):
    confirm(a, "PocketAP stoppen? Eigenes WLAN, Internet-Weitergabe und Freigaben gehen aus.")
    return wait_state(api, a, "STOPPED", "/api/stop")


def wait_state(api, a, want, url):
    end, asked, st = time.time() + a.timeout, False, {}
    while time.time() < end:
        try:
            st = api("GET", "/api/status")
            if st["state"] == want:
                emit(a, {"state": want}, lambda: say(f"PocketAP: {STATES[want]}"))
                return OK
            if url and not asked:
                api("POST", url, {})
                asked = True
            elif asked and st["state"] == "ERROR":
                raise Fail(st.get("error") or "Fehler beim Starten – siehe: pocketap logs")
        except Fail as e:
            if e.code != UNREACHABLE:
                raise
        time.sleep(0.5)
    raise Fail(f"Dauert zu lange (Zustand: {STATES.get(st.get('state'), 'unbekannt')}) – siehe: pocketap logs", TIMEOUT)


def logs(api):
    return api("GET", "/api/logs")["logs"][::-1]


def new_lines(old, new):
    """Lines of [new] that came after [old] (a list that only keeps the last lines)."""
    if not old:
        return new
    for n in range(min(len(old), len(new)), 0, -1):
        if old[-n:] == new[:n]:
            return new[n:]
    return new


def cmd_logs(api, a):
    lines = logs(api)
    show = lines[-a.lines:] if a.lines else []

    def out(ls):
        for x in ls:
            print(json.dumps({"line": x}, ensure_ascii=False) if a.json else clean(x), flush=True)
    out(show)
    while a.follow:
        time.sleep(a.interval)
        try:
            now = logs(api)
        except Fail as e:
            if e.code != UNREACHABLE:
                raise
            continue   # restart of the service (update): go on when it is back
        out(new_lines(lines, now))
        lines = now


# ------------------------------------------------------------------ update
def cmd_update_check(api, a):
    u = api("POST", "/api/update/check", {})
    emit(a, u, lambda: say(f"Version {u['version']} ist verfügbar – installieren mit: pocketap update install" if u["state"] == "found"
                           else "Die installierte Version ist aktuell."))


def cmd_update_install(api, a):
    old = api("GET", "/api/info")["version"]
    if a.file:
        try:
            n = os.path.getsize(a.file)
            with open(a.file, "rb") as f:
                u = json.loads(api.open("POST", "/api/update/upload", f, size=n, timeout=300).read())
        except OSError as e:
            raise Fail(f"{a.file}: {e.strerror}", USAGE)
        if u.get("kind") == "iphone":
            confirm(a, "Signatur echt. iPhone-Unterstützung installieren? PocketAP läuft dabei weiter.")
            api("POST", "/api/update/install", {"file": True})
            note("Wird installiert (einige Minuten) …")
            end = time.time() + a.timeout
            while time.time() < end:
                time.sleep(1)
                st = api("GET", "/api/update")
                if st.get("state") == "failed":
                    raise Fail(st.get("error") or "Installation fehlgeschlagen")
                if st.get("state") == "done":
                    return emit(a, {"iphone": True, "installed": True}, lambda: say("iPhone-Unterstützung ist installiert"))
            raise Fail("Dauert zu lange – siehe: pocketap logs", TIMEOUT)
        confirm(a, f"Signatur echt. PocketAP {u['version']} installieren? Installiert ist {old}" + (" – die Datei ist ÄLTER." if u["older"] else "."))
        api("POST", "/api/update/install", {"file": True, "older": u["older"]})
    else:
        u = api("POST", "/api/update/check", {})
        if u["state"] != "found":
            emit(a, {"version": old, "installed": False}, lambda: say("Die installierte Version ist aktuell."))
            return OK
        confirm(a, f"PocketAP {u['version']} installieren? Installiert ist {old}.")
        api("POST", "/api/update/install", {})
    note("Wird installiert, PocketAP startet neu …")
    end, gone = time.time() + a.timeout, False
    while time.time() < end:
        time.sleep(1)
        try:
            st = api("GET", "/api/update")
            if st.get("state") == "failed":
                raise Fail(f"Update fehlgeschlagen: {st.get('error')}")
            v = api("GET", "/api/info")["version"]
            if v == u["version"] and (gone or v != old or st.get("state") == "idle"):
                emit(a, {"version": v, "installed": True}, lambda: say(f"PocketAP {v} ist installiert"))
                return OK
        except Fail as e:
            if e.code != UNREACHABLE:
                raise
            gone = True
    raise Fail("Dauert zu lange – siehe: journalctl -u 'pocketap-update-*'", TIMEOUT)


# ------------------------------------------------------------------ settings
def parse_value(old, text):
    """The text of the command line in the type the setting has."""
    if isinstance(old, bool):
        if text.lower() in ("true", "on", "ja", "yes", "1", "an", "ein"):
            return True
        if text.lower() in ("false", "off", "nein", "no", "0", "aus"):
            return False
        raise Fail("Wert muss on oder off sein", USAGE)
    try:
        if isinstance(old, int):
            return int(text)
        if isinstance(old, (list, dict)):
            return json.loads(text)
    except ValueError:
        raise Fail("Wert muss eine Zahl sein" if isinstance(old, int) else "Wert muss JSON sein", USAGE)
    return text


def has_secret(x):
    if isinstance(x, dict):
        return any(k in SECRET and v or has_secret(v) for k, v in x.items())
    return isinstance(x, list) and any(has_secret(v) for v in x)


def store(api, key, value):
    r = api("POST", "/api/settings", {key: value})
    if r["settings"].get(key) != value:
        raise Fail(f"{key}: Wert abgelehnt")
    return r


def cmd_settings_get(api, a):
    s = api("GET", "/api/settings")
    if a.key and a.key not in s:
        raise Fail(f"Einstellung {a.key} gibt es nicht (alle: pocketap settings get)", USAGE)
    d = {a.key: s[a.key]} if a.key else s
    m = mask(d, a.show_secrets)
    fmt = lambda v: ("on" if v else "off") if isinstance(v, bool) else json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
    emit(a, d, lambda: say(fmt(m[a.key])) if a.key else [say(f"{k} = {fmt(v)}") for k, v in sorted(m.items())])


def cmd_settings_set(api, a):
    s = api("GET", "/api/settings")
    if a.key not in s or a.key == "users":
        raise Fail(f"Einstellung {a.key} gibt es nicht" + (" – Benutzer: pocketap users" if a.key == "users" else ""), USAGE)
    if a.key in SECRET:
        if a.value is not None:
            raise Fail("Passwörter nie als Argument angeben (sichtbar in Prozessliste und Verlauf): Wert weglassen, er wird abgefragt", USAGE)
        v = secret(f"{a.key}", confirm=True)
    else:
        if a.value is None:
            raise Fail("Wert fehlt", USAGE)
        v = parse_value(s[a.key], sys.stdin.read() if a.value == "-" else a.value)
        if a.value != "-" and has_secret(v):
            raise Fail("Der Wert enthält ein Passwort: über die Standardeingabe übergeben (Wert „-“)", USAGE)
    r = store(api, a.key, v)
    emit(a, {"key": a.key, "changed": a.key in r["changed"]}, lambda: say(f"{a.key}: " + ("gespeichert" if a.key in r["changed"] else "unverändert")))


# ------------------------------------------------------------------ the other pages of the web GUI
def cmd_devices(api, a):
    if a.scan:
        api("POST", "/api/devices/scan", {})
        note("Suche läuft …")
        time.sleep(1)
        end = time.time() + 120
        while api("GET", "/api/devices").get("progress", -1) >= 0 and time.time() < end:
            time.sleep(1)
    d = api("GET", "/api/devices")
    name = lambda h: next((h[k] for k in ("dhcpName", "mdns", "netbios", "hostname") if h.get(k)), "") or (h.get("upnp") or {}).get("name", "")
    emit(a, d, lambda: table([[h.get("ip"), h.get("mac"), h.get("iface"), name(h), h.get("vendor")] for h in d.get("hosts", [])],
                             ["ADRESSE", "MAC", "ANSCHLUSS", "NAME", "HERSTELLER"]))


def cmd_wol(api, a):
    emit(a, api("POST", "/api/devices/wol", {"mac": a.mac, "iface": a.iface or ""}), lambda: say("Weckruf gesendet"))


def cmd_sites(api, a):
    if a.action == "load":
        r = api("POST", "/api/sites/activate", {"name": a.name})["settings"]
    elif a.action == "delete":
        r = api("DELETE", "/api/sites", query={"name": a.name})["settings"]
    else:
        r = api("GET", "/api/settings")
    emit(a, {"site": r["site"], "sites": r["sites"]}, lambda: [say(("* " if x["name"] == r["site"] else "  ") + x["name"]) for x in r["sites"]] or note("Keine Standorte gespeichert"))


def cmd_setup(api, a):
    d = api("GET", "/api/setup")
    if not a.apply:
        return emit(a, d, lambda: ([say(f"{n}: {ROLES.get(r['role'], r['role'])} – {d['reasons'].get(n, '')}") for n, r in d["suggestion"].items()],
                                   note("Übernehmen mit: pocketap setup --apply --name NAME")))
    api("POST", "/api/setup", {"name": a.name, "roles": d["suggestion"], "nat": d["nat"], "remember": True})
    emit(a, {"name": a.name, "roles": d["suggestion"]}, lambda: say(f"Standort „{a.name}“ eingerichtet"))


def cmd_users(api, a):
    if a.action in ("add", "passwd"):
        have = [u["name"] for u in api("GET", "/api/users")["users"]]
        if (a.name in have) == (a.action == "add"):
            raise Fail(f"Benutzer {a.name} gibt es " + ("schon" if a.action == "add" else "nicht"))
        body = {"name": a.name, "password": secret(f"Passwort für {a.name} (min. 8 Zeichen)", confirm=True)}
        if not body["password"]:
            raise Fail("Kein Passwort eingegeben")
        if getattr(a, "display", None):
            body["display"] = a.display
        d = api("POST", "/api/users", body)
    elif a.action == "delete":
        confirm(a, f"Benutzer {a.name} löschen?")
        d = api("DELETE", "/api/users", query={"name": a.name})
    else:
        d = api("GET", "/api/users")
    emit(a, d, lambda: table([[u["name"], u.get("display"), u.get("address")] for u in d["users"]], ["BENUTZER", "ANZEIGENAME", "LXMF-ADRESSE"]))


def cmd_security(api, a):
    if a.check:
        api("POST", "/api/netcheck", {})
        note("Prüfe das Netz (bis 30 Sekunden) …")
        time.sleep(1)
        end = time.time() + 60
        while api("GET", "/api/netcheck").get("running") and time.time() < end:
            time.sleep(1)
    d = api("GET", "/api/netcheck")

    def human():
        r = d.get("risk")
        if not r:
            return say("Noch nicht geprüft (pocketap security --check)")
        say(f"Risiko: {r['label']} (Stufe {r['stage']} von 4) – {r['text']}")
        for i in d["items"]:
            say({"ok": "[ok]", "info": "[i] ", "warn": "[!] ", "bad": "[X] "}[i["level"]], i["title"] + (f": {i['text']}" if i["text"] else ""))
        say("Empfehlung:", ", ".join(f"{x['id']} {x['need']}" for x in r["advice"]))
    emit(a, d, human)


def cmd_internet(api, a):
    n = api("POST", "/api/internet/check", {})
    emit(a, n, lambda: say({"online": "Internet erreichbar", "captive": f"Anmeldung nötig: {n.get('portal')}", "offline": "Kein Internet"}.get(n["state"], n["state"])))
    return OK if n["state"] == "online" else FAILED


def cmd_login(api, a):
    """WLAN with a login page: the PC on the USB cable gets the router, then the user opens the page himself."""
    st = api("GET", "/api/status")
    if (st.get("net") or {}).get("state") != "captive":
        emit(a, {"state": st["net"]["state"]}, lambda: say("Keine Anmeldung nötig"))
        return OK
    r = api("POST", "/api/login/page", {})
    end = time.time() + 20
    while not api("GET", "/api/login/page")["ready"] and time.time() < end:
        time.sleep(0.5)
    emit(a, r, lambda: say(f"Jetzt im Browser öffnen: {r['url']} (nicht https) und die Nutzung bestätigen.\n"
                           "Der PC am USB-Kabel bekommt dafür 10 Minuten lang das Netz; bis er es merkt, kann es 1 Minute dauern."))


def cmd_vpn(api, a):
    if a.action == "import":
        try:
            with open(a.file) as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            raise Fail(f"{a.file}: {e}", USAGE)
        kind = "openvpn" if a.file.endswith(".ovpn") else "wireguard"
        api("POST", "/api/vpn/config", {"type": kind, "text": text})
        store(api, "vpnType", kind)
        d = {"type": kind, "imported": True}
        return emit(a, d, lambda: say(f"{kind}-Datei übernommen – einschalten mit: pocketap vpn on"))
    if a.action in ("on", "off"):
        store(api, "vpnEnabled", a.action == "on")
    s, st = api("GET", "/api/settings"), api("GET", "/api/status")
    emit(a, {"enabled": s["vpnEnabled"], "type": s["vpnType"], "killSwitch": s["vpnKill"], "status": st.get("vpn")},
         lambda: say(f"VPN {'an' if s['vpnEnabled'] else 'aus'} ({s['vpnType']}), Kill-Switch {'an' if s['vpnKill'] else 'aus'}", (st.get("vpn") or {}).get("state", "")))


def cmd_travel(api, a):
    d = api("GET", "/api/travel")
    if a.what == "packages":
        if a.install:
            api("POST", "/api/packages/install", {"name": a.install})
            return emit(a, {"installing": a.install}, lambda: say(f"{a.install} wird installiert (dauert einige Minuten)"))
        return emit(a, d["tools"], lambda: table([[k, "ja" if v else "nein"] for k, v in d["tools"].items()], ["PROGRAMM", "INSTALLIERT"]))
    u = d["usage"]
    emit(a, u, lambda: (say(f"Heute {size(u['total']['day'])}, diesen Monat {size(u['total']['month'])}"),
                        table([[x["mac"], x["name"], size(x["day"]), size(x["month"])] for x in u["devices"]], ["MAC", "NAME", "HEUTE", "MONAT"])))


def cmd_hardware(api, a):
    d = api("GET", "/api/hardware")

    def human():
        say("Gerät:   ", d["board"].get("model"), "·", d["board"].get("os"))
        say("Prozessor:", f"{d['cpu'].get('usage') if d['cpu'].get('usage') is not None else '–'} % Last")
        m = d["mem"]
        say("Speicher:", f"{size(m['total'] - m['available'])} von {size(m['total'])} belegt")
        for x in d["disk"]:
            say(f"{x['label']}:", f"{size(x['free'])} frei von {size(x['total'])}")
        for t in d.get("temps") or []:
            say(f"{t.get('name', 'Temperatur')}:", t["c"], "°C")
        for p in d.get("usbProblems") or []:
            say(f"{p['title']}: {p['text']}")
    emit(a, d, human)


def cmd_speed(api, a):
    note("Messe das Internet von PocketAP (etwa 20 Sekunden) …")
    d = api("POST", "/api/speed/internet", {}, timeout=180)
    emit(a, d, lambda: say(f"Download {d.get('down')} Mbit/s, Upload {d.get('up')} Mbit/s, Antwortzeit {d.get('ping')} ms"))


def cmd_mesh(api, a):
    if a.action == "send":
        d = api("POST", "/api/mesh/send", {"to": a.to, "content": " ".join(a.text)})
        return emit(a, d, lambda: say("Gesendet"))
    if a.action == "announce":
        return emit(a, api("POST", "/api/mesh/announce", {}), lambda: say("Angekündigt"))
    if a.action == "messages":
        d = api("GET", "/api/mesh/messages", query={"peer": a.to})
        return emit(a, d, lambda: [say(("> " if m["dir"] == "out" else "< ") + m["content"]) for m in d["messages"]])
    if a.action in ("peers", "chats"):
        key = {"peers": "peers", "chats": "conversations"}[a.action]
        d = api("GET", f"/api/mesh/{key}")
        return emit(a, d, lambda: table([[p.get("hash") or p.get("peer"), p.get("name")] for p in d[key]], ["ADRESSE", "NAME"]))
    d = api("GET", "/api/mesh/status")
    emit(a, d, lambda: say("Reticulum", "läuft" if d.get("running") else "aus", d.get("address", "")))


def cmd_files(api, a):
    path = a.path or ""
    if a.action == "get":
        dst = a.dest or os.path.basename(path)
        r = api.open("GET", f"/api/file?path={q(path)}", timeout=600)
        with open(dst, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 18)
        return emit(a, {"saved": dst}, lambda: say(f"Gespeichert: {dst}"))
    if a.action == "put":
        dst = (a.dest + "/" if a.dest else "") + os.path.basename(path)
        try:
            with open(path, "rb") as f:
                api.open("PUT", f"/api/file?path={q(dst)}", f, size=os.path.getsize(path), timeout=600).read()
        except OSError as e:
            raise Fail(f"{path}: {e.strerror}", USAGE)
        return emit(a, {"uploaded": dst}, lambda: say(f"In der Freigabe: {dst}"))
    if a.action == "rm":
        confirm(a, f"„{path}“ aus der Freigabe löschen?")
        return emit(a, api("DELETE", f"/api/file?path={q(path)}"), lambda: say("Gelöscht"))
    if a.action == "mkdir":
        return emit(a, api("POST", f"/api/mkdir?path={q(path)}", {}), lambda: say("Angelegt"))
    d = api("GET", f"/api/files?path={q(path)}")
    emit(a, d, lambda: table([[f["name"] + ("/" if f["dir"] else ""), "" if f["dir"] else size(f["size"])] for f in d["files"]], ["NAME", "GRÖSSE"]))


def cmd_backup(api, a):
    data = api.open("GET", "/api/backup").read()
    try:
        fd = os.open(a.file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # contains passwords
    except OSError as e:
        raise Fail(f"{a.file}: {e.strerror}", USAGE)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    emit(a, {"file": a.file}, lambda: say(f"Gesichert: {a.file} (enthält Passwörter)"))


def cmd_restore(api, a):
    try:
        with open(a.file) as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise Fail(f"{a.file}: {e}", USAGE)
    confirm(a, "Sicherung einspielen? Die jetzigen Einstellungen werden ersetzt, PocketAP startet neu.")
    d = api("POST", "/api/restore", data)
    emit(a, d, lambda: say(f"Eingespielt ({len(d['changed'])} Einstellungen), PocketAP startet neu"))


def cmd_reset(api, a):
    confirm(a, "ALLES auf Werkseinstellung? Neue WLAN- und Freigabe-Passwörter, Benutzer und VPN gelöscht (Admin-Passwort bleibt).")
    emit(a, api("POST", "/api/reset", {"confirm": "RESET"}), lambda: say("Zurückgesetzt, PocketAP startet neu"))


def cmd_notify(api, a):
    d = api("POST", "/api/notify/test", {})
    emit(a, d, lambda: say("Gesendet" if d.get("ok") else "Senden fehlgeschlagen"))
    return OK if d.get("ok") else FAILED


def cmd_api(api, a):
    body = json.loads(sys.stdin.read() or "{}") if a.stdin else None if a.method == "GET" else {}
    print(json.dumps(mask(api(a.method, a.path, body), a.show_secrets), ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ command line
def parser():
    top = argparse.ArgumentParser(add_help=False)
    top.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Ausgabe als JSON für Skripte")
    top.add_argument("--compact", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    top.add_argument("--socket", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    ask = argparse.ArgumentParser(add_help=False)
    ask.add_argument("-y", "--yes", action="store_true", help="Rückfragen mit Ja beantworten")
    shows = argparse.ArgumentParser(add_help=False)
    shows.add_argument("--show-secrets", action="store_true", help="Passwörter im Klartext ausgeben")

    p = argparse.ArgumentParser(prog="pocketap", parents=[top], formatter_class=argparse.RawDescriptionHelpFormatter,
                                description="PocketAP im Terminal bedienen – alle Funktionen des Web-GUI, auch über SSH und serielle Konsole.",
                                epilog="Hilfe zu einem Befehl: pocketap BEFEHL --help\nExit-Codes: 0 ok · 1 abgelehnt/fehlgeschlagen · 2 falscher Aufruf · "
                                       "3 Dienst nicht erreichbar · 4 WLAN-Passwort falsch · 5 Zeitüberschreitung")
    sub = p.add_subparsers(dest="cmd", metavar="BEFEHL", required=True)

    def add(where, name, fn, text, *parents, more=None):
        c = where.add_parser(name, help=text, description=text + (f"\n\n{more}" if more else ""), parents=[top, *parents],
                             formatter_class=argparse.RawDescriptionHelpFormatter)
        if fn:
            c.set_defaults(fn=fn)
        return c

    def group(name, text):
        return add(sub, name, None, text).add_subparsers(dest="action", metavar="AKTION", required=True)

    add(sub, "status", cmd_status, "Zustand, Internet, eigenes WLAN, Adressen", shows, more="Exit-Code 0, wenn PocketAP läuft, sonst 1.")
    add(sub, "ports", cmd_ports, "Anschlüsse mit Rolle, Adresse und Zustand", shows)
    c = add(sub, "role", cmd_role, "Einem Anschluss eine Aufgabe geben", ask, more="\n".join(f"  {k:5} {v}" for k, v in ROLES.items()))
    c.add_argument("port", metavar="ANSCHLUSS", help="z. B. eth0, usb0, wlan0 (siehe: pocketap ports)")
    c.add_argument("role", choices=list(ROLES), help="Aufgabe")
    c.add_argument("--ip", help="nur lan: Adresse von PocketAP, z. B. 10.10.0.1/24 (sonst automatisch)")
    c.add_argument("--ssid", help="nur sta: Name des WLANs (Passwort wird abgefragt)")
    c.add_argument("--timeout", type=int, default=45, metavar="S", help="nur sta: Sekunden bis zum Aufgeben (45)")

    c = add(sub, "mode", cmd_mode, "Betriebsart zeigen oder wählen",
            more="  normal  jeder Anschluss mit seiner Rolle (pocketap role)\n  tether  WLAN → USB: der WLAN-Stick holt das Internet für den PC am USB-Kabel")
    c.add_argument("mode", nargs="?", choices=["normal", "tether"], metavar="normal|tether")
    c.add_argument("--order", metavar="LISTE", help="Reihenfolge der Internetquellen, z. B. handy,wlan,kabel (fällt eine aus, übernimmt die nächste)")
    c.add_argument("--low-power", choices=["on", "off"], help="nur tether: Strom sparen (aus, wenn das Board ein eigenes Netzteil hat)")

    w = group("wifi", "WLANs suchen und verbinden")
    c = add(w, "scan", cmd_scan, "WLANs in Reichweite suchen", ask)
    c.add_argument("--iface", help="WLAN-Anschluss (sonst automatisch)")
    c = add(w, "connect", cmd_connect, "Mit einem WLAN verbinden (Internet holen)", ask,
            more="Das Passwort wird unsichtbar abgefragt; in Skripten als eine Zeile auf der Standardeingabe.\nExit-Code 4: Passwort falsch, 5: nicht gefunden.")
    c.add_argument("name", metavar="SSID", help="Name des WLANs")
    c.add_argument("--iface", help="WLAN-Anschluss (sonst automatisch)")
    c.add_argument("--open", action="store_true", help="offenes WLAN ohne Passwort")
    c.add_argument("--ask", action="store_true", help="Passwort neu eingeben, auch wenn eines gespeichert ist")
    c.add_argument("--timeout", type=int, default=45, metavar="S", help="Sekunden bis zum Aufgeben (45)")
    c = add(w, "disconnect", cmd_disconnect, "Vom fremden WLAN trennen")
    c.add_argument("--iface", help="nur dieser WLAN-Anschluss")
    c = add(w, "known", cmd_known, "Gespeicherte WLANs zeigen", shows)
    c.set_defaults(action="list")
    c = add(w, "add", cmd_known, "WLAN speichern, ohne jetzt zu verbinden")
    c.add_argument("name", metavar="SSID")
    c.add_argument("--open", action="store_true", help="offenes WLAN ohne Passwort")
    c.set_defaults(action="add")
    c = add(w, "forget", cmd_known, "Gespeichertes WLAN löschen")
    c.add_argument("name", metavar="SSID")
    c.set_defaults(action="forget")

    c = add(sub, "start", cmd_start, "PocketAP starten (auch den Dienst, wenn er nicht läuft)")
    c.add_argument("--timeout", type=int, default=60, metavar="S", help="Sekunden bis zum Aufgeben (60)")
    c = add(sub, "stop", cmd_stop, "PocketAP stoppen (der Dienst und das Web-GUI bleiben)", ask)
    c.add_argument("--timeout", type=int, default=60, metavar="S", help="Sekunden bis zum Aufgeben (60)")
    c = add(sub, "logs", cmd_logs, "Meldungen von PocketAP")
    c.add_argument("-f", "--follow", action="store_true", help="laufend neue Meldungen zeigen (Ende mit Strg+C)")
    c.add_argument("-n", "--lines", type=int, default=50, metavar="N", help="Anzahl Zeilen (50)")
    c.add_argument("--interval", type=float, default=1.0, help=argparse.SUPPRESS)

    u = group("update", "Nach Updates suchen und installieren")
    add(u, "check", cmd_update_check, "Im Internet nach einer neuen Version suchen")
    c = add(u, "install", cmd_update_install, "Update installieren: aus dem Internet oder ohne Internet aus einer .deb-Datei", ask,
            more="Bei einer Datei wird die Signatur geprüft, fremde oder veränderte Pakete werden abgelehnt.")
    c.add_argument("file", nargs="?", metavar="DATEI.deb")
    c.add_argument("--timeout", type=int, default=600, metavar="S", help="Sekunden bis zum Aufgeben (600)")

    s = group("settings", "Alle Einstellungen lesen und ändern")
    c = add(s, "get", cmd_settings_get, "Eine oder alle Einstellungen zeigen", shows)
    c.add_argument("key", nargs="?", metavar="NAME")
    c = add(s, "set", cmd_settings_set, "Eine Einstellung ändern",
            more="Schalter: on/off. Listen als JSON, mit „-“ von der Standardeingabe.\nPasswörter (z. B. passphrase, adminPassword): Wert weglassen, er wird unsichtbar abgefragt.")
    c.add_argument("key", metavar="NAME")
    c.add_argument("value", nargs="?", metavar="WERT")

    c = add(sub, "devices", cmd_devices, "Geräte in den Netzen")
    c.add_argument("--scan", action="store_true", help="vorher neu suchen")
    c = add(sub, "wol", cmd_wol, "Gerät aufwecken (Wake-on-LAN)")
    c.add_argument("mac", metavar="MAC")
    c.add_argument("--iface", help="Anschluss")
    g = group("sites", "Standorte (gespeicherte Anschluss-Rollen)")
    add(g, "list", cmd_sites, "Standorte zeigen", shows)
    for n, t in (("load", "Standort laden"), ("delete", "Standort löschen")):
        add(g, n, cmd_sites, t).add_argument("name", metavar="NAME")
    c = add(sub, "setup", cmd_setup, "Einrichtungs-Vorschlag zeigen oder übernehmen", shows)
    c.add_argument("--apply", action="store_true", help="Vorschlag übernehmen und als Standort speichern")
    c.add_argument("--name", default="Standort", help="Name des Standorts")
    g = group("users", "Benutzer für Dateien und Chat")
    add(g, "list", cmd_users, "Benutzer zeigen")
    c = add(g, "add", cmd_users, "Benutzer anlegen (Passwort wird abgefragt)")
    c.add_argument("name", metavar="NAME")
    c.add_argument("--display", help="Anzeigename, z. B. \"Max Mustermann\"")
    add(g, "passwd", cmd_users, "Passwort eines Benutzers ändern").add_argument("name", metavar="NAME")
    add(g, "delete", cmd_users, "Benutzer löschen", ask).add_argument("name", metavar="NAME")
    c = add(sub, "security", cmd_security, "Sicherheit des verbundenen Netzes mit Risiko-Stufe")
    c.add_argument("--check", action="store_true", help="jetzt neu prüfen")
    add(sub, "internet", cmd_internet, "Internet jetzt prüfen (Login-Seite?)", more="Exit-Code 0 nur, wenn das Internet erreichbar ist.")
    add(sub, "login", cmd_login, "WLAN mit Anmeldeseite: Anmeldung am PC ermöglichen und Adresse zeigen")
    g = group("vpn", "VPN (WireGuard, OpenVPN)")
    for n, t in (("status", "Zustand"), ("on", "Einschalten"), ("off", "Ausschalten")):
        add(g, n, cmd_vpn, t)
    add(g, "import", cmd_vpn, "Datei des VPN-Anbieters übernehmen").add_argument("file", metavar="DATEI", help=".conf (WireGuard) oder .ovpn")
    c = add(sub, "packages", cmd_travel, "Zusatzprogramme zeigen oder installieren")
    c.add_argument("--install", metavar="NAME", help="dieses Programm installieren")
    c.set_defaults(what="packages")
    add(sub, "usage", cmd_travel, "Datenverbrauch").set_defaults(what="usage")
    add(sub, "hardware", cmd_hardware, "Prozessor, Speicher, Temperatur, Strom")
    add(sub, "speed", cmd_speed, "Internet-Geschwindigkeit messen")
    g = group("mesh", "Reticulum und LXMF-Nachrichten")
    for n, t in (("status", "Zustand"), ("peers", "Gehörte Teilnehmer"), ("chats", "Unterhaltungen"), ("announce", "Sich ankündigen")):
        add(g, n, cmd_mesh, t)
    add(g, "messages", cmd_mesh, "Nachrichten mit einem Teilnehmer").add_argument("to", metavar="ADRESSE")
    c = add(g, "send", cmd_mesh, "Nachricht senden")
    c.add_argument("to", metavar="ADRESSE")
    c.add_argument("text", nargs="+", metavar="TEXT")
    g = group("files", "Dateien der Freigabe")
    add(g, "ls", cmd_files, "Ordner zeigen").add_argument("path", nargs="?", metavar="ORDNER")
    for n, t, x, y in (("get", "Datei holen", "DATEI", "ZIEL"), ("put", "Datei hineinlegen", "DATEI", "ORDNER")):
        c = add(g, n, cmd_files, t)
        c.add_argument("path", metavar=x)
        c.add_argument("dest", nargs="?", metavar=y)
    add(g, "rm", cmd_files, "Datei oder Ordner löschen", ask).add_argument("path", metavar="DATEI")
    add(g, "mkdir", cmd_files, "Ordner anlegen").add_argument("path", metavar="ORDNER")
    add(sub, "backup", cmd_backup, "Alle Einstellungen in eine Datei sichern").add_argument("file", metavar="DATEI")
    add(sub, "restore", cmd_restore, "Sicherung einspielen", ask).add_argument("file", metavar="DATEI")
    add(sub, "reset", cmd_reset, "Werkseinstellungen", ask)
    add(sub, "notify-test", cmd_notify, "Test-Nachricht aufs Handy (ntfy)")
    c = add(sub, "api", cmd_api, "Beliebiger Aufruf der Web-API (docs/WEB-API.md)", shows)
    c.add_argument("method", choices=["GET", "POST", "DELETE"])
    c.add_argument("path", metavar="PFAD", help="z. B. /api/status")
    c.add_argument("--stdin", action="store_true", help="Inhalt (JSON) von der Standardeingabe")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    for k, v in (("json", False), ("compact", False), ("socket", SOCKET), ("yes", False)):
        if not hasattr(a, k):
            setattr(a, k, v)
    try:
        return a.fn(Api(a.socket), a) or OK
    except Fail as e:
        if a.json:
            print(json.dumps({"error": str(e), "code": e.code}, ensure_ascii=False), flush=True)
        note(f"pocketap: {e}")
        return e.code
    except (KeyError, TypeError, AttributeError) as e:
        note(f"pocketap: unerwartete Antwort des Dienstes ({type(e).__name__}: {e}) – laufen Dienst und Befehl in derselben Version?")
        return FAILED
    except KeyboardInterrupt:
        print()
        return OK if getattr(a, "follow", False) else 130
    except BrokenPipeError:   # pocketap logs | head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return OK


def run():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(errors="replace")   # serial console without UTF-8
    sys.exit(main())


if __name__ == "__main__":
    run()
