"""Gadget + add-in commands, batch 2 (10-19, plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026"): Bois D'Arc Design's own versions of the VCarve
gadget and Fusion add-in CAPABILITIES (Joe 10-19: "I don't want their code I just want their capability"). They attach to the one Cozy
API (cozy/core/api.py) like every command: reads change nothing, writes need the document locked by the caller and are logged, the CAM
they set up runs through the vector workspace (Why lines, Joe's choices win, lights = own audit + CozyCheck, one piece at a time),
nothing reaches the Masso or the REMOVABLE_USB_DRIVE.

  box_make            a box W x D x H: finger or dovetail corners, overlay / inset / no lid, a floating bottom -> its vector jobs
  dovetail_joint      a through or half-blind dovetail between two boards -> the tail job (flat, or END UP with T10) + the pin job (END UP)
  vector_new_vertical a vector job on the folding leaf (a board END UP): the blank is the board's end, Z0 = the end grain
  vector_add_halftone a picture -> a halftone op (holes on a screen)
  probe_read          a probe grid file -> the surface (numbers + a heightmap file)
  vector_surface      carve a vector job TO a probed surface (a cupped board, the spoilboard) - or clear it
  gear_make           spur / helical / herringbone gears with profile shift + root fillet -> STL / 3MF + DXF + the numbers
  vector_pattern      voronoi / honeycomb / kerf (jigs only) / gear (shifted, filleted) vectors into a job
  params_export / params_import   a design's parameters <-> CSV
  cutlist_export      a cut list grouped by size + species -> CSV / JSON / HTML
  vector_check        the sketch checker on a vector job (open outlines, gaps, crossings, doubles)
  hardware_list / vector_hardware   the hardware library (Joe's M10 insert standard, screws, hinges, pulls) and its cuts in a job
  ocl_status          OpenCAMLib (the second CAM kernel) on this machine"""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import hashlib
import json
import os
import shutil

from .core.api import COMMANDS, UI, Cozy, read, write

PANEL = ("Gadgets", None)            # the window's GADGETS group (buttons wired by the Manufacture / UI sessions)


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _today():
    return _RD.job_date()


def _vecs(region, dx=0.0, dy=0.0):
    from .vector import boxmaker as BX
    return [dict(closed=True, pts=v["pts"]) for v in BX.vectors_of(region, dx, dy)]


FOLDING_LEAF_CASH_ONLY = ("is cut END UP in the folding leaf - that is on Cash only (Gen 1, lift table); Tango (Gen 2) has a fixed "
                         "table, so it cannot hold a board end up. Make it for Cash (machine=\"Cash\", .nc)")


def _refuse_vertical_on_tango(what, machine):
    """TASK_020: a vertical (END UP) job names its machine up front - Cash goes on; Tango is refused, said, before anything is made
    (the planner would refuse it anyway, but only after the job was saved); an unknown machine is refused by machine_id"""
    from .post import redline as RL
    if RL.machine_id(machine) == RL.TANGO_ID:
        raise ValueError(f"{what} {FOLDING_LEAF_CASH_ONLY}")


def _new_vertical(self, doc, w, t, reach, material, runs, face, note, date, machine=None):
    from .vector import job as J
    _refuse_vertical_on_tango(doc, machine)
    if self.store.exists(doc):
        raise FileExistsError(f"{doc} already exists")
    r = J.new_recipe(doc, float(w), float(t), float(reach), material, 1.0, 1.0)      # G54 1 in left + 1 in in front of the end: every cut at + X, + Y
    r["vertical"] = dict(runs=runs, face=face, note=note)
    r["cam"]["date"] = date or _today()
    self.store.lock(doc, self.caller, "created")
    v, hh, _ = self.store.save_recipe(doc, r)
    self.store.log(doc, self.caller, "vector_new_vertical", dict(w=w, t=t, reach=reach), None, dict(recipe=hh[:16]))
    return v


# ================================================================================ vertical jobs
def vector_new_vertical(self, doc, w, t, reach=1.5, material="pine", runs="1 run", face="its OUTER face toward the front", date=None,
                        machine=None):
    """new VERTICAL job (the folding leaf): a board w wide x t thick stands END UP; draw on its end (X across the width, Y through the
    thickness from the face at the front), cuts go down into the end grain up to `reach`. machine: "Cash" (the default, .nc) - the
    folding leaf is on Cash only, so machine="Tango" is refused, said, and no job is made (TASK_020)"""
    from .units import parse
    v = _new_vertical(self, doc, parse(w), parse(t), parse(reach), material, runs, face, "", date, machine)
    return dict(doc=doc, created=True, version=v)


_attach(vector_new_vertical, "write")


