"""SLIDING DOVETAIL CAM (10-23, Joe: Esme Lesson 4 -> its programs). The COZY > JOINERY > Sliding Dovetail joint (window add-in
cozy_sliding_dovetail.rs) cuts `<side>:socket_<shelf>` through the side edge to edge and joins `<shelf>:tail_<side>` to the shelf's
end, both drawn at the angle of T10 Amana 45804 (1/2 in at the tip, 14 deg, 1/2 cut, 1/4 shank). Its programs, the Bath Hutch way
(designs/bath_builtins/cam/dovetail_cam.py + tail_cam.py, 10-4) - a dovetail bit never plunges into wood and never lifts through a mouth:

  SOCKET  the side's flat blank, op type "sliding_dovetail" half "socket" on the face the socket opens on
          Clear      T2 1/4: an APPROACH POCKET in the blank's margin past each open end (T10 drops into air there), then the middle
                     cleared inside the narrow mouth, 1/8 per pass; it stays 0.01 off the mouth walls and the floor
          Socket     T10: ONE loop at full depth - in along one flank, across in the far approach pocket, out along the other -
                     climb on both flanks; its tip makes the floor, its 14 deg flank IS the socket's flank
  TAIL    the shelf END UP on the folding leaf (a vertical job), half "tail"
          Rough      T2: a pass along each face, 0.08 into it, from air to air, 1/8 per pass; never within 0.01 of the tail
          Tail       T10: one loop round the end at the shoulder depth, its tip on the shoulder, its flank on the cheek, climb

Every program is checked twice besides its heightfield audit and CozyCheck: section_check() reads the WRITTEN G-code back, sweeps
the true bit profiles (the dovetail's undercut too, which no heightfield can show) through the joint's section and proves the cut
equals the section the add-in drew to TOL - over-cut and under-cut both - and that no move touches the part off a full pass.

Coordinates: a joint's object is its CENTRE LINE in blank coordinates (the socket's along the run, edge to edge; the tail's across the
end at the tail's centre). s = along the line from its start, a = across it (to the right of the run), z = up (0 = the face / end)."""
import math

import numpy as np

from ..units import parse as _size
from . import bits as B

BIT = 10                 # T10 Amana 45804 (SHOP-051)
CLEAR = 2                # T2 EANOSIC E218 1/4 upcut (SHOP-026)
AIR = 0.30               # a pass runs on this far past the bit's own radius beyond each edge
APPROACH = 0.62          # the socket's approach pockets reach this far past each open end (the body blank's margin is 0.75)
APPROACH_EXTRA = 0.02    # ... and go this much deeper than the socket: the T10 drops through air
FLOOR_LEAVE = 0.01       # T2 stays this far off the socket floor / the tail's shoulder: T10 makes every finished face
WALL_LEAVE = 0.01        # ... and this far off the mouth walls / the tail
FACE_CUT = 0.08          # the tail rough takes this much off each face (the Bath Hutch's T3)
STEP = 0.125             # T2 depth per pass (Joe 10-14: channels 1/8 per pass)
TOL = 0.0005             # the section check: the cut against the joint's section
FEEDS = dict(feed=45.0, plunge=15.0, src="the Bath Hutch dovetail feeds (10-4): the 14 deg dovetail at 45 IPM, 15 plunge")


def _tan():
    return math.tan(math.radians(B.bit(BIT)["angle"]))


def section(depth, neck):
    """(neck, wide, depth): the joint's section - `neck` at the face (the socket's mouth / the tail's shoulder line), `wide` at the
    floor / the tail's end"""
    return neck, neck + 2.0 * depth * _tan(), depth


