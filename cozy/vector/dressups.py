"""DRESSUPS and toolpath EDITS on any vector op (checklist D, 10-20): FreeCAD's dressups, Fusion's MODIFY menu, VCarve / Carveco's
toolpath operations - as op attributes the planner and the builder apply, so every edited program is generated, audited and
CozyChecked again like any other (nothing is edited in a written file).

Before the toolpath (on the op's vectors, in plan):
  pattern     {kind: linear|grid|circular, nx, ny, dx, dy (grid / linear), n, angle (deg between copies), cx, cy (circular, blank
              coordinates)} - the op's geometry repeated (Fusion Pattern / Toolpath Pattern, FreeCAD Path Array)
  transform   {dx, dy, rotate (deg about cx, cy), mirror (left-right about cx), cx, cy} - the geometry moved (Carveco Transform)
  dogbones    true - round reliefs in the corners a round bit cannot reach (a pocket's / hole's corners; a part's inside corners)
After the toolpath (on the segments, in build):
  boundary    {objects: [ids], keep: inside|outside} - the passes clipped to a boundary (Fusion Trim, FreeCAD Boundary, Carveco
              Selected Vector Boundary); a clipped pass lifts and comes back down like any other
  z_offset    every move up (+) or down (-) by this much (FreeCAD Z Depth Offset); never below the through-cut floor
  delete_passes  [n, ...] passes (as cam_passes numbers them) taken out (Fusion Delete Passes) - the audit then says what is left
  entry       [x, y] (blank coordinates) - every closed pass starts at its point nearest to this (Fusion Move Entry Positions)
  lead_in / lead_out   arc radius (in) - a profile's passes start / end on a quarter arc in the waste, tangent to the cut
Setup level (recipe cam.heights): safe (the rapid height, default 0.75), clear (the short-hop height, 0.15), park [x, y] (where the
spindle goes at the end of each program, G54) - VCarve / Carveco Material Setup's heights and home position.
Merge (op `merge`: a name): the ops with the same name, same bit and same face become ONE program after their own programs are green
(VCarve / Carveco Merge Toolpaths): their checked passes in op order, audited (no cut outside their zones, nothing deeper than the
deepest) and CozyChecked as one file; the merged program is published instead of its parts."""
import math

from ..units import parse as _size
import re

import numpy as np

from . import bits as B
from . import geom as G

POST_KEYS = ("boundary", "z_offset", "delete_passes", "entry", "lead_in", "lead_out")
PRE_KEYS = ("pattern", "transform", "dogbones")
KEYS = PRE_KEYS + POST_KEYS + ("merge", "folder")
VECTOR_FREE = ("relief", "halftone", "turned", "rotary3d", "twist", "dovetail_bit", "photo_vcarve", "custom", "face") + \
    ("zlevel", "pocket3d", "adaptive3d", "parallel", "contour", "horizontal", "flat", "scallop", "pencil", "spiral", "radial",
     "morphed_spiral", "steep_shallow", "corner")


def check(op):
    """refuse a dressup that cannot apply to this op (called by the helper, so a bad one is refused when it is set)"""
    t = op["type"]
    for k in ("pattern", "transform"):
        if op.get(k) and t in VECTOR_FREE:
            raise ValueError(f"{op['id']}: a {t} op has no vectors to {k} - pattern / move its picture, model or curves instead")
    if op.get("pattern"):
        pt = op["pattern"]
        kind = pt.get("kind", "linear")
        if kind not in ("linear", "grid", "circular"):
            raise ValueError("pattern kind: linear, grid or circular")
        n = int(pt.get("n", 0)) if kind == "circular" else int(pt.get("nx", 1)) * int(pt.get("ny", 1))
        if not 2 <= n <= 400:
            raise ValueError(f"pattern: {n} copies - 2 .. 400")
    if op.get("dogbones") and t not in ("pocket", "profile", "clear", "dado", "adaptive"):
        raise ValueError(f"{op['id']}: dogbones go on a pocket, profile, clear, dado or adaptive op")
    if op.get("z_offset") is not None and not -1.0 <= _size(op["z_offset"]) <= 1.0:
        raise ValueError("z_offset: -1 .. 1 in")
    for k in ("lead_in", "lead_out"):
        if op.get(k) is not None:
            if t != "profile":
                raise ValueError(f"{k}: on a profile op")
            if not 0 <= _size(op[k]) <= 2.0:
                raise ValueError(f"{k}: 0 .. 2 in")
    if op.get("boundary"):
        bd = op["boundary"]
        if not bd.get("objects"):
            raise ValueError("boundary: the objects that bound it")
        if bd.get("keep", "inside") not in ("inside", "outside"):
            raise ValueError("boundary keep: inside or outside")
    if op.get("entry") is not None and len(op["entry"]) != 2:
        raise ValueError("entry: [x, y] on the blank")