# ================================================================================ box maker
def box_make(self, name, w, d, h, t=0.5, joint="finger", lid="overlay", lid_t=None, bottom_t=0.25, material="pine", fingers=None,
             dovetail_count=None, dovetail_angle=None, date=None, x=2.0, y=2.0):
    """BOX MAKER: a box w (along the front) x d (deep) x h (wall height), walls t thick: joint finger | dovetail, lid overlay | inset |
    none, a floating bottom (wood movement) -> the vector jobs '<name> Walls' (+ '<name> Pins' END UP for dovetails) + '<name> Bottom'
    / 'Lid' (or 'Bottom + Lid'), every op with its Why line; then vector_generate / vector_publish each job"""
    from .units import parse
    from .vector import boxmaker as BX
    B = BX.design(parse(w), parse(d), parse(h), parse(t), joint, fingers, lid, parse(lid_t) if lid_t is not None else None, parse(bottom_t),
                  material, self.shop, dovetail_count=dovetail_count, dovetail_angle=dovetail_angle)
    date = date or _today()
    T = B["T"]
    jobs = []
    cut = []
    # ---------------------------------------------------------------- walls (flat, inner face up)
    lay, bw, bh = BX.shelf([dict(w_) for w_ in B["walls"]])
    doc = f"{name} Walls"
    self.vector_new(doc, bw, bh, T, material, x, y, date)
    grooves, rabbets, sockets, outs = [], [], [], []
    for wl, px, py in lay:
        oid = wl["name"].replace(" ", "_")
        self.vector_add_shape(doc, "vectors", id=oid, vectors=_vecs(wl["region"], px, py))
        outs.append(oid)
        g = wl["groove"]
        self.vector_add_shape(doc, "rect", id=f"{oid}_groove", x0=px + g.bounds[0], y0=py + g.bounds[1], x1=px + g.bounds[2], y1=py + g.bounds[3])
        grooves.append(f"{oid}_groove")
        if wl.get("rabbet") is not None:
            rb = wl["rabbet"]
            self.vector_add_shape(doc, "rect", id=f"{oid}_rabbet", x0=px + rb.bounds[0], y0=py + rb.bounds[1], x1=px + rb.bounds[2],
                                  y1=py + rb.bounds[3])
            rabbets.append(f"{oid}_rabbet")
        if wl.get("waste") is not None:
            self.vector_add_shape(doc, "vectors", id=f"{oid}_sockets", vectors=_vecs(wl["waste"], px, py))
            sockets.append(f"{oid}_sockets")
        cut.append(dict(part=f"{name} {wl['name']}", qty=1, T=T, W=wl["height"], L=wl["length"], species=material))
    self.vector_add_op(doc, "dado", grooves, label="Bottom Grooves", depth=B["groove"]["d"])
    if rabbets:
        self.vector_add_op(doc, "pocket", rabbets, label="Lid Rabbets", depth=round(T / 2.0, 4), strategy="raster")
    if sockets:
        self.vector_add_op(doc, "clear", sockets, label="Tail Sockets")
    self.vector_add_op(doc, "profile", outs, label="Cutout")
    jobs.append(doc)
    # ---------------------------------------------------------------- pins (END UP in the folding leaf)
    if B["pins"]:
        pdoc = f"{name} Pins"
        P = B["pins"]
        _new_vertical(self, pdoc, P["width"], P["thick"], 1.5, material, "4 runs: both ends of BOTH end walls",
                      "its OUTER face toward the front (the groove side away from you), its BOTTOM edge to the LEFT",
                      "Same program on every end: turn the wall end for end (bottom edge still left) for its other end.", date)
        self.vector_add_shape(pdoc, "vectors", id="pin_sockets", vectors=_vecs(P["region"]))
        self.vector_add_op(pdoc, "pocket", ["pin_sockets"], label="Pins", depth=P["depth"], strategy="raster")
        jobs.append(pdoc)
    # ---------------------------------------------------------------- bottom + lid (flat)
    by_t = {}
    for pn in B["panels"]:
        by_t.setdefault(pn["t"], []).append(pn)
    for tt, pans in sorted(by_t.items()):
        lay2, bw2, bh2 = BX.shelf([dict(p_) for p_ in pans])
        doc2 = f"{name} " + " + ".join(p_["name"] for p_ in pans)
        self.vector_new(doc2, bw2, bh2, tt, material, x, y, date)
        outs2, lips = [], []
        for pn, px, py in lay2:
            oid = pn["name"]
            self.vector_add_shape(doc2, "vectors", id=oid, vectors=_vecs(pn["region"], px, py))
            outs2.append(oid)
            if pn.get("lip") is not None:
                self.vector_add_shape(doc2, "vectors", id=f"{oid}_lip", vectors=_vecs(pn["lip"], px, py))
                lips.append((f"{oid}_lip", pn["lip_depth"]))
            cut.append(dict(part=f"{name} {pn['name']}", qty=1, T=tt, W=pn["height"], L=pn["length"], species=material))
        for lid_id, dep in lips:
            self.vector_add_op(doc2, "pocket", [lid_id], label="Lip", depth=dep, strategy="raster")
        self.vector_add_op(doc2, "profile", outs2, label="Cutout")
        jobs.append(doc2)
    for jd in jobs:                                              # the box's story travels with every job
        r = self.store.recipe(jd)
        r["box"] = dict(name=name, W=B["W"], D=B["D"], H=B["H"], T=T, joint=joint, lid=lid, why=B["why"], jobs=jobs, cut_list=cut)
        self.store.save_recipe(jd, r)
    self._shoplog("box_make", dict(name=name, w=w, d=d, h=h, t=t, joint=joint, lid=lid))
    return dict(jobs=jobs, why=B["why"], cut_list=cut, groove=B["groove"])


_attach(box_make, "shop")


