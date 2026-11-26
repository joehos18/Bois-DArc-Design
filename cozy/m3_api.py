"""M3 engine commands (VCarve side + nesting + quotes + import/export), attached to the one Cozy API (cozy/core/api.py) so the HTTP
service, cozy-mcp, the FreeCAD workbench and SolidCraft's COZY tab all see them in /api. Same rules as every command:
reads never change anything, writes need the document locked by the caller and are logged, long work is a job, nothing reaches the
Masso or the REMOVABLE_USB_DRIVE."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import os
import time

from .core import api as A
from .core.api import COMMANDS, UI, Cozy, read, write

UI.update({
    "vector_new": ("Vector Job", "Cozy_VectorJob"), "vector_objects": ("Vector Job", "Cozy_VectorJob"),
    "vector_add_text": ("Vector Job", "Cozy_VectorJob"), "vector_add_shape": ("Vector Job", "Cozy_VectorJob"),
    "vector_import": ("Vector Job", "Cozy_VectorJob"), "vector_remove": ("Vector Job", "Cozy_VectorJob"),
    "vector_holddown": ("Vector Job", "Cozy_VectorJob"), "fonts": ("Vector Job", "Cozy_VectorJob"), "vector_edit": ("Vector Job", "Cozy_VectorJob"),
    "vector_template_save": ("Vector CAM", "Cozy_VectorCAM"), "vector_template_apply": ("Vector CAM", "Cozy_VectorCAM"),
    "vector_templates": ("Vector CAM", "Cozy_VectorCAM"),
    "vector_add_op": ("Vector CAM", "Cozy_VectorCAM"), "vector_tree": ("Vector CAM", "Cozy_VectorCAM"), "vector_set": ("Vector CAM", "Cozy_VectorCAM"),
    "vector_generate": ("Vector CAM", "Cozy_VectorCAM"), "vector_publish": ("Vector CAM", "Cozy_VectorCAM"),
    "vector_preview": ("Vector CAM", "Cozy_VectorCAM"), "vector_bits": ("Vector CAM", "Cozy_VectorCAM"),
    "import_detect": ("Import", "Cozy_Import"), "import_file": ("Import", "Cozy_Import"), "recipe_import": ("Import", "Cozy_Import"),
    "step_read": ("Import", "Cozy_Import"),
    "nest_new": ("Nesting", "Cozy_Nest"), "nest_parts_from": ("Nesting", "Cozy_Nest"), "nest_boards": ("Nesting", "Cozy_Nest"),
    "nest_run": ("Nesting", "Cozy_Nest"), "nest_result": ("Nesting", "Cozy_Nest"), "nest_bed": ("Nesting", "Cozy_Nest"),
    "tile_plan": ("Tiling", "Cozy_Tile"), "tile_relief": ("Tiling", "Cozy_Tile"),
    "quote": ("Quote", "Cozy_Quote"),
    "fixture_out": ("Fixtures", "Cozy_Fixtures"), "export_mesh": ("Export STL/3MF", "Cozy_ExportMesh"),
    "relief_from_vectors": ("Relief from Vectors", "Cozy_ReliefVectors"), "relief_combine": ("Relief from Vectors", "Cozy_ReliefVectors"),
    "relief_from_picture": ("Relief from Vectors", "Cozy_ReliefVectors"),
})


def _attach(fn, kind=None):
    """put fn on the Cozy class; kind None = it already went through @read / @write"""
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    return fn


def _today():
    return _RD.job_date()


# ================================================================================ VECTOR JOB (document)
def _job_machine(r, machine):
    """TASK_011: machine "Cash" (the default) / "Tango" / an exact machine id -> the recipe. Only a Tango job stores it ("machine": the
    Gen 2 Redline id): a Cash job's recipe is the one every job had before, byte for byte"""
    from .post import redline as RL
    mid = RL.machine_id(machine)
    if mid != RL.CASH_ID:
        r["machine"] = mid
    return mid


def vector_new(self, doc, w, h, t, material="pine", x=2.0, y=2.0, date=None, machine=None):
    """new VECTOR JOB document (a sign, a plaque ...): the blank w x h x t; x, y = its front-left corner in G54 (default 2 in off both
    fences with the 2x3x4 block). The caller becomes its owner (locked). machine: "Cash" (default - Gen 1 Masso, .nc) or "Tango"
    (Gen 2 Redline RTS-2, "Tango - MM-DD-YYYY What.ngc", checked against the Redline's rules before it can go green)."""
    from .units import parse
    from .vector import job as J
    if self.store.exists(doc):
        raise FileExistsError(f"{doc} already exists")
    r = J.new_recipe(doc, parse(w), parse(h), parse(t), material, parse(x), parse(y))
    mid = _job_machine(r, machine)
    r["cam"]["date"] = date or _today()
    self.store.lock(doc, self.caller, "created")
    v, hh, _ = self.store.save_recipe(doc, r)
    self.store.log(doc, self.caller, "vector_new", dict(w=w, h=h, t=t, material=material, **({"machine": mid} if "machine" in r else {})),
                   None, dict(recipe=hh[:16]))
    out = dict(doc=doc, created=True, version=v)
    if "machine" in r:
        out["machine"] = mid
    return out


