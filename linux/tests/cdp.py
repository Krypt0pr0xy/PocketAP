"""Minimal Chrome DevTools Protocol client for the web GUI tests (headless Chromium, no extra packages)."""
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request


def chromium():
    """Path of a Chromium/Chrome binary or None (then the GUI tests are skipped)."""
    for name in ("chromium", "chromium-browser", "google-chrome", "/opt/pw-browsers/chromium"):
        p = shutil.which(name) or (name if os.path.isfile(name) and os.access(name, os.X_OK) else None)
        if p:
            return p
    return None


class Browser:
    def __init__(self, w=1440, h=900):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.p = subprocess.Popen([chromium(), "--headless", "--no-sandbox", "--disable-gpu", f"--remote-debugging-port={port}",
                                   f"--window-size={w},{h}", f"--user-data-dir={self.dir.name}", "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
                break
            except OSError:
                time.sleep(0.1)
        url = [t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"]
        host, rest = url[5:].split("/", 1)
        h_, p_ = host.rsplit(":", 1)
        self.s = socket.create_connection((h_, int(p_)), timeout=120)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(f"GET /{rest} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self.id = 0
        self.errors = []  # uncaught JavaScript exceptions of the page
        self.call("Runtime.enable")
        self.call("Page.enable")
        self.call("Inspector.enable")

    def _read(self, n):
        while len(self.buf) < n:
            self.buf += self.s.recv(1 << 20)
        d, self.buf = self.buf[:n], self.buf[n:]
        return d

    def _send(self, obj):
        data = json.dumps(obj).encode()
        m = os.urandom(4)
        n = len(data)
        hdr = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                               if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.s.sendall(hdr + m + bytes(b ^ m[i % 4] for i, b in enumerate(data)))

    def _recv(self):
        out = b""
        while True:
            b1, b2 = self._read(2)
            n = b2 & 127
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            out += self._read(n)
            if b1 & 0x80:
                return json.loads(out)

    def call(self, method, timeout=60, **params):
        self.id += 1
        cid = self.id
        self._send({"id": cid, "method": method, "params": params})
        end = time.time() + timeout
        while True:
            if time.time() > end:
                raise AssertionError(f"Browser antwortet nicht auf {method} ({str(params)[:120]})")
            r = self._recv()
            if r.get("method") in ("Inspector.targetCrashed", "Inspector.detached"):
                raise AssertionError(f"Browser-Seite abgestürzt ({r['method']}) bei {method}")
            if r.get("method") == "Page.javascriptDialogOpening":
                # a native dialog blocks the page: note it and close it, so the test fails instead of hanging
                self.errors.append("Dialog: " + r["params"].get("message", ""))
                self.id += 1
                self._send({"id": self.id, "method": "Page.handleJavaScriptDialog", "params": {"accept": False}})
            if r.get("method") == "Runtime.exceptionThrown":
                d = r["params"]["exceptionDetails"]
                self.errors.append(d.get("exception", {}).get("description") or d.get("text"))
            if r.get("id") == cid:
                return r.get("result", r)

    def js(self, code):
        r = self.call("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise AssertionError(f"JS: {r['exceptionDetails'].get('exception', {}).get('description')}")
        return r.get("result", {}).get("value")

    def size(self, w, h, mobile=False, scale=1):
        self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=mobile)

    def wait(self, cond, timeout=8.0):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(cond):
                return True
            time.sleep(0.1)
        return False

    def screenshot(self, path, full=True):
        if full:
            hgt = self.js("Math.max(document.documentElement.scrollHeight, innerHeight)")
            r = self.call("Page.captureScreenshot", captureBeyondViewport=True,
                          clip={"x": 0, "y": 0, "width": self.js("innerWidth"), "height": hgt, "scale": 1})
        else:
            r = self.call("Page.captureScreenshot")
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["data"]))

    def close(self):
        self.s.close()
        self.p.terminate()
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()
        self.dir.cleanup()
