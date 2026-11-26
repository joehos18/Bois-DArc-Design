"""Part type "frame_panel_door": an inset frame-and-panel door - 2 stiles, 2 rails with integral tenons, a floating panel with a
raised field and a carved relief seated in a pocket in the field. Same construction as the Pine Welsh Dresser doors
(designs/welsh_dresser/layout.py: tenon_end, panel, raised field, carving pocket) so the programs can be checked against the
dresser door programs.

Door frame: X = width (left -> right facing the front), Y = depth (front face = 0, +Y = back), Z = up; inches; origin = the door's
front-bottom-left corner. Every number comes from the parameter sheet (PARAMS); nothing else is hard-coded.

build(p) returns the COMPONENT DEFINITIONS (each in its own local frame: origin = its stock min corner) and the OCCURRENCES that place
them in the door (linked, or mirrored + linked with a LEFT flag). Cuts are named tool bodies with a kind:
  mortise | rabbet | tenon_shoulder (made on the vertical leaf) | relief_seat (the carving pocket; CAM puts the relief there)."""
import math

PARAMS = {  # name: (value, note) - the spreadsheet; dresser door 1 values (layout.py R1.1, 10-17 TEN_L 0.875)
    "DoorWidth": (10.375, "overall door width (opening 10-1/2 less 1/16 gap each side)"),
    "DoorHeight": (17.875, "overall door height"),
    "DoorThick": (0.875, "frame thickness"),
    "FrameWidth": (2.0, "stile and rail width"),
    "TenonLength": (0.875, "integral tenon length (mortise 15/16 fits the 1 in flute of the E218)"),
    "TenonThick": (0.3125, "tenon thickness"),
    "Shoulder": (0.375, "tenon edge shoulder (tenon width = FrameWidth - 2 x Shoulder)"),
    "MortiseExtra": (0.0625, "mortise deeper than the tenon (glue room)"),
    "Fit": (0.005, "mortise clearance each side"),
    "Rabbet": (0.4375, "panel rabbet width into the frame"),
    "Lip": (0.25, "front lip in front of the panel rabbet"),
    "PanelThick": (0.5, "panel tongue thickness"),
    "FieldRise": (0.1875, "raised field height in front of the tongue"),
    "FieldBevel": (0.875, "raised field bevel width"),
    "FieldMargin": (0.0625, "field bevel starts this far inside the frame opening"),
    "MoveCoef": (0.011, "panel movement allowance per inch of width (pine 0.0022 x 5 % MC swing)"),
    "PanelEndGap": (0.0625, "panel clearance top and bottom (grain runs vertical: little movement)"),
    "CarvingWidth": (3.6365, "carved relief width (door try 1 heightmap)"),
    "CarvingHeight": (11.25, "carved relief height"),
}
DEFAULTS = {k: v for k, (v, _) in PARAMS.items()}
SPECIES = "pine"


def _box(x0, y0, z0, x1, y1, z1):
    return [round(v, 6) for v in (x0, y0, z0, x1 - x0, y1 - y0, z1 - z0)]


