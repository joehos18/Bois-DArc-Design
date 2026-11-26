# COZY CAD COPY of /path/to/workspace\Claude\designs\t1b_table\leg_rotary_cam.py (sha256 20b67bc43dedeb7f, 10-17-2026) + its STL snapshot. The original is never edited; changes marked COZY.
"""T1B Dining Table - CABRIOLE LEG on the Onefinity Revolution (Rowan 10-17-2026). One leg = one program set, run 4x (all 4 legs identical).
Leg geometry = GPT's T1B model, read-only snapshot (leg_cornerframe_in.stl: inches, origin = the INNER corner, u/v toward the outer faces, z up).
BLANK 4 x 4 x 31-1/4: the leg's two INNER faces ARE two blank faces (planed flat + square). AXIS through (1-3/4, 1-3/4) from the inner corner.
Top end toward the CHUCK (material adapter), foot toward the TAILSTOCK. Holding waste: 1-1/2 at the top, 1 at the foot.
Machine (cozycam rotary convention): X along the axis, X0 = blank TOP-END face; Z0 = the rotation CENTERLINE (Z = radius); A in degrees;
A = 0 -> the KNEE corner (opposite the corner where the two mortised faces meet) points straight UP. The leg is mirror-symmetric about that
diagonal, so the A direction cannot mirror the part. Every cutting pass runs along X at a fixed A (X/Z moves only); A steps only at the pass
ends (A-only moves) - no mixed X+A feed (unproven on the Masso).
usage: py leg_rotary_cam.py  -> nc/*.nc + leg_cam.json + leg_check.png"""
import json, math, os, sys
import numpy as np, trimesh
from scipy.spatial import cKDTree
from scipy.ndimage import maximum_filter1d
H = os.path.dirname(os.path.abspath(__file__)); OUT = os.environ["COZY_ROTARY_OUT"]; os.makedirs(OUT, exist_ok=True)   # COZY: job folder
from cozy.public import post as _post   # COZY: the one comment sanitizer lives in the Masso post
C = _post.comment
DATE = os.environ.get("COZY_DATE", "10-17-2026")   # COZY
AX = (1.75, 1.75); LEG_L = 28.75; TOPW, FOOTW = 1.5, 1.0; BLANK = 4.0; BL = TOPW + LEG_L + FOOTW
SAFE_R = 3.6                                              # retract radius (blank corner = 3.18 from the axis)
TOOLS = {1: ("SHOP-010", "SpeTool W02012 1/2 compression, 3 in flute", 0.5, 15000), 7: ("SHOP-027", "EANOSIC E231 1/4 ball nose, 1-1/8 flute", 0.25, 18000)}
mesh = trimesh.load(os.path.join(H, "leg_cornerframe_in.stl"))
# ---------------------------------------------------------------- solid = leg + the two holding-waste blocks (never cut)
np.random.seed(7)                                                  # repeatable sampling (10-17: generation and check must see the same surface)
pts_leg, _ = trimesh.sample.sample_surface_even(mesh, 400000, seed=7)   # COZY: trimesh 5 ignores np.random.seed - pass it (original is NOT repeatable)
# 10-17: dense points ALONG every sharp edge (block corners) - random samples never sit on an edge, the ball dipped 0.005 there
sharp = mesh.face_adjacency_edges[mesh.face_adjacency_angles > math.radians(20)]
E0, E1 = mesh.vertices[sharp[:, 0]], mesh.vertices[sharp[:, 1]]; seg = np.linalg.norm(E1 - E0, axis=1)
edge_pts = np.vstack([E0 + (E1 - E0) * t for t in np.linspace(0, 1, 9)] + [E0[seg > 0.04] + (E1[seg > 0.04] - E0[seg > 0.04]) * t for t in np.linspace(0, 1, 120)])
pts_leg = np.vstack([pts_leg, mesh.vertices, edge_pts])
def block_pts(z0, z1, n=60000):
    t = np.random.default_rng(1).random((n, 2)); side = np.random.default_rng(2).integers(0, 4, n); s = t[:, 0] * BLANK; z = z0 + t[:, 1] * (z1 - z0)   # seeded
    u = np.where(side == 0, 0, np.where(side == 1, BLANK, s)); v = np.where(side == 2, 0, np.where(side == 3, BLANK, s))
    return np.column_stack([u, v, z])
