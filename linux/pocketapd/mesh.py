"""Reticulum (RNS) transport node + LXMF messaging for PocketAP.

Runs in the daemon process: interfaces on the PocketAP networks (AutoInterface), a TCP server for
other Reticulum nodes, an optional RNode LoRa radio on USB and an optional link to the public
testnet. LXMF: own address for the web chat and a propagation node that stores messages for others.
Reticulum must be started from the main thread (it installs signal handlers).
"""
import glob
import json
import os
import re
import shutil
import signal
import threading
import time

RNODE_VENDORS = {"1a86", "10c4", "0403", "303a", "239a", "2e8a"}  # CH340, CP210x, FTDI, ESP32, Adafruit, RP2040


def find_rnode_port():
    for p in sorted(glob.glob("/dev/serial/by-id/*")) + sorted(glob.glob("/dev/ttyACM*")) + sorted(glob.glob("/dev/ttyUSB*")):
        return os.path.realpath(p)
    return None


def rns_config(s, ap_ifaces, rnode_port=None):
    """Reticulum config file (ConfigObj format)."""
    base = int(os.environ.get("POCKETAP_RNS_INSTANCE_PORT", "37438"))  # tests run two nodes on one host
    c = [
        "[reticulum]",
        f"  enable_transport = {'Yes' if s['rnsTransport'] else 'No'}",
        f"  share_instance = {'Yes' if s.get('rnsShareInstance', True) else 'No'}",
        f"  instance_name = pocketap{'' if base == 37438 else base}",
        f"  shared_instance_port = {base}",
        f"  instance_control_port = {base + 1}",
        "  panic_on_interface_error = No",
        "",
        "[logging]",
        "  loglevel = 3",
        "",
        "[interfaces]",
    ]
    if s["rnsAutoInterface"] and ap_ifaces:
        c += ["  [[PocketAP Netz]]", "    type = AutoInterface", "    enabled = Yes",
              f"    devices = {', '.join(sorted(set(ap_ifaces)))}", ""]
    if s["rnsTcpPort"]:
        c += ["  [[PocketAP TCP]]", "    type = TCPServerInterface", "    enabled = Yes",
              f"    listen_ip = {s.get('rnsListenIp') or '::'}", f"    listen_port = {s['rnsTcpPort']}", "    prefer_ipv6 = Yes", ""]
    if s.get("rnodeEnabled"):
        port = s["rnodePort"] if s["rnodePort"] != "auto" else rnode_port
        if port:
            c += ["  [[RNode LoRa]]", "    type = RNodeInterface", "    enabled = Yes", f"    port = {port}",
                  f"    frequency = {s['rnodeFrequency']}", f"    bandwidth = {s['rnodeBandwidth']}",
                  f"    txpower = {s['rnodeTxPower']}", f"    spreadingfactor = {s['rnodeSpreadingFactor']}",
                  f"    codingrate = {s['rnodeCodingRate']}", ""]
    for i, target in enumerate(t.strip() for t in s.get("rnsConnect", "").replace(";", ",").split(",")):
        if not target:
            continue
        host, _, port = target.rpartition(":") if not target.endswith("]") else (target, "", "")
        host = host.strip("[]") or target
        if not port.isdigit():
            host, port = target.strip("[]"), "4242"
        c += [f"  [[Knoten {i + 1} {host}]]", "    type = TCPClientInterface", "    enabled = Yes",
              f"    target_host = {host}", f"    target_port = {port}", ""]
    if s["rnsTestnet"]:
        c += ["  [[Reticulum Testnet]]", "    type = TCPClientInterface", "    enabled = Yes",
              "    target_host = amsterdam.connect.reticulum.network", "    target_port = 4965", ""]
    return "\n".join(c) + "\n"