# ------------------------------------------------------------------------------------------------ the joint from the design
def from_export(d):
    """the sliding dovetails of a SolidCraft export -> {body: [dict(half, name, other, origin, x_dir, y_dir, normal, pts, length)]}
    (mm, the design's frame): the add-in's own features, `<side>:socket_<shelf>` (cut) and `<shelf>:tail_<side>` (join), each an
    extrude of a sketch on a custom plane, symmetric about it"""
    feats = {f.get("id"): f for f in d.get("features", [])}
    out = {}
    for f in d.get("features", []):
        if f.get("suppressed") or f.get("type") != "extrude":
            continue
        body, _, rest = str(f.get("name", "")).partition(":")
        half = "socket" if rest.startswith("socket_") and f.get("operation") == "cut" else \
            "tail" if rest.startswith("tail_") and f.get("operation") == "join" else None
        if half is None or body not in (f.get("targets") or []):
            continue
        sk = feats.get(f.get("sketch"))
        pl = ((sk or {}).get("plane") or {}).get("plane") or {}
        ext = f.get("extent") or {}
        if not sk or not pl or ext.get("direction") != "symmetric":
            out.setdefault(body, []).append(dict(half=half, name=f["name"], error="its sketch or its symmetric extent is not readable"))
            continue
        x, y = np.array(pl["x_dir"], float), np.array(pl["y_dir"], float)
        out.setdefault(body, []).append(dict(
            half=half, name=f["name"], other=rest.partition("_")[2], origin=np.array(pl["origin"], float), x_dir=x, y_dir=y,
            normal=np.cross(x, y), pts=[tuple(q["pos"]) for q in sk["sketch"]["points"] if q.get("id") != "origin"],
            length=_mm(ext.get("distance")), transform=_transfer(d, body)))
    from . import sliding_dovetail_geometry as SG
    for body, joints in SG.from_export(d).items():
        out.setdefault(body, []).extend(joints)
    return out


def _mm(v):
    s = str(v).strip()
    if s.endswith("mm"):
        return float(s[:-2])
    if s.endswith("in"):
        return float(s[:-2]) * 25.4
    return float(s)


def _transfer(d, body):
    """the body's move into its component (a body_transfer's 4x4, mm), identity when none"""
    for f in d.get("features", []):
        if f.get("type") == "body_transfer" and body in (f.get("bodies") or []) and f.get("transform"):
            return np.array(f["transform"], float)
    return np.eye(4)


def trapezoid(pts, tol=1e-4):
    """the add-in's section (u into the wood, v across; mm) -> (neck, wide, depth, v centre) in mm, or a reason it is not the T10's"""
    P = np.array(pts, float)
    inside = P[P[:, 0] > -tol]
    u0, u1 = inside[:, 0].min(), inside[:, 0].max()
    m, f = inside[np.abs(inside[:, 0] - u0) < tol], inside[np.abs(inside[:, 0] - u1) < tol]
    if abs(u0) > tol or len(m) != 2 or len(f) != 2 or len(inside) != 4:
        return None, "the section is not a trapezoid from the face"
    neck, wide, depth = np.ptp(m[:, 1]), np.ptp(f[:, 1]), u1 - u0
    vc = m[:, 1].mean()
    if abs(f[:, 1].mean() - vc) > tol:
        return None, "the section is not symmetric"
    if abs((wide - neck) / 2.0 / depth - _tan()) > 1e-6:
        return None, f"its flanks lean {math.degrees(math.atan((wide - neck) / 2.0 / depth)):.4f} deg - not the T10's 14"
    return (neck, wide, depth, vc), None