_attach(vector_new, "write")


def vector_new_rotary(self, doc, dia, length, material="pine", date=None, blank=None, machine=None):
    """new ROTARY job (Revolution 4th axis). The shop turns SQUARE stock: blank="square" (or dia typed "sq <side>", e.g. "sq 4") makes
    dia the square's SIDE - the job is posted at its corners' swing, the diagonal S x sqrt(2) rounded up to 1/64 (a 4 in square swings
    5-43/64, a 6 in 8-1/2), so every safe height and A turn clears the corners, and the turned / Rotary 3D work rounds it with a 1/2 in
    flat (T1) before any 1/4 pass. blank="round" (the default when dia is a plain number, for a blank already turned round): dia is the
    diameter. Draw / place reliefs on the development (X along the axis, Y around it, 0 .. pi x swing dia); relief passes wrap as rows
    along X at a fixed A (A turns between rows in G93). machine: "Cash" (default) or "Tango" (TASK_011: .ngc; a program that turns A
    past Tango's 720 deg soft limit is refused, said, and no file is left)"""
    from .units import parse
    from .vector import job as J
    from .vector import rotary as RW
    if self.store.exists(doc):
        raise FileExistsError(f"{doc} already exists")
    kind = str(blank or "").strip().lower()
    if kind not in ("", "round", "square", "sq"):
        raise ValueError(f'blank="{blank}": "square" (the side is dia) or "round" (dia is the diameter)')
    side = None
    if isinstance(dia, str) and dia.strip().lower().startswith("sq"):
        if kind == "round":
            raise ValueError(f'dia "{dia}" is a square, but blank="round"')
        side = float(parse(dia.strip()[2:].strip()))
    elif kind in ("square", "sq"):
        side = float(parse(dia))
    if side is not None:
        if side <= 0:
            raise ValueError(f"a square blank of side {side:g}")
        r = J.new_rotary_recipe(doc, RW.square_dia(side), parse(length), material)
        r["rotary"]["square"] = side
    else:
        r = J.new_rotary_recipe(doc, parse(dia), parse(length), material)
    mid = _job_machine(r, machine)
    r["cam"]["date"] = date or _today()
    self.store.lock(doc, self.caller, "created")
    v, hh, _ = self.store.save_recipe(doc, r)
    self.store.log(doc, self.caller, "vector_new_rotary", dict(dia=dia, length=length, blank=blank), None, dict(recipe=hh[:16]))
    out = dict(doc=doc, created=True, version=v, development=[r["stock"]["w"], r["stock"]["h"]])
    if side is not None:
        out.update(blank="square", square=side, swing_dia=r["rotary"]["dia"])
    if "machine" in r:
        out["machine"] = mid
    return out


_attach(vector_new_rotary, "write")
UI["vector_new_rotary"] = ("Vector Job", "Cozy_VectorJob")


@read
def vector_objects(self, doc):
    """the vector job: blank, hold-down, objects (with their vector counts and sizes) and ops"""
    from .vector import job as J
    return J.summary(self.store.recipe(doc), self.store, doc)


@write
def vector_add_text(self, doc, text, height=1.0, x=0.0, y=0.0, font="arial bold", align="left", single_line=False, id=None, spacing=1.0):
    """add TEXT (outline font, or single_line=True for a centre-line engraving font). height = cap height (in); x, y in blank coordinates"""
    from .units import parse
    from .vector import job as J
    r = self.store.recipe(doc)
    obj = dict(type="single_line" if single_line else "text", id=id, text=str(text), height=parse(height), x=parse(x), y=parse(y),
               font=font, align=align, spacing=float(spacing))
    r = J.add_object(r, obj, self.store, doc)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, object=r["objects"][-1]["id"])


