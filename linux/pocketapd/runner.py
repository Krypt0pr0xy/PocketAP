"""Runs system commands. Tests and the demo mode use a simulated runner that only records them."""
import json
import os
import subprocess
import threading


class Runner:
    simulate = False

    def run(self, args, input=None, check=False, timeout=30):
        """Runs a command, returns (code, output)."""
        try:
            # fixed language: the messages of the programs are evaluated
            p = subprocess.Popen(args, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
        except FileNotFoundError:
            return 127, f"{args[0]}: nicht installiert"
        try:
            o, e = p.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            try:
                p.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                pass   # stuck in the kernel (crashed USB stick): cannot be killed, PocketAP goes on without it
            return 124, "Zeitüberschreitung"
        out = (o or "") + (e or "")
        if check and p.returncode != 0:
            raise RuntimeError(f"{' '.join(args)}: {out.strip()[:300]}")
        return p.returncode, out

    def spawn(self, args, log_path=None):
        """Starts a long running process (hostapd, dnsmasq, smbd, rtl_tcp)."""
        out = open(log_path, "ab") if log_path else subprocess.DEVNULL
        return subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)

    def write(self, path, text, mode=0o644):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w") as f:
            f.write(text)

    def remove(self, path):
        try:
            os.remove(path)
        except OSError:
            pass

    def read(self, path, default=""):
        try:
            with open(path) as f:
                return f.read()
        except OSError:
            return default


class Memo:
    """What has to be undone later, kept in /run: after a crash the restarted service still knows it."""

    def __init__(self, runner, path):
        self.r, self.path = runner, path

    def load(self):
        try:
            d = json.loads(self.r.read(self.path) or "{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def save(self, data):
        if data != self.load():
            self.r.write(self.path, json.dumps(data), 0o600) if data else self.r.remove(self.path)


class FakeProc:
    def __init__(self, args):
        self.args = args
        self.returncode = None
        self.pid = 0

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    kill = terminate

    def wait(self, timeout=None):
        self.returncode = 0
        return 0


class SimRunner(Runner):
    """Records commands; answers some queries with demo data (GUI demo, tests)."""
    simulate = True

    def __init__(self, answers=None):
        self.calls = []
        self.files = {}
        self.answers = answers or {}
        self._lock = threading.Lock()

    def run(self, args, input=None, check=False, timeout=30):
        with self._lock:
            self.calls.append(list(args))
        key = " ".join(args)
        for prefix, ans in self.answers.items():
            if key.startswith(prefix):
                return ans
        return 0, ""

    def spawn(self, args, log_path=None):
        with self._lock:
            self.calls.append(list(args))
        return FakeProc(args)

    def write(self, path, text, mode=0o644):
        self.files[path] = text

    def remove(self, path):
        self.files.pop(path, None)

    def read(self, path, default=""):
        return self.files.get(path, default)

    def commands(self, prog):
        return [c for c in self.calls if c and c[0] == prog]
