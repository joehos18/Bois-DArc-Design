"""CAM reads the FreeCAD MODEL (plan 3-3: "the one real change: these read FreeCAD solids instead of layout.json").

placed_cuts()    each tool body of a component, intersected with its wood stock in FreeCAD, then carried through the occurrence's
                 placement (mirrors included) -> boxes in the placed frame, with kind + why. The intersection must be a box (prismatic
                 joinery); anything else is refused loudly rather than approximated.
tenons()         the tenon at each end of a rail: the wood body intersected with the region its tenon_shoulder tool bodies occupy.
heightfield()    the surface of a body seen from its UP face, rasterised from FreeCAD's tessellation at exact cell centres (planar faces
                 -> exact values), with the relief seat put back so the relief map is composited into it (door_panels_cam recipe)."""
import math

import numpy as np

from .. import fc


def _occ(des, path):
    o = next((o for o in des.occurrences() if o.path == path), None)
    if o is None:
        raise KeyError(f"no occurrence {path}; have {[o.path for o in des.occurrences()]}")
    if des.defs[o.comp]["kind"] != "part":
        raise ValueError(f"{path} is an assembly, CAM works one component at a time")
    return o


def _corners_to_world(des, occ, bb):
    return des.world_box(occ, [bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax])


def part_box(des, path):
    """the placed part's box (x, y, z, dx, dy, dz)"""
    occ = _occ(des, path)
    wb = _corners_to_world(des, occ, des.body(occ.comp).Shape.BoundBox)
    return [wb[0], wb[1], wb[2], wb[3] - wb[0], wb[4] - wb[1], wb[5] - wb[2]]


def stock_shape(des, key):
    FreeCAD = fc.load()
    import Part
    sx, sy, sz = des.defs[key]["data"]["stock"]
    return Part.makeBox(sx, sy, sz, FreeCAD.Vector(0, 0, 0))


def placed_cuts(des, path):
    occ = _occ(des, path)
    stock = stock_shape(des, occ.comp)
    out = []
    for t in des.tools(occ.comp):
        c = t.Shape.common(stock)
        if c.Volume <= 1e-9:
            raise RuntimeError(f"{path}: tool body {t.Feature} does not touch the stock")
        bb = c.BoundBox
        if abs(c.Volume - bb.XLength * bb.YLength * bb.ZLength) > 1e-6:
            raise RuntimeError(f"{path}: tool body {t.Feature} is not a box inside the part - not prismatic joinery")
        wb = _corners_to_world(des, occ, bb)
        out.append(dict(name=t.Feature, kind=t.Kind, why=t.Why, box=[round(v, 6) for v in (wb[0], wb[1], wb[2], wb[3] - wb[0], wb[4] - wb[1], wb[5] - wb[2])]))
    return out


def tenons(des, path, axis="x"):
    """[{end, W (rail width across the tenon width), t (rail thickness), tw, tt, tl}] from the rail's wood body"""
    FreeCAD = fc.load()
    import Part
    occ = _occ(des, path)
    body = des.body(occ.comp).Shape
    sx, sy, sz = des.defs[occ.comp]["data"]["stock"]
    ends = {}
    for t in des.tools(occ.comp):
        if t.Kind != "tenon_shoulder":
            continue
        bb = t.Shape.BoundBox
        end = "left" if bb.XMin < sx / 2 else "right"
        lo, hi = ends.get(end, (1e9, -1e9))
        ends[end] = (min(lo, bb.XMin), max(hi, bb.XMax))
    out = []
    for end, (x0, x1) in sorted(ends.items()):
        region = Part.makeBox(x1 - x0, sy + 2, sz + 2, FreeCAD.Vector(x0, -1, -1))
        ten = body.common(region)
        tb = ten.BoundBox
        if abs(ten.Volume - tb.XLength * tb.YLength * tb.ZLength) > 1e-6:
            raise RuntimeError(f"{path}: {end} tenon is not a plain box")
        out.append(dict(end=end, W=round(sz, 6), t=round(sy, 6), tw=round(tb.ZLength, 6), tt=round(tb.YLength, 6), tl=round(tb.XLength, 6),
                        centred=bool(abs((tb.ZMin + tb.ZMax) / 2 - sz / 2) < 1e-6 and abs((tb.YMin + tb.YMax) / 2 - sy / 2) < 1e-6)))
    return out


