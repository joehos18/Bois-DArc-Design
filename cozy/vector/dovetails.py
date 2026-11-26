"""Dovetail joints, our own code (plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026", modelled on what the VCarve Dovetail Creator DOES:
pins and tails from a board edge, the angled faces cut with ordinary tooling). Clean-room: no gadget code was read, only its dialog.
The shop's way (our ccam_joinery VERTICAL mode + the Bath Hutch dovetail CAM) decides the setups:

  TAILS   the tail board lies FLAT; the sockets between the tails are cleared THROUGH with a straight bit (their flanks stand square to the
          face, which is what a tail's flank is). The sockets' inside corners get dogbones (the pins' tips are square); for half-blind the
          tail TIPS are rounded to the straight bit's radius (the pin board's closed socket corners are round).
  PINS    the pin board stands END UP in the folding leaf (vertical work area). The waste between the pins is a trapezoid in the board's
          cross-section (its flanks lean through the thickness), so a straight bit following that trapezoid cuts the true angle - no
          dovetail bit, no staircase. Through: open on both faces. Half-blind: closed `lap` short of the outer face.
  DOVETAIL BIT (method="dovetail_bit", thin stock): the tails are cut END UP with T10 Amana 45804 (1/2 x 14 deg) - one full-depth pass
          per socket from air to air through the thickness, after a T2 slot down the socket centre takes the load (the Bath Hutch way:
          a dovetail bit cannot step down or lift through the mouth).

Coordinates (inches): a board's joint edge runs along v (0 .. width, across the board); u = distance in from the board's END toward the
baseline (0 = the end grain, L = the baseline = the mating board's thickness). Pin-board cross-section: X = v, Y = 0 at the OUTER face."""
import math

import numpy as np
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

PINE_RATIO = 1 / 6.0                       # 1:6 - the classic softwood slope (about 9.5 deg)
DOVETAIL_BIT = 10                          # Amana 45804, 1/2 x 14 deg (SHOP-051) - the bit in the tool library as T10
DOVETAIL_BIT_R = 0.25
DOVETAIL_BIT_ANGLE = 14.0
DOVETAIL_BIT_CUT = 0.5
DOVETAIL_BIT_STANDIN = ("the T10 dovetail bit (Amana 45804) geometry (1/2 dia, 14 deg, 1/2 cut) is from the "
                        "tool library, not a measurement - Joe measures it before a cut")


def layout(width, tail_len, count=None, angle_deg=None, pin_narrow=0.375, edge=None, method="flat", bit_dia=0.25):
    """the joint along the edge: `count` tails, sockets `pin_narrow` wide at the END (u = 0) widening toward the baseline; the edge
    sockets (half pins) `edge` wide at the end. method dovetail_bit: angle 14 and the socket widths are what T10 cuts in one pass."""
    W, L = float(width), float(tail_len)
    if method == "dovetail_bit":
        a = DOVETAIL_BIT_ANGLE
        if L > DOVETAIL_BIT_CUT - 0.02:
            raise ValueError(f"the tails are {L:.3f} long - past the {DOVETAIL_BIT_CUT} in T10 cuts (use method flat)")
        pin_narrow = 2 * (DOVETAIL_BIT_R - L * math.tan(math.radians(a)))       # what one T10 pass leaves at the end
    else:
        a = float(angle_deg) if angle_deg else math.degrees(math.atan(PINE_RATIO))
    if not 5.0 <= a <= 20.0:
        raise ValueError("dovetail angle: 5 .. 20 deg")
    t = math.tan(math.radians(a))
    pn = float(pin_narrow)
    e = float(edge) if edge is not None else pn
    n = int(count) if count else max(1, int(round(W / 2.0)))
    tw = (W - 2 * e - (n - 1) * pn) / n
    tb = tw - 2 * L * t
    if tb < bit_dia + 0.02:
        raise ValueError(f"{n} tails in {W:.3f}: each tail is only {tb:.3f} at the baseline - fewer tails, a smaller angle or narrower pins")
    if method != "dovetail_bit" and pn < bit_dia + 0.02:
        raise ValueError(f"pins {pn:.3f} at the end: the {bit_dia} in bit needs at least {bit_dia + 0.02:.3f} to clear the socket")
    centres = [e + tw / 2 + k * (tw + pn) for k in range(n)]
    st = [DOVETAIL_BIT_STANDIN] if method == "dovetail_bit" else []
    return dict(width=W, tail_len=L, angle=a, tan=t, count=n, pin_narrow=pn, edge=e, tail_tip=tw, tail_base=tb, centres=centres,
                method=method, standins=st)


