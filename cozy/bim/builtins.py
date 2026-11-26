"""BUILT-INS IN ROOMS (Bois D'Arc Design BIM, 10-20): the shop's own furniture placed in the house against the REAL walls - a Cabinet
Maker cabinet, the vanity, the over-toilet hutch, routed one-piece doors - with the clearance checks a builder and an inspector ask.

  kinds      vanity  (a base cabinet + a solid-wood top, 1 in overhang front + sides, sink below; doors: routed one-piece)
             hutch   (a wall cabinet hung over the toilet, its bottom 48 in up by default)
             cabinet (Cabinet Maker: base | wall | tall)
             toilet  (a fixture, 20 x 28, for the clearances only - not built in the shop)
  place      against a wall's INSIDE finish face (`wall`), centred at `at` along the wall from its start, or `from_corner` = from the
             room corner at the wall's start / end side (`side`: start | end) to the built-in's near side; its back on the drywall
  checks     fits the wall between the room's corners; clear of every door's rough opening; under a window's rough sill (base) or
             above its head (wall); clear of every door's SWING; the room in front: IRC R307.1 21 in in front of a lavatory / toilet,
             15 in from a toilet's centre to a side wall or fixture, 30 in in front of a cabinet (NKBA, advice), 36 in walkway (advice);
             no two built-ins in the same space
  blocking   each built-in asks the framing for a blocking row in its wall (the vanity's top-rail / back-stretcher screws, the
             hutch's top and bottom hanging cleats) - framing.py adds them between the studs

Cabinet frame (Cabinet Maker): X = width (left -> right facing it), Y = depth (0 = the front), Z = up, origin front-bottom-left."""
import math

from . import geometry as G
from . import model as M

KINDS = ("vanity", "hutch", "cabinet", "toilet")
DEFAULTS = {
    "vanity": dict(w=36.0, h=34.5, d=21.0, elev=0.0, cab_kind="base", top=1.0, top_overhang=1.0),
    "hutch": dict(w=24.0, h=30.0, d=8.0, elev=48.0, cab_kind="wall", top=0.0, top_overhang=0.0),
    "cabinet": dict(w=30.0, h=34.5, d=24.0, elev=0.0, cab_kind="base", top=0.0, top_overhang=0.0),
    "toilet": dict(w=20.0, h=30.0, d=28.0, elev=0.0, cab_kind=None, top=0.0, top_overhang=0.0),
}
FRONT_CLEAR = {"vanity": (21.0, "IRC R307.1: 21 in clear in front of a lavatory"), "toilet": (21.0, "IRC R307.1: 21 in clear in front of a water closet"),
               "cabinet": (30.0, "NKBA: 30 in clear in front of a cabinet (advice)"), "hutch": (0.0, "")}


def add_builtin(b, kind, wall, room=None, at=None, from_corner=None, side="start", w=None, h=None, d=None, elev=None, name=None, bid=None,
                cab_kind=None, material="pine", doors="auto", door_profile="shaker", params=None):
    if kind not in KINDS:
        raise ValueError(f"built-in kind {kind!r}: {', '.join(KINDS)}")
    wl = M.find(b, "walls", wall)
    fr = M.frame(b, wl)
    if min(abs(fr["u"][0]), abs(fr["u"][1])) > 1e-9:
        raise ValueError(f"{wl['id']} runs at an angle in the plan - built-ins go on walls square to it (along x or y) for now")
    D = dict(DEFAULTS[kind])
    it = dict(id=bid or M._next(b["builtins"], "B"), kind=kind, wall=wl["id"], name=name or kind.title(), material=material,
              w=M.length(w if w is not None else D["w"]), h=M.length(h if h is not None else D["h"]), d=M.length(d if d is not None else D["d"]),
              elev=M.length(elev if elev is not None else D["elev"]), cab_kind=cab_kind or D["cab_kind"], top=D["top"],
              top_overhang=D["top_overhang"], doors=doors, door_profile=door_profile, params=dict(params or {}))
    if room:
        M.find(b, "rooms", room)
        it["room"] = room
    lo, hi = inside_span(b, wl)
    if at is not None:
        it["at"] = M.length(at)
    elif from_corner is not None:
        fc = M.length(from_corner)
        it["at"] = (lo + fc + it["w"] / 2) if side == "start" else (hi - fc - it["w"] / 2)
    else:
        it["at"] = (lo + hi) / 2
    b["builtins"].append(it)
    return it["id"]


