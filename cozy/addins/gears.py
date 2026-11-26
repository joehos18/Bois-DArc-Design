"""Gears, the Fusion add-in capabilities (GF Gear Generator / HelicalGearPlus / freecad.gears do these; our own code from the standard
gear formulas - Maag / ISO 21771 terms - no code taken):

  * involute spur teeth with PROFILE SHIFT x (addendum m(1 + x), dedendum m(1.25 - x), tooth thickness m(pi/2 + 2 x tan a)) - a shift
    makes small pinions strong (no undercut) or sets a centre distance;
  * a ROOT FILLET (radius rho_f = 0.38 m by default) joining the root circle to each flank instead of a sharp corner (stronger, and a
    round bit can cut it);
  * UNDERCUT warning: fewer teeth than 2 (1 - x) / sin^2 a and the cutter would undercut the flank;
  * HELICAL (helix angle b, NORMAL module + pressure angle as the cutter sees them; transverse module m / cos b) and HERRINGBONE (two
    opposite helices meeting in the middle - no end thrust) as solids for the K1 Max (STL / 3MF); the flat bed cuts a spur or the
    transverse section only (a helix needs the teeth twisted through the thickness).
Inches in, inches out (module given in mm)."""
import math

import numpy as np


def params(teeth, module_mm=None, diametral_pitch=None, pressure_deg=20.0, profile_shift=0.0, helix_deg=0.0):
    n = int(teeth)
    if n < 5:
        raise ValueError("a gear needs at least 5 teeth")
    if module_mm:
        mn = float(module_mm) / 25.4
    elif diametral_pitch:
        mn = 1.0 / float(diametral_pitch)
    else:
        raise ValueError("give module_mm or diametral_pitch")
    b = math.radians(float(helix_deg))
    an = math.radians(float(pressure_deg))
    mt = mn / math.cos(b)
    at = math.atan(math.tan(an) / math.cos(b))
    x = float(profile_shift)
    rp = n * mt / 2.0
    rb = rp * math.cos(at)
    ra = rp + mn * (1 + x)
    rf = rp - mn * (1.25 - x)
    zmin = 2 * (1 - x) / math.sin(at) ** 2
    return dict(teeth=n, mn=mn, mt=mt, alpha_t=at, x=x, rp=rp, rb=rb, ra=ra, rf=max(rf, 0.02), helix=b, undercut=n < zmin - 1e-9,
                min_teeth_no_undercut=round(zmin, 2), pitch_dia=2 * rp, outside_dia=2 * ra, root_dia=2 * max(rf, 0.02))


def _inv(t):
    return math.tan(t) - t


