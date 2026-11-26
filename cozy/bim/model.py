"""The building (Bois D'Arc Design BIM, 10-20): one JSON recipe, inches, Z up, plan X to the right and Y away from the front.

  levels    {id, name, elevation (top of the subfloor), height (floor to floor)}
  walls     {id, level, type, start [x, y], end [x, y], height, line}: `line` = "exterior" (the OUTSIDE face of the studs - the chalk
            line the plates are snapped to; the interior is on the LEFT going start -> end, so outside walls run counter-clockwise
            seen from above) or "center" (a partition's centre line). Layers come from the wall type, outside -> inside.
  openings  {id, wall, kind door|window, at (centre, along the wall from its start), width, height (the unit), sill (window), swing}
            - the rough opening is the unit plus the shop's allowance (door +2 / +2-1/2, window +1/2 / +1/2).
  floors    {id, level, kind framed|slab, boundary (default: the outline of the outside walls), layers}
  roofs     {id, level, kind gable|hip|shed, pitch (rise per 12), overhang (eaves), rake (gable ends), ridge x|y, layers, heel}
  stairs    {id, level, to (level) or rise, width, start [x, y], dir [dx, dy]} - risers / treads to IRC R311.7
  rooms     {id, level, name, seed [x, y] (any point inside) or boundary} - area from the inside faces of the drywall
  builtins  (cozy/bim/builtins.py) cabinets, the vanity, the hutch, placed against a wall

Corners: two outside walls that share a point meet square; the LONGER one runs through (its plates the full length) and the other
butts between (Joe: the long plates go down first). A wall that ends on another wall's inside face is a T (the host gets the backer).
Sizes: numbers are inches; text may be feet-inches (12', 12'-6", 3'6", 14 ft) or the shop's fractions (92-5/8, 3/4, 12 mm)."""
import copy
import math
import re

from ..units import parse as _parse_in

SCHEMA = 1
TOL = 1e-6

# ------------------------------------------------------------------------------------------------ sizes


def length(v):
    """inches from 140, '14\\'', '12\\'-6"', '3\\' 6"', '14 ft', '14 ft 6 in', '92-5/8', '3/4', '12 mm'"""
    if v is None:
        raise ValueError("a size is missing")
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower().replace("’", "'").replace("”", '"').replace("''", '"')
    m = re.fullmatch(r"(-)?\s*(\d+(?:\.\d+)?)\s*(?:'|ft|feet|foot)\s*-?\s*(?:(\d+(?:\.\d+)?(?:[- ]\d+/\d+)?|\d+/\d+)\s*(?:\"|in|inch|inches)?)?", s)
    if m:
        ft = float(m.group(2))
        inch = _parse_in(m.group(3)) if m.group(3) else 0.0
        v = ft * 12 + inch
        return -v if m.group(1) else v
    return _parse_in(s)


