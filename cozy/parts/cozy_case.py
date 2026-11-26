"""Part type "cozy_case": a solid-wood CASE (carcass / bookcase / wall cabinet / shelf unit) from W x H x D and a joinery choice - our own
version of what parametric-furniture add-ins do (Wood Working Wizard's carcass generator), built on Joe's rules:

  * SOLID WOOD ONLY (pine by default) - no ply back: the back is a solid panel, grain vertical, that FLOATS in a rabbet at the back of
    the sides (wood movement across its width) and is screwed through slotted holes into the top / bottom / shelves;
  * the sides' grain runs vertical, the top / bottom / shelves' grain runs side to side: every piece moves front-to-back together
    (no cross-grain glue joint);
  * joinery: "dado" (top + bottom in rabbets at the ends of the sides, fixed shelves in dados) or "rabbet" (top + bottom in rabbets,
    no fixed shelves glued - the shelves sit on 5 mm pins); housing depth a third of the side;
  * adjustable shelves: rows of 5 mm shelf-pin holes (32 mm system) front and back of every bay that has no fixed shelf;
  * CNC makes everything: every cut is a dado / rabbet / hole the flat-panel layout (cozy/addins/flat.py) turns into CAM.

Case frame: X = width (left -> right facing the front), Y = depth (front = 0), Z = up; origin = the front-bottom-left corner; inches.
Same interface as cozy.parts.frame_panel_door: PARAMS / DEFAULTS / build(p) -> definitions + occurrences + joints."""
import math

SPECIES = "pine"
MM = 1 / 25.4

PARAMS = {
    "CaseWidth": (30.0, "outside width"),
    "CaseHeight": (36.0, "outside height"),
    "CaseDepth": (12.0, "outside depth (sides, front to back)"),
    "BoardThick": (0.75, "sides, top, bottom, shelves"),
    "BackThick": (0.5, "solid back panel"),
    "HousingDepth": (0.25, "dado / rabbet depth into the side (a third of a 3/4 side)"),
    "Fit": (0.005, "housing clearance each side of a board"),
    "BackRabbet": (0.375, "back rabbet width into each side"),
    "FixedShelves": (1, "fixed shelves in dados (joinery dado), evenly spaced"),
    "AdjustableShelves": (1, "loose shelves on 5 mm pins (per bay without a fixed shelf)"),
    "PinRows": (1, "1 = shelf-pin holes in the sides; 0 = none"),
    "PinInset": (1.5, "pin hole centres from the front and back edges of the bay"),
    "PinPitch": (32 * MM, "pin hole spacing (32 mm system)"),
    "PinDepth": (0.375, "pin hole depth"),
    "Joinery": (0, "0 = dado (fixed shelves glued in dados), 1 = rabbet only (all shelves on pins)"),
    "MoveSwing": (0.011, "back panel movement per inch of width (pine 0.0022 x 5 % MC swing)"),
}
DEFAULTS = {k: v for k, (v, _) in PARAMS.items()}


def _box(x0, y0, z0, x1, y1, z1):
    return [round(v, 6) for v in (x0, y0, z0, x1 - x0, y1 - y0, z1 - z0)]


def _cyl(cx, cy, cz, r, h, axis):
    return [round(v, 6) for v in (cx, cy, cz, r, h, *axis)]


def layout(p):
    """the heights of the fixed shelves and the bays (z0, z1) between the housings"""
    H, T = p["CaseHeight"], p["BoardThick"]
    n = int(p["FixedShelves"]) if int(p["Joinery"]) == 0 else 0
    inner0, inner1 = T, H - T
    clear = (inner1 - inner0 - n * T) / (n + 1)
    shelves = [inner0 + clear * (k + 1) + T * k for k in range(n)]
    bays, z = [], inner0
    for s in shelves + [inner1]:
        bays.append((z, s))
        z = s + T
    return shelves, bays