# ================================================================================ dovetail joint
def dovetail_joint(self, name, width, tail_t, pin_t, kind="through", tail_length=None, count=None, angle=None, lap=None, method="flat",
                   ends=1, date=None, x=2.0, y=2.0, machine=None):
    """DOVETAIL JOINT between a tail board and a pin board meeting at their ends, the joint `width` across: kind through | half_blind
    (lap = the pin board's front left whole), count tails, angle (default 1:6 for pine). method flat: the tail board lies flat and its
    sockets are cleared through (dogboned; half-blind tips rounded); dovetail_bit: the tails are cut END UP with T10 (thin stock). The
    pins are always cut END UP in the folding leaf. -> the jobs '<name> Tails' and '<name> Pins'. machine: "Cash" (the default, .nc).
    TASK_020: the pins (and dovetail_bit tails) stand END UP in the folding leaf, which is on Cash only - machine="Tango" is refused,
    said, before either job is made (an unknown machine too)"""
    from shapely.geometry import box as sbox
    from .units import parse
    from .vector import dovetails as DV
    _refuse_vertical_on_tango(f"{name}: a dovetail joint's pin board" + (" and its dovetail-bit tails" if method == "dovetail_bit" else ""),
                              machine)
    W, Tt, Tp = parse(width), parse(tail_t), parse(pin_t)
    lp = None
    if kind == "half_blind":
        lp = parse(lap) if lap is not None else max(0.125, round(Tp / 4 * 16) / 16)
        L = Tp - lp
    elif kind == "through":
        L = Tp
    else:
        raise ValueError("kind: through or half_blind")
    lay = DV.layout(W, L, count=count, angle_deg=angle, method=method)
    gap = DV.check_fit(lay, Tp, kind, lp)
    if gap < 0:
        raise RuntimeError("the tails would not fit the pin sockets - report this")
    date = date or _today()
    jobs = []
    tdoc = f"{name} Tails"
    why = dict(layout=(f"{lay['count']} tails at {lay['angle']:.2f} deg, {lay['tail_tip']:.4f} at the tip -> {lay['tail_base']:.4f} at the baseline, "
                       f"pins {lay['pin_narrow']:.4f} at their narrow face; glue line {gap:.4f} each side"))
    if method == "dovetail_bit":
        _new_vertical(self, tdoc, W, Tt, 1.5, "pine", f"{int(ends)} run(s): each tail END", "its OUTER face toward the front", "", date)
        r = self.store.recipe(tdoc)
        from .vector import job as J
        r = J.add_op(r, dict(type="dovetail_bit", objects=[], label="Tails", layout=lay, tail_t=Tt))
        self.store.save_recipe(tdoc, r)
        self.vector_tree(tdoc)                                    # the helper refuses a bad op now
    else:
        Lb = parse(tail_length) if tail_length else round(max(3.0, 2 * L + 2.0), 4)
        ends_ = ("start", "end") if int(ends) == 2 else ("start",)
        part, waste = DV.tail_board(Lb, W, lay, ends_, round_tips=(kind == "half_blind"))
        self.vector_new(tdoc, Lb, W, Tt, "pine", x, y, date)
        self.vector_add_shape(tdoc, "vectors", id="sockets", vectors=_vecs(waste.intersection(sbox(-1, -1, Lb + 1, W + 1))))
        self.vector_add_op(tdoc, "clear", ["sockets"], label="Tail Sockets")
        why["tails"] = (f"the tail board ({Lb:g} x {W:g} x {Tt:g}) lies FLAT, its end at X0 of the blank: the sockets cleared THROUGH by T2"
                        + (", the tail tips rounded to the pin board's closed socket corners" if kind == "half_blind" else ""))
    jobs.append(tdoc)
    pdoc = f"{name} Pins"
    reg, _ = DV.pin_sockets(lay, Tp, kind, lp)
    _new_vertical(self, pdoc, W, Tp, 1.5, "pine", f"{int(ends)} run(s): each pin END", "its OUTER face toward the front", "", date)
    self.vector_add_shape(pdoc, "vectors", id="pin_sockets", vectors=_vecs(reg))
    self.vector_add_op(pdoc, "pocket", ["pin_sockets"], label="Pins", depth=round(Tt + 0.01, 4), strategy="raster")
    why["pins"] = (f"the pin board stands END UP: T2 follows each socket's slope through the thickness (the true angle, no dovetail bit), "
                   f"{Tt + 0.01:g} deep (the tail board + 0.01 to sand flush)" + (f", stopping {lp:g} short of the outer face (half-blind)" if lp else ""))
    jobs.append(pdoc)
    for jd in jobs:
        r = self.store.recipe(jd)
        r["dovetail"] = dict(name=name, kind=kind, method=method, layout=lay, lap=lp, why=why, jobs=jobs)
        self.store.save_recipe(jd, r)
    self._shoplog("dovetail_joint", dict(name=name, width=width, tail_t=tail_t, pin_t=pin_t, kind=kind, method=method))
    return dict(jobs=jobs, layout=lay, glue_line=round(gap, 4), why=why)


_attach(dovetail_joint, "shop")


# ================================================================================ halftone
@write
def vector_add_halftone(self, doc, picture, x, y, width, label="Halftone", id=None, **params):
    """HALFTONE op: a picture (or a relief .npy) `width` wide at x, y -> holes on a screen (tool T25 V or a ball; max_radius, angle 45,
    spacing, min_radius, gamma, invert); the picture is COPIED into the job with its sha256"""
    from .units import parse
    from .vector import job as J
    from .vector import workspace as W
    h = hashlib.sha256(open(picture, "rb").read()).hexdigest()
    rel = f"assets/halftone_{h[:10]}{os.path.splitext(picture)[1].lower()}"
    os.makedirs(self.store.p(doc, "assets"), exist_ok=True)
    shutil.copy2(picture, self.store.p(doc, *rel.split("/")))
    r = self.store.recipe(doc)
    op = dict(type="halftone", objects=[], label=label, id=id, file=rel, sha256=h, source=picture, x=parse(x), y=parse(y), width=parse(width),
              **params)
    r = J.add_op(r, {k: v for k, v in op.items() if v is not None})
    W.helper_op(self, r, r["ops"][-1], [])
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, op=r["ops"][-1]["id"])


# ================================================================================ probe grid
@read
def probe_read(self, path, mm=False, ref="as_probed", out=None, res=0.05):
    """a probe grid (Masso / LinuxCNC 'X Y Z' log, bCNC .probe, or x y z / CSV lines) -> the surface: points, range, how much to take off to
    flatten it; out = a .npy heightmap of it (+ .json) to view or carve as a relief"""
    import numpy as np
    from .vector import probegrid as PR
    P, fmt = PR.read(path, bool(mm))
    s = PR.Surface(P, ref)
    rep = dict(s.summary(), format=fmt)
    if out:
        from .units import parse
        Z, (x0, y0, rr) = s.heightmap(parse(res))
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        np.save(out, Z.astype(np.float32))
        with open(os.path.splitext(out)[0] + ".json", "w") as f:
            json.dump(dict(res_in=rr, origin_in=[x0, y0], source=path, kind="probe surface (inches, + = above Z0)"), f, indent=1)
        rep["heightmap"] = out
    return rep