@write
def vector_add_shape(self, doc, shape, id=None, x0=None, y0=None, x1=None, y1=None, r=0.0, x=None, y=None, d=None, vectors=None):
    """add a shape: rect (x0 y0 x1 y1, corner radius r), circle (x y d), or vectors (a list of {closed, pts}) - blank coordinates"""
    from .units import parse
    from .vector import job as J
    rec = self.store.recipe(doc)
    if shape == "rect":
        obj = dict(type="rect", id=id, x0=parse(x0), y0=parse(y0), x1=parse(x1), y1=parse(y1), r=parse(r or 0))
    elif shape == "circle":
        obj = dict(type="circle", id=id, x=parse(x), y=parse(y), d=parse(d))
    elif shape == "vectors":
        obj = dict(type="vectors", id=id, vectors=[dict(closed=bool(v.get("closed")), pts=[[parse(a), parse(b)] for a, b in v["pts"]]) for v in vectors])
    else:
        raise ValueError("shape: rect, circle or vectors")
    rec = J.add_object(rec, obj, self.store, doc)
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, object=rec["objects"][-1]["id"])


@write
def vector_import(self, doc, path, id=None, layers=None, dx=0.0, dy=0.0, scale=1.0, rotate=0.0):
    """import a DXF / SVG / PDF / AI into the job (a COPY goes into the document's assets with its sha256; layers kept; optional layer
    filter, move, scale, rotate)"""
    from .units import parse
    from .vector import job as J
    r = self.store.recipe(doc)
    r = J.add_object(r, dict(type="import", id=id, path=path, layers=layers, dx=parse(dx), dy=parse(dy), scale=float(scale), rotate=float(rotate)),
                     self.store, doc)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, object=r["objects"][-1]["id"], file=r["objects"][-1]["file"])


@write
def vector_remove(self, doc, id):
    """remove an object (only when no op uses it) or an op"""
    r = self.store.recipe(doc)
    if any(o["id"] == id for o in r["ops"]):
        r["ops"] = [o for o in r["ops"] if o["id"] != id]
        r.get("cam", {}).get("overrides", {}).pop(id, None)
    elif any(o["id"] == id for o in r["objects"]):
        users = [o["id"] for o in r["ops"] if id in o["objects"]]
        if users:
            raise ValueError(f"{id} is used by {users} - remove those ops first")
        r["objects"] = [o for o in r["objects"] if o["id"] != id]
    else:
        raise KeyError(f"{doc} has no object or op {id!r} (objects: {[o['id'] for o in r['objects']]}, ops: {[o['id'] for o in r['ops']]})")
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, removed=id)


@write
def vector_holddown(self, doc, kind, points=None, r=0.25):
    """how the blank is held: screws | clamps | vacudogs, at points [[x, y], ...] (blank coordinates); every point is a CozyCheck keep-out"""
    from .units import parse
    if kind not in ("screws", "clamps", "vacudogs"):
        raise ValueError("kind: screws, clamps or vacudogs")
    rec = self.store.recipe(doc)
    rec["holddown"] = dict(kind=kind, points=[[parse(a), parse(b)] for a, b in (points or [])], r=parse(r))
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, holddown=rec["holddown"])


@read
def fonts(self):
    """the fonts text can use (name -> file on this machine, None if missing)"""
    from .vector import text
    return text.fonts()


# ================================================================================ VECTOR CAM (vector jobs + nested jobs)
def _planner(self, doc):
    r = self.store.recipe(doc)
    if r.get("kind") == "nest_job":
        from .nest import job as NJ
        return NJ.planner
    if r.get("kind") == "vector_job":
        from .vector import workspace as W
        return W.plan
    raise ValueError(f"{doc} is not a vector or nested job (door CAM is cam_tree)")