def build(p=None):
    p = {**DEFAULTS, **(p or {})}
    W, H, D, T = p["CaseWidth"], p["CaseHeight"], p["CaseDepth"], p["BoardThick"]
    BT, HD, F, BR = p["BackThick"], p["HousingDepth"], p["Fit"], p["BackRabbet"]
    if not (0.5 <= T <= 1.5) or HD >= T / 2 + 1e-9:
        raise ValueError("boards 1/2 .. 1-1/2 thick; the housing no deeper than half the side")
    if W < 2 * T + 4 or H < 2 * T + 4 or D < BT + 3:
        raise ValueError("the case is too small for its boards")
    if BR >= T - 0.1:
        raise ValueError("the back rabbet would leave less than 0.1 of the side")
    shelves, bays = layout(p)
    Din = D - BT                                                     # top / bottom / shelves stop at the back panel
    # ---- the RIGHT side (local x 0 = its inner face, x T = outside); the left side is its mirrored instance
    sd = []
    sd.append(dict(name="rabbet_top", kind="rabbet", why=f"top in a rabbet {HD:g} deep, {T:g} + fit", box=_box(0, 0, H - T - F, HD, Din, H)))
    sd.append(dict(name="rabbet_bottom", kind="rabbet", why=f"bottom in a rabbet {HD:g} deep", box=_box(0, 0, 0, HD, Din, T + F)))
    for k, z in enumerate(shelves):
        sd.append(dict(name=f"dado_{k + 1}", kind="dado", why=f"fixed shelf {k + 1} in a dado {T + 2 * F:.4f} x {HD:g}",
                       box=_box(0, 0, z - F, HD, Din, z + T + F)))
    sd.append(dict(name="back_rabbet", kind="rabbet", why=f"back panel rabbet {BR:g} x {BT:g}", box=_box(0, Din, 0, BR, D, H)))
    pins = []
    if int(p["PinRows"]) and int(p["AdjustableShelves"]):
        r = (5 * MM + 0.004) / 2
        for b, (z0, z1) in enumerate(bays):
            n = int((z1 - z0 - 3.0) // p["PinPitch"])                # holes from 1-1/2 above the bay floor to 1-1/2 below its top
            if n < 1:
                continue
            zs = [z0 + 1.5 + k * p["PinPitch"] for k in range(n + 1) if z0 + 1.5 + k * p["PinPitch"] <= z1 - 1.5 + 1e-9]
            for zc in zs:
                for yc, tag in ((p["PinInset"], "front"), (Din - p["PinInset"], "back")):
                    pins.append(dict(name=f"pin_b{b + 1}_{tag}_{round(zc, 3)}", kind="hole", why="5 mm shelf pin",
                                     box=_box(0, yc - r, zc - r, p["PinDepth"], yc + r, zc + r), cyl=_cyl(0, yc, zc, r, p["PinDepth"], (1, 0, 0))))
    sd += pins
    # ---- top / bottom (identical boards), shelves, back
    tw = W - 2 * T + 2 * HD                                          # into both housings, ends glued against the housing floors
    sw = tw
    bw_in = W - 2 * T + 2 * BR
    mv = bw_in * p["MoveSwing"] / 2 + 1 / 32
    bw = round(bw_in - 2 * mv, 4)
    adj_w = W - 2 * T - 2 * 0.0625                                   # loose shelves: 1/16 short each side
    defs = {
        "case_side": dict(cutlist="Case side", stock=[T, D, H], cuts=sd, adds=[], grain="z", setup="flat",
                          note="defined as the RIGHT side (local x 0 = its inner face); the left side is its mirrored instance"),
        "case_top": dict(cutlist="Case top / bottom", stock=[tw, Din, T], cuts=[], adds=[], grain="x", setup="flat"),
        "case_back": dict(cutlist="Case back (floats)", stock=[bw, BT, H - 1 / 16], cuts=[], adds=[], grain="z", setup="flat",
                          note=f"floats in the back rabbets: {mv:.4f} short of each rabbet wall for movement; screw through slotted holes"),
    }
    if shelves:
        defs["case_shelf"] = dict(cutlist="Case fixed shelf", stock=[sw, Din, T], cuts=[], adds=[], grain="x", setup="flat")
    if int(p["AdjustableShelves"]):
        defs["case_loose_shelf"] = dict(cutlist="Case adjustable shelf", stock=[adj_w, Din - 0.25, T], cuts=[], adds=[], grain="x", setup="flat",
                                        note="sits on 5 mm pins; 1/4 short of the back")
    occ = [dict(name="side_R", component="case_side", at=[W - T, 0.0, 0.0]),
           dict(name="side_L", component="case_side", at=[T, 0.0, 0.0], mirror="x", side="LEFT"),
           dict(name="top", component="case_top", at=[T - HD, 0.0, H - T]),
           dict(name="bottom", component="case_top", at=[T - HD, 0.0, 0.0]),
           dict(name="back", component="case_back", at=[T - BR + mv, Din, 1 / 32])]
    joints = [dict(a="top", b="side_L", kind="rabbet (glued)"), dict(a="top", b="side_R", kind="rabbet (glued)"),
              dict(a="bottom", b="side_L", kind="rabbet (glued)"), dict(a="bottom", b="side_R", kind="rabbet (glued)"),
              dict(a="back", b="side_R", kind="floats (screws in slots)", contact=False)]
    for k, z in enumerate(shelves):
        occ.append(dict(name=f"shelf_{k + 1}", component="case_shelf", at=[T - HD, 0.0, z]))
        joints += [dict(a=f"shelf_{k + 1}", b="side_L", kind="dado (glued)"), dict(a=f"shelf_{k + 1}", b="side_R", kind="dado (glued)")]
    if int(p["AdjustableShelves"]):
        for b, (z0, z1) in enumerate(bays):
            if z1 - z0 > 6:
                occ.append(dict(name=f"loose_shelf_{b + 1}", component="case_loose_shelf", at=[T + 0.0625, 0.0, (z0 + z1) / 2 - T / 2]))
    return dict(params=p, definitions=defs, occurrences=occ, joints=joints, size=[W, D, H])
