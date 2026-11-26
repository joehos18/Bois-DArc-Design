"""Joinery CAM - COZY CAD COPY of the generic parts of designs/welsh_dresser/cam/joinery_cam.py (Rowan 10-17-2026; the original is never
edited). The ONE change: the cuts come from the FreeCAD model (tool bodies intersected with the part, in the part's placed frame), not
from layout.json. Everything that cuts wood is the proven code, line for line:
  * frame():  a part lying with face `up` up -> local (u, v, depth); refuses a MIRROR frame (handedness guard, 10-17 left base side);
  * face_cuts(): every cut that opens onto the UP face is a pocket (tenon shoulders are leaf work, relief seats are relief CAM);
  * pocket(): long-axis raster, zig-zag both ways, 1/8 per pass ~100 IPM (Joe 10-14); an edge is OPEN only if the WHOLE edge runs into
    air or a deeper cut (9 samples, 10-17 door-stile rabbet fix);
  * flat_part(): parts 2 in off the front + left fences on the 2x3x4 block; zero = the fence corner;
  * leaf_tenon(): rail end-up on the vertical leaf, 3 loops outside in, the last one is the tenon face."""
import math

import numpy as np
from shapely.geometry import Point, Polygon, box as sbox
from shapely.ops import unary_union
from shapely import affinity

from . import ncgen
from .ncgen import Prog, offset_path, audit

STEP, FEED, PLUNGE = 0.125, 100, 15                    # Joe 10-14: channels 1/8 per pass, ~100 IPM
AX = {"x": 0, "y": 1, "z": 2}
OFF = 2.0      # parts sit 2 in off the front + left fences on Joe's machined 2x3x4 block (2 in face) - run-outs never reach a fence
BLOCK = "SET-OUT: put the 2x3x4 block (2 in face) against the LEFT fence and slide the part's X0 end to it, then the same off the FRONT fence; remove the block"
PARE = "Inside corners keep the bit radius (r 1/8): PARE the mortise corners square or round the tenon edges"
SKIP_KINDS = ("tenon_shoulder", "relief_seat")


class MirrorFrame(Exception):
    pass


def frame(box, up, u_ax, v_ax, u_flip=False, v_flip=False, name="part"):
    """box = (x, y, z, dx, dy, dz) of the part as placed. Returns (to_local(x,y,z)->(u,v,depth), dims (U,V,T))."""
    lo = box[:3]; hi = [box[i] + box[3 + i] for i in range(3)]
    s, a = up[0], AX[up[1]]; ui, vi = AX[u_ax], AX[v_ax]
    # HANDEDNESS: the part lies on the bed, so (u, v, up) must be a right-handed frame, or the program is a MIRROR image of the real part
    E = np.eye(3); uvec = -E[ui] if u_flip else E[ui]; vvec = -E[vi] if v_flip else E[vi]; upv = E[a] if s == "+" else -E[a]
    if not np.allclose(np.cross(uvec, vvec), upv):
        raise MirrorFrame(f"{name}: frame u={'-' if u_flip else '+'}{u_ax} v={'-' if v_flip else '+'}{v_ax} up={up} is a MIRROR - flip u or v")
    U, V, T = hi[ui] - lo[ui], hi[vi] - lo[vi], hi[a] - lo[a]

    def tl(x, y, z):
        p = (x, y, z)
        u = (hi[ui] - p[ui]) if u_flip else (p[ui] - lo[ui]); v = (hi[vi] - p[vi]) if v_flip else (p[vi] - lo[vi])
        d = (hi[a] - p[a]) if s == "+" else (p[a] - lo[a])
        return u, v, d
    return tl, (U, V, T)


def face_cuts(cuts, tl, dims):
    """cuts = [{box, kind, why}] (placed frame) -> [(local rect (u0,v0,u1,v1), depth, why)] for those that open onto the UP face."""
    U, V, T = dims; out = []
    for c in cuts:
        if c.get("kind") in SKIP_KINDS:               # tenons are cut on the LEAF; relief seats are carved by the relief programs
            continue
        x, y, z, dx, dy, dz = c["box"]
        cs = [tl(xx, yy, zz) for xx in (x, x + dx) for yy in (y, y + dy) for zz in (z, z + dz)]
        u0, u1 = min(q[0] for q in cs), max(q[0] for q in cs); v0, v1 = min(q[1] for q in cs), max(q[1] for q in cs)
        d0, d1 = min(q[2] for q in cs), max(q[2] for q in cs)
        if d0 > 1e-4: continue                         # does not open onto the up face (another setup)
        out.append(((max(u0, -1.0), max(v0, -1.0), min(u1, U + 1.0), min(v1, V + 1.0)), min(d1, T), c.get("why", "")))
    return out