@write
def vector_surface(self, doc, path=None, mm=False, ref="as_probed"):
    """carve this vector job TO a probed surface: every cut follows the board (split 1/4 in, lifted / dropped by the surface under it);
    our audit checks the program as drawn, then the written one point for point = it + the surface. path None = flat again"""
    import numpy as np
    from .vector import probegrid as PR
    r = self.store.recipe(doc)
    if path is None:
        r.pop("surface", None)
        v, _, _ = self.store.save_recipe(doc, r)
        return dict(version=v, surface=None)
    P, fmt = PR.read(path, bool(mm))
    s = PR.Surface(P, ref)
    st = r["stock"]
    x0, y0, x1, y1 = s.bounds
    if x0 > st["x"] + PR.REACH or y0 > st["y"] + PR.REACH or x1 < st["x"] + st["w"] - PR.REACH or y1 < st["y"] + st["h"] - PR.REACH:
        raise ValueError(f"the probed area X {x0:g}..{x1:g} Y {y0:g}..{y1:g} does not cover the blank (X {st['x']:g}..{st['x'] + st['w']:g} "
                         f"Y {st['y']:g}..{st['y'] + st['h']:g}, G54) - probe the whole blank")
    os.makedirs(self.store.p(doc, "assets"), exist_ok=True)
    arr = s.P.astype(float)
    sha = hashlib.sha256(arr.tobytes()).hexdigest()
    rel = f"assets/surface_{sha[:10]}.npy"
    np.save(self.store.p(doc, *rel.split("/")), arr)
    shutil.copy2(path, self.store.p(doc, "assets", f"surface_{sha[:10]}_source{os.path.splitext(path)[1]}"))
    sm = s.summary()
    r["surface"] = dict(file=rel, sha256=sha, ref=ref, format=fmt, source=path, points=sm["points"], range=sm["range"], bounds=sm["bounds"])
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, surface=r["surface"])


# ================================================================================ gears + patterns
@read
def gear_make(self, teeth, module_mm=None, diametral_pitch=None, pressure_deg=20.0, profile_shift=0.0, root_fillet=0.38, helix_deg=0.0,
              herringbone=False, face_width=0.5, bore=0.0, out_dir=None, name=None, mate_teeth=None, mate_shift=0.0):
    """GEARS: spur / helical (helix_deg) / herringbone, with profile shift + root fillet -> STL + 3MF (K1 Max) + a DXF of the tooth outline
    (the flat bed cuts spur gears / the transverse section) + the numbers (pitch / outside / root dia, undercut, the mesh with a mate)"""
    from .addins import gears as GR
    from .fixtures import _dxf
    from .io import mesh_out
    from .units import parse
    face = parse(face_width)
    hole = 0.0 if bore in (None, "") else parse(bore)
    m, g = GR.solid(teeth, face, module_mm, diametral_pitch, pressure_deg, profile_shift, root_fillet, helix_deg, bool(herringbone),
                    hole)
    pts, _ = GR.profile(teeth, module_mm, diametral_pitch, pressure_deg, profile_shift, root_fillet, helix_deg)
    out_dir = out_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "projects", "_gears")
    os.makedirs(out_dir, exist_ok=True)
    import re
    nm = name or f"gear {int(teeth)}T" + (" herringbone" if herringbone else f" helical {helix_deg:g}" if helix_deg else "")
    nm = re.sub(r'[\\/:*?"<>|]', " ", nm).strip(" .") or "gear"          # a file name, never a path
    base = os.path.join(out_dir, nm)
    m.export(base + ".stl")
    files = [base + ".stl"]
    try:
        mesh_out.write_3mf(m, base + ".3mf") if hasattr(mesh_out, "write_3mf") else m.export(base + ".3mf")
        files.append(base + ".3mf")
    except Exception:
        pass
    _dxf(base + ".dxf", [pts], [(0.0, 0.0, hole / 2.0)] if hole else [])
    files.append(base + ".dxf")
    rep = {k: (round(v, 5) if isinstance(v, float) else v) for k, v in g.items()}
    rep.update(files=files, watertight=bool(m.is_watertight), volume_in3=round(float(m.volume), 4))
    if mate_teeth:
        g2 = GR.params(mate_teeth, module_mm, diametral_pitch, pressure_deg, mate_shift, helix_deg)
        rep["mesh"] = GR.mesh_pair_check(g, g2)
    return rep


_PATTERN_INCHES = {
    "voronoi": {"w", "h", "web", "margin", "bit_dia", "x", "y"},
    "honeycomb": {"w", "h", "cell", "web", "margin", "bit_dia", "x", "y"},
    "kerf": {"w", "h", "slot_len", "bridge", "row_gap", "slot_w", "margin", "x", "y"},
    "gear": {"x", "y", "backlash"},
    "rack": {"height", "x", "y", "backlash"},
    "internal": {"rim", "x", "y", "backlash"},
    "gear_pair": {"x", "y", "backlash", "apart"},
}
_PATTERN_COUNTS = {
    "voronoi": {"n", "seed", "relax"},
    "gear": {"teeth"},
    "rack": {"teeth"},
    "internal": {"teeth"},
    "gear_pair": {"z1", "z2"},
}
_PATTERN_NUMBERS = {
    "gear": {"module_mm", "diametral_pitch", "pressure_deg", "profile_shift", "root_fillet", "helix_deg"},
    "rack": {"module_mm", "diametral_pitch", "pressure_deg", "root_fillet"},
    "internal": {"module_mm", "diametral_pitch", "pressure_deg"},
    "gear_pair": {"module_mm", "diametral_pitch", "pressure_deg", "shift1", "shift2"},
}