@write
def vector_add_op(self, doc, type, objects, label=None, id=None, **params):
    """add a toolpath: profile | pocket | drill | vcarve | engrave | chamfer | fluting | prism | texture | moulding | inlay | relief on the named
    objects (relief: file = a heightmap .npy, x, y, depth; objects = its boundary, optional). Leave settings empty and the helper picks them
    (with a Why line); anything given here is fixed for this op (vector_set changes it later)"""
    from .vector import job as J
    r = self.store.recipe(doc)
    op = dict(type=type, objects=(list(objects) if not isinstance(objects, str) else [objects]) if objects else [], label=label, id=id, **params)
    op = {k: v for k, v in op.items() if v is not None}
    if type == "relief":                                      # the heightmap (+ its .json) is COPIED into the job with its sha256
        import hashlib
        import shutil
        import tempfile
        from .vector import relief_import as RI
        src = op.get("file")
        if not src:                                           # found by the full UI walk: OK on an empty Relief op was a bare KeyError 'file'
            raise ValueError("a relief op needs its heightmap: file = a relief .npy (Save Relief to Slot in SCULPT, or relief_from_picture)")
        if not os.path.isfile(src):
            raise FileNotFoundError(f"no relief heightmap at {src}")
        h = hashlib.sha256(open(src, "rb").read()).hexdigest()
        rel = f"assets/relief_{h[:10]}.npy"
        os.makedirs(self.store.p(doc, "assets"), exist_ok=True)
        if RI.needs_import(src):                              # CAM2: a picture / .stl picked in the Relief dialog -> the .npy + .json sidecar
            tmp = tempfile.mkdtemp(prefix="cozy_relief_src_")
            try:
                hm, hm_js = RI.convert(src, os.path.join(tmp, "relief.npy"),
                                       width_in=op.get("width_in", op.get("width")),
                                       depth_in=op.get("depth_in", op.get("depth")),
                                       res_in=op.get("res_in", op.get("res")))
                shutil.copy2(hm, self.store.p(doc, *rel.split("/")))
                shutil.copy2(hm_js, self.store.p(doc, *rel[:-4].split("/")) + ".json")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        else:
            shutil.copy2(src, self.store.p(doc, *rel.split("/")))
            js = os.path.splitext(src)[0] + ".json"
            if os.path.exists(js):
                shutil.copy2(js, self.store.p(doc, *rel[:-4].split("/")) + ".json")
        op.update(file=rel, sha256=h, source=src)
    r = J.add_op(r, op)
    from .vector import workspace as W
    W.helper_op(self, r, r["ops"][-1], J.vectors_of(r, r["ops"][-1]["objects"], self.store, doc)[0])     # refuse a bad op now
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, op=r["ops"][-1]["id"])


@read
def vector_tree(self, doc, wait=True):
    """the job's setups -> programs (one bit each) with bit, settings, a WHY line per choice and a status light (green / yellow / red).
    wait=False: a look that never waits for a running Generate (marked busy)"""
    from .vector import workspace as W
    return W.tree(self, doc, _planner(self, doc), wait=wait)


@write
def vector_set(self, doc, op_id, field, value):
    """Joe's choice for one op (bit, feed, plunge, depth per pass, depth, side, tabs ...): it wins, is remembered, turns it yellow"""
    from .vector import workspace as W
    r = self.store.recipe(doc)
    if r.get("kind") == "nest_job":
        from .nest import job as NJ
        r = NJ.set_choice(self, doc, op_id, field, value)
    else:
        with W.doc_lock(doc):
            r = W.set_choice(self, doc, op_id, field, value)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, op=op_id, field=field, value=value)


@write
def vector_generate(self, doc, program_id=None):
    """JOB: generate + own audit + CozyCheck ONE program (or every program in order when program_id is empty) - one piece at a time"""
    from .vector import workspace as W
    pl = _planner(self, doc)
    if program_id:
        t = W.tree(self, doc, pl)
        order = [q for s in t["setups"] for q in s["programs"]]
        ids = [q["id"] for q in order]
        if program_id not in ids:
            raise KeyError(f"no program {program_id}; have {ids}")
        bad = [q["id"] for q in order[:ids.index(program_id)] if q["light"] != "green"]
        if bad:
            raise RuntimeError(f"one piece at a time: {', '.join(bad)} must PASS before {program_id}")
        def one(ctx):
            ctx.progress(0, f"Generating 1 of 1: {program_id}")
            result = W.generate(self, doc, program_id, ctx.log, pl)
            ctx.progress(100, "Generate done: 1 of 1 programs checked" if result["pass_"] else "Generate stopped: program failed its checks")
            return result
        return self.submit(one, kind=f"vector CAM {program_id}", time_limit=3600)
    return self.submit(lambda ctx: W.generate_all(self, doc, ctx.log, pl, progress=ctx.progress), kind="vector CAM all", time_limit=7200)


@write
def vector_publish(self, doc, dest_nc):
    """every program green -> a River folder (hash-checked) with READ FIRST (setup, zero, bits, Why lines, job time) + CUT LIST + the
    simulated wood picture; never the REMOVABLE_USB_DRIVE or a stick"""
    from .vector import workspace as W
    r = self.store.recipe(doc)
    if r.get("kind") == "nest_job":
        from .nest import job as NJ
        return W.publish(self, doc, dest_nc, NJ.planner, NJ.readfirst)
    out = W.publish(self, doc, dest_nc)
    from .addins_a_api import loose_tenons_published          # Add-ins A: the design's planned loose tenons come off the shelf (once)
    used = loose_tenons_published(self, doc)
    if used and isinstance(out, dict):
        out["loose_tenons_used"] = used
    return out


@read
def vector_preview(self, doc, toolpaths=True):
    """a picture of the job: the blank, every object's vectors and (toolpaths=True) the toolpaths the helper would cut, coloured per bit"""
    from .vector import preview
    return preview.picture(self, doc, bool(toolpaths), _planner(self, doc))


