"""Part type "cozy_cabinet": a solid-wood kitchen / bath / shop CABINET from W x H x D - base, wall or tall - with its joinery, shelves,
back and face frame. Our own version of what carcass-generator add-ins do (Kerf360, Wood Working Wizard, JoinerCAD), written fresh
on Joe's rules (Cabinet Maker, Add-ins A 10-20):

  * SOLID WOOD ONLY (pine by default) - never ply, never MDF. The back is BOARDS (each no wider than BackBoardMax), grain vertical,
    floating in the sides' back rabbets with a movement gap between boards and at each rabbet wall (screws through slotted holes);
  * WOOD MOVEMENT ALWAYS: sides grain vertical, bottom / top / stretchers / shelves grain side to side - every case piece moves
    front-to-back together (no cross-grain glue joint); the face frame is glued long grain to long grain (stiles on the sides' front
    edges, rails on the bottom / top front edges);
  * joinery: the bottom in a dado (a rabbet when it sits at the very bottom), the top (wall / tall) in a rabbet, a base cabinet's two
    stretchers in the top rabbet, fixed shelves in dados, loose shelves on 5 mm pins (32 mm pitch);
  * face frame: rails with INTEGRAL TENONS into the stiles (Joe's rule: the CNC makes every tenon) - or half laps (every cut flat);
  * base cabinets: a toe-kick notch in both sides and a kick board;
  * CNC makes everything: every cut is a dado / rabbet / notch / hole / shoulder the flat layout (cozy/addins/flat.py) turns into CAM;
    the stiles' mortises open on an edge, so they are folding-leaf work (listed by Flat Layout).

Cabinet frame: X = width (left -> right facing the front), Y = depth (y = 0 = the FACE FRAME's front; the case box starts behind it),
Z = up; origin = the front-bottom-left corner; inches. Same interface as cozy.parts.cozy_case: PARAMS / DEFAULTS / build(p)."""
import math

SPECIES = "pine"
MM = 1 / 25.4
KINDS = ("base", "wall", "tall")

PARAMS = {
    "CabWidth": (30.0, "outside width"),
    "CabHeight": (34.5, "outside height (base 34-1/2 under the counter, wall 30, tall 84)"),
    "CabDepth": (24.0, "outside depth, face frame included"),
    "CabKind": (0, "0 = base (toe kick, stretchers under the counter), 1 = wall (top + bottom), 2 = tall (top + bottom, toe kick)"),
    "BoardThick": (0.75, "sides, bottom, top, stretchers, shelves"),
    "BackThick": (0.5, "back boards"),
    "BackBoardMax": (7.25, "widest back board (a solid 1x8): wider backs are several boards"),
    "HousingDepth": (0.25, "dado / rabbet depth into a side (a third of a 3/4 side)"),
    "Fit": (0.005, "housing clearance each side of a board"),
    "BackRabbet": (0.375, "back rabbet width into each side"),
    "ToeHeight": (4.0, "toe-kick height (base / tall)"),
    "ToeDepth": (3.0, "toe-kick depth from the face frame's front"),
    "KickThick": (0.5, "toe-kick board"),
    "StretcherWidth": (4.0, "base cabinet: front + back stretchers under the counter"),
    "FixedShelves": (0, "fixed shelves in dados, evenly spaced"),
    "AdjustableShelves": (1, "loose shelves on 5 mm pins (per bay without a fixed shelf)"),
    "PinRows": (1, "1 = shelf-pin holes in the sides; 0 = none"),
    "PinInset": (1.5, "pin hole centres from the front and back of the bay"),
    "PinPitch": (32 * MM, "pin hole spacing (32 mm system)"),
    "PinDepth": (0.375, "pin hole depth"),
    "PinsPerRow": (6, "pin holes per row (centred in the bay)"),
    "FaceFrame": (1, "1 = a face frame, 0 = frameless (no face frame)"),
    "FrameThick": (0.75, "face frame thickness"),
    "StileWidth": (1.5, "face frame stiles"),
    "RailWidth": (1.5, "face frame rails"),
    "FrameJoint": (0, "0 = integral tenons into the stiles (M&T), 1 = half laps (all flat)"),
    "TenonLength": (0.75, "rail tenon length into the stile"),
    "MortiseExtra": (0.0625, "glue room past the tenon end"),
    "MoveSwing": (0.011, "movement per inch of width across the grain (pine 0.0022 x 5 % MC swing)"),
}
DEFAULTS = {k: v for k, (v, _) in PARAMS.items()}


