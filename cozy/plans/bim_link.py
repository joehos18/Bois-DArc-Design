"""Plans live in the BIM session's building model (cozy/bim/model.py, store documents of kind "bim") - never a second model.

  to_bim(read)    what the plan reader found (walls as bands, openings, rooms) -> a BIM building: outside walls CCW on the outside face
                  of the studs, partitions on their centre lines ending exactly on their host's inside face (a tee) or on a shared
                  corner point, openings by their centre, rooms by their inside-face boundary (+ the plan's ceiling height)
  trim_level(b)   a BIM building (read from a plan, opened from IFC, or drawn in BIM) -> the plain walls / openings / rooms the trim
                  takeoff walks (cozy/plans/model.py)

Wall thicknesses the plan shows that match none of BIM's types become a type of their own ("plan_ext_6-1/2"), layers in the same order
(finish, sheathing, studs, drywall) so framing, views and IFC keep working."""
import math

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from . import model as PM


def _frac(v):
    from ..units import frac
    return frac(v, 16)


def _wall_type(b, thick, exterior):
    """the BIM wall type for a thickness read off the plan (one of BIM's when within 1/8, else a new plan_ type)"""
    from ..bim import model as BM
    best = None
    for k, t in b["wall_types"].items():
        if k.startswith("ext") != exterior:
            continue
        tot = sum(l["thickness"] for l in t["layers"])
        if abs(tot - thick) <= 0.125 and (best is None or abs(tot - thick) < best[0]):
            best = (abs(tot - thick), k)
    if best:
        return best[1]
    key = f"plan_{'ext' if exterior else 'int'}_{_frac(thick)}"
    if key not in b["wall_types"]:
        if exterior:
            studs = max(1.5, thick - 1.25)
            layers = [dict(name="Siding", material="Siding (from the plan)", thickness=0.3125, kind="finish"),
                      dict(name="Sheathing", material="OSB 7/16", thickness=0.4375, kind="sheathing"),
                      dict(name="Studs", material=f"studs {_frac(studs)} (from the plan)", thickness=studs, kind="framing",
                           lumber="2x6" if studs >= 5.0 else "2x4"),
                      dict(name="Drywall", material="Gypsum board 1/2", thickness=0.5, kind="finish")]
        else:
            studs = max(1.5, thick - 1.0)
            layers = [dict(name="Drywall A", material="Gypsum board 1/2", thickness=0.5, kind="finish"),
                      dict(name="Studs", material=f"studs {_frac(studs)} (from the plan)", thickness=studs, kind="framing",
                           lumber="2x6" if studs >= 5.0 else "2x4"),
                      dict(name="Drywall B", material="Gypsum board 1/2", thickness=0.5, kind="finish")]
        b["wall_types"][key] = dict(name=f"Plan {'exterior' if exterior else 'interior'} {_frac(thick)} (read from the plan)", layers=layers)
    return key


def _outside_layers(b, wtype):
    from ..bim import model as BM
    ls = b["wall_types"][wtype]["layers"]
    fi = next(i for i, l in enumerate(ls) if l["kind"] == "framing")
    return sum(l["thickness"] for l in ls[:fi])