@read
def vector_bits(self):
    """the bits vector CAM may use, their proven geometry and where it came from (and the ones it may not, with the reason)"""
    from .vector import bits as B
    return dict(bits={n: B.bit(n) for n in B.BITS}, not_postable=B.NOT_POSTABLE)


# ================================================================================ IMPORT (plan 7h, engine side)
@read
def import_detect(self, path):
    """what a file is and which importer reads it (pictures, heightmaps, vectors, CAD, meshes, G-code, fonts, tables; closed formats
    are named with their own app's export route, never decoded)"""
    from .io import detect
    return detect.detect(path)


@read
def import_file(self, path):
    """read ANY supported file and say what is in it (sizes in inches, layers, triangles, pixels, tools ...) - nothing is changed"""
    from .io import universal
    return universal.read_summary(path)


@read
def recipe_import(self, path):
    """one of our existing designs (designs\\*\\layout.json or a part list .json/.csv) -> its parts (name, qty, T, W, L, species, grain) for
    nesting / quoting"""
    from .io import recipes
    return recipes.read_parts(path)


@read
def step_read(self, path):
    """a STEP / IGES / BREP file read-only through FreeCAD: bodies with their boxes (inches) and volumes"""
    from .io import universal
    with A.FC_LOCK:
        return universal.read_cad(path)


def import_bridge_bundle(self, manifest_path, doc=None, machine=None):
    """import a Fusion 360 or VCarve Pro bridge bundle (manifest.json + STEP/DXF/SVG/STL + CAM setups & toolpaths) into Bois D'Arc Design"""
    from .io import bridge_import
    return bridge_import.import_bridge_bundle(self, manifest_path, doc=doc, machine=machine)


_attach(import_bridge_bundle, "write")


# ================================================================================ NESTING (3m)
def nest_new(self, doc, material="pine", thickness=0.75, date=None, machine=None):
    """new NESTED JOB document: parts are added from a cut list / design / vectors, then nested onto sheets or real boards.
    machine (TASK_017): "Cash" (default - Gen 1 Masso, .nc) or "Tango" (Gen 2 Redline, "Tango - MM-DD-YYYY What.ngc"); every sheet's
    program is posted for it. A Cash nest's recipe is byte for byte what it was (no key)."""
    from .nest import job as NJ
    from .units import parse
    if self.store.exists(doc):
        raise FileExistsError(f"{doc} already exists")
    r = NJ.new_recipe(doc, material, parse(thickness))
    mid = _job_machine(r, machine)                            # refused by name before anything is saved if it is neither machine
    r["cam"]["date"] = date or _today()
    self.store.lock(doc, self.caller, "created")
    v, hh, _ = self.store.save_recipe(doc, r)
    self.store.log(doc, self.caller, "nest_new", dict(material=material, thickness=thickness, **({"machine": mid} if "machine" in r else {})),
                   None, dict(recipe=hh[:16]))
    out = dict(doc=doc, created=True, version=v)
    if "machine" in r:
        out["machine"] = mid
    return out


_attach(nest_new, "write")


@write
def nest_parts_from(self, doc, source, qty=1, grain=None, shape=None, name=None, w=None, l=None):
    """add parts: source = a Cozy document (its cut list), a design layout.json, or "rect" with name, w, l, qty (grain along L unless
    grain="free"); shape = vectors for a true-shape part"""
    from .nest import job as NJ
    r = NJ.add_parts(self, self.store.recipe(doc), source, qty=qty, grain=grain, shape=shape, name=name, w=w, l=l)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, parts=len(r["parts"]))


@write
def nest_boards(self, doc, boards=None, sheet=None):
    """what the parts are cut from: sheet = {w, l} (default the 47.5 x 47.5 bed less the fence keep-outs) or boards = real boards
    [{name, w, l, defects: [[x0, y0, x1, y1], ...]}] - defects are keep-outs; grain runs along each board's L"""
    from .nest import job as NJ
    r = NJ.set_boards(self.store.recipe(doc), boards, sheet, shop=self.shop)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, boards=r["boards"])


