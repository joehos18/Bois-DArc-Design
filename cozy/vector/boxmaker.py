"""The BOX MAKER, our own code (plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026"; modelled on what the VCarve Box Creator DOES - a box
W x D x H, finger or dovetail corners, a lid, a bottom - and on boxes.py's idea of edges; no code from either). Shop rules decide it:

  SOLID WOOD ONLY   every panel is solid wood from shopdata/materials.json (no ply, no MDF); blanks are boards / glue-ups with the
                    grain along X, and every panel's grain runs the way a box's does (walls around the box, bottom + lid along W)
  WOOD MOVEMENT     the bottom FLOATS in a groove: it stops short of the groove floor across its grain by what the wood moves over the
                    shop's design moisture swing (+ 1/32); the lid's locating lip (overlay) or the inset lid gets the same allowance
  CNC MAKES IT ALL  fingers / tails cut flat, dogboned; dovetail PINS end up in the folding leaf (the shop's vertical work area) - no
                    jigs, no laminations; channels 1/8 per pass at 100 IPM (the dado op), cut both directions

A box is a list of JOBS, each an ordinary vector job (own audit + CozyCheck lights through cozy/vector/workspace.py):
  "<name> Walls"         flat: grooves for the bottom, lid rabbets (inset), tail sockets cleared (dovetail), the walls cut out
  "<name> Pins"          vertical (dovetail only): the end walls' pins, one program run on all 4 ends, OUTER face to the front
  "<name> Bottom + Lid"  flat: the bottom panel, the lid (overlay lid: its underside lip) - one job per thickness"""
import math

from shapely.geometry import box as sbox
from shapely.ops import unary_union

from . import dovetails as DV
from . import geom as G

GAP = 0.75            # between panels on a blank: a cut-out path (1/4 bit) + the lip / rabbet run-outs (0.31) + air
MARGIN = 0.75
MAX_BLANK = 43.5      # a blank 2 in off both fences on the 47.5 bed


def movement(width, material, shop):
    """what a solid panel `width` across its grain moves EACH SIDE over the shop's design moisture swing"""
    try:
        sp = shop.material(material)
    except Exception:
        raise ValueError(f"{material!r} is not a solid wood in the shop's materials (solid wood only - no ply, no MDF)")
    if any(w in str(material).lower() for w in ("ply", "mdf", "osb", "particle")):
        raise ValueError(f"{material}: solid wood only (Joe's rule)")
    return float(width) * float(sp["movement_tangential"]) * float(sp.get("design_mc_swing", 6.0)) / 2.0, sp


def _round16(v):
    return math.floor(v * 64 + 1e-9) / 64.0


def fingers(length, height, mate_t, n, start_with_finger, ends=("start", "end"), clearance=0.005, bit_dia=0.25):
    """a wall with finger (box) joints at its ends: (part region, finger width). n fingers across the height (odd); this wall KEEPS
    fingers 0, 2, 4 ... when start_with_finger, else 1, 3, 5 ...; the notches are `clearance` wider each side and dogboned"""
    from . import extras as X
    f = height / n
    if f < bit_dia + 0.1:
        raise ValueError(f"{n} fingers in {height:.3f}: each {f:.3f} wide - the {bit_dia} in bit needs {bit_dia + 0.1:.3f}; fewer fingers")
    m = bit_dia + 0.06
    notch = []
    for k in range(n):
        keep = (k % 2 == 0) == bool(start_with_finger)
        if keep:
            continue
        v0 = -m if k == 0 else k * f - clearance
        v1 = height + m if k == n - 1 else (k + 1) * f + clearance
        for end in ends:
            if end == "start":
                notch.append(sbox(-m, v0, mate_t, v1))
            else:
                notch.append(sbox(length - mate_t, v0, length + m, v1))
    waste = X.dogbones(unary_union(notch), bit_dia, "inside")
    return sbox(0, 0, length, height).difference(waste), f