@write
def vector_pattern(self, doc, kind, id=None, **params):
    """a pattern as a NEW vectors object: voronoi (w, h, n, web, margin, seed, relax, x, y) | honeycomb (w, h, cell, web, margin, x, y) |
    kerf (w, h, slot_len, bridge, row_gap, slot_w, margin, x, y - a living hinge, JIGS AND PATTERNS ONLY: furniture stays solid wood) |
    gear (teeth, module_mm | diametral_pitch, pressure_deg, profile_shift, root_fillet, x, y).
    A honeycomb, a web, a living-hinge slot, a rack, and a gear place typed as a fraction stay those sizes. A tooth count and a pressure angle stay numbers."""
    from .units import parse
    from .addins import gears as GR, patterns as PT
    from .vector import job as J
    if kind in _PATTERN_INCHES:
        clean = {}
        for k, v in params.items():
            if k in _PATTERN_INCHES[kind]:
                clean[k] = parse(v)
            elif k in _PATTERN_COUNTS.get(kind, ()):
                clean[k] = int(v)
            elif k in _PATTERN_NUMBERS.get(kind, ()):
                clean[k] = float(v)
            else:
                clean[k] = v
        params = clean
    if kind == "voronoi":
        vecs = PT.voronoi(**params)
    elif kind == "honeycomb":
        vecs = PT.honeycomb(**params)
    elif kind == "kerf":
        vecs = PT.kerf(**params)
    elif kind == "gear":
        from .units import parse
        bl = parse(params.pop("backlash", 0.0))
        pts, g = GR.profile(**params)
        vecs = [dict(closed=True, pts=GR.thin(pts, 0, 0, bl, g["rp"]))]
    elif kind == "rack":
        pts, _ = GR.rack(**params)
        vecs = [dict(closed=True, pts=pts)]
    elif kind == "internal":
        ring, hole, _ = GR.internal(**params)
        vecs = [dict(closed=True, pts=ring), dict(closed=True, pts=hole)]
    elif kind == "gear_pair":
        (a, b), mc = GR.pair(**params)
        vecs = [dict(closed=True, pts=a[0]), dict(closed=True, pts=b[0])]
    else:
        raise ValueError("kind: voronoi, honeycomb, kerf, gear, rack, internal or gear_pair")
    if not vecs:
        raise ValueError(f"the {kind} pattern made nothing - a bigger area or smaller cells")
    r = self.store.recipe(doc)
    oid = id or f"{kind}{len(r['objects']) + 1}"
    made = dict(pattern=kind, **{k: v for k, v in params.items()})
    if kind == "kerf":
        made["note"] = "living hinge: JIGS and PATTERNS only - furniture stays solid wood (Joe's rule)"
    r = J.add_object(r, dict(type="vectors", id=oid, vectors=[dict(closed=True, pts=v["pts"]) for v in vecs], made_by=made), self.store, doc)
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, object=oid, vectors=len(vecs), note=made.get("note"))


# ================================================================================ data
@read
def params_export(self, doc, path):
    """the design's parameters -> CSV (name, value, unit, note)"""
    from .addins import data
    return data.params_export(self, doc, path)


@write
def params_import(self, doc, path):
    """a parameter CSV back into the design: each changed row through set_parameter (it must move the model; orphans are reported)"""
    from .addins import data
    return data.params_import(self, doc, path)


@read
def cutlist_export(self, doc, path, fmt=None):
    """the cut list grouped by T x W x L + species, with board feet -> CSV / JSON / HTML (a design, or a box_make job's panels)"""
    from .addins import data
    r = self.store.recipe(doc)
    if r.get("box"):
        rows = r["box"]["cut_list"]
        title = f"{r['box']['name']} - cut list"
    else:
        rows = [dict(part=x["part"], qty=x["qty"], T=x["T"], W=x["W"], L=x["L"], species=x.get("species", "pine")) for x in self.cut_list(doc)]
        title = f"{doc} - cut list"
    return data.cutlist_export(rows, path, fmt, title)


@read
def vector_check(self, doc, gap_tol=0.02):
    """the SKETCH CHECKER on a vector job: open outlines where an op needs closed ones, ends that almost meet, outlines that cross
    themselves, the same outline twice, zero-length segments - nothing changed"""
    from .addins import sketchcheck as SK
    from .vector import job as J
    r = self.store.recipe(doc)
    objs = []
    for o in r["objects"]:
        try:
            vs, _ = J.vectors_of(r, [o["id"]], self.store, doc)
        except Exception as e:
            objs.append((o["id"], []))
            continue
        objs.append((o["id"], vs))
    need = {oid for op in r["ops"] if op["type"] in ("profile", "pocket", "vcarve", "prism", "inlay", "dado", "clear", "chamfer", "texture")
            for oid in op["objects"]}
    from .units import parse
    found = SK.vectors(objs, parse(gap_tol), need)
    return dict(pass_=not any(f["kind"] in ("open", "self-crossing") for f in found), findings=found, objects=len(objs))


# ================================================================================ hardware
@read
def hardware_list(self):
    """the hardware library: inserts (Joe's M10 standard), bolts, screws, hinges, pulls, shelf pins - and the cuts each needs"""
    from .addins import hardware as HW
    return HW.library()


@write
def vector_hardware(self, doc, item, x, y, angle=0.0, id=None):
    """put a hardware item's cuts into the job at x, y (turned `angle`): holes the size of a bit we own are drilled, the rest pocketed
    (through ones cut out inside); cuts of the same kind share one op, labelled with the hardware's name; refused when a bit can't
    reach the depth (CozyCheck does not see the shank)"""
    from .addins import hardware as HW
    from .vector import bits as Bt
    lib = HW.library()
    r = self.store.recipe(doc)
    from .units import parse
    T = float(r["stock"]["t"])
    cuts = HW.cuts_for(item, parse(x), parse(y), float(angle), T, lib)
    base = id or f"{item}{len(r['objects']) + 1}"
    import re
    name = re.sub(r"\bT\d+\b|\b[A-Z]{1,3}-?[A-Z]?\d{1,2}\b|#", "", lib[item]["label"].split("(")[0].replace(",", ""))   # no codes in names
    name = " ".join(w.capitalize() if (w.islower() and w not in ("mm", "in")) else w for w in name.split())[:40].strip() or "Hardware"
    groups, added = {}, []
    for k, c in enumerate(cuts):
        oid = f"{base}_{k + 1}"
        if c["shape"] == "circle":
            self.vector_add_shape(doc, "circle", id=oid, x=c["cx"], y=c["cy"], d=c["d"])
        else:
            self.vector_add_shape(doc, "vectors", id=oid, vectors=[dict(closed=True, pts=c["pts"])])
        through = c["depth"] >= T
        own = [n for n in (2, 1, 4) if c["shape"] == "circle" and abs(Bt.bit(n)["dia"] - c["d"]) <= 0.005]
        if own:
            how, tool = "drill", own[0]
        else:
            tool = 2 if (c.get("d") or 1.0) >= 0.3 else 4
            how = "profile" if through else "pocket"
        if c["depth"] > Bt.reach(tool) + 1e-9:
            raise ValueError(f"{item}: {c['what']} is {c['depth']:.3f} deep - T{tool} reaches {Bt.reach(tool)} (CozyCheck can't see the shank): "
                             "drill it by hand or pick a bigger hole")
        groups.setdefault((how, tool, c["depth"]), []).append(oid)
        added.append(dict(object=oid, what=c["what"], depth=c["depth"], tool=tool, how=how))
    ops = []
    for j, ((how, tool, dep), oids) in enumerate(groups.items()):
        lbl = f"{name} {how.replace('profile', 'Through').replace('pocket', 'Pocket').replace('drill', 'Holes')}" + (f" {j + 1}" if len(groups) > 1 else "")
        kw = dict(side="inside", tabs=0) if how == "profile" else {}
        ops.append(self.vector_add_op(doc, how, oids, label=lbl, tool=tool, depth=dep, **kw)["op"])
    return dict(item=item, cuts=added, ops=ops)