def in_part(j, a, mm=25.4):
    """one joint feature placed on the analysed part (body_route analysis `a`: axes + shift_mm map the design frame to the part's,
    X = grain, Z up through the thickness, top face at z 0) -> dict, every length in inches, or dict(error=...)"""
    if j.get("variant"):
        from . import sliding_dovetail_geometry as SG
        return SG.in_part(j, a, mm)
    if j.get("error"):
        return dict(error=j["error"])
    sec, why = trapezoid(j["pts"])
    if sec is None:
        return dict(error=why)
    neck, wide, depth, vc = (v / mm for v in sec)
    R = np.zeros((3, 3))
    for i, ax in enumerate(a["axes"]):
        R[i, "xyz".index(ax[1])] = -1.0 if ax[0] == "-" else 1.0
    shift = np.array(a["shift_mm"], float)
    Tm = j["transform"]
    Rt, tt = Tm[:3, :3], Tm[:3, 3]
    P = lambda p: R @ (Rt @ p + tt) + shift           # design point -> part frame (mm)
    V = lambda v: R @ (Rt @ v)
    o, xd, yd, n = P(j["origin"]), V(j["x_dir"]), V(j["y_dir"]), V(j["normal"])
    centre = o + vc * yd                                # the section's centre line passes here (the face / shoulder plane)
    size = np.array(a["size_mm"], float)
    L, W, T = size / mm
    ax_of = lambda v: next((i for i in range(3) if abs(abs(v[i]) - 1.0) < 1e-9), None)
    ix, iy, iz = ax_of(xd), ax_of(yd), ax_of(n)
    if None in (ix, iy, iz):
        return dict(error="the joint is not square to the part")
    lo = np.array([0.0, 0.0, -size[2]])
    hi = np.array([size[0], size[1], 0.0])
    r0, r1 = centre[iz] - j["length"] / 2.0, centre[iz] + j["length"] / 2.0
    if r0 > lo[iz] + 0.01 or r1 < hi[iz] - 0.01:
        return dict(error=f"it stops short of the part's {'xyz'[iz]} edges (a stopped dovetail) - this CAM cuts through ones only")
    out = dict(half=j["half"], name=j["name"], other=j["other"], depth=round(depth, 6), neck=round(neck, 6), wide=round(wide, 6),
               run_axis="xyz"[iz])
    if j["half"] == "socket":
        if ix != 2:
            return dict(error="the socket does not open on the top or bottom face")
        face = "top" if xd[2] < 0 else "bottom"
        if abs(centre[2] - (0.0 if face == "top" else -size[2])) > 0.01:
            return dict(error="the socket's mouth is not on the face")
        if iz == 2 or iy == 2:
            return dict(error="the socket does not run along the face")
        c = centre[iy] / mm                             # across: part x or y
        if iz == 0:                                     # runs along X at y = c
            line = [[0.0, c], [L, c]]
            strip = (0.0, c - wide / 2.0, L, c + wide / 2.0)
        else:
            line = [[c, 0.0], [c, W]]
            strip = (c - wide / 2.0, 0.0, c + wide / 2.0, W)
        out.update(face=face, line=line, strip=strip, floor_depth=round(depth, 6))
        return out
    # the tail: the part's END, the section across its thickness, running across its width
    if ix != 0 or iy != 2 or iz != 1:
        return dict(error="the tail is not on the part's end (across its thickness, along its width)")
    view = "+x" if xd[0] > 0 else "-x"
    tip = centre[0] + depth * mm * xd[0]
    if abs(tip - (size[0] if view == "+x" else 0.0)) > 0.01:
        return dict(error="the tail does not end at the part's end")
    zc = centre[2] / mm                                 # the tail's centre through the thickness (part z, 0 = top)
    sx = (L - depth, L) if view == "+x" else (0.0, depth)
    out.update(view=view, centre_z=zc, footprint=(sx[0], 0.0, sx[1], W), length=L, width=W, thickness=T)
    return out