class MessageStore:
    """LXMF messages as JSON lines (newest last)."""

    def __init__(self, path, limit=5000):
        self.path, self.limit = path, limit
        self.lock = threading.Lock()
        self.msgs = []
        try:
            with open(path) as f:
                self.msgs = [json.loads(l) for l in f if l.strip()]
        except (OSError, ValueError):
            pass

    def add(self, m):
        with self.lock:
            self.msgs.append(m)
            if len(self.msgs) > self.limit:
                self.msgs = self.msgs[-self.limit:]
            self._save()

    def update(self, mid, **kw):
        with self.lock:
            for m in self.msgs:
                if m["id"] == mid:
                    m.update(kw)
            self._save()

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            for m in self.msgs:
                f.write(json.dumps(m) + "\n")
        os.replace(tmp, self.path)

    def conversations(self, names):
        conv = {}
        for m in self.msgs:
            c = conv.setdefault(m["peer"], {"peer": m["peer"], "name": names.get(m["peer"], ""), "last": "", "time": 0, "count": 0, "unread": 0})
            c["last"], c["time"], c["count"] = m["content"][:80], m["time"], c["count"] + 1
            if m["dir"] == "in" and not m.get("read"):
                c["unread"] += 1
        return sorted(conv.values(), key=lambda c: -c["time"])

    def with_peer(self, peer, mark_read=True):
        with self.lock:
            out = [m for m in self.msgs if m["peer"] == peer]
            if mark_read:
                changed = False
                for m in out:
                    if m["dir"] == "in" and not m.get("read"):
                        m["read"] = True
                        changed = True
                if changed:
                    self._save()
            return [dict(m) for m in out]


class Account:
    """One LXMF address: the node itself ("" = admin) or a web GUI user with own identity and chats."""

    def __init__(self, name, identity, router, dest, store, directory):
        self.name, self.identity, self.router, self.dest, self.store, self.dir = name, identity, router, dest, store, directory

    @property
    def address(self):
        return self.dest.hash.hex() if self.dest else ""


ACCOUNT_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}")


