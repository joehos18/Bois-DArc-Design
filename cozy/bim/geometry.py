"""Every BIM element as PRISMS - the one shape the window, the views and IFC all read (10-20).

A prism = an outline (with holes) in a plane, pushed along that plane's normal:

    {"origin": [x, y, z], "u": [..], "v": [..], "n": [..], "outer": [[a, b], ..], "holes": [[[a, b], ..], ..], "depth": d}

    every point = origin + a u + b v + t n, 0 <= t <= depth; u, v, n are unit vectors with n = u x v (right-handed), so IFC's
    IfcExtrudedAreaSolid is origin + (Axis n, RefDirection u) + the outline + depth along +Z.

An element = {"id", "kind", "of" (its wall / roof / ...), "name", "material", "ifc" (its IFC class), "solids": [{"op", "prism"}]}:
the solids apply in order - "new" starts it, "intersect" keeps what is inside the next prism too (a hip roof's facet = its slab cut
by the facet's plan outline). Inches, Z up."""
import math

from . import model as M

UP = (0.0, 0.0, 1.0)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def prism(origin, u, v, outer, depth, holes=None):
    u = tuple(float(c) for c in u)
    v = tuple(float(c) for c in v)
    n = _cross(u, v)
    return dict(origin=[float(c) for c in origin], u=list(u), v=list(v), n=list(n), outer=[[float(a), float(b)] for a, b in outer],
                holes=[[[float(a), float(b)] for a, b in h] for h in (holes or [])], depth=float(depth))


def box(lo, size):
    """an axis-aligned box: lo corner + (dx, dy, dz)"""
    x, y, z = lo
    dx, dy, dz = size
    return prism((x, y, z), (1, 0, 0), (0, 1, 0), [(0, 0), (dx, 0), (dx, dy), (0, dy)], dz)


def rect(a0, a1, b0, b1):
    return [(a0, b0), (a1, b0), (a1, b1), (a0, b1)]


def point(P, a, b, t=0.0):
    o, u, v, n = P["origin"], P["u"], P["v"], P["n"]
    return [o[i] + a * u[i] + b * v[i] + t * n[i] for i in range(3)]


def corners(P):
    """the outline's points at both ends of the push (bottom ring, top ring)"""
    return [point(P, a, b, 0.0) for a, b in P["outer"]], [point(P, a, b, P["depth"]) for a, b in P["outer"]]


def as_box(P, tol=1e-7):
    """(lo, size) when the prism is an axis-aligned box with no holes, else None"""
    if P["holes"] or len(P["outer"]) != 4:
        return None
    pts = [p for ring in corners(P) for p in ring]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    for p in pts:
        for i in range(3):
            if min(abs(p[i] - lo[i]), abs(p[i] - hi[i])) > tol:
                return None
    vol = abs(_area(P["outer"])) * P["depth"]
    if abs(vol - (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])) > 1e-6 * max(1.0, vol):
        return None
    return lo, [hi[i] - lo[i] for i in range(3)]


def _area(poly):
    a = 0.0
    for i in range(len(poly)):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % len(poly)]
        a += x0 * y1 - x1 * y0
    return a / 2


def volume(P):
    return (abs(_area(P["outer"])) - sum(abs(_area(h)) for h in P["holes"])) * P["depth"]


def bounds(P):
    pts = [p for ring in corners(P) for p in ring]
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]


def _el(eid, kind, of, name, material, ifc, solids, **kw):
    d = dict(id=eid, kind=kind, of=of, name=name, material=material, ifc=ifc, solids=solids)
    d.update(kw)
    return d


# ------------------------------------------------------------------------------------------------ walls


def _floor_depth(b, lev):
    for f in b["floors"]:
        if f["level"] == lev:
            return sum(l["thickness"] for l in b["floor_types"][f["type"]]["layers"])
    return 0.0