# ------------------------------------------------------------------------------------------------ before the toolpath
def pattern_vectors(op, vecs, stock):
    """the op's vectors (G54) transformed / repeated; blank coordinates in the op are shifted by the stock corner"""
    sx, sy = float(stock["x"]), float(stock["y"])
    tr = op.get("transform")
    if tr:
        cx, cy = _size(tr.get("cx", stock["w"] / 2.0)) + sx, _size(tr.get("cy", stock["h"] / 2.0)) + sy
        if tr.get("mirror"):
            vecs = G.transform(vecs, mirror_x=True, about=(cx, cy))
        if tr.get("rotate"):
            vecs = G.transform(vecs, rotate_deg=float(tr["rotate"]), about=(cx, cy))
        if tr.get("dx") or tr.get("dy"):
            vecs = G.transform(vecs, dx=_size(tr.get("dx", 0)), dy=_size(tr.get("dy", 0)))
    pt = op.get("pattern")
    if pt:
        kind = pt.get("kind", "linear")
        out = []
        if kind == "circular":
            n = int(pt["n"])
            ang = float(pt.get("angle") or 360.0 / n)
            cx, cy = _size(pt.get("cx", stock["w"] / 2.0)) + sx, _size(pt.get("cy", stock["h"] / 2.0)) + sy
            for k in range(n):
                out += G.transform(vecs, rotate_deg=ang * k, about=(cx, cy)) if k else vecs
        else:
            nx, ny = int(pt.get("nx", 1)), int(pt.get("ny", 1))
            dx, dy = _size(pt.get("dx", 0)), _size(pt.get("dy", 0))
            for j in range(ny):
                for i in range(nx):
                    out += G.transform(vecs, dx=dx * i, dy=dy * j) if (i or j) else vecs
        vecs = out
    return vecs


def dogbone_vectors(op, vecs, tool):
    from . import extras as X
    region = G.regions(vecs)
    kind = "outside" if (op["type"] == "profile" and op.get("side", "outside") == "outside") else "inside"
    reg = X.dogbones(region, B.bit(tool)["dia"], kind)
    return G.from_polygon(reg) + [v for v in vecs if not v.get("closed")]


def inside_stock(vecs, stock):
    """the vectors must stay on the blank (a pattern that walks off it is refused, not cut into the bed)"""
    if not vecs:
        return
    x0, y0, x1, y1 = G.bbox(vecs)
    sx, sy = float(stock["x"]), float(stock["y"])
    if x0 < sx - 0.01 or y0 < sy - 0.01 or x1 > sx + stock["w"] + 0.01 or y1 > sy + stock["h"] + 0.01:
        raise ValueError(f"the patterned / moved geometry ({x0 - sx:.3f}, {y0 - sy:.3f}) .. ({x1 - sx:.3f}, {y1 - sy:.3f}) runs off the "
                         f"{stock['w']:g} x {stock['h']:g} blank")