def design(W, D, H, T=0.5, joint="finger", fingers_n=None, lid="overlay", lid_t=None, bottom_t=0.25, material="pine", shop=None,
           clearance=0.005, bit_dia=0.25, dovetail_count=None, dovetail_angle=None, groove_up=0.25):
    """the box's panels (outside W x D, wall height H), joinery and allowances - geometry only (nothing saved)"""
    W, D, H, T = float(W), float(D), float(H), float(T)
    if min(W, D) < 2 * T + 1.0 or H < 1.0:
        raise ValueError("the box is too small for its walls")
    if not 0.25 <= T <= 1.0:
        raise ValueError("wall thickness 1/4 .. 1 in")
    lt = float(lid_t if lid_t is not None else T)
    bt = float(bottom_t)
    gw = round(bt + 0.015, 4)                                    # the bottom slides in: 1/64 over its thickness
    gd = round(min(T / 2.0, 0.25), 4)                            # half the wall, at most 1/4
    if lid not in ("overlay", "inset", "none"):
        raise ValueError("lid: overlay, inset or none")
    if joint not in ("finger", "dovetail"):
        raise ValueError("joint: finger or dovetail")
    why = {}
    walls = []
    Hw = H
    if lid == "inset":
        rw = round(T / 2.0, 4)                                   # the rabbet: half the wall into the face, the lid's thickness down
        why["lid"] = f"INSET lid {lt:g} thick in a rabbet {rw:g} into each wall's inner top edge"
    elif lid == "overlay":
        why["lid"] = f"OVERLAY lid {lt:g} thick, the full outside size, a lip on its underside drops inside the walls"
    else:
        why["lid"] = "no lid"
    # ------------------------------------------------------------------ corners
    if joint == "finger":
        n = int(fingers_n) if fingers_n else max(3, int(round(Hw / max(0.75, 1.5 * T))) | 1)
        if n % 2 == 0:
            n += 1
        fb, f = fingers(W, Hw, T, n, True, clearance=clearance, bit_dia=bit_dia)
        en, _ = fingers(D, Hw, T, n, False, clearance=clearance, bit_dia=bit_dia)
        why["joint"] = (f"{n} fingers {f:.3f} wide (odd: the front + back keep the top and bottom fingers), notches {clearance} wider each side "
                        f"for glue, every inside corner dogboned for the {bit_dia} in bit")
        walls += [dict(name="Front", length=W, height=Hw, region=fb, waste=None), dict(name="Back", length=W, height=Hw, region=fb, waste=None),
                  dict(name="End L", length=D, height=Hw, region=en, waste=None), dict(name="End R", length=D, height=Hw, region=en, waste=None)]
        pins = None
    else:
        lay = DV.layout(Hw, T, count=dovetail_count, angle_deg=dovetail_angle, bit_dia=bit_dia)
        part, waste = DV.tail_board(W, Hw, lay, ("start", "end"), bit_dia=bit_dia)
        why["joint"] = (f"through dovetails: {lay['count']} tails on the front + back at {lay['angle']:.1f} deg ("
                        f"{'1:6, the softwood slope' if dovetail_angle is None else 'asked'}), pins {lay['pin_narrow']:g} at their narrow "
                        "(outer) face; the tails' sockets cleared through flat + dogboned; the PINS cut END UP in the folding leaf with the "
                        "straight bit following the angle through the thickness")
        walls += [dict(name="Front", length=W, height=Hw, region=part, waste=waste), dict(name="Back", length=W, height=Hw, region=part, waste=waste),
                  dict(name="End L", length=D, height=Hw, region=sbox(0, 0, D, Hw), waste=None),
                  dict(name="End R", length=D, height=Hw, region=sbox(0, 0, D, Hw), waste=None)]
        pin_reg, _ = DV.pin_sockets(lay, T, "through", bit_dia=bit_dia)
        pins = dict(layout=lay, region=pin_reg, width=Hw, thick=T, depth=round(T + 0.01, 4))
    # ------------------------------------------------------------------ bottom (floats) + lid
    class _S:
        def material(self, m):
            raise KeyError(m)
    shop = shop or _S()
    Win, Din = W - 2 * T, D - 2 * T                                # inside
    mv, sp = movement(Din + 2 * gd, material, shop)
    bot_w = _round16(Win + 2 * gd - 2 * (1 / 32))                  # along the grain: 1/32 short of each groove floor
    bot_d = _round16(Din + 2 * gd - 2 * (mv + 1 / 32))             # across: + the movement each side
    why["bottom"] = (f"solid {material} {bt:g} thick, grain along W, FLOATS in a {gw:g} x {gd:g} groove {groove_up:g} up from the bottom edge: "
                     f"{bot_w:.4f} x {bot_d:.4f} - across its grain it stops {mv + 1 / 32:.4f} short of each groove floor ({sp.get('name', material)} "
                     f"moves {mv:.4f} each side over a {sp.get('design_mc_swing', 6)} % moisture swing); never glued")
    for w in walls:                                                # stopped grooves: into the joint zone, never out of a visible face
        L = w["length"]
        w["groove"] = sbox(T - gd, groove_up, L - T + gd, groove_up + gw)
        if lid == "inset":
            w["rabbet"] = sbox(-(bit_dia + 0.06), Hw - lt, L + bit_dia + 0.06, Hw + bit_dia + 0.06)
    parts2 = [dict(name="Bottom", length=bot_w, height=bot_d, t=bt, region=sbox(0, 0, bot_w, bot_d))]
    if lid != "none":
        if lid == "inset":
            mvl, _ = movement(Din + 2 * rw, material, shop)
            lw = _round16(Win + 2 * rw - 2 * (1 / 32))
            ld = _round16(Din + 2 * rw - 2 * (mvl + 1 / 32))
            parts2.append(dict(name="Lid", length=lw, height=ld, t=lt, region=sbox(0, 0, lw, ld)))
            why["lid"] += f": {lw:.4f} x {ld:.4f} (across its grain {mvl + 1 / 32:.4f} each side for movement)"
        else:
            mvl, _ = movement(D, material, shop)
            cl = 1 / 32
            px0, py0 = T + cl, T + cl + mvl                          # the lip's plug: inside the walls, + movement across the grain
            lip = sbox(-(bit_dia + 0.06), -(bit_dia + 0.06), W + bit_dia + 0.06, D + bit_dia + 0.06).difference(sbox(px0, py0, W - px0, D - py0))
            parts2.append(dict(name="Lid", length=W, height=D, t=lt, region=sbox(0, 0, W, D), lip=lip, lip_depth=round(min(lt / 2, 0.25), 4),
                               face="bottom"))
            why["lid"] += (f": W x D; the lip pocket {min(lt / 2, 0.25):g} deep leaves a plug {W - 2 * px0:.4f} x {D - 2 * py0:.4f} that drops inside "
                           f"the walls ({cl:g} along, {cl + mvl:.4f} across the grain for movement) - cut with the lid UNDERSIDE UP")
    return dict(W=W, D=D, H=H, T=T, joint=joint, lid=lid, material=material, walls=walls, panels=parts2, pins=pins, groove=dict(w=gw, d=gd),
                why=why, lid_t=lt, bottom_t=bt)


def shelf(items, max_w=MAX_BLANK, gap=GAP, margin=MARGIN):
    """lay rectangles (length along X = the grain) in rows: [(item, x, y)], blank w, h"""
    rows, out = [], []
    x = y = margin
    row_h = 0.0
    for it in sorted(items, key=lambda i: (-i["height"], -i["length"])):
        if x + it["length"] + margin > max_w and x > margin:
            x, y = margin, y + row_h + gap
            row_h = 0.0
        out.append((it, x, y))
        x += it["length"] + gap
        row_h = max(row_h, it["height"])
    w = max(px + it["length"] for it, px, py in out) + margin
    h = max(py + it["height"] for it, px, py in out) + margin
    if w > MAX_BLANK + 1e-9 or h > MAX_BLANK + 1e-9:
        raise ValueError(f"the panels need a {w:.1f} x {h:.1f} blank - bigger than the bed takes (tile or split the job)")
    return out, round(w, 4), round(h, 4)


def vectors_of(region, dx, dy):
    from shapely import affinity
    return G.from_polygon(affinity.translate(region, dx, dy)) if not region.is_empty else []