# ------------------------------------------------------------------------------------------------ the op in the vector workspace
def helper(cozy, recipe, op, vectors, eff, why):
    half = op.get("half")
    if half not in ("socket", "tail"):
        raise ValueError(f"{op['id']}: half = socket or tail")
    if half == "tail" and not recipe.get("vertical"):
        raise ValueError(f"{op['id']}: the tail is cut with the board END UP - a vertical job (the folding leaf)")
    if half == "socket" and (recipe.get("vertical") or recipe.get("rotary")):
        raise ValueError(f"{op['id']}: the socket is cut on the side's flat blank")
    lines = [v for v in vectors if not v.get("closed") and len(v["pts"]) == 2]
    if len(lines) != 1 or len(vectors) != 1:
        raise ValueError(f"{op['id']}: one centre line (two points) - the {'socket along its run' if half == 'socket' else 'end across the tail'}")
    for k in ("depth", "neck"):
        if op.get(k) is None:
            raise ValueError(f"{op['id']}: needs the joint's {k}")
    if op.get("variant") or op.get("stopped") or op.get("tapered"):
        from . import sliding_dovetail_paths as SP
        return SP.helper(cozy, recipe, op, lines[0], eff, why)
    bt = B.bit(BIT)
    neck, wide, depth = section(_size(op["depth"]), _size(op["neck"]))
    R, tan = bt["dia"] / 2.0, _tan()
    r2 = B.bit(CLEAR)["dia"] / 2.0
    if depth > bt["flute"] - 0.02 + 1e-9:
        raise ValueError(f"{op['id']}: {depth:.4f} deep - past the {bt['flute']} in the T10 cuts (its shank would rub)")
    eff.update(tool=BIT, clear_tool=CLEAR, half=half, depth=round(depth, 6), neck=round(neck, 6), wide=round(wide, 6))
    if half == "socket":
        if wide < 2 * R - 1e-6 or neck < 2 * (R - depth * tan) - 1e-6:
            raise ValueError(f"{op['id']}: a {neck:.4f} mouth / {wide:.4f} floor, {depth:.4f} deep - the 1/2 in x 14 deg bit cannot cut it")
        if neck / 2.0 - r2 - WALL_LEAVE < 0:
            raise ValueError(f"{op['id']}: the {neck:.4f} mouth is too narrow for T2 to clear the middle")
        eff["passes"] = socket_offsets(wide)
        why["tool"] = (f"T10 {bt['label']}: ONE loop at the full {depth:.4f} - in along one flank, across in the far approach pocket, out "
                       f"along the other ({len(eff['passes'])} passes, climb on both flanks); its tip makes the {wide:.4f} floor and its 14 deg "
                       "flank IS the socket's - a dovetail bit never plunges into wood or lifts through the mouth")
        why["clear_tool"] = (f"first T2 1/4: an approach pocket {APPROACH:g} long in the margin past each open end, {depth + APPROACH_EXTRA:.3f} "
                             f"deep (T10 drops into air there), and the middle inside the {neck:.4f} mouth, {WALL_LEAVE} off its walls and "
                             f"{FLOOR_LEAVE} off the floor, 1/8 per pass")
    else:
        board = op.get("board")
        if not board or len(board) != 2:
            raise ValueError(f"{op['id']}: needs the board's faces (board = [y front, y back])")
        eff["board"] = [_size(board[0]), _size(board[1])]
        yc = float(lines[0]["pts"][0][1]) - float(recipe["stock"]["y"])      # (the line comes in G54: the blank corner at stock x, y)
        sh = (yc - neck / 2.0 - eff["board"][0], eff["board"][1] - (yc + neck / 2.0))
        if min(sh) < 0.0625 - 1e-9 or max(sh) > 2 * R - 0.01:
            raise ValueError(f"{op['id']}: shoulders {sh[0]:.4f} / {sh[1]:.4f} - the T10 tip covers 1/16 to {2 * R - 0.01:.2f}")
        why["tool"] = (f"T10 {bt['label']}: one loop round the end at the {depth:.4f} shoulder - its tip on the shoulder, its 14 deg flank "
                       f"on the cheek, from air to air, climb on both faces; the tail {neck:.4f} at its neck, {wide:.4f} at its end")
        why["clear_tool"] = (f"first T2 1/4 takes {FACE_CUT} off each face (never within {WALL_LEAVE} of the tail, {FLOOR_LEAVE} above the "
                             "shoulder), 1/8 per pass, from air to air")
    why["depth"] = f"the joint's section, read from the add-in's own sketch: {neck:.4f} at the face, {wide:.4f} at {depth:.4f}"
    mat = recipe.get("material", "pine")
    fc, srcc = B.feeds(cozy.shop, CLEAR, "pocket", mat)
    eff["clear_feeds"] = dict(feed=min(float(fc["feed"]), 100.0), plunge=float(fc["plunge"]), depth_per_pass=min(float(fc.get("depth_per_pass") or STEP), STEP))
    why["clear_feeds"] = f"T2: {srcc}; 1/8 per pass at 100 IPM (Joe 10-14)"
    return dict(feed=FEEDS["feed"], plunge=FEEDS["plunge"], depth_per_pass=depth), FEEDS["src"]