# ------------------------------------------------------------------------------------------------ after the toolpath
def apply(p, setup, segs, spec):
    """the post-toolpath dressups of p's op (p["dress"], resolved by the planner) on its segments; the audit spec follows"""
    d = p.get("dress") or {}
    if not d:
        return segs, spec
    eff = p["eff"]
    if p["kind"] == "profile" and (d.get("entry") is not None or d.get("lead_in") or d.get("lead_out")):
        segs = profile_dressed(p, setup, d)
    elif d.get("entry") is not None:
        segs = [_rotate_closed(s, d["entry"]) for s in segs]
    if d.get("boundary_region") is not None:
        keep = d.get("boundary_keep", "inside")
        segs = clip_segs(segs, d["boundary_region"], keep)
        r_ = B.profile_fn(p["tool"])[1] + 0.003          # the boundary clips the bit's CENTRE: the cut reaches a radius past it
        reg = d["boundary_region"].buffer(r_) if keep == "inside" else d["boundary_region"].buffer(-r_)
        for key in ("region", "zone", "uncut_region"):
            if spec.get(key) is not None and hasattr(spec[key], "intersection"):
                spec[key] = spec[key].intersection(reg) if keep == "inside" else spec[key].difference(reg)
        if spec.get("kind") in ("pocket", "vcarve", "relief"):
            spec["uncut_limit_pct"] = max(spec.get("uncut_limit_pct", 2.0), 5.0)     # (a clipped pocket's wall meets the boundary)
    if d.get("delete_passes"):
        gone = {int(k) for k in d["delete_passes"]}
        segs = [{k: v for k, v in s.items() if k not in ("link", "zair")} for i, s in enumerate(segs, 1) if i not in gone]   # (hops retract)
        if spec.get("kind") in ("pocket", "vcarve", "relief"):
            spec["uncut_limit_pct"] = 100.0                    # deleted passes leave wood on purpose; gouges are still judged
            spec["finish"] = False
    if d.get("z_offset"):
        dz = _size(d["z_offset"])
        T = float(setup["stock"][4])
        out = []
        for s in segs:
            P = np.asarray(s["pts"], float).copy()
            P[:, 2] = P[:, 2] + dz
            if P[:, 2].min() < -(T + 0.035) - 1e-9:
                raise ValueError(f"z_offset {dz}: the passes would go below the through-cut floor {-(T + 0.035):.3f}")
            q = dict(s, pts=P)
            if q.get("link") is not None:
                q["link"] = q["link"] + max(dz, 0.0)
            if q.get("zair") is not None:
                q["zair"] = [z + dz for z in q["zair"]]
            out.append(q)
        segs = out
        if spec.get("depth") is not None:
            spec["depth"] = float(spec["depth"]) - dz
        if spec.get("kind") == "relief":
            Zt, rx0, ry0, rres = spec["target"]
            if dz > 0:                                         # left high on purpose: the target moves up with it
                spec["target"] = (Zt + dz, rx0, ry0, rres)
    return segs, spec


def _rotate_closed(s, xy):
    P = np.asarray(s["pts"], float)
    if len(P) < 4 or not np.allclose(P[0, :2], P[-1, :2], atol=1e-4) or np.ptp(P[:, 2]) > 1e-6:
        return s
    k = int(np.argmin(np.hypot(P[:-1, 0] - xy[0], P[:-1, 1] - xy[1])))
    return dict(s, pts=np.vstack([P[k:-1], P[:k + 1]]))