def feet_inches(v, den=16):
    """inches -> 12'-6 1/2" (the house drawings' way)"""
    from ..units import frac
    neg = v < 0
    v = abs(v)
    n = round(v * den) / den
    ft = int(n // 12)
    rest = n - ft * 12
    t = frac(rest, den).replace("-", " ")
    if ft and rest < 1 - 1e-9 and t != "0":                       # 3'-0 1/2", not 3'-1/2"
        t = "0 " + t
    out = f"{ft}'-{t}\"" if ft else f"{t}\""
    return "-" + out if neg else out


# ------------------------------------------------------------------------------------------------ the shop's assemblies

# Layers outside -> inside. `kind`: finish | sheathing | framing | insulation. Framing layers name their lumber (2x4 / 2x6).
WALL_TYPES = {
    "ext_2x6": dict(name="Exterior 2x6", layers=[
        dict(name="Siding", material="Fiber cement lap siding", thickness=0.3125, kind="finish"),
        dict(name="Sheathing", material="OSB 7/16", thickness=0.4375, kind="sheathing"),
        dict(name="Studs", material="SYP #2 2x6", thickness=5.5, kind="framing", lumber="2x6"),
        dict(name="Drywall", material="Gypsum board 1/2", thickness=0.5, kind="finish"),
    ]),
    "ext_2x4": dict(name="Exterior 2x4", layers=[
        dict(name="Siding", material="Fiber cement lap siding", thickness=0.3125, kind="finish"),
        dict(name="Sheathing", material="OSB 7/16", thickness=0.4375, kind="sheathing"),
        dict(name="Studs", material="SYP #2 2x4", thickness=3.5, kind="framing", lumber="2x4"),
        dict(name="Drywall", material="Gypsum board 1/2", thickness=0.5, kind="finish"),
    ]),
    "int_2x4": dict(name="Interior 2x4", layers=[
        dict(name="Drywall A", material="Gypsum board 1/2", thickness=0.5, kind="finish"),
        dict(name="Studs", material="SYP #2 2x4", thickness=3.5, kind="framing", lumber="2x4"),
        dict(name="Drywall B", material="Gypsum board 1/2", thickness=0.5, kind="finish"),
    ]),
    "int_2x6": dict(name="Interior 2x6 (plumbing wall)", layers=[
        dict(name="Drywall A", material="Gypsum board 1/2", thickness=0.5, kind="finish"),
        dict(name="Studs", material="SYP #2 2x6", thickness=5.5, kind="framing", lumber="2x6"),
        dict(name="Drywall B", material="Gypsum board 1/2", thickness=0.5, kind="finish"),
    ]),
}

FLOOR_TYPES = {
    "framed_2x10": dict(name="Framed floor, 2x10 joists", kind="framed", layers=[      # top -> bottom
        dict(name="Subfloor", material="Plywood 3/4 T&G", thickness=0.75, kind="sheathing"),
        dict(name="Joists", material="SYP #2 2x10", thickness=9.25, kind="framing", lumber="2x10"),
    ]),
    "slab_4": dict(name="Slab on grade, 4 in", kind="slab", layers=[
        dict(name="Slab", material="Concrete 3000 psi", thickness=4.0, kind="structure"),
    ]),
}

ROOF_TYPES = {
    "rafter_2x6": dict(name="2x6 rafters, shingles", layers=[                           # top -> bottom
        dict(name="Roofing", material="Asphalt shingles + underlayment", thickness=0.25, kind="finish"),
        dict(name="Roof sheathing", material="OSB 1/2", thickness=0.5, kind="sheathing"),
        dict(name="Rafters", material="SYP #2 2x6", thickness=5.5, kind="framing", lumber="2x6"),
    ]),
    "rafter_2x8": dict(name="2x8 rafters, shingles", layers=[
        dict(name="Roofing", material="Asphalt shingles + underlayment", thickness=0.25, kind="finish"),
        dict(name="Roof sheathing", material="OSB 1/2", thickness=0.5, kind="sheathing"),
        dict(name="Rafters", material="SYP #2 2x8", thickness=7.25, kind="framing", lumber="2x8"),
    ]),
}

# Rough-opening allowances over the unit (Joe to confirm against each maker's sheet): pre-hung door +2 wide, +2-1/2 tall over the
# subfloor; window +1/2 each way.
ROUGH = {"door": (2.0, 2.5), "window": (0.5, 0.5)}
DOOR_SWINGS = ("in-left", "in-right", "out-left", "out-right")
STD_WALL_HEIGHT = 97.125            # 92-5/8 precut studs + bottom plate + double top plate = 97-1/8 (an 8 ft ceiling)


# ------------------------------------------------------------------------------------------------ the recipe


def new_building(name, wall_height=STD_WALL_HEIGHT, elevation=0.0):
    return dict(schema=SCHEMA, kind="bim", name=name, units="in",
                wall_types=copy.deepcopy(WALL_TYPES), floor_types=copy.deepcopy(FLOOR_TYPES), roof_types=copy.deepcopy(ROOF_TYPES),
                levels=[dict(id="L1", name="Level 1", elevation=float(elevation), height=float(wall_height))],
                walls=[], openings=[], floors=[], roofs=[], stairs=[], rooms=[], builtins=[],
                framing=dict(spacing=16.0, double_top=True, blocking=[], studs_precut=True))


def _next(items, prefix):
    used = {i["id"] for i in items}
    n = 1
    while f"{prefix}{n}" in used:
        n += 1
    return f"{prefix}{n}"


def find(b, coll, oid):
    for it in b[coll]:
        if it["id"] == oid:
            return it
    raise KeyError(f"no {coll[:-1]} {oid!r} in {b['name']} (have {', '.join(i['id'] for i in b[coll]) or 'none'})")


def level(b, lid):
    return find(b, "levels", lid or b["levels"][0]["id"])


def add_level(b, name=None, elevation=None, height=STD_WALL_HEIGHT, lid=None):
    lid = lid or _next(b["levels"], "L")
    if elevation is None:
        top = b["levels"][-1]
        elevation = top["elevation"] + top["height"] + 10.0          # + a 2x10 floor (subfloor 3/4 + joists 9-1/4)
    b["levels"].append(dict(id=lid, name=name or f"Level {len(b['levels']) + 1}", elevation=length(elevation), height=length(height)))
    return lid


def add_wall(b, start, end, wtype="ext_2x6", lev=None, height=None, line=None, wid=None, bearing=None):
    if wtype not in b["wall_types"]:
        raise ValueError(f"wall type {wtype!r}: have {', '.join(b['wall_types'])}")
    L = level(b, lev)
    s = [length(start[0]), length(start[1])]
    e = [length(end[0]), length(end[1])]
    if math.hypot(e[0] - s[0], e[1] - s[1]) < 1.0:
        raise ValueError(f"a wall from {start} to {end} is too short")
    wid = wid or _next(b["walls"], "W")
    w = dict(id=wid, level=L["id"], type=wtype, start=s, end=e, height=length(height) if height is not None else L["height"],
             line=line or ("center" if wtype.startswith("int") else "exterior"))
    if bearing is not None:
        w["bearing"] = bool(bearing)
    b["walls"].append(w)
    return wid


def add_rect_walls(b, x0, y0, x1, y1, wtype="ext_2x6", lev=None, height=None):
    """four outside walls counter-clockwise (front, right, back, left) on the OUTSIDE of the studs - a 12' x 14' box is 12' x 14'
    to the outside of the framing"""
    x0, y0, x1, y1 = (length(v) for v in (x0, y0, x1, y1))
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return [add_wall(b, pts[i], pts[(i + 1) % 4], wtype, lev, height) for i in range(4)]


def add_opening(b, wall, kind, at, width, height, sill=None, swing=None, oid=None, name=None, unit=None):
    if kind not in ROUGH:
        raise ValueError(f"opening kind {kind!r}: door or window")
    w = find(b, "walls", wall)
    oid = oid or _next(b["openings"], "D" if kind == "door" else "WN")
    o = dict(id=oid, wall=w["id"], kind=kind, at=length(at), width=length(width), height=length(height),
             sill=0.0 if kind == "door" else length(sill if sill is not None else 36))
    if kind == "door":
        sw = swing or "in-left"
        if sw not in DOOR_SWINGS:
            raise ValueError(f"door swing {sw!r}: {', '.join(DOOR_SWINGS)}")
        o["swing"] = sw
    if name:
        o["name"] = name
    if unit:
        o["unit"] = unit
    b["openings"].append(o)
    return oid


def add_floor(b, lev=None, ftype="framed_2x10", boundary=None, fid=None):
    if ftype not in b["floor_types"]:
        raise ValueError(f"floor type {ftype!r}: have {', '.join(b['floor_types'])}")
    L = level(b, lev)
    fid = fid or _next(b["floors"], "F")
    f = dict(id=fid, level=L["id"], type=ftype)
    if boundary:
        f["boundary"] = [[length(x), length(y)] for x, y in boundary]
    b["floors"].append(f)
    return fid


def add_roof(b, kind="gable", pitch=6.0, overhang=12.0, rake=None, ridge=None, rtype="rafter_2x6", lev=None, heel=0.0, rid=None):
    if kind not in ("gable", "hip", "shed"):
        raise ValueError(f"roof kind {kind!r}: gable, hip or shed")
    if rtype not in b["roof_types"]:
        raise ValueError(f"roof type {rtype!r}: have {', '.join(b['roof_types'])}")
    p = float(pitch)
    if not 0.5 <= p <= 24:
        raise ValueError(f"pitch {pitch}/12: between 1/2 and 24 in 12")
    L = level(b, lev)
    rid = rid or _next(b["roofs"], "R")
    x0, y0, x1, y1 = footprint(b, L["id"])
    r = dict(id=rid, level=L["id"], kind=kind, pitch=p, overhang=length(overhang), rake=length(rake if rake is not None else overhang),
             ridge=ridge or ("x" if (x1 - x0) >= (y1 - y0) else "y"), type=rtype, heel=length(heel))
    b["roofs"].append(r)
    return rid


def add_room(b, name, seed=None, boundary=None, lev=None, rid=None, finish=None):
    L = level(b, lev)
    rid = rid or _next(b["rooms"], "RM")
    r = dict(id=rid, level=L["id"], name=name)
    if boundary:
        r["boundary"] = [[length(x), length(y)] for x, y in boundary]
    elif seed is not None:
        r["seed"] = [length(seed[0]), length(seed[1])]
    else:
        raise ValueError("a room needs a seed point inside it or its boundary")
    if finish:
        r["finish"] = finish
    b["rooms"].append(r)
    return rid


def add_stairs(b, start, direction=(1, 0), width=36.0, lev=None, to=None, rise=None, sid=None, name=None):
    L = level(b, lev)
    if rise is None:
        if to is None:
            raise ValueError("stairs need the level they reach (to) or their total rise")
        rise = level(b, to)["elevation"] - L["elevation"]
    sid = sid or _next(b["stairs"], "ST")
    d = [float(direction[0]), float(direction[1])]
    n = math.hypot(*d)
    if n < TOL:
        raise ValueError("stairs direction is zero")
    s = dict(id=sid, level=L["id"], start=[length(start[0]), length(start[1])], dir=[d[0] / n, d[1] / n], width=length(width),
             rise=length(rise))
    if to:
        s["to"] = to
    if name:
        s["name"] = name
    s.update(stair_calc(s["rise"], s["width"]))
    b["stairs"].append(s)
    return sid


def remove(b, coll, oid):
    it = find(b, coll, oid)
    b[coll].remove(it)
    if coll == "walls":
        b["openings"] = [o for o in b["openings"] if o["wall"] != oid]
        b["builtins"] = [o for o in b["builtins"] if o.get("wall") != oid]
    return it


# ------------------------------------------------------------------------------------------------ walls in their own frame


def layers(b, w):
    return b["wall_types"][w["type"]]["layers"]


def framing_layer(b, w):
    for i, l in enumerate(layers(b, w)):
        if l["kind"] == "framing":
            return i, l
    raise ValueError(f"wall type {w['type']} has no framing layer")


def _depths(b, w):
    """each layer's (d0, d1) across the wall: 0 = the reference line, + = toward the inside (the left going start -> end)"""
    ls = layers(b, w)
    fi, fl = framing_layer(b, w)
    if w.get("line", "exterior") == "exterior":
        d = -sum(l["thickness"] for l in ls[:fi])
    else:
        d = -(sum(l["thickness"] for l in ls[:fi]) + fl["thickness"] / 2)
    out = []
    for l in ls:
        out.append((d, d + l["thickness"]))
        d += l["thickness"]
    return out


def frame(b, w):
    """origin (the start), u along the wall, n toward its inside (left), L on the reference line"""
    sx, sy = w["start"]
    ex, ey = w["end"]
    L = math.hypot(ex - sx, ey - sy)
    u = ((ex - sx) / L, (ey - sy) / L)
    n = (-u[1], u[0])
    return dict(o=(sx, sy), u=u, n=n, L=L)


def to_world(fr, s, d):
    return (fr["o"][0] + fr["u"][0] * s + fr["n"][0] * d, fr["o"][1] + fr["u"][1] * s + fr["n"][1] * d)


def to_wall(fr, x, y):
    dx, dy = x - fr["o"][0], y - fr["o"][1]
    return (dx * fr["u"][0] + dy * fr["u"][1], dx * fr["n"][0] + dy * fr["n"][1])


def _same(p, q, tol=0.01):
    return abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol


def framing_depth(b, w):
    i, _ = framing_layer(b, w)
    return _depths(b, w)[i]


def ends(b, w):
    """what happens at each end: {"start": {...}, "end": {...}}, each one of
       free                         nothing there
       through   (other)            this wall runs past the corner; the other butts against it
       butt      (other, cut)       this wall stops at the other's inside framing face (cut = how far in from the line)
       tee       (host, cut)        this partition ends on the host's inside face"""
    out = {}
    walls = [x for x in b["walls"] if x["level"] == w["level"]]
    fr = frame(b, w)
    for key, p in (("start", w["start"]), ("end", w["end"])):
        info = dict(kind="free")
        for o in walls:
            if o is w:
                continue
            if _same(p, o["start"]) or _same(p, o["end"]):
                ofr = frame(b, o)
                dot = fr["u"][0] * ofr["u"][0] + fr["u"][1] * ofr["u"][1]
                if abs(dot) > 0.01:
                    # straight on (a long wall drawn in pieces) = it simply continues; any other angle = an angled corner, left as two
                    # plain ends (validate() lists it: the framing there is not worked out yet)
                    ang = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
                    info = dict(kind="inline" if abs(dot) > 0.9999 else "angled", other=o["id"], angle=round(ang, 1))
                    break
                mine = (fr["L"], -b["walls"].index(w))
                theirs = (ofr["L"], -b["walls"].index(o))
                if w.get(f"{key}_end") in ("through", "butt"):
                    me_through = w[f"{key}_end"] == "through"
                else:
                    me_through = mine > theirs
                # which way the outline turns here: left (an outside corner of a counter-clockwise outline) or right (an inside one)
                a_u, b_u = (fr["u"], ofr["u"]) if key == "end" else (ofr["u"], fr["u"])
                convex = (a_u[0] * b_u[1] - a_u[1] * b_u[0]) > 0
                if me_through:
                    info = dict(kind="through", other=o["id"], convex=convex)
                else:
                    info = dict(kind="butt", other=o["id"], cut=framing_depth(b, o)[1], convex=convex)
                break
            # a tee: this wall's end lies on the other's inside face
            ofr = frame(b, o)
            s, d = to_wall(ofr, *p)
            od0, od1 = framing_depth(b, o)
            dpth = _depths(b, o)
            inside = dpth[-1][1]
            if -0.01 < s < ofr["L"] + 0.01 and (abs(d - od1) < 0.6 or abs(d - inside) < 0.6 or abs(d - od0) < 0.6) and w.get("line") == "center":
                info = dict(kind="tee", host=o["id"], at=s, d=d)
                break
        out[key] = info
    return out


def layer_spans(b, w):
    """per layer: (s0, s1, d0, d1) along / across the wall, corners resolved (no two walls' layers overlap)"""
    fr = frame(b, w)
    L = fr["L"]
    dp = _depths(b, w)
    fi, _ = framing_layer(b, w)
    E = ends(b, w)
    out = []
    for i, (d0, d1) in enumerate(dp):
        s0, s1 = 0.0, L
        for key in ("start", "end"):
            e = E[key]
            sign = 1 if key == "start" else -1
            if e["kind"] in ("free", "inline", "angled"):
                continue
            o = find(b, "walls", e.get("other") or e.get("host"))
            odp = _depths(b, o)
            ofi, _ = framing_layer(b, o)
            o_ext = -odp[0][0] if odp[0][0] < 0 else 0.0                 # the other wall's outside layers' thickness
            o_fr0, o_fr1 = odp[ofi]
            o_in = odp[-1][1]                                            # its inside finish face
            convex = e.get("convex", True)
            if e["kind"] == "through" and convex:
                if i < fi:                                               # siding / sheathing wrap the corner
                    delta = -o_ext
                elif i == fi:
                    delta = 0.0
                else:                                                    # drywall stops at the other wall's drywall face
                    delta = o_in
            elif e["kind"] == "through":                                 # an inside corner: framing + drywall run on past it
                if i < fi:
                    delta = 0.0
                elif i == fi:
                    delta = -o_fr1
                else:
                    delta = -o_in
            elif e["kind"] == "butt" and convex:
                if i < fi:
                    delta = 0.0
                elif i == fi:
                    delta = o_fr1
                else:
                    delta = o_fr1
            elif e["kind"] == "butt":                                    # an inside corner, the butting side
                if i < fi:                                               # siding stops at the through wall's siding
                    delta = o_ext
                elif i == fi:
                    delta = 0.0
                else:
                    delta = -o_fr1
            else:                                                        # tee: the partition stops at the host's faces
                delta = (o_fr1 if i == fi else o_in) - e["d"]
            if key == "start":
                s0 = 0.0 + delta
            else:
                s1 = L - delta
        out.append((s0, s1, d0, d1))
    return out


def opening_rough(b, o):
    """(s0, s1, z0, z1) of the rough opening along the wall and above the level"""
    aw, ah = ROUGH[o["kind"]]
    W = o["width"] + aw
    if o["kind"] == "door":
        z0 = 0.0
        z1 = o["height"] + ah
    else:
        z0 = o["sill"] - ah / 2
        z1 = o["sill"] + o["height"] + ah / 2
    return (o["at"] - W / 2, o["at"] + W / 2, z0, z1)


def head_height(o):
    return (o["sill"] if o["kind"] == "window" else 0.0) + o["height"]


# ------------------------------------------------------------------------------------------------ outline, roofs, rooms


def outside_walls(b, lev):
    return [w for w in b["walls"] if w["level"] == lev and w.get("line", "exterior") == "exterior"]


def footprint(b, lev):
    """(x0, y0, x1, y1) of the outside face of the framing"""
    ws = outside_walls(b, lev)
    if not ws:
        raise ValueError("draw the outside walls first")
    xs = [p[0] for w in ws for p in (w["start"], w["end"])]
    ys = [p[1] for w in ws for p in (w["start"], w["end"])]
    return min(xs), min(ys), max(xs), max(ys)


def outline(b, lev):
    """the outside-of-framing polygon (shapely) of a level's outside walls"""
    from shapely.geometry import Polygon
    ws = outside_walls(b, lev)
    if not ws:
        raise ValueError("draw the outside walls first")
    pts = [tuple(ws[0]["start"])]
    left = ws[:]
    cur = ws[0]
    left.remove(cur)
    pts.append(tuple(cur["end"]))
    while left:
        nxt = next((w for w in left if _same(w["start"], pts[-1])), None)
        if nxt is None:
            break
        left.remove(nxt)
        pts.append(tuple(nxt["end"]))
    poly = Polygon(pts)
    if not poly.is_valid or poly.area < 1:
        x0, y0, x1, y1 = footprint(b, lev)
        from shapely.geometry import box
        poly = box(x0, y0, x1, y1)
    return poly


def roof_frame(b, r):
    """the numbers every roof drawing / prism uses"""
    L = level(b, r["level"])
    ws = [w for w in outside_walls(b, r["level"])]
    plate = L["elevation"] + max(w["height"] for w in ws)
    x0, y0, x1, y1 = footprint(b, r["level"])
    rt = b["roof_types"][r["type"]]
    T = sum(l["thickness"] for l in rt["layers"])
    slope = r["pitch"] / 12.0
    th = math.atan(slope)
    return dict(plate=plate, base=plate + r.get("heel", 0.0), x0=x0, y0=y0, x1=x1, y1=y1, T=T, slope=slope, theta=th,
                vT=T / math.cos(th), oh=r["overhang"], rake=r["rake"])


def roof_underside(b, r, x, y, rf=None):
    """the roof's underside height above (x, y) (inside the footprint the wall line is the eave line)"""
    rf = rf or roof_frame(b, r)
    s = rf["slope"]
    if r["kind"] == "gable":
        if r["ridge"] == "x":
            run = (rf["y1"] - rf["y0"]) / 2
            return rf["base"] + s * (run - abs(y - (rf["y0"] + rf["y1"]) / 2))
        run = (rf["x1"] - rf["x0"]) / 2
        return rf["base"] + s * (run - abs(x - (rf["x0"] + rf["x1"]) / 2))
    if r["kind"] == "shed":
        if r["ridge"] == "x":                                   # the slope rises from the front (y0) to the back (y1)
            return rf["base"] + s * (y - rf["y0"])
        return rf["base"] + s * (x - rf["x0"])
    d = min(x - rf["x0"], rf["x1"] - x, y - rf["y0"], rf["y1"] - y)
    return rf["base"] + s * d


def ridge_height(b, r):
    rf = roof_frame(b, r)
    if r["kind"] == "gable":
        run = ((rf["y1"] - rf["y0"]) if r["ridge"] == "x" else (rf["x1"] - rf["x0"])) / 2
    elif r["kind"] == "shed":
        run = (rf["y1"] - rf["y0"]) if r["ridge"] == "x" else (rf["x1"] - rf["x0"])
    else:
        run = min(rf["x1"] - rf["x0"], rf["y1"] - rf["y0"]) / 2
    return rf["base"] + rf["slope"] * run + rf["vT"]


def wall_footprints(b, lev):
    """each wall's plan rectangle over all its layers (shapely), corners resolved"""
    from shapely.geometry import Polygon
    out = {}
    for w in b["walls"]:
        if w["level"] != lev:
            continue
        fr = frame(b, w)
        polys = []
        for s0, s1, d0, d1 in layer_spans(b, w):
            polys.append(Polygon([to_world(fr, s0, d0), to_world(fr, s1, d0), to_world(fr, s1, d1), to_world(fr, s0, d1)]))
        from shapely.ops import unary_union
        out[w["id"]] = unary_union(polys)
    return out


def room_polygon(b, room):
    from shapely.geometry import Point, Polygon
    from shapely.ops import unary_union
    if room.get("boundary"):
        return Polygon(room["boundary"])
    walls = unary_union(list(wall_footprints(b, room["level"]).values())).buffer(0.001, join_style=2)
    holes = []
    geoms = getattr(walls, "geoms", [walls])
    for g in geoms:
        holes += [Polygon(i.coords) for i in g.interiors]
    p = Point(*room["seed"])
    fp = Polygon(room["footprint"]) if room.get("footprint") else None    # an imported space's own outline
    for h in holes:
        if h.contains(p):
            # the walls' hole is the exact drywall outline - unless it is a different room (an architect's walls rarely close
            # round each space, so the hole can be the whole floor): then the space's own outline wins
            if fp is None or abs(h.area - fp.area) <= 0.1 * fp.area:
                return h.buffer(0.001, join_style=2)
            break
    if fp is not None:
        return fp
    raise ValueError(f"room {room['name']}: its seed {room['seed']} is not inside a closed set of walls")


def room_info(b, room):
    poly = room_polygon(b, room)
    L = level(b, room["level"])
    ceiling = min((w["height"] for w in b["walls"] if w["level"] == room["level"]), default=L["height"])
    return dict(id=room["id"], name=room["name"], level=room["level"], area_in2=poly.area, area_ft2=round(poly.area / 144.0, 2),
                perimeter_in=poly.length, perimeter_ft=round(poly.length / 12.0, 2), ceiling_in=ceiling, ceiling=feet_inches(ceiling),
                bounds=list(poly.bounds), polygon=[list(map(float, c)) for c in poly.exterior.coords][:-1], finish=room.get("finish", ""))


# ------------------------------------------------------------------------------------------------ stairs to code (IRC R311.7)

MAX_RISER = 7.75                 # R311.7.5.1 max 7-3/4
MIN_TREAD = 10.0                 # R311.7.5.2 min 10 (nose to nose)
MIN_WIDTH = 36.0                 # R311.7.1 min 36 clear above the handrail height
MIN_HEADROOM = 80.0              # R311.7.2 6'-8"
NOSING = 1.0                     # R311.7.5.3 3/4 .. 1-1/4 where the tread is under 11


def stair_calc(rise, width=36.0, target_riser=7.5):
    """risers / treads for a total rise: the fewest risers at or under 7-3/4 (and near `target_riser`), treads from 2R + T = 25
    (the comfort rule) never under 10; the checks against the code"""
    rise = float(rise)
    if rise <= 0:
        raise ValueError("the stairs must rise")
    n = max(math.ceil(rise / MAX_RISER - 1e-9), round(rise / target_riser))
    R = rise / n
    T = max(MIN_TREAD, round((25.0 - 2 * R) * 8) / 8)
    treads = n - 1
    run = treads * T
    checks = [
        dict(rule="R311.7.5.1 riser at most 7-3/4", ok=R <= MAX_RISER + 1e-9, value=round(R, 4)),
        dict(rule="R311.7.5.2 tread at least 10", ok=T >= MIN_TREAD - 1e-9, value=T),
        dict(rule="R311.7.1 width at least 36", ok=width >= MIN_WIDTH - 1e-9, value=width),
        dict(rule="R311.7.8 handrail 34 to 38 above the nosings (4 or more risers)", ok=True, value="needed" if n >= 4 else "not needed"),
    ]
    stringer = math.hypot(run + T, rise)                 # one tread's worth past the last riser for the top cut + seat
    return dict(risers=n, riser=round(R, 4), treads=treads, tread=T, run=round(run, 4), nosing=NOSING if T < 11 else 0.0,
                stringers=2 + int(width > 36 + 1e-9) + int(width > 48), stringer_len=round(stringer, 2),
                angle_deg=round(math.degrees(math.atan2(R, T)), 1), checks=checks, ok=all(c["ok"] for c in checks))


# ------------------------------------------------------------------------------------------------ checks


def validate(b):
    """problems that would make the framing, the views or the IFC wrong (an empty list = good)"""
    out = []
    lids = {l["id"] for l in b["levels"]}
    for w in b["walls"]:
        if w["level"] not in lids:
            out.append(f"{w['id']}: level {w['level']} is missing")
        try:
            for key, e in ends(b, w).items():
                if e["kind"] == "angled" and w["id"] < e["other"]:
                    out.append(f"walls {w['id']} and {e['other']} meet at {e['angle']:g} deg - angled corners are drawn as two plain ends; "
                               f"their framing and trim at that corner are not worked out yet")
        except ValueError as e:
            out.append(str(e))
    for o in b["openings"]:
        try:
            w = find(b, "walls", o["wall"])
        except KeyError as e:
            out.append(str(e))
            continue
        if o["kind"] == "window" and o["sill"] < 6.0:
            out.append(f"{o['id']}: a window sill under 6 in leaves no room for its rough sill and cripples - make it a door")
    from . import framing as FR
    for w in b["walls"]:
        try:
            out += FR.opening_problems(b, w)
        except ValueError as e:
            out.append(str(e))
    for s in b["stairs"]:
        if not s.get("ok", True):
            out.append(f"{s['id']}: " + "; ".join(c["rule"] for c in s["checks"] if not c["ok"]))
    return out


def summary(b):
    rooms = []
    for r in b["rooms"]:
        try:
            ri = room_info(b, r)
            rooms.append(dict(id=r["id"], name=r["name"], area_ft2=ri["area_ft2"]))
        except ValueError as e:
            rooms.append(dict(id=r["id"], name=r["name"], error=str(e)))
    return dict(name=b["name"], levels=len(b["levels"]), walls=len(b["walls"]), doors=sum(o["kind"] == "door" for o in b["openings"]),
                windows=sum(o["kind"] == "window" for o in b["openings"]), floors=len(b["floors"]), roofs=len(b["roofs"]),
                stairs=len(b["stairs"]), rooms=rooms, builtins=len(b["builtins"]), problems=validate(b))