# ================================================================================ scope addition 10-19: Fusion App Store capabilities, COZY names
def case_make(self, doc, w, h, d, t=0.75, back_t=0.5, fixed_shelves=1, adjustable_shelves=1, pin_rows=1, joinery="dado", housing=0.25):
    """COZY CASE: a solid-wood carcass / bookcase / wall cabinet as a parametric DESIGN (part type cozy_case): sides, top + bottom in
    rabbets, fixed shelves in dados, loose shelves on 5 mm pins, a solid back floating in rabbets (wood movement). Change it with
    set_parameter (CaseWidth, CaseHeight, CaseDepth, BoardThick, FixedShelves ...); cut_list / flat_layout / nest_parts_from take it on"""
    from .units import parse
    if joinery not in ("dado", "rabbet"):
        raise ValueError("joinery: dado (fixed shelves glued in dados) or rabbet (all shelves on pins)")
    params = dict(CaseWidth=parse(w), CaseHeight=parse(h), CaseDepth=parse(d), BoardThick=parse(t), BackThick=parse(back_t),
                  FixedShelves=int(fixed_shelves), AdjustableShelves=int(adjustable_shelves), PinRows=int(pin_rows),
                  Joinery=0 if joinery == "dado" else 1, HousingDepth=parse(housing))
    r = self.create(doc, {"name": doc, "units": "in", "params": params, "components": {"case": {"type": "cozy_case"}}, "root": "case"})
    return dict(r, parts=[dict(part=x["part"], qty=x["qty"], T=x["T"], W=x["W"], L=x["L"]) for x in self.cut_list(doc)])


_attach(case_make, "write")


def _design_flat(self, doc):
    import copy as _c
    from .addins import flat as FL
    from .model.design import Design
    from .core.api import _part_design
    r = self.store.recipe(doc)
    _part_design(doc, r)                    # a sign / vector job has no parts (was KeyError 'components'; the full UI walk 10-19)
    des = Design(_c.deepcopy(r), base_dir=self.store.dir(doc))
    return FL.design_parts(des)


@read
def flat_parts(self, doc):
    """BODIES -> FLAT PANELS: every wood part laid flat (grain along X, the busier face up) with its joinery and holes sorted into
    outline / window / top / bottom / edge (edge work = the folding leaf) - read only"""
    out = []
    for p in _design_flat(self, doc):
        out.append(dict(part=p["name"], key=p["key"], qty=p["qty"], L=p["L"], W=p["W"], T=p["T"], species=p["species"], up=p["up"],
                        features=[dict(name=f["name"], kind=f["kind"], where=f["where"], face=f.get("face"), depth=f["depth"],
                                       dogboned=bool(f.get("dogboned")), area_in2=round(f["shape"].area, 4)) for f in p["features"]],
                        edge_work=[f["name"] for f in p["edge"]]))
    return out


