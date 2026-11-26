"""Stopped/tapered paths; the original straight/through post path stays unchanged.

Lengths are inches. `neck` is the width at the BACK, `start` is the closed-end
centre station, and `taper` is the total width change over the contact run.
"""
import math

import numpy as np

from ..units import parse as _size
from . import bits as B
from . import sliding_dovetail as SD

KEYS = ("variant", "stopped", "tapered", "start", "stop", "taper", "run_length")


def _inch(e, key):
    try:
        n = _size(e[key])
    except (TypeError, ValueError):
        n = None
    if n is None or not math.isfinite(n):
        raise ValueError("sliding dovetail dimensions must be finite inches")
    return n


def dimensions(e, length):
    d, nk, start, taper = (_inch(e, k) for k in ("depth", "neck", "start", "taper"))
    stop, run = _inch(e, "stop"), _inch(e, "run_length")
    if not math.isfinite(length):
        raise ValueError("sliding dovetail dimensions must be finite inches")
    if d <= 0 or nk <= 0 or taper < 0 or not 0 <= start < length:
        raise ValueError("sliding dovetail stop leaves no contact run, or its depth/width/taper is invalid")
    m = taper / (2 * (length - start))
    q = math.hypot(1, m)
    R = B.bit(SD.BIT)["dia"] / 2
    rho = R - d * SD._tan()
    c = (nk - taper) / 2 - rho*q
    if e["half"] == "socket" and c < -1e-8:
        raise ValueError("sliding dovetail tip width is too narrow for the 1/2 in T10")
    if d > B.bit(SD.BIT)["flute"] - .02 + 1e-9:
        raise ValueError("sliding dovetail exceeds T10 cutter/shank clearance")
    if bool(e["stopped"]) != (start > 0) or abs(start - (stop + R if e["stopped"] else 0)) > 1e-6:
        raise ValueError("sliding dovetail stop and cutter turnaround disagree")
    if bool(e["tapered"]) != (taper > 0):
        raise ValueError("sliding dovetail taper flag and width disagree")
    if abs(run - length) > 1e-5:
        raise ValueError("sliding dovetail centre line and contact run disagree")
    return d, nk, start, taper, m, q, rho, max(0., c)


def helper(cozy, recipe, op, line, eff, why):
    missing = [k for k in KEYS if k not in op]
    if missing:
        raise ValueError(f"{op['id']}: new sliding dovetail recipe needs {', '.join(missing)}")
    e = dict(op)
    length = float(np.linalg.norm(np.subtract(*line["pts"])))
    d, nk, start, taper, m, q, rho, c = dimensions(e, length)
    eff.update({k: op[k] for k in KEYS})
    eff.update(start=start, stop=_inch(op, "stop"), taper=taper, run_length=_inch(op, "run_length"))
    eff.update({k: op[k] for k in ("front_high", "insertion_check") if k in op})
    if "fit" in op:
        eff["fit"] = _inch(op, "fit")
    eff.update(tool=SD.BIT, clear_tool=SD.CLEAR, half=op["half"], depth=d, neck=nk,
               wide=nk + 2*d*SD._tan()*q)
    r2 = B.bit(SD.CLEAR)["dia"] / 2
    if op["half"] == "socket":
        h = rho - r2 - SD.WALL_LEAVE
        first_width = c + h*q + (m*(-h) if op["stopped"] else 0.)
        if first_width < -1e-9:
            raise ValueError(f"{op['id']}: T2 cannot enter the rounded mouth with 0.01 in wall allowance")
    else:
        board = op.get("board")
        if not board or len(board) != 2:
            raise ValueError(f"{op['id']}: tail needs board faces")
        faces = [_size(v) for v in board]
        eff["board"] = faces
        yc = float(line["pts"][0][1]) - float(recipe["stock"]["y"])
        shoulders = [yc - nk/2 - faces[0], faces[1] - yc - nk/2]
        if min(shoulders) < .0625 - 1e-9 or max(shoulders) > .49:
            raise ValueError(f"{op['id']}: T10 requires shoulders from 1/16 to 0.49 in")
    fc, source = B.feeds(cozy.shop, SD.CLEAR, "pocket", recipe.get("material", "pine"))
    eff["clear_feeds"] = dict(feed=min(float(fc["feed"]), 100.), plunge=float(fc["plunge"]),
                              depth_per_pass=min(float(fc.get("depth_per_pass") or SD.STEP), SD.STEP))
    why.update(tool="T10: normal-compensated full-depth flank loop; rounded stop made by its transverse centre return",
               clear_tool="T2: varying mouth and back approach; tail front cutback square to its shoulder",
               depth=f"{d:.4f} in; contact starts {start:.4f} in from the chosen front", clear_feeds=source)
    return dict(feed=SD.FEEDS["feed"], plunge=SD.FEEDS["plunge"], depth_per_pass=d), SD.FEEDS["src"]