def pocket(pr, rect, depth, U, V, step=STEP, feed=FEED, part=None, removed=None, plunge=PLUNGE, walls=False, lean=False):
    """Clear an axis-aligned rect to depth. An edge is OPEN (the cut runs out past it) when the wood just beyond that edge is not part
    of the part (tested on `part`, default the U x V rectangle). Long axis rastered, zig-zag both ways.
    walls=True (7g, off by default so the M1 / dresser programs stay line for line): one pass round the pocket at full depth after the
    raster, so a CLOSED end or side is a clean wall - lanes alone leave scallops against it (up to ~0.025 in, found against Fusion).
    lean=True (7g, off by default): past an OPEN edge the bit's centre runs only 0.04 in out (Fusion's way) instead of a radius + 0.2 -
    the lanes that ran in the air go (the Bath Hutch rabbet: 3 lanes a level, not 5)."""
    u0, v0, u1, v1 = rect; r = pr.r; part = part if part is not None else sbox(0, 0, U, V)
    um, vm = (u0 + u1) / 2, (v0 + v1) / 2; e = 0.03
    rem = removed if removed is not None else Polygon()                 # wood already cut DEEPER by another cut on this face counts as open
    out = lambda x, y: (not part.buffer(-0.001).contains(Point(x, y))) or rem.contains(Point(x, y))
    ss = lambda a0, a1: [a0 + (a1 - a0) * k / 8 for k in range(9)]     # the WHOLE edge (9 samples) must run into air or a deeper cut
    open_u0 = all(out(u0 - e, v) for v in ss(v0 + 0.01, v1 - 0.01)); open_u1 = all(out(u1 + e, v) for v in ss(v0 + 0.01, v1 - 0.01))
    open_v0 = all(out(u, v0 - e) for u in ss(u0 + 0.01, u1 - 0.01)); open_v1 = all(out(u, v1 + e) for u in ss(u0 + 0.01, u1 - 0.01))
    run = 0.04 if lean else r + 0.2                                      # how far the bit's centre runs out past an open edge
    a0 = u0 - (run if open_u0 else -r); a1 = u1 + (run if open_u1 else -r)
    b0 = v0 - (run if open_v0 else -r); b1 = v1 + (run if open_v1 else -r)
    if a1 < a0 - 1e-6 or b1 < b0 - 1e-6: raise ValueError(f"{pr.name}: pocket {rect} narrower than the bit")
    along_u = (u1 - u0) >= (v1 - v0)
    w0, w1 = (b0, b1) if along_u else (a0, a1)
    n = max(1, int(math.ceil((w1 - w0) / (2 * r * 0.6))))
    lanes = [w0 + (w1 - w0) * k / n for k in range(n + 1)] if w1 - w0 > 1e-6 else [w0]
    for z in pr.levels(depth, step):
        first = True
        for k, w in enumerate(lanes):
            s0, s1 = (a0, a1) if along_u else (b0, b1)
            if k % 2: s0, s1 = s1, s0
            p0 = (s0, w) if along_u else (w, s0); p1 = (s1, w) if along_u else (w, s1)
            if first:
                pr.rapid_to(*p0); pr._emit("G0", z=0.05); pr.down(-z, plunge); first = False
            else:
                pr.line(*p0, feed)
            pr.line(*p1, feed)
        pr.up()
    if walls:                                                           # the wall pass, at the bottom, round the whole pocket
        z = list(pr.levels(depth, step))[-1]
        ring = [(a0, b0), (a1, b0), (a1, b1), (a0, b1), (a0, b0)]
        pr.rapid_to(*ring[0]); pr._emit("G0", z=0.05); pr.down(-z, plunge)
        for q in ring[1:]:
            pr.line(*q, feed)
        pr.up()
    pr.allow.append((sbox(u0 - 0.01, v0 - 0.01, u1 + 0.01, v1 + 0.01), -depth))
    inner = sbox(u0 + (0 if open_u0 else r + 0.02), v0 + (0 if open_v0 else r + 0.02), u1 - (0 if open_u1 else r + 0.02), v1 - (0 if open_v1 else r + 0.02))
    if not inner.is_empty and inner.area > 0: pr.must.append((inner.intersection(part), -depth + 0.004))