P = np.vstack([pts_leg, block_pts(LEG_L, LEG_L + TOPW + 0.2), block_pts(-FOOTW - 0.2, 0.0)])
# machine frame: X = TOPW + (LEG_L - z); (y, w) = position across the axis with phi measured from the KNEE diagonal
X = TOPW + (LEG_L - P[:, 2]); du, dv = P[:, 0] - AX[0], P[:, 1] - AX[1]
ROT45 = math.radians(45.0)
Pr = np.hypot(du, dv); Pphi = np.arctan2(dv, du) - ROT45            # phi = 0 toward the knee corner
H_BIN = 0.0025; NX = int(math.ceil((BL + 0.5) / H_BIN)) + 1
def drop_row(alpha_deg, R, ball):
    """tip radius along X when the leg is turned so the tool (coming down +Z) faces leg angle phi = alpha. ball=False -> flat end mill."""
    a = math.radians(alpha_deg); rel = Pphi - a
    Zp = Pr * np.cos(rel); Yp = Pr * np.sin(rel)               # height along the tool axis, lateral offset
    m = np.abs(Yp) <= R; Zs, Ys, Xs = Zp[m], Yp[m], X[m]
    b = np.round(Xs / H_BIN).astype(int); out = np.full(NX, -9.0); K = int(math.ceil(R / H_BIN))
    for k in range(-K, K + 1):
        q2 = Ys ** 2 + (k * H_BIN) ** 2; ok = q2 <= R * R
        if not ok.any(): continue
        val = Zs[ok] + (np.sqrt(R * R - q2[ok]) - R if ball else 0.0)
        idx = b[ok] + k; good = (idx >= 0) & (idx < NX)
        np.maximum.at(out, idx[good], val[good])
    return out                                                   # tip radius (ball: the tip, flat: the end face)
XG = np.arange(NX) * H_BIN
def blank_radius(alpha_deg):
    """distance from the axis to the blank surface straight up at angle alpha (square blank 0..4, axis at 1.75)"""
    a = math.radians(alpha_deg) + ROT45; cu, cv = math.cos(a), math.sin(a)
    ts = []
    for c, lo_, hi_ in ((cu, -AX[0], BLANK - AX[0]), (cv, -AX[1], BLANK - AX[1])):
        if abs(c) > 1e-9: ts.append(max(lo_ / c, hi_ / c))
    return min(ts)

class Prog:
    def __init__(self, name, title, tool, setup):
        sid, desc, dia, rpm = TOOLS[tool]; self.name, self.tool, self.r = name, tool, dia / 2; self.moves = []
        self.L = [C(f"T1B DINING TABLE - CABRIOLE LEG - {title}"), C("ROTARY: Onefinity Revolution, top end in the CHUCK (material adapter), foot on the TAILSTOCK"),
                  C("DATUM: X0 = blank TOP-END face; Y0 = the rotation CENTERLINE; Z0 = the rotation CENTERLINE (Z = radius); A0 = KNEE corner straight UP"),
                  C(f"SETUP: {setup}"), C(f"TOOL T{tool}: {desc} - {sid}"),
                  C("ROTARY NOT YET PROVEN ON THIS MACHINE: AIR PASS FIRST (Z+2 in G54), THEN A PINE TEST LEG. Passes run along X only; A steps at the pass ends"),
                  "G90 G94 G17", "G20", "G28 G91 Z0.", "G90", f"T{tool} M6", f"S{rpm} M3", "G4 P2000", "G54", f"G0 Z{SAFE_R:.4f}", "G0 Y0.", "G0 A0."]
        self.pos = dict(X=None, Z=SAFE_R, A=0.0)
    def g(self, code, f=None, **ax):
        s = code
        for k in ("X", "Y", "Z", "A"):
            if k in ax and ax[k] is not None:
                s += f" {k}{ax[k]:.4f}" if k != "A" else f" A{ax[k]:.3f}"; self.pos[k] = ax[k]
        if f: s += f" F{f:.0f}"
        self.L.append(s); self.moves.append((code, self.pos.get("X"), self.pos["Z"], self.pos["A"], f))
    def done(self):
        return "\n".join(self.L + [f"G0 Z{SAFE_R:.4f}", "G0 A0.", "M5", "G28 G91 Z0.", "G90", "M30"]) + "\n"

