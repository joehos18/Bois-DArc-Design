"""TWISTS on the rotary - barley, rope and any multi-start spiral, our own code (10-22 night; researched against Legacy's CCAM Pro
"Spiral Barley Twist" / "Spiral Rope Twist" and Vectric's Wrapped Spiral Layout, no code taken). Better than the form-bit way:
pitch, hand and starts are the user's, the groove is any cove shape cut by any ball (several passes across it), the depth FADES in
and out at the ends (no plunge-and-lift, no separate end cuts), and the twist follows a turned profile, not only a cylinder.

Geometry (X along the axis from the chuck end, A the rotary in degrees, the writer's frame: the bit at A cuts stock angle -A):
  a start k's groove centre at X is cut at A = A0_k + hand * 360 * (X - x0) / pitch          (hand +1 right, -1 left)
  the groove is a cove `width` wide and `depth` deep measured square to the groove; it crosses X at the helix angle
  psi = atan(2 pi r / pitch), so an axial offset u is u sin(psi) across it. The ball is dropped onto the cove in that square
  section, so it never cuts the cove walls wider than drawn.
Every pass moves X, A and Z together (a helix): G93 inverse time, F on every line. FIRST simultaneous X+A program on the Masso:
AIR PASS FIRST (the T1B legs only ever turned A between passes). A never winds up: each pass starts at the A (+- 360s) nearest the
last one."""
import math

import numpy as np

from . import bits as B


def base_radius(profile, xs, r0):
    """the turned surface the twist is cut into: the profile [[x, r], ...] (or a cylinder r0)"""
    if profile:
        P = np.asarray(profile, float)
        return np.interp(xs, P[:, 0], P[:, 1])
    return np.full(len(xs), float(r0))


def cove(u, width, depth):
    """the groove's depth at a distance u across it (square to the groove): an elliptical cove, 0 at its edges"""
    a = np.clip(np.abs(u) / (width / 2.0), 0.0, 1.0)
    return depth * np.sqrt(1.0 - a * a)