def wall_elements(b, w, framed=False):
    """one element per layer (siding, sheathing, studs, drywall), the rough openings cut through all of them; framed=True leaves the
    stud layer out (framing.py's members take its place)"""
    fr = M.frame(b, w)
    L = M.level(b, w["level"])
    u = (fr["u"][0], fr["u"][1], 0.0)
    fi, _ = M.framing_layer(b, w)
    fd = _floor_depth(b, w["level"])
    out = []
    holes_rough = [M.opening_rough(b, o) for o in b["openings"] if o["wall"] == w["id"]]
    for i, ((s0, s1, d0, d1), lay) in enumerate(zip(M.layer_spans(b, w), M.layers(b, w))):
        if framed and i == fi:
            continue
        z0 = -fd if (i < fi and w.get("line", "exterior") == "exterior") else 0.0       # siding + sheathing lap the rim joist
        x, y = M.to_world(fr, 0.0, d1)                       # the layer's inside face; n = u x up points OUT of the wall
        holes = []
        for a0, a1, h0, h1 in holes_rough:
            a0c, a1c = max(a0, s0 + 0.01), min(a1, s1 - 0.01)
            hz0 = max(h0, z0 + 0.01) if h0 > z0 + 0.01 else None
            if a1c <= a0c:
                continue
            if hz0 is None:                                  # a door: the opening runs out the bottom of the layer - notch it
                continue
            holes.append(rect(a0c, a1c, hz0, h1))
        outer = rect(s0, s1, z0, w["height"])
        notches = [(a0, a1, h1) for a0, a1, h0, h1 in holes_rough if h0 <= z0 + 0.01]
        if notches:
            outer = _notched(s0, s1, z0, w["height"], notches)
        P = prism((x, y, L["elevation"]), u, UP, outer, d1 - d0, holes)
        out.append(_el(f"{w['id']}/{lay['name']}", "wall_layer", w["id"], f"{w['id']} {lay['name']}", lay["material"], "IfcWall",
                       [dict(op="new", prism=P)], layer=lay["name"], layer_kind=lay["kind"], index=i))
    return out


def _notched(s0, s1, z0, z1, notches):
    """a wall layer's outline with door openings notched up from its bottom"""
    pts = [(s0, z0)]
    for a0, a1, top in sorted(notches):
        a0, a1 = max(a0, s0), min(a1, s1)
        if a1 <= a0:
            continue
        pts += [(a0, z0), (a0, top), (a1, top), (a1, z0)]
    pts += [(s1, z0), (s1, z1), (s0, z1)]
    clean = []
    for p in pts:
        if not clean or abs(clean[-1][0] - p[0]) > 1e-9 or abs(clean[-1][1] - p[1]) > 1e-9:
            clean.append(p)
    if len(clean) > 1 and abs(clean[0][0] - clean[-1][0]) < 1e-9 and abs(clean[0][1] - clean[-1][1]) < 1e-9:
        clean.pop()
    return clean


def gable_infill(b, w, framed=False):
    """the wall above its plates up to the roof's underside (gable ends, a shed's high wall and sides) - the outside layers and the
    studs' band (an attic gets no drywall); framed=True leaves the studs' band to framing.py's gable studs"""
    out = []
    if w.get("line", "exterior") != "exterior":
        return out
    for r in b["roofs"]:
        if r["level"] != w["level"]:
            continue
        rf = M.roof_frame(b, r)
        fr = M.frame(b, w)
        L = M.level(b, w["level"])
        top = L["elevation"] + w["height"]
        u = (fr["u"][0], fr["u"][1], 0.0)
        spans = M.layer_spans(b, w)
        lays = M.layers(b, w)
        fi, _ = M.framing_layer(b, w)
        for i, ((s0, s1, d0, d1), lay) in enumerate(zip(spans, lays)):
            if i > fi or (framed and i == fi):
                continue
            ss = sorted({s0, s1} | set(_breaks(b, r, rf, fr, s0, s1)))
            zs = [min(M.roof_underside(b, r, *M.to_world(fr, s, d0), rf=rf), M.roof_underside(b, r, *M.to_world(fr, s, d1), rf=rf)) - top
                  for s in ss]
            if max(zs) < 0.5:
                continue
            outer = [(s0, 0.0), (s1, 0.0)] + [(s, max(z, 0.0)) for s, z in reversed(list(zip(ss, zs)))]
            outer = [p for k, p in enumerate(outer) if k == 0 or p != outer[k - 1]]
            if outer[-1] == outer[0]:
                outer.pop()
            x, y = M.to_world(fr, 0.0, d1)
            P = prism((x, y, top), u, UP, outer, d1 - d0)
            out.append(_el(f"{w['id']}/{lay['name']}/gable", "gable_infill", w["id"], f"{w['id']} {lay['name']} (gable)", lay["material"],
                           "IfcWall", [dict(op="new", prism=P)], layer=lay["name"], layer_kind=lay["kind"], index=i, roof=r["id"]))
    return out


