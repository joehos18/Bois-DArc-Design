"""TILTED LEAF JOBS (Joe 10-20: the Do-It-All table's folding leaf "tilts 0-90 deg ... primarily so the CNC cuts Domino-style and other
joinery"). Our own code. The leaf at ANY angle (single tilt, or tilt + the part turned on the leaf = compound) so the CNC cuts angled
mortises and tenons (splayed / raked chair and stool legs, angled aprons), Domino-style loose-tenon slots, dowel holes and splayed-box
dovetails with ORDINARY straight bits:

  THE IDEA   every joint has an AXIS (the way the bit goes into the wood). Tilt the leaf by A and turn the part on the leaf by the fence
             angle F until that axis stands plumb; then the joint is plain 2.5D work in the machine frame - pockets with vertical walls
             and flat floors - and the only things that change are WHERE the wood is (the part's faces are slanted) and what the spindle
             can reach. A is the angle between the joint axis and the face of the part that lies UP (away from the leaf); F turns the
             axis's lean toward the hinge. Any axis is reachable with A in 0..90 (the leaf folds DOWN until the two 45 deg bevels close).
  FRAMES     machine: X right, Y back, Z up, inches, X0 Y0 = front-left of the 47.5 x 47.5 cutting area, Z0 = the bed top.
             leaf:    lx = from the hinge line down the leaf, ly = machine Y, lz = out of the leaf's top face.
             part:    a board L x W x T, u along its length (grain), v across its width, w through its thickness; faces top (w = T),
                      bottom (w = 0), front (v = 0), back (v = W), end_a (u = 0), end_b (u = L).
  A JOINT    sits on one face at `at` (face coordinates), its axis leans by `rake` (along the face's first direction) and `splay` (along
             its second) from the face normal: top / bottom (u, v), front / back (u, w), end_a / end_b (v, w).
  ZERO       G54 X0 Y0 = a little LEFT of and in FRONT of the part's HIGHEST corner (named in words), Z0 = that corner - nothing on the
             part stands above Z0, so every rapid at Z0 + 0.75 clears it. Each program starts at the top of the wood over its own cut
             (no slow plunging through air).
  CHECKS     reach (the bit's lowest and highest tip with its stick-out), the gantry, the travel, the spindle nut and body against the
             part / leaf / bed, the part against the main bed, the cut against the leaf (through cuts go into a pine spoil board), the
             part clamped on the leaf; then our own audit on the REAL slanted wood and CozyCheck (cozycheck.py, read-only) with the
             slanted wood as stock steps.

Leaf mechanics Joe has not measured (hinge axis position, how low the spindle reaches, the gantry clearance, the spindle sizes, the
actuator lock) are SAFE DEFAULTS marked "Joe to confirm" in every READ FIRST; shopdata/fixtures/tilted_leaf.json overrides them."""
import datetime
import hashlib
import json
import math
import os
import re
import time

import numpy as np
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import unary_union

from . import bits as B
from . import geom as G
from . import toolpaths as TP

GEN_VERSION = "cozy-tilted-1"

