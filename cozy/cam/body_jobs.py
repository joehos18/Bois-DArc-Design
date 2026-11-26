"""BODY JOBS (10-22): the CAM of a SolidCraft design whose parts went as their EXACT bodies (cozy/sc/body_route.py) - made as
ordinary VECTOR JOBS, so every program is generated, audited and CozyCheck'ed by the proven vector workspace (cozy/vector).

Per placed part (a mirrored LEFT part is its own blank and its own programs - never a mirrored file):
  FLAT JOB  "<design> <part>": the blank = the part's machine box + a 3/4 in margin, planed to the part's thickness
     top      a POCKET per floor depth the top sees, each over that floor and every deeper one (a stepped pocket clears level by
              level), and a RELIEF (flat rough in z-levels + ball finish, drop-cutter - never below the surface) over the curved /
              slanted region, on the top's depth map from the exact body
     bottom   the same with face bottom (the vector workspace flips the blank end over end)
     cut-out  the outline, outside, through, with tabs, on the LAST side machined; holes through the part first
  END JOBS  "<design> <part> end A|B": the part END UP on the folding leaf - a pocket per floor the end sees behind wood the top and
            the bottom cannot reach (Domino slots, end mortises)
  EDGE JOBS "<design> <part> front|back edge": the part on its edge, edge up - the same for slots in an edge
  SLIDING DOVETAILS (10-23, the COZY > JOINERY > Sliding Dovetail add-in): its socket and its tail are read from the add-in's own
            features, checked against the analysed body, and cut the Bath Hutch way (cozy/vector/sliding_dovetail.py) - the socket on
            the side's flat blank (T2 approach pockets + middle, one T10 loop), the tail END UP on the leaf (T2 rough, one T10 loop). The
            pockets, reliefs and hand work the body route would make of them are left out
A bit is chosen to FIT (it enters the region) and to REACH (its flute covers the depth). An op no shop bit can cut is BLOCKED and
listed with why - never generated with a bit that cannot do it. What a round bit leaves in inside corners and the material no side
reaches (leftovers) are HAND WORK, listed with their size. The COZY tab shows these jobs' setups as one tree (tree / generate /
publish below), flat blanks first, then edge work, then the leaf."""
import datetime
import json
import math
import os
import re
import shutil

import numpy as np

from .. import safefile as SF  # T3d: the one safe save for every shared file
from .. import rundate as _RD

MM = 25.4
MARGIN = 0.75                  # round the part on its blank (the door panel's): the cut-out kerf, the tabs, the hold-down
OFF = 2.0                      # the blank's front-left corner, 2 in off both fences (the 2x3x4 block)
POCKET_BITS = (1, 2, 6, 4)     # biggest first: T1 1/2 compression, T2 1/4 upcut, T6 1/8 flat, T4 1/8 downcut
CUT_BITS = (5, 1)              # cut-out: T5 1/4 compression where it reaches, else T1 1/2 compression
CORNER_MIN_IN2 = 0.0005        # inside-corner wood smaller than this is not worth a line
TESS_IN = 0.01 / MM            # the analysis' tessellation (body_route.TOL_MM): rings closer than this are one boundary
SIDE_NAME = {"+x": "end B", "-x": "end A", "+y": "back edge", "-y": "front edge"}
KIND_ORDER = {"flat": 0, "edge": 1, "end": 2}
INDEX = ("cam", "body_jobs.json")


# ------------------------------------------------------------------------------------------------ geometry helpers
def _region(rings_mm, dx=0.0, dy=0.0, fx=None):
    """rings (mm, even-odd) -> a shapely region in inches, moved by (dx, dy); fx(x, y) maps a point first (side views)"""
    from ..vector import geom as G
    vecs = []
    for r in rings_mm:
        pts = [(fx(p[0], p[1]) if fx else (p[0] / MM, p[1] / MM)) for p in r]
        vecs.append(dict(closed=True, pts=[[x + dx, y + dy] for x, y in pts]))
    return G.regions(vecs).buffer(0)


def _vectors(region):
    from ..vector import geom as G
    return [dict(closed=True, pts=[[round(x, 6), round(y, 6)] for x, y in v["pts"]]) for v in G.from_polygon(region)]


def _fits(region, dia, within=None):
    """the bit enters the region (and what it cannot reach: the region less its opening by the bit's radius - inside the part
    `within` when given: what it leaves in the waste the cut-out takes is no one's business)"""
    r = dia / 2.0
    inner = region.buffer(-r - 0.002)
    if inner.is_empty:
        return False, region.area
    left = region.difference(region.buffer(-r).buffer(r))
    return True, (left.intersection(within) if within is not None else left).area


def _enters_every(vectors, dia):
    """the bit goes into EVERY closed region these vectors draw: the test an inside profile makes when it is generated
    (vector/toolpaths.profile: the region shrunk by the bit's radius is not empty), one region at a time - a profile given a wide
    window and a narrow one would cut the wide one and leave the narrow one out without a word"""
    from ..vector import geom as G
    polys = G.polys(G.regions(vectors))
    return bool(polys) and all(G.polys(G.offset(pg, -dia / 2.0)) for pg in polys)


def _open_sides(reg, filled, reach):
    """where a pocket meets the part's outline it has no wall: the bit runs on past it into the margin (the cut-out takes that
    wood), so the pocket's corners there come out square - a through dado's ends (10-23, Esme Lesson 3: as a closed pocket the
    1/2 in bit stopped a radius short of each edge and the 1/4 rest pass still left a 1/8 in round in all four corners - a square
    shelf would not go in). -> the region to cut (inches)"""
    from shapely.ops import unary_union
    # the stretches of the pocket's boundary that lie on the outline (within a hair: the region was opened and closed by 1e-6), each
    # pushed straight out by `reach` - flat ends, so the run-out keeps the pocket's own width and cuts no more waste than it must
    shared = reg.boundary.intersection(filled.boundary.buffer(1e-5))
    from shapely.geometry import LineString
    # one straight segment at a time: the hair-long stubs where a stretch turns up the pocket's walls would push the run-out sideways
    segs = [LineString([p, q]) for g in getattr(shared, "geoms", [shared]) if g.geom_type in ("LineString", "LinearRing")
            for p, q in zip(g.coords, list(g.coords)[1:]) if math.dist(p, q) > 1e-4]
    if not segs:
        return reg
    band = unary_union([sg.buffer(reach, cap_style=2) for sg in segs]).difference(filled)
    # one region with the pocket (a hair gap closed with square corners, never rounded)
    return unary_union([reg, band]).buffer(1e-6, join_style=2).buffer(-1e-6, join_style=2)


def _material(species):
    s = (species or "pine").lower()
    return "pine" if "pine" in s else s


def _safe(s):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 _-]", "", s)).strip()


def plain(s):
    """a name Joe reads at the Masso (10-14): words only - no setup codes (L10, MT-A2), no tool numbers, no underscores"""
    w = re.sub(r"[_]+", " ", s)
    w = re.sub(r"\bT\d+\b|\b[A-Z]{1,3}-?[A-Z]?\d{1,2}\b", " ", w)
    return _safe(w) or "Design"


def part_title(part, definition, occ, shop=None):
    """'Arm Heel Left' from the cut-list name and the side"""
    base = (definition.get("cutlist") or part).replace("_", " ").strip().title()
    sd = occ.get("side") or (shop or {}).get("side") or ""
    side = {"L": "Left", "R": "Right", "LEFT": "Left", "RIGHT": "Right"}.get(str(sd).upper(), "")
    return plain(f"{base} {side}".strip())


# ------------------------------------------------------------------------------------------------ one part -> job specs
def tabs_leave_wood(shop):
    """T3: the shop's cut_out_tabs_leave_wood, read strictly (true / false / nothing; anything else is refused). On: the body route's
    cut-outs get tab_width_is_wood, so a tab leaves its width of wood for the bit chosen - 3/8 in under the 1/2 in T1 too"""
    from ..vector import workspace as W
    if shop is None or not hasattr(shop, "cam_default"):    # T3b: no shop (a stand-in engine) is nothing set: off
        return False
    return W._switch(shop.cam_default("cut_out_tabs_leave_wood"), "cut_out_tabs_leave_wood")


LAST_SEND = ("cam", "body_jobs_last_send.json")            # T3c: the LAST Send's own outcome, written by every Send whatever it was


def _last_send(cozy, doc, ok, why=None, shop_default=False):
    """T3c: the one record of the last Send - it made its jobs, or the shop's CAM default refused it, or it failed for another reason"""
    SF.save_json(cozy.store.p(doc, *LAST_SEND), dict(ok=bool(ok), why=why, shop_default=bool(shop_default),
                                                       when=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))