def _breaks(b, r, rf, fr, s0, s1):
    """where along the wall the roof's underside bends (the ridge line crossing it)"""
    out = []
    if r["kind"] == "gable":
        if r["ridge"] == "x":
            ym = (rf["y0"] + rf["y1"]) / 2
            if abs(fr["u"][1]) > 1e-9:
                s = (ym - fr["o"][1]) / fr["u"][1]
                out.append(s)
        else:
            xm = (rf["x0"] + rf["x1"]) / 2
            if abs(fr["u"][0]) > 1e-9:
                s = (xm - fr["o"][0]) / fr["u"][0]
                out.append(s)
    return [s for s in out if s0 < s < s1]


# ------------------------------------------------------------------------------------------------ openings (the units)


def opening_elements(b, o):
    w = M.find(b, "walls", o["wall"])
    fr = M.frame(b, w)
    L = M.level(b, w["level"])
    u = (fr["u"][0], fr["u"][1], 0.0)
    spans = M.layer_spans(b, w)
    fi, _ = M.framing_layer(b, w)
    d_out = spans[0][2]
    d_in = spans[-1][3]
    ue = o["width"]
    z0 = o["sill"]
    out = []
    jamb = 0.75
    a0, a1 = o["at"] - ue / 2, o["at"] + ue / 2
    x, y = M.to_world(fr, 0.0, d_in)
    if o["kind"] == "door":
        # the U-shaped frame as an outline (bottom open: no sill on an inside door)
        fo = [(a0 - jamb, 0.0), (a0, 0.0), (a0, o["height"]), (a1, o["height"]), (a1, 0.0), (a1 + jamb, 0.0), (a1 + jamb, o["height"] + jamb),
              (a0 - jamb, o["height"] + jamb)]
        out.append(_el(f"{o['id']}/frame", "door_frame", o["id"], f"{o['id']} frame", "Pine jamb", "IfcDoor",
                       [dict(op="new", prism=prism((x, y, L["elevation"]), u, UP, fo, d_in - d_out))]))
        leaf_t = 1.75
        inside = o.get("swing", "in-left").startswith("in")
        d0 = (spans[fi][3] - leaf_t) if inside else spans[fi][2]
        xl, yl = M.to_world(fr, 0.0, d0 + leaf_t)
        out.append(_el(f"{o['id']}/leaf", "door_leaf", o["id"], f"{o['id']} door", "Solid pine panel door", "IfcDoor",
                       [dict(op="new", prism=prism((xl, yl, L["elevation"]), u, UP, rect(a0 + 0.125, a1 - 0.125, 0.5, o["height"] - 0.125), leaf_t))]))
    else:
        out.append(_el(f"{o['id']}/frame", "window_frame", o["id"], f"{o['id']} frame", "Vinyl window frame", "IfcWindow",
                       [dict(op="new", prism=prism((x, y, L["elevation"]), u, UP, rect(a0, a1, z0, z0 + o["height"]), d_in - d_out,
                                                   [rect(a0 + 2, a1 - 2, z0 + 2, z0 + o["height"] - 2)]))]))
        dm = (spans[fi][2] + spans[fi][3]) / 2
        xg, yg = M.to_world(fr, 0.0, dm + 0.375)
        out.append(_el(f"{o['id']}/glass", "window_glass", o["id"], f"{o['id']} glass", "Insulated glass", "IfcWindow",
                       [dict(op="new", prism=prism((xg, yg, L["elevation"]), u, UP, rect(a0 + 2, a1 - 2, z0 + 2, z0 + o["height"] - 2), 0.75))]))
    return out