def tail_poly(lay, k, u0=0.0, u1=None):
    """tail k in (v, u) between u0 and u1 (default the whole tail)"""
    L = lay["tail_len"]
    u1 = L if u1 is None else u1
    c, t, tw = lay["centres"][k], lay["tan"], lay["tail_tip"]
    h0, h1 = tw / 2 - u0 * t, tw / 2 - u1 * t
    return Polygon([(c - h0, u0), (c + h0, u0), (c + h1, u1), (c - h1, u1)])


def _to_board(geom, end, length, width, x, y):
    """(v, u) joint coordinates -> a flat board's (x along its length, y across it); end 'start' = the end at x, 'end' = at x + length"""
    from shapely import affinity
    if end == "start":
        g = affinity.affine_transform(geom, [0, 1, 1, 0, x, y])                       # x = u, y = v
    else:
        g = affinity.affine_transform(geom, [0, -1, 1, 0, x + length, y])              # x = length - u
    return g


def tail_board(length, width, lay, ends=("start", "end"), x=0.0, y=0.0, bit_dia=0.25, round_tips=False, dogbones=True, margin=None):
    """the FLAT tail board: (part outline, socket waste to clear through). The waste reaches past the end by `margin` (air) so the
    straight bit clears the whole socket; the sockets' baseline corners get dogbones; round_tips rounds the tail tips (half-blind)."""
    from . import extras as X
    L, W = lay["tail_len"], lay["width"]
    m = bit_dia + 0.06 if margin is None else margin
    r = bit_dia / 2.0
    tails = []
    for k in range(lay["count"]):
        tp = tail_poly(lay, k, -m, L + 0.002)
        if round_tips:                                           # the pin board's closed corners are this round: the tips must clear them
            tp = tail_poly(lay, k, 0.0, L + 0.5)
            tp = tp.buffer(-(r + 0.005), join_style="round").buffer(r + 0.005, quad_segs=24).intersection(box(-1, 0.0, W + 1, L + 0.002))
        tails.append(tp)
    zone = box(-m, -m, W + m, L)                                   # v beyond the edges: the edge sockets open to the side too
    waste = zone.difference(unary_union(tails)).intersection(box(-m, -m, W + m, L))
    waste = Polygon() if waste.is_empty else waste
    part = box(0, 0, length, width)
    out_waste = []
    for end in ends:
        w_ = _to_board(waste, end, length, width, x, y)
        out_waste.append(w_)
    W_all = unary_union(out_waste)
    if dogbones:                                                  # square pin tips meet the socket floor: relieve those corners
        W_all = X.dogbones(W_all, bit_dia, "inside")
    part = box(x, y, x + length, y + width).difference(W_all)
    return part, W_all