def last_send(cozy, doc):
    """the last Send's record (None: no Send recorded one)"""
    p = cozy.store.p(doc, *LAST_SEND)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def part_specs(design, part, a, art_dir, species, title=None, joints=(), cut_elsewhere=None, notes=None, leave_wood=False):
    """the jobs one part needs, as plain specs (nothing written): flat + end + edge jobs, plus the hand work and the blocked ops.
    design + title name the jobs (plain words: they become the program names); joints: its sliding dovetail features
    (sliding_dovetail.from_export); cut_elsewhere: rects (part frame, inches) another program clears whole (a mixed door's leaf at a
    rail's tenon end) - no hand work is counted inside them; notes (a list, filled): what was judged and left out, said once"""
    title = title or plain(part)
    from ..vector import bits as B
    L, W, T = (v / MM for v in a["size_mm"])
    mat = _material(species)
    hand, blocked = [], []
    specs = []
    bw, bh = round(L + 2 * MARGIN, 4), round(W + 2 * MARGIN, 4)
    flat = dict(kind="flat", doc=_safe(f"{design} {title}"), part=part, blank=[bw, bh, round(T, 4)], material=mat, objects=[], ops=[],
                note=f"{part}: blank {bw:g} x {bh:g}, planed to {T:.4f} (the part's thickness); the part sits {MARGIN} in in from its "
                     f"front-left corner, its length along X")
    outline = _silhouette(a, part, notes)
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    filled = unary_union([Polygon(p.exterior) for p in getattr(outline, "geoms", [outline])]).buffer(0)
    from shapely.geometry import box as _box
    elsewhere = unary_union([_box(x0 + MARGIN, y0 + MARGIN, x1 + MARGIN, y1 + MARGIN) for x0, y0, x1, y1 in cut_elsewhere or []])
    judged = filled.difference(elsewhere) if cut_elsewhere else filled          # where a corner left behind is really left
    dv = _dovetails(part, a, joints, filled, blocked)
    sides_used = []
    for face in ("top", "bottom"):
        v = a[face]
        lbl = "" if face == "top" else "Bottom "
        levels = _levels(v["floors"])
        guard = dv["protect"][face]                 # a sliding dovetail's socket / tail: its own ops cut it, nothing else
        curved = (_region(v["curved"], MARGIN, MARGIN) if v["curved"] else Polygon()).difference(guard)
        used = _relief_op(flat, blocked, hand, part, face, lbl, v, a, art_dir, guard)
        for k, (dmm, _) in enumerate(levels):
            if dmm <= 1e-3:
                continue
            d = dmm / MM
            # cleared to this level: inside the outline (its through holes too: the window cut takes them on), less the wood that
            # stays above it - every shallower floor and the curved region (the 3D passes shape that)
            keep = unary_union([g for dd, g in levels if dd < dmm - 2e-3] + [curved, guard]).buffer(0)
            reg = filled.difference(keep).buffer(-1e-6).buffer(1e-6)
            # a sliver of `keep` under the tessellation (a face edge seen edge-on) never splits the pocket in two (10-23 #142)
            reg = reg.buffer(0.5 * TESS_IN, join_style=2).buffer(-0.5 * TESS_IN, join_style=2).intersection(filled)
            if reg.is_empty or reg.area < 1e-6:
                continue
            # an open side (the region reaches the outline) runs into the margin: never past it, never into a neighbour
            reg = _open_sides(reg, filled, max(B.bit(n)["dia"] for n in POCKET_BITS) + 0.05)
            tool, rest, left = _pocket_bits(reg, d, within=judged)
            what = f"{part} {face} pocket {d:.3f} deep ({reg.area:.2f} sq in)"
            if tool is None:
                fit = [n for n in POCKET_BITS if _fits(reg, B.bit(n)["dia"])[0]]
                blocked.append(dict(part=part, op=what, why=(f"no shop bit both fits and reaches {d:.3f}: " +
                                                            (", ".join(f"T{n} reaches {B.reach(n):g}" for n in fit) if fit else
                                                             "none is narrow enough") + " - a longer bit (or a smaller one with more reach) is needed")))
                continue
            oid = f"{face}_floor_{k + 1}"
            flat["objects"].append(dict(id=oid, vectors=_vectors(reg)))
            op = dict(type="pocket", objects=[oid], label=f"{lbl}Pocket {_frac(d)} Deep", depth=round(d, 4), tool=tool, face=face)
            if rest:
                op["rest_tool"] = rest
            flat["ops"].append(op)
            used = True
            if left > CORNER_MIN_IN2:
                hand.append(f"{part} {face}: the {B.bit(rest or tool)['dia']:g} bit leaves {left:.4f} sq in in the inside corners of the "
                            f"{d:.3f} deep pocket - pare them square, or round the mating part's corners in the design")
        for k, sk in enumerate(dv["sockets"][face]):  # the sockets, after the pockets, before the cut-out
            oid = f"{face}_dovetail_{k + 1}"
            flat["objects"].append(dict(id=oid, vectors=[dict(closed=False, pts=[[round(x + MARGIN, 6), round(y + MARGIN, 6)] for x, y in sk["line"]])]))
            flat["ops"].append(dict(type="sliding_dovetail", objects=[oid], label=f"{lbl}Dovetail Socket" + (f" No {k + 1}" if k else ""),
                                    half="socket", depth=sk["depth"], neck=sk["neck"], face=face, **_joint_params(sk)))
            used = True
        if used:
            sides_used.append(face)
    # holes through the part, then the cut-out, on the last side machined
    last = "bottom" if "bottom" in sides_used else "top"
    t_out = T + 0.035
    ctool = next((n for n in CUT_BITS if B.reach(n) >= t_out - 1e-9), None)
    polys = list(getattr(outline, "geoms", [outline]))
    if ctool is None:
        blocked.append(dict(part=part, op=f"{part} cut-out {t_out:.3f} deep", why="no shop cut-out bit reaches through"))
    else:
        holes = [h for p in polys for h in p.interiors]
        if holes:
            from shapely.geometry import Polygon
            hreg = Polygon(holes[0]) if len(holes) == 1 else Polygon(holes[0]).union(Polygon(holes[1])) if len(holes) == 2 else None
            if hreg is None:
                from shapely.ops import unary_union
                hreg = unary_union([Polygon(h) for h in holes])
            # the windows' bit FITS every window and REACHES through (11-11, Esme's Bench Cleat ruling: picked by reach alone, the
            # 1/2 in T1 was written onto 11 mm windows and Generate stopped with "the 0.5 in bit does not fit inside these vectors")
            wvec = _vectors(hreg)
            wtool = next((n for n in CUT_BITS if B.reach(n) >= t_out - 1e-9 and _enters_every(wvec, B.bit(n)["dia"])), None)
            if wtool is None:
                fit = [n for n in CUT_BITS if _enters_every(wvec, B.bit(n)["dia"])]
                blocked.append(dict(part=part, op=f"{part} windows {t_out:.3f} deep", why=(
                    f"no shop bit both fits and reaches {t_out:.3f}: " +
                    (", ".join(f"T{n} reaches {B.reach(n):g}" for n in fit) if fit else "none is narrow enough") +
                    " - a longer bit (or a smaller one with more reach) is needed")))
            else:
                flat["objects"].append(dict(id="windows", vectors=wvec))
                flat["ops"].append(dict(type="profile", objects=["windows"], label=("Bottom " if last == "bottom" else "") + "Windows",
                                        side="inside", tabs=0, tool=wtool, face=last))
        from shapely.geometry import Polygon
        outer = Polygon(polys[0].exterior) if len(polys) == 1 else None
        if outer is None:
            from shapely.ops import unary_union
            outer = unary_union([Polygon(p.exterior) for p in polys])
        flat["objects"].append(dict(id="outline", vectors=_vectors(outer)))
        flat["ops"].append(dict(type="profile", objects=["outline"], label="Cutout", side="outside", tool=ctool, face=last,
                                **({"tab_width_is_wood": True} if leave_wood else {})))    # T3: only when the shop asks for it
        r = B.bit(ctool)["dia"] / 2.0
        left = outer.buffer(r).buffer(-r).difference(outer).difference(elsewhere).difference(_tail_cutbacks(dv["tails"])).area
        # The leaf's square stopped-tail cutback removes its own concave corner after this flat cut-out.
        if left > CORNER_MIN_IN2:
            hand.append(f"{part}: the cut-out's {2 * r:g} bit leaves {left:.4f} sq in in the outline's inside corners (notches) - pare them, "
                        f"or round those corners in the design")
    specs.append(flat)
    # ends and edges: one job per side that has pockets
    by_view = {}
    for sp in a.get("side_pockets", []):
        by_view.setdefault(sp["view"], []).append(sp)
    leftovers = list(a.get("leftovers", []))
    for view in list(by_view):                      # a closed slot that opens only onto a CURVED edge: one blocked cut, said plainly
        keep = []
        for sp in by_view[view]:
            cb = _curved_edge_slot(part, sp, filled, L, W, T, leftovers)
            if cb:
                blocked.append(cb)
            else:
                keep.append(sp)
        by_view[view] = keep
        if not keep:
            del by_view[view]
    tails = {t["view"]: t for t in dv["tails"]}
    for view in sorted(set(by_view) | set(tails)):
        spec = _side_spec(design, part, view, by_view[view], L, W, T, mat, blocked, hand, title) if view in by_view else None
        if view in tails:
            spec = _tail_spec(design, part, tails[view], mat, title, spec)
        if spec:
            specs.append(spec)
    noise = []
    for lo in leftovers:
        if any(_inside(lo, bx) for bx in dv["boxes"]):
            continue                                # the socket's undercut flanks: its T10 loop cuts them
        if _grid_noise(lo, a):
            noise.append(lo)
            continue
        hand.append(f"{part}: {lo['volume_mm3'] / MM ** 3:.3f} cu in no setup reaches with a straight bit (x {lo['min'][0] / MM:.2f}..{lo['max'][0] / MM:.2f}, "
                    f"y {lo['min'][1] / MM:.2f}..{lo['max'][1] / MM:.2f}, z {lo['min'][2] / MM:.2f}..{lo['max'][2] / MM:.2f} in the part's own frame) "
                    f"- pare it by hand, or cut it on the tilted leaf")
    if noise and notes is not None:
        notes.append(f"{part}: {len(noise)} single grid cells along its walls ({sum(lo['volume_mm3'] for lo in noise) / MM ** 3:.4f} cu in in all) "
                     f"are the {a.get('grid_mm', 0.5):g} mm gap grid stepping across a curved or slanted wall, not wood left - the wall "
                     f"itself is cut by its pocket / cut-out")
    if any(g.get("variant") for gs in dv["sockets"].values() for g in gs):
        _orient_variant_flat(flat)
    return specs, hand, blocked