LEG_X0, LEG_X1 = TOPW - 0.05, TOPW + LEG_L + 0.05          # passes cover the leg (tool radius runs into the waste without cutting it)
# ================================================================ ROUGH: T1 1/2 compression, radial levels 0.25, leave 0.04, 150 IPM
def rough():
    """10-17 v2: PROFILE-FOLLOWING levels. Each pass runs along X at a fixed A with Z = max(target + leave, level): never deeper than the
    level, never into the leg. The last level traces the whole leg at +leave, so the 1/4 ball meets an even 0.04 (no 1/4 in stair-steps).
    A steps 6 deg on every level (0.34 in arc at the block corners); a pass is cut only where this level has wood to take."""
    pr = Prog(f"{DATE} T1B Cabriole Leg Rough", "ROUGH", 1, "blank 4 x 4 x 31-1/4 between centers (see READ FIRST); mortises already cut (flat)")
    R = pr.r; LEAVE = 0.04; FEED, PL = 150, 30; STEP_A = 6.0; DZ = 0.25
    xi0, xi1 = int(LEG_X0 / H_BIN), int(LEG_X1 / H_BIN); XS = 0.05; sub = max(1, int(round(XS / H_BIN)))
    # 10-17: each sample = the MAX over its +-XS stretch, so the straight move to the next sample never dips under a step (block -> knee)
    angs = np.arange(0, 360, STEP_A); rows = {a: maximum_filter1d(drop_row(a, R, False) + LEAVE, size=2 * sub + 1)[xi0:xi1:sub] for a in angs}; xs = XG[xi0:xi1:sub]
    rmax = max(blank_radius(a) for a in np.arange(0, 360, 0.5)); top = {a: np.full(len(xs), blank_radius(a)) for a in angs}   # wood left (per row)
    levels = list(np.arange(rmax - DZ, 0.0, -DZ)); tmin = min(r.min() for r in rows.values())
    levels = [l for l in levels if l > tmin - DZ] + [0.0]
    direction = 1
    for lev in levels:
        for a in angs:
            z = np.maximum(rows[a], lev); need = z < top[a] - 0.01               # wood to remove at this level
            if not need.any(): continue
            idx = np.flatnonzero(need); spans = np.split(idx, np.flatnonzero(np.diff(idx) > 2) + 1)
            if direction < 0: spans = spans[::-1]
            for sp_ in spans:
                if len(sp_) < 2: continue
                seq = sp_ if direction > 0 else sp_[::-1]
                x0_, z0_ = xs[seq[0]], z[seq[0]]
                pr.g("G0", Z=SAFE_R); pr.g("G0", A=float(a)); pr.g("G0", X=float(x0_)); pr.g("G0", Z=float(min(SAFE_R, top[a][seq[0]] + 0.05)))
                n_r = min(len(seq) - 1, max(1, int(round(min(1.0, (top[a][seq[0]] - z0_) / math.tan(math.radians(15))) / XS))))   # ramp ~15 deg along the row
                for k in range(1, n_r + 1): pr.g("G1", X=float(xs[seq[k]]), Z=float(max(z[seq[k]], top[a][seq[0]] - (top[a][seq[0]] - z0_) * k / n_r)), f=PL * 2 if k == 1 else None)
                for k in range(n_r - 1, -1, -1): pr.g("G1", X=float(xs[seq[k]]), Z=float(z[seq[k]]), f=FEED if k == n_r - 1 else None)
                first = True
                for k in seq[1:]:
                    pr.g("G1", X=float(xs[k]), Z=float(z[k]), f=FEED if first else None); first = False
            top[a] = np.minimum(top[a], z)                                      # this row's wood is now down to z
        direction = -direction
    pr.g("G0", Z=SAFE_R)
    return pr, rows

# ================================================================ FINISH: T7 1/4 ball, 1 deg rows along X, zig-zag, A steps at the ends
def finish():
    pr = Prog(f"{DATE} T1B Cabriole Leg Finish", "FINISH", 7, "same mounting as the Rough - do not move the leg; change the bit only")
    R = pr.r; FEED = 200; XS = 0.02; step = 1.0
    xs = np.arange(LEG_X0, LEG_X1 + 1e-9, XS); bi = np.round(xs / H_BIN).astype(int)
    angs = np.arange(0, 360, step); prev = None; direction = 1; rows_used = []
    pr.g("G0", A=0.0); pr.g("G0", X=xs[0])
    for k, ang in enumerate(angs):
        z = maximum_filter1d(drop_row(ang, R, True), size=2 * int(round(XS / H_BIN)) + 1)[bi]; z = np.maximum(z, 0.05)   # conservative between samples
        seq = list(zip(xs, z)) if direction > 0 else list(zip(xs[::-1], z[::-1]))
        x0, z0 = seq[0]
        if prev is None:
            pr.g("G0", X=x0); pr.g("G0", Z=z0 + 0.1); pr.g("G1", Z=z0, f=40)
        else:
            lift = max(prev, z0) + 0.03                           # step A only when clear of BOTH rows at this X
            zz = drop_row(ang - step / 2, R, True)[int(round(x0 / H_BIN))]
            lift = max(lift, zz + 0.03)
            # 10-17: A step in INVERSE-TIME (G93: F1200 = the move lasts 60/1200 = 0.05 s) so the Masso's reading of F on an A-only move cannot matter
            pr.g("G1", Z=lift, f=60); pr.g("G93 G1", A=ang, f=1200); pr.L.append("G94"); pr.g("G1", Z=z0, f=40)
        first = True
        # simplify collinear points (tolerance 0.0005)
        # 10-17: Douglas-Peucker (max deviation 0.0005 from EVERY dropped point) - the old neighbour test let error build up (0.0056 cut)
        from shapely.geometry import LineString as _LS
        simp = list(_LS([(float(x_), float(z_)) for x_, z_ in seq]).simplify(0.0005, preserve_topology=False).coords)
        for (x_, z_) in simp[1:]:
            pr.g("G1", X=x_, Z=z_, f=FEED if first else None); first = False
        prev = simp[-1][1]; direction = -direction
    pr.g("G0", Z=SAFE_R)
    return pr