def to_bim(name, plan, shell_poly, ceiling=None):
    """plan = the reader's building (cozy/plans/model.py shape), shell_poly = the outside outline of the walls (shapely) -> BIM recipe
    + id map {plan id -> bim id}"""
    from ..bim import model as BM
    lv = PM.level(plan)
    b = BM.new_building(name)
    b["levels"][0]["height"] = BM.STD_WALL_HEIGHT
    ext = [w for w in lv["walls"] if w.get("exterior")]
    ints = [w for w in lv["walls"] if not w.get("exterior")]
    ids = {}
    # --- outside walls: the outline, CCW, offset in by the outside layers
    et = max((w["thickness"] for w in ext), default=6.75)
    ext_type = _wall_type(b, et, True)
    off = _outside_layers(b, ext_type)
    outline = Polygon(shell_poly.exterior.coords).simplify(0.5)
    ring = outline.buffer(-off, join_style="mitre", mitre_limit=10)
    if ring.geom_type != "Polygon":
        ring = max(ring.geoms, key=lambda g: g.area)
    P = list(ring.exterior.coords)[:-1]
    if not Polygon(P).exterior.is_ccw:
        P = P[::-1]
    Q = []                                   # drop collinear points
    for i, p in enumerate(P):
        a, c = P[i - 1], P[(i + 1) % len(P)]
        if abs((p[0] - a[0]) * (c[1] - p[1]) - (p[1] - a[1]) * (c[0] - p[0])) > 1e-6:
            Q.append(p)
    P = [[round(x, 4), round(y, 4)] for x, y in Q]
    ext_ids = []
    for i in range(len(P)):
        wid = BM.add_wall(b, P[i], P[(i + 1) % len(P)], ext_type, line="exterior")
        ext_ids.append(wid)
    # plan exterior wall -> the BIM wall it lies along (for its openings)
    def bim_wall_for(point, direction):
        best = None
        for w in b["walls"]:
            fr = BM.frame(b, w)
            if abs(abs(fr["u"][0] * direction[0] + fr["u"][1] * direction[1]) - 1) > 0.01:
                continue
            s, d = BM.to_wall(fr, *point)
            dp = BM._depths(b, w)
            if -1 <= s <= fr["L"] + 1 and dp[0][0] - 1.0 <= d <= dp[-1][1] + 1.0:
                if best is None or abs(d - (dp[0][0] + dp[-1][1]) / 2) < best[0]:
                    best = (abs(d - (dp[0][0] + dp[-1][1]) / 2), w, s)
        return best
    # --- partitions: centre lines; each end snapped to a corner with another partition, or onto its host's inside face
    segs = []
    for w in ints:
        a, c = np.asarray(w["a"], float), np.asarray(w["b"], float)
        segs.append(dict(w=w, a=a, b=c, t=w["thickness"], type=_wall_type(b, w["thickness"], False)))
    for s in segs:
        for key in ("a", "b"):
            p = s[key]
            u = (s["b"] - s["a"]) / np.linalg.norm(s["b"] - s["a"])
            out = u if key == "b" else -u
            # an L with another partition: their centre lines cross near this end
            done = False
            for o in segs:
                if o is s:
                    continue
                ou = (o["b"] - o["a"]) / np.linalg.norm(o["b"] - o["a"])
                if abs(float(u @ ou)) > 0.05:
                    continue
                X = _intersect(s["a"], u, o["a"], ou)
                if X is None:
                    continue
                if np.linalg.norm(X - p) <= s["t"] + 1.0:
                    for ok in ("a", "b"):
                        if np.linalg.norm(X - o[ok]) <= o["t"] + 1.0:
                            s[key] = X.copy()
                            o[ok] = X.copy()
                            done = True
                    if done:
                        break
            if done:
                continue
            # a tee: run (or trim) to the nearest perpendicular wall face ahead
            best = None
            for w in b["walls"]:
                fr = BM.frame(b, w)
                wu = np.asarray(fr["u"])
                if abs(float(u @ wu)) > 0.05:
                    continue
                sl, d = BM.to_wall(fr, *p)
                if not -0.5 <= sl <= fr["L"] + 0.5:
                    continue
                dp = BM._depths(b, w)
                inside = dp[-1][1]
                face_d = inside
                gap = d - face_d
                along = -gap * float(np.asarray(fr["n"]) @ out)
                if -s["t"] - 2.0 <= along <= 14.0 and (best is None or abs(along) < abs(best[0])):
                    best = (along, w, sl, face_d, fr)
            for o in segs:                          # a partition host: either face
                if o is s:
                    continue
                ou = (o["b"] - o["a"]) / np.linalg.norm(o["b"] - o["a"])
                if abs(float(u @ ou)) > 0.05:
                    continue
                on = np.array([-ou[1], ou[0]])
                sl = float((p - o["a"]) @ ou)
                L = float(np.linalg.norm(o["b"] - o["a"]))
                if not -0.5 <= sl <= L + 0.5:
                    continue
                d = float((p - o["a"]) @ on)
                face_d = o["t"] / 2 if d > 0 else -o["t"] / 2
                along = -(d - face_d) * float(on @ out)
                if -s["t"] - 2.0 <= along <= 14.0 and (best is None or abs(along) < abs(best[0])):
                    best = (along, None, sl, face_d, dict(o=o["a"], u=ou, n=on))
            if best:
                s[key] = p + out * best[0]
    for s in segs:
        wid = BM.add_wall(b, [round(float(s["a"][0]), 4), round(float(s["a"][1]), 4)], [round(float(s["b"][0]), 4), round(float(s["b"][1]), 4)],
                          s["type"], line="center")
        ids[s["w"]["id"]] = wid
    for w in ext:
        ids[w["id"]] = "ext"
    # --- openings
    plan_walls = {w["id"]: w for w in lv["walls"]}
    for o in lv["openings"]:
        pw = plan_walls[o["wall"]]
        a, c = np.asarray(pw["a"], float), np.asarray(pw["b"], float)
        u = (c - a) / np.linalg.norm(c - a)
        mid = a + u * (o["offset"] + o["width"] / 2)
        hit = bim_wall_for(mid, u)
        if not hit:
            continue
        _, w, s_at = hit
        kind = "window" if o["kind"] == "window" else "door"
        swing = None
        if kind == "door":
            swing = "in-left" if (o.get("hinge") in (None, "a")) else "in-right"
        oid = BM.add_opening(b, w["id"], kind, round(s_at, 4), round(o["width"], 4), o.get("height", 80.0 if kind == "door" else 48.0),
                             sill=o.get("sill") if kind == "window" else None, swing=swing, oid=o["id"],
                             name="cased opening" if o["kind"] == "cased_opening" else None,
                             unit="cased opening" if o["kind"] == "cased_opening" else None)
        op = BM.find(b, "openings", oid)
        if o["kind"] == "cased_opening":
            op["cased"] = True
        if o.get("how"):
            op["read"] = o["how"]
        if o.get("leaves", 1) == 2:
            op["leaves"] = 2
        ids[o["id"]] = oid
    # --- rooms
    for r in lv["rooms"]:
        BM.add_room(b, r["name"], boundary=r["boundary"], rid=r["id"])
        rr = BM.find(b, "rooms", r["id"])
        rr["ceiling"] = float(r.get("ceiling") or ceiling or 96.0)
        rr["plan_id"] = r["id"]
        if r.get("label"):
            rr["label"] = r["label"]
    return b, ids