LEAF_DEFAULTS = dict(
    hinge_x=33.8125,     # machine X of the hinge axis: the knuckle in the V of the 45 deg bevels, 1/16 right of the bed's hinge edge X 33.75
    hinge_z=0.0,         # the knuckle top is flush with the bed top (piano hinge mortised flush, R1.3)
    gap=0.0625,          # hinge axis -> the leaf's top edge
    leaf_w=14.375,       # the leaf 14-3/8 x 48 x 2-3/16 (R1.4, surfaced to the table's 2.1875)
    leaf_t=2.1875,
    leaf_y=[-0.25, 47.75],
    bed_x0=-0.25,
    bed_t=2.1875,
    tilt_range=[0.0, 90.0],  # folds DOWN about the hinge until the bevels close at 90
    nose_min=0.75,       # the collet-nut face's LOWEST height above the bed top (Z at its bottom limit)
    z_travel=6.299,      # Masso Z travel
    gantry_z=5.5,        # the underside of the gantry beam / Z carriage above the bed top: nothing on the part may stand higher
    nut_r=0.69, nut_h=0.8,        # ER20 collet nut, 35 mm
    body_r=1.575, body_h=8.0,     # the 80 mm 2.2 kW spindle body
    grip=0.25,           # shank showing between the flute and the nut (stick-out = flute + grip)
    clamp_min=2.5,       # at least this much of the part lies on the leaf (or all of it, if shorter)
    travel=[47.5, 47.5],
    spoil_t=0.5,         # the pine spoil board under a part with THROUGH cuts (solid wood only)
    tilt_round=0.1,      # the Huepar reads 0.1 deg: the CAM uses the angle Joe can set
    fence_round=0.5,     # a sliding bevel / pine fence block to 1/2 deg
    gauge="Huepar digital angle gauge",
    standins=("hinge_x", "nose_min", "gantry_z", "nut_r", "body_r", "grip"),   # T19: numbers Joe must measure
)
CONFIRM = {
    "hinge_x": "the hinge axis position (X 33-13/16, at the bed top) - measure from the left fence to the knuckle centre",
    "nose_min": "how low the collet nut goes: jog Z to its bottom limit and measure the nut face above the bed top (3/4 assumed)",
    "gantry_z": "the gantry beam / Z carriage underside above the bed top (5-1/2 assumed)",
    "nut_r": "the collet nut (35 mm ER20 assumed) and the spindle body (80 mm) - caliper them",
    "lock": "how the leaf locks at an angle (the 4 actuators hold it; a pine prop under the leaf edge for heavy cuts?)",
    "spoil_t": "through cuts need a 1/2 pine spoil board between the part and the leaf",
}
FACES = {                                    # outward normal, first and second in-face directions, (a, b) -> part point
    "top": ((0, 0, 1), (1, 0, 0), (0, 1, 0)),
    "bottom": ((0, 0, -1), (1, 0, 0), (0, 1, 0)),
    "front": ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    "back": ((0, 1, 0), (1, 0, 0), (0, 0, 1)),
    "end_a": ((-1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "end_b": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
}
FACE_WORDS = {"top": "TOP face", "bottom": "BOTTOM face", "front": "FRONT edge", "back": "BACK edge", "end_a": "END A", "end_b": "END B"}
KINDS = ("mortise", "domino", "tenon", "dowel", "dovetail_tails", "dovetail_pins")
EDITABLE = {"tool", "feed", "plunge", "depth_per_pass", "stepover"}
SAFE, CLEAR = 0.75, 0.15

# CASH's ADJUSTABLE-HEIGHT LIFT TABLE (TASK_008): the bed and the leaf hinged to it go DOWN together, so every height above measured
# at the table's zero (gantry_z, nose_min) rises by the drop, while the Z travel stays 6.299. Kept out of LEAF_DEFAULTS on purpose:
# a job that needs no drop keeps the very same cfg (and program hashes) it had before. Read with cfg.get(); set in
# shopdata/fixtures/tilted_leaf.json or per job ("leaf": {"table_drop": 4.5}).
LIFT_DEFAULTS = dict(
    table_drop="auto",   # how far Joe lowers the table from its zero: "auto" = the least (in 1/8 steps) the part needs, or a number
    table_drop_max=16.5, # the most it lowers: gantry 5-1/2 + 16-1/2 = 22 in under the gantry (TASK_008's 22 in table - Joe to measure)
)
CONFIRM_LIFT = "table_drop_max: how far Cash's lift table lowers from the height the leaf numbers were measured at (16-1/2 assumed: 22 in under the gantry)"


def leaf_config(shop_dir=None, over=None):
    """the leaf + spindle numbers: defaults, then shopdata/fixtures/tilted_leaf.json (Joe's measurements), then `over` (one job)"""
    cfg = dict(LEAF_DEFAULTS)
    measured = set()
    if shop_dir:
        p = os.path.join(shop_dir, "fixtures", "tilted_leaf.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                d = json.load(fh)
            cfg.update({k: v for k, v in d.items() if k in LEAF_DEFAULTS or k in LIFT_DEFAULTS})
            measured = set(d.get("measured", []))
    if over:
        cfg.update({k: v for k, v in over.items() if k in LEAF_DEFAULTS or k in LIFT_DEFAULTS})
    cfg["to_confirm"] = [v for k, v in CONFIRM.items() if k not in measured]
    return cfg


def table_drop(cfg, ztop, tools):
    """how far Cash's lift table must go DOWN for a part standing `ztop` above the bed (at the table's zero) cut by `tools`:
    0 when it fits as it is, else the least drop in 1/8 steps that clears the gantry and keeps the part's top + 3/4 inside every bit's
    Z travel. A number in cfg["table_drop"] is Joe's own setting and is used as it is."""
    fixed = cfg.get("table_drop", LIFT_DEFAULTS["table_drop"])
    if fixed is not None and fixed != "auto":
        return float(fixed)
    need = ztop - (cfg["gantry_z"] - 0.25)
    for t in tools:
        need = max(need, ztop + SAFE - (cfg["nose_min"] + cfg["z_travel"] - stickout(t, cfg)))
    return 0.0 if need <= 1e-9 else math.ceil(need * 8.0 - 1e-6) / 8.0


# ================================================================================ part frame + the joint axis
def _u(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    if n < 1e-12:
        raise ValueError("zero vector")
    return v / n


def face_point(face, at, dims):
    """the part point at face coordinates `at` (default the face centre)"""
    L, W, T = dims
    ext = {"top": (L, W), "bottom": (L, W), "front": (L, T), "back": (L, T), "end_a": (W, T), "end_b": (W, T)}[face]
    a, b = (ext[0] / 2.0, ext[1] / 2.0) if at is None else (float(at[0]), float(at[1]))
    if not (-1e-9 <= a <= ext[0] + 1e-9 and -1e-9 <= b <= ext[1] + 1e-9):
        raise ValueError(f"the joint at ({a:g}, {b:g}) is off the {FACE_WORDS[face]} ({ext[0]:g} x {ext[1]:g})")
    return np.array({"top": (a, b, T), "bottom": (a, b, 0.0), "front": (a, 0.0, b), "back": (a, W, b),
                     "end_a": (0.0, a, b), "end_b": (L, a, b)}[face], float)


def joint_axis(face, rake=0.0, splay=0.0):
    """o = the joint's OUT-of-wood direction (the bit comes down along -o): the face normal leaned by rake (along the face's first
    direction) and splay (along its second)"""
    n, e1, e2 = (np.array(v, float) for v in FACES[face])
    if abs(rake) >= 75 or abs(splay) >= 75:
        raise ValueError("rake / splay: under 75 deg (a joint that steep belongs on another face)")
    return _u(n + math.tan(math.radians(rake)) * e1 + math.tan(math.radians(splay)) * e2)


def leaf_matrix(A):
    """leaf -> machine rotation: lx -> (cos A, 0, -sin A) (down the leaf), ly -> Y, lz -> (sin A, 0, cos A)"""
    a = math.radians(A)
    return np.array([[math.cos(a), 0.0, math.sin(a)], [0.0, 1.0, 0.0], [-math.sin(a), 0.0, math.cos(a)]])


def orientations(o, dims, cfg):
    """every way the part can lie on the leaf so that o stands plumb: (face up, A, part->leaf rotation, F), best first (a big face down,
    then a simple angle)"""
    L, W, T = dims
    out = []
    lo, hi = cfg["tilt_range"]
    for up, (n, e1, e2) in FACES.items():
        N = np.array(n, float)
        c = float(np.clip(o @ N, -1.0, 1.0))
        A = math.degrees(math.acos(c))
        if A > hi + 1e-6 or A < lo - 1e-6:
            continue
        p = o - c * N
        if np.linalg.norm(p) < 1e-9:                       # flat (A = 0): the part's longer in-face side runs front-back (along the leaf)
            a1, a2 = np.array(e1, float), np.array(e2, float)
            l1, l2 = abs(a1 @ np.array(dims)), abs(a2 @ np.array(dims))
            lx = a2 if l1 >= l2 else a1
        else:
            lx = -_u(p)                                      # the axis leans TOWARD the hinge (up the leaf)
        ly = np.cross(N, lx)
        Rpl = np.vstack([lx, ly, N])                         # part -> leaf
        area = {"top": L * W, "bottom": L * W, "front": L * T, "back": L * T, "end_a": W * T, "end_b": W * T}[up]
        out.append(dict(up=up, down=_opposite(up), A=A, Rpl=Rpl, area=area))
    out.sort(key=lambda d: (-round(d["area"], 6), min(abs(d["A"]), abs(90 - d["A"]))))
    return out


def _opposite(f):
    return {"top": "bottom", "bottom": "top", "front": "back", "back": "front", "end_a": "end_b", "end_b": "end_a"}[f]


def fence_angle(Rpl):
    """the angle (deg, 0..90) between the part's LENGTH and the hinge line, measured on the leaf face, + which end points up the leaf"""
    u_leaf = Rpl @ np.array([1.0, 0.0, 0.0])                # the part's u axis in leaf coordinates
    ip = u_leaf[:2]
    if np.linalg.norm(ip) < 1e-9:
        return None, "the part's length stands straight out of the leaf"
    ang = math.degrees(math.atan2(abs(ip[0]), abs(ip[1])))  # 0 = along the hinge (front-back), 90 = square to it (down the leaf)
    up_end = "END B" if ip[0] < 0 else "END A"              # -lx = toward the hinge
    return ang, up_end


def snap_rotation(o, Rpl, cfg):
    """the angles Joe can SET (tilt to the Huepar's 0.1, fence to 1/2 deg): the rotation those give and the axis it really cuts"""
    N = Rpl[2]
    A = math.degrees(math.acos(float(np.clip(o @ N, -1, 1))))
    As = round(A / cfg["tilt_round"]) * cfg["tilt_round"]
    As = min(max(As, cfg["tilt_range"][0]), cfg["tilt_range"][1])
    # the fence: turn the part about the leaf normal so its length sits at the rounded angle (same quadrant)
    u_leaf = Rpl @ np.array([1.0, 0.0, 0.0])
    ip = u_leaf[:2]
    Rpl2 = Rpl
    if np.linalg.norm(ip) > 1e-9:
        ang = math.atan2(ip[0], ip[1])
        target = math.radians(round(math.degrees(ang) / cfg["fence_round"]) * cfg["fence_round"])
        d = target - ang
        for dd in (d, -d):
            c, s_ = math.cos(dd), math.sin(dd)
            R2 = np.array([[c, -s_, 0.0], [s_, c, 0.0], [0.0, 0.0, 1.0]]) @ Rpl
            u2 = (R2 @ np.array([1.0, 0.0, 0.0]))[:2]
            if abs(math.atan2(u2[0], u2[1]) - target) < 1e-7:
                Rpl2 = R2
                break
    Rm = leaf_matrix(As) @ Rpl2
    o_cut = Rm.T @ np.array([0.0, 0.0, 1.0])
    err = math.degrees(math.acos(float(np.clip(o_cut @ o, -1, 1))))
    return As, Rpl2, Rm, o_cut, err


# ================================================================================ placing the part on the leaf
class Pose:
    """the part on the leaf: machine(q) = O + Rm q (q in part coordinates)"""

    def __init__(self, dims, Rpl, A, s, t, cfg, spoil):
        self.dims = np.array(dims, float)
        self.A, self.Rpl, self.cfg, self.spoil = A, Rpl, cfg, spoil
        self.M = leaf_matrix(A)
        self.Rm = self.M @ Rpl
        V = self.verts_part()
        lz0 = (V @ Rpl[2]).min()
        self.c = spoil - lz0                                  # the down face lies on the spoil board (or the leaf)
        self.s, self.t = s, t
        self.hinge = np.array([cfg["hinge_x"], 0.0, cfg["hinge_z"]])
        self.O = self.hinge + self.M @ np.array([s, t, self.c])

    def verts_part(self):
        L, W, T = self.dims
        return np.array([[x, y, z] for x in (0, L) for y in (0, W) for z in (0, T)], float)

    def to_m(self, q):
        return self.O + np.asarray(q, float) @ self.Rm.T

    def to_part(self, P):
        return (np.asarray(P, float) - self.O) @ self.Rm

    def to_leaf(self, P):
        return (np.asarray(P, float) - self.hinge) @ self.M

    def leaf_extent(self):
        """the part's lx range on the leaf"""
        lx = self.verts_part() @ self.Rpl[0] + self.s
        return float(lx.min()), float(lx.max())

    def rays(self, X, Y):
        """vertical rays through machine (X, Y): (z_top, z_bottom) of the part, nan where the ray misses it"""
        X, Y = np.asarray(X, float), np.asarray(Y, float)
        P0 = np.stack([X, Y, np.zeros_like(X)], -1)
        q0 = (P0 - self.O) @ self.Rm
        d = self.Rm.T @ np.array([0.0, 0.0, 1.0])
        tmin = np.full(X.shape, -1e9)
        tmax = np.full(X.shape, 1e9)
        for k in range(3):
            if abs(d[k]) < 1e-12:
                bad = (q0[..., k] < -1e-9) | (q0[..., k] > self.dims[k] + 1e-9)
                tmin = np.where(bad, 1e9, tmin)
                continue
            t1 = (0.0 - q0[..., k]) / d[k]
            t2 = (self.dims[k] - q0[..., k]) / d[k]
            tmin = np.maximum(tmin, np.minimum(t1, t2))
            tmax = np.minimum(tmax, np.maximum(t1, t2))
        hit = tmax >= tmin - 1e-12
        return np.where(hit, tmax, np.nan), np.where(hit, tmin, np.nan)

    def inside(self, P, pad=0.0):
        q = self.to_part(P)
        return np.all((q >= -pad) & (q <= self.dims + pad), axis=-1)

    def footprint(self, z_above=None):
        """the part's outline seen from above (machine XY); with z_above only the wood above that height"""
        V = self.verts_part()
        P = self.to_m(V)
        if z_above is None:
            return MultiPoint([tuple(p[:2]) for p in P]).convex_hull
        pts = [p[:2] for p in P if p[2] >= z_above]
        L, W, T = self.dims
        edges = [(i, j) for i in range(8) for j in range(i + 1, 8) if np.sum(np.abs(V[i] - V[j]) > 1e-9) == 1]
        for i, j in edges:
            a, b = P[i], P[j]
            if (a[2] - z_above) * (b[2] - z_above) < 0:
                t = (z_above - a[2]) / (b[2] - a[2])
                pts.append((a + t * (b - a))[:2])
        if len(pts) < 3:
            return Polygon()
        return MultiPoint([tuple(p) for p in pts]).convex_hull


# ================================================================================ the joints -> cuts (machine XY, heights)
def _bit_for_width(width, depth):
    """the straight bit for a slot / mortise `width` wide and `depth` deep: (tool, why)"""
    if width >= 0.255 and depth <= B.reach(2) + 1e-6:
        return 2, f"T2 1/4 upcut: fits the {width:.3f} slot, lifts the chips out of a {depth:.3f} deep hole (its flute is {B.reach(2):g})"
    # T3 is the 1/4 upcut with the 2 in cut (E251), not a 3/8 bit: any slot the 1/4 fits, past T2's flute (TASK_008)
    if width >= 0.255 and depth <= B.reach(3) + 1e-6:
        return 3, f"T3 1/4 upcut, 2 in cut: fits the {width:.3f} slot up to {B.reach(3):g} in deep (past T2's {B.reach(2):g} flute)"
    if width >= 0.505 and depth <= B.reach(1) + 1e-6:
        return 1, f"T1 1/2 compression: the slot is {width:.3f} wide and {depth:.3f} deep - past T3's {B.reach(3):g} cut"
    if width >= 0.505 and depth <= B.reach(47) + 1e-6:
        return 47, (f"T47 1/2 upcut, 7 in long: the slot is {width:.3f} wide and {depth:.3f} deep - past T1's {B.reach(1):g} flute "
                    f"(reduced neck, {B.reach(47):g} reach; set it to the stick-out the setup names)")
    if width >= 0.505:
        return 1, f"T1 1/2 compression: the slot is {width:.3f} wide and {depth:.3f} deep - past every bit we have (the checks say so)"
    if width >= 0.255:
        raise ValueError(f"{depth:.3f} deep in a {width:.3f} slot: past the 1/4 bits' flutes (T3 cuts {B.reach(3):g}) and too narrow for the 1/2 bit")
    if width >= 0.13:
        if depth <= B.reach(4) + 1e-6:
            return 4, f"T4 1/8: the slot is only {width:.3f} wide"
        if depth <= B.reach(6) + 1e-6:
            return 6, f"T6 1/8 (17 mm flute): the slot is only {width:.3f} wide and {depth:.3f} deep - past T4's {B.reach(4):g}"
        raise ValueError(f"{depth:.3f} deep in a {width:.3f} slot: past the 1/8 bits' flutes ({B.reach(6):g} at most)")
    raise ValueError(f"a {width:.3f} wide slot is narrower than our 1/8 bit")


def _rounded_rect(lc, wc, r):
    b = box(-lc / 2, -wc / 2, lc / 2, wc / 2)
    if r <= 0:
        return b
    return b.buffer(-r, join_style="mitre").buffer(r, quad_segs=24) if min(lc, wc) > 2 * r else b


class Frame2:
    """a joint's cross-section frame: local (a, b) -> machine XY (a along c1, b along c2), origin on the axis"""

    def __init__(self, pose, E, e1, o_cut):
        c1 = _u(e1 - (e1 @ o_cut) * o_cut)
        c2 = np.cross(o_cut, c1)
        self.c1m = pose.Rm @ c1
        self.c2m = pose.Rm @ c2
        self.Em = pose.to_m(E)

    def poly(self, g):
        from shapely import affinity
        a, b = self.c1m[:2], self.c2m[:2]
        return affinity.affine_transform(g, [a[0], b[0], a[1], b[1], self.Em[0], self.Em[1]])

    def xy(self, a, b):
        return self.Em[:2] + a * self.c1m[:2] + b * self.c2m[:2]


def joint_cuts(pose, j, o_cut, mat="pine"):
    """one joint -> [cut]: dict(name, label, tool, kind pocket | drill | ramp, region (machine XY), floor (machine z) or ramp, through,
    why{}, keep (where the wood must stay))"""
    kind = j["kind"]
    dims = tuple(pose.dims)
    face = j["face"]
    n, e1, e2 = (np.array(v, float) for v in FACES[face])
    E = face_point(face, j.get("at"), dims)
    fr = Frame2(pose, E, e1, o_cut)
    zE = fr.Em[2]
    cuts = []
    why = {}
    fit = float(j.get("fit", 0.004))
    lean_t = math.tan(math.acos(float(np.clip(o_cut @ n, -1.0, 1.0))))        # the mouth's slope: how much deeper its high side is
    if kind in ("mortise", "domino"):
        if kind == "domino":
            t_, w_ = _domino_size(j)
            play = float(j.get("play", 0.04))
            lc, wc = w_ + play, t_ + 2 * fit
            tool, why["tool"] = _bit_for_width(wc, float(j["depth"]) + (lc / 2 + 0.13) * lean_t)
            cnt, spc = int(j.get("count") or 1), float(j.get("spacing") or 0.0)
            if cnt > 1 and spc < lc + 0.25 - 1e-9:
                raise ValueError(f"{cnt} slots {spc:.3f} apart: each is {lc:.3f} long - 1/4 of wood between them needs {lc + 0.25:.3f}")
            slot = LineString([_along(j, -(lc - wc) / 2, 0), _along(j, (lc - wc) / 2, 0)]).buffer(wc / 2, quad_segs=24)
            frames = [Frame2(pose, Ek, e1, o_cut) for Ek in _elements(j, face, E, dims, cnt, spc)]
            regs = [fk.poly(slot) for fk in frames]
            reg = unary_union(regs)
            why["shape"] = (f"Domino-style slot {lc:.3f} x {wc:.3f} with round ends (a {t_:.3f} x {w_:.3f} loose tenon: {fit:.3f} a side, "
                            f"{play:.3f} play along its width for glue and the glue-up)")
            label = "Domino Slot"
        else:
            lc, wc = float(j["length"]), float(j["width"])
            tool, why["tool"] = _bit_for_width(wc, float(j.get("depth") or min(dims) * 0.9) + (max(lc, wc) / 2 + 0.13) * lean_t)
            r = B.bit(tool)["dia"] / 2.0
            if j.get("corners", "dogbone") == "round":
                reg = fr.poly(_rounded_rect(lc, wc, r + 0.002))
                why["corners"] = f"round corners r {r + 0.002:.3f} - round the tenon's corners to match (Tenon: corners round)"
            else:
                from . import extras as X
                reg = fr.poly(X.dogbones(box(-lc / 2, -wc / 2, lc / 2, wc / 2), 2 * r, "inside"))
                why["corners"] = "dogbones in the four corners so a square tenon seats; the tenon's shoulders hide them"
            label = "Mortise"
        through = bool(j.get("through"))
        if kind != "domino":
            frames, regs = [fr], [reg]
        if through:
            floors = [_lower_min(pose, rk) - 0.035 for rk in regs]
            why["depth"] = "THROUGH: 0.035 past the far face into the pine spoil board"
        else:
            floors = [float(fk.Em[2] - float(j["depth"])) for fk in frames]
            why["depth"] = (f"{float(j['depth']):.4f} deep along the joint's axis from where it enters the {FACE_WORDS[face]}"
                            + (" - each slot from its own mouth" if len(frames) > 1 else ""))
        if len(frames) > 1:
            label = "Domino Slots"
        cuts.append(dict(name=kind, label=label, tool=tool, kind="pocket", region=reg, floor=min(floors), through=through, why=why,
                         parts=[dict(region=rk, floor=fl_) for rk, fl_ in zip(regs, floors)] if len(frames) > 1 else None))
    elif kind == "dowel":
        d = float(j["dia"])
        cnt = int(j.get("count", 1))
        sp = float(j.get("spacing", 0.0))
        if j.get("depth") is None or not math.isfinite(float(j["depth"])):
            raise ValueError("missing or nonfinite depth")      # L27 (Esme 11-03): refused in the checks' words, as the Rust port does
        dep = float(j["depth"])
        frames = [Frame2(pose, Ek, e1, o_cut) for Ek in _elements(j, face, E, dims, cnt, sp)]
        tool = next((t for t in (2, 1, 4) if abs(B.bit(t)["dia"] - d) <= 0.005), None)
        through = bool(j.get("through"))
        regs = [fk.poly(Point(0, 0).buffer(d / 2.0 + (0.0 if tool else fit), quad_segs=32)) for fk in frames]
        holes = unary_union(regs)
        floors = [(_lower_min(pose, rk) - 0.035) if through else float(fk.Em[2] - dep) for fk, rk in zip(frames, regs)]
        parts = [dict(region=rk, floor=fl_, point=tuple(fk.Em[:2])) for fk, rk, fl_ in zip(frames, regs, floors)]
        if tool:
            if dep > B.reach(tool) - 0.02 and not through:
                raise ValueError(f"dowel holes {dep:.3f} deep: past T{tool}'s flute")
            why["tool"] = f"T{tool} is the hole's size ({d:.3f}): drilled straight down the axis in pecks"
            cuts.append(dict(name="dowel", label="Dowel Holes", tool=tool, kind="drill", region=holes, points=[p_["point"] for p_ in parts],
                             floor=min(floors), through=through, why=why, parts=parts))
        else:
            tool, why["tool"] = _bit_for_width(d, dep + (d / 2 + 0.13) * lean_t)
            why["fit"] = f"{fit:.3f} over the dowel's {d:.3f} (fluted dowel pins)"
            cuts.append(dict(name="dowel", label="Dowel Holes", tool=tool, kind="pocket", region=holes, floor=min(floors), through=through,
                             why=why, parts=parts))
        why["depth"] = (f"{dep:.4f} deep along the axis, each hole from its own mouth" if not through else "THROUGH into the spoil board")
    elif kind == "tenon":
        if face not in ("end_a", "end_b"):
            raise ValueError("a tenon grows on a part's END (face end_a or end_b)")
        th, wd, tl = float(j["thick"]), float(j["width"]), float(j["length"])
        corners = j.get("corners", "square")
        ten0 = box(-wd / 2, -th / 2, wd / 2, th / 2)
        if corners == "round":
            ten0 = _rounded_rect(wd, th, 0.127)
        ten = fr.poly(ten0)
        zt, _ = _envelope_on(pose, ten)
        z_end_min = float(np.nanmin(zt))
        if j.get("shoulder") is not None:
            z_sh = zE - float(j["shoulder"])
            if z_sh + tl > z_end_min + 1e-4:
                raise ValueError(f"the tenon would be short: its end is {z_sh + tl - z_end_min:.3f} past the wood on the low side - "
                                 "a longer part or a deeper shoulder")
        else:
            z_sh = z_end_min - tl
        trim = float(np.nanmax(zt)) > z_sh + tl + 0.002
        above = pose.footprint(z_sh)
        zone = above.buffer(0.31, join_style="mitre")
        clear = zone.difference(ten)
        dep_sh = _upper_max(pose, clear) - z_sh
        tool = 1 if dep_sh > B.reach(2) - 0.05 and _fits(clear, 0.5) else 2
        if tool == 1 and dep_sh > B.reach(1) - 0.02 and dep_sh <= B.reach(47) - 0.02:
            tool = 47                                          # TASK_008: a deep shoulder on a tall beam - the 7 in long 1/2
        if tool == 2 and dep_sh > B.reach(2) - 0.02:
            if dep_sh > B.reach(3) - 0.02:
                raise ValueError(f"the shoulders are {dep_sh:.3f} below the wood - past the 1/4 bits' flutes (T3 cuts {B.reach(3):g}) "
                                 "and no room for the 1/2")
            tool = 3                                           # TASK_008: the 1/4 with the 2 in cut, where the 1/2 has no room
        why["tool"] = (f"T{tool} {dict([(1, '1/2 compression'), (47, '1/2 upcut, 7 in long'), (3, '1/4 upcut, 2 in cut')]).get(tool, '1/4 upcut')}: "
                       f"clears {dep_sh:.3f} down to the shoulder around the tenon")
        why["shoulder"] = ("the shoulder is square to the TENON's axis (flat in the machine): with the tenon angled to the part, the "
                           f"part's own faces meet it at the angle; tenon {th:.4f} x {wd:.4f} x {tl:.4f} long")
        if trim:
            tt, twhy = (2, "T2 1/4 trims the tenon's end square to its axis (the part's end was cut square to the PART)")
            cuts.append(dict(name="tenon_end", label="Tenon End", tool=tt, kind="pocket", region=ten.buffer(0.2, join_style="mitre"),
                             floor=z_sh + tl, through=False,
                             why=dict(tool=twhy, depth=f"the tenon comes out {tl:.4f} long on every side")))
        cuts.append(dict(name="tenon", label="Tenon Shoulders", tool=tool, kind="pocket", region=clear, floor=z_sh, through=False, why=why,
                         keep=ten))
    elif kind in ("dovetail_tails", "dovetail_pins"):
        cuts += _dovetail_cuts(pose, j, o_cut, fr, E)
    else:
        raise ValueError(f"joint kind {kind!r}: one of {KINDS}")
    return cuts


def _domino_size(j):
    """(thick, wide) inches: '8x22' / '8x22x50' (mm), 'CD-12' / 'CD-12 x 2 x 3' (the shop's Cozy Dominos), or thick + width"""
    if j.get("size"):
        from ..addins import loose_tenons as LT
        s = str(j["size"]).strip().upper().replace(" ", "").replace("MM", "")
        if s.startswith("CD-"):
            d = LT.parse_size(s)
            return d["t"], float(j.get("width") or d["w"])
        a = s.split("X")
        if len(a) < 2:
            raise ValueError(f"Domino size {j['size']}: thick x wide in mm (8x22) or CD-12 / CD-16")
        return float(a[0]) / 25.4, float(a[1]) / 25.4
    return float(j["thick"]), float(j["width"])


def _elements(j, face, E, dims, cnt, spacing):
    """the entry points of a row of slots / holes ON the face (along its first direction, or its second when along = e2)"""
    n_, e1_, e2_ = (np.array(v, float) for v in FACES[face])
    d_ = e2_ if j.get("along") == "e2" else e1_
    pts = [E + (k_ - (cnt - 1) / 2.0) * spacing * d_ for k_ in range(cnt)]
    for q in pts:
        if np.any(q < -1e-6) or np.any(q > np.array(dims) + 1e-6):
            raise ValueError(f"{cnt} at {spacing:.3f} apart run off the {FACE_WORDS[face]}")
    return pts


def _along(j, a, b):
    """(a, b) local -> turned so a long side follows the face's SECOND direction when along = e2"""
    return (b, a) if j.get("along") == "e2" else (a, b)


def _fits(reg, dia):
    return not G.offset(reg, -dia / 2.0).is_empty


def _grid(reg, res=0.02):
    x0, y0, x1, y1 = reg.bounds
    xs = np.arange(x0, x1 + res, res)
    ys = np.arange(y0, y1 + res, res)
    X, Y = np.meshgrid(xs, ys)
    from shapely import contains_xy
    m = contains_xy(reg, X, Y)
    return X[m], Y[m]


def _envelope_on(pose, reg, res=0.02):
    """(z_top, z_bottom) of the part over the region's grid + its boundary points"""
    X, Y = _grid(reg, res)
    bx, by = [], []
    for P in G.polys(reg):
        c = np.asarray(P.exterior.coords)
        bx.append(c[:, 0])
        by.append(c[:, 1])
    if bx:
        X = np.r_[X, np.concatenate(bx)]
        Y = np.r_[Y, np.concatenate(by)]
    return pose.rays(X, Y)


def _upper_max(pose, reg):
    zt, _ = _envelope_on(pose, reg)
    return float(np.nanmax(zt)) if np.isfinite(zt).any() else -1e9


def _lower_min(pose, reg):
    _, zb = _envelope_on(pose, reg)
    if not np.isfinite(zb).any():
        raise ValueError("the cut misses the part")
    return float(np.nanmin(zb))


_QUARTER = {2: "1/4 upcut", 3: "1/4 upcut, 2 in cut"}


def _quarter_bit(depth, allow):
    """the 1/4 straight bit for dovetail sockets `depth` deep: T2, or T3 (the same 1/4 cutter, 2 in cut) for a board thicker than T2's
    flute - a thick or steeply splayed box (TASK_008). Past T3 it stays T2 and the checks refuse it with the numbers."""
    if depth <= B.reach(2) + allow + 1e-6:
        return 2
    return 3 if depth <= B.reach(3) + allow + 1e-6 else 2


def _dovetail_cuts(pose, j, o_cut, fr, E):
    """SPLAYED-BOX DOVETAILS (one board leans by `splay` about the corner line): the TAIL board lies face down on the leaf tilted by the
    splay so the tails' flanks stand plumb - its sockets are cleared THROUGH along the slide direction (spoil board under it), the end
    trimmed to the slide plane; the PIN board stands END UP (leaf 90) and its sockets' floor follows the leaning tail board's inner face
    (a raster that steps down across the thickness, never above the plane)."""
    from . import dovetails as DV
    from shapely import affinity
    L, W, T = pose.dims
    sp = float(j.get("splay_box", 0.0))
    Tp = float(j["pin_t"])                                   # the PIN board's thickness = the tails' length
    Tq = float(j.get("tail_t", T))                           # the TAIL board's thickness
    lay = DV.layout(W if j["kind"] == "dovetail_tails" else W, Tp, j.get("count"), j.get("angle"), float(j.get("pin_narrow", 0.375)),
                    j.get("edge"), "flat", 0.25)
    why = dict(layout=f"{lay['count']} tails at {lay['angle']:.1f} deg, {lay['tail_tip']:.3f} wide at the end, pins {lay['pin_narrow']:.3f} "
                      f"at the end; tails {Tp:.4f} long = the pin board's thickness (through)")
    if j["kind"] == "dovetail_tails":
        if j["face"] not in ("top", "bottom"):
            raise ValueError("tails: the joint face is the board's top or bottom (the slide leans along its length)")
        end = j.get("end", "end_b")
        # cross-section: a = along v (the corner line), b = from the tip line INTO the board
        o = o_cut
        cv = pose.Rm @ np.array([0.0, 1.0, 0.0])
        uin = np.array([-1.0, 0.0, 0.0]) if end == "end_b" else np.array([1.0, 0.0, 0.0])
        cb = _u(uin - (uin @ o) * o)
        cbm = pose.Rm @ cb
        # the tip line: the end face's corners, as far in as the deeper one (the other corner's wedge is trimmed away)
        xe = L if end == "end_b" else 0.0
        corners = [np.array([xe, 0.0, 0.0]), np.array([xe, 0.0, T])]
        bvals = [float((c - np.array([xe, 0.0, 0.0])) @ cb) for c in corners]
        btip = max(bvals)
        wedge = max(bvals) - min(bvals)
        base = pose.to_m(np.array([xe, 0.0, 0.0]))
        a, b = cv[:2], cbm[:2]
        o2 = base[:2] + btip * b

        def tomach(g):
            return affinity.affine_transform(g, [a[0], b[0], a[1], b[1], o2[0], o2[1]])
        m = 0.25 + 0.06 + wedge
        tails = [DV.tail_poly(lay, k, -m, Tp + 0.002) for k in range(lay["count"])]
        zone = box(-m, -m, W + m, Tp)
        waste = zone.difference(unary_union(tails))
        from . import extras as X
        waste = X.dogbones(waste, 0.25, "inside")
        reg = tomach(waste)
        floor = _lower_min(pose, reg) - 0.035
        dv_tool = _quarter_bit(_upper_max(pose, reg) - floor, 0.04)
        why.update(tool=f"T{dv_tool} {_QUARTER[dv_tool]} clears the sockets THROUGH (the tails' flanks follow the slide - the leaf tilt makes them plumb)",
                   depth="through the tail board along the slide direction, 0.035 into the pine spoil board",
                   end=(f"the board's end is trimmed to the slide plane ({wedge:.3f} wedge)" if wedge > 0.002 else "square end"))
        return [dict(name="tails", label="Sockets", tool=dv_tool, kind="pocket", region=reg, floor=floor, through=True, why=why,
                     keep=tomach(unary_union(tails).intersection(box(-1, 0.0, W + 1, Tp)).difference(waste)))]
    # PINS: the pin board END UP, its outer face (w = 0) toward the front; sockets from dovetails.pin_sockets in (v, w)
    if j["face"] not in ("end_a", "end_b"):
        raise ValueError("pins: the joint face is the pin board's end (end_a / end_b), the board stands end up")
    socks, _ = DV.pin_sockets(lay, T, "through", None, float(j.get("clearance", 0.004)), 0.0, 0.0, 0.25)
    # (a, b) on the end face = (v, w) about its centre -> shift the sockets (drawn from v 0, w 0) by the face centre
    from shapely import affinity as AF
    socks_c = AF.translate(socks, -W / 2.0 if j.get("at") is None else -float(j["at"][0]), -T / 2.0 if j.get("at") is None else -float(j["at"][1]))
    reg = fr.poly(socks_c)
    tq = Tq / math.cos(math.radians(sp))
    tsp = math.tan(math.radians(sp))
    zE = fr.Em[2]
    b0 = (-T / 2.0 if j.get("at") is None else -float(j["at"][1]))       # b of the outer face (w = 0)
    ramp = dict(origin=fr.Em[:2].tolist(), dir=fr.c2m[:2].tolist(), b0=b0, z0=zE - tq, slope=-tsp, b_lo=b0, b_hi=b0 + T)
    zlow = zE - tq - max(0.0, T * tsp)
    dv_tool = _quarter_bit(_upper_max(pose, reg) - (zlow if sp else zE - tq), 0.0)
    why.update(tool=f"T{dv_tool} {_QUARTER[dv_tool]}: the waste between the pins, its flanks lean through the thickness (a straight bit follows the trapezoid)",
               depth=(f"down to the tail board's inner face: {tq:.4f} at the outer face" + (f", {T * tsp:+.4f} more across the {T:.3f} "
                      f"thickness (splay {sp:g} deg - the floor steps down across the board 1/32 at a time, never above the plane; right at the "
                      f"flanks up to {0.125 * tsp:.3f} below it so the tails always seat)" if sp else "")))
    return [dict(name="pins", label="Sockets", tool=dv_tool, kind="ramp" if sp else "pocket", region=reg, floor=zlow if sp else zE - tq,
                 ramp=ramp if sp else None, through=False, why=why)]


# ================================================================================ solving one joint: orientation, placement, checks
def stickout(tool, cfg):
    return float(B.reach(tool)) + cfg["grip"]


def solve(dims, j, cfg, part_name="part"):
    """the best way to cut joint j on the leaf: orientation (A, fence), slide along the leaf, Y, the cuts in machine XY, every check.
    Returns a dict (raises ValueError when no placement passes, with the checks that failed)."""
    if j["kind"] == "dovetail_tails":
        o = joint_axis(j["face"], float(j.get("splay_box", 0.0)) * (1 if j.get("end", "end_b") == "end_b" else -1), 0.0)
    elif j["kind"] == "dovetail_pins":
        o = joint_axis(j["face"], 0.0, 0.0)
    else:
        o = joint_axis(j["face"], float(j.get("rake", 0.0)), float(j.get("splay", 0.0)))
    cands = orientations(o, dims, cfg)
    if j.get("face_down"):
        cands = [c for c in cands if c["down"] == j["face_down"]] or cands
    tried, lifted = [], []
    for c in cands:
        As, Rpl, Rm, o_cut, err = snap_rotation(o, c["Rpl"], cfg)
        through = _has_through(j)
        spoil = cfg["spoil_t"] if through else 0.0
        res = _place(dims, j, cfg, As, Rpl, o_cut, spoil)
        res.update(up=c["up"], down=c["down"], A=As, A_exact=c["A"], axis_err=err, o=o.tolist(), o_cut=o_cut.tolist(), spoil=spoil)
        if res["ok"]:
            if not res.get("table_drop"):
                return res                                     # as before TASK_008: the first way that needs no lift-table move
            lifted.append(res)                                 # passes only with the table down - keep looking for one that does not
            continue
        tried.append(res)
    if lifted:
        return min(lifted, key=lambda r: r["table_drop"])      # the least table move (ties: the first orientation, as always)
    best = min(tried, key=lambda r: len(r["fails"])) if tried else None
    why = []
    for r in ([best] if best else []) + tried:                  # the closest miss first, then every other kind of reason seen
        for f_ in r["fails"] + r.get("seen", []):
            k_ = re.sub(r"-?\d+(\.\d+)?", "#", f_)
            if k_ not in {re.sub(r"-?\d+(\.\d+)?", "#", w) for w in why}:
                why.append(f_)
    raise ValueError(f"{part_name}: no way to cut this joint on the leaf passes the checks - " + ("; ".join(why[:5]) if why else "no orientation"))


def _has_through(j):
    return bool(j.get("through")) or j["kind"] == "dovetail_tails"


def _place(dims, j, cfg, A, Rpl, o_cut, spoil):
    """slide the part along the leaf (and pick its Y) until every check passes: of the slides that pass, the one with the most of the
    part ON the leaf (clamping), then the lowest (the least standing up)"""
    L, W, T = dims
    lw = cfg["leaf_w"]
    probe = Pose(dims, Rpl, A, 0.0, 0.0, cfg, spoil)
    lx0, lx1 = probe.leaf_extent()
    ly = probe.verts_part() @ Rpl[1]
    ymid = (cfg["leaf_y"][0] + cfg["leaf_y"][1]) / 2.0
    t = ymid - (ly.min() + ly.max()) / 2.0
    if j.get("y") is not None:                                 # Joe's Y for the joint
        E = face_point(j["face"], j.get("at"), dims)
        t = float(j["y"]) - float(E @ Rpl[1])
    lo = cfg["gap"] - lx1 + 0.25                               # at least 1/4 on the leaf ...
    hi = cfg["gap"] + lw - lx0 - 0.25                          # ... and not past its far edge by all of it
    best = None
    seen = {}
    pose0 = Pose(dims, Rpl, A, 0.0, t, cfg, spoil)
    try:
        cuts0 = joint_cuts(pose0, j, o_cut)                   # the cuts at slide 0; sliding only moves them along the leaf
    except ValueError as e:
        return dict(ok=False, fails=[str(e)], cuts=[])

    def at(s_, spindle=True):
        nonlocal best
        pose = Pose(dims, Rpl, A, float(s_), t, cfg, spoil)
        d = pose.M @ np.array([float(s_), 0.0, 0.0])
        r = _check(pose, j, cfg, o_cut, [_shift(c, d) for c in cuts0], spindle)
        if r["ok"]:
            r.update(pose=pose, s=float(s_), t=t)
            return r
        for f_ in r["fails"]:
            seen.setdefault(re.sub(r"-?\d+(\.\d+)?", "#", f_), f_)
        if best is None or len(r["fails"]) < len(best["fails"]):
            best = dict(r, s=float(s_), t=t)
        return None
    def on_leaf(s_):
        return min(lx1 + s_, cfg["gap"] + lw) - max(lx0 + s_, cfg["gap"])
    cand = [s_ for s_ in np.arange(hi, lo - 1e-9, -0.0625) if at(s_, spindle=False) is not None]    # the quick checks, every 1/16
    drops = {}

    def drop_at(s_):
        if s_ not in drops:
            pose = Pose(dims, Rpl, A, float(s_), t, cfg, spoil)
            ztop_ = float(pose.to_m(pose.verts_part())[:, 2].max())
            drops[s_] = table_drop(cfg, ztop_, [c["tool"] for c in cuts0])
        return drops[s_]
    # the least lift-table move first (none, for every job that fits as it is), then the most of the part ON the leaf, then the lowest
    cand.sort(key=lambda s_: (round(drop_at(s_) * 8), -round(on_leaf(s_) * 4) / 4, -s_))
    for s_ in cand[:400]:                                      # ... the first of those the spindle sweep passes too
        r = at(s_)
        if r is not None:
            return r
    best = best or dict(ok=False, fails=["the part does not fit on the leaf"], cuts=[])
    best["seen"] = list(seen.values())
    return best


def _shift(c, d):
    from shapely import affinity
    c = dict(c)
    c["region"] = affinity.translate(c["region"], d[0], d[1])
    if c.get("keep") is not None:
        c["keep"] = affinity.translate(c["keep"], d[0], d[1])
    c["floor"] = float(c["floor"] + d[2])
    if c.get("points"):
        c["points"] = [(x + d[0], y + d[1]) for x, y in c["points"]]
    if c.get("parts"):
        c["parts"] = [dict(p_, region=affinity.translate(p_["region"], d[0], d[1]), floor=float(p_["floor"] + d[2]),
                           **({"point": (p_["point"][0] + d[0], p_["point"][1] + d[1])} if p_.get("point") else {})) for p_ in c["parts"]]
    if c.get("ramp"):
        rp = dict(c["ramp"])
        rp["origin"] = [rp["origin"][0] + d[0], rp["origin"][1] + d[1]]
        rp["z0"] = float(rp["z0"] + d[2])
        c["ramp"] = rp
    return c


REACH_MARGIN = 0.125


def _check(pose, j, cfg, o_cut, cuts, spindle=True):
    """every leaf check for one placement: cheap ones first, the spindle sweep only when they pass (and spindle is asked for)"""
    fails, notes = [], []
    V = pose.to_m(pose.verts_part())
    ztop = float(V[:, 2].max())
    # the part on the leaf: clamped, not through the main bed
    lx0, lx1 = pose.leaf_extent()
    on = min(lx1, cfg["gap"] + cfg["leaf_w"]) - max(lx0, cfg["gap"])
    need = min(cfg["clamp_min"], lx1 - lx0 - 1e-6)
    if on < need - 1e-6:
        fails.append(f"only {max(on, 0):.2f} in of the part lies on the leaf (clamp needs {need:.2f})")
    edges = _edge_samples(pose)
    if in_bed(cfg, edges + np.array([0.0, 0.0, 1e-6])).any() or in_leaf(pose, edges + pose.M @ np.array([0.0, 0.0, 1e-4])).any():
        fails.append("the part runs into the main bed or the leaf")
    if pose.A < 89.9 and lx1 > cfg["gap"] + cfg["leaf_w"] + 6.0:
        notes.append(f"the part hangs {lx1 - cfg['gap'] - cfg['leaf_w']:.1f} in past the leaf's far edge - check nothing under the table is "
                     "in its way (Joe to confirm)")
    drop = table_drop(cfg, ztop, [c["tool"] for c in cuts])
    drop_max = float(cfg.get("table_drop_max", LIFT_DEFAULTS["table_drop_max"]))
    if drop > drop_max + 1e-9:
        fails.append(f"the part stands {ztop:.2f} above the bed - it needs the lift table {drop:.3f} down, it lowers {drop_max:.3f} "
                     "(Joe to confirm)")
    elif ztop > cfg["gantry_z"] + drop - 0.25:
        fails.append(f"the part stands {ztop:.2f} above the bed - the gantry clears {cfg['gantry_z'] + drop:.2f}"
                     + (f" with the table {drop:.3f} down" if drop else "") + " (Joe to confirm)")
    for c in cuts:
        tool = c["tool"]
        r = B.bit(tool)["dia"] / 2.0
        so = stickout(tool, cfg)
        tip_min = cfg["nose_min"] + drop - so + REACH_MARGIN
        tip_max = cfg["nose_min"] + drop + cfg["z_travel"] - so
        zf = c["floor"] if c["kind"] != "ramp" else c["floor"]
        if zf < tip_min - 1e-6:
            fails.append(f"{c['label']}: the bit must reach {zf:.2f} - T{tool} reaches {tip_min:.2f} (stick-out {so:.2f}"
                         + (f", table {drop:.3f} down" if drop else "") + "): slide the part UP")
        if ztop + SAFE > tip_max + 1e-6:
            fails.append(f"{c['label']}: the part's top {ztop:.2f} + 3/4 is above the bit's highest {tip_max:.2f}")
        x0, y0, x1, y1 = c["region"].bounds
        if x0 - r < 0 or y0 - r < 0 or x1 + r > cfg["travel"][0] or y1 + r > cfg["travel"][1]:
            fails.append(f"{c['label']}: outside the travel (X {x0:.2f}..{x1:.2f}, Y {y0:.2f}..{y1:.2f})")
        tops = []
        for pt in (c.get("parts") or [dict(region=c["region"], floor=zf)]):        # each slot / hole from its own mouth
            zt = _upper_max(pose, pt["region"].buffer(r))
            pt["z_top"] = zt
            tops.append(zt)
            dz = zt - pt["floor"]
            if not c["through"] and dz > B.reach(tool) + 1e-6:
                fails.append(f"{c['label']}: {dz:.3f} of wood over the floor - past T{tool}'s {B.reach(tool)} flute")
                break
            if c["through"] and dz > B.reach(tool) + 0.04:
                fails.append(f"{c['label']}: a through cut {dz:.3f} deep - past T{tool}'s {B.reach(tool)} flute")
                break
        c["z_top"] = max(tops)
        # the cut against the leaf (through cuts go into the spoil board, never the leaf)
        P = _region_pts(c["region"], zf)
        lz = pose.to_leaf(P)[:, 2]
        onleaf = (pose.to_leaf(P)[:, 0] >= cfg["gap"] - 0.3)
        if (lz[onleaf] < 0.03).any():
            fails.append(f"{c['label']}: the bit would cut the LEAF (needs a thicker spoil board)" if c["through"] else
                         f"{c['label']}: the cut would reach the LEAF - the part must stand further above the leaf's hinge edge")
    if not fails and spindle:                                  # the spindle nut and body at the cuts' lowest positions
        for c in cuts:
            hit = _spindle_hits(pose, c, cfg, stickout(c["tool"], cfg))
            if hit:
                fails.append(f"{c['label']}: the spindle {hit}")
    return dict(ok=not fails, fails=fails, notes=notes, cuts=cuts, ztop=ztop, table_drop=drop)


def _edge_samples(pose, n=24):
    V = pose.verts_part()
    E = [(i, k) for i in range(8) for k in range(i + 1, 8) if np.sum(np.abs(V[i] - V[k]) > 1e-9) == 1]
    t = np.linspace(0, 1, n)[:, None]
    pts = np.vstack([V[i] + t * (V[k] - V[i]) for i, k in E])
    return pose.to_m(pts)


def _region_pts(reg, z, step=0.1):
    pts = []
    for P in G.polys(reg):
        c = np.asarray(P.exterior.coords)
        pts.append(c)
    X, Y = _grid(reg, step) if reg.area > 0.01 else (np.zeros(0), np.zeros(0))
    a = np.vstack(pts + [np.c_[X, Y]]) if pts else np.c_[X, Y]
    return np.c_[a[:, :2], np.full(len(a), z)]


def _spindle_hits(pose, c, cfg, so):
    """the collet nut + spindle body (vertical cylinders above the bit) at the cut's corners and centre at its floor: against the part,
    the leaf and the main bed. Returns what it hits, or ''."""
    r_bit = B.bit(c["tool"])["dia"] / 2.0
    inner = G.offset(c["region"], -r_bit)
    if inner.is_empty:
        inner = c["region"].centroid.buffer(1e-3)
    pts = []
    for P in G.polys(inner):
        pts += [tuple(p) for p in np.asarray(P.exterior.coords)[::max(1, len(P.exterior.coords) // 12)]]
    pts.append(tuple(np.asarray(inner.centroid.coords[0])))
    ang = np.linspace(0, 2 * math.pi, 24, endpoint=False)
    zf = c["floor"]
    for (x, y) in pts:
        for (r, h0, h1, what) in ((cfg["nut_r"], so, so + cfg["nut_h"], "collet nut"), (cfg["body_r"], so + cfg["nut_h"],
                                                                                         so + cfg["nut_h"] + cfg["body_h"], "body")):
            hs = np.linspace(zf + h0, zf + h1, 6)
            rr = np.array([0.0, r * 0.5, r])
            S = np.array([(x + q * math.cos(a), y + q * math.sin(a), z) for z in hs for q in rr for a in ang])
            if pose.inside(S, -0.01).any():
                return f"{what} hits the part (cut at X {x:.2f} Y {y:.2f}) - use a longer bit or another face down"
            if in_leaf(pose, S).any():
                return f"{what} hits the LEAF (cut at X {x:.2f} Y {y:.2f})"
            if in_bed(cfg, S).any():
                return f"{what} hits the MAIN BED top (cut at X {x:.2f} Y {y:.2f})"
    return ""


def in_leaf(pose, S):
    """machine points inside the leaf: 14-3/8 wide, its hinge edge bevelled 45 deg (undercut) - folded to 90 the bevel lies on the bed's"""
    cfg = pose.cfg
    lf = pose.to_leaf(S)
    ly0, ly1 = cfg["leaf_y"]
    return (lf[:, 2] <= 0.0) & (lf[:, 2] >= -cfg["leaf_t"]) & (lf[:, 0] >= cfg["gap"] - lf[:, 2]) & \
        (lf[:, 0] <= cfg["gap"] + cfg["leaf_w"]) & (lf[:, 1] >= ly0) & (lf[:, 1] <= ly1)


def in_bed(cfg, S):
    """machine points inside the main bed (its hinge edge bevelled 45 deg, undercut)"""
    S = np.asarray(S, float)
    z = S[:, 2] - cfg["hinge_z"]
    return (z <= 0.0) & (z >= -cfg["bed_t"]) & (S[:, 0] >= cfg["bed_x0"]) & (S[:, 0] <= cfg["hinge_x"] - cfg["gap"] + z)


# ================================================================================ words for READ FIRST
def corner_words(q, dims):
    L, W, T = dims
    a = "END B" if q[0] > L / 2 else "END A"
    b = "back edge" if q[1] > W / 2 else "front edge"
    c = "top face" if q[2] > T / 2 else "bottom face"
    return f"the corner where {a}, the {b} and the {c} meet"


def zero_of(pose):
    """the part's HIGHEST corner (ties: front-left) -> (corner part coords, machine point)"""
    V = pose.verts_part()
    P = pose.to_m(V)
    k = sorted(range(8), key=lambda i: (-round(P[i, 2], 4), round(P[i, 0], 4), round(P[i, 1], 4)))[0]
    return V[k], P[k]


def setup_words(sol, dims, cfg, part="the part", material="pine"):
    """the leaf / fence / slide / zero lines Joe sets up from (ASCII only - they go into the program header too)"""
    from ..units import frac
    pose = sol["pose"]
    A = sol["A"]
    fa, up_end = fence_angle(pose.Rpl)
    lx0, lx1 = pose.leaf_extent()
    ly = pose.verts_part() @ pose.Rpl[1] + pose.t
    q0, P0 = sol["zero_corner"], sol["zero_m"]
    lines = []
    drop = float(sol.get("table_drop") or 0.0)
    if drop > 1e-9:                                            # TASK_008: the table first - the leaf is hinged to it
        lines.append(f"LIFT TABLE {frac(drop)} in DOWN from its zero (Cash) - the part stands {frac(sol['ztop'])} above the bed; "
                     "set it with the longest bit of this setup in the collet, then zero Z on the wood")
    if A < 0.05:
        lines.append(f"LEAF FLAT (0 deg) - this joint needs no tilt")
    elif A > 89.95:
        lines.append(f"LEAF at 90.0 deg (hanging plumb, bevels closed) - {cfg['gauge']} on the leaf face reads 90.0")
    else:
        lines.append(f"LEAF at {A:.1f} deg DOWN from flat - zero the {cfg['gauge']} on the main bed, set it on the leaf face (square to "
                     f"the hinge): it reads {A:.1f} (= {90 - A:.1f} from plumb); lock the actuators")
    face_dn = FACE_WORDS[sol["down"]]
    sp = f" on the {frac(sol['spoil'])} pine spoil board" if sol["spoil"] else ""
    if fa is None:
        fence = "its length standing straight out of the leaf"
    elif fa < 0.25:
        fence = "its length ALONG the hinge line (front-back), against a straight fence in the MATCHFIT tracks"
    elif fa > 89.75:
        fence = f"its length SQUARE to the hinge line, {up_end} up the leaf (toward the hinge)"
    else:
        fence = (f"its length at {fa:.1f} deg to the hinge line ({90 - fa:.1f} from square), {up_end} toward the hinge - a pine fence block "
                 f"cut at {fa:.1f} deg in the MATCHFIT tracks (sliding bevel set from the leaf's hinge edge)")
    d = lx0 - cfg["gap"]
    slide = (f"its edge nearest the hinge {frac(abs(d))} in DOWN the leaf from the hinge line (along the leaf face)" if d >= 0 else
             f"overhanging the hinge line by {frac(-d)} in (above the main bed, the rest clamped on the leaf)")
    lines.append(f"PART: {part} ({frac(dims[0])} x {frac(dims[1])} x {frac(dims[2])} {material}) lies on its {face_dn}{sp}, {fence}; "
                 f"{slide}; its front-most point at Y {ly.min() - cfg['leaf_y'][0]:.2f} from the leaf's FRONT end. Clamp at least "
                 f"{frac(min(cfg['clamp_min'], lx1 - lx0))} of it on the leaf.")
    return lines


# ================================================================================ plan (the workspace's planner for a tilted job)
_PLANS = {}


def plan(cozy, doc, r=None):
    """the setups of a tilted-leaf job: one per joint (each has its own leaf angle), programs one bit each (cached on the recipe's
    tilted part + overrides + the leaf numbers: the solve takes a second or two)"""
    import copy
    r = r or cozy.store.recipe(doc)
    cfg = leaf_config(getattr(getattr(cozy, "shop", None), "root", None), r["tilted"].get("leaf"))
    key = _h([GEN_VERSION, doc, r["name"], r["tilted"], r.get("cam", {}), r.get("material"), cfg, cozy.store.dir(doc)])
    if key not in _PLANS:
        _PLANS[key] = _plan(cozy, doc, r, cfg)
        if len(_PLANS) > 64:
            _PLANS.pop(next(iter(_PLANS)))
    return copy.deepcopy(_PLANS[key])


def _plan(cozy, doc, r, cfg):
    from ..post import redline as _RL
    from ..post.masso import program_name
    from ..units import frac
    if _RL.machine_id(r.get("machine")) == _RL.TANGO_ID:
        raise ValueError("Tilted-leaf joinery runs on Cash only (Cash has the folding vertical leaf; Tango has a fixed table)")
    tl = r["tilted"]
    from .. import rundate as _RD
    date = r.get("cam", {}).get("date") or _RD.job_date()  # (DATE-1: the run's date)
    part = tl["part"]
    dims = (float(part["L"]), float(part["W"]), float(part["T"]))
    mat = r.get("material", "pine")
    over = r.get("cam", {}).get("overrides", {})
    setups = []
    names = set()
    for j in tl["joints"]:
        sol = solve(dims, j, cfg, part.get("name", "part"))
        pose = sol["pose"]
        q0, P0 = zero_of(pose)
        sol.update(zero_corner=q0, zero_m=P0)
        progs = []
        regs = [c["region"] for c in sol["cuts"]]
        allr = unary_union(regs)
        X0, Y0, X1, Y1 = allr.bounds
        fp = pose.footprint()
        pad = 1.25
        win = box(X0 - pad, Y0 - pad, X1 + pad, Y1 + pad)
        stock_poly = fp.intersection(win)
        sx0, sy0, sx1, sy1 = stock_poly.bounds if not stock_poly.is_empty else allr.bounds
        mx = min(sx0, X0, P0[0]) - 0.5
        my = min(sy0, Y0, P0[1]) - 0.5
        ox = math.ceil((P0[0] - mx) * 4) / 4.0                   # G54 sits ox LEFT and oy in FRONT of the corner (quarter inches)
        oy = math.ceil((P0[1] - my) * 4) / 4.0
        g54 = np.array([P0[0] - ox, P0[1] - oy, P0[2]])
        to_g = lambda z: z - g54[2]                              # noqa: E731
        deep = min(c["floor"] for c in sol["cuts"])
        T_ = round(max(0.25, -(to_g(deep)) + 0.01), 4)
        stock = (round(sx0 - g54[0], 4), round(sy0 - g54[1], 4), round(sx1 - g54[0], 4), round(sy1 - g54[1], 4), T_)
        lines = setup_words(sol, dims, cfg, part.get("name", "the part"), mat)
        zero = (f"X0 Y0 = {frac(ox)} in LEFT of and {frac(oy)} in in FRONT of {corner_words(q0, dims)} (the part's HIGHEST corner); "
                f"Z0 = the bit tip on that corner - nothing on the part stands above Z0")
        jid = j.get("id") or f"j{len(setups) + 1}"
        for c in sol["cuts"]:
            ov = dict(over.get(jid, {}))
            tool = int(ov.get("tool", c["tool"]))
            opk = "drill" if c["kind"] == "drill" else "pocket"
            f, src = B.feeds(cozy.shop, tool, opk, mat)
            eff = dict(type="tilted", label=c["label"], tool=tool, feed=float(ov.get("feed", f["feed"])), plunge=float(ov.get("plunge", f["plunge"])),
                       depth_per_pass=float(ov.get("depth_per_pass", f["depth_per_pass"])), stepover=float(ov.get("stepover", f.get("stepover") or 0.4)),
                       leaf_deg=round(sol["A"], 2), z_top=round(to_g(c["z_top"]), 4), floor=round(to_g(c["floor"]), 4), through=c["through"])
            why = dict(c["why"])
            why["leaf"] = (f"the leaf at {sol['A']:.1f} deg + the part turned on it make the joint's axis plumb, so the straight bit cuts "
                           f"it as plain 2.5D work (axis within {sol['axis_err']:.2f} deg of the drawing after rounding to what the gauge sets)")
            why["feeds"] = f"{eff['feed']:.0f} ipm, plunge {eff['plunge']:.0f}, {eff['depth_per_pass']:.4f} a pass ({src})"
            why["start"] = (f"starts {abs(eff['z_top']):.3f} below Z0 (the wood's top over this cut) - no slow plunging through air"
                            if eff["z_top"] < -0.0005 else "starts at Z0 (the cut is at the part's highest corner)")
            have = (j.get("label") or "").split()                 # "Angled Tenon" + "Tenon End" -> "Angled Tenon End"
            lbl = " ".join(have + [w for w in c["label"].split() if w.lower() not in {h.lower() for h in have}])
            nw, lw = [w.lower() for w in r["name"].split()], lbl.split()    # "... Side Dowel Holes" + "Dowel Holes" -> no repeat
            k_ = max((k for k in range(1, len(lw) + 1) if nw[-k:] == [w.lower() for w in lw[:k]]), default=0)
            lbl = " ".join(lw[k_:])
            file = program_name(f"{r['name']} {lbl}".strip(), date)
            if file in names:
                raise ValueError(f"two programs would be called {file} - give the joints labels")
            names.add(file)
            regm = c["region"]
            from shapely import affinity
            reg_g = affinity.translate(regm, -g54[0], -g54[1])
            keep_g = affinity.translate(c["keep"], -g54[0], -g54[1]) if c.get("keep") is not None else None
            ramp = None
            if c.get("ramp"):
                ramp = dict(c["ramp"], origin=[c["ramp"]["origin"][0] - g54[0], c["ramp"]["origin"][1] - g54[1]], z0=to_g(c["ramp"]["z0"]))
            pts = [(x - g54[0], y - g54[1]) for x, y in c.get("points", [])]
            parts_g = [dict(region=affinity.translate(p_["region"], -g54[0], -g54[1]).wkt, floor=to_g(p_["floor"]), z_top=to_g(p_["z_top"]),
                            point=[p_["point"][0] - g54[0], p_["point"][1] - g54[1]] if p_.get("point") else None)
                       for p_ in (c.get("parts") or [])]
            geo = _h([GEN_VERSION, j, dims, cfg, round(sol["A"], 3), sol["s"], sol["t"], reg_g.wkt, eff])
            progs.append(dict(op=jid, id=f"{jid}/{c['name']}", kind="tilted", label=lbl, tool=tool, file=file, eff=eff, why=why, geo=geo,
                              prov=dict(gen=GEN_VERSION), face="top", tilted=True, cut=dict(kind=c["kind"], region=reg_g.wkt,
                              keep=keep_g.wkt if keep_g is not None else None, z_top=to_g(c["z_top"]), floor=to_g(c["floor"]),
                              through=c["through"], ramp=ramp, points=pts, parts=parts_g),
                              vectors=_vectors(reg_g)))
        tl_info = dict(A=round(sol["A"], 2), A_exact=round(sol["A_exact"], 3), fence=fence_angle(pose.Rpl)[0], up=sol["up"], down=sol["down"],
                       slide=round(sol["s"], 4), y=round(sol["t"], 4), spoil=sol["spoil"], g54_machine=[round(g54[0], 4), round(g54[1], 4), round(g54[2], 4)],
                       zero_corner=[round(v, 4) for v in q0], axis_err=round(sol["axis_err"], 3), notes=sol.get("notes", []),
                       to_confirm=cfg["to_confirm"] + ([CONFIRM_LIFT] if sol.get("table_drop") else []),
                       table_drop=round(float(sol.get("table_drop") or 0.0), 4), pose=dict(Rpl=pose.Rpl.tolist(), s=sol["s"], t=sol["t"], spoil=sol["spoil"]),
                       leaf_cfg={k: cfg[k] for k in LEAF_DEFAULTS}, dims=list(dims), checks="reach, gantry, travel, spindle nut + body vs part / "
                       "leaf / bed, part vs main bed, cut vs leaf, clamp length: PASS")
        setups.append(dict(id=f"S-{jid}", label=f"{r['name']} - {j.get('label') or j['kind']} on the leaf at {sol['A']:.1f} deg",
                           stock=stock, keepouts=[], programs=progs, date=date, job=r["name"], doc_dir=cozy.store.dir(doc), zero=zero,
                           setup=" ".join(lines), runs=j.get("runs", "1 run"), tilted=tl_info, leaf_lines=lines))
    return dict(doc=doc, date=date, name=r["name"], material=mat, setups=setups)


def _vectors(reg):
    out = []
    for P in G.polys(reg):
        for ring in [P.exterior] + list(P.interiors):
            out.append(dict(closed=True, pts=[list(p) for p in np.asarray(ring.coords)[:-1]]))
    return out


def _h(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)).encode()).hexdigest()[:16]


def pose_of(setup):
    t = setup["tilted"]
    cfg = dict(t["leaf_cfg"])
    return Pose(t["dims"], np.array(t["pose"]["Rpl"]), t["A"], t["pose"]["s"], t["pose"]["t"], cfg, t["pose"]["spoil"])


# ================================================================================ build one program
def build(p, setup):
    """segments (G54, z from the wood's top over the cut) + the audit spec"""
    from shapely import wkt
    c = p["cut"]
    eff = p["eff"]
    tool = eff["tool"]
    reg = wkt.loads(c["region"])
    ztop = math.ceil((c["z_top"] + 0.003) * 200) / 200.0          # 0.005 above the wood over the cut
    ztop = min(ztop, 0.0)
    D = ztop - c["floor"]
    if c.get("parts"):                                         # a row of slots / holes: each from its own mouth to its own floor
        segs = []
        for pt in c["parts"]:
            zt_k = min(math.ceil((pt["z_top"] + 0.003) * 200) / 200.0, 0.0)
            D_k = zt_k - pt["floor"]
            if c["kind"] == "drill":
                sk = TP.drill([tuple(pt["point"])], tool, D_k, eff["depth_per_pass"], eff["plunge"], clear=CLEAR)
            else:
                sk = TP.pocket(wkt.loads(pt["region"]), tool, D_k, eff["depth_per_pass"], eff["feed"], eff["plunge"], eff["stepover"], "offset")
            for sg in sk:
                P = np.asarray(sg["pts"], float).copy()
                P[:, 2] += zt_k
                sg["pts"] = P
            segs += sk
        D = None
    elif c["kind"] == "drill":
        segs = TP.drill(c["points"], tool, D, eff["depth_per_pass"], eff["plunge"], clear=CLEAR)
    elif c["kind"] == "ramp":
        segs = ramp_pocket(reg, tool, c["ramp"], ztop, eff["depth_per_pass"], eff["feed"], eff["plunge"])
        D = None
    else:
        segs = TP.pocket(reg, tool, D, eff["depth_per_pass"], eff["feed"], eff["plunge"], eff["stepover"], "offset")
    if D is not None:
        for sg in segs:
            P = np.asarray(sg["pts"], float).copy()
            P[:, 2] += ztop
            sg["pts"] = P
    spec = dict(kind=c["kind"], stock=setup["stock"], tool=tool, region=reg, floor=c["floor"], ramp=c.get("ramp"), z_top=ztop,
                parts=[dict(region=wkt.loads(pt["region"]), floor=pt["floor"]) for pt in (c.get("parts") or [])],
                keep=wkt.loads(c["keep"]) if c.get("keep") else None, through=c["through"])
    return segs, spec


def ramp_floor(ramp, X, Y):
    """the slanted floor (machine z in G54) at points: z0 at b = b0, + slope per inch of b (b along `dir` from `origin`)"""
    ox, oy = ramp["origin"]
    dx, dy = ramp["dir"]
    b = (np.asarray(X) - ox) * dx + (np.asarray(Y) - oy) * dy
    bb = np.clip(b, ramp["b_lo"], ramp["b_hi"])
    return ramp["z0"] + ramp["slope"] * (bb - ramp["b0"])


def ramp_pocket(reg, tool, ramp, ztop, step, feed, plunge, so=0.03):
    """clear the region down to a SLANTED floor: raster lines across the slope (along a), each at the floor height under its SHALLOW
    edge (b - r) - the next line down the slope cuts deeper, so the floor ends a staircase never above the plane and at most `so` x
    slope below it; depth levels of `step` from the wood's top, both directions"""
    r = B.bit(tool)["dia"] / 2.0
    A = G.offset(reg, -r)
    if A.is_empty:
        raise ValueError("the 1/4 bit does not fit the socket")
    ox, oy = ramp["origin"]
    dx, dy = ramp["dir"]
    ax, ay = -dy, dx
    segs = []
    for P in G.polys(A):                                       # one socket at a time: a link never crosses a pin
        pts = np.asarray(P.exterior.coords)
        bs = (pts[:, 0] - ox) * dx + (pts[:, 1] - oy) * dy
        av = (pts[:, 0] - ox) * ax + (pts[:, 1] - oy) * ay
        lines = []
        for b in np.arange(bs.min(), bs.max() + so * 0.5, so):
            b = min(b, bs.max() - 1e-6)
            ln = LineString([(ox + dx * b + ax * (av.min() - 1), oy + dy * b + ay * (av.min() - 1)),
                             (ox + dx * b + ax * (av.max() + 1), oy + dy * b + ay * (av.max() + 1))])
            seg = P.intersection(ln)
            for g in getattr(seg, "geoms", [seg]):
                if g.is_empty or g.geom_type != "LineString" or g.length < 1e-4:
                    continue
                zf = float(ramp_floor(ramp, ox + dx * (b - r), oy + dy * (b - r)))
                lines.append((b, np.asarray(g.coords), zf))
        if not lines:
            continue
        zmin = min(z for _, _, z in lines)
        levels = list(np.arange(ztop - step, zmin, -step)) + [zmin]
        for li, z in enumerate(levels):
            zprev = ztop if li == 0 else levels[li - 1]
            flip, run = False, []
            for b, c, zf in lines:
                if zf >= zprev - 1e-9:                         # finished on an earlier level
                    continue
                zz = max(z, zf)
                p_ = c if not flip else c[::-1]
                flip = not flip
                run.append(np.c_[p_, np.full(len(p_), zz)])
            if run:
                segs.append(dict(pts=np.vstack(run), feed=feed, plunge=plunge))
            # the wall ring: the flanks lean, so the floor's corners along them are out of reach of the deeper lines (a flat bit cannot
            # cut a leaning flank's corner on a slanted floor exactly): the ring follows the floor under the bit's CENTRE, so the tails
            # always seat - at most r x slope below the plane right at the flanks (inside the box, under the tail board's inner face).
            # Where the floor is ABOVE the previous level the ring already reached it on an earlier level: it re-traces it there at the
            # floor (air), never clamped down to zprev - TT22 (3/4 pins, 10 deg): the -0.875 level lies inside the floor's -0.762 ..
            # -0.894 and min(ring, zprev) dragged the shallow side 0.11 below the slanted floor
            ring = np.asarray(P.exterior.segmentize(0.02).coords)
            zr = np.maximum(z, ramp_floor(ramp, ring[:, 0], ring[:, 1]))
            if (zr < zprev - 1e-9).any():
                segs.append(dict(pts=np.c_[ring, zr], feed=feed, plunge=plunge))
    if not segs:
        raise ValueError("nothing to cut in the sockets")
    return segs


# ================================================================================ generate: own audit on the REAL wood + CozyCheck
def wood_field(setup, res=0.01):
    """the slanted part's top surface as our audit's starting wood (G54, z from Z0), air = far below"""
    from .sim import Field
    pose = pose_of(setup)
    g = setup["tilted"]["g54_machine"]
    x0, y0, x1, y1, T = setup["stock"]
    fld = Field((x0 - 0.5, y0 - 0.5, x1 + 0.5, y1 + 0.5), res)
    X, Y = np.meshgrid(fld.xs + g[0], fld.ys + g[1])
    zt, _ = pose.rays(X, Y)
    fld.S = np.where(np.isfinite(zt), zt - g[2], -50.0).astype(np.float32)
    return fld


def cc_stock(setup, cell=0.04, q=0.01):
    """CozyCheck's stock for the slanted wood: rect = the stock, top = Z0 (0), steps = rows of runs, each at the HIGHEST wood in it
    rounded UP to `q` (never lower than the real wood), air outside the part"""
    pose = pose_of(setup)
    g = setup["tilted"]["g54_machine"]
    x0, y0, x1, y1, T = setup["stock"]
    xs = np.arange(x0, x1 + 1e-9, cell)
    ys = np.arange(y0, y1 + 1e-9, cell)
    sub = np.linspace(0, cell, 4)
    H = np.full((len(ys), len(xs)), -np.inf)
    for dxx in sub:
        for dyy in sub:
            X, Y = np.meshgrid(np.minimum(xs + dxx, x1), np.minimum(ys + dyy, y1))
            zt, _ = pose.rays(X + g[0], Y + g[1])
            H = np.maximum(H, np.where(np.isfinite(zt), zt - g[2], -np.inf))
    air = -(T + 1.0)
    Hq = np.where(np.isfinite(H), np.ceil(H / q - 1e-9) * q, air)
    Hq = np.minimum(Hq, 0.0)
    steps = []
    for i, y in enumerate(ys):
        j = 0
        while j < len(xs):
            k = j
            while k + 1 < len(xs) and abs(Hq[i, k + 1] - Hq[i, j]) < 1e-9:
                k += 1
            if Hq[i, j] < -1e-9:
                steps.append(dict(rect=[round(xs[j] - 1e-4, 4), round(y - 1e-4, 4), round(min(xs[k] + cell, x1) + 1e-4, 4),
                                       round(min(y + cell, y1) + 1e-4, 4)], top=round(float(Hq[i, j]), 4)))
            j = k + 1
    return dict(rect=[x0, y0, x1, y1], top=0.0, bottom=air, steps=steps)


def audit(nc_path, spec, fld):
    """our own check of a written program on the REAL slanted wood: gouges (wood taken outside the cut or below its floor), uncut floor,
    plunges into wood deeper than the bit's peck, rapids that pass through wood"""
    from shapely import contains_xy
    from .sim import read_nc
    tool, mv = read_nc(nc_path)
    b = B.bit(tool)
    r = b["dia"] / 2.0
    S0 = fld.S.copy()
    fails = []
    peck = {1: 0.30, 2: 0.25, 5: 0.20, 4: 0.15, 6: 0.15}.get(tool, 0.2)
    max_plunge, lowest, rapid_bad = 0.0, 9.0, 0
    prev, run = None, []
    for k, x, y, z, ln in mv:
        if None in (x, y, z):
            prev = (x, y, z)
            continue
        if k == 0:
            if run:
                fld.stamp_path(np.array(run), tool)
                run = []
            if prev is not None and None not in prev and not (abs(x - prev[0]) + abs(y - prev[1]) < 1e-9 and z >= prev[2]):
                for t_ in np.linspace(0, 1, 12):
                    px, py, pz = prev[0] + (x - prev[0]) * t_, prev[1] + (y - prev[1]) * t_, prev[2] + (z - prev[2]) * t_
                    if fld.top_under(px, py, tool) > pz - 0.02 + 1e-6:
                        rapid_bad += 1
                        break
            prev = (x, y, z)
            continue
        if prev is not None and None not in prev:
            if not run:
                run = [prev]
            if abs(x - prev[0]) + abs(y - prev[1]) < 1e-9 and z < prev[2] - 1e-9:
                fld.stamp_path(np.array(run), tool)
                run = [prev]
                max_plunge = max(max_plunge, fld.top_under(x, y, tool) - z)
            run.append((x, y, z))
            lowest = min(lowest, z)
        prev = (x, y, z)
    if run:
        fld.stamp_path(np.array(run), tool)
    if rapid_bad:
        fails.append(f"{rapid_bad} rapid(s) pass within 0.02 of the wood")
    if max_plunge > peck + 0.005:
        fails.append(f"a straight plunge {max_plunge:.3f} into wood - T{tool} limit {peck}")
    X, Y = np.meshgrid(fld.xs, fld.ys)
    reg = spec["region"]
    sh = 1.5 * fld.res
    removed = S0 - fld.S
    zone = contains_xy(G.offset(reg, sh), X, Y)
    out = ~zone & (S0 > -40)
    gouge = float(removed[out].max()) if out.any() else 0.0
    if spec.get("keep") is not None:
        kp = contains_xy(G.offset(spec["keep"], -sh), X, Y)
        if kp.any():
            gouge = max(gouge, float(removed[kp].max()))
    if spec["kind"] == "ramp":
        fl = ramp_floor(spec["ramp"], X, Y)
    else:
        fl = np.full(X.shape, spec["floor"])
        for pt in spec.get("parts") or []:                    # a row of slots / holes: each its own floor
            fl = np.where(contains_xy(G.offset(pt["region"], 2 * fld.res), X, Y), pt["floor"], fl)
    inside = contains_xy(G.offset(reg, -sh), X, Y)
    below = float((fl - fld.S)[inside & (S0 > fl)].max()) if (inside & (S0 > fl)).any() else 0.0
    tol = 0.003 if spec["kind"] != "ramp" else 0.003 + r * abs(spec["ramp"]["slope"])     # the wall ring: r x slope at the flanks
    if below > tol:
        fails.append(f"cuts {below:.4f} below the floor")
    gouge = max(gouge, 0.0)
    if gouge > 0.003:
        fails.append(f"GOUGE {gouge:.4f} in where the wood must stay")
    reach = contains_xy(G.offset(G.offset(G.offset(reg, -r), r), -sh), X, Y) & (S0 > fl + 0.005)
    uncut = float(np.mean(fld.S[reach] > fl[reach] + (0.005 if spec["kind"] != "ramp" else 0.006)) * 100) if reach.any() else 0.0
    if uncut > 1.0:
        fails.append(f"{uncut:.1f} % of the floor left uncut")
    if lowest < min(spec["floor"], float(np.min(fl))) - 0.004:
        fails.append(f"goes down to {lowest:.4f}, below the deepest floor")
    return dict(pass_=not fails, fails=fails, gouge_in=round(gouge, 4), uncut_pct=round(uncut, 2), max_plunge_in=round(max_plunge, 4),
                lowest_z=round(lowest, 4), tool=tool, field=fld)


def generate(cozy, doc, s, p, st, log):
    """the workspace's _generate for one tilted-leaf program (same record shape, so lights / publish / READ FIRST just work)"""
    from ..plugins import loader
    from . import program as PG
    from . import workspace as W
    run = cozy.store.p(doc, "cam", "vector", p["id"].replace("/", "_") + "-" + time.strftime("%Y%m%d-%H%M%S"))
    nc = os.path.join(run, "NC")
    os.makedirs(nc)
    segs, spec = build(p, s)
    f = os.path.join(nc, p["file"])
    x0, y0, x1, y1, T = s["stock"]
    t = s["tilted"]
    area = f"{s['job']} on the folding leaf at {t['A']:.1f} deg (G54 at machine X {t['g54_machine'][0]:.3f} Y {t['g54_machine'][1]:.3f})"
    head = (f"COZY CAD - {s['job'].upper()}", p["label"], f"{s['job']} - {p['label']} (tilted leaf {t['A']:.1f} deg)", p["tool"], area,
            s["zero"], s["setup"], s.get("runs", "1 run"), cozy.shop.machine())
    clear = min(CLEAR, spec["z_top"] + CLEAR)
    PG.write(f, segs, *head, safe=SAFE, clear=clear)
    fld = wood_field(s)
    for q in s["programs"]:                                   # the wood the earlier programs of this setup left
        if q["id"] == p["id"]:
            break
        rec = st.get(q["id"]) or {}
        if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
            from .sim import prestamp
            prestamp(fld, rec["file"])
    a = audit(f, spec, fld)
    fl = a.pop("field")
    pic = os.path.join(run, "own_audit.png")
    W._picture(fl, s["stock"], pic, f"{p['file']} - own audit on the slanted wood")
    log(f"{p['id']}: own audit {'PASS' if a['pass_'] else 'FAIL'} gouge {a['gouge_in']} uncut {a['uncut_pct']} %")
    files = []
    for q in s["programs"]:
        if q["id"] == p["id"]:
            break
        rec = st.get(q["id"]) or {}
        if rec.get("file") and os.path.exists(rec["file"]):
            files.append(rec["file"])
    files.append(f)
    tools = {p["tool"]} | {(st.get(q["id"]) or {}).get("tool") for q in s["programs"] if (st.get(q["id"]) or {}).get("tool")}
    extra = {str(n): dict(shape=B.bit(n)["shape"], dia=B.bit(n)["dia"], angle=B.bit(n).get("angle"), load_limit=B.LOAD_LIMIT.get(n),
                          peck_max=B.PECK_MAX.get(n)) for n in tools if n not in W.cozycheck_catalog()}
    deepest = min(q["cut"]["floor"] for q in s["programs"])
    g = t["g54_machine"]
    job = dict(name=f"{s['job']} - {p['label']}", slug="check", res=0.01, stock=cc_stock(s), floor=round(deepest - 0.004, 4), keepouts=[],
               domain=[x0 - 1.0, y0 - 1.0, x1 + 1.0, y1 + 1.0], g54_at=[g[0], g[1]],
               programs=[dict(file=q.replace("\\", "/"), expect_offset="G54") for q in files])
    job["programs"][-1].update(picture="after.png", picture_title=f"{p['file']} - simulated wood after this program")
    c = cozy.wait(loader.run(cozy, "cozycheck_vbits", dict(jobs=[job], extra_tools=extra), out_dir=os.path.join(run, "cozycheck_run")), 3600)
    if c["status"] != "done":
        raise RuntimeError(f"cozycheck {c['status']}: {c.get('error')}")
    cc = next((q for q in c["result"]["result"]["jobs"][0]["programs"] if q["program"] == p["file"]), None)
    fails = [] if a["pass_"] else ["own audit: " + x for x in a["fails"]]
    if cc is None:
        fails.append("no CozyCheck result")
    elif cc.get("pass_") is not True:
        fails += ["CozyCheck: " + x for x in (cc.get("fails") or ["FAIL"])]
    cc_pic = os.path.join(c["result"]["out_dir"], "check", "after.png")
    return dict(inputs_hash=W._inputs_hash(s, p), file=f, sha=W._file_hash(f), tool=p["tool"], pass_=not fails, fails=fails,
                audit={k: v for k, v in a.items() if k != "fails"}, cozycheck=dict(pass_=bool(cc and cc.get("pass_")), masso_min=(cc or {}).get("masso_est_min"),
                                                                                    max_load=(cc or {}).get("max_load_in2"), warnings=(cc or {}).get("warnings")),
                masso_min=(cc or {}).get("masso_est_min"), time=time.strftime("%Y-%m-%d %H:%M:%S"), why=p["why"], gen=GEN_VERSION, folder=run,
                picture=cc_pic if os.path.exists(cc_pic) else pic, own_picture=pic, **{"pass": not fails})


# ================================================================================ pictures + READ FIRST
def setup_picture(setup, path, title=None):
    """the leaf, the part on it, the bed edge, the cut and the spindle at the joint - a 3D view and a side view (looking from the front)"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    pose = pose_of(setup)
    cfg = pose.cfg
    t = setup["tilted"]
    g = t["g54_machine"]
    fig = plt.figure(figsize=(13, 6.2), facecolor="#1e1f22")
    ax = fig.add_subplot(1, 2, 1, projection="3d", facecolor="#1e1f22")
    ax2 = fig.add_subplot(1, 2, 2, facecolor="#1e1f22")

    def boxfaces(V):
        idx = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
        return [[V[i] for i in f] for f in idx]
    hx = cfg["hinge_x"]
    ly0, ly1 = cfg["leaf_y"]
    e_, bt, lt, g_ = hx - cfg["gap"], cfg["bed_t"], cfg["leaf_t"], cfg["gap"]
    bed_xz = [(hx - 8, 0.0), (e_, 0.0), (e_ - bt, -bt), (hx - 8, -bt)]               # the bed's end, its hinge edge bevelled 45 deg
    M = pose.M
    leaf_xz = [tuple((pose.hinge + M @ np.array([lx, 0.0, lz]))[[0, 2]]) for lx, lz in
               ((g_, 0.0), (g_ + cfg["leaf_w"], 0.0), (g_ + cfg["leaf_w"], -lt), (g_ + lt, -lt))]
    partV = pose.to_m(pose.verts_part())

    def prism(xz, y0_, y1_):
        n_ = len(xz)
        F = [[(x_, y0_, z_) for x_, z_ in xz], [(x_, y1_, z_) for x_, z_ in xz]]
        F += [[(xz[i][0], y0_, xz[i][1]), (xz[(i + 1) % n_][0], y0_, xz[(i + 1) % n_][1]), (xz[(i + 1) % n_][0], y1_, xz[(i + 1) % n_][1]),
               (xz[i][0], y1_, xz[i][1])] for i in range(n_)]
        return F
    for F, col, a_ in ((prism(bed_xz, ly0, ly1), "#5a5f66", 0.35), (prism(leaf_xz, ly0, ly1), "#8a7a5a", 0.45),
                       (boxfaces(partV), "#d9b77e", 0.85)):
        ax.add_collection3d(Poly3DCollection(F, facecolor=col, edgecolor="#222", alpha=a_, lw=0.4))
    bed = np.array([(x_, ly0, z_) for x_, z_ in bed_xz])
    leafV = np.array([(x_, ly0, z_) for x_, z_ in leaf_xz])
    if pose.spoil:                                             # the pine spoil board under a part with through cuts
        lx0_, lx1_ = pose.leaf_extent()
        sp_xz = [tuple((pose.hinge + M @ np.array([lx, 0.0, lz]))[[0, 2]]) for lx, lz in
                 ((max(lx0_, g_), 0.0), (lx1_, 0.0), (lx1_, pose.spoil), (max(lx0_, g_), pose.spoil))]
        ax.add_collection3d(Poly3DCollection(prism(sp_xz, *(np.array([0.0, 1.0]) * 0 + [float((pose.verts_part() @ pose.Rpl[1]).min() + pose.t),
                                                                                       float((pose.verts_part() @ pose.Rpl[1]).max() + pose.t)])),
                                             facecolor="#c8b58a", edgecolor="#222", alpha=0.5, lw=0.3))
        hull = MultiPoint(sp_xz).convex_hull
        ax2.fill(*hull.exterior.xy, color="#c8b58a", alpha=0.8, ec="#111", lw=0.5)
        ax2.text(sp_xz[1][0], sp_xz[1][1] - 0.6, "spoil", color="#c8b58a", fontsize=8)
    for p in setup["programs"]:
        from shapely import wkt
        reg = wkt.loads(p["cut"]["region"])
        for P in G.polys(reg):
            c = np.asarray(P.exterior.coords)
            z = p["cut"]["floor"] + g[2]
            ax.plot(c[:, 0] + g[0], c[:, 1] + g[1], np.full(len(c), z), color="#e0503a", lw=1.2)
            ax2.plot(c[:, 0] + g[0], np.full(len(c), z), color="#e0503a", lw=1.0)
        cx, cy = reg.centroid.x + g[0], reg.centroid.y + g[1]
        so = stickout(p["tool"], cfg)
        zt = p["cut"]["floor"] + g[2]
        for (r, h0, h1, col) in ((B.bit(p["tool"])["dia"] / 2, 0, so, "#c9ced6"), (cfg["nut_r"], so, so + cfg["nut_h"], "#9aa3ad"),
                                 (cfg["body_r"], so + cfg["nut_h"], so + cfg["nut_h"] + 3.0, "#6d7782")):
            th = np.linspace(0, 2 * math.pi, 30)
            for zz in (zt + h0, zt + h1):
                ax.plot(cx + r * np.cos(th), cy + r * np.sin(th), np.full(30, zz), color=col, lw=0.8)
            ax2.add_patch(plt.Rectangle((cx - r, zt + h0), 2 * r, h1 - h0, fc=col, ec="#222", alpha=0.6))
        break
    # side view: bed, leaf, part (X-Z), looking from the front
    for V, col in ((bed, "#5a5f66"), (leafV, "#8a7a5a"), (partV, "#d9b77e")):
        hull = MultiPoint([(v[0], v[2]) for v in V]).convex_hull
        xx, zz = hull.exterior.xy
        ax2.fill(xx, zz, color=col, alpha=0.85, ec="#111", lw=0.6)
    ax2.axhline(0, color="#777", lw=0.5, ls=":")
    ax2.plot([hx], [cfg["hinge_z"]], marker="o", color="#f0c040", ms=5)
    ax2.text(hx + 0.3, cfg["hinge_z"] + 0.2, "hinge", color="#f0c040", fontsize=8)
    ax2.plot([g[0]], [g[2]], marker="+", color="#4fc3f7", ms=14, mew=2)
    ax2.text(g[0], g[2] + 0.3, "Z0", color="#4fc3f7", fontsize=9)
    ax2.set_aspect("equal")
    ax2.set_xlim(hx - 6, min(hx + 18, 50))
    zs = np.r_[partV[:, 2], leafV[:, 2], 2.0]
    ax2.set_ylim(max(zs.min() - 1, -18), max(zs.max() + 5, 6))
    for a_ in (ax2,):
        a_.tick_params(colors="#ccc")
        for sp_ in a_.spines.values():
            sp_.set_color("#666")
    ax2.set_xlabel("machine X (in) - looking from the FRONT", color="#ccc")
    ax2.set_ylabel("Z above the bed top (in)", color="#ccc")
    allV = np.vstack([partV, leafV])
    c0 = allV.mean(axis=0)
    rr = max(8.0, float(np.ptp(allV, axis=0).max()) / 2)
    ax.set_xlim(c0[0] - rr, c0[0] + rr)
    ax.set_ylim(c0[1] - rr, c0[1] + rr)
    ax.set_zlim(c0[2] - rr, c0[2] + rr)
    ax.view_init(elev=22, azim=-62)
    ax.set_axis_off()
    fig.suptitle(title or setup["label"], color="white", fontsize=12)
    fig.text(0.02, 0.02, f"leaf {t['A']:.1f} deg down from flat | fence {t['fence'] if t['fence'] is None else round(t['fence'], 1)} deg to the "
                         f"hinge | {FACE_WORDS[t['down']]} down", color="#ddd", fontsize=9)
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(path, dpi=110, facecolor=fig.get_facecolor())
    plt.close(fig)
    return path


def readfirst(cozy, doc, tree, state, out):
    """READ FIRST + CUT LIST for a tilted-leaf job: per setup the LEAF ANGLE line first, then the part, the zero, the programs"""
    import shutil
    from .. import quote as Q
    from ..units import IDC_CHECKLIST_LINE, frac, frac_in
    r = cozy.store.recipe(doc)
    pl = plan(cozy, doc)
    smap = {s["id"]: s for s in pl["setups"]}
    part = r["tilted"]["part"]
    q = Q.quote(cozy, doc)
    L = [f"# {r['name']} - READ FIRST (Bois D'Arc Design tilted-leaf job, {tree['date']})", "",
         "**First run of every program: AIR PASS, then the wood.** Pine proves fit and geometry only.", "",
         "**The leaf is tilted for these cuts.** Each setup below starts with the LEAF ANGLE: set it with the Huepar before anything else, "
         "and set it again for every setup.", "",
         "**Every program passed:** our own audit on the SLANTED wood (gouge, floor, uncut, plunges, rapids) and CozyCheck (Masso words, "
         "travel from where G54 really sits, rapids into wood, bit load, plunges, floor), plus the leaf checks: reach, gantry, travel, the "
         "spindle nut and body against the part / leaf / bed, the part against the main bed, the cut against the leaf.", ""]
    extra = []
    k = 0
    for si, ss in enumerate(tree["setups"]):
        s = smap[ss["id"]]
        L += [f"## Setup {si + 1}: {ss['label']}", ""]
        for ln in s["leaf_lines"]:
            L.append(f"- **Part:** {ln[6:]}" if ln.startswith("PART: ") else f"- **{ln}**")
        L += [f"- **Zero:** {s['zero']}.", f"- **G54 sits at** machine X {s['tilted']['g54_machine'][0]:.3f} Y {s['tilted']['g54_machine'][1]:.3f} "
              "(for a check against the travel; set it from the corner, not from these numbers).", ""]
        for n_ in s["tilted"].get("notes", []):
            L.append(f"- {n_}")
        pic = os.path.join(out, f"Setup {si + 1} - leaf at {s['tilted']['A']:.1f} deg.png")
        setup_picture(s, pic, f"{r['name']} - setup {si + 1}: leaf {s['tilted']['A']:.1f} deg")
        extra.append(pic)
        L += [f"![setup {si + 1}]({os.path.basename(pic)})", "", "| # | Program | Bit | Masso min | Checks |", "|---|---|---|---|---|"]
        for p in ss["programs"]:
            k += 1
            rec = state[p["id"]]
            a = rec.get("audit") or {}
            L.append(f"| {k} | {p['file']} | T{p['tool']} {B.bit(p['tool'])['label']} | {rec.get('masso_min') or 0:.0f} | own audit PASS "
                     f"(gouge {a.get('gouge_in', 0)} in, uncut {a.get('uncut_pct', 0)} %), CozyCheck PASS |")
        L.append("")
    L += ["## Why each choice", ""]
    for ss in tree["setups"]:
        for p in ss["programs"]:
            L.append(f"**{p['file']}**")
            for k2, v in p["why"].items():
                L.append(f"- {k2}: {v}")
            L.append("")
    L += ["## Joe to confirm (built to safe defaults until measured)", ""] + [f"- {c}" for c in tree["setups"][0]["tilted"]["to_confirm"]] + [""]
    L += ["## Bits to have at the machine", ""]
    for n in sorted({p["tool"] for ss in tree["setups"] for p in ss["programs"]}):
        L.append(f"- T{n} {B.bit(n)['label']} - stick-out {stickout(n, LEAF_DEFAULTS):.2f} in (flute + 1/4)")
    L += ["", "## Job time (Bois D'Arc Design estimate)", "", f"- {q['sentence']}.", ""]
    with open(os.path.join(out, "READ FIRST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    C = [IDC_CHECKLIST_LINE, "", f"# {r['name']} - Cut List", "", "| Part | Qty | T | W | L | Notes |", "|---|---|---|---|---|---|",
         f"| {part.get('name', 'part')} | {part.get('qty', 1)} | {frac_in(part['T'])} | {frac_in(part['W'])} | {frac_in(part['L'])} | "
         f"{r.get('material', 'pine')}, flat, square and to size BEFORE the leaf work |", ""]
    with open(os.path.join(out, "CUT LIST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(C) + "\n")
    extra = [os.path.join(out, "READ FIRST.md"), os.path.join(out, "CUT LIST.md")] + extra
    last = state[tree["setups"][-1]["programs"][-1]["id"]].get("picture")
    if last and os.path.exists(last):
        dst = os.path.join(out, f"{r['name']} - simulated wood.png")
        shutil.copy2(last, dst)
        extra.append(dst)
    return extra


def _register():
    from . import workspace as W
    W.EDITABLE["tilted"] = set(EDITABLE)


_register()