def fade(xs, x0, x1, length):
    """0 at the twist's ends rising smoothly to 1 over `length` (a smoothstep: the groove eases in and out of the turned surface)"""
    if length <= 0:
        return np.ones(len(xs))
    t = np.clip(np.minimum(xs - x0, x1 - xs) / length, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def ball_floor(tool, width, depth, u_pass, du=0.002):
    """how deep the ball's tip may go when its centre is u_pass across the groove: dropped onto the cove in its square section"""
    b = B.bit(tool)
    rb = b["dia"] / 2.0
    off = np.arange(-rb, rb + du / 2, du)
    f, _ = B.profile_fn(tool)
    h = f(np.abs(off))                                          # the ball's surface above its tip
    return float(np.min(cove(u_pass + off, width, depth) + h))  # (depths are positive: the tip may go only as deep as every point allows)


def plan(x0, x1, starts, pitch, hand, width, depth, tool, profile=None, r0=1.0, stepover=None, fade_len=None, depth_per_pass=0.125,
         res=0.02, outside_r=None):
    """the passes: [(start k, depth level, axial-offset in the square section, X array, A array, tip-radius array)]"""
    b = B.bit(tool)
    if b["shape"] not in ("ball", "tapered_ball"):
        raise ValueError(f"T{tool}: a twist is cut with a ball (any size up to the groove's width)")
    if width < b["dia"] - 1e-9:
        raise ValueError(f"the groove is {width:g} wide - narrower than T{tool} ({b['dia']:g})")
    flutes = not pitch                                          # no pitch: straight FLUTES along X (the same coves, A held)
    if (pitch is not None and pitch < 0) or starts < 1:
        raise ValueError("pitch >= 0 (0 = straight flutes) and at least one start")
    pitch = float(pitch or 0.0)
    hand = 1 if str(hand).lower().startswith("r") or hand == 1 else -1
    so = float(stepover or b["dia"] * 0.25)
    fl = float((pitch / 4.0 if pitch else width) if fade_len is None else fade_len)   # (a flute: a teardrop end its own width long)
    xs = np.arange(x0, x1 + res / 2, res)
    rbase = base_radius(profile, xs, r0)
    # the ball must also stay off the turned surface round the groove - and what stands past its ends (a shoulder, the blank): 10-22,
    # a flute stopped against a collar cut into the collar's face. Its tip may come no lower than that surface dropped onto it.
    rb_ = b["dia"] / 2.0
    xp = np.arange(x0 - rb_ - 2 * res, x1 + rb_ + 2 * res + res / 2, res)
    bp = base_radius(profile, np.clip(xp, x0, x1), r0)
    if profile:
        P_ = np.asarray(profile, float)
        out = (xp < P_[0, 0] + 1e-6) | (xp > P_[-1, 0] - 1e-6)
        bp = np.where(out, outside_r if outside_r is not None else bp, bp)
    elif outside_r is not None:
        bp = np.where((xp < x0) | (xp > x1), outside_r, bp)
    # inside the twist the coves govern; only what stands past its ends - the end itself counts as past it (a shoulder's face)
    bp = np.where((xp > x0 + 1e-6) & (xp < x1 - 1e-6), -np.inf, bp)
    from scipy.ndimage import maximum_filter1d
    fprof, _ = B.profile_fn(tool)
    m_ = int(math.floor(rb_ / res))
    ofs = np.arange(-m_, m_ + 1)
    hh = fprof(np.abs(ofs * res))
    j0 = int(round((x0 - xp[0]) / res))
    floor_base = np.max(np.stack([bp[j0 + o:j0 + o + len(xs)] - h_ for o, h_ in zip(ofs, hh)]), axis=0)
    # near a wall that floor curves up (the ball's own shape): a straight move between two legal points dips under it, so each point
    # takes the highest floor of itself and its neighbours (10-22: a flute's last move cut 0.2 into its collar)
    floor_base = maximum_filter1d(floor_base, 3, mode="nearest")
    if float((rbase - depth).min()) < 0.25:
        raise ValueError(f"the groove would go down to radius {float((rbase - depth).min()):.3f} - the core must stay 1/4")
    # the least fade anywhere under the ball: its footprint reaches toward the end, where the groove is already shallower (10-22: the
    # fade at the ball's centre cut 0.027 into the eased ends)
    from scipy.ndimage import minimum_filter1d
    fd = minimum_filter1d(fade(xs, x0, x1, fl), 2 * int(math.ceil(b["dia"] / 2.0 / res)) + 1, mode="nearest")
    psi = np.arctan2(2 * np.pi * rbase, pitch) if not flutes else np.zeros(len(xs))    # the groove's angle to the axis
    # offsets across the groove (square section), the centre first then out to both walls, never past where the ball fits
    rb = b["dia"] / 2.0
    half = max(0.0, width / 2.0 - rb * 0.999)
    offs = [0.0]
    k = 1
    while k * so <= half + 1e-9:
        offs += [k * so, -k * so]
        k += 1
    full = {u: ball_floor(tool, width, depth, u) for u in offs}
    levels = []
    d = depth_per_pass
    while d < depth - 1e-9:
        levels.append(d)
        d += depth_per_pass
    levels.append(depth)
    passes = []
    for kk in range(int(starts)):
        a0 = 360.0 * kk / starts
        for lv in levels:
            for u in offs:
                tipd = min(full[u], lv) * fd                    # this level's depth (no deeper than the ball may go), eased at the ends
                if flutes:                                      # across a flute is round the axis: the same arc at every radius
                    A = a0 + np.degrees(u / rbase)
                else:
                    ux = u / np.maximum(np.sin(psi), 1e-6)      # the square-section offset as an axial one
                    A = a0 + hand * 360.0 * (xs - ux - x0) / pitch
                passes.append((kk, lv, u, xs.copy(), A, np.maximum(rbase - tipd, floor_base)))
    return passes, dict(hand=hand, offsets=offs, levels=levels, fade=fl, psi_deg=[round(float(np.degrees(psi.min())), 1),
                                                                                    round(float(np.degrees(psi.max())), 1)])


def design(x0, x1, starts, pitch, hand, width, depth, xs, angs, profile=None, r0=1.0, fade_len=None, blank_r=None, cell=None):
    """the finished twisted surface as radius per (stock angle, X) on the check's grid - for CozyCheck M4's design check. cell =
    (dx, da deg): each cell holds the LOWEST surface inside it (the cove's walls are steep: a sample a hundredth off reads a
    right cut as a gouge - as on the cabriole, 10-22)"""
    if cell:
        dx, da = cell
        r = None
        for ox in (-dx / 2, 0.0, dx / 2):
            for oa in (-da / 2, 0.0, da / 2):
                q = design(x0, x1, starts, pitch, hand, width, depth, np.asarray(xs) + ox, np.asarray(angs) + oa, profile, r0, fade_len,
                           blank_r)
                r = q if r is None else np.minimum(r, q)
        return r
    hand = 1 if str(hand).lower().startswith("r") or hand == 1 else -1
    fl = float((pitch / 4.0 if pitch else width) if fade_len is None else fade_len)   # (a flute: a teardrop end its own width long)
    inside = (xs >= x0) & (xs <= x1)
    rb = base_radius(profile, np.clip(xs, x0, x1), r0)
    flutes = not pitch
    psi = np.arctan2(2 * np.pi * rb, pitch) if not flutes else None
    fd = fade(xs, x0, x1, fl) * inside
    S, X = np.meshgrid(np.asarray(angs, float), xs, indexing="ij")
    g = np.zeros_like(S)
    for kk in range(int(starts)):
        a0 = 360.0 * kk / starts
        # the stock angle s is under the groove centre where -s = a0 + hand*360*(x'-x0)/pitch  ->  x' = x0 + (-s - a0)*pitch/(360 hand)
        if flutes:                                              # the arc round the axis to the flute's centre (stock angle -a0)
            dd = np.abs(((S + a0 + 180.0) % 360.0) - 180.0)
            g = np.maximum(g, cove(np.radians(dd) * rb[None, :], width, depth))
            continue
        phase = ((-S - a0) / (360.0 * hand)) * pitch
        ua = (X - x0 - phase) % pitch
        ua = np.minimum(ua, pitch - ua)                         # the axial distance to the nearest turn of this groove
        g = np.maximum(g, cove(ua * np.sin(psi)[None, :], width, depth))
    r = np.where(inside[None, :], rb[None, :] - g * fd[None, :], blank_r if blank_r is not None else rb[None, :])
    return r


def write(path, passes, job, name, title, tool, radius, length, feed, plunge, machine=None, swing=None, square=None):
    """the twist program: each pass a helix in G93 inverse time (X, A and Z together, F on every line). swing (TASK_007): the blank's
    swing radius (rotary.swing_radius) - every A turn happens at SAFE_ABOVE over it, clear of a square blank's corners"""
    from ..post.redline import post_for
    from . import rotary as RW
    post = post_for(machine)                                    # TASK_006: Tango's profile -> the Redline post (720 deg A limit)
    safe_r = max(radius, float(swing or 0.0)) + RW.SAFE_ABOVE
    lines = post.header(job, name, title, RW.area(radius, length, square), int(tool), B.header_tool(tool),
                        "X0 = the blank end at the CHUCK, Z0 = the rotation CENTRELINE, A0 = the seam line UP",
                        "rotary: the blank already TURNED to the twist's base profile (run the Turned Profile first) - FIRST X+A "
                        "SIMULTANEOUS PROGRAM ON THE MASSO: AIR PASS FIRST", "1 run", safe=safe_r)
    from .rotary import wrap_comment                            # R2d-2: no header comment line over 100 characters (code lines as before)
    lines = [w for ln in lines for w in (wrap_comment(ln) if ln.startswith("(") else [ln])]
    a_cur = 0.0
    for n_, (_, _, _, X, A, Rt) in enumerate(passes):
        if n_ % 2:                                              # every other pass back along X: A unwinds instead of piling up turns
            X, A, Rt = X[::-1], A[::-1], Rt[::-1]
        # start at the A nearest the last one (A never winds up)
        shift = 360.0 * round((a_cur - A[0]) / 360.0)
        A = A + shift
        lines.append(f"G0 Z{safe_r:.4f}")
        lines += post.rotary_step(A[0], seconds=max(0.05, abs(A[0] - a_cur) / 360.0 * 2.0))
        lines.append(f"G0 X{X[0]:.4f}")
        lines.append(f"G0 Z{Rt[0] + 0.1:.4f}")
        lines.append(f"G1 Z{Rt[0]:.4f} F{plunge:.0f}")
        lines.append("G93")
        for i in range(1, len(X)):
            r_mid = 0.5 * (Rt[i] + Rt[i - 1])
            L = math.sqrt((X[i] - X[i - 1]) ** 2 + (Rt[i] - Rt[i - 1]) ** 2 + (math.radians(A[i] - A[i - 1]) * r_mid) ** 2)
            minutes = max(L / feed, 1e-4)
            lines.append(f"G1 X{X[i]:.4f} Z{Rt[i]:.4f} A{A[i]:.4f} F{1.0 / minutes:.2f}")
        lines.append("G94")
        a_cur = float(A[-1])
    lines += post.trailer(safe=safe_r)
    bad = post.check(lines)
    if bad:
        raise RuntimeError(f"{name}: the post check refused it: {bad[:5]}")
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return dict(file=path, lines=len(lines), a_travel=round(a_cur, 1))