def flat_layout(self, doc, name=None, date=None, x=2.0, y=2.0):
    """BODIES -> FLAT PANELS -> CAM: the design's flat parts laid out on solid-wood blanks (one job per thickness + species, more blanks
    when they fill), grain along X, each with its pockets (top and BOTTOM face), holes, through windows and the cut-out - ordinary vector
    jobs with Why lines and lights. Edge work (end mortises ...) is listed, not cut: it belongs on the folding leaf"""
    from .addins import flat as FL
    from .vector import bits as Bt
    from .cam import body_jobs as BJ
    made = BJ.made_parts(self, doc)             # L19: a part Send already made a job for is not cut twice - listed, never dropped silently
    allp = _design_flat(self, doc)
    parts = [p for p in allp if p["name"] not in made]
    skipped = [p["name"].replace("_", " ") for p in allp if p["name"] in made]
    name = name or doc
    groups = {}
    for p in parts:
        for k in range(p["qty"]):
            groups.setdefault((p["T"], p["species"]), []).append(dict(p, copy=k + 1))
    jobs, edge = [], []
    for (T, sp), items in sorted(groups.items()):
        for bi, blank in enumerate(FL.pack(items)):
            bw, bh = FL.blank_size(blank)
            jd = f"{name} {T:g} {sp}" + (f" Blank {bi + 1}" if bi else "")
            self.vector_new(jd, bw, bh, T, sp, x, y, date)
            outs, ops = [], {}
            for it, px, py in blank:
                oid = f"{it['key'].split('/')[-1]}_{it['copy']}"
                outs.append(oid)
                self.vector_add_shape(jd, "vectors", id=oid, vectors=_vecs(it["outline"], px, py))
                for f in it["features"]:
                    if f["where"] == "outline":
                        continue
                    if f["where"] == "edge":
                        edge.append(f"{oid}: {f['name']} ({f['why']})")
                        continue
                    fid = f"{oid}_{f['name']}"[:60]
                    self.vector_add_shape(jd, "vectors", id=fid, vectors=_vecs(f["shape"], px, py))
                    dia = 2 * (f["shape"].area / 3.14159265) ** 0.5 if f.get("round") else None
                    if f["where"] == "window":
                        key_ = ("window", 0.0, 0, "top")
                    elif dia and any(abs(Bt.bit(n)["dia"] - dia) <= 0.005 for n in (2, 4, 1)):
                        key_ = ("drill", round(f["depth"], 4), next(n for n in (2, 4, 1) if abs(Bt.bit(n)["dia"] - dia) <= 0.005), f["face"])
                    else:
                        x0_, y0_, x1_, y1_ = f["shape"].bounds          # a narrow pocket (a Domino slot) gets the 1/8 bit: T6 when deeper than T4's flute
                        narrow = dia or min(x1_ - x0_, y1_ - y0_)
                        key_ = ("pocket", round(f["depth"], 4), (4 if f["depth"] <= 0.45 else 6) if narrow < 0.3 else 0, f["face"])
                    ops.setdefault(key_, []).append(fid)
            for (how, dep, tool, face), oids in sorted(ops.items(), key=lambda kv: (kv[0][3] == "bottom", str(kv[0]))):
                side = "Bottom " if face == "bottom" else ""
                if how == "window":
                    self.vector_add_op(jd, "profile", oids, label=f"{side}Windows", side="inside", tabs=0)
                elif how == "drill":
                    self.vector_add_op(jd, "drill", oids, label=f"{side}Holes {dep:g} Deep", tool=tool, depth=dep, face=face)
                else:
                    kw = dict(tool=tool) if tool else {}
                    self.vector_add_op(jd, "pocket", oids, label=f"{side}{'Small Holes' if tool in (4, 6) else 'Pockets'} {dep:g} Deep", depth=dep,
                                      strategy="raster", face=face, **kw)
            self.vector_add_op(jd, "profile", outs, label="Cutout")
            r = self.store.recipe(jd)
            r["flat_from"] = dict(design=doc, parts=[f"{it['name']} #{it['copy']}" for it, _, _ in blank], edge_work=edge)
            self.store.save_recipe(jd, r)
            jobs.append(jd)
    self._shoplog("flat_layout", dict(doc=doc, jobs=jobs))
    out = dict(jobs=jobs, edge_work=edge, note=("edge work is not cut here - it belongs on the folding leaf (vertical jobs)" if edge else
                                                 "every cut is flat"))
    if skipped:
        out["skipped"] = skipped
        out["note"] += f"; skipped: {', '.join(skipped)} - Send made their jobs"
    return out


_attach(flat_layout, "shop")


@read
def export_svg(self, doc, out, fmt="both"):
    """COZY SVG / DXF EXPORT (Shaper Utilities' capability): a vector job's drawing, or a design's flat parts laid out (one file per
    blank), as SVG in true inches (outside cuts black, holes white, pockets grey with their depth) and / or DXF (a layer per kind +
    depth). out = the file path without extension"""
    from .addins import flat as FL, svg_export as SV
    if fmt not in ("svg", "dxf", "both"):
        raise ValueError("fmt: svg, dxf or both")
    base = os.path.splitext(out)[0]
    files = []
    r = self.store.recipe(doc)
    if r.get("kind") == "vector_job":
        sets = [(base,) + SV.vector_job_items(self, doc)]
    else:
        parts = []
        for p in _design_flat(self, doc):
            for k in range(p["qty"]):
                parts.append(dict(p, copy=k + 1))
        sets = []
        for bi, blank in enumerate(FL.pack(parts)):
            items = []
            for it, px, py in blank:
                items += SV.flat_items(it, px, py)
            w, h = FL.blank_size(blank)
            sets.append((base + (f" blank {bi + 1}" if bi else ""), items, w, h))
    for b, items, w, h in sets:
        if fmt in ("svg", "both"):
            files.append(SV.write_svg(b + ".svg", items, w, h, title=f"{doc} - Bois D'Arc Design"))
        if fmt in ("dxf", "both"):
            files.append(SV.write_dxf(b + ".dxf", items))
    return dict(files=files, shapes=sum(len(s[1]) for s in sets))


@read
def dogbone_solid(self, path, out, bit_dia=0.25, axis="z"):
    """DOGBONES ON SOLIDS (Nifty Dogbone's capability): a STEP / BREP part -> the same part with a round relief in every inside corner
    that runs along the tool axis (x | y | z), so a square mating part fits what the bit cuts; writes `out` (.step / .brep).
    A bit typed as a fraction stays that size. The axis stays x, y, or z."""
    from . import fc
    from .addins import dogbone as DB
    from .core.api import FC_LOCK
    from .units import parse
    ax = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    with FC_LOCK:
        fc.load()
        import Part
        sh = Part.read(path)
        new, n = DB.solid(sh, parse(bit_dia), ax)
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        if out.lower().endswith((".step", ".stp")):
            new.exportStep(out)
        else:
            new.exportBrep(out)
        return dict(out=out, dogbones=n, volume_before=round(sh.Volume, 5), volume_after=round(new.Volume, 5), valid=new.isValid())


# ================================================================================ SEND TO MASSO (10-19)
BACKUP_ROOT = r"/path/to/shop-drive\1 Joes Folder\REMOVABLE_USB_DRIVE backups"


@read
def masso_send_plan(self, dest_nc, target="stick", stick_label="REMOVABLE_USB_DRIVE", fake_stick=None, only=None):
    """SEND TO MASSO, the look before the leap (nothing written): the published programs re-hashed against PUBLISHED.json, what would
    move out of the stick root, and the bit / zero / stock block Joe reads before he goes down. target stick | masso_link"""
    from . import masso_send as MS
    if target == "masso_link":
        progs, man = MS.published(dest_nc, only)
        return dict(target=target, doc=man.get("doc"), programs=[dict(file=n, sha256=h) for n, _, h in progs],
                    say=MS._say({n: MS.brief(p) for n, p, _ in progs}), live_enabled=MS.live_enabled())
    if fake_stick:
        import tempfile
        from .libs.shop import SHOPDATA as _SD
        fake_stick, _ = MS.rehearsal_root(fake_stick, [tempfile.gettempdir(), os.path.join(os.path.dirname(_SD), "projects", "_stick_rehearsal")])
    root = fake_stick or MS.find_stick(stick_label)
    if root is None:
        raise FileNotFoundError(f"no removable drive labelled {stick_label} (checked by LABEL, not by drive letter) - plug the stick in")
    return dict(MS.plan_stick(dest_nc, root, only), target=target, live_enabled=MS.live_enabled(), fake=bool(fake_stick))