def profile(teeth, module_mm=None, diametral_pitch=None, pressure_deg=20.0, profile_shift=0.0, root_fillet=0.38, helix_deg=0.0,
            res=20, x=0.0, y=0.0):
    """the transverse tooth outline as one closed polyline [[x, y], ...] + the gear's numbers"""
    g = params(teeth, module_mm, diametral_pitch, pressure_deg, profile_shift, helix_deg)
    n, rb, ra, rf, rp, at = g["teeth"], g["rb"], g["ra"], g["rf"], g["rp"], g["alpha_t"]
    # half the tooth's angular thickness at the base circle: (s/2)/rp + inv(at); s = m (pi/2 + 2 x tan an) (transverse)
    s = g["mt"] * (math.pi / 2 + 2 * g["x"] * math.tan(at))
    half = s / (2 * rp) + _inv(at)
    rho = float(root_fillet) * g["mn"]
    r_start = max(rb, rf + rho * 0.5)                        # the involute starts where the fillet hands over (or at the base circle)
    rs = np.linspace(r_start, ra, res)
    flank = [(r, _inv(math.acos(min(1.0, rb / r)))) for r in rs]
    pitch = 2 * math.pi / n
    pts = []
    for i in range(n):
        c = i * pitch
        left = [(r, c - half + th) for r, th in flank]
        right = [(r, c + half - th) for r, th in reversed(flank)]
        tip0, tip1 = left[-1][1], right[0][1]
        tip = [(ra, tip0 + (tip1 - tip0) * k) for k in np.linspace(0, 1, 5)[1:-1]]
        # the root between this tooth's right flank and the next tooth's left flank: fillets into the root circle
        a_end = right[-1][1]
        a_next = c + pitch - half + flank[0][1]
        gap = a_next - a_end
        root = []
        fr = min(rho, max(0.0, (r_start - rf)), 0.45 * gap * rf)
        m_ = 6
        for k in range(1, m_ + 1):                           # down the fillet (a quarter round from the flank start to the root)
            t = k / m_
            root.append((r_start - (r_start - rf) * math.sin(t * math.pi / 2), a_end + (fr / max(rf, 1e-9)) * (1 - math.cos(t * math.pi / 2))))
        a0, a1 = root[-1][1], a_next - (fr / max(rf, 1e-9))
        root += [(rf, a0 + (a1 - a0) * k) for k in np.linspace(0, 1, 6)[1:-1]]
        for k in range(m_ - 1, -1, -1):                      # and up the next fillet
            t = k / m_
            root.append((r_start - (r_start - rf) * math.sin(t * math.pi / 2), a_next - (fr / max(rf, 1e-9)) * (1 - math.cos(t * math.pi / 2))))
        pts += left + tip + right + root[:-1]
    xy = [[x + r * math.cos(t), y + r * math.sin(t)] for r, t in pts]
    return [list(map(float, p)) for p in xy], g


def solid(teeth, face_width, module_mm=None, diametral_pitch=None, pressure_deg=20.0, profile_shift=0.0, root_fillet=0.38, helix_deg=0.0,
          herringbone=False, bore=0.0, slices=None, n_theta=720):
    """a spur / helical / herringbone gear as a closed triangle mesh (trimesh), inches; axis = Z, 0 .. face_width"""
    import trimesh
    pts, g = profile(teeth, module_mm, diametral_pitch, pressure_deg, profile_shift, root_fillet, helix_deg, res=24)
    P = np.asarray(pts)
    th = np.arctan2(P[:, 1], P[:, 0])
    r = np.hypot(P[:, 0], P[:, 1])
    order = np.argsort(th)
    th, r = th[order], r[order]
    tq = np.linspace(-math.pi, math.pi, n_theta, endpoint=False)          # the outline as a radius per angle (gear teeth are star-shaped)
    rq = np.interp(tq, th, r, period=2 * math.pi)
    fw = float(face_width)
    b = g["helix"]
    k = max(2, int(slices or (2 if abs(b) < 1e-9 else max(8, int(fw / 0.05)))))
    zs = np.linspace(0, fw, k)

    def twist(z):                                                         # the transverse section turns as it climbs the helix
        if abs(b) < 1e-9:
            return 0.0
        zz = (fw / 2 - abs(z - fw / 2)) if herringbone else z
        return zz * math.tan(b) / g["rp"]
    rb_ = float(bore) / 2.0
    V, F = [], []
    n = len(tq)
    for z in zs:
        a = tq + twist(z)
        V += [[rr * math.cos(t), rr * math.sin(t), z] for rr, t in zip(rq, a)]
    if rb_ > 0:
        for z in zs:
            a = tq + twist(z)
            V += [[rb_ * math.cos(t), rb_ * math.sin(t), z] for t in a]
    off_in = k * n

    def ring(s, inner=False):
        return (off_in if inner else 0) + s * n
    for s in range(k - 1):                                                # outer wall
        for i in range(n):
            a, c = ring(s) + i, ring(s) + (i + 1) % n
            a2, c2 = ring(s + 1) + i, ring(s + 1) + (i + 1) % n
            F += [[a, c, c2], [a, c2, a2]]
            if rb_ > 0:                                                   # bore wall (faces inward)
                a, c = ring(s, True) + i, ring(s, True) + (i + 1) % n
                a2, c2 = ring(s + 1, True) + i, ring(s + 1, True) + (i + 1) % n
                F += [[a, c2, c], [a, a2, c2]]
    if rb_ > 0:                                                           # the two faces: rings between the bore and the teeth
        for i in range(n):
            j = (i + 1) % n
            o0, o1, i0, i1 = ring(0) + i, ring(0) + j, ring(0, True) + i, ring(0, True) + j
            F += [[o0, i1, o1], [o0, i0, i1]]
            o0, o1, i0, i1 = ring(k - 1) + i, ring(k - 1) + j, ring(k - 1, True) + i, ring(k - 1, True) + j
            F += [[o0, o1, i1], [o0, i1, i0]]
    else:
        c0, c1 = len(V), len(V) + 1
        V += [[0, 0, 0], [0, 0, fw]]
        for i in range(n):
            j = (i + 1) % n
            F += [[c0, ring(0) + j, ring(0) + i], [c1, ring(k - 1) + i, ring(k - 1) + j]]
    m = trimesh.Trimesh(np.asarray(V, float), np.asarray(F, int), process=True)
    m.fix_normals()
    return m, g