SILHOUETTE_TOL_IN2 = 0.01      # an outline that disagrees with its own faces by more than this is not used


def _silhouette(a, part, notes=None):
    """the part's outline on its blank (inches, + margin): the analysis' top outline - unless it disagrees with the faces each side sees.
    Every point of the silhouette is a floor or a curved face of each view, so the union of a view's faces IS its outline. 10-23 #142: the
    arched top rail's top outline ran straight along the rabbet and left out a whole horn (4.43 sq in; its bottom outline was 1.04 too big)
    - the cut-out followed it and would have cut the horn off. Then the faces' union of both views is the outline, and it is said once."""
    from shapely.ops import unary_union
    o = _region(a["top"]["outline"], MARGIN, MARGIN)
    seen, off = [], []
    for face in ("top", "bottom"):
        v = a[face]
        g = unary_union([_region(f["rings"], MARGIN, MARGIN) for f in v["floors"]] + ([_region(v["curved"], MARGIN, MARGIN)] if v["curved"] else []))
        g = g.buffer(TESS_IN, join_style=2).buffer(-TESS_IN, join_style=2)       # faces a tessellation leaves a hair apart are one
        seen.append(g)
        ov = _region(v["outline"], MARGIN, MARGIN)
        d = max(ov.difference(g).area, g.difference(ov).area)
        if d > SILHOUETTE_TOL_IN2:
            off.append(f"{face} {d:.3f} sq in")
    if not off:
        return o
    if notes is not None:
        notes.append(f"{part}: the analysis outline disagrees with the faces it was traced from ({', '.join(off)}) - the faces both sides "
                     f"see are its outline here (a fault in the body analysis to fix)")
    return unary_union(seen).buffer(0)


def _grid_noise(lo, a):
    """a leftover one gap-grid cell thin and under a thousandth of a cubic inch: the dexel grid stepping across a wall that is not on its
    lines (95 of them on the arched L11 panel, 10-23 #142, 0.003 cu in in all) - not wood a setup misses. A real leftover is wider than
    one cell both ways or bigger (the L10 rear leg's 0.015 cu in sliver)."""
    g = float(a.get("grid_mm") or 0.5) * 1.5
    return min(lo["max"][0] - lo["min"][0], lo["max"][1] - lo["min"][1]) <= g and lo["volume_mm3"] < 0.001 * MM ** 3


def _curved_edge_slot(part, sp, filled, L, W, T, leftovers):
    """a side pocket whose edge is not straight over it (an arched rail's panel groove): from the edge it is a 3D slot following the
    curve, and the edge job cuts flat-bottomed pockets only - so it is BLOCKED, with its real size. The leftovers in the same slot (where
    the curve hides it from the edge view) join it, so it is one item, not many. -> the blocked dict, or None for an ordinary pocket"""
    from shapely.geometry import LineString
    view = sp["view"]
    us = [p[0] / MM for r in sp["rings"] for p in r]
    vs = [p[1] / MM for r in sp["rings"] for p in r]
    u0, u1 = min(us), max(us)
    along_x = view in ("+y", "-y")
    to_part = (lambda u: u) if view != "-x" else (lambda u: W - u)
    rec = []
    for k in range(41):
        u = to_part(u0 + (u1 - u0) * (0.0005 + 0.999 * k / 40))
        ln = (LineString([(u + MARGIN, -1), (u + MARGIN, W + 2 * MARGIN + 1)]) if along_x else
              LineString([(-1, u + MARGIN), (L + 2 * MARGIN + 1, u + MARGIN)]))
        g = filled.intersection(ln)
        if g.is_empty:
            continue
        lo_, hi_ = (g.bounds[1], g.bounds[3]) if along_x else (g.bounds[0], g.bounds[2])
        rec.append({"+y": W + MARGIN - hi_, "-y": lo_ - MARGIN, "+x": L + MARGIN - hi_, "-x": lo_ - MARGIN}[view])
    if not rec or max(rec) - min(rec) < 0.01:
        return None                                 # a straight edge: an ordinary slot for the edge job
    d = sp["depth_mm"] / MM
    v0, v1 = min(vs), max(vs)
    # a FLAT-bottomed slot in a curved edge (a Domino slot in a spline leg) is still the edge job's: its pocket cuts air down to the edge,
    # then the slot. Only when the pocket's prism - its footprint from the curved edge down to its floor - holds far more than the gap
    # the analysis measured does its floor follow the curve, and a flat pocket would cut the wood around it (the arch groove: ~4 cu in
    # of prism for 0.51 of gap - it would have cut through both horns)
    reg = _region(sp["rings"])
    prism = reg.area * max(d - sum(rec) / len(rec), 0.0)
    if prism <= 1.25 * sp.get("gap_mm3", 0.0) / MM ** 3 + 0.01:
        return None
    ax = 0 if along_x else 1
    pu0, pu1 = sorted((to_part(u0), to_part(u1)))
    joined = [lo for lo in leftovers if lo["min"][2] / MM < v1 - 1e-3 and lo["max"][2] / MM > v0 + 1e-3
              and lo["min"][ax] / MM < pu1 + 0.05 and lo["max"][ax] / MM > pu0 - 0.05]
    for lo in joined:
        leftovers.remove(lo)
        pu0, pu1 = min(pu0, lo["min"][ax] / MM), max(pu1, lo["max"][ax] / MM)    # its length: the pocket and the ends the curve hides
    vol = (sp.get("gap_mm3", 0.0) + sum(lo["volume_mm3"] for lo in joined)) / MM ** 3
    edge = SIDE_NAME[view]
    return dict(part=part, op=f"{part} closed slot in the curved {edge} ({vol:.3f} cu in, {pu1 - pu0:.2f} long)",
                why=f"the slot lies {-v1:.3f} to {-v0:.3f} below the top face, with wood on both faces over it, so no face setup reaches it; "
                    f"it opens only onto the {edge}, which is curved here (it drops {max(rec) - min(rec):.3f} along the slot), and runs "
                    f"{d - max(rec):.4f} into that edge, up to {d:.4f} below the edge's highest wood. The edge job cuts flat-bottomed "
                    f"pockets only - cut it with a slot cutter along the curve, or open it to a face in the design (a rabbet open to the "
                    f"back is a pocket from that face on the flat blank)")


NEAR_VERTICAL = 0.1          # a curved strip narrower than 1/10 of its depth leans under ~6 deg: no ball follows it - the pocket cuts it straight


def _relief_op(flat, blocked, hand, part, face, lbl, v, a, art_dir, guard=None):
    """the side's curved / slanted region -> one relief op (flat rough + ball finish) on the analysis' depth map, as deep as the
    curved faces themselves go (deeper floors are their pockets'). Placed BEFORE the side's pockets: its audit judges wood no pocket
    has touched. guard: wood other ops cut (a sliding dovetail's tail cheeks), left out. -> True when the op was added"""
    if not (v["curved_area_mm2"] > 1.0 and v["curved"]):
        return False
    if guard is not None and not guard.is_empty and _region(v["curved"], MARGIN, MARGIN).difference(guard).area < 1e-4:
        return False                                # all of it is a dovetail's: its own job cuts it
    dm = next((m for m in a.get("depths", []) if m.get("view") == face and m.get("file")), None)
    if dm is None:
        blocked.append(dict(part=part, op=f"{part} {face} 3D region ({v['curved_area_mm2'] / MM ** 2:.2f} sq in)",
                            why="no depth map came with the analysis - Send again"))
        return False
    cur = whole = _region(v["curved"], MARGIN, MARGIN) if guard is None else _region(v["curved"], MARGIN, MARGIN).difference(guard)
    deep_mm = v.get("curved_deepest_mm")
    # a near-vertical slanted wall (a notch cut by a leg that leans a few degrees): narrower than a tenth of its depth, so no ball can
    # follow it. The pocket next to it cuts it straight; the thin wedge between is HAND WORK, said with its size - not a 3D pass that
    # leaves most of it anyway
    dd = (deep_mm or 0.0) / MM
    keep = []
    for g in getattr(cur, "geoms", [cur]):
        x0_, y0_, x1_, y1_ = g.bounds
        width = g.area / max(x1_ - x0_, y1_ - y0_, 1e-9)
        if dd > 0 and width < NEAR_VERTICAL * dd:
            if g.area * dd / 2 < 0.001:
                continue                    # a vertical wall the tessellation tilted a hair: nothing to pare
            hand.append(f"{part} {face}: a slanted wall {max(x1_ - x0_, y1_ - y0_):.3f} long leans {width:.3f} over {dd:.3f} deep - too "
                        f"steep and narrow for the ball, the pocket cuts it straight: pare the {g.area * dd / 2:.4f} cu in wedge to the line")
        else:
            keep.append(g)
    if not keep:
        return False
    from shapely.ops import unary_union
    cur = unary_union(keep)
    npy, Z, x0, y0, deep = _relief_map(os.path.join(art_dir, dm["file"]), dm, part, face, cur,
                                       None if deep_mm is None else deep_mm / MM)
    grid = _grid_box(dm, x0, y0)
    bnd = cur.buffer(0.25).intersection(grid.buffer(-0.02)).buffer(0)
    oid = f"{face}_curved"
    flat["objects"].append(dict(id=oid, vectors=_vectors(bnd)))
    op = dict(type="relief", objects=[oid], label=f"{lbl}Shape", file=npy, x=round(x0, 6), y=round(y0, 6), depth=round(deep, 4), face=face)
    if v.get("detail"):                 # a carving (mixed_door: a door panel's relief in its seat): the New Door's detail and fine balls,
        did = f"{face}_carving"         # only on the carving - T8 where the 1/4 ball left wood, T9 where the 1/8 tip still did
        flat["objects"].append(dict(id=did, vectors=_vectors(_region(v["detail"], MARGIN, MARGIN))))
        op.update(detail_tool=8, detail_objects=[did], fine_tool=9, fine_objects=[did])
    if _steep_share(Z, whole, x0, y0, dm["spacing_mm"] / MM) > 0.05:      # judged on the whole curved region, slivers too
        op["cross"] = True          # steep walls (a notch cut by a leaning leg): rows both ways - a wall running WITH the rows is only
        op["stepover"] = 0.02       # ... reached by rows running into it; closer rows: a steep wall drops a lot between two of them
    flat["ops"].append(op)          # reached by rows running into it (relief_cam.finish); off for gentle carvings, it doubles the finish
    return True


