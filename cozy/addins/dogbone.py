"""DOGBONES ON SOLIDS - our own version of what the Nifty Dogbone / DVE2000 Dogbone add-ins do (the MIT Dogbone add-in's rule, credited:
a round bit cannot cut a square inside corner, so the corner gets a round relief the bit CAN cut and the square mating part fits).

  part_cuts(definition, bit_dia)   for a Cozy part type's definition: every joint pocket (dado, mortise, groove, socket ...) that is
                                   stopped inside the part gets a cylinder at each of its inside corners, along the tool axis (the
                                   part's thickness) - so the SOLID model shows exactly what the CNC leaves (cut list, render, pre-flight)
  solid(shape, bit_dia, axis)      for any FreeCAD solid (a STEP / BREP import): every concave edge parallel to the tool axis gets a
                                   cylinder of the bit's radius reaching the corner, cut away (returns the new shape + how many)"""
import math

import numpy as np

from . import flat as FL


def part_cuts(d, bit_dia=0.25, kinds=FL.JOINT_KINDS):
    """extra round cuts (Cozy cut dicts with 'cyl') for the stopped inside corners of a definition's joint pockets"""
    g, c, t = FL._frame(d)
    st = d["stock"]
    r = bit_dia / 2.0 + 0.002
    out = []
    for k in d.get("cuts", []):
        if k.get("cyl") or k["kind"] not in kinds:
            continue
        x, y, z, dx, dy, dz = k["box"]
        lo, hi = [x, y, z], [x + dx, y + dy, z + dz]
        t0, t1 = max(lo[t], 0.0), min(hi[t], st[t])
        if t1 - t0 <= 1e-9:
            continue
        for a_lo in (True, False):
            for b_lo in (True, False):
                ca = lo[g] if a_lo else hi[g]
                cb = lo[c] if b_lo else hi[c]
                if not (1e-6 < ca < st[g] - 1e-6 and 1e-6 < cb < st[c] - 1e-6):
                    continue                                     # a corner at the part's edge is open: nothing to relieve
                da, db = (1 if a_lo else -1), (1 if b_lo else -1)
                s = 1 / math.sqrt(2)
                cen = [0.0, 0.0, 0.0]
                cen[g] = ca + da * (bit_dia / 2) * s
                cen[c] = cb + db * (bit_dia / 2) * s
                cen[t] = t0
                axis = [0, 0, 0]
                axis[t] = 1
                out.append(dict(name=f"{k['name']}_dogbone_{'l' if a_lo else 'h'}{'l' if b_lo else 'h'}", kind="dogbone",
                                why=f"dogbone for {k['name']} ({bit_dia} in bit)",
                                box=_cyl_box(cen, r, t1 - t0, t), cyl=[*[round(v, 6) for v in cen], round(r, 6), round(t1 - t0, 6), *axis]))
    return out


def _cyl_box(cen, r, h, t):
    lo = [cen[0] - r, cen[1] - r, cen[2] - r]
    size = [2 * r, 2 * r, 2 * r]
    lo[t], size[t] = cen[t], h
    return [round(v, 6) for v in (*lo, *size)]


def solid(shape, bit_dia=0.25, axis=(0, 0, 1)):
    """dogbone every concave edge of a FreeCAD solid that runs along `axis` (a STEP part laid with its machined face up)"""
    import FreeCAD
    import Part
    A = FreeCAD.Vector(*axis)
    A.normalize()
    r = bit_dia / 2.0 + 0.002
    cyls = []
    for e in shape.Edges:
        if not isinstance(e.Curve, Part.Line):
            continue
        dvec = e.Vertexes[-1].Point - e.Vertexes[0].Point
        if dvec.Length < 1e-6 or abs(abs(dvec.normalize().dot(A)) - 1) > 1e-6:
            continue
        faces = [f for f in shape.ancestorsOfType(e, Part.Face)]
        if len(faces) != 2:
            continue
        mid = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
        ns = []
        for f in faces:
            u, v = f.Surface.parameter(mid)
            n = f.normalAt(u, v)
            ns.append(n)
        if abs(ns[0].dot(A)) > 1e-6 or abs(ns[1].dot(A)) > 1e-6:
            continue                                             # only walls along the tool axis
        eps = 1e-3
        probe = mid + ns[0] * eps - ns[1] * eps                  # inside the material at a CONCAVE corner only (see the module notes)
        if not shape.isInside(probe, 1e-7, True):
            continue
        bis = ns[0] + ns[1]
        if bis.Length < 1e-9:
            continue
        bis.normalize()
        cen = mid + bis * (bit_dia / 2.0)
        lo = min(e.Vertexes[0].Point.dot(A), e.Vertexes[-1].Point.dot(A))
        base = cen - A * (cen.dot(A) - lo)
        cyls.append(Part.makeCylinder(r, dvec.Length, base, A))
    if not cyls:
        return shape, 0
    out = shape
    for cy in cyls:
        out = out.cut(cy)
    return out.removeSplitter(), len(cyls)