def _raster_min(solid, nx, ny, res, umax=None, vmax=None):
    """min local y over the solid's faces at every cell centre (u = x = i*res, v = z = j*res); inf where no face.
    OCC keeps tessellation nodes in SINGLE precision (1e-6 in errors at 14 in), so triangles only say WHICH face covers a cell;
    the height comes from that face's exact plane (planar faces: exact; curved faces: the triangle, ~1e-6).
    umax / vmax: the part's true size. The last cell centre (round(w/res)*res) can lie up to res/2 PAST the edge (a 10.7354 wide panel ->
    10.74); it is sampled AT the edge instead, or it would be a hole (found by the second-door run 10-17; the dresser size never hit it)."""
    import Part
    H = np.full((ny, nx), np.inf)
    for face in solid.Faces:
        verts, tris = face.tessellate(0.0005)
        if not tris:
            continue
        V = np.array([(p.x, p.y, p.z) for p in verts])
        plane = None
        if isinstance(face.Surface, Part.Plane):
            o, n = face.Surface.Position, face.Surface.Axis
            if abs(n.y) < 1e-12:
                continue                                          # a wall seen edge-on from the top: no area
            plane = (o.x, o.y, o.z, n.x, n.y, n.z)
        for a, b, c in tris:
            P = V[[a, b, c]]
            u, v, h = P[:, 0], P[:, 2], P[:, 1]
            det = (v[1] - v[2]) * (u[0] - u[2]) + (u[2] - u[1]) * (v[0] - v[2])
            if abs(det) < 1e-12:
                continue
            i0, i1 = max(0, int(math.floor(u.min() / res)) - 1), min(nx - 1, int(math.ceil(u.max() / res)) + 1)
            j0, j1 = max(0, int(math.floor(v.min() / res)) - 1), min(ny - 1, int(math.ceil(v.max() / res)) + 1)
            if i1 < i0 or j1 < j0:
                continue
            I, J = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1))
            X, Y = I * res, J * res
            if umax is not None:
                X = np.minimum(X, umax)
            if vmax is not None:
                Y = np.minimum(Y, vmax)
            l0 = ((v[1] - v[2]) * (X - u[2]) + (u[2] - u[1]) * (Y - v[2])) / det
            l1 = ((v[2] - v[0]) * (X - u[2]) + (u[0] - u[2]) * (Y - v[2])) / det
            l2 = 1 - l0 - l1
            ins = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
            if plane is None:
                z = l0 * h[0] + l1 * h[1] + l2 * h[2]
            else:
                ox, oy, oz, ax, ay, az = plane
                z = oy - (ax * (X - ox) + az * (Y - oz)) / ay
            sub = H[j0:j1 + 1, i0:i1 + 1]
            sub[ins] = np.minimum(sub[ins], z[ins])
    return H


def heightfield(des, path, res=0.01, relief_map=None):
    """Panel-type parts (front = local y 0 is UP): returns dict(z (ny, nx) rows bottom-up, w, l, T, res, relief info).
    z = 0 at the highest wood, negative below it (CAM convention)."""
    import Part
    occ = _occ(des, path)
    d = des.defs[occ.comp]["data"]
    body = des.body(occ.comp).Shape
    rl = d.get("relief")
    seat = next((t for t in des.tools(occ.comp) if t.Kind == "relief_seat"), None)
    solid = body
    if seat is not None:
        # put the seat back: the relief REPLACES it (the relief map is composited where the seat was)
        from ..model import partlib
        pt = partlib.get(des.defs[occ.comp]["part_type"])
        FreeCAD = fc.load()
        sx, sy, sz = d["stock"]
        tg = d["tongue"]
        base = Part.makeBox(sx, tg["y1"] - tg["y0"], sz, FreeCAD.Vector(0, tg["y0"], 0))
        for a in d.get("adds", []):
            base = base.fuse(pt.loft_field(Part, FreeCAD.Vector, a))
        solid = body.fuse(seat.Shape.common(base)).removeSplitter()
    w, T, l = d["stock"]
    nx, ny = int(round(w / res)) + 1, int(round(l / res)) + 1
    ymin = _raster_min(solid, nx, ny, res, w, l)
    if not np.isfinite(ymin).all():
        bad = np.argwhere(~np.isfinite(ymin))[0]
        raise RuntimeError(f"{path}: heightfield has holes (first at cell {bad.tolist()})")
    z = -ymin                                                     # local y = depth below the front face
    info = None
    if rl is not None and relief_map is not None:
        from ..model import relief as rlm
        cw, ch = rl["size"]
        cx0, cz0 = rl["center"][0] - cw / 2, rl["center"][1] - ch / 2
        cnx, cny = int(round(cw / res)), int(round(ch / res))
        c = rlm.cam_grid(rlm.load_map(relief_map), cnx, cny)
        ix0, iy0 = int(round(cx0 / res)), int(round(cz0 / res))
        rise = rl["depth"]
        z[iy0:iy0 + cny, ix0:ix0 + cnx] = np.minimum(z[iy0:iy0 + cny, ix0:ix0 + cnx], -rise + rise * c)
        info = dict(cells=[ix0, iy0, cnx, cny], depth=rise, map=relief_map)
    z = np.minimum(z, 0.0)
    return dict(z=z, w=w, l=l, T=T, res=res, relief=info, floor=float(-(d["tongue"]["y0"] if d.get("tongue") else 0)))