def _steep_share(Z, region, x0, y0, res, slope=1.7):
    """the share of the region steeper than 60 deg (|grad| > tan 60)"""
    from shapely import contains_xy
    gy, gx = np.gradient(Z, res)
    ny, nx = Z.shape
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    m = contains_xy(region, X, Y)
    return float(np.mean(np.hypot(gx, gy)[m] > slope)) if m.any() else 0.0


def _side_spec(design, part, view, sps, L, W, T, mat, blocked, hand, title):
    """an end (the leaf, END UP) or an edge (the part on edge) with its pockets, in that job's own drawing frame"""
    from ..vector import bits as B
    end = view in ("+x", "-x")
    if end:                                       # (u, v) = (y, z): across the width, through the thickness (bottom face at the front)
        bw, bh = W, T
        fx = (lambda u, v: (u / MM, v / MM + T)) if view == "+x" else (lambda u, v: (W - u / MM, v / MM + T))
        front = "BOTTOM"
    else:                                         # (u, v) = (x, z): along the length, through the thickness
        bw, bh = L, T
        fx = (lambda u, v: (u / MM, -v / MM)) if view == "+y" else (lambda u, v: (u / MM, v / MM + T))
        front = "TOP" if view == "+y" else "BOTTOM"
    name = SIDE_NAME[view]
    spec = dict(kind="end" if end else "edge", doc=_safe(f"{design} {title} {name.title()}"), part=part, view=view, material=mat, objects=[], ops=[],
                front=front, side_name=name)
    deepest = 0.0
    for k, sp in enumerate(sorted(sps, key=lambda s: s["depth_mm"])):
        d = sp["depth_mm"] / MM
        reg = _region(sp["rings"], 0.0, 0.0, fx)
        tool, rest, left = _pocket_bits(reg, d)
        what = f"{part} {name} pocket {d:.3f} deep ({reg.area:.2f} sq in)"
        if tool is None:
            fit = [n for n in POCKET_BITS if _fits(reg, B.bit(n)["dia"])[0]]
            blocked.append(dict(part=part, op=what, why=(f"no shop bit both fits and reaches {d:.3f}: " +
                                                        (", ".join(f"T{n} reaches {B.reach(n):g}" for n in fit) if fit else
                                                         "none is narrow enough (the slot is " + f"{_narrowest(reg):.3f} wide)") +
                                                        " - a longer bit is needed")))
            continue
        oid = f"{view.replace('+', 'p').replace('-', 'm')}_slot_{k + 1}"
        spec["objects"].append(dict(id=oid, vectors=_vectors(reg)))         # blank coordinates (the job puts the blank at G54 + its x, y)
        op = dict(type="pocket", objects=[oid], label=f"Pocket {_frac(d)} Deep" + (f" No {k + 1}" if k else ""), depth=round(d, 4), tool=tool)
        if rest:
            op["rest_tool"] = rest
        spec["ops"].append(op)
        deepest = max(deepest, d)
        if left > CORNER_MIN_IN2:
            hand.append(f"{part} {name}: the {B.bit(rest or tool)['dia']:g} bit leaves {left:.4f} sq in in the slot's corners - a Domino's own round "
                        f"ends fit them; square tenons need the corners pared")
    if not spec["ops"]:
        return None
    if end:
        spec.update(blank=[round(bw, 4), round(bh, 4), round(deepest + 0.25, 4)],
                    note=f"{part} END UP on the folding leaf ({name}): its {front} face toward the front; cuts {deepest:.3f} deep into the end")
    else:
        spec.update(blank=[round(bw, 4), round(bh, 4), round(W, 4)],
                    note=f"{part} ON EDGE ({name} up), its {front} face toward the front fence, held in the vise; Z0 = the top of the edge")
    return spec


def _dovetails(part, a, joints, filled, blocked):
    """the part's sliding dovetails (sliding_dovetail.in_part), each checked against the analysed body before it replaces what the
    body route would cut there -> dict(sockets={face: [...]}, tails=[...], protect={face: blank region}, boxes=[part-frame mm boxes])"""
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    from ..vector import bits as B
    from ..vector import sliding_dovetail as SD
    out = dict(sockets={"top": [], "bottom": []}, tails=[], protect={"top": Polygon(), "bottom": Polygon()}, boxes=[])
    T = a["size_mm"][2] / MM
    for j in joints:
        g = SD.in_part(j, a, MM)
        why = g.get("error")
        if why is None and g["half"] == "socket":
            x0, y0, x1, y1 = g["strip"]
            mr = _strip(g, g["neck"])
            mouth = (mr if g.get("variant") else box(*mr)).intersection(filled)
            floor = _strip(g, g["wide"]) if g.get("variant") else None
            v = a[g["face"]]
            fl = unary_union([_region(f["rings"], MARGIN, MARGIN) for f in v["floors"] if abs(f["depth_mm"] / MM - g["depth"]) < 1e-4] or [Polygon()])
            wa = max(abs(c) for c in SD.socket_offsets(g["wide"])) + B.bit(SD.BIT)["dia"] / 2.0 + 0.05
            ends = _approach(g, wa, SD.APPROACH)
            if floor is not None:
                tolerance = TESS_IN + 0.00001
                corridor = box(*_strip(dict(line=g["line"]), g["wide"])).intersection(filled)
                # View floors are visibility-clipped by the undercut walls: only the mouth sees the floor. Its complete
                # floor footprint still protects the undercut and excludes its analytically recognized leftovers below.
                expected = mouth
                actual = fl.intersection(corridor)
                bad_floor = (not expected.difference(actual.buffer(tolerance)).is_empty or
                             not actual.difference(expected.buffer(tolerance)).is_empty)
            else:
                bad_floor = fl.intersection(mouth).area < 0.99 * mouth.area
            if mouth.is_empty or bad_floor:
                why = f"the body does not show its {g['depth']:.4f} floor under the mouth (moved or cut again after the joint?)"
            elif any(e.intersection(filled).area > 1e-6 for e in ends):
                why = "its approach pockets past the open ends would cut the part (the edges there are not square)"
            else:
                out["sockets"][g["face"]].append(g)
                protect = floor if floor is not None else box(x0 + MARGIN, y0 + MARGIN, x1 + MARGIN, y1 + MARGIN)
                out["protect"][g["face"]] = out["protect"][g["face"]].union(protect.buffer(0.005, join_style=2))
                if floor is not None:
                    x0, y0, x1, y1 = (v - MARGIN for v in floor.bounds)
                z1 = 0.0 if g["face"] == "top" else -T + g["depth"]
                bounds = ((x0 - 0.02) * MM, (y0 - 0.02) * MM, (z1 - g["depth"] - 0.02) * MM, (x1 + 0.02) * MM, (y1 + 0.02) * MM,
                          (z1 + 0.02) * MM)
                if floor is not None:
                    from shapely.affinity import translate
                    out["boxes"].append(dict(bounds=bounds, region=translate(floor, -MARGIN, -MARGIN),
                                             exclusive=bool(g.get("body_history_exclusive"))))
                else:
                    out["boxes"].append(bounds)
        elif why is None:
            fx0, fy0, fx1, fy1 = g["footprint"]
            fp = box(fx0 + MARGIN, fy0 + MARGIN, fx1 + MARGIN, fy1 + MARGIN)
            contact = fp
            if g.get("variant") and g.get("stopped"):
                cut = g["start"]
                contact = fp.intersection(box(fx0 + MARGIN, fy0 + MARGIN, fx1 + MARGIN, fy1 + MARGIN - cut) if g["front_high"] else
                                          box(fx0 + MARGIN, fy0 + MARGIN + cut, fx1 + MARGIN, fy1 + MARGIN))
            for face in ("top", "bottom"):
                cv = _region(a[face]["curved"], MARGIN, MARGIN) if a[face]["curved"] else Polygon()
                bad_cheek = (not contact.difference(cv.buffer(TESS_IN + 0.00001)).is_empty if g.get("variant") else
                             cv.intersection(fp).area < 0.99 * fp.area)
                if why is None and bad_cheek:
                    why = f"the body's {face} does not show the tail's cheek over its {g['depth']:.4f} (moved or cut again after the joint?)"
            if why is None and any(t["view"] == g["view"] for t in out["tails"]):
                why = f"a second tail on the same end ({SIDE_NAME[g['view']]})"
            if why is None:
                out["tails"].append(g)
                for face in ("top", "bottom"):
                    out["protect"][face] = out["protect"][face].union(fp.buffer(0.005, join_style=2))
        if why is not None:
            blocked.append(dict(part=part, op=f"{part} {j.get('name', 'sliding dovetail')}",
                                why=f"not cut as a sliding dovetail: {why} - the body route's own ops cut what a straight bit reaches, the rest "
                                    f"is hand work"))
    return out