class Mesh:
    def __init__(self, statedir, log):
        self.dir = f"{statedir}/rns"
        self.log = log
        self.rns = None
        self.error = None
        self.names = {}      # destination hash hex -> display name (from announces)
        self.heard = {}      # destination hash hex -> last announce time
        self.accounts = {}   # "" = node, otherwise user name
        self.wanted = {}     # user accounts to have: name -> display name (also before start)
        self.lock = threading.RLock()
        self.started = 0
        self.rnode_port = None
        self.propagation = False

    # compatibility: the node account
    @property
    def router(self):
        a = self.accounts.get("")
        return a.router if a else None

    @property
    def dest(self):
        a = self.accounts.get("")
        return a.dest if a else None

    @property
    def identity(self):
        a = self.accounts.get("")
        return a.identity if a else None

    @property
    def store(self):
        a = self.accounts.get("")
        return a.store if a else MessageStore(f"{self.dir}/messages.jsonl")

    # ------------------------------------------------------------ lifecycle (main thread)
    def start(self, s, ap_ifaces):
        try:
            import RNS
            import LXMF
        except ImportError as e:
            self.error = f"Reticulum nicht installiert ({e.name})"
            self.log(self.error)
            return False
        self.RNS, self.LXMF = RNS, LXMF
        os.makedirs(self.dir, exist_ok=True)
        self.rnode_port = find_rnode_port() if s.get("rnodeEnabled") else None
        with open(f"{self.dir}/config", "w") as f:
            f.write(rns_config(s, ap_ifaces, self.rnode_port))
        try:
            self.rns = RNS.Reticulum(configdir=self.dir, loglevel=RNS.LOG_NOTICE)
        except Exception as e:  # e.g. port in use
            self.error = f"Reticulum: {e}"
            self.log(self.error)
            return False
        node = self._open("", self.dir, s["rnsDisplayName"])
        if s["rnsPropagation"]:
            try:
                node.router.enable_propagation()
                self.propagation = True
            except Exception as e:
                self.log(f"LXMF-Propagation: {e}")
        RNS.Transport.register_announce_handler(_AnnounceHandler(self))
        self.started = time.time()
        for name, display in list(self.wanted.items()):
            self._add(name, display)
        threading.Thread(target=self._announcer, daemon=True).start()
        self.log(f"Reticulum aktiv, LXMF-Adresse {self.address}" + (f", RNode an {self.rnode_port}" if self.rnode_port else ""))
        if s.get("rnodeEnabled") and not self.rnode_port:
            self.log("RNode: kein serielles USB-Gerät gefunden")
        return True

    def _open(self, name, directory, display_name):
        RNS, LXMF = self.RNS, self.LXMF
        os.makedirs(directory, exist_ok=True)
        idp = f"{directory}/identity"
        ident = RNS.Identity.from_file(idp) if os.path.exists(idp) else None
        if not ident:
            ident = RNS.Identity()
            ident.to_file(idp)
        # LXMF allows one delivery identity per router: one router per account.
        # LXMRouter installs signal handlers; for accounts added later (web thread) skip that.
        main = threading.current_thread() is threading.main_thread()
        orig = signal.signal
        if not main:
            signal.signal = lambda *a: None
        try:
            router = LXMF.LXMRouter(identity=ident, storagepath=f"{directory}/lxmf", name="PocketAP")
        finally:
            signal.signal = orig
        dest = router.register_delivery_identity(ident, display_name=display_name)
        router.register_delivery_callback(lambda m, n=name: self._delivered(m, n))
        acc = Account(name, ident, router, dest, MessageStore(f"{directory}/messages.jsonl"), directory)
        acc.display = display_name
        with self.lock:
            self.accounts[name] = acc
            self.names.setdefault(acc.address, display_name)
        return acc

    def _add(self, name, display):
        acc = self._open(name, f"{self.dir}/users/{name}", display or name)
        node = self.accounts.get("")
        if self.propagation and node and node.router.propagation_destination:
            try:  # messages for offline peers go through our own propagation node
                acc.router.set_outbound_propagation_node(node.router.propagation_destination.hash)
            except Exception:
                pass
        threading.Thread(target=lambda: (time.sleep(2), self.announce(name)), daemon=True).start()
        self.log(f"LXMF-Konto „{name}“: {acc.address}")

    def set_accounts(self, wanted):
        """User accounts to exist ({name: display name}); new ones get an identity, removed ones are deleted."""
        wanted = {n: d for n, d in wanted.items() if ACCOUNT_RE.fullmatch(n)}
        with self.lock:
            gone = [n for n in self.wanted if n not in wanted]
            self.wanted = dict(wanted)
            if not self.running:
                return
            for n in gone:
                acc = self.accounts.pop(n, None)
                if acc:
                    try:
                        self.RNS.Transport.deregister_destination(acc.dest)
                    except Exception:
                        pass
                    shutil.rmtree(acc.dir, ignore_errors=True)
                    self.log(f"LXMF-Konto „{n}“ gelöscht")
            for n, d in wanted.items():
                if n not in self.accounts:
                    self._add(n, d)

    def account(self, name=""):
        acc = self.accounts.get(name or "")
        if not acc:
            raise LookupError("Kein LXMF-Konto für diesen Benutzer")
        return acc

    def _announcer(self):
        time.sleep(3)
        while self.rns:
            self.announce()
            time.sleep(30 * 60)

    def announce(self, name=None):
        """Announce one account (name) or all (None); the node also announces its propagation node."""
        for acc in [self.accounts.get(name or "")] if name is not None else list(self.accounts.values()):
            if acc and acc.dest:
                acc.router.announce(acc.dest.hash)
        node = self.accounts.get("")
        if name in (None, "") and node:
            try:
                if node.router.propagation_node:
                    node.router.announce_propagation_node()
            except Exception:
                pass

    @property
    def address(self):
        return self.dest.hash.hex() if self.dest else ""

    @property
    def running(self):
        return self.rns is not None

    # ------------------------------------------------------------ messages
    def _delivered(self, msg, account=""):
        peer = msg.source_hash.hex()
        try:
            content = msg.content_as_string()
            title = msg.title_as_string()
        except Exception:
            content, title = "", ""
        acc = self.accounts.get(account)
        if not acc:
            return
        acc.store.add({"id": msg.hash.hex(), "peer": peer, "dir": "in", "time": msg.timestamp or time.time(),
                       "content": content, "title": title, "state": "delivered", "read": False})
        self.log(f"LXMF-Nachricht von {self.names.get(peer) or peer[:12]}" + (f" an {account}" if account else ""))

    def send(self, to_hex, content, title="", account=""):
        RNS, LXMF = self.RNS, self.LXMF
        acc = self.account(account)
        to_hex = to_hex.strip().lower().strip("<>")
        if len(to_hex) != RNS.Reticulum.TRUNCATED_HASHLENGTH // 4 or any(c not in "0123456789abcdef" for c in to_hex):
            raise ValueError("Adresse muss 32 Hex-Zeichen lang sein")
        local = next((a for a in list(self.accounts.values()) if a.address == to_hex), None)
        if local is not None:
            return self._send_local(acc, local, content, title)
        dh = bytes.fromhex(to_hex)
        ident = RNS.Identity.recall(dh)
        if ident is None:
            RNS.Transport.request_path(dh)
            # wait briefly for the path (the peer's announce); otherwise send via propagation node later
            for _ in range(30):
                time.sleep(0.2)
                ident = RNS.Identity.recall(dh)
                if ident:
                    break
        if ident is None:
            raise LookupError("Empfänger unbekannt: noch kein Announce empfangen. Später erneut versuchen.")
        dest = RNS.Destination(ident, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery")
        m = LXMF.LXMessage(dest, acc.dest, content, title, desired_method=LXMF.LXMessage.DIRECT)
        m.try_propagation_on_fail = True
        rec = {"id": "", "peer": to_hex, "dir": "out", "time": time.time(), "content": content, "title": title,
               "state": "sending", "read": True}
        store = acc.store
        m.register_delivery_callback(lambda x: store.update(rec["id"], state="delivered"))
        m.register_failed_callback(lambda x: store.update(rec["id"], state="failed"))
        # own id, stored before handle_outbound: a fast delivery callback must find the record.
        # (Packing early ourselves would skip the stamp and ticket the router adds.)
        rec["id"] = os.urandom(16).hex()
        store.add(rec)
        acc.router.handle_outbound(m)
        return rec

    def _send_local(self, acc, to, content, title):
        """Both on this PocketAP (two people on the chat page): straight into the other's inbox."""
        if to is acc:
            raise ValueError("Das ist die eigene Adresse")
        now, mid = time.time(), os.urandom(16).hex()
        rec = {"id": mid, "peer": to.address, "dir": "out", "time": now, "content": content, "title": title,
               "state": "delivered", "read": True}
        acc.store.add(rec)
        to.store.add({"id": mid, "peer": acc.address, "dir": "in", "time": now, "content": content, "title": title,
                      "state": "delivered", "read": False})
        self.log(f"LXMF-Nachricht von {acc.name or 'Knoten'} an {to.name or 'Knoten'} (auf diesem PocketAP)")
        return rec

    # ------------------------------------------------------------ status
    def status(self, account=""):
        if not self.rns:
            return {"running": False, "error": self.error}
        ifs = []
        try:
            stats = self.rns.get_interface_stats() or {}
            for i in stats.get("interfaces", []):
                if str(i.get("type", "")).startswith("Local") or str(i.get("name", "")).startswith("Shared Instance"):
                    continue  # local clients of the shared instance (rnstatus etc.)
                ifs.append({"name": i.get("short_name") or i.get("name"), "type": i.get("type", ""),
                            "online": bool(i.get("status")), "rx": i.get("rxb", 0), "tx": i.get("txb", 0),
                            "clients": i.get("clients")})
        except Exception:
            pass
        prop = False
        try:
            prop = bool(self.router.propagation_node)
        except Exception:
            pass
        acc = self.accounts.get(account or "")
        return {"running": True, "address": acc.address if acc else "", "account": account or "",
                "identity": acc.identity.hash.hex() if acc else "", "nodeAddress": self.address,
                "transport": bool(self.RNS.Reticulum.transport_enabled()), "propagation": prop,
                "interfaces": ifs, "peers": len(self.heard), "rnodePort": self.rnode_port,
                "accounts": len(self.accounts),
                "paths": len(getattr(self.RNS.Transport, "path_table", {}) or {})}

    def peers(self):
        """Heard over Reticulum, plus the other accounts on this PocketAP (their own announces do not come back)."""
        own = {a.address: a for a in list(self.accounts.values()) if a.dest}
        out = {h: {"hash": h, "name": self.names.get(h, ""), "heard": t, "local": h in own} for h, t in self.heard.items()}
        for h, a in own.items():
            out.setdefault(h, {"hash": h, "name": getattr(a, "display", "") or a.name, "heard": self.started or time.time(), "local": True})
        return sorted(out.values(), key=lambda p: -p["heard"])

    def conversations(self, account=""):
        return self.account(account).store.conversations(self.names)

    def messages(self, peer, account=""):
        return self.account(account).store.with_peer(peer)


class _AnnounceHandler:
    aspect_filter = "lxmf.delivery"

    def __init__(self, mesh):
        self.mesh = mesh

    def received_announce(self, destination_hash, announced_identity, app_data):
        h = destination_hash.hex()
        self.mesh.heard[h] = time.time()
        try:
            name = self.mesh.LXMF.display_name_from_app_data(app_data)
        except Exception:
            name = None
        if name:
            self.mesh.names[h] = name