# ------------------------------------------------------------------------------------------------ floors


def floor_elements(b, f, framed=False):
    L = M.level(b, f["level"])
    if f.get("boundary"):
        poly = f["boundary"]
    else:
        ol = M.outline(b, f["level"])
        poly = [list(c) for c in ol.exterior.coords][:-1]
    z = L["elevation"]
    out = []
    for i, lay in enumerate(b["floor_types"][f["type"]]["layers"]):
        z -= lay["thickness"]
        if framed and lay["kind"] == "framing":
            continue
        P = prism((0.0, 0.0, z), (1, 0, 0), (0, 1, 0), poly, lay["thickness"])
        out.append(_el(f"{f['id']}/{lay['name']}", "floor_layer", f["id"], f"{f['id']} {lay['name']}", lay["material"], "IfcSlab",
                       [dict(op="new", prism=P)], layer=lay["name"], layer_kind=lay["kind"], index=i))
    return out


# ------------------------------------------------------------------------------------------------ roofs


def _slab_section(base, slope, vT, a_eave, a_from, a_to, rising=1):
    """a slope's cross-section (a = across the eave, b = height): underside base + slope (a - a_from) going `rising`"""
    def zu(a):
        return base + slope * ((a - a_from) if rising > 0 else (a_from - a))
    a0, a1 = sorted((a_eave, a_to))
    return [(a0, zu(a0)), (a1, zu(a1)), (a1, zu(a1) + vT), (a0, zu(a0) + vT)]