def _box(x0, y0, z0, x1, y1, z1):
    return [round(v, 6) for v in (x0, y0, z0, x1 - x0, y1 - y0, z1 - z0)]


def _cyl(cx, cy, cz, r, h, axis):
    return [round(v, 6) for v in (cx, cy, cz, r, h, *axis)]


def kind_name(p):
    return KINDS[int(p["CabKind"])] if 0 <= int(p["CabKind"]) < 3 else "base"


def check(p):
    """Joe's rules and the shop's limits, before any geometry: -> list of refusals (empty = buildable)"""
    out = []
    W, H, D, T = p["CabWidth"], p["CabHeight"], p["CabDepth"], p["BoardThick"]
    if not (0.5 <= T <= 1.5):
        out.append("boards 1/2 .. 1-1/2 thick")
    if p["HousingDepth"] >= T / 2:
        out.append("a housing no deeper than half the side")
    if W < 2 * T + 6 or H < 12 or D < 6:
        out.append("the cabinet is too small for its boards")
    if max(H, D, W) > 96:
        out.append("no part longer than 96 in (an 8 ft board)")
    if p["BackRabbet"] >= T - 0.1:
        out.append("the back rabbet would leave less than 0.1 of the side")
    if int(p["FaceFrame"]) and (p["StileWidth"] < 1.0 or p["RailWidth"] < 1.0):
        out.append("face frame stiles and rails at least 1 in wide")
    if int(p["FaceFrame"]) and int(p["FrameJoint"]) == 0 and p["TenonLength"] + p["MortiseExtra"] >= p["StileWidth"] - 0.25:
        out.append("the rail tenon must stop 1/4 short of the stile's outer edge")
    if int(p["CabKind"]) in (0, 2) and (p["ToeHeight"] < 2 or p["ToeDepth"] < 1):
        out.append("toe kick at least 2 in high, 1 in deep")
    return out


def layout(p):
    """the box's z levels: bottom (z0, z1), top housing, fixed shelves, bays (z0, z1) for loose shelves"""
    H, T = p["CabHeight"], p["BoardThick"]
    k = int(p["CabKind"])
    toe = p["ToeHeight"] if k in (0, 2) else 0.0
    rail = p["RailWidth"] if int(p["FaceFrame"]) else T
    zb0 = toe + max(rail - T, 0.0)                     # the bottom's top flush with the bottom rail's top edge
    inner0, inner1 = zb0 + T, H - T
    n = int(p["FixedShelves"])
    clear = (inner1 - inner0 - n * T) / (n + 1)
    shelves = [inner0 + clear * (j + 1) + T * j for j in range(n)]
    bays, z = [], inner0
    for s in shelves + [inner1]:
        bays.append((z, s))
        z = s + T
    return dict(toe=toe, zb0=zb0, shelves=shelves, bays=bays, inner=(inner0, inner1))