def clip_segs(segs, region, keep="inside"):
    """every pass cut to the part inside (or outside) the region; the pieces become their own passes (retract between)

    The cut is the line's real intersection with the boundary. Sampling every 0.01 in kept a straight move
    whose notch sat between two samples, so the centre crossed a wall it had been told to stay off.
    """
    from shapely.geometry import LineString, Point

    def pieces_of(geom):
        if geom is None or geom.is_empty:
            return []
        if geom.geom_type == "LineString":
            return [geom] if geom.length > 1e-9 else []
        if geom.geom_type == "Point":
            return []
        return [g for g in getattr(geom, "geoms", []) if g.geom_type == "LineString" and g.length > 1e-9]

    def allowed(xy_line):
        return xy_line.intersection(region) if keep == "inside" else xy_line.difference(region)

    out = []
    for s in segs:
        P = np.asarray(s["pts"], float)
        if len(P) < 2:
            if len(P):
                ins = bool(region.covers(Point(float(P[0, 0]), float(P[0, 1]))))
                if keep == "outside":
                    ins = not ins
                if ins:
                    out.append(s)
            continue
        cur = None

        def flush():
            nonlocal cur
            if cur is not None and len(cur) >= 2:
                out.append({k: v for k, v in s.items() if k not in ("pts", "link", "zair")} | dict(pts=G.simplify(cur, 0.0003)))
            cur = None

        def take(Q):
            nonlocal cur
            if len(Q) < 2:
                return
            if cur is not None and np.hypot(*(Q[0, :2] - cur[-1, :2])) < 1e-5 and abs(float(Q[0, 2] - cur[-1, 2])) < 1e-5:
                cur = np.vstack([cur, Q[1:]])
            else:
                flush()
                cur = Q

        for a, b in zip(P[:-1], P[1:]):
            Lxy = float(math.hypot(b[0] - a[0], b[1] - a[1]))
            if Lxy < 1e-9:
                ins = bool(region.covers(Point(float(a[0]), float(a[1]))))
                if keep == "outside":
                    ins = not ins
                take(np.vstack([a, b])) if ins else flush()
                continue
            line = LineString([(float(a[0]), float(a[1])), (float(b[0]), float(b[1]))])
            spans = []
            for g in pieces_of(allowed(line)):
                coords = np.asarray(g.coords, float)
                t0 = float(line.project(Point(float(coords[0, 0]), float(coords[0, 1]))))
                t1 = float(line.project(Point(float(coords[-1, 0]), float(coords[-1, 1]))))
                if t1 + 1e-12 < t0:
                    coords = coords[::-1]
                Q = []
                for x, y in coords:
                    t = float(line.project(Point(float(x), float(y)))) / Lxy
                    Q.append(a + (b - a) * min(max(t, 0.0), 1.0))
                spans.append((min(t0, t1), np.asarray(Q, float)))
            if not spans:
                flush()
                continue
            for _, Q in sorted(spans, key=lambda item: item[0]):
                take(Q)
        flush()
    return out


def profile_dressed(p, setup, d):
    """a profile's passes again with its entry point and lead arcs.

    Stock to leave and a separate last pass stay on, the same way profile_plus and the Rust planner do: the main
    passes stop allowance + last_pass off the line, then the last pass cuts to the allowance. A lead still
    suppresses the ramp. On the line has no side to leave stock on.
    """
    from . import toolpaths as TP
    eff = p["eff"]
    region = G.regions(p["vectors"])
    lines_ = G.lines(p["vectors"])
    b = B.bit(eff["tool"])
    r = b["dia"] / 2.0
    side = eff["side"]
    a = float(eff.get("allowance") or 0.0)
    lp = float(eff.get("last_pass") or 0.0)
    if side == "on" and (a or lp):
        raise ValueError("stock to leave / a last pass needs an inside or outside profile (on the line has no side to leave)")
    T = float(setup["stock"][4])
    tabs = dict(count=eff["tabs"], width=TP.tab_lift(eff), height=eff["tab_height"] + max(0.0, eff["depth"] - T)) if eff["tabs"] else None
    zs = TP.levels(eff["depth"], eff["depth_per_pass"])
    keep_region = side != "inside"
    li, lo = _size(d.get("lead_in") or 0.0), _size(d.get("lead_out") or 0.0)
    entry = d.get("entry")

    def tool_center(stock):
        if side == "outside":
            return G.offset(region, r + stock)
        if side == "inside":
            return G.offset(region, -(r + stock))
        return region

    def emit(stock):
        g = tool_center(stock)
        out = []
        for poly in G.polys(g):
            ext, *holes = G.rings_of(poly)
            for ring, outer in [(ext, True)] + [(h, False) for h in holes]:
                want_region_right = (eff["direction"] == "climb") == keep_region
                ccw = (not outer) if want_region_right else outer
                pts = G.oriented(ring, ccw)
                waste_left = (eff["direction"] == "climb") if side == "inside" else want_region_right
                pts = _lead_roll(pts, entry, li, lo, waste_left, region.boundary, r + stock)
                passes = TP._ring_passes(pts, True, zs, eff["feed"], eff["plunge"], tabs if (outer and side == "outside" and tabs) else None,
                                         None if (li or lo) else (eff.get("ramp") or None), eff["depth"])
                for q in passes:
                    P = np.asarray(q["pts"], float)
                    # Climb keeps the part on the right, so the waste is on the left. An inside profile's waste is the
                    # hole, which sits on the left of that climb path. Treating the region as the kept side sent the
                    # lead into the wall.
                    waste_left = (eff["direction"] == "climb") if side == "inside" else want_region_right
                    if li:
                        P = np.vstack([_arc(P[0], P[1] - P[0], li, waste_left, lead_in=True, z=P[0, 2]), P])
                    if lo:
                        P = np.vstack([P, _arc(P[-1], P[-1] - P[-2], lo, waste_left, lead_in=False, z=P[-1, 2])])
                    out.append(dict(q, pts=P))
        return out

    segs = emit(a + lp)
    if lp:
        segs += emit(a)
    for ln in lines_ or []:
        if side != "on":
            continue
        # A lead on an open line used to suppress the ramp and then never get drawn, so the plunge stayed on the line.
        passes = TP._ring_passes(np.asarray(ln.coords), False, zs, eff["feed"], eff["plunge"], None,
                                None if (li or lo) else (eff.get("ramp") or None), eff["depth"])
        for q in passes:
            P = np.asarray(q["pts"], float)
            if len(P) >= 2 and (li or lo):
                waste_left = eff["direction"] == "climb"
                if li:
                    P = np.vstack([_arc(P[0], P[1] - P[0], li, waste_left, lead_in=True, z=P[0, 2]), P])
                if lo:
                    P = np.vstack([P, _arc(P[-1], P[-1] - P[-2], lo, waste_left, lead_in=False, z=P[-1, 2])])
            segs.append(dict(q, pts=P))
    return segs