def _intersect(p, u, q, v):
    A = np.array([[u[0], -v[0]], [u[1], -v[1]]])
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    t, _ = np.linalg.solve(A, q - p)
    return p + u * t


def trim_level(b, lev=None):
    """a BIM building -> the level the trim takeoff walks: walls on their full thickness centre line, openings by near jamb, rooms by
    their inside faces (BIM's own room polygon)"""
    from ..bim import model as BM
    L = BM.level(b, lev)
    walls, opens, rooms = [], [], []
    for w in b["walls"]:
        if w["level"] != L["id"]:
            continue
        fr = BM.frame(b, w)
        dp = BM._depths(b, w)
        d0, d1 = dp[0][0], dp[-1][1]
        dm = (d0 + d1) / 2
        a = BM.to_world(fr, 0.0, dm)
        c = BM.to_world(fr, fr["L"], dm)
        walls.append(dict(id=w["id"], a=[a[0], a[1]], b=[c[0], c[1]], thickness=d1 - d0, height=w.get("height"),
                          exterior=w.get("line", "exterior") == "exterior"))
    wl = {w["id"]: w for w in walls}
    for o in b["openings"]:
        if o["wall"] not in wl:
            continue
        kind = "cased_opening" if (o.get("cased") or str(o.get("unit", "")).startswith("cased")) else o["kind"]
        opens.append(dict(id=o["id"], kind=kind, wall=o["wall"], offset=o["at"] - o["width"] / 2, width=o["width"], height=o["height"],
                          sill=o.get("sill", 0.0) if o["kind"] == "window" else 0.0, exterior=wl[o["wall"]]["exterior"],
                          leaves=o.get("leaves", 1)))
    for r in b["rooms"]:
        if r["level"] != L["id"]:
            continue
        try:
            poly = BM.room_polygon(b, r)
        except ValueError:
            continue
        poly = poly.simplify(0.05)
        pts = list(poly.exterior.coords)[:-1]
        if not Polygon(pts).exterior.is_ccw:
            pts = pts[::-1]
        rooms.append(dict(id=r["id"], name=r["name"], boundary=[[float(x), float(y)] for x, y in pts], ceiling=r.get("ceiling") or 96.0,
                          area_sqft=round(poly.area / 144.0, 1), skip=r.get("skip", False), trim=r.get("trim", False), label=r.get("label")))
    return dict(id=L["id"], name=L["name"], elevation=L.get("elevation", 0.0), walls=walls, openings=opens, rooms=rooms)


def as_plan(b):
    """a BIM building as the takeoff's building dict"""
    levels = [trim_level(b, L["id"]) for L in b["levels"]]
    with_rooms = [lv for lv in levels if lv["rooms"]] or levels[:1]
    return dict(name=b.get("name"), source=(b.get("plan") or {}).get("source", "BIM"), units="in", levels=with_rooms)
