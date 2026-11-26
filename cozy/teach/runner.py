"""Esme teach mode (M3b, plan R1 3k): run a lesson in the REAL Bois D'Arc Design window and record it.

A lesson is a JSON script of steps (say / do / pause) that Joe can edit. Each step:
    {"title": "Send to Cozy CAM", "caption": "COZY > Send", "say": "...", "do": [actions], "pause": 1.0, "why": "cam"}
Actions (all through the window's control channel - real egui input, drawn by its agent cursor, so a recording carries it):
    {"click": "<command id>"}        the command's toolbar button (opening its panel's drop-down first when it sits in one)
    {"click": "toolbar_tab:COZY"}    any drawn handle by name
    {"key": "Escape"}                a key
    {"view": "iso"}                  turn the view (animated)
    {"hold": 4}                      let it be seen
    {"wait": "cozy"}                 until the COZY panel's button work ends (`ui.cozy` busy = null)
    {"wait": "job"}                  until the COZY panel's job (CAM generate) ends
"why": "cam" makes Esme read the CAM Why lines (the decision helper's reasons, plan 3j) while the step runs.

Safety (plan 3k.7): the lesson runs on a COPY - a private engine with its own projects folder inside the lesson folder,
a new design in the window - and publishes only into the lesson folder (the design's publish_folder, checked before the
click); it never touches River, the REMOVABLE_USB_DRIVE or the Masso. It needs the screen to itself: it waits until Joe has been
idle (or `--force`).

    py -m cozy.teach.runner LESSON.json OUT_DIR [--dry] [--force] [--display 2]
-> OUT_DIR/<stem>.mp4 (video + Esme's voice), <stem>_voice.wav, <stem>.edl (DaVinci markers), .srt, _chapters.txt, _steps.json"""
import argparse
import json
import os
import subprocess
import sys
import time
import wave

from . import control as C
from . import markers, speech

FFMPEG = os.environ.get("COZY_FFMPEG", r"/path/to/workspace\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe"
                        r"\ffmpeg-8.1.1-full_build\bin\ffmpeg.exe")
FORBIDDEN = ("\\river\\", "/river/", "REMOVABLE_USB_DRIVE")
# the lesson window's control port and its private engine's: two lessons (or a window Joe has open on 7891) never share them
LESSON_PORT = int(os.environ.get("COZY_LESSON_PORT", 7891))
ENGINE_PORT = int(os.environ.get("COZY_LESSON_ENGINE_PORT", 8791 + 100))
ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # the engine repo
FPS = 30
CEILING = int(32767 * 10 ** (-1 / 20))      # a voice line's loudest sample: -1 dB (10-23: a line came out of the voice at 0 dB)


def start_engine(limit=300):
    """The lesson's private engine, started here and waited for (10-23: started by the window on the first COZY click, it took
    more than the window's 60 s while Rowan was busy building, and Send failed on camera). Its env: the lesson's COZY_PORT and
    COZY_PROJECTS (set by open_window)."""
    import urllib.request
    assert os.environ.get("COZY_PORT") == str(ENGINE_PORT), "the lesson engine runs only on the lesson's port"
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    subprocess.Popen([pyw if os.path.exists(pyw) else sys.executable, "-m", "cozy.server"], cwd=ENGINE_DIR, creationflags=C.NOWIN,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    t = time.time()
    while time.time() - t < limit:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{ENGINE_PORT}/health", timeout=3)
            return
        except OSError:
            time.sleep(1)
    raise SystemExit(f"the lesson's engine did not answer on {ENGINE_PORT} in {limit} s")


def _safe_folder(path):
    p = os.path.abspath(path).lower()
    if any(f in p + "\\" for f in FORBIDDEN) or p.startswith("d:"):
        raise SystemExit(f"teach mode never publishes to River / the REMOVABLE_USB_DRIVE: {path}")
    return os.path.abspath(path)


def stop_port(port):
    """Kill whatever listens on 127.0.0.1:port (the lesson's private engine): a lesson must never talk to a leftover engine
    from another take (it would write into THAT take's folder). Only ever called with the lesson port, never 8765."""
    assert port != 8765, "never the shop's own engine"
    for _ in range(10):
        r = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, creationflags=C.NOWIN).stdout
        pids = {ln.split()[-1] for ln in r.splitlines() if f"127.0.0.1:{port} " in ln and "LISTENING" in ln}
        if not pids:
            return
        for pid in pids:
            subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, creationflags=C.NOWIN)
        time.sleep(0.5)
    raise SystemExit(f"something keeps listening on the lesson's engine port {port}")