# ================================================================ independent check from the WRITTEN G-code
def check(path, R, ball):
    """parse X/Z/A back, put every tool position into the leg frame, KD-tree against the leg + waste surface:
    gouge = any surface point inside the tool (ball: centre distance < R - tol; flat: point above the end face within R)."""
    import re
    tree = cKDTree(np.column_stack([X, Pr * np.cos(Pphi), Pr * np.sin(Pphi)]))
    pos = dict(X=0.0, Z=SAFE_R, A=0.0); pts = []; mode = "G0"
    for line in open(path):
        s = line.split("(")[0].strip().replace("G93 ", "")
        if not s: continue
        m_ = re.match(r"(G[01])", s); mode = m_.group(1) if m_ else mode
        new = dict(pos)
        for k in "XZA":
            mm = re.search(k + r"(-?\d*\.?\d+)", s)
            if mm: new[k] = float(mm.group(1))
        if mode == "G1" and s.startswith("G1"):
            n = max(1, int(abs(new["X"] - pos["X"]) / 0.01))
            for t in np.linspace(0, 1, n + 1)[1:]:
                pts.append((pos["X"] + (new["X"] - pos["X"]) * t, pos["Z"] + (new["Z"] - pos["Z"]) * t, pos["A"] + (new["A"] - pos["A"]) * t))
        pos = new
    T = np.array(pts); a = np.radians(T[:, 2])
    rc = T[:, 1] + (R if ball else 0.0)                          # ball centre / end-face centre radius
    C3 = np.column_stack([T[:, 0], rc * np.cos(a), rc * np.sin(a)])   # in the (X, phi-plane) of the leg: phi = alpha
    if ball:
        d, _ = tree.query(C3); gouge = int((d < R - 0.003).sum()); worst = float(R - d.min())
    else:
        idxs = tree.query_ball_point(C3, R + 0.001); gouge = 0; worst = 0.0
        PP = tree.data
        for ci, ii in enumerate(idxs[::7]):
            if not ii: continue
            c = C3[ci * 7]; q = PP[ii]; rr = np.hypot(q[:, 1], q[:, 2]); ang = np.arctan2(q[:, 2], q[:, 1]) - math.radians(T[ci * 7, 2])
            above = rr * np.cos(ang) - T[ci * 7, 1]; lat = np.hypot(q[:, 0] - c[0], rr * np.sin(ang))
            bad = (lat < R - 0.003) & (above > 0.003)
            if bad.any(): gouge += 1; worst = max(worst, float(above[bad].max()))
    return dict(samples=len(T), gouge=gouge, worst_in=round(worst, 4), zmin=round(float(T[:, 1].min()), 4), xmin=round(float(T[:, 0].min()), 3), xmax=round(float(T[:, 0].max()), 3))

if __name__ == "__main__":
    rep = {}
    pr, _ = rough(); p = os.path.join(OUT, pr.name + ".nc"); open(p, "w", newline="\n").write(pr.done()); rep["rough"] = check(p, pr.r, False); print("rough", rep["rough"])
    pf = finish(); p2 = os.path.join(OUT, pf.name + ".nc"); open(p2, "w", newline="\n").write(pf.done()); rep["finish"] = check(p2, pf.r, True); print("finish", rep["finish"])
    json.dump(rep, open(os.path.join(OUT, "leg_cam.json"), "w"), indent=1)   # COZY
