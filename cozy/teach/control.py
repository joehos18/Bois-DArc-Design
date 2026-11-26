"""Esme teach mode (M3b): the Bois D'Arc Design window's control channel (docs/control-protocol.md in the fork).

`solidcraft.exe --control PORT` listens on 127.0.0.1:PORT for JSON lines; the first request carries the launch's token from
%LOCALAPPDATA%\\SolidCraft\\control\\PORT.token. Pointer input sent here is REAL egui input (the window's own events, drawn
by its agent cursor), so a lesson clicks the actual buttons without touching Joe's mouse."""
import ctypes
import json
import os
import socket
import subprocess
import time

WINDOW = os.environ.get("COZY_SOLIDCRAFT_EXE", r"/path/to/workspace\Tools\cozycad-sc\solidcraft.exe")
NOWIN = 0x08000000


def token_file(port):
    base = os.environ.get("SOLIDCRAFT_CONTROL_DIR") or os.path.join(os.environ["LOCALAPPDATA"], "SolidCraft", "control")
    return os.path.join(base, f"{port}.token")


class ControlError(RuntimeError):
    pass


class Control:
    """One connection to a running window. call() sends one request and returns its result (raises on ok=false)."""

    def __init__(self, port, timeout=90):
        self.port, self.timeout, self.sock, self.buf, self.n = port, timeout, None, b"", 0

    def connect(self, wait=60):
        tf, t0 = token_file(self.port), time.time()
        while True:
            try:
                tok = open(tf).read().strip()
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=self.timeout)
                self.token, self.n, self.buf = tok, 0, b""
                return self.call("ui.inspect")
            except (OSError, ControlError):
                if self.sock:
                    self.sock.close()
                    self.sock = None
                if time.time() - t0 > wait:
                    raise ControlError(f"no Bois D'Arc Design window answering on port {self.port}")
                time.sleep(0.5)

    def call(self, method, params=None):
        self.n += 1
        req = {"id": self.n, "method": method, "params": params or {}}
        if self.n == 1:                                   # the first request on a connection carries the token
            req["token"] = self.token
        self.sock.sendall((json.dumps(req) + "\n").encode())
        while b"\n" not in self.buf:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise ControlError("the window closed the connection")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        r = json.loads(line)
        if not r.get("ok"):
            raise ControlError(f"{method}: {r.get('error')}")
        return r.get("result")

    def handle(self, name):
        """The screen point of a drawn handle (toolbar:<cmd>, toolbar_tab:<TAB>, row:<label> ...), or None."""
        for h in self.call("ui.handles", {"prefix": name}) or []:
            if h.get("name") == name:
                return h["x"], h["y"]
        return None

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None


def launch(port, exe=WINDOW):
    """Start the window with its control channel (no console: it is a GUI exe, started through PowerShell so it inherits
    none of our handles). Returns once the channel answers. A port that already answers is another window's (10-23: an orphaned
    lesson window kept 7891, the new one could not listen, and the lesson drove the old one) - refused, never driven."""
    with socket.socket() as s:
        s.settimeout(0.5)
        if s.connect_ex(("127.0.0.1", int(port))) == 0:
            raise ControlError(f"port {port} already has a window listening (another lesson's, or one left open) - close it first; "
                               f"this lesson drives only the window it starts")
    cmd = (f"(Start-Process -PassThru -FilePath '{exe}' -ArgumentList '--control','{port}' "
           f"-WorkingDirectory '{os.path.dirname(exe)}').Id")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd], creationflags=NOWIN, check=True,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    c = Control(port)
    c.pid = int(r.stdout.strip().splitlines()[-1])
    c.connect(wait=90)
    return c


# ------------------------------------------------------------------ the window on screen (Win32, for the recording)

_u32 = ctypes.windll.user32 if os.name == "nt" else None


def find_window(title_part="SolidCraft", pid=None):
    """The top-level window whose title holds `title_part` (or belongs to `pid`)."""
    found = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _):
        if not _u32.IsWindowVisible(h):
            return True
        n = _u32.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n + 1)
        _u32.GetWindowTextW(h, buf, n + 1)
        wpid = ctypes.c_ulong()
        _u32.GetWindowThreadProcessId(h, ctypes.byref(wpid))
        if (pid and wpid.value == pid) or (not pid and title_part.lower() in buf.value.lower()):
            found.append((h, buf.value))
        return True

    _u32.EnumWindows(proto(cb), 0)
    return found[0] if found else (None, None)


def place(hwnd, x, y, w, h):
    """Restore, move and size the window, and bring it to the front."""
    _u32.ShowWindow(hwnd, 9)                              # SW_RESTORE
    _u32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0040)        # SWP_SHOWWINDOW
    _u32.SetForegroundWindow(hwnd)


def idle_seconds():
    """Seconds since Joe last touched the keyboard or mouse (teach mode needs the screen to itself: plan 3k.7)."""
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    li = LII(ctypes.sizeof(LII), 0)
    _u32.GetLastInputInfo(ctypes.byref(li))
    return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0