class Lesson:
    def __init__(self, lesson, out, dry=False, display=2, log=print):
        self.lesson, self.out, self.dry, self.display, self.log = lesson, _safe_folder(out), dry, display, log
        self.voice_dir = os.path.join(self.out, "voice")
        self.steps, self.clips, self.t0 = [], [], None
        self.c = None

    # ------------------------------------------------------------------ the window
    def open_window(self):
        os.makedirs(self.out, exist_ok=True)
        stop_port(ENGINE_PORT)                                              # a fresh private engine for this take
        os.environ.update(COZY_PORT=str(ENGINE_PORT), COZY_PROJECTS=os.path.join(self.out, "projects"),   # the private engine
                          # the lesson window's own autosave + crash folders: no "Recover unsaved design?" left by another run
                          # pops up on camera, and its autosaves never land in Joe's real recovery folder
                          SOLIDCRAFT_RECOVERY_DIR=os.path.join(self.out, "window", "recovery"),
                          SOLIDCRAFT_CRASH_DIR=os.path.join(self.out, "window", "crashes"))
        start_engine()
        self.c = C.launch(LESSON_PORT)
        hwnd = None
        for _ in range(40):
            hwnd, _title = C.find_window(pid=self.c.pid)                     # OUR window, never one Joe has open
            if hwnd:
                break
            time.sleep(0.5)
        if not hwnd:
            raise SystemExit("the Bois D'Arc Design window did not appear")
        self.rect = (1920 * (self.display - 1), 0, 1920, 1032)               # above the taskbar
        C.place(hwnd, *self.rect)
        self.hwnd = hwnd
        time.sleep(1.5)
        self.c.call("ui.home", {"open": False})
        self.c.call("ui.documents", {"action": "new"})
        # the shop works in inches: a new design starts in mm, and a class must not show 152.40 for a 6 in board
        self.c.call("engine.execute", {"command": "document.units", "params": {"units": self.lesson.get("units", "in")}, "animate": False})
        self.c.call("ui.agent_cursor", {"show": True, "speed": 1, "follow_camera": False})
        self.c.call("ui.caption", {"text": ""})

    def close_window(self):
        try:
            self.c.call("ui.caption", {"text": ""})
            self.c.close()
        except Exception:
            pass
        subprocess.run(["taskkill", "/F", "/PID", str(self.c.pid)], capture_output=True, creationflags=C.NOWIN)
        stop_port(ENGINE_PORT)                                              # the lesson's private engine goes with it

    # ------------------------------------------------------------------ actions
    def click(self, name):
        if name.endswith("cozy.cam.publish"):                              # never River: the design must name the lesson folder
            shop = self.c.call("engine.execute", {"command": "cozy.shop", "params": {}, "animate": False}) or {}
            dest = shop.get("publish_folder", "")
            if not dest or _safe_folder(dest) != getattr(self, "publish_ok", None):
                raise SystemExit(f"teach mode: Publish refused, the copy's publish folder is {dest!r}")
        at = self.c.handle(name) or self.c.handle(f"toolbar:{name}")
        if at is None and "." in name and ":" not in name:                 # a command in a panel's drop-down: open it first
            cmds = self.c.call("engine.commands") or []
            cmds = cmds.get("commands", []) if isinstance(cmds, dict) else cmds
            spec = next((s for s in cmds if isinstance(s, dict) and s.get("id") == name), None)
            if spec:
                pa = self.c.handle(f"panel:{spec['tab']}:{spec['panel']}")
                if pa:
                    self.c.call("ui.click", {"x": pa[0], "y": pa[1], "glide": True})
                    time.sleep(0.4)
                    at = self.c.handle(f"dropdown:{name}") or self.c.handle(f"toolbar:{name}")
        if at is None:
            raise RuntimeError(f"no button on screen for {name}")
        self.c.call("ui.click", {"x": at[0], "y": at[1], "glide": True})

    def pick(self, where):
        """A click on the model: a point of the sketch being drawn or of the world (inches, as the lesson is written; the window
        works in mm), or the middle of an origin plane's square."""
        w = dict(where)
        for k in ("sketch", "world"):
            if f"{k}_in" in w:
                w[k] = [v * 25.4 for v in w.pop(f"{k}_in")]
        at = self.c.call("ui.at", w)
        if not at:
            raise RuntimeError(f"no point on screen for {where}")
        self.c.call("ui.click", {"x": at[0], "y": at[1], "glide": True})

    def rename(self, old, new):
        at = self.c.handle(f"row:{old}")
        if at is None:
            raise RuntimeError(f"rename: no browser row {old!r} on screen")
        self.c.call("ui.click", {"x": at[0], "y": at[1], "glide": True})   # select the row, then F2 (as in Fusion)
        time.sleep(0.3)
        self.c.call("ui.key", {"key": "F2"})
        time.sleep(0.4)
        self.c.call("ui.key", {"key": "A", "ctrl": True})                  # the old name all selected: typing replaces it
        self.c.call("ui.text", {"text": new})
        time.sleep(0.3)
        self.c.call("ui.key", {"key": "Enter"})
        time.sleep(0.4)
        if self.c.handle(f"row:{new}") is None:
            raise RuntimeError(f"rename: {old!r} did not become {new!r}")

    def replay(self, name):
        with open(os.path.join(os.path.dirname(__file__), "lessons", name), encoding="utf-8") as f:
            steps = json.load(f)["steps"]
        self.c.call("ui.agent_cursor", {"speed": 5})
        for st in steps:
            for a in st.get("do", []) + st.get("after", []):
                self.act({"hold": min(float(a["hold"]), 0.3)} if "hold" in a else a)
        self.c.call("ui.agent_cursor", {"speed": 1})

    def check_published(self, want):
        """The programs Publish wrote into the lesson folder: at least `min`, each named the shop way (Joe 10-14: the date and
        what it is - no tool numbers, no codes)."""
        import re
        dest = getattr(self, "publish_ok", None)
        if not dest:
            raise RuntimeError("published: the lesson never pointed Publish at its folder (publish_here)")
        ncs = [f for _, _, fs in os.walk(dest) for f in fs if f.lower().endswith(".nc")]
        if len(ncs) < want.get("min", 1):
            raise RuntimeError(f"published: {len(ncs)} programs in {dest}, the lesson needs {want.get('min', 1)}")
        bad = [f for f in ncs if not re.match(r"\d{2}-\d{2}-\d{4} ", f) or "_" in f or re.search(r"\bT\d+\b", f)]
        if bad:
            raise RuntimeError(f"published: not named the shop way: {bad}")
        self.log(f"  published {len(ncs)}: {sorted(ncs)}")

    def check(self, want, tol_in=0.001):
        """The body the lesson made, measured by the window's engine: its box size within `tol_in` of `size_in` (inches)."""
        r = self.c.call("engine.execute", {"command": "inspect.measure", "params": {"body": want["body"]}, "animate": False}) or {}
        b = next((x for x in r.get("bodies", []) if x.get("name") == want["body"]), None)
        if b is None:
            raise RuntimeError(f"check: no body {want['body']}")
        got = [(hi - lo) / 25.4 for lo, hi in zip(b["bbox"]["min"], b["bbox"]["max"])]
        if "size_in" in want and any(abs(g - w) > tol_in for g, w in zip(sorted(got), sorted(want["size_in"]))):
            raise RuntimeError(f"check: {want['body']} is {[round(g, 4) for g in got]} in, the lesson made it {want['size_in']}")
        vol = b["volume_mm3"] / 25.4 ** 3 if "volume_mm3" in b else None
        if "volume_in3" in want and (vol is None or abs(vol - want["volume_in3"]) > 1e-4 * max(1.0, want["volume_in3"])):
            raise RuntimeError(f"check: {want['body']} holds {vol} cu in, the lesson made it {want['volume_in3']}")
        # the centre of mass moves with every cut's size, place and depth: a dado 1/64 off shows here when the volume can't
        com = [v / 25.4 for v in b.get("center_of_mass") or []]
        if "center_in" in want and (len(com) != 3 or any(abs(g - w) > 1e-4 for g, w in zip(com, want["center_in"]))):
            raise RuntimeError(f"check: {want['body']}'s centre is {[round(g, 5) for g in com]} in, the lesson's is {want['center_in']}")
        self.log(f"  check {want['body']}: {[round(g, 4) for g in got]} in" + (f", {vol:.4f} cu in" if vol is not None else ""))

    def cozy(self):
        return self.c.call("ui.cozy") or {}

    def wait(self, what, limit=900):
        """Until the COZY panel's work ends. The click that starts it is answered before the panel marks itself busy, so a
        first look can see it idle: idle counts as done once busy was seen, or after 2 s of never seeing it start."""
        t, seen = time.time(), False
        while time.time() - t < limit:
            s = self.cozy()
            busy = s.get("busy") or (what == "job" and s.get("job"))
            if busy:
                seen = True
            elif seen or time.time() - t > 2.0:
                return s
            time.sleep(0.5)
        raise RuntimeError(f"waited {limit} s for {what}")

    def act(self, a):
        if "click" in a:
            self.click(a["click"])
        elif "double" in a:                                                 # {"double": "row:Sketch2"}: a double-click (edit a sketch)
            at = self.c.handle(a["double"])
            if at is None:
                raise RuntimeError(f"no {a['double']} on screen to double-click")
            self.c.call("ui.click", {"x": at[0], "y": at[1], "glide": True, "double": True})
        elif "key" in a:
            self.c.call("ui.key", {"key": a["key"]})
        elif "view" in a:
            self.c.call("ui.view", {"view": a["view"], "animate": True})
            time.sleep(0.8)
            self.c.call("ui.view", {"view": "fit", "animate": True})            # the whole design in the frame
        elif "set" in a:                                                    # {"set": {"Distance": "3/4 in"}}: a dialog field by its row label
            for label, value in a["set"].items():
                self.click(f"dialog:{label}")                               # a clicked field has its whole value selected (L2 #19)
                time.sleep(0.3)
                self.c.call("ui.text", {"text": str(value)})
                time.sleep(0.4)
        elif "choose" in a:                                                 # {"choose": ["Operation", "Cut"]}: a drop-down or icon row
            row, item = a["choose"]
            if self.c.handle(f"dialog:{row}:{item}") is None:               # a closed drop-down: open it first
                self.click(f"dialog:{row}")
                time.sleep(0.4)
            self.click(f"dialog:{row}:{item}")
        elif "pick" in a:                                                   # {"pick": {"sketch_in": [x, y]} | {"world_in": [x, y, z]} | {"plane": "XY"}}
            self.pick(a["pick"])
        elif "type" in a:
            self.c.call("ui.text", {"text": str(a["type"])})
        elif "rename" in a:                                                 # {"rename": ["Body1", "Shelf Side"]}: a browser row, as a
            self.rename(*a["rename"])                                       # person does it (double-click, type, Enter)
        elif "replay" in a:                                                 # {"replay": "dado_across_board.json"}: an earlier lesson's
            self.replay(a["replay"])                                        # clicks, quickly - where this one starts
        elif "published" in a:                                              # {"published": {"min": 2}}: programs written, named the shop way
            self.check_published(a["published"])
        elif "speed" in a:                                                  # {"speed": 4}: the drawn pointer 1x-5x (a quick recap), 1 = teaching
            self.c.call("ui.agent_cursor", {"speed": a["speed"]})
        elif "check" in a:                                                  # {"check": {"body": "Body1", "size_in": [12, 6, 0.75]}}: the
            self.check(a["check"])                                          # lesson proves what it made, or stops
        elif "hold" in a:
            time.sleep(float(a["hold"]))
        elif "wait" in a:
            s = self.wait(a["wait"])
            bad = [x for x in s.get("log", [])[:1] if not x.get("ok")]
            if bad:
                raise RuntimeError(f"the COZY panel says: {bad[0]['text']}")
        elif "publish_here" in a:                                           # the copy publishes into the lesson folder, checked
            dest = os.path.join(self.out, "published")
            self.c.call("engine.execute", {"command": "cozy.shop.set", "params": {"design": {"publish_folder": dest}}, "animate": False})
            self.publish_ok = dest
        elif "name_copy" in a:                                              # the copy's name (programs are named after it)
            self.c.call("engine.execute", {"command": "document.metadata.set", "params": {"key": "project", "value": a["name_copy"]},
                                           "animate": False})
        elif "why_prefetch" in a:
            self.whys = self.why_lines()
        else:
            raise ValueError(f"unknown action {a}")

    # ------------------------------------------------------------------ narration
    def now(self):
        return time.time() - self.t0

    def say(self, text):
        """Esme's line, placed at this moment on the voice track; returns its length."""
        if not text:
            return 0.0
        path, secs = speech.say_wav(text, self.voice_dir)
        self.clips.append((self.now(), path))
        return secs

    def doc(self):
        """The copy's engine document (the private projects folder holds just this one)."""
        projects = os.path.join(self.out, "projects")
        docs = [d for d in os.listdir(projects) if os.path.isdir(os.path.join(projects, d)) and not d.startswith(("_", "."))]
        return docs[0] if len(docs) == 1 else None                         # (.jobs appears once a job has run)

    def why_lines(self):
        """The decision helper's reasons for this design's CAM (plan 3j): [(caption, what Esme says)], setups that share a
        reason said once. Also keeps each setup's name for the progress lines."""
        import urllib.request
        doc = self.doc()
        if not doc:
            return []
        body = json.dumps({"caller": "esme-teach", "command": "cam_tree", "args": {"doc": doc}}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{ENGINE_PORT}/call", body, {"Content-Type": "application/json"})
        tree = (json.load(urllib.request.urlopen(req, timeout=300)) or {}).get("result") or {}
        groups = {}
        self.setup_names = {}
        for st in tree.get("setups", []):
            ops = st.get("ops") or []
            label = str(st.get("label", st.get("id"))).removeprefix(doc + " ").removeprefix("Door ")
            self.setup_names[st.get("id")] = label
            w = (ops[0].get("why") or {}) if ops else {}
            reason = (w.get("tool") if isinstance(w, dict) else str(w)) or ""
            if reason:
                groups.setdefault(reason.rstrip("."), []).append(label)
        out = []
        for reason, labels in groups.items():
            who = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]
            out.append((f"{who}: {reason}.", f"{who}: {speech.spoken(reason)}."))
        return out[:8]

    def finished_setups(self):
        """Setups whose program Generate has written (each gets its own run folder with an NC folder)."""
        doc = self.doc()
        ws = os.path.join(self.out, "projects", doc or "_", "cam", "workspace")
        done = set()
        if os.path.isdir(ws):
            for d in os.listdir(ws):
                if d.startswith("publish-"):
                    continue
                nc = os.path.join(ws, d, "NC")                             # (state.json sits beside the run folders)
                if os.path.isdir(nc) and any(f.endswith(".nc") for f in os.listdir(nc)):
                    done.add(d.rsplit("-", 2)[0])
        return done

    # ------------------------------------------------------------------ the run
    def run(self):
        recorder = None
        self.open_window()
        try:
            if not self.dry:
                recorder = self.record_start()
            self.t0 = time.time()
            self.lead = self.t0 - self.cap0 - 0.35 if recorder else 0.0     # video time = lesson time + lead (ffmpeg's start-up)
            for i, st in enumerate(self.lesson["steps"], 1):
                t = self.now()
                self.c.call("ui.caption", {"text": st.get("caption", st["title"])})
                speaking = self.say(st.get("say", ""))
                for a in st.get("do", []):
                    self.act(a)
                said = st.get("say", "")
                if st.get("why") == "cam":
                    # wait out the opening line, then the reasons one by one, while the job runs
                    time.sleep(max(0.0, speaking - (self.now() - t)) + 0.6)
                    for shown, line in getattr(self, "whys", None) or self.why_lines():
                        self.c.call("ui.caption", {"text": shown if len(shown) < 120 else shown[:117] + "..."})
                        d = self.say(line)
                        said += " " + line
                        time.sleep(d + 0.8)
                        speaking = 0.0
                    self.c.call("ui.caption", {"text": st.get("caption", st["title"])})
                    # then each program as Generate finishes it, until the job ends
                    told = set()
                    while (self.cozy() or {}).get("job"):
                        for sid in sorted(self.finished_setups() - told):
                            told.add(sid)
                            name = getattr(self, "setup_names", {}).get(sid, sid)
                            line = f"The {speech.spoken(name)} program is done."
                            self.c.call("ui.caption", {"text": f"{name}: program written"})
                            said += " " + line
                            time.sleep(self.say(line) + 0.5)
                        time.sleep(1.0)
                    self.c.call("ui.caption", {"text": st.get("caption", st["title"])})
                for a in st.get("after", []):
                    self.act(a)
                left = speaking - (self.now() - t)
                time.sleep(max(0.0, left) + float(st.get("pause", 1.0)))
                self.steps.append(dict(n=i, title=st["title"], t=round(t, 3), end=round(self.now(), 3), say=said.strip(),
                                       caption=st.get("caption", st["title"])))
                self.log(f"{i:2d} {st['title']}: {self.steps[-1]['end'] - t:.1f} s")
        finally:
            total = self.now() if self.t0 else 0
            if recorder:
                self.record_stop(recorder)
            self.close_window()
        return self.finish(total)

    # ------------------------------------------------------------------ recording (local screen capture, no cursor of Joe's)
    def record_start(self):
        x, y, w, h = self.rect
        self.raw = os.path.join(self.out, "screen_raw.mkv")
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", str(FPS), "-draw_mouse", "0",
               "-offset_x", str(x), "-offset_y", str(y), "-video_size", f"{w}x{h}", "-i", "desktop",
               "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", self.raw]
        self.cap0 = time.time()
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=open(self.raw + ".log", "w"),
                             creationflags=C.NOWIN)
        time.sleep(1.0)                                                    # the capture is running before the first step
        return p

    def record_stop(self, p):
        try:
            p.communicate(b"q", timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()

    def voice_track(self, total, path):
        """Every line at its moment, one mono 24 kHz track the length of the video."""
        import numpy as np
        rate = 24000
        track = np.zeros(int((total + 2) * rate), dtype=np.int16)
        for at, wav in self.clips:
            with wave.open(wav) as w:
                rate = w.getframerate()
                pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
            peak = int(np.abs(pcm.astype(np.int32)).max()) if len(pcm) else 0
            if peak > CEILING:                                              # a line the voice made at full scale: down to -1 dB
                pcm = (pcm.astype(np.float64) * (CEILING / peak)).astype(np.int16)
            i = int(at * rate)
            n = min(len(pcm), len(track) - i)
            if n > 0:
                track[i:i + n] = np.clip(track[i:i + n].astype(np.int32) + pcm[:n], -32768, 32767)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(track.tobytes())

    def finish(self, total):
        stem = self.lesson.get("stem", "esme_lesson")
        lead = getattr(self, "lead", 0.0)
        on_video = [dict(s, t=round(s["t"] + lead, 3), end=round(s["end"] + lead, 3)) for s in self.steps]
        res = dict(steps=len(self.steps), seconds=round(total, 1), files=markers.write_all(on_video, self.out, stem))
        if self.dry:
            return res
        voice = os.path.join(self.out, f"{stem}_voice.wav")
        self.voice_track(total, voice)
        mp4 = os.path.join(self.out, f"{stem}.mp4")
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", self.raw, "-itsoffset", f"{lead:.3f}", "-i", voice,
                        "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", mp4],
                       check=True, creationflags=C.NOWIN)
        res.update(video=mp4, voice=voice)
        return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("lesson")
    ap.add_argument("out")
    ap.add_argument("--dry", action="store_true", help="silent run: no recording, checks every step")
    ap.add_argument("--force", action="store_true", help="skip the idle check")
    ap.add_argument("--display", type=int, default=2)
    a = ap.parse_args(argv)
    lesson = json.load(open(a.lesson, encoding="utf-8"))
    if not a.force:
        while C.idle_seconds() < 120:
            print("waiting: Joe is using this machine", flush=True)
            time.sleep(30)
    res = Lesson(lesson, a.out, dry=a.dry, display=a.display).run()
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