@write
def nest_run(self, doc, gap=None, holddown="clamps", dog_holes=None):
    """nest every part (true shape, grain locked = 0 / 180 only) onto the boards / sheets, keeping off the fences (2 in), the dog holes and
    the VacuDog lanes (holddown=vacudogs; sheets are normally held by the vises + mag locks = clamps); dog_holes=only_used lets cuts
    cross empty holes; writes the layout (yield, board feet, offcuts) into the job - then vector_tree / vector_generate / vector_publish"""
    from .nest import job as NJ
    rec = self.store.recipe(doc)
    if dog_holes is not None:
        if dog_holes not in ("keepout", "only_used"):
            raise ValueError("dog_holes: keepout (no cut over any dog hole - the machine profile rule) or only_used")
        rec["rules"]["dog_holes"] = dog_holes
    r = NJ.run(self, doc, rec, gap=gap, holddown=holddown)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, **r["layout"]["summary"])


@read
def nest_result(self, doc):
    """the layout: sheets, every placed part (x, y, angle), yield %, board feet used / in parts, offcuts, unplaced parts, a picture"""
    from .nest import job as NJ
    return NJ.result(self, doc)


@read
def nest_bed(self, holddown="vacudogs"):
    """the Do-It-All bed as nesting sees it: the usable area, fence keep-outs, dog holes, VacuDog positions"""
    from .nest import bed
    return bed.describe(holddown)


@read
def nest_sheets(self, source):
    """sheets from a cut list (a Cozy document or a design layout.json): parts grouped by thickness + species"""
    from .nest import job as NJ
    return NJ.sheets_from(self, source)


UI["nest_sheets"] = ("Nesting", "Cozy_Nest")


# ================================================================================ TILING (3m)
@read
def tile_plan(self, w, h, overlap=0.0, waste=1.5):
    """a part bigger than the bed (47.5 in) split into tiles registered on the fences + the 4 in dog grid: each tile's window, the shift
    between tiles (a whole number of 4 in dog pitches), the registration holes, a READ FIRST line per tile. waste = the strip behind
    the part the holes go through (default 1.5 in; 5.2 in or more puts a dog row in it for pinned registration)"""
    from .nest import tile
    from .units import parse
    return tile.plan(parse(w), parse(h), parse(overlap), parse(waste))


@read
def tile_relief(self, heightmap, w, h, depth, out_dir=None, blend=0.5, waste=1.5):
    """a relief (heightmap picture or .npy) bigger than the bed -> one heightmap per tile, with BLENDED seams (each tile carves `blend` in
    past its seam, feathered so the two passes meet without a step), and a READ FIRST per tile - files only. waste = the strip behind the
    part the registration holes go through, as tile_plan (5.2 in or more puts a dog row in it for pinned registration)"""
    from .nest import tile
    from .units import parse
    return tile.relief(heightmap, parse(w), parse(h), parse(depth), out_dir, parse(blend), waste=parse(waste))


# ================================================================================ QUOTE (3l-12)
@read
def quote(self, doc, hand=None):
    """a quote from the model: cutting (CozyCheck Masso times, or the same time model on the toolpath), air passes, setups, bit changes and
    hand work -> hours and Joe's 18-hour shop days, with a done-by date"""
    from . import quote as Q
    return Q.quote(self, doc, hand)


# ================================================================================ FIXTURES + EXPORT
def fixture_out(self, kind, out_dir=None, **params):
    """fixture FILES (nothing is cut): rail_jaws (soft jaws for the 40/80 rail vises), vacudog_pad (a pine pad / spacer for a VacuDog),
    dog_stop (a 20 mm dog stop) -> STL + 3MF (K1 Max) and DXF outlines.
    A jaw, a pad, and a dog stop typed as a fraction stay those sizes. The groove angle stays degrees. A note stays text."""
    from . import fixtures
    return fixtures.make(kind, out_dir, **params)


_attach(fixture_out, "shop")


@read
def export_mesh(self, doc=None, heightmap=None, w=None, depth=None, fmt="stl", out=None):
    """STL / 3MF out (K1 Max): a relief heightmap (picture or .npy) at w inches wide x depth deep, or a vector job's carved blank
    (its simulated wood after every green program)"""
    from .io import exports
    from .units import parse
    if w is not None:
        w = parse(w)
    if depth is not None:
        depth = parse(depth)
    return exports.export(self, doc, heightmap, w, depth, fmt, out)


# ================================================================================ RELIEFS FROM VECTORS (7c, Carveco side)
@read
def relief_from_vectors(self, vectors_source, profile="dome", height=0.25, angle=45.0, base=0.0, res=0.01, out=None, layers=None, mode="add"):
    """Carveco shape editor: closed vectors (a DXF/SVG file, or a vector job doc) -> a relief: dome | round | angle | flat | plane, height,
    angle, base; returns the heightmap file (.npy + 16-bit png) and its size - files only"""
    from .relief import shapes
    from .units import parse
    return shapes.from_vectors(self, vectors_source, profile, parse(height), float(angle), parse(base), parse(res), out, layers, mode)