def inside_span(b, w):
    """(s0, s1) of the wall's inside finish face between the room's corners"""
    s0, s1, _, _ = M.layer_spans(b, w)[-1]
    return s0, s1


def inside_face(b, w):
    return M.layer_spans(b, w)[-1][3]


def overall(it):
    """(w, d, h) over everything, top included"""
    oh = it.get("top_overhang", 0.0) if it.get("top") else 0.0
    return it["w"] + 2 * oh, it["d"] + oh, it["h"]


def cab_height(it):
    return it["h"] - (it.get("top") or 0.0)


def placement(b, it):
    """the cabinet frame in the world: X axis, Y axis (into the wall), origin (front-bottom-left), and the level's floor"""
    w = M.find(b, "walls", it["wall"])
    fr = M.frame(b, w)
    L = M.level(b, w["level"])
    din = inside_face(b, w)
    X = (-fr["u"][0], -fr["u"][1])                       # facing the wall from the room, the right hand points back along the wall
    Y = (-fr["n"][0], -fr["n"][1])                       # toward the wall
    ox, oy = M.to_world(fr, it["at"] + it["w"] / 2, din + it["d"])
    return dict(X=X, Y=Y, o=(ox, oy), z=L["elevation"] + it["elev"], wall=w, fr=fr, din=din)


def to_world(pl, x, y, z):
    return (pl["o"][0] + pl["X"][0] * x + pl["Y"][0] * y, pl["o"][1] + pl["X"][1] * x + pl["Y"][1] * y, pl["z"] + z)