def _strip(g, width):
    """Socket section in blank inches; legacy bounds, new variants' actual rounded/tapered region.

    Circular tessellation has a bounded 0.00001 in sagitta here, solely for body-region protection. The written-NC audit uses
    analytic cutter sweeps rather than this polygon.
    """
    if g.get("variant"):
        from shapely.geometry import Polygon, LineString, box
        from shapely.affinity import affine_transform
        p0, p1 = np.asarray(g["line"], float)
        u = (p1 - p0) / np.linalg.norm(p1 - p0)
        w = np.array([-u[1], u[0]])
        start, run, taper = g["start"], g["run_length"], g["taper"]
        m = taper / (2 * (run - start))
        q = math.hypot(1, m)
        rho0 = 0.25 - g["depth"] * math.tan(math.radians(14))
        rho = rho0 + (width - g["neck"]) / (2 * q)
        c0 = (g["neck"] - taper) / 2 - rho0 * q
        c1 = c0 + m * (run - start)
        vertices = [(start, -c0), (run, -c1), (run, c1), (start, c0)]
        centre = Polygon(vertices) if c0 + c1 > 1e-12 else LineString([(start, 0), (run, 0)])
        resolution = max(8, math.ceil(math.pi / (4 * math.acos(1 - 0.00001 / rho))))
        band = centre.buffer(rho, quad_segs=resolution).intersection(box(-1e6 if g["stopped"] else 0, -1e6, run, 1e6))
        return affine_transform(band, [u[0], w[0], u[1], w[1], p0[0] + MARGIN, p0[1] + MARGIN])
    (xa, ya), (xb, yb) = g["line"]
    if abs(ya - yb) < 1e-9:
        return min(xa, xb) + MARGIN, ya - width / 2 + MARGIN, max(xa, xb) + MARGIN, ya + width / 2 + MARGIN
    return xa - width / 2 + MARGIN, min(ya, yb) + MARGIN, xa + width / 2 + MARGIN, max(ya, yb) + MARGIN


def _approach(g, wa, length):
    """The socket's open approach pockets (blank inches); stopped variants have only the back."""
    from shapely.geometry import box
    if g.get("variant") and g.get("stopped"):
        from shapely.geometry import Polygon
        p0, p1 = np.asarray(g["line"], float)
        u = (p1 - p0) / np.linalg.norm(p1 - p0)
        w = np.array([-u[1], u[0]])
        return [Polygon([p1 + s * u + a * w + MARGIN for s, a in [(0, -wa), (length, -wa), (length, wa), (0, wa)]])]
    (xa, ya), (xb, yb) = g["line"]
    if abs(ya - yb) < 1e-9:
        y, x0, x1 = ya + MARGIN, min(xa, xb) + MARGIN, max(xa, xb) + MARGIN
        return [box(x0 - length, y - wa, x0, y + wa), box(x1, y - wa, x1 + length, y + wa)]
    x, y0, y1 = xa + MARGIN, min(ya, yb) + MARGIN, max(ya, yb) + MARGIN
    return [box(x - wa, y0 - length, x + wa, y0), box(x - wa, y1, x + wa, y1 + length)]


def _inside(lo, bx):
    if isinstance(bx, dict):
        from shapely.geometry import box
        if not _inside(lo, bx["bounds"]):
            return False
        projected = box(lo["min"][0] / MM, lo["min"][1] / MM, lo["max"][0] / MM, lo["max"][1] / MM)
        region = bx["region"].buffer(TESS_IN + 0.00001)
        if bx.get("exclusive"):
            # A native connected gap component reports its bounding box, including empty rounded-corner space and half-grid
            # overshoot. Only a certificate that the body has exactly the stock box and recognized joint history permits
            # attribution by intersection. This is leftover metadata attribution; cutter acceptance remains the exact NC sweep.
            return region.intersects(projected)
        return region.covers(projected)
    return all(bx[i] <= lo["min"][i] + 1e-6 and lo["max"][i] <= bx[i + 3] + 1e-6 for i in range(3))


def _tail_spec(design, part, t, mat, title, spec=None):
    """the tail END UP on the folding leaf - its own END job, or added to the end's pockets job: the centre line across the end at
    the tail's centre, the board's faces at y 0 and T (the _side_spec frame: across the width, through the thickness, bottom face at
    the front)"""
    W, T, d = t["width"], t["thickness"], t["depth"]
    name = SIDE_NAME[t["view"]]
    yc = round(t["centre_z"] + T, 6)
    if spec is None:
        spec = dict(kind="end", doc=_safe(f"{design} {title} {name.title()}"), part=part, view=t["view"], material=mat, objects=[], ops=[],
                    front="BOTTOM", side_name=name, blank=[round(W, 4), round(T, 4), round(d + 0.25, 4)], note="")
    line = [[0.0, yc], [round(W, 6), yc]]
    machine_front_high = bool(t.get("front_high")) != (t["view"] == "-x")
    if t.get("variant") and machine_front_high:
        line.reverse()
    spec["objects"].append(dict(id="tail", vectors=[dict(closed=False, pts=line)]))
    spec["ops"].append(dict(type="sliding_dovetail", objects=["tail"], label="Dovetail Tail", half="tail", depth=t["depth"], neck=t["neck"],
                            board=[0.0, round(T, 6)], **_joint_params(t)))
    spec["blank"][2] = round(max(spec["blank"][2], d + 0.25), 4)
    spec["note"] = (f"{part} END UP on the folding leaf ({name}): its BOTTOM face toward the front; the sliding dovetail's tail, "
                    f"{t['neck']:.4f} at the shoulder, {t['wide']:.4f} at the end, {d:.4f} long, from the end grain" +
                    (f"; {spec['note']}" if spec.get("note") else ""))
    if t.get("variant"):
        spec["machine_orientation"] = dict(fixture="vertical", x="board width", y="board thickness", datum="front-left")
        spec["note"] += (f"; chosen part front is the {'high' if t['front_high'] else 'low'} width end, "
                         f"mapped to the machine's {'high' if machine_front_high else 'low'} X end; "
                         "vertical fixture: width across machine X, thickness along Y, board length upright; square front relief stops at "
                         f"{t['start']:.4f} in from the chosen front")
    return spec


def _joint_params(g):
    """Geometry is immutable recipe input, rather than an editable machining preference."""
    if not g.get("variant"):
        return {}
    result = {k: g[k] for k in ("variant", "stopped", "tapered", "start", "stop", "taper", "run_length", "fit", "front_high")}
    if g.get("insertion_check"):
        result["insertion_check"] = g["insertion_check"]
    return result


def _tail_cutbacks(tails):
    """Only the square stopped-tail front relief, finished by T2 END UP, in flat-blank inches."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    regions = []
    for t in tails:
        if not (t.get("variant") and t.get("stopped")):
            continue
        x0, y0, x1, y1 = t["footprint"]
        if t["front_high"]:
            y0 = y1 - t["start"]
        else:
            y1 = y0 + t["start"]
        regions.append(box(x0 + MARGIN, y0 + MARGIN, x1 + MARGIN, y1 + MARGIN))
    return unary_union(regions)


def _orient_variant_flat(spec):
    """A new-variant flat blank has its narrow dimension on physical X, and its long dimension on Y."""
    bw, bh, bt = spec["blank"]
    if bw > bh:
        for ob in spec["objects"]:
            for v in ob["vectors"]:
                v["pts"] = [[round(bh - y, 6), round(x, 6)] for x, y in v["pts"]]
        for op in spec["ops"]:
            if op["type"] == "relief":
                # Rows run from low Y upward. A CCW turn maps old X to new Y and reverses old Y into new X.
                z = np.load(op["file"], allow_pickle=False)
                rotated = np.rot90(z, -1)
                path = os.path.splitext(op["file"])[0] + "-narrow-x.npy"
                np.save(path, rotated)
                from ..vector import relief_cam as RC
                _, _, _, res = RC.load(op["file"], op["x"], op["y"], op.get("depth"))
                original_meta = os.path.splitext(op["file"])[0] + ".json"
                if os.path.exists(original_meta):
                    shutil.copyfile(original_meta, os.path.splitext(path)[0] + ".json")
                op.update(file=path, x=round(bh - op["y"] - (z.shape[0] - 1) * res, 6), y=op["x"])
            if "angle" in op:
                op["angle"] = (op["angle"] + 90) % 180
        spec["blank"] = [bh, bw, bt]
    spec["machine_orientation"] = dict(x="narrow stock dimension", y="long stock dimension", datum="front-left", quarter_turn=bw > bh)
    spec["note"] = spec["note"].replace(", its length along X", "")
    spec["note"] += "; narrow stock dimension across machine X, long dimension along Y; front-left datum; chosen joint front follows its transformed line"


def _levels(floors):
    """the floors of one side merged by depth (faces a tessellation puts a hair apart are one level): [(depth mm, region in)].
    Pieces of one level that the rings leave a hair apart (under the 0.0004 in tessellation: 10-23 #142, the arched panel's 0.25 floor came
    in 5 pieces 0.00005-0.0001 apart) are one region - pocketed apart, each piece's narrow end stayed uncut"""
    from shapely.ops import unary_union
    hair = 0.5 * TESS_IN
    out = []
    for f in sorted(floors, key=lambda f: f["depth_mm"]):
        g = _region(f["rings"], MARGIN, MARGIN).buffer(hair, join_style=2).buffer(-hair, join_style=2)
        if out and abs(f["depth_mm"] - out[-1][0]) <= 2e-3:
            out[-1] = (out[-1][0], unary_union([out[-1][1], g]).buffer(hair, join_style=2).buffer(-hair, join_style=2))
        else:
            out.append((f["depth_mm"], g))
    return out


