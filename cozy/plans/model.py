"""The building model plans are read INTO (shared with the BIM session's building design; inches, plan Y up).

  building = {name, source, levels: [{name, elevation, walls, openings, rooms}]}
  wall     = {id, a, b (centreline), thickness, height, exterior}
  opening  = {id, kind door | window | cased_opening, wall, offset (wall.a -> near jamb), width, height, sill, exterior, leaves, swing_side}
  room     = {id, name, boundary (inside faces, CCW), ceiling, area_sqft}

room_edges() is what the trim takeoff walks: each room's sides in order, with the wall each lies on, the openings along it and the corner
at each end (inside / outside)."""
import math

import numpy as np


def building(name, source, walls, openings, rooms, level="Level 1", elevation=0.0):
    return dict(name=name, source=str(source), units="in", levels=[dict(name=level, elevation=elevation, walls=walls, openings=openings,
                                                                         rooms=rooms)])


def level(bld, i=0):
    return bld["levels"][i]


def all_levels(bld):
    """every level of the building (a Revit / IFC project has several storeys)"""
    return list(bld["levels"])


def merged(bld):
    """every level's walls, openings and rooms as one list each (counts, reports)"""
    L = all_levels(bld)
    return dict(name=", ".join(str(x.get("name", "")) for x in L), walls=[w for x in L for w in x["walls"]],
                openings=[o for x in L for o in x["openings"]], rooms=[r for x in L for r in x["rooms"]])


def level_of(bld, room_id):
    for x in all_levels(bld):
        if any(r["id"] == room_id for r in x["rooms"]):
            return x
    return level(bld)


def _wall_frame(w):
    a, b = np.asarray(w["a"], float), np.asarray(w["b"], float)
    L = float(np.hypot(*(b - a)))
    u = (b - a) / max(L, 1e-9)
    return a, u, np.array([-u[1], u[0]]), L


def opening_rect(o, w):
    """an opening's footprint across its wall: [(x, y) * 4]"""
    a, u, n, _ = _wall_frame(w)
    h = w["thickness"] / 2
    t0, t1 = o["offset"], o["offset"] + o["width"]
    return [tuple(a + u * t0 - n * h), tuple(a + u * t1 - n * h), tuple(a + u * t1 + n * h), tuple(a + u * t0 + n * h)]


def room_edges(lv, room, tol=1.5):
    """the room's sides, CCW (inside on the left): [{i, a, b, length, wall, exterior, openings: [{id, kind, s0, s1}], start, end}]
    s0 / s1 = where the opening lies along the side (from a); start / end = the corner there: 'inside' | 'outside' | 'straight'"""
    W = {w["id"]: w for w in lv["walls"]}
    P = [np.asarray(p, float) for p in room["boundary"]]
    n = len(P)
    edges = []
    for i in range(n):
        p, q = P[i], P[(i + 1) % n]
        L = float(np.hypot(*(q - p)))
        if L < 1e-6:
            continue
        e = (q - p) / L
        m = (p + q) / 2
        best = None
        for w in lv["walls"]:
            a, u, nn, WL = _wall_frame(w)
            if abs(abs(float(u @ e)) - 1) > 0.002:
                continue
            off = abs(float((m - a) @ nn))
            t = float((m - a) @ u)
            if abs(off - w["thickness"] / 2) <= tol and -tol <= t <= WL + tol:
                if best is None or abs(off - w["thickness"] / 2) < best[0]:
                    best = (abs(off - w["thickness"] / 2), w)
        ops = []
        if best:
            w = best[1]
            a, u, nn, _ = _wall_frame(w)
            for o in lv["openings"]:
                if o["wall"] != w["id"]:
                    continue
                t0, t1 = o["offset"], o["offset"] + o["width"]
                s0, s1 = sorted((float((a + u * t0 - p) @ e), float((a + u * t1 - p) @ e)))
                if s1 > 0.5 and s0 < L - 0.5:
                    ops.append(dict(id=o["id"], kind=o["kind"], s0=max(0.0, s0), s1=min(L, s1)))
        ops.sort(key=lambda x: x["s0"])
        edges.append(dict(i=len(edges), a=p.tolist(), b=q.tolist(), length=L, dir=e.tolist(), wall=best[1]["id"] if best else None,
                          exterior=bool(best[1].get("exterior")) if best else False, openings=ops))
    m = len(edges)
    for i, ed in enumerate(edges):
        nxt = edges[(i + 1) % m]
        cross = ed["dir"][0] * nxt["dir"][1] - ed["dir"][1] * nxt["dir"][0]
        dot = ed["dir"][0] * nxt["dir"][0] + ed["dir"][1] * nxt["dir"][1]
        ang = math.degrees(math.atan2(cross, dot))          # CCW room: a left turn = an inside corner
        kind = "straight" if abs(ang) < 3 else ("inside" if ang > 0 else "outside")
        ed["end"] = kind
        ed["end_turn"] = round(abs(ang), 2)                    # how far the wall turns there (90 for a square corner)
        nxt["start"] = kind
        nxt["start_turn"] = ed["end_turn"]
    return merge_straight(edges)


def merge_straight(edges):
    """sides that carry on straight (a simplified ring may split one) -> one side"""
    if len(edges) < 2:
        return edges
    out = []
    for e in edges:
        if out and out[-1]["end"] == "straight" and out[-1]["wall"] == e["wall"]:
            p = out[-1]
            shift = p["length"]
            p["openings"] += [dict(o, s0=o["s0"] + shift, s1=o["s1"] + shift) for o in e["openings"]]
            p["b"], p["length"] = e["b"], p["length"] + e["length"]
            p["end"], p["end_turn"] = e["end"], e["end_turn"]
        else:
            out.append(dict(e))
    if len(out) > 1 and out[-1]["end"] == "straight" and out[-1]["wall"] == out[0]["wall"]:
        last = out.pop()
        f = out[0]
        f["openings"] = last["openings"] + [dict(o, s0=o["s0"] + last["length"], s1=o["s1"] + last["length"]) for o in f["openings"]]
        f["a"], f["length"] = last["a"], f["length"] + last["length"]
        f["start"], f["start_turn"] = last["start"], last["start_turn"]
    for i, e in enumerate(out):
        e["i"] = i
        merged = []
        for o in sorted(e["openings"], key=lambda x: x["s0"]):
            if merged and merged[-1]["id"] == o["id"]:
                merged[-1]["s1"] = max(merged[-1]["s1"], o["s1"])
            else:
                merged.append(o)
        e["openings"] = merged
    return out


def find(lv, rid):
    for key in ("rooms", "openings", "walls"):
        for x in lv[key]:
            if x["id"].lower() == str(rid).lower():
                return key, x
    return None, None


def summary(bld):
    lv = level(bld)
    rooms = [f"{r['id']} {r['name']} ({r['area_sqft']} sq ft)" for r in lv["rooms"]]
    ops = {}
    for o in lv["openings"]:
        ops[o["kind"]] = ops.get(o["kind"], 0) + 1
    return dict(rooms=rooms, walls=len(lv["walls"]), openings=ops)
