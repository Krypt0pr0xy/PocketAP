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


def smb_conf(s, ifaces, rundir, statedir, port=445):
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
        lines.append(f"   valid users = {s['smbUser']}")
    return "\n".join(lines) + "\n"


class Samba:
    def __init__(self, runner, rundir, statedir, log):
        self.r, self.rundir, self.statedir, self.log = runner, rundir, statedir, log
        self.proc = None
        self.port = None

    def start(self, s, ifaces):
        if not self.r.simulate:
            for d in ("samba/cache", "samba/lock", "samba/ncalrpc"):
                os.makedirs(f"{self.rundir}/{d}", exist_ok=True)
            for d in ("samba/private", "samba/state"):
                os.makedirs(f"{self.statedir}/{d}", mode=0o700, exist_ok=True)
            os.makedirs(s["shareDir"], exist_ok=True)
        self.port = 445 if self.r.simulate or port_free(445) else 4445
        if self.port != 445:
            self.log("Port 445 belegt (läuft schon ein Samba?) – PocketAP-SMB nutzt Port 4445")
        conf = f"{self.rundir}/smb.conf"
        self.r.write(conf, smb_conf(s, ifaces, self.rundir, self.statedir, self.port))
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
