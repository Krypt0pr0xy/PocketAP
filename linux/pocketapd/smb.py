"""Samba with its own configuration (does not touch /etc/samba): one share, own user database."""
import os
import socket


def port_free(port):
    for fam, addr in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        s = socket.socket(fam, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((addr, port))
        except OSError:
            return False
        finally:
            s.close()
    return True


def unix_name(user):
    """System account of a web GUI user (prefix: PocketAP never touches the system's own accounts)."""
    return f"pa_{user}"[:32]


def smb_conf(s, ifaces, rundir, statedir, port=445, users=()):
    share = s["shareName"]
    lines = [
        "[global]",
        "   server string = PocketAP",
        "   netbios name = POCKETAP",
        "   workgroup = WORKGROUP",
        "   server role = standalone server",
        "   server min protocol = SMB2_10",
        f"   smb ports = {port}",
        f"   interfaces = lo {' '.join(sorted(set(ifaces)))}",
        "   bind interfaces only = yes",
        f"   passdb backend = tdbsam:{statedir}/samba/passdb.tdb",
        f"   private dir = {statedir}/samba/private",
        f"   state directory = {statedir}/samba/state",
        f"   cache directory = {rundir}/samba/cache",
        f"   lock directory = {rundir}/samba/lock",
        f"   pid directory = {rundir}/samba",
        f"   ncalrpc dir = {rundir}/samba/ncalrpc",
        f"   log file = {rundir}/samba/log.%m",
        "   max log size = 200",
        "   load printers = no", "   printing = bsd", "   printcap name = /dev/null", "   disable spoolss = yes",
        "   disable netbios = yes",
        f"   map to guest = {'Bad User' if s['smbGuest'] else 'Never'}",
        "   usershare max shares = 0",
        f"   username map = {rundir}/samba/users.map",
        "",
        f"[{share}]",
        f"   path = {s['shareDir']}",
        f"   read only = {'yes' if s['readOnly'] else 'no'}",
        "   browseable = yes",
        f"   guest ok = {'yes' if s['smbGuest'] else 'no'}",
        f"   force user = {s.get('_owner', 'root')}",
        "   create mask = 0664", "   directory mask = 0775",
    ]
    if not s["smbGuest"]:
        lines.append(f"   valid users = {' '.join([s['smbUser']] + [unix_name(u['name']) for u in users])}")
    return "\n".join(lines) + "\n"


class Samba:
    def __init__(self, runner, rundir, statedir, log):
        self.r, self.rundir, self.statedir, self.log = runner, rundir, statedir, log
        self.proc = None
        self.port = None
        self.ifaces = []

    def _write(self, s, ifaces, users):
        conf = f"{self.rundir}/smb.conf"
        self.r.write(f"{self.rundir}/samba/users.map", "".join(f"{unix_name(u['name'])} = {u['name']}\n" for u in users))
        self.r.write(conf, smb_conf(s, ifaces, self.rundir, self.statedir, self.port or 445, users))
        return conf

    def sync_users(self, s, users, changed_pw):
        """Samba accounts for the web GUI users (same password); removed users are deleted."""
        conf = self._write(s, self.ifaces, users)
        for u in users:
            un = unix_name(u["name"])
            if self.r.run(["id", "-u", un])[0] != 0:
                self.r.run(["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", un])
            pw = changed_pw.get(u["name"])
            if pw:
                self.r.run(["smbpasswd", "-c", conf, "-s", "-a", un], input=f"{pw}\n{pw}\n")
        code, out = self.r.run(["pdbedit", "-s", conf, "-L"])
        names = {unix_name(u["name"]) for u in users}
        for line in out.splitlines() if code == 0 else []:
            un = line.split(":")[0]
            if un.startswith("pa_") and un not in names:
                self.r.run(["smbpasswd", "-c", conf, "-x", un])
                self.r.run(["userdel", un])
        if self.running:
            self.r.run(["smbcontrol", "--configfile", conf, "smbd", "reload-config"])

    def start(self, s, ifaces, users=()):
        if not self.r.simulate:
            for d in ("samba/cache", "samba/lock", "samba/ncalrpc"):
                os.makedirs(f"{self.rundir}/{d}", exist_ok=True)
            for d in ("samba/private", "samba/state"):
                os.makedirs(f"{self.statedir}/{d}", mode=0o700, exist_ok=True)
            os.makedirs(s["shareDir"], exist_ok=True)
        self.port = 445 if self.r.simulate or port_free(445) else 4445
        if self.port != 445:
            self.log("Port 445 belegt (läuft schon ein Samba?) – PocketAP-SMB nutzt Port 4445")
        self.ifaces = ifaces
        conf = self._write(s, ifaces, users)
        # the share user must exist as system user for Samba; a locked one without shell is created
        code, _ = self.r.run(["id", "-u", s["smbUser"]])
        if code != 0:
            self.r.run(["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", s["smbUser"]])
        pw = s["smbPassword"]
        self.r.run(["smbpasswd", "-c", conf, "-s", "-a", s["smbUser"]], input=f"{pw}\n{pw}\n")
        self.proc = self.r.spawn(["smbd", "--foreground", "--no-process-group", f"--configfile={conf}"],
                                 f"{self.rundir}/smbd.out")
        self.log(f"SMB-Freigabe „{s['shareName']}“ auf Port {self.port}")

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except Exception:
                self.proc.kill()
            self.proc = None
            self.log("SMB beendet")

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def sessions(self):
        if not self.running:
            return 0
        code, out = self.r.run(["smbstatus", "-b", "-s", f"{self.rundir}/smb.conf"])
        return sum(1 for l in out.splitlines() if l[:1].isdigit()) if code == 0 else 0