def build(p=None):
    p = {**DEFAULTS, **(p or {})}
    W, H, T, S = p["DoorWidth"], p["DoorHeight"], p["DoorThick"], p["FrameWidth"]
    TL, TT, SH, R, LIP = p["TenonLength"], p["TenonThick"], p["Shoulder"], p["Rabbet"], p["Lip"]
    if W <= 2 * S + 1 or H <= 2 * S + 1:
        raise ValueError("door smaller than its frame")
    if TL + p["MortiseExtra"] >= S:
        raise ValueError("mortise deeper than the stile is wide")
    ox_a, ox_b, oz_a, oz_b = S, W - S, S, H - S                              # frame opening
    tw, md, f = S - 2 * SH, TL + p["MortiseExtra"], p["Fit"]

    # ---- door_stile: defined as the RIGHT stile (x W-S..W); the left stile is its mirrored instance (LEFT)
    st_o = (ox_b, 0.0, 0.0)
    st_cuts = []
    for nm, zc in (("mortise_bot", S / 2), ("mortise_top", H - S / 2)):
        st_cuts.append(dict(name=nm, kind="mortise", why=f"rail mortise {TT:g} x {tw:g} x {md:g}",
                            box=_box(ox_b, T / 2 - TT / 2 - f, zc - tw / 2 - f, ox_b + md, T / 2 + TT / 2 + f, zc + tw / 2 + f)))
    st_cuts.append(dict(name="rabbet", kind="rabbet", why=f"panel rabbet {R:g} x {T - LIP:g}",
                        box=_box(ox_b, LIP, oz_a - R, ox_b + R, T, oz_b + R)))
    # ---- door_rail: defined as the BOTTOM rail (tenons included); the top rail is its mirrored instance
    ra, rb = 0.0, S
    rl_o = (ox_a - TL, 0.0, ra)
    rl_cuts = []
    for end_nm, x0, x1 in (("left", ox_a - TL, ox_a), ("right", ox_b, ox_b + TL)):
        zc, yc = (ra + rb) / 2, T / 2
        for k, b in enumerate((_box(x0, 0, ra, x1, yc - TT / 2, rb), _box(x0, yc + TT / 2, ra, x1, T, rb),
                               _box(x0, yc - TT / 2, ra, x1, yc + TT / 2, zc - tw / 2), _box(x0, yc - TT / 2, zc + tw / 2, x1, yc + TT / 2, rb))):
            rl_cuts.append(dict(name=f"shoulder_{end_nm}_{k + 1}", kind="tenon_shoulder", why="tenon shoulder (vertical leaf)", box=b))
    rl_cuts.append(dict(name="rabbet", kind="rabbet", why=f"panel rabbet {R:g} x {T - LIP:g}", box=_box(ox_a, LIP, oz_a - R, ox_b, T, oz_a)))
    # ---- door_panel: floats in the rabbets; raised field (tapered) + carving seat
    g = ((ox_b - ox_a) + 2 * R) * p["MoveCoef"] / 2 + 0.01
    px0, pz0 = ox_a - R + g, oz_a - R + p["PanelEndGap"]
    pw, ph = (ox_b - ox_a) + 2 * R - 2 * g, (oz_b - oz_a) + 2 * R - 2 * p["PanelEndGap"]
    rise, m = p["FieldRise"], p["FieldMargin"]
    pn_o = (px0, LIP - rise, pz0)                                                     # stock = tongue + field (blank thickness)
    field = dict(name="raised_field", kind="loft", why="raised field",
                 base=[ox_a + m, oz_a + m, ox_b - m, oz_b - m], y_base=LIP, rise=rise, inset=p["FieldBevel"])
    cxm, czm, cw, ch = (ox_a + ox_b) / 2, (oz_a + oz_b) / 2, p["CarvingWidth"], p["CarvingHeight"]
    top_w = (ox_b - ox_a) - 2 * m - 2 * p["FieldBevel"]
    top_h = (oz_b - oz_a) - 2 * m - 2 * p["FieldBevel"]
    if cw > top_w + 1e-9 or ch > top_h + 1e-9:
        raise ValueError(f"carving {cw} x {ch} larger than the field top {top_w:.3f} x {top_h:.3f}")
    pn_cuts = [dict(name="carving_seat", kind="relief_seat", why="carving pocket (field relief)",
                    box=_box(cxm - cw / 2, LIP - rise, czm - ch / 2, cxm + cw / 2, LIP, czm + ch / 2))]

    def local(o, cuts):
        out = []
        for c in cuts:
            b = c["box"]
            out.append({**c, "box": [round(b[0] - o[0], 6), round(b[1] - o[1], 6), round(b[2] - o[2], 6), *b[3:]]})
        return out

    fl = dict(field)
    fl["base"] = [fl["base"][0] - pn_o[0], fl["base"][1] - pn_o[2], fl["base"][2] - pn_o[0], fl["base"][3] - pn_o[2]]
    fl["y_base"] = round(LIP - pn_o[1], 6)
    defs = {
        "door_stile": dict(cutlist="Door stile", stock=[S, T, H], cuts=local(st_o, st_cuts), adds=[], grain="z", setup="flat",
                           note="defined as the RIGHT stile; the left stile is its mirrored instance"),
        "door_rail": dict(cutlist="Door rail", stock=[(ox_b + TL) - (ox_a - TL), T, S], cuts=local(rl_o, rl_cuts), adds=[], grain="x",
                          setup="flat", note="defined as the BOTTOM rail, tenons included; the top rail is its mirrored instance"),
        "door_panel": dict(cutlist="Door panel", stock=[pw, PanelT(p), ph], cuts=local(pn_o, pn_cuts), adds=[fl], grain="z", setup="flat",
                           tongue=dict(y0=round(rise, 6), y1=round(rise + p["PanelThick"], 6)),
                           relief=dict(name="carving", key="door_field", center=[cxm - pn_o[0], czm - pn_o[2]], size=[cw, ch], depth=rise,
                                       face_y=0.0, seat="carving_seat", note="carved into the raised field (Firefly + Hi3D, door try 1)")),
    }
    occ = [
        dict(name="stile_R", component="door_stile", at=list(st_o)),
        dict(name="stile_L", component="door_stile", at=[S, 0.0, 0.0], mirror="x", side="LEFT"),          # x' = S - x_local
        dict(name="rail_bot", component="door_rail", at=list(rl_o)),
        dict(name="rail_top", component="door_rail", at=[rl_o[0], 0.0, H], mirror="z"),                    # z' = H - z_local
        dict(name="panel", component="door_panel", at=list(pn_o)),
    ]
    joints = [dict(a="rail_bot", b="stile_L", kind="M&T"), dict(a="rail_bot", b="stile_R", kind="M&T"),
              dict(a="rail_top", b="stile_L", kind="M&T"), dict(a="rail_top", b="stile_R", kind="M&T"),
              dict(a="panel", b="rail_bot", kind="floats (rabbet, turn-buttons)", contact=False)]
    return dict(params=p, definitions=defs, occurrences=occ, joints=joints, size=[W, T, H])