def socket_offsets(wide):
    """T10 centres across the socket (an even count: the last pass comes back, so both flanks are climb)"""
    R = B.bit(BIT)["dia"] / 2.0
    c = wide / 2.0 - R
    n = max(2, int(math.ceil(2 * c / (2 * R - 0.05) - 1e-9)) + 1)
    n += n % 2
    return [round(float(v), 6) for v in np.linspace(c, -c, n)]


def programs(op, eff, base, lbl):
    first = "Clear" if eff["half"] == "socket" else "Rough"
    return [dict(base, id=f"{op['id']}/clear", label=f"{lbl} {first}", tool=eff["clear_tool"], part="clear"),
            dict(base, id=f"{op['id']}/main", label=lbl, tool=eff["tool"], part="main")]


def _frame(vecs):
    p0, p1 = (np.array(q, float) for q in vecs[0]["pts"])
    L = float(np.hypot(*(p1 - p0)))
    u = (p1 - p0) / L
    w = np.array([u[1], -u[0]])                         # to the right of the run
    return p0, u, w, L


def _pt(f, s, a, z):
    p0, u, w, _ = f
    q = p0 + s * u + a * w
    return [float(q[0]), float(q[1]), float(z)]


def _levels(depth):
    from . import toolpaths as TP
    return TP.levels(depth, STEP)


