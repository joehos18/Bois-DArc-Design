"""The Cozy engine API (plan 3d). One engine, three doors: this Python API, the local HTTP service (cozy.server) and later the MCP
server - the toolbar buttons call the same commands.

  * READ commands can never change anything (they work on an in-memory build of the saved recipe).
  * WRITE commands need the document LOCKED by the caller; every write lands in the change log with before/after hashes.
  * Long commands return a JOB id at once (status / progress / result / cancel / log).
  * Answers are plain JSON numbers and paths - never screen text.
  * There is NO command that talks to the Masso or the REMOVABLE_USB_DRIVE, and none can be added by a plugin."""
import copy
import inspect
import os
import re
import threading
import time

from ..rundate import run as _RD_run          # DATE-1
from .. import fc
from ..libs.shop import Shop
from ..model import partlib
from ..model.design import Design
from . import store as st
from .jobs import JobManager

API_VERSION = "1.0"
FC_LOCK = threading.RLock()          # FreeCAD is not thread-safe: one geometry operation at a time
COMMANDS = {}


def read(fn):
    fn.cozy_kind = "read"
    COMMANDS[fn.__name__] = fn
    return fn


def write(fn):
    """first argument after self is the document; the caller must hold its lock"""
    fn.cozy_kind = "write"
    COMMANDS[fn.__name__] = fn

    def wrapped(self, doc, *a, **kw):
        self.store.require_lock(doc, self.caller)
        before = self._hashes(doc)
        out = fn(self, doc, *a, **kw)
        after = self._hashes(doc)
        self.store.log(doc, self.caller, fn.__name__, dict(args=list(a), **kw), before, after)
        return out

    wrapped.__name__, wrapped.__doc__, wrapped.cozy_kind, wrapped.__wrapped__ = fn.__name__, fn.__doc__, "write", fn
    COMMANDS[fn.__name__] = wrapped
    return wrapped


def job(fn):
    fn.cozy_job = True
    return fn


# Every command registered with its toolbar button and panel (plan M0, for the screens 3j and Esme's teach mode 3k).
UI = {
    "create": ("New Door", "Cozy_NewDoor"), "save_fcstd": ("New Door", "Cozy_NewDoor"),
    "parameters": ("Parameters", "Cozy_Parameters"), "set_parameter": ("Parameters", "Cozy_Parameters"),
    "lock": ("Parameters", "Cozy_Parameters"), "unlock": ("Parameters", "Cozy_Parameters"),
    "tree": ("Component Tree", "Cozy_Tree"), "parts": ("Component Tree", "Cozy_Tree"), "cut_list": ("Cut List", "Cozy_CutList"),
    "run_door_cam": ("Door CAM", "Cozy_DoorCAM"), "job_status": ("Door CAM", "Cozy_DoorCAM"), "cancel": ("Door CAM", "Cozy_DoorCAM"),
    "plugins": ("Plugins", "Cozy_Plugins"), "health": ("Engine Health", "Cozy_Health"),
    "cam_tree": ("CAM", "Cozy_CAM"), "cam_set": ("CAM", "Cozy_CAM"), "cam_generate": ("CAM", "Cozy_CAM"), "cam_publish": ("CAM", "Cozy_CAM"),
    "library": ("Libraries", "Cozy_Libraries"), "set_feed": ("Libraries", "Cozy_Libraries"), "set_tool": ("Libraries", "Cozy_Libraries"),
    "set_plugin_enabled": ("Plugins", "Cozy_Plugins"), "install_plugin": ("Plugins", "Cozy_Plugins"),
    "history": ("Timeline", "Cozy_Timeline"), "versions": ("Timeline", "Cozy_Timeline"), "restore_version": ("Timeline", "Cozy_Timeline"),
    "notes": ("Notes", "Cozy_Notes"), "add_note": ("Notes", "Cozy_Notes"),
    "packet": ("Shop Packet", "Cozy_ShopPacket"), "render": ("Render", "Cozy_Render"),
    "relief_library": ("Relief Library", "Cozy_ReliefLibrary"), "relief_thumb": ("Relief Library", "Cozy_ReliefLibrary"),
    "relief_slots": ("Relief Tools", "Cozy_ReliefTools"), "relief_place": ("Relief Tools", "Cozy_ReliefTools"),
    "relief_edit": ("Relief Tools", "Cozy_ReliefTools"), "relief_preview": ("Relief Tools", "Cozy_ReliefTools"),
    "cozy_create": ("Cozy Create", "Cozy_CozyCreate"), "create_options": ("Cozy Create", "Cozy_CozyCreate"),
    "joints": ("Joints + Motion", "Cozy_Joints"), "motion_check": ("Joints + Motion", "Cozy_Joints"),
    "preflight": ("Pre-flight", "Cozy_Preflight"),
}