def roof_elements(b, r, framed=False):
    """the roof as one slab per slope (all its layers together: roofing + sheathing + rafters), plumb-cut at the eaves and ridge;
    framed=True (gable / shed) leaves the rafters' band to framing.py's rafters: the slab is the roofing + sheathing on top of them"""
    rf = M.roof_frame(b, r)
    x0, y0, x1, y1 = rf["x0"], rf["y0"], rf["x1"], rf["y1"]
    oh, rk, s, vT, base = rf["oh"], rf["rake"], rf["slope"], rf["vT"], rf["base"]
    lays = b["roof_types"][r["type"]]["layers"]
    mat = " + ".join(l["material"] for l in lays)
    if framed and r["kind"] != "hip":
        rafters = sum(l["thickness"] for l in lays if l["kind"] == "framing") / math.cos(rf["theta"])
        base, vT = base + rafters, vT - rafters
        mat = " + ".join(l["material"] for l in lays if l["kind"] != "framing")
    out = []

    def along_x(sec, xa, xb):         # cross-section in (y, z), pushed along +x
        return prism((xa, 0.0, 0.0), (0, 1, 0), (0, 0, 1), sec, xb - xa)

    def along_y(sec, ya, yb):         # cross-section in (z, x)? keep (x, z): u = -y? -> use u = (1,0,0), v = up, n = -y: push from yb down
        return prism((0.0, yb, 0.0), (1, 0, 0), (0, 0, 1), sec, yb - ya)

    if r["kind"] == "gable":
        if r["ridge"] == "x":
            ym = (y0 + y1) / 2
            secs = [("front", _slab_section(base, s, vT, y0 - oh, y0, ym, 1)), ("back", _slab_section(base, s, vT, y1 + oh, y1, ym, -1))]
            for nm, sec in secs:
                out.append(_el(f"{r['id']}/{nm}", "roof_slab", r["id"], f"{r['id']} {nm} slope", mat, "IfcRoof",
                               [dict(op="new", prism=along_x(sec, x0 - rk, x1 + rk))], slope=nm))
        else:
            xm = (x0 + x1) / 2
            secs = [("left", _slab_section(base, s, vT, x0 - oh, x0, xm, 1)), ("right", _slab_section(base, s, vT, x1 + oh, x1, xm, -1))]
            for nm, sec in secs:
                out.append(_el(f"{r['id']}/{nm}", "roof_slab", r["id"], f"{r['id']} {nm} slope", mat, "IfcRoof",
                               [dict(op="new", prism=along_y(sec, y0 - rk, y1 + rk))], slope=nm))
    elif r["kind"] == "shed":
        if r["ridge"] == "x":
            sec = _slab_section(base, s, vT, y0 - oh, y0, y1 + oh, 1)
            out.append(_el(f"{r['id']}/slope", "roof_slab", r["id"], f"{r['id']} slope", mat, "IfcRoof",
                           [dict(op="new", prism=along_x(sec, x0 - rk, x1 + rk))], slope="shed"))
        else:
            sec = _slab_section(base, s, vT, x0 - oh, x0, x1 + oh, 1)
            out.append(_el(f"{r['id']}/slope", "roof_slab", r["id"], f"{r['id']} slope", mat, "IfcRoof",
                           [dict(op="new", prism=along_y(sec, y0 - rk, y1 + rk))], slope="shed"))
    else:                              # hip: four facets, each its slope's slab cut by the facet's outline in plan
        run = min(x1 - x0, y1 - y0) / 2
        X0, Y0, X1, Y1 = x0 - oh, y0 - oh, x1 + oh, y1 + oh
        zlo = base - s * oh - 1.0
        zhi = base + s * run + vT + 1.0
        ym, xm = (y0 + y1) / 2, (x0 + x1) / 2
        if (x1 - x0) >= (y1 - y0):
            ra, rb = (x0 + run, ym), (x1 - run, ym)
        else:
            ra, rb = (xm, y0 + run), (xm, y1 - run)
        plans = dict(front=[(X0, Y0), (X1, Y0), rb, ra] if (x1 - x0) >= (y1 - y0) else [(X0, Y0), (X1, Y0), ra],
                     back=[(X1, Y1), (X0, Y1), ra, rb] if (x1 - x0) >= (y1 - y0) else [(X1, Y1), (X0, Y1), rb],
                     left=[(X0, Y1), (X0, Y0), ra] if (x1 - x0) >= (y1 - y0) else [(X0, Y1), (X0, Y0), ra, rb],
                     right=[(X1, Y0), (X1, Y1), rb] if (x1 - x0) >= (y1 - y0) else [(X1, Y0), (X1, Y1), rb, ra])
        slabs = dict(front=along_x(_slab_section(base, s, vT, Y0, y0, y1 + oh, 1), X0 - 1, X1 + 1),
                     back=along_x(_slab_section(base, s, vT, Y1, y1, y0 - oh, -1), X0 - 1, X1 + 1),
                     left=along_y(_slab_section(base, s, vT, X0, x0, x1 + oh, 1), Y0 - 1, Y1 + 1),
                     right=along_y(_slab_section(base, s, vT, X1, x1, x0 - oh, -1), Y0 - 1, Y1 + 1))
        for nm in ("front", "back", "left", "right"):
            pl = plans[nm]
            if abs(_area(pl)) < 1e-6:
                continue
            if _area(pl) < 0:
                pl = list(reversed(pl))
            cut = prism((0.0, 0.0, zlo), (1, 0, 0), (0, 1, 0), pl, zhi - zlo)
            out.append(_el(f"{r['id']}/{nm}", "roof_slab", r["id"], f"{r['id']} {nm} facet", mat, "IfcRoof",
                           [dict(op="new", prism=slabs[nm]), dict(op="intersect", prism=cut)], slope=nm))
    return out