def build(p, setup, region, vecs):
    if p["eff"].get("variant"):
        from . import sliding_dovetail_paths as SP
        return SP.build(p, setup, vecs)
    from . import geom as G
    eff = p["eff"]
    f = _frame(vecs)
    p0, u, w, L = f
    R, r2 = B.bit(BIT)["dia"] / 2.0, B.bit(CLEAR)["dia"] / 2.0
    cf = eff["clear_feeds"]
    segs = []
    spec = dict(kind="band", stock=setup["stock"], tool=p["tool"],
                dovetail=dict(half=eff["half"], p0=p0.tolist(), u=u.tolist(), w=w.tolist(), L=L, depth=eff["depth"], neck=eff["neck"],
                              wide=eff["wide"], board=None))
    if eff["half"] == "socket":
        d = eff["depth"]
        offs = eff["passes"]
        wa = max(abs(c) for c in offs) + R + 0.05                       # the approach pockets hold the T10 with 0.05 to spare
        if p["part"] == "clear":
            dA = d + APPROACH_EXTRA
            nl = int(math.ceil((2 * (wa - r2)) / (0.4 * 2 * r2) - 1e-9)) + 1
            across = np.linspace(-(wa - r2), wa - r2, nl)
            for s0, s1 in ((-APPROACH + r2, -r2), (L + r2, L + APPROACH - r2)):          # approach pockets A and B, in the margin
                for z in _levels(dA):
                    pts = []
                    for k, a in enumerate(across):
                        ss = (s0, s1) if k % 2 == 0 else (s1, s0)
                        pts += [_pt(f, ss[0], a, z), _pt(f, ss[1], a, z)]
                    segs.append(dict(pts=np.array(pts), feed=cf["feed"], plunge=cf["plunge"]))
            cm = eff["neck"] / 2.0 - r2 - WALL_LEAVE                    # the middle, inside the mouth
            nm = max(1, int(math.ceil(2 * cm / (0.4 * 2 * r2) - 1e-9)) + 1) if cm > 1e-6 else 1
            mids = np.linspace(-cm, cm, nm) if nm > 1 else [0.0]
            for z in _levels(d - FLOOR_LEAVE):
                pts = []
                for k, a in enumerate(mids):
                    ss = (-APPROACH / 2, L + APPROACH / 2) if k % 2 == 0 else (L + APPROACH / 2, -APPROACH / 2)
                    pts += [_pt(f, ss[0], a, z), _pt(f, ss[1], a, z)]
                segs.append(dict(pts=np.array(pts), feed=cf["feed"], plunge=cf["plunge"]))
            zone = G.unary_union([G.Polygon([_pt(f, s0, -wa, 0)[:2], _pt(f, s1, -wa, 0)[:2], _pt(f, s1, wa, 0)[:2], _pt(f, s0, wa, 0)[:2]])
                                  for s0, s1 in ((-APPROACH, 0.0), (L, L + APPROACH))] +
                                 [G.LineString([_pt(f, -APPROACH / 2, a, 0)[:2], _pt(f, L + APPROACH / 2, a, 0)[:2]]).buffer(r2) for a in mids])
            spec.update(zone=zone.buffer(0.003), depth=dA, approach=dict(length=APPROACH, half_width=wa))
        else:
            pts = []
            for k, a in enumerate(offs):                                 # forward on +c (its flank on the right), back on -c ...
                ss = (-APPROACH / 2, L + APPROACH / 2) if k % 2 == 0 else (L + APPROACH / 2, -APPROACH / 2)
                pts += [_pt(f, ss[0], a, -d), _pt(f, ss[1], a, -d)]
            # it goes down in approach pocket A, which the T2 clear took to d + APPROACH_EXTRA: air all the way (program.body: no pecks)
            segs.append(dict(pts=np.array(pts), feed=p["eff"]["feed"], plunge=p["eff"]["plunge"], air_entry=True))
            zone = G.LineString([q[:2] for q in pts]).buffer(R + 0.003)
            spec.update(zone=zone, depth=d)
        return segs, spec
    # the tail, END UP: the board's faces from the stock's y (blank y + the stock corner)
    sy = setup["stock"][1]
    by = [eff["board"][0] + sy, eff["board"][1] + sy]
    ab = sorted(float(np.dot(np.array([0.0, yy]) - np.array([0.0, p0[1]]), w)) for yy in by)   # the faces in a (across the run)
    spec["dovetail"]["board"] = ab
    d, nk, wd = eff["depth"], eff["neck"], eff["wide"]
    out_s = (-(R + AIR), L + R + AIR)
    if p["part"] == "clear":
        r_out = (-(r2 + AIR), L + r2 + AIR)
        cuts = []
        for side, face in ((1, ab[1]), (-1, ab[0])):
            take = min(FACE_CUT, side * face - wd / 2.0 - WALL_LEAVE)  # never within WALL_LEAVE of the tail's widest (its end)
            if take > 0.01:
                cuts.append((side, side * (abs(face) + r2 - take)))
        if not cuts:
            raise ValueError(f"{p['id']}: no room for a rough pass - the tail fills the board")
        pts = []
        for z in _levels(d - FLOOR_LEAVE):
            for side, a in cuts:                                         # +a side along -u, -a side along +u: the tail on the bit's right
                ss = (r_out[1], r_out[0]) if side > 0 else (r_out[0], r_out[1])
                pts += [_pt(f, ss[0], a, z), _pt(f, ss[1], a, z)]
        segs.append(dict(pts=np.array(pts), feed=cf["feed"], plunge=cf["plunge"]))
        zone = G.unary_union([G.LineString([_pt(f, r_out[0], a, 0)[:2], _pt(f, r_out[1], a, 0)[:2]]).buffer(r2) for _, a in cuts])
        spec.update(zone=zone.buffer(0.003), depth=d - FLOOR_LEAVE)
    else:
        A = nk / 2.0 + R
        pts = [_pt(f, out_s[1], A, -d), _pt(f, out_s[0], A, -d), _pt(f, out_s[0], -A, -d), _pt(f, out_s[1], -A, -d)]
        # it goes down past the board's end (out_s: the bit's radius + AIR beyond it): air all the way (program.body: no pecks)
        segs.append(dict(pts=np.array(pts), feed=p["eff"]["feed"], plunge=p["eff"]["plunge"], air_entry=True))
        zone = G.LineString([q[:2] for q in pts]).buffer(R + 0.003)
        spec.update(zone=zone, depth=d)
    return segs, spec