@read
def relief_combine(self, a, b, mode="add", out=None):
    """combine two reliefs (same size): add | subtract | merge_high | merge_low -> a new heightmap file"""
    from .relief import shapes
    return shapes.combine(a, b, mode, out)


@read
def relief_from_picture(self, picture, width_in, depth_in, invert=False, smooth=0.0, out=None):
    """bitmap -> relief (brightness = height): a picture at width_in wide, depth_in deep, optional smoothing -> heightmap file"""
    from .relief import shapes
    from .units import parse
    return shapes.from_picture(picture, parse(width_in), parse(depth_in), bool(invert), parse(smooth), out)


for _f in (vector_objects, vector_add_text, vector_add_shape, vector_import, vector_remove, vector_holddown, fonts, vector_add_op, vector_tree,
           vector_set, vector_generate, vector_publish, vector_preview, vector_bits, import_detect, import_file, recipe_import, step_read,
           nest_parts_from, nest_boards, nest_run, nest_result, nest_bed, nest_sheets, tile_plan, tile_relief, quote, export_mesh,
           relief_from_vectors, relief_combine, relief_from_picture):
    _attach(_f)
def _keep_machine(before, after):
    """TASK_019: a command that rewrites a job's recipe (vector_edit, vector_template_apply) keeps the job's machine - a Tango job stays
    Tango (.ngc), a Cash job stays Cash (no "machine" key, byte for byte as before). The job's own machine wins over anything a template
    carried in"""
    if "machine" in before:
        after["machine"] = before["machine"]
    else:
        after.pop("machine", None)
    return after


@write
def vector_edit(self, doc, edit, objects, new_id, distance=0.125, **params):
    """vector editing -> a NEW object (originals kept): offset (+ out / - in) | weld | trim (first minus the rest) | fillet | outline |
    dogbone | resize_circles (dia, new_dia, tol) | box_around (off_x, off_y, r) | radius (inside, outside)"""
    from .vector import job as J
    before = self.store.recipe(doc)
    r = _keep_machine(before, J.edit_vectors(before, edit, list(objects) if not isinstance(objects, str) else [objects], new_id, distance,
                                             self.store, doc, params))
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, object=new_id)


_SHAPE_INCHES = {
    "gear": {"bore", "x", "y"},
    "spiral": {"width", "x", "y"},
    "valance": {"length", "height", "start", "arc_height", "x", "y"},
    "flutes": {"x", "y", "length", "width", "start", "stop"},
}
_SHAPE_NUMBERS = {
    "gear": {"diametral_pitch", "module_mm", "pressure_deg", "res"},
    "spiral": {"turns", "growth", "res"},
    "valance": {"res"},
    "flutes": set(),
}
_SHAPE_COUNTS = {"gear": {"teeth"}, "spiral": set(), "valance": set(), "flutes": {"count"}}


@write
def vector_shape(self, doc, kind, id=None, **params):
    """a generated shape as a NEW vectors object (blank coordinates, inches) - Bois D'Arc Design's own versions of the VCarve gadgets:
    gear (teeth, diametral_pitch | module_mm, pressure_deg 20, bore, x, y) | spiral (style archimedes / logarithmic / involute / golden,
    width, turns, x, y) | valance (length, height, start, arc_height, x, y) | flutes (x, y, length, width, count, start, stop, along x|y:
    centre lines for the fluting op).
    A spiral width, a gear bore, a valance, and a flute typed as a fraction stay those sizes. A turn count, a growth, a tooth count,
    a pressure angle, a diametral pitch, and a module stay numbers."""
    from .units import parse
    from .vector import gadgets as GD
    from .vector import job as J
    # the spiral's own kind (archimedes ...) comes as `style`: this command's `kind` is already the shape's name
    makers = {"gear": GD.gear, "spiral": lambda style="archimedes", **p: GD.spiral(style, **p), "valance": GD.valance, "flutes": GD.flutes}
    if kind not in makers:
        raise ValueError(f"shape kind: one of {sorted(makers)}")
    clean = {}
    for k, v in params.items():
        if k in _SHAPE_INCHES[kind]:
            clean[k] = parse(v)
        elif k in _SHAPE_NUMBERS[kind]:
            clean[k] = float(v)
        elif k in _SHAPE_COUNTS[kind]:
            clean[k] = int(v)
        else:
            clean[k] = v
    vecs = makers[kind](**clean)
    vecs = [dict(closed=bool(v["closed"]), pts=[[round(float(a), 6), round(float(b), 6)] for a, b in v["pts"]]) for v in vecs]
    r = J.add_object(self.store.recipe(doc), dict(type="vectors", id=id or f"{kind}{len(self.store.recipe(doc)['objects']) + 1}",
                                                  vectors=vecs, made_by=dict(shape=kind, **clean)), self.store, doc)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, object=r["objects"][-1]["id"], vectors=len(vecs))