def _lead_roll(pts, entry, li, lo, waste_left, boundary, limit):
    """roll a closed profile loop so its lead arcs stay off the part.

    The old start is kept when it is safe: the first vertex, or the vertex nearest the entry. A
    quarter-circle lead is built behind the outgoing tangent, and on an inside corner that swing
    crosses the wall. The start then walks forward along the loop, 0.002 in at a time, to the
    first place where every lead point keeps the tool centre at least `limit` off the line.
    """
    from shapely.geometry import Point
    n = len(pts)
    if n < 2 or (not li and not lo):
        return pts
    k0 = 0 if entry is None else int(np.argmin(np.hypot(pts[:, 0] - entry[0], pts[:, 1] - entry[1])))
    chain = np.vstack([pts[k0:], pts[:k0]])

    def clears(p0, t_out, t_in):
        if li:
            if np.hypot(t_out[0], t_out[1]) < 1e-9:
                return False
            arc = _arc(np.array([p0[0], p0[1], 0.0]), t_out, li, waste_left, True, 0.0)
            if any(boundary.distance(Point(float(x), float(y))) < limit - 1e-4 for x, y in arc[:, :2]):
                return False
        if lo:
            if np.hypot(t_in[0], t_in[1]) < 1e-9:
                return False
            arc = _arc(np.array([p0[0], p0[1], 0.0]), t_in, lo, waste_left, False, 0.0)
            if any(boundary.distance(Point(float(x), float(y))) < limit - 1e-4 for x, y in arc[:, :2]):
                return False
        return True

    if clears(chain[0], chain[1] - chain[0], chain[0] - chain[-1]):
        return chain
    seg = np.diff(np.vstack([chain, chain[:1]]), axis=0)
    seglen = np.hypot(seg[:, 0], seg[:, 1])
    total = float(seglen.sum())
    s, acc = 0.002, 0.0
    for i, L in enumerate(seglen):
        while s <= acc + L + 1e-9 and s < total - 1e-6:
            t = (s - acc) / L if L > 1e-9 else 0.0
            t = min(max(t, 0.0), 1.0)
            p0 = chain[i] + (chain[(i + 1) % n] - chain[i]) * t
            t_out = chain[(i + 1) % n] - chain[i]
            t_in = chain[i] - chain[(i - 1) % n] if t < 1e-6 else t_out
            if clears(p0, t_out, t_in):
                nxt = chain[i + 1:] if i + 1 < n else np.zeros((0, 2))
                return np.vstack([p0, nxt, chain[:i + 1]])
            s += 0.002
        acc += L
    raise ValueError("the lead arc does not fit in the waste - use a smaller lead, or start it on a straight side")