def mesh_pair_check(g1, g2, center_distance=None):
    """two meshing gears: their working centre distance (shifted gears spread apart) and contact ratio"""
    if abs(g1["mn"] - g2["mn"]) > 1e-9 or abs(g1["alpha_t"] - g2["alpha_t"]) > 1e-9:
        raise ValueError("gears that mesh share module and pressure angle")
    z1, z2 = g1["teeth"], g2["teeth"]
    at = g1["alpha_t"]
    inv_w = 2 * math.tan(at) * (g1["x"] + g2["x"]) / (z1 + z2) + _inv(at)
    aw = at                                                               # solve inv(aw) = inv_w (Newton)
    for _ in range(40):
        aw -= (_inv(aw) - inv_w) / (math.tan(aw) ** 2)
    a0 = (g1["rp"] + g2["rp"])
    a = a0 * math.cos(at) / math.cos(aw)
    pb = math.pi * g1["mt"] * math.cos(at)
    ga = math.sqrt(g1["ra"] ** 2 - g1["rb"] ** 2) + math.sqrt(g2["ra"] ** 2 - g2["rb"] ** 2) - a * math.sin(aw)
    return dict(centre_distance=round(a, 5), standard_centre=round(a0, 5), working_pressure_deg=round(math.degrees(aw), 3),
                contact_ratio=round(ga / pb, 3), ok=ga / pb >= 1.2)


# ------------------------------------------------------------------------------------------------ upgrades (GF Gear Generator / FM Gears capabilities)
def thin(pts, cx, cy, backlash, rp):
    """BACKLASH: each tooth thinned by `backlash` (in, measured on the pitch circle, split both flanks) - turns the outline about the
    centre by +/- backlash / (2 rp) on alternate flanks; done as an inward offset of the outline by backlash / 2 x cos(a) ~ simple + safe"""
    from shapely.geometry import Polygon
    if backlash <= 0:
        return pts
    P = Polygon(pts).buffer(-backlash / 2.0, join_style="round", quad_segs=8)
    return [list(map(float, p)) for p in np.asarray(P.exterior.coords)[:-1]]