def code_version():
    """the git commit of this cozycad (every machine must report the same one - lockstep)"""
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        r = subprocess.run(["git", "-C", root, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5, creationflags=0x08000000)
        return r.stdout.strip() or "unknown"
    except Exception:
        return "unknown"



LOADED_VERSION = code_version()       # the code THIS engine runs (the disk can move on: lockstep pushes, commits)

class Engine:
    """Shared state for every caller: the store, the job manager, the shop libraries and a cache of built designs."""
    _one = None

    def __init__(self, projects=None):
        self.store = st.Store(projects or st.ROOT)
        self.jobs = JobManager(os.path.join(self.store.root, ".jobs"))
        self.shop = Shop()
        self._designs = {}

    @classmethod
    def get(cls):
        if cls._one is None:
            cls._one = Engine()
        return cls._one

    def design(self, doc):
        """the built (in-memory) design for the saved recipe - cached by content hash; rebuilding the same recipe gives the same model"""
        r = self.store.recipe(doc)
        _part_design(doc, r)
        h = st.canon_hash(r)
        d = self._designs.get(doc)
        if d is None or d[0] != h:
            with FC_LOCK:
                if d is not None:
                    _close(d[1])
                des = Design(r, base_dir=self.store.dir(doc))
                des.build(doc_name=f"{doc} {h[:8]}")
            self._designs[doc] = (h, des)
        return self._designs[doc][1]


def _part_design(doc, r):
    """a part design has components; a sign / plate / relief / nest job (MANUFACTURE, the vector tools) has none - say so instead of a
    bare KeyError deep in the model (found by the full UI walk 10-19: Strength and Generate on a vector job)"""
    if "components" not in r:
        kind = str(r.get("kind") or "non-part").replace("_", " ")
        raise ValueError(f"{doc} is a {kind} (made in MANUFACTURE or the vector tools), not a part design - this command works on "
                         f"part designs: Send the design from the window under another name")


def _close(des):
    try:
        fc.load().closeDocument(des.doc.Name)
    except Exception:
        pass


class Cozy:
    """cozy = Cozy("Rowan"); every command names its target document."""

    def __init__(self, caller, engine=None):
        if not caller or not str(caller).strip():
            raise ValueError("every caller has a name (Joe, Rowan, GPT, a plugin)")
        self.caller = str(caller)
        self.engine = engine or Engine.get()
        self.store, self.jobs, self.shop = self.engine.store, self.engine.jobs, self.engine.shop

    def _hashes(self, doc):
        if not self.store.exists(doc):
            return None
        return dict(recipe=self.store.recipe_hash(doc)[:16])

    # ================================================================ READ
    @read
    def api(self):
        """this API: version + every command with read/write, arguments and help (the server publishes it on connect)"""
        out = {}
        for n, f in COMMANDS.items():
            g = getattr(f, "__wrapped__", f)
            sig = [p for p in inspect.signature(g).parameters if p != "self"]
            out[n] = dict(kind=f.cozy_kind, args=sig, job=getattr(g, "cozy_job", False), help=(g.__doc__ or "").strip().split("\n")[0],
                          button=UI.get(n, (None, None))[0], panel=UI.get(n, (None, None))[1])
        return dict(version=API_VERSION, commands=out, never=["send to the Masso", "write to the REMOVABLE_USB_DRIVE", "start the machine"])

    @read
    def health(self):
        """proves the engine can COMPUTE (FreeCAD boolean + numpy), not just answer"""
        import numpy as np
        t = time.time()
        with FC_LOCK:
            FreeCAD = fc.load()
            import Part
            v = Part.makeBox(2, 2, 2).cut(Part.makeBox(1, 1, 1)).Volume
        ok = abs(v - 7.0) < 1e-9 and float(np.ones(3) @ np.ones(3)) == 3.0
        disk = code_version()
        return dict(ok=ok, freecad=".".join(FreeCAD.Version()[:3]), cozy=LOADED_VERSION, cozy_on_disk=disk, stale=disk != LOADED_VERSION,
                    pid=os.getpid(), boolean_volume=round(v, 6), ms=round((time.time() - t) * 1000, 1),
                    api=API_VERSION, documents=len(self.store.documents()), jobs_running=sum(1 for j in self.jobs.list() if j["status"] == "running"))

    @read
    def documents(self):
        """every document with its owner (lock) and latest version"""
        out = []
        for d in self.store.documents():
            v = self.store.versions(d)
            out.append(dict(name=d, lock=self.store.lock_info(d), version=v[-1]["version"] if v else None))
        return out

    @read
    def lock_info(self, doc):
        """who holds the document, since when"""
        return self.store.lock_info(doc)

    @read
    def history(self, doc, last=20):
        """the change log (who changed what)"""
        return self.store.history(doc, last)

    @read
    def versions(self, doc):
        """saved versions (content-hashed)"""
        return self.store.versions(doc)

    @read
    def parameters(self, doc):
        """the parameter sheet: name -> value"""
        d = self.engine.design(doc)
        out = {}
        for key, dd in d.defs.items():
            if dd["kind"] == "assembly" and dd.get("part_type"):
                pt = partlib.get(dd["part_type"])
                out.update({k: dict(value=d.params.get(k, v), note=pt.PARAMS[k][1]) for k, v in pt.DEFAULTS.items()})
        return out

    @read
    def tree(self, doc):
        """the whole component tree: local + world boxes, volumes, body counts, links, mirrors (LEFT), shop data, joints"""
        with FC_LOCK:
            return self.engine.design(doc).tree()

    @read
    def parts(self, doc):
        """flat list of every wood part occurrence (path, component, side, world box, volume)"""
        out = []

        def walk(n):
            if n["kind"] == "part":
                out.append({k: n[k] for k in ("path", "name", "component", "linked", "mirrored", "side", "world_box", "volume")})
            for c in n.get("children", []):
                walk(c)
        walk(self.tree(doc))
        return out

    @read
    def cut_list(self, doc):
        """cut list from the components (qty counted from the instances)"""
        with FC_LOCK:
            return self.engine.design(doc).cut_list()

    @read
    def machines(self):
        """machine profiles"""
        return {m: self.shop.machine(m) for m in self.shop.machines()}

    @read
    def tools(self, cnc_only=True):
        """the tool library (numbers owned by the library)"""
        return [t for t in self.shop.tools() if t.get("number") or not cnc_only]

    @read
    def feed(self, tool, material, op):
        """the feeds an operation will use (Joe's always win)"""
        return self.shop.feed(tool, material, op)

    @read
    def part_types(self):
        """parametric part types and their parameters"""
        return {n: {k: dict(value=v, note=nt) for k, (v, nt) in partlib.get(n).PARAMS.items()} for n in partlib.names()}

    @read
    def job_status(self, job_id, log=False):
        """a job's status, progress, step, result (and log)"""
        return self.jobs.status(job_id, log)

    @read
    def job_list(self):
        """every job this engine has run"""
        return self.jobs.list()

    @read
    def plugins(self):
        """installed plugins (manifest, enabled, API warnings)"""
        from ..plugins import loader
        return loader.discover()

    # ================================================================ LOCKS (the caller's own)
    def lock(self, doc, note=""):
        """take the document (fails with 'locked by X since HH:MM' when someone else has it)"""
        return self.store.lock(doc, self.caller, note)

    def unlock(self, doc):
        return self.store.unlock(doc, self.caller)

    def break_lock(self, doc, reason):
        return self.store.break_lock(doc, self.caller, reason)

    COMMANDS.update(lock=lock, unlock=unlock, break_lock=break_lock)
    lock.cozy_kind = unlock.cozy_kind = break_lock.cozy_kind = "lock"

    # ================================================================ WRITE
    def create(self, doc, recipe):
        """new document from a recipe; the caller becomes its owner (locked). Idempotent: the same recipe twice = one document."""
        def adopted(r):                          # outside relief files become copies in <project>/assets (a design works on any machine)
            r = copy.deepcopy(r)
            r["reliefs"] = {k: (v if not os.path.isabs(v) else f"assets/{k}_v1.png") for k, v in r.get("reliefs", {}).items()}
            return r
        if self.store.exists(doc):
            if st.canon_hash(self.store.recipe(doc)) in (st.canon_hash(recipe), st.canon_hash(adopted(recipe))):
                return dict(doc=doc, created=False, version=self.store.versions(doc)[-1]["version"])
            raise FileExistsError(f"{doc} already exists with a different recipe - open it and change parameters instead")
        Design(copy.deepcopy(recipe), base_dir=self.store.dir(doc))   # validate (part types, components) before anything is written
        from ..relief.assets import check_slot
        for k, v in recipe.get("reliefs", {}).items():
            check_slot(k)
            if os.path.isabs(v) and not os.path.exists(v):
                raise FileNotFoundError(f"relief {k}: {v} is not on this machine")
        self.store.lock(doc, self.caller, "created")
        from ..relief import assets as ra
        for k, v in recipe.get("reliefs", {}).items():
            if os.path.isabs(v):
                rel, _ = ra.adopt(self.store, doc, k, v, dict(op="adopt", source=v, by=self.caller, time=time.strftime("%Y-%m-%d %H:%M:%S")))
                assert rel == f"assets/{k}_v1.png", rel
        recipe = adopted(recipe)
        v, h, _ = self.store.save_recipe(doc, recipe)
        self.store.log(doc, self.caller, "create", dict(name=recipe.get("name")), None, dict(recipe=h[:16]))
        return dict(doc=doc, created=True, version=v)

    COMMANDS["create"] = create
    create.cozy_kind = "write"

    @_RD_run                                                     # DATE-1: a Send is one run
    def import_solidcraft(self, doc, export, reliefs=None, name=None):
        """a design from the SolidCraft front end (file.export json): copied into the project, read and PROVED against SolidCraft's
        own kernel numbers (cozy.sc.importer), then the recipe points at the copy. New doc = created and locked to the caller; an
        existing doc (the caller must hold its lock) gets the next source version - the model rebuilds from it."""
        import shutil
        from ..sc import cli as sccli, importer as sci
        export = os.path.abspath(export)
        if not os.path.isfile(export):
            raise FileNotFoundError(f"no SolidCraft export at {export}")
        exists = self.store.exists(doc)
        if exists:                                              # #236: someone else's doc is refused BEFORE the minutes-long eval
            self.store.require_lock(doc, self.caller)
        from ..sc import body_route as sbr
        ev = os.path.splitext(export)[0] + ".eval.json"
        if sbr.needs_body(export):                              # body-route parts: the eval + their analysis in ONE load (read_design)
            pass
        elif not os.path.exists(ev) or os.path.getmtime(ev) < os.path.getmtime(export):
            sccli.evaluate(export, ev)
        data = sci.read_design(export, ev)                      # refuses anything it cannot prove
        adir = self.store.p(doc, "assets")
        os.makedirs(adir, exist_ok=True)
        stem = re.sub(r"[^a-z0-9]+", "_", (name or doc).lower()).strip("_")
        n = 1
        while os.path.exists(os.path.join(adir, f"{stem}_sc_v{n}.json")):
            n += 1
        prev = os.path.join(adir, f"{stem}_sc_v{n - 1}.json") if n > 1 else None
        if prev and sci.load(prev) == sci.load(export):
            rel = f"assets/{stem}_sc_v{n - 1}.json"
        else:
            rel = f"assets/{stem}_sc_v{n}.json"
            shutil.copy2(export, os.path.join(adir, f"{stem}_sc_v{n}.json"))
            shutil.copy2(ev, os.path.join(adir, f"{stem}_sc_v{n}.eval.json"))
        dst = os.path.join(self.store.dir(doc), *rel.split("/"))
        if os.path.isdir(sbr.art_dir(export)) and sbr.load_analysis(dst) is None:
            sbr.copy_artifacts(export, dst)                     # the exact bodies' analysis goes with the source
        from ..sc import proof_cache                            # option 2 (10-29): the proven import for the Rust planner
        try:
            proof_cache.write(dst, data, freecad_version=proof_cache.freecad_version())
        except (OSError, TypeError, ValueError) as e:           # Send stands; the Rust side then refuses this design (no file)
            print(f"proof cache not written: {type(e).__name__}: {e}")
        asm = data["assembly"]
        if not exists:
            recipe = {"name": name or doc, "units": "in", "params": {}, "components": {asm: {"type": "solidcraft", "source": rel}},
                      "root": asm, "reliefs": dict(reliefs or {}), "source": dict(app="SolidCraft", file=export, sha256=data["sha256"])}
            out = self.create(doc, recipe)
        else:
            r = self.store.recipe(doc)
            _part_design(doc, r)
            r["components"][asm] = {"type": "solidcraft", "source": rel}
            r["source"] = dict(app="SolidCraft", file=export, sha256=data["sha256"])
            if reliefs:
                r["reliefs"].update(reliefs)
            Design(copy.deepcopy(r), base_dir=self.store.dir(doc))
            v, h, _ = self.store.save_recipe(doc, r)
            self.store.log(doc, self.caller, "import_solidcraft", dict(export=export, source=rel), None, dict(recipe=h[:16]))
            out = dict(doc=doc, created=False, version=v)
        out.update(source=rel, proof=data["proof"], components=[o["name"] for o in data["occurrences"]], routes=data.get("routes", {}),
                   tool_bodies=data.get("tool_bodies", []))
        from ..cam import body_jobs, mixed_door
        # every exact-body part's CAM as vector jobs (cam_tree shows them); a door's too - its joinery stays the door's (10-23 #142)
        if body_jobs.is_body_design(self, doc) or mixed_door.is_mixed(self, doc):
            try:
                idx = body_jobs.sync(self, doc)
                out["body_jobs"] = dict(jobs=len(idx["jobs"]), hand_work=idx["hand"], blocked=idx["blocked"])
            except Exception as e:                              # the import stands; the CAM tree says what is missing
                out["body_jobs"] = dict(error=f"{type(e).__name__}: {e}")
        return out

    COMMANDS["import_solidcraft"] = import_solidcraft
    import_solidcraft.cozy_kind = "write"

    @write
    def set_parameter(self, doc, name, value):
        """change one parameter; the model is rebuilt and PROVES it moved (a parameter that changes nothing is an orphan - refused)"""
        r = self.store.recipe(doc)
        before = self._geom(doc)
        known = set()
        for c in r["components"].values():
            if c.get("type") == "solidcraft":
                raise ValueError(f"{doc}: its parameters live in SolidCraft - change {name} there (parameters.set), export, then import again")
            if "type" in c:
                known |= set(partlib.get(c["type"]).DEFAULTS)
        if name not in known:
            raise KeyError(f"no parameter {name!r}; known: {sorted(known)}")
        from ..units import parse
        value = parse(value)                         # 1-3/4, 15/16, 10.375 or 12 mm
        old = r.setdefault("params", {}).get(name)
        cur = self.parameters(doc)[name]["value"]
        if float(cur) == float(value):
            return dict(version=self.store.versions(doc)[-1]["version"], moved=[], changed_parts=0, note="already that value")
        r["params"][name] = float(value)
        Design(copy.deepcopy(r), base_dir=self.store.dir(doc))
        v, h, _ = self.store.save_recipe(doc, r)
        after = self._geom(doc)
        moved = {k: (before.get(k), after.get(k)) for k in set(before) | set(after) if before.get(k) != after.get(k)}
        if not moved:
            if old is None:
                r["params"].pop(name, None)
            else:
                r["params"][name] = old
            self.store.save_recipe(doc, r)
            raise ValueError(f"{name} = {value} did not move the model - orphan parameter (reverted)")
        return dict(version=v, moved=sorted(moved), changed_parts=len(moved))

    def _geom(self, doc):
        with FC_LOCK:
            t = self.engine.design(doc).tree()
        out = {}

        def walk(n):
            if n["kind"] == "part":
                out[n["path"]] = (n["volume"], tuple(n["world_box"]))
            for c in n.get("children", []):
                walk(c)
        walk(t)
        return out

    @write
    def make_independent(self, doc, use_path):
        """break the link of one use (path parent/.../name): it gets its own copy of the definition, other copies stay linked"""
        r = self.store.recipe(doc)
        parts = use_path.split("/")
        d = Design(copy.deepcopy(r), base_dir=self.store.dir(doc))
        occ = next((o for o in d.occurrences() if o.path == use_path), None)
        if occ is None:
            raise KeyError(use_path)
        if "/" in occ.comp:
            raise ValueError("uses inside a part type are rebuilt from its parameters - make the whole part-type component independent")
        new = f"{occ.comp}_{parts[-1]}"
        r["components"][new] = copy.deepcopy(r["components"][occ.comp])
        for ch in r["components"][occ.parent.comp]["children"]:
            if ch["name"] == occ.name:
                ch["component"] = new
        v, h, _ = self.store.save_recipe(doc, r)
        return dict(version=v, component=new)

    @write
    def restore_version(self, doc, version):
        """undo by version: the saved recipe of that version becomes the current one (a NEW version - history is kept)"""
        r = self.store.version_recipe(doc, int(version))
        v, h, _ = self.store.save_recipe(doc, r)
        return dict(version=v, restored_from=int(version))

    @write
    def save_fcstd(self, doc):
        """write <doc>.FCStd (the model Joe opens in FreeCAD) from the current recipe"""
        path = self.store.p(doc, f"{st.slug(doc)}.FCStd")
        with FC_LOCK:
            des = self.engine.design(doc)
            des.doc.saveAs(path)
        return dict(path=path, bytes=os.path.getsize(path))


    # ================================================================ CAM + PUBLISH (M1: the frame-and-panel door)
    @read
    def cam_runs(self, doc):
        """CAM runs of a document: folder, all_pass, programs"""
        import json as _j
        d = self.store.p(doc, "cam")
        out = []
        for r in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            f = os.path.join(d, r, "cam_summary.json")
            if os.path.exists(f):
                with open(f) as fh:
                    s = _j.load(fh)
                out.append(dict(run=r, folder=os.path.join(d, r), all_pass=s["all_pass"], files=s["files"], seconds=s["seconds"]))
        return out

    @write
    def run_door_cam(self, doc, date=None, relief_map=None):
        """JOB: CAM for the door from the FreeCAD model (joinery + relief plugins, CozyCheck); returns the job id at once"""
        from ..cam import door_cam
        import datetime as _dt
        from .. import rundate as _RD
        date = date or _RD.job_date()              # (DATE-1)
        r = self.store.recipe(doc)
        from ..relief.assets import resolve
        relief_map = relief_map or resolve(self.store, doc, r.get("reliefs", {}).get("door_field"))
        out = self.store.p(doc, "cam", time.strftime("%Y%m%d-%H%M%S"))
        return self.submit(lambda ctx: door_cam.run(self, doc, out, relief_map, date=date, log=ctx.log), kind="door CAM", time_limit=3600)

    @write
    def publish_run(self, doc, run, dest_nc):
        """copy a PASSED CAM run to dest_nc (River) with a hash check + READ FIRST + CUT LIST; never the REMOVABLE_USB_DRIVE / a stick"""
        import json as _j
        from .. import publish as pub
        from ..cam import read_first
        folder = self.store.p(doc, "cam", run)
        with open(os.path.join(folder, "cam_summary.json")) as fh:
            s = _j.load(fh)
        cmp_ = None
        if os.path.exists(os.path.join(folder, "compare.json")):
            with open(os.path.join(folder, "compare.json")) as fh:
                cmp_ = _j.load(fh)
        with FC_LOCK:
            cl = self.engine.design(doc).cut_list()
        hours = read_first.write(s, cl, folder, cmp_)
        extra = [os.path.join(folder, "READ FIRST.md"), os.path.join(folder, "CUT LIST.md")]
        for k in ("READ FIRST.pdf", "CUT LIST.pdf", "compare.md"):
            if os.path.exists(os.path.join(folder, k)):
                extra.append(os.path.join(folder, k))
        man = pub.publish(s, dest_nc, extra, self.caller)
        man["machine_hours"] = round(hours / 60, 2)
        return man

    # ================================================================ SHOP PACKET (3l-5)
    @read
    def packet(self, doc):
        """the shop packet PDF from the model: cover render, cut list, a drawing sheet per part, assembly order, clamp sheet, READ FIRST"""
        from .. import packet as pk
        return pk.build(self, doc)

    # ================================================================ ESME VOICE (3l-1)
    def voice(self, text, doc=None, confirm=False):
        """a spoken sentence -> the same commands (reads answer at once with a sentence to say; writes need confirm=True; views go to the screen)"""
        from .. import voice as v
        return v.handle(self, str(text), doc, bool(confirm))

    COMMANDS["voice"] = voice
    voice.cozy_kind = "voice"

    # ================================================================ RENDERS (3l-6)
    @write
    def render(self, doc, wood="pine", samples=128, portrait=False):
        """JOB: a photoreal picture of the design (Blender showcase set on GOLF_SIM; the golf sim always has priority)"""
        from .. import render as rnd
        if wood not in ("pine", "walnut", "oak"):
            raise ValueError("wood: pine, walnut or oak")
        return self.submit(lambda ctx: rnd.render(self, doc, wood, int(samples), bool(portrait), ctx.log), kind="render", time_limit=2400)

    # ================================================================ JOINTS, MOTION, PRE-FLIGHT (3g-5, 3c)
    @read
    def joints(self, doc):
        """motion joints (revolute doors, slider drawers) with their limits - glued woodworking joints are Fixed and listed in the tree"""
        from ..model import motion
        with FC_LOCK:
            return motion.motion_joints(self.engine.design(doc))

    @read
    def motion_check(self, doc, joint_id, steps=12):
        """sweep one joint through its range: clear, or the first angle / travel that hits and what it hits"""
        from ..model import motion
        with FC_LOCK:
            return motion.motion_check(self.engine.design(doc), joint_id, int(steps))      # validated inside

    @read
    def preflight(self, doc):
        """the design checks before CAM: sketches fully constrained, one wood body per part, no interference, every glued joint touches"""
        from ..model import motion
        with FC_LOCK:
            return motion.preflight(self.engine.design(doc))

    # ================================================================ RELIEFS (3h): library in place, design copies, tools, Cozy Create
    @read
    def relief_library(self, query="", limit=200):
        """search the relief library (our relief folders, read in place): acanthus, horse, rose ..."""
        from ..relief import library
        return library.search(query, limit)

    @read
    def relief_thumb(self, id):
        """a shaded thumbnail of a library relief (made once, cached)"""
        from ..relief import library
        return library.thumb(id)

    @read
    def relief_slots(self, doc):
        """the reliefs a design carries: slot, its current copy, carved size + depth, how it was made"""
        from ..relief import assets as ra
        r = self.store.recipe(doc)
        sizes = ra.slot_sizes(r, self.store.dir(doc))
        return [dict(slot=k, asset=v, w_in=sizes.get(k, (None,) * 3)[0], h_in=sizes.get(k, (None,) * 3)[1], depth_in=sizes.get(k, (None,) * 3)[2],
                     history=ra.history(self.store, doc, v)) for k, v in r.get("reliefs", {}).items()]

    @write
    def relief_place(self, doc, id, slot):
        """put a COPY of a library relief into the design's slot (a new version; the library file is never touched)"""
        from ..relief import assets as ra, library
        ra.check_slot(slot, ra.slot_sizes(self.store.recipe(doc), self.store.dir(doc)))
        e = library.get(id)
        rel, n = ra.adopt(self.store, doc, slot, e["path"], dict(op="place", library_id=id, source=e["path"], by=self.caller,
                                                                time=time.strftime("%Y-%m-%d %H:%M:%S")))
        r = self.store.recipe(doc)
        r.setdefault("reliefs", {})[slot] = rel
        v, h, _ = self.store.save_recipe(doc, r)
        return dict(slot=slot, asset=rel, version=v)

    @write
    def relief_edit(self, doc, slot, op, **params):
        """one relief tool on a slot (scale_depth, smooth, flatten, lift_background, feather, mirror, crop, combine) -> a NEW version.
        A smooth, a lift, a feather, and a crop typed as a fraction stay that size. A depth factor and a flatten power stay numbers."""
        from ..relief import assets as ra
        from ..units import parse
        sizes = {"sigma_in", "amount", "width_in", "x0", "y0", "x1", "y1"}
        clean = {k: parse(v) if k in sizes else v for k, v in params.items()}
        r = self.store.recipe(doc)
        ra.check_slot(slot, ra.slot_sizes(r, self.store.dir(doc)))
        if slot not in r.get("reliefs", {}):
            raise KeyError(f"{doc} has no relief slot {slot!r}")
        rel, n = ra.edit(self.store, doc, slot, r["reliefs"][slot], op, ra.slot_sizes(r, self.store.dir(doc))[slot], self.caller, **clean)
        r["reliefs"][slot] = rel
        v, h, _ = self.store.save_recipe(doc, r)
        return dict(slot=slot, asset=rel, version=v)

    @read
    def relief_preview(self, doc, slot):
        """a shaded picture of the slot's relief at its real carved size"""
        from ..relief import assets as ra
        r = self.store.recipe(doc)
        ra.check_slot(slot, r.get("reliefs", {}))
        return ra.preview(self.store, doc, slot, r["reliefs"][slot], ra.slot_sizes(r, self.store.dir(doc))[slot])

    @read
    def create_options(self):
        """Cozy Create engines with what each costs BEFORE it runs (local engines are free)"""
        from ..relief import create
        return create.options()

    def cozy_create(self, picture, engine="marigold", width_in=6.0, depth_in=0.25, name=None):
        """JOB: picture -> relief (engine of your choice) -> GATE at real size -> into the library (shopdata/relief_created)"""
        from ..relief import create
        from ..units import parse
        return create.start(self, picture, engine, parse(width_in), parse(depth_in), name)

    COMMANDS["cozy_create"] = cozy_create
    cozy_create.cozy_kind = "job"

    # ================================================================ CAM WORKSPACE (3j): setups, ops, Why, Joe's choices, lights
    @read
    def cam_tree(self, doc):
        """setups (leaf / flat / carving / rotary) -> operations with bit, feeds, Why lines and a status light (green / yellow stale / red)"""
        from ..cam import workspace
        return workspace.tree(self, doc)

    @write
    def cam_set(self, doc, op_id, field, value):
        """Joe's choice for one operation (bit, feed, plunge, depth per pass): it wins, is remembered, and turns the op yellow until regenerated"""
        from ..cam import workspace
        with workspace.doc_lock(doc):                      # never change a choice in the middle of a generation or publish
            r = workspace.set_choice(self, doc, op_id, field, value)
            v, h, _ = self.store.save_recipe(doc, r)
        return dict(version=v, op=op_id, field=field, value=value)

    @write
    def cam_generate(self, doc, setup_id=None):
        """JOB: generate + CozyCheck ONE setup (or every setup in order when setup_id is empty) - one piece at a time"""
        from ..cam import workspace
        if setup_id:
            t = workspace.tree(self, doc)                      # refuse at once (not inside the job) when an earlier piece has not passed
            ids = [s["id"] for s in t["setups"]]
            if setup_id not in ids:
                raise KeyError(f"no setup {setup_id}; have {ids}")
            blocked = [s["id"] for s in t["setups"][:ids.index(setup_id)] if s["light"] != "green"]
            if blocked:
                raise RuntimeError(f"one piece at a time: {', '.join(blocked)} must PASS before {setup_id}")
            return self.submit(lambda ctx: workspace.generate(self, doc, setup_id, ctx.log), kind=f"CAM {setup_id}", time_limit=7200)
        return self.submit(lambda ctx: workspace.generate_all(self, doc, ctx.log), kind="CAM all setups", time_limit=7200)

    @write
    def cam_publish(self, doc, dest_nc):
        """every setup green -> River folder (hash-checked) with READ FIRST (job time, bits, zeros) + CUT LIST; never the REMOVABLE_USB_DRIVE"""
        from ..cam import workspace
        return workspace.publish(self, doc, dest_nc)

    # ================================================================ SHOP LIBRARIES (not documents: logged in shopdata/changelog.jsonl)
    @read
    def library(self, kind):
        """a shop library: machines | tools | feeds | materials | posts"""
        if kind == "machines":
            return {m: self.shop.machine(m) for m in self.shop.machines()}
        if kind == "tools":
            return [t for t in self.shop.tools() if t.get("number")]
        if kind == "feeds":
            return self.shop._feeds()["feeds"]
        if kind == "materials":
            return self.shop.materials()
        if kind == "posts":
            from ..post.masso import MassoPost
            from ..post.redline import TANGO_ID, TangoPost
            return {"masso_g3_ocs": dict(name=MassoPost.name, machine="onefinity_elite_foreman_masso_g3",
                                         rules=["plain names MM-DD-YYYY What.nc", "G4 P = ms", "G93 rotary steps", "one comment sanitizer", "Masso word check"]),
                    "redline_rts2_ocs": dict(name=TangoPost.name, machine=TANGO_ID,
                                             rules=["Tango - MM-DD-YYYY What.ngc", "G54 always", "no G81-G89 / G43 / G54.1", "G4 P = s",
                                                    "A within the 720 deg soft limit", "Tango word check"])}
        raise KeyError(f"no library {kind!r} (machines, tools, feeds, materials, posts)")

    def _shoplog(self, command, params):
        import json as _j
        os.makedirs(self.shop.root, exist_ok=True)
        with open(os.path.join(self.shop.root, "changelog.jsonl"), "a", encoding="utf-8") as f:
            f.write(_j.dumps(dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), caller=self.caller, command=command, params=params)) + "\n")

    def set_feed(self, tool, material, op, feed=None, plunge=None, depth_per_pass=None, stepover=None, rpm=None):
        """change a feed. Joe's own edits are marked "joe" and nothing else can overwrite them.
        A pass depth is inches (1/8, 1-1/4). A feed, a plunge, a stepover and an rpm stay numbers."""
        from ..units import parse
        raw = dict(feed=feed, plunge=plunge, depth_per_pass=depth_per_pass, stepover=stepover, rpm=rpm)
        vals = {}
        for k, v in raw.items():
            if v is None:
                continue
            vals[k] = parse(v) if k == "depth_per_pass" else float(v)
        out = self.shop.set_feed(int(tool), material, op, source="joe" if self.caller == "Joe" else self.caller, **vals)
        self._shoplog("set_feed", dict(tool=tool, material=material, op=op, **vals))
        return out

    def set_tool(self, number, **fields):
        """Joe's measured numbers for a bit (flute_in, dia_in, oal_in, note ...) - kept across catalog re-imports.
        A measured length is inches (1-1/4). A note stays text."""
        if self.caller != "Joe":
            raise PermissionError("tool edits are Joe's (measured with calipers); others propose them")
        from ..units import parse
        lengths = {"dia_in", "flute_in", "oal_in"}
        clean = {k: parse(v) if k in lengths else v for k, v in fields.items()}
        self.shop.set_tool(int(number), **clean)
        self._shoplog("set_tool", dict(number=number, **clean))
        return self.shop.tool(int(number))

    def set_plugin_enabled(self, name, enabled):
        """enable / disable a plugin (Plugins screen) - Joe's call only"""
        if self.caller != "Joe":
            raise PermissionError("enabling or disabling a plugin is Joe's call; others propose it")
        from ..plugins import loader
        loader.set_enabled(name, bool(enabled))
        self._shoplog("set_plugin_enabled", dict(name=name, enabled=bool(enabled)))
        return loader.discover().get(name)

    def install_plugin(self, source):
        """install a plugin from a folder or a .zip (validated first; a broken or Masso-asking plugin is refused) - Joe's call only.
        Caller names are not authenticated: the engine listens on 127.0.0.1 only, and every install is logged."""
        if self.caller != "Joe":
            raise PermissionError("installing a plugin is Joe's call; others propose it")
        from ..plugins import loader
        r = loader.install(source)
        self._shoplog("install_plugin", dict(source=source, name=r["name"]))
        return r

    @read
    def notes(self, doc):
        """notes left on a document or a part (phone page, toolbar, Esme)"""
        import json as _j
        p = self.store.p(doc, "notes.jsonl")
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8") as f:
            return [_j.loads(s) for s in f if s.strip()]

    def add_note(self, doc, text, part=""):
        """leave a note on a document or one part (no lock needed: a note changes nothing in the model)"""
        import json as _j
        if not self.store.exists(doc):
            raise KeyError(doc)
        text = str(text).strip()
        if not text or len(text) > 2000:
            raise ValueError("a note is 1-2000 characters")
        e = dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), caller=self.caller, part=str(part), text=text)
        with open(self.store.p(doc, "notes.jsonl"), "a", encoding="utf-8") as f:
            f.write(_j.dumps(e) + "\n")
        return e

    for _f, _k in ((set_feed, "shop"), (set_tool, "shop"), (set_plugin_enabled, "shop"), (install_plugin, "shop"), (add_note, "note")):
        _f.cozy_kind = _k
        COMMANDS[_f.__name__] = _f

    # ================================================================ JOBS
    def submit(self, fn, *a, kind="job", time_limit=3600.0, **kw):
        return self.jobs.submit(fn, *a, kind=kind, caller=self.caller, time_limit=time_limit, **kw)

    def cancel(self, job_id):
        return self.jobs.cancel(job_id)

    def wait(self, job_id, timeout=None):
        return self.jobs.wait(job_id, timeout)

    COMMANDS.update(cancel=cancel, wait=wait)
    cancel.cozy_kind = wait.cozy_kind = "job"

from ..sc import api_r2  # noqa: E402,F401  (R2: the Bois D'Arc Design window's engine commands attach themselves here)