def _frac(d):
    """1.469 -> '1.469' (decimal inches: a program name turns a fraction's slash into a space)"""
    return f"{d:.3f}"


def _pocket_bits(reg, d, within=None):
    """(bit, rest bit or None, wood left in the corners): the biggest bit that enters the region and reaches the depth, then the
    biggest smaller one that also reaches and leaves the corners noticeably cleaner (rest machining)"""
    from ..vector import bits as B
    tool = rest = None
    left = None
    for n in POCKET_BITS:
        ok, lft = _fits(reg, B.bit(n)["dia"], within)
        if ok and B.reach(n) >= d - 1e-9:
            tool, left = n, lft
            break
    if tool is None or left <= CORNER_MIN_IN2:
        return tool, None, left
    for n in POCKET_BITS:
        if B.bit(n)["dia"] >= B.bit(tool)["dia"] or B.reach(n) < d - 1e-9:
            continue
        ok, lft = _fits(reg, B.bit(n)["dia"], within)
        if ok and lft < left - CORNER_MIN_IN2:
            rest, left = n, lft
            break
    return tool, rest, left


def _narrowest(reg):
    lo, hi = 0.0, 4.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if reg.buffer(-mid).is_empty:
            hi = mid
        else:
            lo = mid
    return 2 * lo


def _grid_box(dm, x0, y0):
    from shapely.geometry import box
    sp = dm["spacing_mm"] / MM
    return box(x0, y0, x0 + (dm["nx"] - 1) * sp, y0 + (dm["ny"] - 1) * sp)


def _relief_map(f32, dm, part, face, curved=None, deep_in=None):
    """the analysis' depth map (mm below the side's extreme, NaN off the part) -> the relief op's heightmap: inches, <= 0, ABSOLUTE
    (0 = the blank top). Off the part the surface carries on level from its nearest edge, so a ball can finish a curve that runs out
    to the outline (a fillet) without cutting the waste below it."""
    from scipy import ndimage
    z = np.fromfile(f32, dtype="<f4").astype(np.float64).reshape(dm["ny"], dm["nx"])
    nan = ~np.isfinite(z)
    if nan.all():
        raise ValueError(f"{part} {face}: the depth map has no part on it")
    if nan.any():
        idx = ndimage.distance_transform_edt(nan, return_distances=False, return_indices=True)
        z = z[tuple(idx)]
    Z = -z / MM
    x0 = MARGIN + dm["origin_mm"][0] / MM
    y0 = MARGIN + dm["origin_mm"][1] / MM
    deep = float(-Z.min())
    if deep_in is not None:                      # the 3D passes go only as deep as the curved faces (exact, from the analysis)
        deep = min(deep, float(deep_in))
        Z = np.maximum(Z, -deep)
    elif curved is not None:                     # (an older analysis: the deepest map point inside the region)
        deep = _deepest_in(Z, curved, x0, y0, dm["spacing_mm"] / MM)
        Z = np.maximum(Z, -deep)
    out = os.path.splitext(f32)[0] + "_relief.npy"
    np.save(out, Z)
    with open(os.path.splitext(out)[0] + ".json", "w") as f:
        json.dump(dict(res=dm["spacing_mm"] / MM, res_in=dm["spacing_mm"] / MM, absolute=True, source="cozy.mfg.native_body depth map",
                       part=part, face=face), f)
    return out, Z, x0, y0, deep


def _deepest_in(Z, region, x0, y0, res):
    """the deepest point of the map the relief op will cut (inside its boundary): what its bits must reach"""
    from shapely import contains_xy
    ny, nx = Z.shape
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    m = contains_xy(region, X, Y)
    return float(-Z[m].min()) if m.any() else 0.0


# ------------------------------------------------------------------------------------------------ the design's jobs
def _source(cozy, doc):
    from ..model import partlib
    r = cozy.store.recipe(doc)
    comp = next((c for c in r.get("components", {}).values() if c.get("type") == "solidcraft"), None)
    if comp is None:
        return None, None
    ptype = partlib.resolve(comp, cozy.store.dir(doc))
    return ptype[3:], partlib.get(ptype)


def is_body_design(cozy, doc):
    """a SolidCraft design with parts that went the body route (the door and the named-route designs keep their own CAM: the
    door's helper, the add-ins' flat layout and leaf jobs)"""
    try:
        export, pt = _source(cozy, doc)
    except Exception:
        return False
    return (export is not None and pt.data["meta"].get("part_type") != "frame_panel_door"
            and any(r.get("route") == "body" for r in pt.data.get("routes", {}).values()))


def index(cozy, doc):
    p = cozy.store.p(doc, *INDEX)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


PLAIN_KEYS = ("cutlist", "stock", "grain", "setup", "structural", "note", "source")   # sc/importer.py's non-feature keys
EMPTY_KEYS = ("cuts", "adds")                   # feature lists: plain only when present and empty


def plain_part(defn):
    """L19 (Rowan 10-29, ruling a): a part with no cut features of its own (the box Bottom) - its job is just the profile cut-out,
    made the way a body part's is; a named part WITH its own cuts keeps its own CAM. Fails CLOSED (Rowan S2): every key must be a
    known non-feature key, or cuts/adds left empty - holes, relief, tongue or any unknown future key means not plain"""
    return all(k in PLAIN_KEYS or (k in EMPTY_KEYS and not v) for k, v in defn.items())


def made_parts(cozy, doc):
    """the parts Send made jobs for (the index's parts with jobs, and every indexed job still carrying body_from) - Flat Layout skips them"""
    idx = index(cozy, doc) or {}
    out = {p for p, v in idx.get("parts", {}).items() if v.get("jobs")}
    for j in idx.get("jobs", []):
        if j.get("part") and cozy.store.exists(j["doc"]) and cozy.store.recipe(j["doc"]).get("body_from"):
            out.add(j["part"])
    return out


@_RD.run                                                     # DATE-1: one job date for the whole run
def sync(cozy, doc, log=print):
    """make or refresh the jobs of every part of the design from its current SolidCraft source (Send does this). A job whose part
    did not change is kept as it is (its lights too); a changed one is rebuilt, Joe's choices on ops that are still there kept.
    T3c: every Send records its own outcome (cam/body_jobs_last_send.json) - the CAM tree reads that, never an older Send's."""
    try:
        idx = _sync(cozy, doc, log)
    except Exception as e:
        _last_send(cozy, doc, False, str(e) or type(e).__name__, getattr(e, "cozy_shop_default", False))
        raise
    _last_send(cozy, doc, True)
    return idx


