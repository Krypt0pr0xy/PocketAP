"""Web GUI and JSON API. The same API is offered by the Android app, so one web GUI serves both.

Roles: "admin" (user admin + admin password) sees everything; "user" (accounts made by the admin)
the shared folder and an own LXMF address with own chats; "files" (share user, or everyone when
web login is off) only the file manager. Mutating requests need the header X-PocketAP: 1
(no cross-site forms) and the session cookie is SameSite=Strict.
"""
import hmac
import ipaddress
import json
import mimetypes
import os
import secrets
import shutil
import socket
import struct
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, discover, hwinfo, netinfo, scan, settings, travel

SESSION_TTL = 7 * 24 * 3600


_SPEED_BUF = os.urandom(1024 * 1024)
# the chat port: these endpoints and files only
CHAT_API = {"api_get_info", "api_get_me", "api_post_login", "api_post_logout", "api_post_chat_signup", "api_post_me_password",
            "api_get_mesh_status", "api_get_mesh_conversations", "api_get_mesh_messages", "api_get_mesh_peers",
            "api_post_mesh_send", "api_post_mesh_announce"}
CHAT_FILES = {"chat.html", "chat.js", "style.css", "themes.js", "icons.js", "password.js", "icon.svg", "chat.webmanifest",
              "img/apple-touch-icon.png", "img/icon-192.png", "img/icon-512.png", "img/maskable-512.png"}
mimetypes.add_type("application/manifest+json", ".webmanifest")
_SPEED_LOCK = threading.Lock()


class Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        """Browsers that close a connection (tab closed, speed test stopped) are no error for the log."""
        import sys
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)

    control = False   # local socket of the command line (ControlServer)
    tls = None   # ssl.SSLContext: HTTPS (the handshake runs in the request thread, not in the accept loop)

    def finish_request(self, request, client_address):
        if self.tls is not None:
            request.settimeout(15)
            try:
                request = self.tls.wrap_socket(request, server_side=True)
            except (OSError, ValueError):
                return
            request.settimeout(None)
        super().finish_request(request, client_address)

    def shutdown_request(self, request):
        try:
            super().shutdown_request(request)
        except OSError:
            pass

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)  # IPv4 and IPv6
        except OSError:
            pass
        super().server_bind()


def serve(daemon, port, host="::", chat=False, tls=None, sessions=None):
    """[chat]: the separate chat web GUI (own port, own sessions, only login and the Reticulum chat).
    [tls]: (cert, key) for HTTPS; [sessions]: shared with the HTTP server (one login for both)."""
    srv = Server((host, port), Handler)
    if tls:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(*tls)
        srv.tls = ctx
    srv.d = daemon
    srv.sessions = {} if sessions is None else sessions
    srv.chat = chat
    srv.cookie = "pachat" if chat else "pa"   # cookies do not tell ports apart
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class ControlServer(Server):
    """The same API on a local socket for the command "pocketap": works without network, port and firewall.
    No login, but only root (and the user the daemon itself runs as) gets through."""
    address_family = socket.AF_UNIX
    control = True

    def server_bind(self):
        path = self.server_address
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        old = os.umask(0o177)
        try:
            self.socket.bind(path)
        finally:
            os.umask(old)
        self.server_name, self.server_port = "pocketap", 0

    def get_request(self):
        request, _ = super().get_request()
        return request, ("127.0.0.1", 0)

    def verify_request(self, request, client_address):
        cred = request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", cred)[1] in (0, os.geteuid())