def rack(teeth, module_mm=None, diametral_pitch=None, pressure_deg=20.0, height=None, x=0.0, y=0.0, backlash=0.0, root_fillet=0.38):
    """a straight RACK that meshes with our gears: `teeth` teeth along X, pitch line at y + height; teeth up. Closed outline."""
    g = params(max(int(teeth), 5), module_mm, diametral_pitch, pressure_deg)
    m, a = g["mn"], math.radians(float(pressure_deg))
    p = math.pi * m
    hb = float(height) if height else 2.5 * m
    ha, hf = m, 1.25 * m
    half_pitch_t = p / 4 - backlash / 2                       # half the tooth thickness on the pitch line
    rf = min(float(root_fillet) * m, 0.3 * m)
    pts = [[x, y]]
    yp = y + hb
    for k in range(int(teeth)):
        c = x + p / 2 + k * p
        tb = half_pitch_t + hf * math.tan(a)                  # half width at the root
        tt = half_pitch_t - ha * math.tan(a)                  # half width at the tip
        if tt <= 0:
            raise ValueError("pressure angle too big for this module (pointed teeth)")
        pts += [[c - p / 2, yp - hf], [c - tb, yp - hf], [c - tt, yp + ha], [c + tt, yp + ha], [c + tb, yp - hf]]
    pts += [[x + int(teeth) * p, yp - hf], [x + int(teeth) * p, y]]
    from shapely.geometry import Polygon
    poly = Polygon(pts)
    if rf > 0:                                                # round the root corners (the bit's radius at most)
        poly = poly.buffer(rf, join_style="round", quad_segs=8).buffer(-rf, join_style="round", quad_segs=8)
    return [list(map(float, q)) for q in np.asarray(poly.exterior.coords)[:-1]], dict(g, pitch=p, length=int(teeth) * p, pitch_line_y=yp)


def internal(teeth, module_mm=None, diametral_pitch=None, pressure_deg=20.0, rim=None, x=0.0, y=0.0, backlash=0.0):
    """an INTERNAL (ring) gear: the hole is an involute gear's tooth SPACE shape (the teeth point inward). Returns (outer circle,
    tooth hole) as two closed outlines + numbers. The mating pinion needs at least 12-15 fewer teeth (tip interference)."""
    from shapely.geometry import Point, Polygon
    pts, g = profile(teeth, module_mm, diametral_pitch, pressure_deg, 0.0, 0.25)
    # the ring's inner outline = an external gear grown by the tip clearance, its addendum and dedendum swapped
    m = g["mn"]
    outline = Polygon(pts).buffer(0.25 * m * 0.5 + backlash / 2.0, join_style="round", quad_segs=8)
    R_out = g["ra"] + (float(rim) if rim else 3 * m)
    from shapely import affinity
    outline = affinity.translate(outline, x, y)
    ring = [list(map(float, q)) for q in np.asarray(Point(x, y).buffer(R_out, quad_segs=64).exterior.coords)[:-1]]
    hole = [list(map(float, q)) for q in np.asarray(outline.exterior.coords)[:-1]]
    return ring, hole, dict(g, outside_dia=2 * R_out, note="internal teeth = the spaces of a standard gear + tip clearance; "
                                                            "pinion at least 12-15 teeth fewer")


def pair(z1, z2, module_mm=None, diametral_pitch=None, pressure_deg=20.0, shift1=0.0, shift2=0.0, x=0.0, y=0.0, backlash=0.004, apart=0.0):
    """two gears placed at their WORKING centre distance (shifted gears spread apart), each thinned for backlash, the second turned
    half a tooth so they mesh: [(pts, numbers), (pts, numbers)] + the mesh check. apart > 0 slides the second one that much further
    away along X (to CUT them from one blank: gears in mesh share their tooth spaces, no bit fits between them)"""
    g1 = params(z1, module_mm, diametral_pitch, pressure_deg, shift1)
    g2 = params(z2, module_mm, diametral_pitch, pressure_deg, shift2)
    mc = mesh_pair_check(g1, g2)
    a = mc["centre_distance"] + float(apart)
    p1, _ = profile(z1, module_mm, diametral_pitch, pressure_deg, shift1, x=x, y=y)
    p2, _ = profile(z2, module_mm, diametral_pitch, pressure_deg, shift2, x=0.0, y=0.0)
    ang = math.pi + (math.pi / z2 if z2 % 2 == 0 else 0.0)    # tooth into space along the centre line
    c, s = math.cos(ang), math.sin(ang)
    p2 = [[x + a + px * c - py * s, y + px * s + py * c] for px, py in p2]
    p1 = thin(p1, x, y, backlash / 2, g1["rp"])
    p2 = thin(p2, x + a, y, backlash / 2, g2["rp"])
    return [(p1, g1), (p2, g2)], mc
