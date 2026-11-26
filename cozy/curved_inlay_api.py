"""CURVED V-INLAY commands (Joe 10-20: "reverse engineer the add in that allows inlays on a curve") - Bois D'Arc Design's own capability and code
(cozy/vector/curved_inlay.py has the geometry). The op itself is the MANUFACTURE Inlay op with curved=True; these commands give it
its surface, show both halves, and make the fit-test coupon:

  curved_surface        the job's curved top: a dome / barrel / saddle, a relief or turned-panel heightmap, a probed board, or a part's
                        curved face (the window sends its triangles) -> stored in the job (sha256), with its steepness and a picture
  curved_inlay_preview  both halves' simulated wood + the plug turned over and pressed in: the seat and the wall gaps at points along the
                        outline (from the toolpaths, or from the written + checked programs once they are green) -> numbers + PNGs
  curved_fit_test       a small curved coupon job with three inlays at three glue-gap settings (Joe cuts it once, keeps the one that
                        seats best, and uses that gap on the real piece)

Same rules as every command: reads change nothing; writes need the document locked by the caller and are logged; the programs go
through the vector workspace (Why lines, Joe's choices win, own audit + CozyCheck, one piece at a time); never the Masso or the REMOVABLE_USB_DRIVE."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import hashlib
import math
import os

import numpy as np

from .core.api import COMMANDS, UI, Cozy, read, write

PANEL = ("Manufacture", None)
KINDS = ("sphere", "barrel", "barrel_y", "saddle", "relief", "probe", "face", "none")


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _p(v, default=None):
    from .units import parse
    if v is None or v == "":
        return default
    return float(parse(v)) if isinstance(v, str) else float(v)


@write
def curved_surface(self, doc, kind, x=None, y=None, w=None, h=None, rise=None, file=None, depth=None, mm=False, tris=None, res=None,
                   plug_t=None, plug_material=None):
    """the job's CURVED top for a curved inlay (blank coordinates, inches; Z0 = the blank top, the curve below it):
    kind sphere | barrel | barrel_y | saddle  (x, y, w, h = its area on the blank, rise = how much it drops / rises - a sphere cap is a
                                               Wood-Eight-Ball style dome over the circle in that box; barrel runs along X)
    kind relief  (file = a heightmap .npy, x, y, depth)  -  a turned / domed panel from SCULPT or the relief tools
    kind probe   (file = probe points: xyz / Masso words / bCNC)  - a board that is ALREADY curved: it is not machined, only followed
    kind face    (tris = the triangles of a part's curved face from the window, flat list of x y z, blank coordinates)
    kind none    removes it. plug_t = the plug blank's thickness (default 3/4), plug_material (default walnut)."""
    from .vector import curved_inlay as CI
    from .vector import geom as G
    from .vector import job as J
    r = self.store.recipe(doc)
    if not J.is_vector_job(r) or r.get("rotary"):
        raise ValueError(f"{doc} is not a flat vector job - a curved inlay is cut on the flat bed")
    if kind not in KINDS:
        raise ValueError(f"kind: one of {KINDS}")
    if kind == "none":
        r.pop("curved", None)
        v, _, _ = self.store.save_recipe(doc, r)
        return dict(version=v, curved=None)
    st = r["stock"]
    machine = True
    src = None
    if kind in ("sphere", "barrel", "barrel_y", "saddle"):
        x, y = _p(x, 1.0), _p(y, 1.0)
        w, h = _p(w, st["w"] - 2 * x), _p(h, st["h"] - 2 * y)
        hs, region = CI.dome(x, y, w, h, _p(rise, 0.25), kind, _p(res, 0.02))
        src = dict(x=x, y=y, w=w, h=h, rise=_p(rise, 0.25))
    elif kind == "relief":
        if not file or not os.path.isfile(file):
            raise FileNotFoundError(f"no relief heightmap at {file}")
        hs, region = CI.from_relief(file, _p(x, 0.0), _p(y, 0.0), _p(depth))
        src = dict(file=file, sha256=hashlib.sha256(open(file, "rb").read()).hexdigest())
    elif kind == "probe":
        from .vector import probegrid as PR
        if not file or not os.path.isfile(file):
            raise FileNotFoundError(f"no probe file at {file}")
        P, fmt = PR.read(file, bool(mm))
        P = P - [st["x"], st["y"], 0.0]                                # probed in G54 -> blank coordinates
        hs, region = CI.from_probe(P, _p(res, 0.05))
        machine = False
        src = dict(file=file, format=fmt, points=len(P))
    else:
        if not tris:
            raise ValueError("kind face needs the face's triangles (the window sends them when a curved face is picked)")
        hs, region = CI.from_mesh(tris, _p(res, 0.02))
        src = dict(triangles=len(tris) // 9 if not isinstance(tris[0], (list, tuple)) else len(tris))
    if region.geom_type != "Polygon":
        region = max(G.polys(region), key=lambda q: q.area)
    blank = G.Polygon([(0, 0), (st["w"], 0), (st["w"], st["h"]), (0, st["h"])])
    if not blank.buffer(1e-6).contains(region):
        raise ValueError(f"the curved area X {region.bounds[0]:.2f}..{region.bounds[2]:.2f} Y {region.bounds[1]:.2f}..{region.bounds[3]:.2f} "
                         f"is not inside the {st['w']:g} x {st['h']:g} blank")
    zr = float(hs.Z.max() - hs.Z.min())
    if machine and zr > st["t"] - 0.25:
        raise ValueError(f"the curve is {zr:.3f} deep - leave at least 1/4 of the {st['t']:g} blank under it")
    sha = hashlib.sha256(hs.Z.astype(np.float32).tobytes() + repr((hs.x0, hs.y0, hs.res)).encode()).hexdigest()
    rel = f"assets/curved_surface_{sha[:10]}.npy"
    os.makedirs(self.store.p(doc, "assets"), exist_ok=True)
    hs.save(self.store.p(doc, *rel.split("/")), dict(kind=kind))
    slope = hs.slope()
    rings = [[list(map(float, p)) for p in region.exterior.coords]] + [[list(map(float, p)) for p in i.coords] for i in region.interiors]
    r["curved"] = dict(kind=kind, file=rel, sha256=sha, x0=hs.x0, y0=hs.y0, res=hs.res, region=rings, range=round(zr, 4),
                       slope_deg=round(math.degrees(math.atan(slope)), 1), machine=machine, source=src,
                       plug_t=_p(plug_t, 0.75), plug_material=plug_material or "walnut (contrast)")
    v, _, _ = self.store.save_recipe(doc, r)
    pic = _surface_picture(hs, region, self.store.p(doc, "assets", f"curved_surface_{sha[:10]}.png"), f"{doc} - curved surface ({kind})")
    out = {k: v2 for k, v2 in r["curved"].items() if k != "region"}
    return dict(version=v, curved=out, bbox=[round(b, 4) for b in region.bounds], picture=pic,
                note=("the board is followed as probed (not machined); Z0 = its highest point" if not machine else
                      "machined first (Surface Rough / Finish), then every pocket is measured down from it"))


def _surface_picture(hs, region, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    Z = hs.Z
    gy, gx = np.gradient(Z, hs.res)
    sh = np.clip(0.55 + 0.45 * (-gx - gy) / np.sqrt(1 + gx ** 2 + gy ** 2), 0, 1)
    x0, y0, x1, y1 = hs.bounds
    fig, ax = plt.subplots(figsize=(6, 6 * max(0.35, (y1 - y0) / max(x1 - x0, 1e-6))))
    ax.imshow(np.stack([0.85 * sh + 0.1, 0.70 * sh + 0.08, 0.45 * sh + 0.05], -1).clip(0, 1), origin="lower", extent=(x0, x1, y0, y1))
    cs = ax.contour(np.linspace(x0, x1, Z.shape[1]), np.linspace(y0, y1, Z.shape[0]), Z, levels=8, colors="k", linewidths=0.4)
    ax.clabel(cs, fontsize=6, fmt="%.3f")
    ax.plot(*region.exterior.xy, color="#204080", lw=1)
    ax.set_title(title, fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)
    return path


@read
def curved_state(self, doc):
    """the job's curved surface (kind, depth, steepest slope, where it came from, its picture) and its curved inlay ops - for the window"""
    from .vector import job as J
    if not self.store.exists(doc):
        return dict(doc=doc, curved=None, ops=[])
    r = self.store.recipe(doc)
    if not J.is_vector_job(r):
        return dict(doc=doc, curved=None, ops=[])
    cs = r.get("curved")
    out = {k: v for k, v in cs.items() if k != "region"} if cs else None
    pic = None
    if cs:
        p = self.store.p(doc, "assets", os.path.basename(cs["file"])[:-4] + ".png")
        pic = p if os.path.exists(p) else None
    ops = [dict(id=o["id"], label=o.get("label"), glue_gap=o.get("glue_gap"), start_depth=o.get("start_depth"), female_depth=o.get("female_depth"))
           for o in r["ops"] if o["type"] == "inlay" and o.get("curved")]
    return dict(doc=doc, curved=out, ops=ops, picture=pic)


@read
def curved_inlay_preview(self, doc, op=None, source="auto", out_dir=None, rows=False):
    """both halves of a curved inlay op + the plug pressed in: the seat (where it stops vs where the geometry says), the AIR between
    the pocket wall and the plug wall at points every 0.08 in along the outline, at levels from the curve down to the plug's face.
    source toolpaths | programs (the written, green programs) | auto (programs when they are green). Pictures: board, plug, section."""
    from .vector import curved_inlay as CI
    r = self.store.recipe(doc)
    ops = [o for o in r["ops"] if o["type"] == "inlay" and o.get("curved")]
    if not ops:
        raise ValueError(f"{doc} has no curved inlay op")
    o = next((q for q in ops if q["id"] == op), None) if op else ops[0]
    if o is None:
        raise KeyError(f"no curved inlay op {op} (have {[q['id'] for q in ops]})")
    used = source
    if source in ("auto", "programs"):
        try:
            pr = CI.proof_from_programs(self, doc, o["id"])
            used = "programs"
        except RuntimeError:
            if source == "programs":
                raise
            pr = CI.proof_from_segs(self, doc, o["id"])
            used = "toolpaths"
    else:
        pr = CI.proof_from_segs(self, doc, o["id"])
    out_dir = out_dir or self.store.p(doc, "cam", "vector", "curved_preview", o["id"])
    pics = CI.pictures(pr, out_dir, f"{r['name']} {o.get('label') or o['id']}")
    cur = pr["cur"]
    gap = float(cur["gap"])
    ok = pr["wall_gap_max_in"] <= gap and pr["wall_gap_min_in"] >= -0.006 and abs(pr["seat_error_in"]) <= 0.01 and pr["samples"] > 0
    out = dict(doc=doc, op=o["id"], source=used, pass_=bool(ok), seat_in=pr["seat_in"], seat_theory_in=pr["seat_theory_in"],
               seat_error_in=pr["seat_error_in"], samples=pr["samples"], wall_gap_max_in=pr["wall_gap_max_in"],
               wall_gap_mean_in=pr["wall_gap_mean_in"], wall_gap_min_in=pr["wall_gap_min_in"], glue_gap_in=gap,
               start_depth_in=cur["start"], pocket_depth_in=cur["F"],
               plug_face_below_curve_in=cur["start"], backing_above_curve_in=round(cur["F"] - gap, 4), pictures=pics,
               verdict=(f"the plug's walls lie on the pocket's walls within {pr['wall_gap_max_in']:.4f} in at {pr['samples']} points (glue gap "
                        f"{gap}); it seats {pr['seat_error_in']:+.4f} in from where the geometry says" if ok else
                        f"CHECK: wall gap up to {pr['wall_gap_max_in']:.4f} in (glue gap {gap}), seat {pr['seat_error_in']:+.4f} in"))
    if rows:
        out["rows"] = pr["rows"]
    return out


def curved_fit_test(self, name, gaps="0.01, 0.02, 0.03", rise=0.1875, shape="barrel", w=8.0, h=4.0, t=0.75, size=1.0, start=0.04,
                    depth=0.08, plug_t=0.5, material="pine", date=None, machine=None):
    """FIT TEST: a small curved coupon job `name` (a w x h x t blank, a barrel `rise` across it) with three diamond inlays (`size` wide)
    at three glue-gap settings, left to right - their plugs side by side on one plug blank. Cut it, glue the three plugs, re-surface, and
    keep the gap that seated best (walls tight, no step, no glue line) for the real piece. machine: "Cash" (default, .nc) or "Tango"
    (TASK_020: "Tango - ... .ngc", Redline-checked) - cut the coupon on the machine that will cut the real piece."""
    from .units import parse
    raw = gaps.split(",") if isinstance(gaps, str) else gaps
    gl = [float(parse(g)) for g in raw if str(g).strip()]
    if len(gl) != 3:
        raise ValueError("three glue gaps, like 0.01, 0.02, 0.03")
    w, h, t, size = float(parse(w)), float(parse(h)), float(parse(t)), float(parse(size))
    d = date or _RD.job_date()
    self.vector_new(name, w, h, t, material, date=d, machine=machine)
    self.curved_surface(name, shape, x=0.75, y=0.75, w=w - 1.5, h=h - 1.5, rise=rise, plug_t=plug_t)   # (the screws: 1/2 in from the corners)
    ops = []
    for k, g in enumerate(gl):
        cx, cy = 1.0 + (w - 2.0) * (k + 0.5) / 3, h / 2
        pts = [[cx - size / 2, cy], [cx, cy - size * 0.375], [cx + size / 2, cy], [cx, cy + size * 0.375]]
        oid = f"fit{k + 1}"
        self.vector_add_shape(name, "vectors", id=oid, vectors=[dict(closed=True, pts=pts)])
        lbl = f"Fit {'ABC'[k]} gap {g:g}"
        res = self.vector_add_op(name, "inlay", [oid], label=lbl, curved=True, glue_gap=g, start_depth=float(parse(start)),
                                 female_depth=float(parse(depth)))
        ops.append(dict(op=res["op"], label=lbl, glue_gap=g))
    t_ = self.vector_tree(name)
    fit = []
    for _o in ops:
        try:
            _pr = self.curved_inlay_preview(name, op=_o["op"], source="toolpaths")
            fit.append(dict(op=_o["op"], glue_gap=_o["glue_gap"], pass_=bool(_pr["pass_"]),
                            wall_gap_max_in=round(float(_pr["wall_gap_max_in"]), 4),
                            seat_error_in=round(float(_pr["seat_error_in"]), 4)))
        except Exception:
            fit.append(dict(op=_o["op"], glue_gap=_o["glue_gap"], pass_=None, wall_gap_max_in=None, seat_error_in=None))
    _passing = [f for f in fit if f["pass_"]]
    _wg = [f["wall_gap_max_in"] for f in _passing if f["wall_gap_max_in"] is not None]
    if not _passing:
        best, note = None, "none of the three gaps passes the computer wall-gap check (a wall gap is past its glue gap) - do not cut the real piece"
    elif len(_wg) >= 2 and (max(_wg) - min(_wg)) <= 0.001:
        best = None
        note = ("the computer wall-gap check cannot tell these gaps apart (all about %g in) - cut the coupon and pick the gap whose plug "
                "seats with tight walls" % _wg[0])
    else:
        _b = min(_passing, key=lambda f: f["wall_gap_max_in"] if f["wall_gap_max_in"] is not None else 9e9)
        best = _b["glue_gap"]
        note = "the tightest-seating gap on the computer check is %g (wall gap %g in); still cut the coupon" % (best, _b["wall_gap_max_in"])
    return dict(doc=name, ops=ops, fit=fit, best=best, note=note, setups=[dict(id=s["id"], label=s["label"], programs=[q["file"] for q in s["programs"]]) for s in t_["setups"]],
                how=("cut setup 1 (the coupon: curve + 3 pockets), setup 2 (the plug blank: shape + 3 plugs + cut-outs), glue the 3 plugs, "
                     "setup 3 (flatten the backs + re-surface). Look at each inlay's outline: keep the gap whose plug seated with tight walls"))


_attach(curved_fit_test, "shop")

for _fn in (curved_surface, curved_state, curved_inlay_preview):
    _attach(_fn)