def _sync(cozy, doc, log):
    from ..sc import body_route
    export, pt = _source(cozy, doc)
    if export is None:
        raise ValueError(f"{doc} is not a SolidCraft design")
    data = pt.data
    door = data["meta"].get("part_type") == "frame_panel_door"
    if door:                                        # 10-23 #142: a door's exact-body parts get body jobs, made ready by mixed_door
        from . import mixed_door
        if not mixed_door.body_parts(data):
            return dict(jobs=[], note="the frame-and-panel door has its own CAM (cam_tree)")
    an = body_route.load_analysis(export)
    if an is None:
        _, an = body_route.evaluate(export)
    art = body_route.art_dir(export)
    from ..vector import sliding_dovetail as SD
    with open(export, encoding="utf-8") as f:
        joints = SD.from_export(json.load(f))
    date = _RD.job_date()                                   # (DATE-1: the Send's date)
    species = data.get("species", "pine")
    jobs, hand, blocked, parts, notes = [], [], [], {}, []
    used_titles = set()
    try:                                                    # T3 (refuses a value it does not know before anything is made)
        leave_wood = tabs_leave_wood(getattr(cozy, "shop", None))
    except Exception as e:                                  # T3b/T3c: the CAM tree says the shop default is why, not "Send the design"
        e.cozy_shop_default = True
        raise
    for o in data["occurrences"]:
        route = data.get("routes", {}).get(o["name"], {}).get("route")
        if route != "body" and not (route == "named" and not door and plain_part(data["definitions"].get(o["component"], {}))):
            continue                                # a named-route part with its own cuts keeps its own CAM (flat layout, leaf jobs)
        a = an["parts"].get(o["name"])
        if a is None:
            blocked.append(dict(part=o["name"], op="all of it", why=f"no body analysis ({an.get('errors', {}).get(o['name'], 'not run')})"))
            continue
        defn = data["definitions"].get(o["component"], {})
        title = part_title(o["name"], defn, o, data["meta"].get("components", {}).get(o["name"]))
        dw, tw = plain(doc).split(), title.split()
        if len(tw) > 1 and dw and tw[0].lower() == dw[-1].lower():
            title = " ".join(tw[1:])                # "Door" + "Door Panel": the job is "Door Panel", never "Door Door Panel"
        while title in used_titles:
            title = plain(f"{title} {len(used_titles)}")
        used_titles.add(title)
        extra = {}
        if door:                                    # a mixed door's part: tenon ends left to the leaf, the carving in its seat
            a, extra = mixed_door.prepare(cozy, doc, export, data, o["name"], a, art)
            notes += extra.get("notes", [])
        specs, h, bl = part_specs(plain(doc), o["name"], a, art, species, title, joints.get(a.get("body") or o["name"], []),
                                  cut_elsewhere=extra.get("cut_elsewhere"), notes=notes, **({"leave_wood": True} if leave_wood else {}))
        hand += h
        blocked += bl
        parts[o["name"]] = dict(route=data.get("routes", {}).get(o["name"], {}).get("route", "named"), jobs=[s["doc"] for s in specs])
        for s in specs:
            key = _key(an["export_sha256"], s)
            try:
                state, refused = _materialize(cozy, s, key, date, log)
            except ValueError as e:                 # one part too big for the bed is that part's block, not every part's (review L18)
                if not bed_refused(e):
                    raise
                blocked.append(dict(part=o["name"], op=f"{s['doc']}: all of it", why=f"{e} - plan it with tile_plan, then cut it in tiles"))
                continue
            blocked += [dict(part=o["name"], op=f"{s['doc']}: {lbl}", why=why) for lbl, why in refused]
            if state != "empty":
                jobs.append(dict(doc=s["doc"], kind=s["kind"], part=o["name"], view=s.get("view"), state=state))
    jobs.sort(key=lambda j: (KIND_ORDER[j["kind"]], j["doc"]))
    idx = dict(design=doc, export_sha256=an["export_sha256"], jobs=jobs, parts=parts, hand=hand, blocked=blocked,
               tool_bodies=data.get("tool_bodies", []), notes=notes, made=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    SF.save_json(cozy.store.p(doc, *INDEX), idx)               # (T3d: the one safe save)
    log(f"{doc}: {len(jobs)} body jobs ({sum(1 for j in jobs if j['state'] != 'kept')} made / rebuilt), {len(hand)} hand work, {len(blocked)} blocked")
    return idx


def _key(sha, spec):
    import hashlib
    return hashlib.sha256(json.dumps([sha, spec], sort_keys=True, default=str).encode()).hexdigest()[:16]


def bed_refused(e):
    """the vector job's bed refusal (vector/job.py new_recipe): the one _materialize error that blocks a single part"""
    return "does not fit the 47.5 x 47.5 bed" in str(e)


def _materialize(cozy, s, key, date, log):
    """the job in the store: kept when it is already this spec, else (re)made through the vector-job commands"""
    from ..vector import job as J
    jd = s["doc"]
    over = {}
    if cozy.store.exists(jd) and not cozy.store.recipe(jd).get("body_from"):
        jd = s["doc"] = f"{jd} Body"                # a job of the same name that is not ours (an add-in's): never overwritten
    if cozy.store.exists(jd):
        r = cozy.store.recipe(jd)
        if r.get("body_from", {}).get("key") == key:
            return "kept", r.get("body_from", {}).get("refused", [])
        if not r.get("body_from"):
            raise ValueError(f"{jd} exists and is not a body job - rename it, it would be overwritten")
        over = r.get("cam", {}).get("overrides", {})
        state = "rebuilt"
    else:
        state = "made"
    bw, bh, bt = s["blank"]
    if s["kind"] == "end":
        r = J.new_recipe(jd, bw, bh, bt, s["material"], 1.0, 1.0)
        r["vertical"] = dict(runs="1 run", face=f"its {s['front']} face toward the front", note=s["note"])
    else:
        r = J.new_recipe(jd, bw, bh, bt, s["material"], OFF, OFF)
        if s["kind"] == "edge":
            r["on_edge"] = dict(edge=s["side_name"], face=s["front"], note=s["note"])
    r["cam"]["date"] = date
    r["cam"]["overrides"] = over
    if s.get("machine_orientation"):
        r["machine_orientation"] = s["machine_orientation"]
    r["body_from"] = dict(key=key, part=s["part"], kind=s["kind"], view=s.get("view"), note=s["note"])
    if state == "rebuilt":                          # locked only once the new recipe exists (review L18): a refused blank leaves no lock
        cozy.store.lock(jd, cozy.caller, "body job rebuilt")
    cozy.store.lock(jd, cozy.caller, "body job")
    cozy.store.save_recipe(jd, r)
    for ob in s["objects"]:
        cozy.vector_add_shape(jd, "vectors", id=ob["id"], vectors=ob["vectors"])
    refused, n = [], 0
    for op in s["ops"]:
        kw = {k: v for k, v in op.items() if k not in ("type", "objects", "label")}
        try:
            cozy.vector_add_op(jd, op["type"], op["objects"], label=op["label"], **kw)
            n += 1
        except ValueError as e:                     # the vector helper refuses what no shop bit can do (reach, fit): BLOCKED, said why
            refused.append((op["label"], str(e)))
    r = cozy.store.recipe(jd)
    r["body_from"] = dict(key=key, part=s["part"], kind=s["kind"], view=s.get("view"), note=s["note"], refused=refused)
    cozy.store.save_recipe(jd, r)
    log(f"  {jd}: {state} ({n} ops" + (f", {len(refused)} refused" if refused else "") + ")")
    return (state if n else "empty"), refused


# ------------------------------------------------------------------------------------------------ the COZY tab: one tree
SEP = " :: "


def tree(cozy, doc):
    """every body job's setups as the COZY tab's setups (flat blanks, then edge work, then the leaf), with their programs as ops"""
    from ..vector import workspace as VW
    idx = index(cozy, doc)
    last = last_send(cozy, doc)
    if last and not last.get("ok"):                         # T3c: the LAST Send made no jobs - its own reason, never an older one's
        why = last.get("why") or "no reason recorded"
        if last.get("shop_default"):
            raise RuntimeError(f"{doc}: the last Send made no body jobs because the SHOP'S CAM DEFAULT refused it: {why}. Fix the shop's "
                               "CAM defaults, then Send the design again")
        raise RuntimeError(f"{doc}: the last Send made no body jobs: {why}. The jobs of an earlier Send are not shown - fix that, then "
                           "Send the design again")
    if idx is None:
        raise RuntimeError(f"{doc}: no body jobs yet - Send the design (COZY > Send) to make them")
    out = []
    for j in idx["jobs"]:
        t = VW.tree(cozy, j["doc"])
        for s in t["setups"]:
            ops = [dict(id=j["doc"] + SEP + q["id"], kind=q["kind"], label=q["label"], file=q["file"], tool=q["tool"], bit=q.get("bit"),
                        why=q["why"], light=q["light"], status=q["status"], masso_min=q.get("masso_min"), generated=q.get("generated"),
                        feeds={k: q["settings"].get(k) for k in ("feed", "plunge", "depth_per_pass") if k in q["settings"]}) for q in s["programs"]]
            out.append(dict(id=j["doc"] + SEP + s["id"], type={"flat": "flat", "edge": "flat", "end": "leaf"}[j["kind"]], label=f"{j['part']} - {s['label']}",
                            parts=[j["part"]], zero=s.get("zero"), setup=s.get("setup"), light=s["light"], ops=ops, job=j["doc"]))
    return dict(doc=doc, date=_RD.job_date(), setups=out, all_green=bool(out) and all(s["light"] == "green" for s in out),
                body=True, hand_work=idx["hand"], blocked=idx["blocked"], tool_bodies=idx.get("tool_bodies", []), parts=idx["parts"])


@_RD.run                                                     # DATE-1: one job date for the whole run
def generate(cozy, doc, setup_id, log=print):
    """one setup: its programs in order through the vector workspace (one piece at a time inside the job)"""
    from ..vector import workspace as VW
    jd, _, sid = setup_id.partition(SEP)
    t = VW.tree(cozy, jd)
    s = next((x for x in t["setups"] if x["id"] == sid), None)
    if s is None:
        raise KeyError(f"no setup {setup_id}")
    res = {}
    for q in s["programs"]:
        if q["light"] == "green":
            res[jd + SEP + q["id"]] = dict(pass_=True, fails=[], skipped="already green")
            continue
        r = VW.generate(cozy, jd, q["id"], log)
        res[jd + SEP + q["id"]] = dict(pass_=r["pass_"], fails=r["fails"])
        if not r["pass_"]:
            break
    return dict(setup=setup_id, ops=res)


@_RD.run                                                     # DATE-1: one job date for the whole run
def generate_all(cozy, doc, log=print):
    out = []
    for s in tree(cozy, doc)["setups"]:
        if s["light"] == "green":
            out.append(dict(setup=s["id"], skipped="already green"))
            continue
        r = generate(cozy, doc, s["id"], log)
        out.append(r)
        if not all(v["pass_"] for v in r["ops"].values()):
            break
    return out


@_RD.run                                                     # DATE-1: one job date for the whole run
def publish(cozy, doc, dest_nc):
    """every job green -> each job's programs into dest_nc/<part job>/ through the vector publish (hash-checked), and beside the job
    folders ONE READ FIRST.md, ONE CUT LIST.md, ONE PUBLISHED.json and a HAND WORK.md listing what no program cuts.
    Three steps (11-11, Esme's rulings): every job is STAGED in its own store folder (its programs, sheets and picture); then
    EVERYTHING is CHECKED against dest_nc with nothing written - a refusal leaves the folder as it was; then it is all written.
    One body job is published exactly as its vector publish always did (its own sheets, its own PUBLISHED.json)."""
    from .. import publish as pub
    from ..vector import workspace as VW
    t = tree(cozy, doc)
    if not t["all_green"]:
        bad = [f"{s['id']} ({s['light']})" for s in t["setups"] if s["light"] != "green"]
        raise RuntimeError(f"not every setup is green: {bad[:8]} - nothing published")
    idx = index(cozy, doc)
    many = len(idx["jobs"]) > 1
    staged, sheets = [], []

    def hold(summary, dest, extra, caller):         # the vector publish's last step, held: nothing is written yet
        staged.append(dict(summary=summary, dest=dest, extra=list(extra), caller=caller, man={}))
        return staged[-1]["man"]

    # 1 STAGED: every job, in the tree's order. Several jobs: each one's READ FIRST.md and CUT LIST.md are held back (_hold_sheets)
    for j in idx["jobs"]:
        VW.publish(cozy, j["doc"], os.path.join(dest_nc, j["doc"]), readfirst=_hold_sheets(sheets) if many else None, deliver=hold)
        staged[-1]["job"] = j["doc"]
    stage = cozy.store.p(doc, "cam", "body_publish")
    os.makedirs(stage, exist_ok=True)
    beside = []                                      # staged files that go beside the job folders, under their own names
    if many:
        beside += [p for p in (_one_sheet(doc, stage, "READ FIRST.md", "READ FIRST", sheets),
                               _one_sheet(doc, stage, "CUT LIST.md", "Cut List", sheets)) if p]
    beside.append(write_hand_work(stage, doc, idx))
    expect = None                                    # the PUBLISHED.json this publish leaves beside the job folders
    if many:
        # `extra` at the top: the sheets written ONCE for all the jobs (no one job's); each job's entry lists its own files only
        expect = dict(published="", by=cozy.caller, doc=doc, checks=pub.CHECKS, extra=[os.path.basename(p) for p in beside],
                      jobs={s["job"]: pub.manifest_of(s["summary"], s["dest"], s["extra"], s["caller"]) for s in staged})
    elif staged:
        expect = pub.manifest_of(staged[0]["summary"], staged[0]["dest"], staged[0]["extra"], staged[0]["caller"])
    # 2 CHECKED, nothing written: each job's programs and files, a name two jobs would both write, the sheets, the manifest
    names = {os.path.basename(p): p for p in beside}
    for s in staged:
        pub.check(s["summary"], s["dest"], s["extra"])
        for e in s["extra"]:
            n = os.path.basename(e)
            if n in names and pub.sha256(names[n]) != pub.sha256(e):
                raise FileExistsError(f"{n}: two jobs of this publish would write it with DIFFERENT content - nothing published (refused)")
            names.setdefault(n, e)
    for p in beside:
        _refuse_different(p, os.path.join(dest_nc, os.path.basename(p)))
    man_p = os.path.join(dest_nc, "PUBLISHED.json")
    if expect is not None and os.path.exists(man_p):
        try:
            with open(man_p, encoding="utf-8") as f:
                there = json.load(f)
        except (OSError, ValueError):
            there = None
        if _but_the_stamp(there) != _but_the_stamp(expect):
            raise FileExistsError(f"{man_p} exists with DIFFERENT content - not overwritten (move it to a superseded folder first)")
    # 3 WRITTEN
    for s in staged:
        real = pub.publish(s["summary"], s["dest"], s["extra"], s["caller"], manifest=not many)
        if _but_the_stamp(real) != _but_the_stamp(expect["jobs"][s["job"]] if many else expect):
            raise IOError(f"{s['job']}: what was published is not what was checked")
        s["real"] = real
        s["man"].update(real)
    os.makedirs(dest_nc, exist_ok=True)
    for p in beside:
        to = os.path.join(dest_nc, os.path.basename(p))
        shutil.copy2(p, to)
        if pub.sha256(to) != pub.sha256(p):
            raise IOError(f"{os.path.basename(p)}: copy hash mismatch")
    if many:                                         # ONE manifest: an entry per job, keyed by its tree name (= its folder), in tree order
        expect["published"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        expect["jobs"] = {s["job"]: s["real"] for s in staged}
        with open(man_p, "w") as f:
            json.dump(expect, f, indent=1)
    have = lambda n: os.path.join(dest_nc, n) if os.path.exists(os.path.join(dest_nc, n)) else None
    return dict(jobs=[s["man"] for s in staged], hand_work=os.path.join(dest_nc, "HAND WORK.md"), read_first=have("READ FIRST.md"),
                cut_list=have("CUT LIST.md"), published=have("PUBLISHED.json"))


def _but_the_stamp(man):
    """a manifest without its publish stamp (when, by whom) - of the whole and of each job's entry: what must be the same for a
    PUBLISHED.json already there to be this publish's own"""
    if not isinstance(man, dict):
        return man
    out = {k: v for k, v in man.items() if k not in ("published", "by")}
    if isinstance(out.get("jobs"), dict):
        out["jobs"] = [(k, _but_the_stamp(v)) for k, v in out["jobs"].items()]     # a list: the order of the jobs counts
    return out


def _refuse_different(src, to):
    """the publish guard's rule and words for a file beside the job folders: never over different content"""
    from .. import publish as pub
    if os.path.exists(to) and pub.sha256(to) != pub.sha256(src):
        raise FileExistsError(f"{to} exists with DIFFERENT content - not overwritten (move it to a superseded folder first)")


SHEETS = ("READ FIRST.md", "CUT LIST.md")      # every job's vector publish writes these two names: ONE of each per body publish


def _hold_sheets(sheets):
    """the READ FIRST writer a body job's vector publish is given: the job's own writer (vector.workspace.publish's choice: the
    tilted leaf's for a tilted job) writes its sheets and pictures as always; the pictures (named for the job) go on to the publish,
    READ FIRST.md and CUT LIST.md are held back - every job's would land on the same two files (11-11, Esme's ruling: before the
    publish guard the last job's silently replaced the others', with it the second job was refused) - and listed in `sheets`"""
    def write(cozy, doc, tree, state, out):
        from ..vector import readfirst as RF
        writer = RF.write
        if cozy.store.recipe(doc).get("tilted"):
            from ..vector import tilted_leaf as TL
            writer = TL.readfirst
        extra = writer(cozy, doc, tree, state, out)
        sheets.append((doc, {os.path.basename(e): e for e in extra if os.path.basename(e) in SHEETS}))
        return [e for e in extra if os.path.basename(e) not in SHEETS]
    return write


def _one_sheet(doc, stage, name, title, sheets):
    """ONE `name` for a body publish of several jobs, staged in `stage`: a list of the jobs, then every job's sheet whole, in the
    tree's order, not a character changed. -> the staged file (None when no job wrote that sheet)"""
    from ..units import IDC_CHECKLIST_LINE
    have = [(job, files[name]) for job, files in sheets if name in files]
    if not have:
        return None
    head = [IDC_CHECKLIST_LINE, ""] if name == "CUT LIST.md" else []
    parts = head + [f"# {doc} - {title} ({len(have)} body jobs, one section each)", "", "The jobs, in the order of the CAM tree:", ""]
    parts += [f"{k}. {job} - its programs are in the folder \"{job}\"" for k, (job, _) in enumerate(have, 1)]
    text = "\n".join(parts) + "\n"
    for job, path in have:                          # each job's sheet exactly as written
        with open(path, encoding="utf-8") as f:
            text += "\n---\n\n" + f.read()
    src = os.path.join(stage, name)
    with open(src, "w", encoding="utf-8") as f:
        f.write(text)
    return src


def write_hand_work(dest_nc, doc, idx):
    """HAND WORK.md: every cut no program makes, with its size"""
    os.makedirs(dest_nc, exist_ok=True)
    p = os.path.join(dest_nc, "HAND WORK.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write(f"# {doc} - hand work and blocked cuts\n\n")
        f.write("## Hand work (no program cuts these)\n\n" + ("".join(f"- {h}\n" for h in idx["hand"]) or "- none\n"))
        f.write("\n## Blocked (no shop bit can cut these yet)\n\n" + ("".join(f"- {b['op']}: {b['why']}\n" for b in idx["blocked"]) or "- none\n"))
        if idx.get("tool_bodies"):
            f.write("\n## Not cut (tool bodies with no shop data: loose tenons / hardware)\n\n" + "".join(f"- {n}\n" for n in idx["tool_bodies"]))
        if idx.get("notes"):
            f.write("\n## Notes\n\n" + "".join(f"- {n}\n" for n in idx["notes"]))
    return p
