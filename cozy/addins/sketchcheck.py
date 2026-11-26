"""The SKETCH CHECKER, the Fusion capability (SketchChecker / SketchRepair: open profiles, gaps, overlaps) - our own code. Two places:

  vectors(...)   a vector job's drawing before CAM: open outlines where a closed one is needed (with the gap at their ends), ends that
                 ALMOST meet another vector (a gap under `gap_tol` - an imported DXF that was meant to be closed), self-crossing
                 outlines, the same outline twice, and segments too short for the machine to follow (zero-length nodes)
  freecad(doc)   a design's sketches (pre-flight): any wire that is not closed (an open profile can't make a face) and the gaps
Each finding: {object, kind, where [x, y], detail}; nothing is changed (repair_close() offers the closed version)."""
import math

import numpy as np
from shapely.geometry import LineString, Polygon

GAP_TOL = 0.02
SHORT = 0.0005


def vectors(objects, gap_tol=GAP_TOL, closed_needed=None):
    """objects: [(object id, [vectors])]; closed_needed: ids whose ops need closed regions"""
    out = []
    ends = []
    seen = {}
    for oid, vecs in objects:
        for k, v in enumerate(vecs):
            P = np.asarray(v["pts"], float)
            if len(P) < 2:
                out.append(dict(object=oid, kind="empty", where=None, detail=f"vector {k} has {len(P)} points"))
                continue
            d = np.hypot(*np.diff(P, axis=0).T)
            if (d < SHORT).any():
                i = int(np.argmax(d < SHORT))
                out.append(dict(object=oid, kind="zero-length", where=[round(float(P[i, 0]), 4), round(float(P[i, 1]), 4)],
                                detail=f"{int((d < SHORT).sum())} segment(s) shorter than {SHORT} (duplicate nodes)"))
            key = (len(P), round(float(P[:, 0].sum()), 4), round(float(P[:, 1].sum()), 4))
            if key in seen:
                out.append(dict(object=oid, kind="duplicate", where=[round(float(P[0, 0]), 4), round(float(P[0, 1]), 4)],
                                detail=f"the same outline as {seen[key]} (it would be cut twice)"))
            seen[key] = f"{oid}#{k}"
            if v.get("closed"):
                if len(P) >= 3 and not Polygon(P).is_valid:
                    out.append(dict(object=oid, kind="self-crossing", where=[round(float(P[0, 0]), 4), round(float(P[0, 1]), 4)],
                                    detail="the outline crosses itself (a region can't be made from it)"))
            else:
                g = float(np.hypot(*(P[-1] - P[0])))
                if closed_needed and oid in closed_needed:
                    out.append(dict(object=oid, kind="open", where=[round(float(P[-1, 0]), 4), round(float(P[-1, 1]), 4)],
                                    detail=f"an OPEN outline where the op needs a closed one - its ends are {g:.4f} apart"
                                           + (" (close it: repair_close)" if g <= gap_tol * 5 else "")))
                ends += [(oid, k, P[0]), (oid, k, P[-1])]
    for i in range(len(ends)):                                    # open ends that nearly meet another open end
        for j in range(i + 1, len(ends)):
            a, b = ends[i], ends[j]
            if a[0] == b[0] and a[1] == b[1]:
                continue
            g = float(np.hypot(*(a[2] - b[2])))
            if 1e-6 < g <= gap_tol:
                out.append(dict(object=a[0], kind="gap", where=[round(float(a[2][0]), 4), round(float(a[2][1]), 4)],
                                detail=f"ends {g:.4f} apart ({a[0]} and {b[0]}) - meant to join?"))
    return out


def repair_close(vec, gap_tol=GAP_TOL * 5):
    """an open outline whose ends are within gap_tol -> the closed version (else None)"""
    P = np.asarray(vec["pts"], float)
    if vec.get("closed") or len(P) < 3 or np.hypot(*(P[-1] - P[0])) > gap_tol:
        return None
    if np.hypot(*(P[-1] - P[0])) < 1e-9:
        P = P[:-1]
    return dict(vec, closed=True, pts=P.tolist())


def freecad(doc, gap_tol=GAP_TOL):
    """open wires in a FreeCAD document's sketches: [(sketch label, detail)]"""
    out = []
    for o in doc.Objects:
        if o.TypeId != "Sketcher::SketchObject":
            continue
        try:
            wires = o.Shape.Wires
        except Exception:
            continue
        for w in wires:
            if not w.isClosed():
                a, b = w.Vertexes[0].Point, w.Vertexes[-1].Point
                g = math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))             # the model is in inches
                out.append((o.Label, f"open profile, ends {g:.4f} in apart" + (" (a gap - meant to close?)" if g <= gap_tol else "")))
    return out