def pin_sockets(lay, pin_t, kind="through", lap=None, clearance=0.004, x=0.0, y=0.0, bit_dia=0.25):
    """the PIN board's waste in its END-UP cross-section (X = v across the board, Y from the OUTER face at y): one trapezoid per tail,
    `clearance` per side for glue. Through: from past the outer face to past the inner face. Half-blind: from the lap to past the inner
    face (its outer corners stay round: bit radius)."""
    t, m = lay["tan"], bit_dia + 0.06
    P = float(pin_t)
    out = []
    if kind == "through":
        y0 = 0.0
        if abs(lay["tail_len"] - P) > 1e-6:
            raise ValueError(f"through dovetails: the tails ({lay['tail_len']}) must be as long as the pin board is thick ({P})")
    elif kind == "half_blind":
        lp = float(lap if lap is not None else max(0.125, round(P / 4 * 16) / 16))
        if not 0.0625 <= lp <= P - 0.125:
            raise ValueError(f"half-blind lap {lp}: between 1/16 and the pin board thickness less 1/8")
        y0 = lp
        if abs(lay["tail_len"] - (P - lp)) > 1e-6:
            raise ValueError(f"half-blind: the tails must be {P - lp:.4f} long (pin board {P} less the lap {lp})")
    else:
        raise ValueError("kind: through or half_blind")
    for k, c in enumerate(lay["centres"]):
        def half(Y):
            return lay["tail_tip"] / 2 - (Y - y0) * t + clearance
        ys = (-m if kind == "through" else y0, P + m)
        poly = Polygon([(c - half(ys[0]), ys[0]), (c + half(ys[0]), ys[0]), (c + half(ys[1]), ys[1]), (c - half(ys[1]), ys[1])])
        out.append(poly)
    reg = unary_union(out)
    from shapely import affinity
    return affinity.translate(reg, x, y), (y0 if kind == "half_blind" else None)


def tails_dovetail_bit(lay, tail_t, feed=45.0, plunge=15.0, clear_feed=100.0, clear_plunge=15.0, step=0.125, x=0.0, y=0.0):
    """method dovetail_bit, the tail board END UP (X = v, Y through its thickness, Z0 = the end grain): returns (T2 clearing segments,
    T10 segments). T2 slots each socket down its centre (inside the narrow mouth, 1/8 per pass, both directions); T10 then runs ONE
    pass at the baseline depth from air to air (a dovetail bit cannot step down or lift through the mouth) - two passes for a socket
    wider than the bit."""
    L, t = lay["tail_len"], lay["tan"]
    r0 = DOVETAIL_BIT_R
    ya, yb = y - (r0 + 0.6), y + float(tail_t) + r0 + 0.6        # start and finish in air, clear of the faces (the bit's tip is 1/2 wide)
    T2, T10 = [], []
    sockets = []                                                 # (centre of the T10 pass or passes, mouth half width)
    W = lay["width"]
    e_base = lay["edge"] + L * t
    sockets.append([e_base - r0])                                # left edge socket: the flank at e_base
    for k in range(lay["count"] - 1):
        c = (lay["centres"][k] + lay["centres"][k + 1]) / 2.0
        sockets.append([c])
    sockets.append([W - e_base + r0])
    from . import toolpaths as TP
    for cs in sockets:
        cx = float(np.clip(np.mean(cs), 0.13, W - 0.13))          # the T2 slot stays inside the mouth (and on the board)
        for j, z in enumerate(TP.levels(L, step)):
            a, b = (ya, yb) if j % 2 == 0 else (yb, ya)
            T2.append(dict(pts=np.array([[x + cx, a, z], [x + cx, b, z]]), feed=clear_feed, plunge=clear_plunge))   # (levels are negative)
        for j, c in enumerate(cs):
            a, b = (ya, yb) if j % 2 == 0 else (yb, ya)
            T10.append(dict(pts=np.array([[x + c, a, -L], [x + c, b, -L]]), feed=feed, plunge=plunge))
    return T2, T10


def check_fit(lay, pin_t, kind="through", lap=None, clearance=0.004, samples=9):
    """the tails (as the flat tail board leaves them) against the pin board's sockets at every depth: returns the smallest gap each
    side (>= 0 = they slide together, the clearance is the glue line)"""
    reg, y0 = pin_sockets(lay, pin_t, kind, lap, clearance)
    y0 = y0 or 0.0
    worst = 9.0
    for Y in np.linspace(y0 + 1e-4, float(pin_t) - 1e-4, samples):
        u = Y - y0
        for k, c in enumerate(lay["centres"]):
            h = lay["tail_tip"] / 2 - u * lay["tan"]
            seg = reg.intersection(box(c - 2, Y - 1e-5, c + 2, Y + 1e-5))
            if seg.is_empty:
                return -1.0
            x0, _, x1, _ = [g for g in (seg.geoms if hasattr(seg, "geoms") else [seg]) if g.bounds[0] <= c <= g.bounds[2]][0].bounds
            worst = min(worst, (c - h) - x0, x1 - (c + h))
    return worst