def world_box(pl, x0, y0, z0, x1, y1, z1):
    """a box in the cabinet frame -> (lo, size) in the world (walls are square, so it stays axis-aligned)"""
    pts = [to_world(pl, x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return lo, [hi[i] - lo[i] for i in range(3)]


def footprint(b, it):
    """the plan outline (shapely) over everything, top included"""
    from shapely.geometry import box as sbox
    pl = placement(b, it)
    oh = it.get("top_overhang", 0.0) if it.get("top") else 0.0
    lo, sz = world_box(pl, -oh, -oh, 0, it["w"] + oh, it["d"], it["h"])
    return sbox(lo[0], lo[1], lo[0] + sz[0], lo[1] + sz[1])


def elements(b):
    """each built-in as an IfcFurniture element: the case (toe kick notched), the top, the door faces"""
    out = []
    for it in b["builtins"]:
        pl = placement(b, it)
        mat = f"Solid {it.get('material', 'pine')}"
        sol = []
        H = cab_height(it)
        toe = 4.0 if it.get("cab_kind") in ("base", "tall") else 0.0
        if it["kind"] == "toilet":
            lo, sz = world_box(pl, 0, 0, 0, it["w"], it["d"], 15.0)
            sol.append(dict(op="new", prism=G.box(lo, sz)))
            out.append(G._el(f"{it['id']}/bowl", "builtin", it["id"], f"{it['name']} (fixture)", "Vitreous china", "IfcFlowTerminal", sol,
                             builtin=it["kind"]))
            lo, sz = world_box(pl, 1, it["d"] - 8, 15.0, it["w"] - 1, it["d"], it["h"])
            out.append(G._el(f"{it['id']}/tank", "builtin", it["id"], f"{it['name']} tank", "Vitreous china", "IfcFlowTerminal",
                             [dict(op="new", prism=G.box(lo, sz))], builtin=it["kind"]))
            continue
        lo, sz = world_box(pl, 0, 3.0 if toe else 0.0, 0, it["w"], it["d"], toe)
        if toe:
            out.append(G._el(f"{it['id']}/kick", "builtin", it["id"], f"{it['name']} toe kick", mat, "IfcFurniture",
                             [dict(op="new", prism=G.box(lo, sz))], builtin=it["kind"]))
        lo, sz = world_box(pl, 0, 0, toe, it["w"], it["d"], H)
        out.append(G._el(f"{it['id']}/case", "builtin", it["id"], f"{it['name']} case", mat, "IfcFurniture",
                         [dict(op="new", prism=G.box(lo, sz))], builtin=it["kind"]))
        if it.get("top"):
            oh = it["top_overhang"]
            lo, sz = world_box(pl, -oh, -oh, H, it["w"] + oh, it["d"], it["h"])
            out.append(G._el(f"{it['id']}/top", "builtin", it["id"], f"{it['name']} top", mat, "IfcFurniture",
                             [dict(op="new", prism=G.box(lo, sz))], builtin=it["kind"]))
        for k, dr in enumerate(door_layout(it)):
            lo, sz = world_box(pl, dr["x"], -0.75, toe + dr["z"], dr["x"] + dr["w"], 0.0, toe + dr["z"] + dr["h"])
            out.append(G._el(f"{it['id']}/door{k + 1}", "builtin", it["id"], f"{it['name']} door {k + 1}", mat, "IfcFurniture",
                             [dict(op="new", prism=G.box(lo, sz))], builtin=it["kind"]))
    return out


def door_layout(it):
    """the routed one-piece doors on the face frame (1/2 overlay, 1/8 reveal between a pair): [{x, z, w, h}] in the cabinet frame
    above the toe kick (Joe to confirm overlay + hinge)"""
    if it["kind"] not in ("vanity", "hutch", "cabinet") or it.get("doors") in (None, "none", 0):
        return []
    H = cab_height(it) - (4.0 if it.get("cab_kind") in ("base", "tall") else 0.0)
    stile = rail = 1.5
    ow = it["w"] - 2 * stile
    oh = H - 2 * rail
    n = 2 if ow > 24 else 1
    if isinstance(it.get("doors"), int):
        n = it["doors"]
    over = 0.5
    total = ow + 2 * over
    dw = (total - (n - 1) * 0.125) / n
    dh = oh + 2 * over
    x = stile - over
    out = []
    for k in range(n):
        out.append(dict(x=round(x, 4), z=round(rail - over, 4), w=round(dw, 4), h=round(dh, 4)))
        x += dw + 0.125
    return out


def door_orders(b, it):
    """the routed one-piece doors as an order line for Add-ins A's routed_doors ('2 x 16-15/16 x 27-1/2 Vanity door')"""
    from ..units import frac
    ds = door_layout(it)
    if not ds:
        return ""
    return f"{len(ds)} x {frac(ds[0]['w'])} x {frac(ds[0]['h'])} {it['name']} door"


def blocking(b):
    """the blocking rows the built-ins ask the framing for: [{wall, z, s0, s1, why, flat}] (z above the level, centre of the row)"""
    out = []
    for it in b["builtins"]:
        w = M.find(b, "walls", it["wall"])
        s0, s1 = it["at"] - it["w"] / 2 - 2, it["at"] + it["w"] / 2 + 2
        if it["kind"] == "vanity" or (it["kind"] == "cabinet" and it.get("cab_kind") in ("base", "tall")):
            out.append(dict(wall=w["id"], z=it["elev"] + cab_height(it) - 2.75, s0=s0, s1=s1, why=f"{it['name']} back stretcher screws"))
        elif it["kind"] in ("hutch",) or it.get("cab_kind") == "wall":
            out.append(dict(wall=w["id"], z=it["elev"] + 2.75, s0=s0, s1=s1, why=f"{it['name']} bottom cleat"))
            out.append(dict(wall=w["id"], z=it["elev"] + it["h"] - 2.75, s0=s0, s1=s1, why=f"{it['name']} top cleat"))
        if it.get("cab_kind") == "tall":
            out.append(dict(wall=w["id"], z=it["elev"] + it["h"] - 2.75, s0=s0, s1=s1, why=f"{it['name']} top screws"))
    return out


def _door_swing(b, o):
    """a door's swing as a plan polygon (quarter circle on its swing side, hinge per the swing name)"""
    from shapely.geometry import Polygon
    w = M.find(b, "walls", o["wall"])
    fr = M.frame(b, w)
    spans = M.layer_spans(b, w)
    inside = o["swing"].startswith("in")
    d_face = spans[-1][3] if inside else spans[0][2]
    sign = 1 if inside else -1
    a0, a1 = o["at"] - o["width"] / 2, o["at"] + o["width"] / 2
    # 'left' / 'right' = the hinge side seen from the side the door swings toward (standing in the room for an in-swing door)
    # facing the wall from inside, the right hand points back along the wall (-u): in-left hinges at the higher s
    hinge_hi = (o["swing"] in ("in-left", "out-right"))
    hs = a1 if hinge_hi else a0
    R = o["width"]
    pts = [M.to_world(fr, hs, d_face)]
    for k in range(0, 19):
        t = math.radians(90 * k / 18)
        s = hs + (-1 if hinge_hi else 1) * R * math.cos(t)
        dd = d_face + sign * R * math.sin(t)
        pts.append(M.to_world(fr, s, dd))
    return Polygon(pts)


def check(b, it=None):
    """the clearance checks for one built-in (or all): [{builtin, check, ok, value, need, why}]"""
    from shapely.geometry import LineString, Point
    items = [it] if it else b["builtins"]
    out = []
    for it in items:
        w = M.find(b, "walls", it["wall"])
        lo, hi = inside_span(b, w)
        ow, od, oh_ = overall(it)
        half = ow / 2
        s0, s1 = it["at"] - half, it["at"] + half

        def add(check, ok, value, need, why):
            out.append(dict(builtin=it["id"], name=it["name"], check=check, ok=bool(ok), value=value, need=need, why=why))
        add("fits the wall", s0 >= lo - 1e-6 and s1 <= hi + 1e-6, f"{M.feet_inches(s0 - lo)} from one corner, {M.feet_inches(hi - s1)} from the other",
            "inside the room's corners", f"{w['id']} inside face {M.feet_inches(hi - lo)} long")
        z0, z1 = it["elev"], it["elev"] + it["h"]
        for o in b["openings"]:
            if o["wall"] != w["id"]:
                continue
            a0, a1, h0, h1 = M.opening_rough(b, o)
            if a1 <= s0 or a0 >= s1:
                continue
            if o["kind"] == "door":
                add(f"clear of {o['id']}", False, "overlaps the door opening", "no overlap", f"{o['id']} rough opening {M.feet_inches(a0)}..{M.feet_inches(a1)}")
            else:
                if z1 <= h0 + 1e-6:
                    add(f"under {o['id']}", True, f"top {M.feet_inches(z1)}, {M.feet_inches(h0 - z1)} below the rough sill", f"under {M.feet_inches(h0)}",
                        "the window's rough sill")
                elif z0 >= h1 - 1e-6:
                    add(f"over {o['id']}", True, f"bottom {M.feet_inches(z0)}", f"over {M.feet_inches(h1)}", "the window's head")
                else:
                    add(f"clear of {o['id']}", False, f"{M.feet_inches(z0)}..{M.feet_inches(z1)} crosses the window {M.feet_inches(h0)}..{M.feet_inches(h1)}",
                        "below the sill or above the head", "the built-in would cover the window")
        fp = footprint(b, it)
        for o in b["openings"]:
            if o["kind"] != "door":
                continue
            ow_ = M.find(b, "walls", o["wall"])
            if ow_["level"] != w["level"]:
                continue
            sw = _door_swing(b, o)
            hit = sw.intersection(fp).area
            if it["elev"] < o["height"]:
                add(f"clear of {o['id']}'s swing", hit < 0.5, "clear" if hit < 0.5 else f"{hit / 144:.2f} ft2 inside the swing",
                    f"outside the {M.feet_inches(o['width'])} swing", f"{o['id']} swings {o['swing']}")
        # the room in front
        need, why = FRONT_CLEAR.get(it["kind"], (0.0, ""))
        pl = placement(b, it)
        room = _room_of(b, it, w)
        if need and room is not None:
            poly = M.room_polygon(b, room)
            fx, fy = -pl["Y"][0], -pl["Y"][1]                      # out from the front
            best = None
            for frac_ in (0.1, 0.5, 0.9):
                cx, cy = to_world(pl, it["w"] * frac_, 0.0, 0.0)[:2]
                ray = LineString([(cx, cy), (cx + fx * 2000, cy + fy * 2000)])
                inter = ray.intersection(poly.exterior)
                dists = [Point(cx, cy).distance(g) for g in getattr(inter, "geoms", [inter]) if not g.is_empty]
                obst = [footprint(b, o2) for o2 in b["builtins"] if o2 is not it and o2["wall"] != it["wall"] and abs(o2["elev"]) < 1]
                for ob in obst:
                    hitg = ray.intersection(ob)
                    if not hitg.is_empty:
                        dists.append(Point(cx, cy).distance(hitg))
                dists = [d for d in dists if d > 0.01]
                if dists:
                    dd = min(dists) - (it.get("top_overhang", 0.0) if it.get("top") else 0.0)
                    best = dd if best is None else min(best, dd)
            if best is not None:
                add("room in front", best >= need - 1e-6, M.feet_inches(best), M.feet_inches(need), why)
                if it["kind"] in ("cabinet", "vanity"):
                    add("walkway (advice)", best >= 36 - 1e-6, M.feet_inches(best), "3'-0\"", "NKBA / NAHB: 36 in walkway (advice, not code)")
        if it["kind"] == "toilet":
            rm = _room_of(b, it, w)
            poly = M.room_polygon(b, rm) if rm is not None else None
            for side, sx in (("start", it["w"]), ("end", 0.0)):
                # the toilet's centre line, at the front of its bowl and at the tank: the nearest thing beside it either way
                dist = None
                for y in (2.0, it["d"] / 2, it["d"] - 2.0):
                    cx, cy, _ = to_world(pl, it["w"] / 2, y, 0.0)
                    ex, ey, _ = to_world(pl, sx, y, 0.0)
                    dx, dy = ex - cx, ey - cy
                    n = math.hypot(dx, dy) or 1.0
                    ray = LineString([(cx, cy), (cx + dx / n * 2000, cy + dy / n * 2000)])
                    cands = []
                    if poly is not None:
                        g = ray.intersection(poly.exterior)
                        cands += [Point(cx, cy).distance(q) for q in getattr(g, "geoms", [g]) if not g.is_empty]
                    for o2 in b["builtins"]:
                        if o2 is it or o2["elev"] > 30 or M.find(b, "walls", o2["wall"])["level"] != w["level"]:
                            continue
                        g = ray.intersection(footprint(b, o2))
                        if not g.is_empty:
                            cands.append(Point(cx, cy).distance(g))
                    cands = [c for c in cands if c > 0.01]
                    if cands:
                        dist = min(cands) if dist is None else min(dist, min(cands))
                if dist is not None:
                    add(f"toilet centre to the {side} side", dist >= 15 - 1e-6, M.feet_inches(dist), "1'-3\"",
                        "IRC R307.1: 15 in from a water closet's centre to a side wall or fixture")
        for o2 in b["builtins"]:
            if o2 is it:
                continue
            if M.find(b, "walls", o2["wall"])["level"] != w["level"]:
                continue
            a, c = footprint(b, it), footprint(b, o2)
            if a.intersection(c).area > 0.5:
                z2a, z2b = o2["elev"], o2["elev"] + o2["h"]
                if min(z1, z2b) - max(z0, z2a) > 0.01:
                    add(f"clear of {o2['id']}", False, "they share the same space", "apart", f"{it['name']} and {o2['name']}")
        if it["kind"] == "hutch":
            add("hutch over the tank", it["elev"] >= 42 - 1e-6, M.feet_inches(it["elev"]), "3'-6\" or higher", "room to lift the tank lid")
    return out


def _room_of(b, it, w):
    """the room a built-in is in: the one it was given if its footprint is in it, else the room its footprint's middle is in"""
    c = footprint(b, it).centroid
    rooms = [r for r in b["rooms"] if r["level"] == w["level"]]
    given = next((r for r in rooms if r["id"] == it.get("room")), None)
    found = None
    for r in rooms:
        try:
            if M.room_polygon(b, r).buffer(1.0).contains(c):
                found = r
                break
        except ValueError:
            continue
    return found or given


def summary(b, it):
    cs = check(b, it)
    bad = [c for c in cs if not c["ok"]]
    return dict(id=it["id"], name=it["name"], kind=it["kind"], wall=it["wall"], at=it["at"], size=[it["w"], it["d"], it["h"]],
                checks=cs, ok=not bad, problems=[f"{c['check']}: {c['value']} (need {c['need']})" for c in bad],
                doors=door_layout(it), door_order=door_orders(b, it))