def _arc(p0, tvec, R, waste_left, lead_in, z, n=12):
    """a quarter arc of radius R in the waste, tangent to the cut at p0 (ending there for a lead-in, starting there for a lead-out)"""
    t = np.asarray(tvec[:2], float)
    t = t / max(np.hypot(*t), 1e-12)
    nl = np.array([-t[1], t[0]])
    nw = nl if waste_left else -nl
    c = p0[:2] + R * nw
    ph = np.linspace(math.pi / 2, 0, n) if lead_in else np.linspace(0, math.pi / 2, n)
    sgn = -1.0 if lead_in else 1.0
    pts = np.array([c + R * (-nw * math.cos(a) + sgn * t * math.sin(a)) for a in ph])
    pts = pts[:-1] if lead_in else pts[1:]
    return np.c_[pts, np.full(len(pts), z)]


# ------------------------------------------------------------------------------------------------ the planner's part
def plan_op(cozy, recipe, doc, op, vecs, helper):
    """(vectors after the pre-toolpath dressups, the resolved post-toolpath dressups for the program, a geometry-hash extra)"""
    from . import job as J
    st = recipe["stock"]
    if op.get("pattern") or op.get("transform"):
        a0 = G.regions(vecs).area
        vecs2 = pattern_vectors(op, vecs, st)
        inside_stock(vecs2, st)
        if op.get("pattern") and a0 > 1e-9:                   # copies that overlap would cancel out (even-odd nesting) - refuse them
            pt = op["pattern"]
            n = int(pt.get("n", 0)) if pt.get("kind") == "circular" else int(pt.get("nx", 1)) * int(pt.get("ny", 1))
            if G.regions(vecs2).area < n * a0 * 0.999:
                raise ValueError(f"{op['id']}: the pattern's copies overlap - space them further apart (each needs its own room)")
        vecs = vecs2
    if op.get("dogbones"):
        eff, _, _, _ = helper(cozy, recipe, op, vecs)
        vecs = dogbone_vectors(op, vecs, eff["tool"])
    dress, extra = {}, {}
    for k in ("z_offset", "delete_passes", "entry", "lead_in", "lead_out"):
        if op.get(k) not in (None, [], 0, 0.0):
            v = op[k]
            if k == "entry":
                v = [_size(v[0]) + st["x"], _size(v[1]) + st["y"]]
            elif k in ("z_offset", "lead_in", "lead_out"):
                v = _size(v)
            dress[k] = v
            extra[k] = v
    if op.get("boundary"):
        bv, _ = J.vectors_of(recipe, op["boundary"]["objects"], cozy.store, doc)
        if op.get("face") == "bottom":
            bv = G.transform(bv, mirror_x=True, about=(st["x"] + st["w"] / 2.0, 0.0))
        reg = G.regions(bv)
        if reg.is_empty:
            raise ValueError(f"{op['id']}: the boundary objects have no closed shape")
        dress["boundary_region"] = reg
        dress["boundary_keep"] = op["boundary"].get("keep", "inside")
        extra["boundary"] = [op["boundary"].get("keep", "inside"), bv]
    return vecs, dress, extra


def heights(recipe):
    h = (recipe.get("cam") or {}).get("heights") or {}
    return {k: h[k] for k in ("safe", "clear", "park") if h.get(k) is not None}


def write(path, segs, head, hts):
    """program.write with the job's own rapid heights and park position (Material Setup)"""
    from ..post.redline import post_for
    from . import program as PG
    job, name, title, tool, area, datum, setup, runs, machine = head
    safe, clear = float(hts.get("safe", PG.SAFE)), float(hts.get("clear", PG.CLEAR))
    post = post_for(machine)                                   # TASK_011: Tango's profile -> the Redline post; else Masso as before
    lines = post.header(job, name, title, area, int(tool), B.header_tool(tool), datum, setup, runs, safe=safe)
    lines += PG.body(segs, safe, clear)
    tr = post.trailer(safe=safe)
    if hts.get("park"):
        x, y = hts["park"]
        tr = tr[:-1] + [f"G0 X{float(x):.4f} Y{float(y):.4f}", tr[-1]]
    lines += tr
    bad = post.check(lines)
    if bad:
        raise RuntimeError(f"{name}: the post check refused it: {bad[:5]}")
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return dict(file=path, lines=len(lines))