def serve_control(daemon, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    srv = ControlServer(path, Handler)
    srv.d, srv.sessions, srv.chat, srv.cookie = daemon, {}, False, "pa"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class Handler(BaseHTTPRequestHandler):
    server_version = "PocketAP"
    protocol_version = "HTTP/1.1"
    STREAM_BODY = {"api_put_file", "api_post_speed_up", "api_post_update_upload"}   # read self.rfile themselves

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------ plumbing
    @property
    def d(self):
        return self.server.d

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ApiError(413, "zu gross")
        raw = self.rfile.read(n) if n else b""
        self._consumed = True
        try:
            return json.loads(raw or b"{}")
        except ValueError:
            raise ApiError(400, "kein JSON")

    def _query(self):
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}

    def _session(self):
        """(role, user) of the request; user is "" for admin and the share user."""
        if self.server.control:
            return "admin", ""
        c = self.headers.get("Cookie", "")
        for part in c.split(";"):
            k, _, v = part.strip().partition("=")
            if k == self.server.cookie:
                sess = self.server.sessions.get(v)
                if sess and sess[1] > time.time():
                    if sess[0] == "user" and not any(u["name"] == sess[2] for u in self.d.s.users()):
                        self.server.sessions.pop(v, None)  # user was deleted
                        continue
                    return sess[0], sess[2]
        if not self.d.s["webAuth"] and not self.server.chat:
            return "files", ""
        return None, ""

    def _role(self):
        return self._session()[0]

    def _need(self, role):
        """role "admin": only admin; "user": admin or user; "files": everyone logged in."""
        r = self._role()
        if r == "admin" or (role == "user" and r == "user") or (role == "files" and r in ("files", "user")):
            return r
        raise ApiError(401, "Anmeldung nötig")

    def _drop_sessions(self, user):
        for k in [k for k, v in self.server.sessions.items() if v[0] == "user" and v[2] == user]:
            self.server.sessions.pop(k, None)

    def _mutating(self):
        if self.headers.get("X-PocketAP") != "1":
            raise ApiError(403, "Header X-PocketAP fehlt")

    def _client_ip(self):
        ip = self.client_address[0]
        return ip[7:] if ip.startswith("::ffff:") else ip

    def _from_pocket_net(self):
        """Client sits in a network of PocketAP (own WLAN, LAN, USB) or on the device itself – not in the uplink."""
        try:
            ip = ipaddress.ip_address(self._client_ip().split("%")[0])
        except ValueError:
            return False
        if ip.is_loopback:
            return True
        nets = [n.network for n in getattr(self.d.ap, "nets", [])]
        nets += [ipaddress.ip_network(f"{n.ula}::/64") for n in getattr(self.d.ap, "nets", []) if getattr(n, "ula", None)]
        return any(ip.version == n.version and ip in n for n in nets)

    # ------------------------------------------------------------ dispatch
    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method):
        path = urllib.parse.urlsplit(self.path).path
        self._consumed = method == "GET"
        try:
            if path.startswith("/api/"):
                if method != "GET":
                    self._mutating()
                fn = getattr(self, "api_" + method.lower() + "_" + path[5:].replace("/", "_").replace("-", "_"), None)
                if fn is not None and self.server.chat and fn.__name__ not in CHAT_API:
                    fn = None   # the chat port offers nothing but the chat
                if fn is None:
                    raise ApiError(404, "unbekannt")
                self._consumed = self._consumed or fn.__name__ in self.STREAM_BODY
                res = fn()
                if res is not None:
                    self._send(200, res)
            else:
                self._static(path)
        except ApiError as e:
            self._send(e.code, {"error": str(e)})
        except (ValueError, LookupError) as e:
            self._send(400, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # keep the server alive, report the error
            self.d.log(f"Web: {type(e).__name__}: {e}")
            self._send(500, {"error": str(e)})
        finally:
            # a request body nobody read would be taken as the start of the next request on this
            # keep-alive connection ("{}GET ..."): close the connection instead
            if not getattr(self, "_consumed", True) and int(self.headers.get("Content-Length") or 0) > 0:
                self.close_connection = True

    def _static(self, path):
        root = os.path.realpath(self.d.webui)
        page = "chat.html" if self.server.chat else "index.html"
        rel = path.lstrip("/") or page
        if self.server.chat and rel not in CHAT_FILES:
            rel = page
        f = os.path.realpath(os.path.join(root, rel))
        if not f.startswith(root + os.sep) or not os.path.isfile(f):
            f = os.path.join(root, page)  # single page app
        with open(f, "rb") as fh:
            body = fh.read()
        ctype = mimetypes.guess_type(f)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml", "application/manifest+json"):
            ctype += "; charset=utf-8"
        self._send(200, body, ctype, {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'"})

    # ------------------------------------------------------------ session
    def api_get_info(self):
        return {"platform": "linux", "version": VERSION, "name": "PocketAP",
                "features": {"ap": True, "nat": True, "smb": True, "rtl": True, "mesh": True, "dnsFilter": True,
                             "proxy": False, "update": True, "scan": True, "devmap": True, "sta": True, "sites": True,
                             "speedtest": True, "hardware": True, "travel": True}}

    def api_get_me(self):
        s = self.d.s.get()
        role, user = self._session()
        me = {"role": role, "user": user or ("admin" if role == "admin" else ""),
              "webAuth": s["webAuth"], "theme": s["theme"], "themeMode": s["themeMode"]}
        if self.server.chat:
            me.update(chat=True, signup=s["chatSignup"], node=s["rnsDisplayName"],
                      display=next((u.get("display") or u["name"] for u in self.d.s.users() if u["name"] == user), s["rnsDisplayName"]))
        return me

    def api_post_login(self):
        j = self._json()
        s = self.d.s.get()
        user, pw = str(j.get("user", "")), str(j.get("password", ""))
        role, name = None, ""
        if user == "admin" and hmac.compare_digest(pw, s["adminPassword"]):
            role = "admin"
        elif self.d.s.check_user(user, pw):
            if not self.server.chat and any(u["name"] == user and u.get("chatOnly") for u in self.d.s.users()):
                raise ApiError(403, f"Dieses Konto ist nur für den Chat (Port {s['chatPort']})")
            role, name = "user", user
        elif user == s["smbUser"] and hmac.compare_digest(pw, s["smbPassword"]) and not self.server.chat:
            role = "files"
        if not role:
            time.sleep(1)
            self.d.log(f"Web-Anmeldung fehlgeschlagen von {self._client_ip()}")
            raise ApiError(401, "Benutzer oder Passwort falsch")
        self._login(role, name)

    def _login(self, role, name):
        tok = secrets.token_urlsafe(24)
        now = time.time()
        for k in [k for k, v in self.server.sessions.items() if v[1] < now]:
            del self.server.sessions[k]
        self.server.sessions[tok] = (role, now + SESSION_TTL, name)
        self._send(200, {"role": role, "user": name}, headers={
            "Set-Cookie": f"{self.server.cookie}={tok}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}"})

    def api_post_chat_signup(self):
        """Chat page: create an own chat account {"name","password","display"?} (only there, if allowed)."""
        if not self.server.chat or not self.d.s["chatSignup"]:
            raise ApiError(403, "Konten legt der Admin an")
        if not self._from_pocket_net():
            raise ApiError(403, "Konto anlegen nur aus dem PocketAP-Netz")
        j = self._json()
        name, pw = str(j.get("name", "")).strip().lower(), str(j.get("password", ""))
        if any(u["name"] == name for u in self.d.s.users()):
            time.sleep(1)
            raise ApiError(409, "Name ist schon vergeben")
        self.d.s.set_user(name, pw, str(j.get("display", "")).strip() or None, chat_only=True)
        self.d.sync_users({})
        self.d.log(f"Chat-Konto {name} angelegt von {self._client_ip()}")
        self._login("user", name)

    def api_post_logout(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == self.server.cookie:
                self.server.sessions.pop(v, None)  # the token is invalid at once, not only in this browser
        self._send(200, {"ok": True}, headers={"Set-Cookie": f"{self.server.cookie}=; Path=/; Max-Age=0; SameSite=Strict"})

    # ------------------------------------------------------------ admin
    def api_get_status(self):
        self._need("admin")
        return self.d.status()

    def api_get_settings(self):
        self._need("admin")
        return self.d.s.public()

    def api_post_settings(self):
        self._need("admin")
        j = self._json()
        j.pop("users", None)  # only via /api/users (hashing, Samba and LXMF accounts)
        changed = self.d.apply_settings(j)
        return {"changed": sorted(changed), "settings": self.d.s.public()}

    def api_post_start(self):
        self._need("admin")
        threading.Thread(target=self.d.start, daemon=True).start()
        return {"ok": True}

    def api_post_stop(self):
        self._need("admin")
        threading.Thread(target=self.d.stop, daemon=True).start()
        return {"ok": True}

    def api_get_logs(self):
        self._need("admin")
        return {"logs": list(self.d.logs)[::-1], "conns": list(self.d.conns)[::-1][:300], "traffic": self.d.traffic_list()}

    def api_get_interfaces(self):
        self._need("admin")
        served = {e["name"] for e in self.d.endpoints()}
        roles = self.d.s["ifaceRoles"]
        ifs = [dict(n, label=netinfo.KIND_LABEL[n["kind"]], served=n["name"] in served)
               for n in netinfo.list_interfaces(self.d.r, self.d.ap.iface)]
        ports = self.d.ports()
        usb = [{"ids": f"{v}:{p}", "name": n} for v, p, n in netinfo.usb_devices()]
        problems = netinfo.usb_problems(self.d.r.run(["dmesg"])[1])
        return {"interfaces": ifs, "ports": ports, "roles": True, "usb": usb, "wifi": netinfo.wifi_ifaces(), "usbProblems": problems}

    def api_get_scan(self):
        self._need("admin")
        return self.d.scan_state

    def api_post_scan(self):
        self._need("admin")
        self.d.start_scan(self._json().get("target"))
        return self.d.scan_state

    # ------------------------------------------------------------ setup assistant, locations
    def api_get_setup(self):
        self._need("admin")
        s = self.d.s.get()
        ports = self.d.ports()
        roles, why = self.d.suggestion(ports)
        gw_ip, gw_mac, gw_dev = self.d.gateway()
        known = next((x["name"] for x in s["sites"] if gw_mac and x.get("gatewayMac") == gw_mac), None)
        return {"ports": ports, "suggestion": roles, "reasons": why, "sites": s["sites"], "site": s["site"],
                "setupDone": s["setupDone"], "gateway": {"ip": gw_ip, "mac": gw_mac, "iface": gw_dev}, "knownSite": known,
                "ssid": s["ssid"], "passphrase": s["passphrase"], "nat": s["nat"], "apNet": f"{s['apIp']}/{s['apPrefix']}"}

    def api_post_setup(self):
        """Assistant done: {name, roles, ssid, passphrase, nat, remember} -> saved as location and applied."""
        self._need("admin")
        j = self._json()
        name = str(j.get("name", "")).strip()[:32] or "Standort"
        roles = j.get("roles") or {}
        if not settings.valid_roles(roles, ipaddress.ip_network(f"{self.d.s['apIp']}/{self.d.s['apPrefix']}", strict=False)):
            raise ApiError(400, "Zuordnung ungültig (ein Access Point, private Subnetze ohne Überschneidung, WLAN-Client mit Name)")
        vals = {"ifaceRoles": roles, "site": name, "setupDone": True,
                "apEnabled": any(r.get("role") == "ap" for r in roles.values()) or self.d.s["apEnabled"] and not roles}
        for k in ("ssid", "passphrase", "nat"):
            if k in j:
                vals[k] = j[k]
        mac = self.d.save_site(name, roles, bool(j.get("remember", True)))
        changed = self.d.apply_settings(vals)
        self.d.log(f"Standort „{name}“ eingerichtet" + (f" (erkannt am Router {mac})" if mac else ""))
        if self.d.state != "RUNNING" and self.d.state != "STARTING":
            threading.Thread(target=self.d.start, daemon=True).start()
        return {"ok": True, "changed": sorted(changed), "settings": self.d.s.public()}

    def api_post_sites_activate(self):
        self._need("admin")
        name = str(self._json().get("name", ""))
        x = next((x for x in self.d.s["sites"] if x["name"] == name), None)
        if not x:
            raise ApiError(404, "Standort unbekannt")
        self.d.apply_settings({"ifaceRoles": x["roles"], "site": name})
        self.d.log(f"Standort „{name}“ geladen")
        return {"settings": self.d.s.public()}

    def api_delete_sites(self):
        self._need("admin")
        name = self._query().get("name", "")
        self.d.s.update({"sites": [x for x in self.d.s["sites"] if x["name"] != name]})
        return {"settings": self.d.s.public()}

    def api_get_devices(self):
        self._need("admin")
        return self.d.devices()

    def api_post_devices_scan(self):
        self._need("admin")
        ifaces = self._json().get("ifaces")
        self.d.start_discovery([str(i) for i in ifaces] if isinstance(ifaces, list) and ifaces else None)
        return self.d.devices()

    def api_post_devices_probe(self):
        """Port check of one device in a PocketAP or uplink network."""
        self._need("admin")
        ip = str(self._json().get("ip", ""))
        nets = [ipaddress.ip_network(n["cidr"]) for n in self.d.networks()]
        if not any(ipaddress.ip_address(ip) in n for n in nets):
            raise ApiError(400, "Adresse in keinem eigenen Netz")
        ports = discover.open_ports(ip, sorted(set(discover.PORTS) | set(scan.PORTS)))
        self.d.found.setdefault(ip, {"ip": ip, "mac": "", "foundBy": ["TCP"]})["openPorts"] = ports
        return {"ip": ip, "openPorts": ports}

    def api_post_devices_wol(self):
        self._need("admin")
        j = self._json()
        iface = str(j.get("iface", "")) or None
        if iface and iface not in {n["iface"] for n in self.d.networks()}:
            raise ApiError(400, "unbekannte Schnittstelle")
        if not self.d.r.simulate:
            discover.wake_on_lan(str(j.get("mac", "")), iface=iface)
        self.d.log(f"Wake-on-LAN an {j.get('mac')}")
        return {"ok": True}

    def api_get_wifi_networks(self):
        """Wi-Fi networks in range, for the Wi-Fi client role; never interrupts the own WLAN."""
        return self._wifi_scan(self._query().get("iface", ""), False)

    def api_post_wifi_networks(self):
        """The same with {"iface", "pause": true}: the own WLAN on this stick may go off for some seconds."""
        j = self._json()
        return self._wifi_scan(str(j.get("iface", "")), j.get("pause") is True)

    def api_post_wifi_connect(self):
        """Mode "WLAN → USB": {"ssid", "psk"?} is saved as the preferred WLAN and connected."""
        self._need("admin")
        j = self._json()
        psk = j.get("psk")
        self.d.connect_known(str(j.get("ssid", "")), None if psk is None else str(psk))
        return {"ok": True}

    def _wifi_scan(self, iface, pause):
        self._need("admin")
        if iface not in netinfo.wifi_ifaces() and not self.d.r.simulate:
            raise ApiError(400, "keine WLAN-Schnittstelle")
        if self.d.r.simulate:
            return {"networks": [{"ssid": "Heimnetz", "signal": -52, "secure": True, "freq": 5180},
                                 {"ssid": "Hotel-Gast", "signal": -71, "secure": False, "freq": 2437}]}
        try:
            return self.d.wifi_networks(iface, pause)
        except ValueError as e:
            raise ApiError(409, str(e))

    def api_get_update(self):
        self._need("admin")
        return self.d.update

    def api_post_update_check(self):
        self._need("admin")
        return self.d.check_update()

    def api_post_update_install(self):
        """Without a body: the version found on the internet. {"file": true}: the uploaded package ("older": true
        allows a version older than the installed one)."""
        self._need("admin")
        j = self._json()
        if j.get("file") is True:
            return dict(self.d.install_upload(j.get("older") is True), state="installing")
        threading.Thread(target=self.d.install_update, daemon=True).start()
        return {"state": "loading"}

    def api_post_update_upload(self):
        """The .deb as body (update without internet). Only stored and checked here, installed with /api/update/install."""
        self._need("admin")
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= self.d.UPLOAD_MAX:
            self.close_connection = True   # the body is not read
            raise ApiError(413, "Datei leer oder zu gross")
        path = self.d._upload_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(os.open(path + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "wb") as f:
            while n > 0:
                b = self.rfile.read(min(n, 1 << 18))
                if not b:
                    raise ApiError(400, "Übertragung abgebrochen")
                f.write(b)
                n -= len(b)
        os.replace(path + ".part", path)
        return self.d.check_upload()

    # ------------------------------------------------------------ users (admin)
    def api_get_users(self):
        self._need("admin")
        addr = {}
        if self.d.mesh.running:
            addr = {n: a.address for n, a in self.d.mesh.accounts.items() if n}
        return {"users": [dict(u, address=addr.get(u["name"], "")) for u in self.d.s.public()["users"]]}

    def api_post_users(self):
        """Create a user or change display name / password: {"name", "password"?, "display"?}."""
        self._need("admin")
        j = self._json()
        name, pw = str(j.get("name", "")).strip(), j.get("password")
        pw = str(pw) if pw else None
        new = self.d.s.set_user(name, pw, j.get("display"))
        if pw:
            self._drop_sessions(name)
        self.d.sync_users({name: pw} if pw else {})
        self.d.log(f"Benutzer {name} {'angelegt' if new else 'geändert'}")
        return self.api_get_users()

    def api_delete_users(self):
        self._need("admin")
        name = self._query().get("name", "")
        self.d.s.delete_user(name)
        self._drop_sessions(name)
        self.d.sync_users()
        self.d.log(f"Benutzer {name} gelöscht")
        return self.api_get_users()

    def api_post_me_password(self):
        """A user changes the own password (old one needed)."""
        role, user = self._session()
        if role != "user":
            raise ApiError(403, "nur für Benutzerkonten")
        j = self._json()
        if not self.d.s.check_user(user, str(j.get("old", ""))):
            time.sleep(1)
            raise ApiError(403, "altes Passwort falsch")
        pw = str(j.get("password", ""))
        self.d.s.set_user(user, pw)
        self._drop_sessions(user)
        self.d.sync_users({user: pw})
        return {"ok": True}

    # ------------------------------------------------------------ mesh (Reticulum / LXMF)
    def _mesh(self):
        """Mesh and the LXMF account of the session: admin = node address, user = own address."""
        role = self._need("user")
        if not self.d.mesh.running:
            raise ApiError(409, self.d.mesh.error or "Reticulum ist aus")
        acc = self._session()[1] if role == "user" else ""
        if acc not in self.d.mesh.accounts:
            raise ApiError(409, "LXMF-Adresse wird noch erstellt")
        return self.d.mesh, acc

    def api_get_mesh_status(self):
        m, acc = self._mesh()
        return m.status(acc)

    def api_get_mesh_conversations(self):
        m, acc = self._mesh()
        return {"conversations": m.conversations(acc), "address": m.account(acc).address}

    def api_get_mesh_messages(self):
        m, acc = self._mesh()
        peer = self._query().get("peer", "")
        return {"messages": m.messages(peer, acc), "name": m.names.get(peer, "")}

    def api_get_mesh_peers(self):
        m, _ = self._mesh()
        return {"peers": m.peers()}

    def api_post_mesh_send(self):
        m, acc = self._mesh()
        j = self._json()
        content = str(j.get("content", "")).strip()
        if not content:
            raise ValueError("Nachricht ist leer")
        return m.send(str(j.get("to", "")), content, str(j.get("title", "")), acc)

    def api_post_mesh_announce(self):
        m, acc = self._mesh()
        m.announce(acc)
        return {"ok": True}

    # ------------------------------------------------------------ files
    def _resolve(self, rel, must_exist=True):
        root = os.path.realpath(self.d.s["shareDir"])
        try:
            os.makedirs(root, exist_ok=True)
        except OSError:
            raise ApiError(500, f"Ordner {root} fehlt")
        rel = (rel or "").strip("/")
        f = os.path.realpath(os.path.join(root, rel))
        if f != root and not f.startswith(root + os.sep):
            raise ApiError(403, "ausserhalb der Freigabe")
        if must_exist and not os.path.exists(f):
            raise ApiError(404, "nicht gefunden")
        return root, f

    def _writable(self, role):
        if role != "admin" and self.d.s["readOnly"]:
            raise ApiError(403, "Freigabe ist schreibgeschützt")

    def api_get_files(self):
        self._need("files")
        root, d = self._resolve(self._query().get("path", ""))
        if not os.path.isdir(d):
            raise ApiError(400, "kein Ordner")
        out = []
        for name in sorted(os.listdir(d), key=lambda n: (not os.path.isdir(os.path.join(d, n)), n.lower())):
            if name.startswith("."):
                continue
            p = os.path.join(d, name)
            st = os.stat(p)
            out.append({"name": name, "dir": os.path.isdir(p), "size": st.st_size, "mtime": int(st.st_mtime)})
        free = shutil.disk_usage(root)
        return {"path": "" if d == root else os.path.relpath(d, root),
                "files": out, "readOnly": self.d.s["readOnly"] and self._role() != "admin",
                "free": free.free, "total": free.total}

    # ------------------------------------------------------------ travel router
    def api_post_time(self):
        """The browser's clock, for boards without real-time clock when NTP does not work (yet)."""
        self._need("admin")
        epoch = float(self._json().get("epoch", 0))
        if not 1.7e9 < epoch < 4.1e9:
            raise ApiError(400, "Zeit ungültig")
        return {"set": self.d.set_clock(epoch, "Browser"), "time": self.d.time_status()}

    def api_post_internet_check(self):
        self._need("admin")
        self.d._net_check = 0
        self.d.watch_internet()
        return self.d.net

    def api_post_login_page(self):
        """The user pressed "Jetzt anmelden": the PC on the USB cable gets the router (10 minutes)."""
        self._need("admin")
        return self.d.login_start()

    def api_get_login_page(self):
        """{"ready"}: this device can open the login page now."""
        self._need("admin")
        return {"url": travel.LOGIN_URL, "ready": self.d.login_ready(self._client_ip()) if not self.server.control else self.d.ap.gate, "state": self.d.net["state"]}

    def api_get_netcheck(self):
        self._need("admin")
        return self.d.netcheck

    def api_post_netcheck(self):
        """Check the uplink network now (takes up to ~20 s, runs in the background)."""
        self._need("admin")
        if not self.d.netcheck.get("running"):
            self.d.netcheck["running"] = True
            threading.Thread(target=self.d.run_netcheck, daemon=True).start()
        return {"running": True}

    def api_get_travel(self):
        """Everything for the pages Unterwegs, Regeln and System that is too slow for the status poll."""
        self._need("admin")
        d = self.d
        devs = [{"mac": m, "name": u.get("name", ""), "day": u["day"], "month": u["month"]} for m, u in d.usage["dev"].items()]
        return {"tools": d.tools(), "remote": d.remote_status(), "vpnConfig": {k: d.vpn_config_present(k) for k in ("wireguard", "openvpn")},
                "usage": {"total": d.usage["total"], "devices": sorted(devs, key=lambda x: -x["month"])[:100]},
                "blocked": sorted(d.blocked_macs(d.s.get())), "https": {"port": d.s["httpsPort"], "fingerprint": d.tls_fingerprint() if d.s["httpsPort"] else ""},
                "leds": d.led_names(), "time": d.time_status(), "net": d.net, "netcheck": d.netcheck, "jobs": d.tool_jobs, "dotMissing": getattr(d, "_dot_missing", False)}

    def api_post_vpn_config(self):
        self._need("admin")
        b = self._json()
        self.d.save_vpn_config(b.get("type", ""), str(b.get("text", ""))[:65536])
        if self.d.s["vpnEnabled"] and self.d.state == "RUNNING":
            threading.Thread(target=lambda: (self.d.stop(), self.d.start()), daemon=True).start()
        return {"ok": True}

    def api_post_packages_install(self):
        self._need("admin")
        self.d.install_package(str(self._json().get("name", "")))
        return {"ok": True}

    def api_get_backup(self):
        self._need("admin")
        body = json.dumps(self.d.backup(), indent=1).encode()
        self._send(200, body, "application/json", {"Content-Disposition": f'attachment; filename="pocketap-{time.strftime("%Y%m%d")}.json"'})
        return None

    def api_post_restore(self):
        self._need("admin")
        return {"changed": self.d.restore(self._json())}

    def api_post_reset(self):
        self._need("admin")
        if self._json().get("confirm") != "RESET":
            raise ApiError(400, "Bestätigung fehlt")
        self.d.factory_reset()
        return {"ok": True}

    def api_post_notify_test(self):
        self._need("admin")
        if not self.d.s["ntfyUrl"]:
            raise ApiError(400, "Keine ntfy-Adresse")
        return {"ok": self.d.notify("Test von PocketAP")}

    # ------------------------------------------------------------ hardware and speed test
    def api_get_hardware(self):
        self._need("admin")
        return hwinfo.snapshot(self.d.r, self.d.s["shareDir"])

    def api_get_speed_ping(self):
        self._need("admin")
        return {"t": time.time()}

    def api_get_speed_down(self):
        """Random bytes for the speed test between this device and PocketAP (the browser stops when it has enough)."""
        self._need("admin")
        n = min(int(self._query().get("mb", "50")), 500) * 1024 * 1024
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(n))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        buf = _SPEED_BUF
        while n > 0:
            k = min(n, len(buf))
            self.wfile.write(buf[:k] if k < len(buf) else buf)
            n -= k
        return None

    def api_post_speed_up(self):
        self._need("admin")
        n = int(self.headers.get("Content-Length") or 0)
        if n > 600 * 1024 * 1024:
            raise ApiError(413, "zu gross")
        t, left = time.monotonic(), n
        while left > 0:
            b = self.rfile.read(min(left, 256 * 1024))
            if not b:
                break
            left -= len(b)
        return {"bytes": n - left, "seconds": round(time.monotonic() - t, 3)}

    def api_post_speed_internet(self):
        """Speed of the internet connection of PocketAP itself (to a public speed test server)."""
        self._need("admin")
        if not _SPEED_LOCK.acquire(blocking=False):
            raise ApiError(409, "Test läuft schon")
        try:
            return hwinfo.internet_speed()
        except OSError as e:
            raise ApiError(502, f"Internet nicht erreichbar: {getattr(e, 'reason', e)}")
        finally:
            _SPEED_LOCK.release()

    def api_get_file(self):
        self._need("files")
        _, f = self._resolve(self._query().get("path", ""))
        if not os.path.isfile(f):
            raise ApiError(400, "keine Datei")
        size = os.path.getsize(f)
        name = os.path.basename(f)
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(f)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(size))
        disp = "inline" if self._query().get("inline") else "attachment"
        self.send_header("Content-Disposition", f"{disp}; filename*=UTF-8''{urllib.parse.quote(name)}")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        if self.command == "HEAD":
            return None
        with open(f, "rb") as fh:
            shutil.copyfileobj(fh, self.wfile, 256 * 1024)
        return None

    def api_put_file(self):
        role = self._need("files")
        self._writable(role)
        _, f = self._resolve(self._query().get("path", ""), must_exist=False)
        if os.path.isdir(f):
            raise ApiError(409, "Ordner mit diesem Namen existiert")
        n = int(self.headers.get("Content-Length") or 0)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        tmp = f + ".part"
        with open(tmp, "wb") as fh:
            left = n
            while left > 0:
                b = self.rfile.read(min(left, 256 * 1024))
                if not b:
                    break
                fh.write(b)
                left -= len(b)
        if left:
            os.remove(tmp)
            raise ApiError(400, "Upload abgebrochen")
        os.replace(tmp, f)
        self.d.log(f"Upload {os.path.basename(f)} ({n} B) von {self._client_ip()}")
        return {"ok": True}

    def api_delete_file(self):
        role = self._need("files")
        self._writable(role)
        root, f = self._resolve(self._query().get("path", ""))
        if f == root:
            raise ApiError(403, "Freigabe selbst kann nicht gelöscht werden")
        shutil.rmtree(f) if os.path.isdir(f) else os.remove(f)
        self.d.log(f"Gelöscht: {os.path.relpath(f, root)}")
        return {"ok": True}

    def api_post_mkdir(self):
        role = self._need("files")
        self._writable(role)
        _, f = self._resolve(self._query().get("path", ""), must_exist=False)
        os.makedirs(f, exist_ok=True)
        return {"ok": True}