_attach(vector_shape, "write")
UI["vector_shape"] = ("Vector Job", "Cozy_VectorJob")


def _tpl_dir():
    from .libs.shop import SHOPDATA
    d = os.path.join(SHOPDATA, "vector_templates")
    os.makedirs(d, exist_ok=True)
    return d


def vector_template_save(self, doc, name):
    """save this job's toolpaths (types, settings, Joe's choices) as a template in the shop library - re-apply it to any job"""
    import json as _j
    import re as _re
    from .vector import job as J
    t = J.template_from(self.store.recipe(doc), name)
    p = os.path.join(_tpl_dir(), _re.sub(r"[^A-Za-z0-9 _-]", "", name).strip() + ".json")
    with open(p, "w", encoding="utf-8") as f:
        _j.dump(t, f, indent=1)
    self._shoplog("vector_template_save", dict(doc=doc, name=name))
    return dict(path=p, ops=len(t["ops"]))


_attach(vector_template_save, "shop")


@read
def vector_templates(self):
    """the saved toolpath templates (name -> its ops and what each runs on)"""
    import json as _j
    out = {}
    for f in sorted(os.listdir(_tpl_dir())):
        if f.endswith(".json"):
            with open(os.path.join(_tpl_dir(), f), encoding="utf-8") as fh:
                t = _j.load(fh)
            out[t["name"]] = [dict(index=k, type=o["type"], label=o.get("label"), on=o["on"]) for k, o in enumerate(t["ops"])]
    return out


@write
def vector_template_apply(self, doc, name, mapping):
    """apply a saved template: mapping = {template op index: [object ids in this job]} - the ops (and Joe's choices) are added"""
    import json as _j
    import re as _re
    from .vector import job as J
    p = os.path.join(_tpl_dir(), _re.sub(r"[^A-Za-z0-9 _-]", "", name).strip() + ".json")
    with open(p, encoding="utf-8") as f:
        t = _j.load(f)
    before = self.store.recipe(doc)
    r = _keep_machine(before, J.template_apply(before, t, mapping))
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, ops=[o["id"] for o in r["ops"]])


for _f in (vector_edit, vector_templates, vector_template_apply):
    _attach(_f)


@read
def relief_tool(self, tool, out, source=None, other=None, **params):
    """Carveco relief tools -> a heightmap FILE (out = .npy; + .png + .json): spin (profile, center) | extrude (rail, profile) |
    sweep2 (rail_a, rail_b, profile) | weave (width, height, strand, gap, depth) | combine_layers (layers = [[file, mode, weight]]) and the
    edits on `source` (a .npy): smooth (radius) | fade (direction_deg, start, end) | tilt (angle_x_deg, angle_y_deg) | offset (amount) |
    scale_height (factor) | zero_below (h) | multiply (other)"""
    import json as _j
    import numpy as _np
    from .relief import shapes, tools3 as T3

    def rel(path):
        z = _np.load(path).astype(float)
        mp = os.path.splitext(path)[0] + ".json"
        m = _j.load(open(mp)) if os.path.exists(mp) else {}
        return dict(z=z - z.min(), res=float(m.get("res_in", 0.01)), origin=m.get("origin_in", [0.0, 0.0]))
    if tool in ("spin", "extrude", "sweep2", "weave"):
        r = getattr(T3, tool)(**params)
    elif tool == "combine_layers":
        r = T3.combine_layers([(rel(f), m, float(w)) for f, m, w in params["layers"]])
    elif tool in ("smooth", "fade", "tilt", "offset", "scale_height", "zero_below"):
        r = getattr(T3, tool)(rel(source), **params)
    elif tool == "multiply":
        r = T3.multiply(rel(source), rel(other))
    else:
        raise ValueError("tool: spin, extrude, sweep2, weave, combine_layers, smooth, fade, tilt, offset, scale_height, zero_below, multiply")
    z = _np.asarray(r["z"], float)
    return shapes._save(z - min(0.0, float(z.min())), float(r["res"]), out, dict(tool=tool, origin_in=list(r["origin"]),
                                                                                   params={k: str(v)[:200] for k, v in params.items()}))


UI["relief_tool"] = ("Relief from Vectors", "Cozy_ReliefVectors")
_attach(relief_tool)


for _n in ("vector_generate",):
    getattr(COMMANDS[_n], "__wrapped__", COMMANDS[_n]).cozy_job = True
del time