# ------------------------------------------------------------------------------------------------ merge
def merge_programs(progs):
    """after the plan's programs: one MERGED program per merge name (same bit, same face), placed after its last part; the parts stay
    (each must be green first - its own audit), the merged one is published instead of them"""
    groups = {}
    for q in progs:
        m = (q["eff"].get("merge") if isinstance(q.get("eff"), dict) else None) or q.get("merge")
        if m:
            groups.setdefault((m, q.get("face", "top")), []).append(q)
    for (name, face), parts in groups.items():
        tools = {q["tool"] for q in parts}
        if len(tools) > 1:
            raise ValueError(f"merge {name!r}: its programs use {sorted(tools)} - only programs with the same bit merge")
        if len(parts) < 2:
            continue
        idx = sorted(progs.index(q) for q in parts)
        if idx[-1] - idx[0] != len(idx) - 1:                  # published instead of its parts: nothing may run between them
            between = [progs[i]["label"] for i in range(idx[0], idx[-1] + 1) if progs[i] not in parts]
            raise ValueError(f"merge {name!r}: {', '.join(between)} runs between its parts - merge only ops that follow each other "
                             "(reorder first)")
        last = idx[-1]
        base = parts[0]
        slug = re.sub(r"[^A-Za-z0-9]+", "_", str(name)).strip("_") or "merged"
        mp = dict(base, id=f"merge_{slug}/main", op=f"merge_{slug}", kind="merged", label=name, part="merged", parts=[q["id"] for q in parts],
                  eff=dict(tool=base["tool"], merge=name, face=face), why=dict(merge=f"{len(parts)} programs with T{base['tool']} as one file: "
                                                                              + ", ".join(q["label"] for q in parts)),
                  geo=G_hash([q["geo"] for q in parts]),
                  prov=dict(parts=[q["prov"] for q in parts], ids=[q["id"] for q in parts],
                            effs=G_hash([q["eff"] for q in parts]), dress=G_hash([q.get("dress") for q in parts])))
        mp.pop("dress", None)                                 # each part's own dressups are applied when IT is built, never twice
        mp.pop("merge", None)
        for q in parts:
            q["merged_into"] = mp["id"]
        progs.insert(last + 1, mp)
    return progs


def G_hash(obj):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def build_merged(p, setup, build):
    """the merged program: its parts' passes (built exactly as their own green programs were) in op order; the audit spec: nothing cut
    outside the parts' zones, nothing deeper than the deepest part (each part's full audit is its own green program)"""
    from shapely.ops import unary_union
    segs, zones, deep = [], [], 0.0
    byid = {q["id"]: q for q in setup["programs"]}
    r = B.bit(p["tool"])["dia"] / 2.0
    for pid in p["parts"]:
        q = byid[pid]
        s_, sp = build(q, setup)
        segs += s_
        g = sp.get("zone") if sp.get("zone") is not None else sp.get("region")
        if g is None and sp.get("lines_geom") is not None:
            g = sp["lines_geom"].buffer(r)
        if g is None:
            g = unary_union([G.LineString(np.asarray(s["pts"])[:, :2]).buffer(r) if len(s["pts"]) > 1
                             else G.Point(*np.asarray(s["pts"])[0, :2]).buffer(r) for s in s_])
        zones.append(g.buffer(r + 0.01))
        lo = min(float(np.asarray(s["pts"])[:, 2].min()) for s in s_)
        deep = max(deep, -lo)
    spec = dict(kind="band", stock=setup["stock"], tool=p["tool"], zone=unary_union(zones), depth=deep + 1e-4)
    return segs, spec


def publish_tree(t, skip):
    """the tree without the merged programs' parts (the merged program is published instead)"""
    if not skip:
        return t
    return dict(t, setups=[dict(s, programs=[q for q in s["programs"] if q["id"] not in skip]) for s in t["setups"]])