def masso_send(self, dest_nc, target="stick", live=False, stick_label="REMOVABLE_USB_DRIVE", fake_stick=None, only=None, eject=True):
    """SEND TO MASSO: a PUBLISHED, all-green set (every sha256 re-checked against PUBLISHED.json) ->
      stick       the stick by its label: back it up to Drive, old root files to 'Old Files <date>' on the stick (never deleted), copy +
                  verify, eject + prove; then the bit / zero / stock block. REAL stick only when the live gate is on
                  (shopdata/masso_send.json live_enabled - it ships OFF) AND it is Joe's click (caller Joe); otherwise a FAKE stick folder
      masso_link  the checked files staged in an outbox for MASSO Link (MASSO's Wi-Fi route: Joe drags them in, Send File)
    First real send = Joe's click. Agents never send live."""
    from . import masso_send as MS
    from .libs.shop import SHOPDATA
    if target == "masso_link":
        out = MS.stage_link(dest_nc, os.path.join(os.path.dirname(SHOPDATA), "projects", "_masso_link_outbox"), only)
        self._shoplog("masso_send", dict(target=target, dest_nc=dest_nc, outbox=out["outbox"]))
        return out
    if target != "stick":
        raise ValueError("target: stick or masso_link")
    if live:
        if not MS.live_enabled():
            raise PermissionError("the LIVE gate is off (shopdata/masso_send.json live_enabled) - nothing goes to the real stick until Joe "
                                  "turns it on; use fake_stick to rehearse")
        if self.caller != "Joe":
            raise PermissionError(f"a real send is Joe's click only (caller is {self.caller!r}) - agents never write the stick")
        progs, man = MS.published(dest_nc, only)
        if MS.verify_state(self, man, progs) is not True:      # the engine's OWN green record, not just the manifest's word
            raise PermissionError(f"{man.get('doc')}: not a job of this engine with a green record of these files - a real send needs one")
        root = MS.find_stick(stick_label)
        if root is None:
            raise FileNotFoundError(f"no removable drive labelled {stick_label} - plug the stick in (checked by LABEL)")
        snap, snap_dir = MS.snapshot(progs)                     # these exact bytes are what Joe approves and what goes out
        pl = MS.plan_stick(dest_nc, root, only)
        if sorted((p["file"], p["sha256"]) for p in pl["programs"]) != sorted((n, h) for n, _, h in snap):
            raise PermissionError("the published set changed while it was being checked - nothing sent")
        if not MS.joe_confirms(pl["say"], [p["file"] for p in pl["programs"]], f"{stick_label} ({root})"):
            raise PermissionError("Joe said No on Rowan's screen - nothing was written")     # a caller name can be typed; this can't
        try:
            out = MS.send_stick(dest_nc, root, BACKUP_ROOT, only, eject=bool(eject), progs=snap)
        finally:
            shutil.rmtree(snap_dir, ignore_errors=True)
        out.update(live=True, stick=root)
        self._shoplog("masso_send", dict(target=target, live=True, dest_nc=dest_nc, stick=root, files=[s_["file"] for s_ in out["sent"]]))
        return out
    else:
        if not fake_stick:
            raise ValueError("not live: give fake_stick = a folder to rehearse on (the real stick needs live=True + Joe's click)")
        import tempfile
        from .libs.shop import SHOPDATA as _SD
        sandboxes = [tempfile.gettempdir(), os.path.join(os.path.dirname(_SD), "projects", "_stick_rehearsal")]
        root, sb = MS.rehearsal_root(fake_stick, sandboxes)
        backup = MS.inside(sb, os.path.join(os.path.dirname(root.rstrip("\\/")), "_stick_backups"))     # backups stay in the sandbox
        eject = False
    out = MS.send_stick(dest_nc, root, backup, only, eject=bool(eject and live))
    out.update(live=bool(live), stick=root)
    self._shoplog("masso_send", dict(target=target, live=bool(live), dest_nc=dest_nc, stick=root, files=[s["file"] for s in out["sent"]]))
    return out


_attach(masso_send, "shop")


# ================================================================================ OpenCAMLib
@read
def ocl_status(self):
    """OpenCAMLib (the second CAM kernel, LGPL): installed on this machine? its version, and where Bois D'Arc Design uses it"""
    from .cam import ocl
    return ocl.status()


@read
def relief_from_stl(self, stl, width, out, res=0.01):
    """an STL (a carving, a model) -> a relief heightmap `width` inches wide (+ .png + .json): OpenCAMLib drops a needle-fine ball onto
    its TRIANGLES (exact, no rasterising); without OCL our own ray-cast fallback. Then a relief op carves it like any other"""
    import numpy as np
    from .cam import ocl
    from .relief import shapes
    from .units import parse
    Z, x0, y0, rr, kernel = ocl.heightmap(stl, parse(res), parse(width))
    out_ = shapes._save(Z - Z.min(), rr, out, dict(tool="relief_from_stl", origin_in=[0.0, 0.0], params=dict(stl=stl, kernel=kernel)))
    if isinstance(out_, dict):
        out_["kernel"] = kernel
    return out_


for _f in (masso_send_plan, flat_parts, export_svg, dogbone_solid, relief_from_stl, vector_add_halftone, probe_read, vector_surface, gear_make, vector_pattern, params_export, params_import, cutlist_export,
           vector_check, hardware_list, vector_hardware, ocl_status):
    _attach(_f)