def PanelT(p):
    return p["PanelThick"] + p["FieldRise"]


def loft_field(Part, Vec, spec):
    """The raised field as a FreeCAD solid: ruled loft from the base rectangle (plane y = y_base) toward -y by rise, inset by `inset`."""
    u0, w0, u1, w1 = spec["base"]
    y0, r, i = spec["y_base"], spec["rise"], spec["inset"]
    b = [Vec(u0, y0, w0), Vec(u1, y0, w0), Vec(u1, y0, w1), Vec(u0, y0, w1)]
    t = [Vec(u0 + i, y0 - r, w0 + i), Vec(u1 - i, y0 - r, w0 + i), Vec(u1 - i, y0 - r, w1 - i), Vec(u0 + i, y0 - r, w1 - i)]
    # six PLANAR faces (a loft gives B-spline bevels: CAM would then read the bevel from single-precision triangles)
    faces = [Part.Face(Part.makePolygon(b + b[:1])), Part.Face(Part.makePolygon(t + t[:1]))]
    for k in range(4):
        q = [b[k], b[(k + 1) % 4], t[(k + 1) % 4], t[k]]
        faces.append(Part.Face(Part.makePolygon(q + q[:1])))
    s = Part.Solid(Part.Shell(faces))
    if s.Volume < 0:
        s.reverse()
    return s


def bevel_angle(p=None):
    p = {**DEFAULTS, **(p or {})}
    return math.degrees(math.atan2(p["FieldBevel"], p["FieldRise"]))


def sketches(doc, sheet):
    """The door's layout skeleton (Fusion: top-down from a layout): 4 fully constrained sketches in the door's front plane (XZ),
    every size a formula on the parameter sheet - so flexing a parameter moves them and they stay at 0 degrees of freedom.
    The solids are built from the same parameters; tests check the skeleton and the solids agree."""
    import FreeCAD
    from ..model.sketch import Sketch
    rot = FreeCAD.Placement(FreeCAD.Vector(0, 0, 0), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90))   # sketch x -> X, sketch y -> Z
    out = {}

    def box_sketch(name, x0, z0, w, h, start):
        sk = Sketch(doc, name, sheet)
        sk.obj.Placement = rot
        r = sk.rect(start[0], start[1], start[2], start[3])
        if x0 is None:
            sk.constrain("coincident", r.corner(0), sk.origin)
        else:
            sk.dim((sk.origin, r.corner(0)), x0, kind="x")
            sk.dim((sk.origin, r.corner(0)), z0, kind="y")
        sk.dim(r.bottom, w)
        sk.dim(r.left, h)
        out[name] = (sk, r)
        return sk

    box_sketch("Door_outline", None, None, "=DoorWidth", "=DoorHeight", (0.2, 0.1, 9, 16))
    box_sketch("Frame_opening", "=FrameWidth", "=FrameWidth", "=DoorWidth - 2 * FrameWidth", "=DoorHeight - 2 * FrameWidth", (2.5, 2.5, 5, 12))
    box_sketch("Raised_field", "=FrameWidth + FieldMargin", "=FrameWidth + FieldMargin", "=DoorWidth - 2 * FrameWidth - 2 * FieldMargin",
               "=DoorHeight - 2 * FrameWidth - 2 * FieldMargin", (2.6, 2.6, 4.8, 11.8))
    box_sketch("Carving", "=DoorWidth / 2 - CarvingWidth / 2", "=DoorHeight / 2 - CarvingHeight / 2", "=CarvingWidth", "=CarvingHeight", (3.5, 3.5, 3, 10))
    return out


def relief_slots(p):
    """{slot: (width_in, height_in, depth_in)} - the carving seat in the raised field"""
    return {"door_field": (p["CarvingWidth"], p["CarvingHeight"], p["FieldRise"])}