def finish(pr, out_dir):
    """audit (gouge 0, uncut 0, flute reach), write the file; returns the audit"""
    import os
    rep = audit(pr)
    with open(os.path.join(out_dir, pr.fname), "w", newline="\n") as f:
        f.write(pr.done())
    return rep


def flat_part(fname, title, box, cuts, up, u_ax, v_ax, uf, vf, tool, datum, setup, runs, name="part", outline=None,
              step=STEP, feed=FEED, plunge=PLUNGE, walls=False, lean=False, holddown=None):
    tl, (U, V, T) = frame(box, up, u_ax, v_ax, uf, vf, name)
    part = affinity.translate(outline if outline is not None else sbox(0, 0, U, V), OFF, OFF)
    datum = "X0 Y0 = the front-left FENCE corner; the part's corner sits 2 in off both fences (2x3x4 block); " + datum + "; Z0 = the part's UP face"
    pr = Prog(fname[:-3], title, "FLAT SPOILBOARD (Do-It-All bed)", tool, datum, setup + ". " + BLOCK, runs, (0, 0, U + 2 * OFF, V + 2 * OFF), part, T, holddown=holddown)
    pr.fname = fname
    fc = face_cuts(cuts, tl, (U, V, T))
    for rect, d, why in sorted(fc, key=lambda c: (c[0][0], c[0][1])):
        u0, v0, u1, v1 = rect
        deeper = unary_union([sbox(r_[0] + OFF, r_[1] + OFF, r_[2] + OFF, r_[3] + OFF) for r_, d_, _ in fc if d_ > d + 1e-4 and r_ != rect])
        pocket(pr, (u0 + OFF, v0 + OFF, u1 + OFF, v1 + OFF), d, U + 2 * OFF, V + 2 * OFF, part=part, removed=deeper, step=step, feed=feed, plunge=plunge,
               walls=walls, lean=lean)
    return pr, (U, V, T), fc


def leaf_tenon(fname, title, W, t, tw, tt, tl, runs, feeds=((70, 15), (70, 15), (60, 15)), step=0.25, tool=1):
    """Tenon centred on a W x t rail end, tw x tt, tl long - rail end-up on the vertical leaf (wardrobe V01-V05 method)."""
    pr = Prog(fname[:-3], title, "VERTICAL LEAF", tool, "X0 = rail EDGE (either), Y0 = rail FACE (either) - the tenon is centred both ways; Z0 = the END face",
              f"rail end-up on the leaf, end at least 2 in above the leaf clamps (the bit runs 1/2 in outside the rail to {tl:.3f} deep)",
              runs, (-1.2, -1.2, W + 1.2, t + 1.2), sbox(0, 0, W, t), 99)
    pr.fname = fname
    pr.g54_at = (2.0, 2.0)  # leaf: G54 at the rail corner, at least 2 in inside the machine travel (matches door_cam.py)
    tx0, tx1, ty0, ty1 = (W - tw) / 2, (W + tw) / 2, (t - tt) / 2, (t + tt) / 2
    ten = sbox(tx0, ty0, tx1, ty1)
    pr.floor = -(tl + 0.3)
    pr.allow.append((sbox(0, 0, W, t).difference(ten), -tl))
    pr.must.append((sbox(0, 0, W, t).difference(ten.buffer(0.02, join_style=2)), -tl + 0.004))
    for k, off in enumerate((pr.r + 0.55, pr.r + 0.27, pr.r)):    # outside in: the last loop is the finished tenon face
        pts = offset_path(ten, off); lead = (tx0 - 1.0, ty0 - 1.0)
        k0 = min(range(len(pts)), key=lambda i: math.dist(pts[i], lead)); pts = pts[k0:] + pts[:k0]
        pr.loop(pts, tl, step, feeds[k][0], feeds[k][1], lead=lead)
    return pr