# ------------------------------------------------------------------------------------------------ the exact check
def silhouette(tool, a0, z0, top=10.0):
    """the bit's profile in the section plane (a, z), its tip at (a0, z0): the dovetail's cone (and its 1/4 shank above), a flat's
    straight sides"""
    from shapely.geometry import Polygon, box
    b = B.bit(tool)
    if b["shape"] == "dovetail":
        R = b["dia"] / 2.0
        h = b["flute"]
        rt = R - h * _tan()
        return Polygon([(a0 - R, z0), (a0 + R, z0), (a0 + rt, z0 + h), (a0 + rt, z0 + top), (a0 - rt, z0 + top), (a0 - rt, z0 + h)])
    if b["shape"] != "flat":
        raise ValueError(f"T{tool}: the section check knows flat and dovetail bits")
    r = b["dia"] / 2.0
    return box(a0 - r, z0, a0 + r, z0 + top)


def target(dv):
    """Legacy section/wood pair, or a new variant's complete analytic 3D target.

    The variant model exposes contains(s, a, z) and retains(s, a, z), in inches.
    """
    if dv.get("variant"):
        from . import sliding_dovetail_sweep as SS
        return SS.target(dv)
    from shapely.geometry import Polygon, box
    nk, wd, d = dv["neck"], dv["wide"], dv["depth"]
    if dv["half"] == "socket":
        return Polygon([(-nk / 2, 0.0), (nk / 2, 0.0), (wd / 2, -d), (-wd / 2, -d)]), box(-50.0, -50.0, 50.0, 0.0)
    a0, a1 = dv["board"]
    tail = Polygon([(-nk / 2, -d), (nk / 2, -d), (wd / 2, 0.0), (-wd / 2, 0.0)])
    return box(a0, -d, a1, 0.0).difference(tail), box(a0, -50.0, a1, 0.0)


def _far(geom, other):
    """the farthest any point of `geom` lies from `other` (boundaries densified to TOL / 4)"""
    import shapely
    if geom.is_empty:
        return 0.0
    pts = shapely.get_coordinates(shapely.segmentize(geom, TOL / 4))
    return float(max(other.distance(shapely.Point(q)) for q in pts)) if len(pts) else 0.0