# ------------------------------------------------------------------------------------------------ stairs


def stair_elements(b, st):
    L = M.level(b, st["level"])
    dx, dy = st["dir"]
    u = (dx, dy, 0.0)
    px, py = -dy, dx                                        # the stair's left
    W = st["width"]
    ox, oy = st["start"][0] - px * W / 2, st["start"][1] - py * W / 2       # start = the centre of the first riser's foot
    out = []
    R, T = st["riser"], st["tread"]
    for i in range(st["treads"]):
        a0 = i * T
        a1 = (i + 1) * T + (st.get("nosing", 0.0) if i else 0.0)
        # a step block: plan (along, across) x height (from the floor to its tread)
        P = prism((ox, oy, L["elevation"]), u, (px, py, 0.0), rect(a0, a1, 0.0, W), (i + 1) * R)
        # n = u x left = up: pushed up from the floor
        out.append(_el(f"{st['id']}/step{i + 1}", "stair_step", st["id"], f"{st['id']} step {i + 1}", "Pine treads on 2x12 stringers",
                       "IfcStair", [dict(op="new", prism=P)], step=i + 1))
    return out


# ------------------------------------------------------------------------------------------------ all of it


def elements(b, framed=False, members=None):
    """every element of the building; framed=True swaps the stud layers for the framing members (framing.py)"""
    out = []
    for w in b["walls"]:
        out += wall_elements(b, w, framed=framed)
        out += gable_infill(b, w, framed=framed)
    for o in b["openings"]:
        out += opening_elements(b, o)
    for f in b["floors"]:
        out += floor_elements(b, f, framed=framed)
    for r in b["roofs"]:
        out += roof_elements(b, r, framed=framed)
    for st in b["stairs"]:
        out += stair_elements(b, st)
    if b.get("builtins"):
        from . import builtins as BI
        out += BI.elements(b)
    if framed:
        if members is None:
            from . import framing as FR
            members = FR.frame_building(b)["members"]
        for m in members:
            out.append(_el(m["id"], "member", m["wall"], m["name"], m["material"], "IfcMember",
                           [dict(op="new", prism=m["prism"])], role=m["role"], lumber=m["lumber"], length=m["length"]))
    return out


def to_part(el):
    """an element as a FreeCAD Part solid (the views and the IFC cross-check use it)"""
    from .. import fc
    FreeCAD = fc.load()
    import Part
    V = FreeCAD.Vector
    shape = None
    for s in el["solids"]:
        P = s["prism"]

        def wire(poly):
            pts = [V(*point(P, a, b)) for a, b in poly]
            return Part.makePolygon(pts + [pts[0]])

        face = Part.Face([wire(P["outer"])] + [wire(h) for h in P["holes"]])
        if not face.isValid():
            face.fix(1e-7, 1e-7, 1e-7)
        sol = face.extrude(V(*P["n"]) * P["depth"])
        if shape is None or s["op"] == "new":
            shape = sol
        elif s["op"] == "intersect":
            shape = shape.common(sol)
        elif s["op"] == "cut":
            shape = shape.cut(sol)
        else:
            shape = shape.fuse(sol)
    return shape


def element_volume(el):
    """cubic inches (exact for single prisms; FreeCAD for intersections)"""
    if len(el["solids"]) == 1:
        return volume(el["solids"][0]["prism"])
    return to_part(el).Volume


def element_bounds(el):
    lo, hi = bounds(el["solids"][0]["prism"])
    for s in el["solids"][1:]:
        if s["op"] == "intersect":
            l2, h2 = bounds(s["prism"])
            lo = [max(lo[i], l2[i]) for i in range(3)]
            hi = [min(hi[i], h2[i]) for i in range(3)]
    return lo, hi