def build(p, setup, vecs):
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    e = p["eff"]
    f = SD._frame(vecs)
    p0, u, w, length = f
    d, nk, start, taper, m, q, rho, c = dimensions(e, length)
    R, r2 = B.bit(SD.BIT)["dia"]/2, B.bit(SD.CLEAR)["dia"]/2
    dv = dict(half=e["half"], p0=p0.tolist(), u=u.tolist(), w=w.tolist(), L=length,
              depth=d, neck=nk, wide=nk+2*d*SD._tan()*q, board=None,
              **{k: e[k] for k in KEYS})
    dv.update({k: e[k] for k in ("fit", "front_high", "insertion_check") if k in e})
    spec = dict(kind="band", stock=setup["stock"], tool=p["tool"], dovetail=dv)
    segs = []

    def add(local, rough=False):
        feeds = e["clear_feeds"] if rough else e
        segs.append(dict(pts=np.array([SD._pt(f, *v) for v in local]), feed=feeds["feed"], plunge=feeds["plunge"]))

    if e["half"] == "socket":
        wa = c + m*(length + SD.APPROACH - start) + R + .05
        if p["part"] == "clear":
            ends = [(length+r2, length+SD.APPROACH-r2)]
            if not e["stopped"]:
                ends.insert(0, (-SD.APPROACH+r2, -r2))
            across = np.linspace(-wa+r2, wa-r2, max(2, math.ceil((2*wa-2*r2)/.1)+1))
            for s0, s1 in ends:
                for z in SD._levels(d+SD.APPROACH_EXTRA):
                    pts = []
                    for i, a in enumerate(across):
                        ss = (s0, s1) if i % 2 == 0 else (s1, s0)
                        pts.extend((s, a, z) for s in ss)
                    add(pts, True)
            # Erosion of the analytic mouth P (+) disk(rho), by T2 + wall
            # allowance. Convexity certifies every straight raster/link inside it.
            h = rho-r2-SD.WALL_LEAVE
            first = start-h if e["stopped"] else -SD.APPROACH/2
            stations = np.linspace(first, length, max(2, math.ceil((length-first)/.08)+1))

            def width(s):
                if not e["stopped"]:
                    return max(0., c + m*(s-start) + h*q)
                tangent = start-h*m/q
                if s < tangent:
                    return c + math.sqrt(max(0., h*h-(s-start)**2))
                return c + m*(s-start) + h*q

            for z in SD._levels(d-SD.FLOOR_LEAVE):
                pts = [(length+SD.APPROACH/2, 0., z), (first, 0., z)]
                for i, s in enumerate(stations):
                    a = width(s)
                    aa = (-a,a) if i % 2 == 0 else (a,-a)
                    pts.extend((s,v,z) for v in aa)
                pts.extend([(length, 0., z), (length+SD.APPROACH/2, 0., z)])
                add(pts, True)
            spec.update(depth=d+SD.APPROACH_EXTRA, approach=dict(length=SD.APPROACH, half_width=wa))
        else:
            # Both flanks remain in one continuous full-depth loop. Additional
            # nested loops cover wide sockets at the smallest (mouth) radius.
            n = max(1, math.ceil((c+m*(length-start))/max(rho-.01, .001)))
            for scale in np.linspace(1., 0., n+1)[:-1]:
                lo = start if e["stopped"] else -SD.APPROACH/2
                hi = length+SD.APPROACH/2
                aa = lambda s: scale*(c+m*(s-start))
                add([(hi,-aa(hi),-d),(lo,-aa(lo),-d),(lo,aa(lo),-d),(hi,aa(hi),-d)])
            spec.update(depth=d)
    else:
        by = [v + setup["stock"][1] for v in e["board"]]
        ab = sorted(float(np.dot(np.array([0., yy-p0[1]]),w)) for yy in by)
        dv["board"] = ab
        if p["part"] == "clear":
            if e["stopped"]:
                # Across-run rows finish with a transverse pass at S-r2:
                # the retained tail starts at an exactly square plane s=S.
                rows = np.linspace(-r2-SD.AIR, start-r2,
                                   max(2, math.ceil((start+SD.AIR)/.1)+1))
                for z in SD._levels(d):
                    pts = []
                    for i,s in enumerate(rows):
                        aa = (ab[0]-r2-SD.AIR, ab[1]+r2+SD.AIR)
                        if i%2:
                            aa = aa[::-1]
                        pts.extend((s,a,z) for a in aa)
                    add(pts,True)
            # Rough each varying cheek with 0.01 in left at its widest face.
            # Every link between rows goes through air beyond the board end.
            lo, hi = (start-r2-SD.AIR if e["stopped"] else -r2-SD.AIR), length+r2+SD.AIR
            for z in SD._levels(d-SD.FLOOR_LEAVE):
                for side, face in ((1,ab[1]),(-1,ab[0])):
                    a0 = (nk-taper)/2 + (d*SD._tan()+r2+SD.WALL_LEAVE)*q
                    a1 = a0+m*(length-start)
                    outside = abs(face)+r2+SD.AIR
                    count = max(1, math.ceil(max(0.,outside-min(a0,a1))/.1))
                    for extra in np.linspace(0.,max(0.,outside-min(a0,a1)),count+1):
                        af = lambda s: side*(a0+m*(s-start)+extra)
                        ss = (hi,lo) if side>0 else (lo,hi)
                        add([(s,af(s),z) for s in ss],True)
            spec.update(depth=d if e["stopped"] else d-SD.FLOOR_LEAVE)
        else:
            A = (nk-taper)/2 + R*q
            lo,hi = start-R-SD.AIR, length+R+SD.AIR
            aa=lambda s:A+m*(s-start)
            add([(hi,aa(hi),-d),(lo,aa(lo),-d),(lo,-aa(lo),-d),(hi,-aa(hi),-d)])
            spec.update(depth=d)
    # A display/heightfield envelope only. Acceptance uses the independent
    # analytic written-NC sweep, including the cone and shank in 3D.
    radius=R if p["part"]=="main" else r2
    # Buffering an entire self-overlapping ladder can lose lobes in GEOS.
    # A union of individual capsules includes every entry, pass and link.
    edges = {tuple(sorted((tuple(a[:2]),tuple(b[:2]))))
             for sg in segs for a,b in zip(sg["pts"][:-1],sg["pts"][1:])}
    spec["zone"] = unary_union([LineString(edge).buffer(radius+.003) for edge in edges])
    return segs,spec