def section_check(nc_path, dv, finishing):
    """the written program against the joint's section. finishing (the T10): its cut must BE the section; a clearing program's cut
    must lie inside it. Moves that are not a full pass (along the line, through its whole length at one a and z) must keep their
    footprint off the part's run, or lie inside the section. -> dict(pass_, fails, over_in, under_in, passes)"""
    if dv.get("variant"):
        from . import sliding_dovetail_sweep as SS
        return SS.section_check(nc_path, dv, finishing)
    from shapely.ops import unary_union
    from shapely.geometry import MultiPoint
    from .sim import read_nc
    tool, mv = read_nc(nc_path)
    b = B.bit(tool)
    rb = b["dia"] / 2.0
    p0, u, w, L = np.array(dv["p0"]), np.array(dv["u"]), np.array(dv["w"]), float(dv["L"])
    tg, wood = target(dv)
    fails, sil, full, passes, prev = [], [], [], [], None
    for k, x, y, z, ln in mv:
        if None in (x, y, z):
            prev = None
            continue
        cur = (float(np.dot(np.array([x, y]) - p0, u)), float(np.dot(np.array([x, y]) - p0, w)), z)
        if k == 1 and prev is not None:
            (s0, a0, z0), (s1, a1, z1) = prev, cur
            if abs(a1 - a0) < 1e-6 and abs(z1 - z0) < 1e-6 and min(s0, s1) <= 1e-6 and max(s0, s1) >= L - 1e-6:
                full.append(silhouette(tool, a0, z0))
                passes.append((round(a0, 5), round(z0, 5)))
            elif max(s0, s1) + rb > TOL and min(s0, s1) - rb < L - TOL:
                hull = MultiPoint(list(silhouette(tool, a0, z0).exterior.coords) + list(silhouette(tool, a1, z1).exterior.coords)).convex_hull
                cut = hull.intersection(wood)
                if not cut.is_empty and _far(cut, tg) > TOL:
                    fails.append(f"line {ln}: a move that is not a full pass cuts the part {_far(cut, tg):.4f} outside the joint")
                sil.append(hull)
        prev = cur
    U = unary_union(full + sil).intersection(wood) if full or sil else None
    if U is None or U.is_empty or not full:
        return dict(pass_=False, fails=fails + ["no pass cuts the joint from edge to edge"], over_in=None, under_in=None, passes=passes)
    over = _far(U.difference(tg), tg)
    Uf = unary_union(full).intersection(wood)          # the section is made only by passes through the whole run (a short one leaves the ends)
    under = _far(tg.difference(Uf), Uf) if finishing else 0.0
    if over > TOL:
        fails.append(f"cuts {over:.4f} past the joint's section (TOL {TOL})")
    if finishing and under > TOL:
        fails.append(f"leaves {under:.4f} of the joint's section uncut (TOL {TOL})")
    return dict(pass_=not fails, fails=fails, over_in=round(over, 5), under_in=round(under, 5), passes=passes,
                cut_area_in2=round(U.area, 6), section_area_in2=round(tg.area, 6))


def audit(nc_path, spec, s, p, st, field=None):
    """the heightfield audit on the wood the setup's earlier programs left (T10 drops into the T2's approach pocket), then the
    exact section check. field: the wood already set up (a BOTTOM setup: side A's, flipped, and its earlier programs)"""
    import os
    from . import sim
    fld = field
    if fld is None:
        fld = sim.field_for(spec)
        for q in s["programs"]:
            if q["id"] == p["id"]:
                break
            rec = st.get(q["id"]) or {}
            if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
                sim.prestamp(fld, rec["file"])
    # past the blank (the board's end, END UP) is air: the T10 drops there - the fresh field holds wood everywhere it spans
    x0, y0, x1, y1, T = spec["stock"]
    X, Y = np.meshgrid(fld.xs, fld.ys)
    fld.S[(X < x0) | (X > x1) | (Y < y0) | (Y > y1)] = -(T + 1.0)
    a = sim.audit(nc_path, spec, field=fld, pre_cut=True)
    dv = dict(spec["dovetail"])
    if dv.get("variant") and p["part"] == "main":
        rec = st.get(p["id"].rsplit("/", 1)[0] + "/clear") or {}
        if rec.get("pass") and rec.get("file"):
            dv["clear_nc"] = rec["file"]
    sc = section_check(nc_path, dv, finishing=p["part"] == "main")
    a["section"] = {k: v for k, v in sc.items() if k != "fails"}
    if dv.get("insertion_check"):
        a["insertion"] = dv["insertion_check"]
    if not sc["pass_"]:
        a["pass_"] = False
        a["fails"] = list(a["fails"]) + ["section: " + x for x in sc["fails"]]
    return a