def build(p=None):
    p = {**DEFAULTS, **(p or {})}
    bad = check(p)
    if bad:
        raise ValueError("; ".join(bad))
    W, H, D, T = p["CabWidth"], p["CabHeight"], p["CabDepth"], p["BoardThick"]
    BT, HD, F, BR = p["BackThick"], p["HousingDepth"], p["Fit"], p["BackRabbet"]
    kind = int(p["CabKind"])
    FF = int(p["FaceFrame"])
    FT = p["FrameThick"] if FF else 0.0
    L = layout(p)
    toe, zb0 = L["toe"], L["zb0"]
    Dc = D - FT                                        # the case box behind the face frame
    Din = Dc - BT                                      # bottom / top / shelves stop at the back boards
    # ------------------------------------------------ the RIGHT side (local x 0 = its inner face; the left side is its mirror)
    sd = []
    if zb0 <= 1e-9:
        sd.append(dict(name="rabbet_bottom", kind="rabbet", why=f"bottom in a rabbet {HD:g} deep", box=_box(0, 0, 0, HD, Din, T + F)))
    else:
        sd.append(dict(name="dado_bottom", kind="dado", why=f"bottom in a dado {T + 2 * F:.4f} x {HD:g}",
                       box=_box(0, 0, zb0 - F, HD, Din, zb0 + T + F)))
    sd.append(dict(name="rabbet_top", kind="rabbet",
                   why=("front + back stretchers" if kind == 0 else "top") + f" in a rabbet {HD:g} deep",
                   box=_box(0, 0, H - T - F, HD, Din, H)))
    for j, z in enumerate(L["shelves"]):
        sd.append(dict(name=f"dado_shelf_{j + 1}", kind="dado", why=f"fixed shelf {j + 1} in a dado {T + 2 * F:.4f} x {HD:g}",
                       box=_box(0, 0, z - F, HD, Din, z + T + F)))
    sd.append(dict(name="rabbet_back", kind="rabbet", why=f"back boards' rabbet {BR:g} x {BT:g}", box=_box(0, Din, toe, BR, Dc, H)))
    if toe > 0:
        td = p["ToeDepth"] - FT                        # the notch behind the face frame line
        if td > 0.05:
            sd.append(dict(name="notch_toe", kind="notch", why=f"toe kick {p['ToeDepth']:g} deep x {toe:g} high",
                           box=_box(0, 0, 0, T, td, toe)))
    if int(p["PinRows"]) and int(p["AdjustableShelves"]):
        r = (5 * MM + 0.004) / 2
        for b, (z0, z1) in enumerate(L["bays"]):
            span = z1 - z0 - 3.0
            n = min(int(p["PinsPerRow"]), int(span // p["PinPitch"]) + 1)
            if n < 2:
                continue
            zc0 = (z0 + z1) / 2 - (n - 1) * p["PinPitch"] / 2
            for k in range(n):
                zc = zc0 + k * p["PinPitch"]
                for yc, tag in ((p["PinInset"], "f"), (Din - p["PinInset"], "b")):
                    sd.append(dict(name=f"pin_{b + 1}{tag}{k + 1}", kind="hole", why="5 mm shelf pin",
                                   box=_box(0, yc - r, zc - r, p["PinDepth"], yc + r, zc + r), cyl=_cyl(0, yc, zc, r, p["PinDepth"], (1, 0, 0))))
    tw = W - 2 * T + 2 * HD                            # into both housings
    defs = {"cab_side": dict(cutlist="Cabinet side", stock=[T, Dc, H], cuts=sd, adds=[], grain="z", setup="flat",
                             note="defined as the RIGHT side (local x 0 = its inner face); the left side is its mirrored instance")}
    occ = [dict(name="side_R", component="cab_side", at=[W - T, FT, 0.0]),
           dict(name="side_L", component="cab_side", at=[T, FT, 0.0], mirror="x", side="LEFT")]
    joints = []
    defs["cab_bottom"] = dict(cutlist="Cabinet bottom", stock=[tw, Din, T], cuts=[], adds=[], grain="x", setup="flat")
    occ.append(dict(name="bottom", component="cab_bottom", at=[T - HD, FT, zb0]))
    joints += [dict(a="bottom", b="side_L", kind="dado (glued)"), dict(a="bottom", b="side_R", kind="dado (glued)")]
    if kind == 0:
        sw = p["StretcherWidth"]
        defs["cab_stretcher"] = dict(cutlist="Cabinet stretcher", stock=[tw, sw, T], cuts=[], adds=[], grain="x", setup="flat",
                                     note="front + back under the counter; screw the counter up through slotted holes")
        occ.append(dict(name="stretcher_F", component="cab_stretcher", at=[T - HD, FT, H - T]))
        occ.append(dict(name="stretcher_B", component="cab_stretcher", at=[T - HD, FT + Din - sw, H - T]))
        joints += [dict(a=f"stretcher_{e}", b=f"side_{s}", kind="rabbet (glued)") for e in "FB" for s in "LR"]
    else:
        defs["cab_top"] = dict(cutlist="Cabinet top", stock=[tw, Din, T], cuts=[], adds=[], grain="x", setup="flat")
        occ.append(dict(name="top", component="cab_top", at=[T - HD, FT, H - T]))
        joints += [dict(a="top", b="side_L", kind="rabbet (glued)"), dict(a="top", b="side_R", kind="rabbet (glued)")]
    if L["shelves"]:
        defs["cab_shelf_fixed"] = dict(cutlist="Cabinet fixed shelf", stock=[tw, Din, T], cuts=[], adds=[], grain="x", setup="flat")
        for j, z in enumerate(L["shelves"]):
            occ.append(dict(name=f"shelf_{j + 1}", component="cab_shelf_fixed", at=[T - HD, FT, z]))
            joints += [dict(a=f"shelf_{j + 1}", b="side_L", kind="dado (glued)"), dict(a=f"shelf_{j + 1}", b="side_R", kind="dado (glued)")]
    if int(p["AdjustableShelves"]):
        adj_w = W - 2 * T - 2 * 0.0625
        defs["cab_shelf"] = dict(cutlist="Cabinet adjustable shelf", stock=[adj_w, Din - 0.25, T], cuts=[], adds=[], grain="x", setup="flat",
                                 note="sits on 5 mm pins; 1/16 short each side, 1/4 short of the back")
        for b, (z0, z1) in enumerate(L["bays"]):
            if z1 - z0 > 8:
                occ.append(dict(name=f"loose_shelf_{b + 1}", component="cab_shelf", at=[T + 0.0625, FT, (z0 + z1) / 2 - T / 2]))
    # ------------------------------------------------ back boards: floating, each no wider than BackBoardMax, movement gaps
    bw_in = W - 2 * T + 2 * BR                         # rabbet wall to rabbet wall
    n = max(1, math.ceil((bw_in - 0.125) / p["BackBoardMax"]))
    bw = (bw_in - 0.125) / n                           # first guess, then the gaps follow each board's own movement
    gap = max(0.0625, bw * p["MoveSwing"])
    bw = round((bw_in - (n + 1) * gap) / n, 4)
    bh = H - toe - 1 / 32
    defs["cab_back"] = dict(cutlist="Cabinet back board", stock=[bw, BT, bh], cuts=[], adds=[], grain="z", setup="flat",
                            note=f"{n} boards, {gap:.4f} apart and from each rabbet wall (movement {p['MoveSwing']:g}/in); "
                                 "screw into the bottom / top / shelves through slotted holes - never glue")
    for j in range(n):
        occ.append(dict(name=f"back_{j + 1}", component="cab_back", at=[T - BR + gap + j * (bw + gap), FT + Din, toe + 1 / 32]))
    joints.append(dict(a="back_1", b="side_L", kind="floats (screws in slots)", contact=False))
    # ------------------------------------------------ toe kick board (base / tall)
    if toe > 0 and p["ToeDepth"] - FT > 0.05 + p["KickThick"]:
        defs["cab_kick"] = dict(cutlist="Toe kick", stock=[W, p["KickThick"], toe - 1 / 32], cuts=[], adds=[], grain="x", setup="flat",
                                note="screwed up into the bottom; the floor scribe is planed to fit")
        occ.append(dict(name="kick", component="cab_kick", at=[0.0, p["ToeDepth"] - p["KickThick"], 0.0]))
    # ------------------------------------------------ face frame
    if FF:
        SW, RW, TL, ME = p["StileWidth"], p["RailWidth"], p["TenonLength"], p["MortiseExtra"]
        fh = H - toe
        tt = round(math.floor(FT / 3 * 16 + 1e-9) / 16, 4)          # tenon a third of the frame thickness, down to a 16th
        tt = max(tt, 0.25)                                           # never thinner than the 1/4 bit cuts its mortise
        sh = 0.25 if RW <= 1.5 else 0.375                            # shoulders across the rail's width
        tw_ = RW - 2 * sh
        stile_cuts = []
        rail_z = [("bot", toe), ("top", H - RW)]
        if int(p["FrameJoint"]) == 0:
            for tag, z in rail_z:
                zl = z - toe
                stile_cuts.append(dict(name=f"mortise_{tag}", kind="mortise",
                                       why=f"rail tenon {tt:g} x {tw_:g} x {TL:g} + {ME:g} glue room, {F:g} fit a side",
                                       box=_box(0, FT / 2 - tt / 2 - F, zl + sh - F, TL + ME, FT / 2 + tt / 2 + F, zl + RW - sh + F)))
            rl = W - 2 * SW + 2 * TL
            rail_cuts = []
            for end, x0 in (("left", 0.0), ("right", rl - TL)):
                for k, b in enumerate([(x0, 0, 0, x0 + TL, FT / 2 - tt / 2, RW), (x0, FT / 2 + tt / 2, 0, x0 + TL, FT, RW),
                                       (x0, FT / 2 - tt / 2, 0, x0 + TL, FT / 2 + tt / 2, sh),
                                       (x0, FT / 2 - tt / 2, RW - sh, x0 + TL, FT / 2 + tt / 2, RW)]):
                    rail_cuts.append(dict(name=f"shoulder_{end}_{k + 1}", kind="tenon_shoulder", why="tenon shoulder", box=_box(*b)))
            rail_at = SW - TL
            fj = "M&T (integral tenon, glued)"
        else:
            for tag, z in rail_z:
                zl = z - toe
                stile_cuts.append(dict(name=f"lap_{tag}", kind="housing", why=f"half lap {SW:g} x {RW:g}, half the frame thick, from the BACK",
                                       box=_box(0, FT / 2, zl, SW, FT, zl + RW)))
            rl = W
            rail_cuts = [dict(name=f"lap_{e}", kind="housing", why="half lap, from the FRONT", box=_box(x0, 0, 0, x0 + SW, FT / 2, RW))
                         for e, x0 in (("left", 0.0), ("right", W - SW))]
            rail_at = 0.0
            fj = "half lap (glued)"
        # the RIGHT stile is the definition (local x 0 = its inner edge, where the mortise opens); the left stile is its mirror
        defs["ff_stile"] = dict(cutlist="Face frame stile", stock=[SW, FT, fh], cuts=stile_cuts, adds=[], grain="z", setup="flat",
                                note="defined as the RIGHT stile; the left one is its mirrored instance",
                                **({"structural": True} if kind == 0 else {}))
        defs["ff_rail"] = dict(cutlist="Face frame rail", stock=[rl, FT, RW], cuts=rail_cuts, adds=[], grain="x", setup="flat",
                               note="tenons included" if int(p["FrameJoint"]) == 0 else "laps over both stiles")
        occ += [dict(name="stile_R", component="ff_stile", at=[W - SW, 0.0, toe]),
                dict(name="stile_L", component="ff_stile", at=[SW, 0.0, toe], mirror="x", side="LEFT"),
                dict(name="rail_bot", component="ff_rail", at=[rail_at, 0.0, toe]),
                dict(name="rail_top", component="ff_rail", at=[rail_at, 0.0, H - RW])]
        if int(p["FrameJoint"]) == 0:
            # the right stile's mortises sit at its inner edge (local x 0); mirrored, the left stile's do too
            pass
        joints += [dict(a=f"rail_{r}", b=f"stile_{s}", kind=fj) for r in ("bot", "top") for s in "LR"]
        joints += [dict(a="stile_L", b="side_L", kind="glued, long grain"), dict(a="stile_R", b="side_R", kind="glued, long grain")]
    return dict(params=p, definitions=defs, occurrences=occ, joints=joints, size=[W, D, H], kind=kind_name(p))


def cut_list(built):
    """rows {part, qty, T, W, L, species, note} from build(): T = thinnest, L = along the grain"""
    q = {}
    for o in built["occurrences"]:
        q[o["component"]] = q.get(o["component"], 0) + 1
    rows = []
    for key, d in built["definitions"].items():
        st = list(d["stock"])
        ax = "xyz".index(d["grain"]) if d.get("grain") in ("x", "y", "z") else max(range(3), key=lambda i: st[i])
        t_ax = min((i for i in range(3) if i != ax), key=lambda i: st[i])
        w_ax = next(i for i in range(3) if i not in (ax, t_ax))
        rows.append(dict(part=d["cutlist"], key=key, qty=q.get(key, 0), T=round(st[t_ax], 4), W=round(st[w_ax], 4), L=round(st[ax], 4),
                         species=SPECIES, note=d.get("note", "")))
    return rows
