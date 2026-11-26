"""The frame-and-panel door (cozy.parts.frame_panel_door, all 19 parameters) as a SolidCraft command script.

Built the Fusion way: a parameter sheet, then one component per part, every size a FORMULA on the parameters, every cut a NAMED
feature grouped on the timeline under its part. Same frame as the engine: X = width, Y = depth (front face y = 0, +Y = back),
Z = up; origin = the door's front-bottom-left corner. Feature names are "<component>:<cut>" with the engine's cut names
(mortise_bot, rabbet, shoulder_left_1, carving_seat ...) so the importer finds the same tool bodies the part type makes.

Shop data rides in the design's metadata under com.ourcozyshop.cozy: role, cut-list name, grain, setup, which part is the
MIRROR of which (the left stile is the mirrored right stile, the top rail the mirrored bottom rail - checked by geometry on import),
the relief slot, the joints. SolidCraft sketches are mm inside; every value here carries its unit."""
import json

from ..parts import frame_panel_door as fpd
from . import META_KEY

UNITLESS = {"MoveCoef"}
DERIVED = [  # name, expression, comment - the engine's intermediate values, in the engine's order of operations
    ("TenonWidth", "FrameWidth - 2 * Shoulder", "tenon width = frame width less both shoulders"),
    ("MortiseDepth", "TenonLength + MortiseExtra", "mortise depth = tenon + glue room"),
    ("OpenW", "(DoorWidth - FrameWidth) - FrameWidth", "frame opening width"),
    ("OpenH", "(DoorHeight - FrameWidth) - FrameWidth", "frame opening height"),
    ("PanelGap", "(OpenW + 2 * Rabbet) * MoveCoef / 2 + 0.01 in", "panel movement gap each side (MoveCoef + 0.01)"),
    ("PanelW", "(OpenW + 2 * Rabbet) - 2 * PanelGap", "panel width"),
    ("PanelH", "(OpenH + 2 * Rabbet) - 2 * PanelEndGap", "panel height"),
]


def _box(name, corner, l, w, h, op=None, targets=None, body=None):
    p = {"corner": corner, "length": l, "width": w, "height": h}
    if op:
        p.update(operation=op, targets=targets, name=name)
    else:
        p.update(body_name=body, name=name)
    return {"command": "solid.box", "params": p}


def _rect_sketch(name, offset, x0, z0, w, h, guess):
    """a fully constrained rectangle on a plane parallel to the door front (y = offset), sketch x = X, sketch y = Z"""
    return [
        {"command": "sketch.create", "params": {"plane": "XZ", "offset": offset, "flip": "x", "name": name}},
        {"command": "sketch.rectangle.two_point", "params": {"p0": guess[:2], "p1": guess[2:]}},
        {"command": "sketch.dimension", "params": {"entities": ["origin", "p1"], "type": "horizontal", "value": x0}},
        {"command": "sketch.dimension", "params": {"entities": ["origin", "p1"], "type": "vertical", "value": z0}},
        {"command": "sketch.dimension", "params": {"entities": ["l1"], "type": "length", "value": w}},
        {"command": "sketch.dimension", "params": {"entities": ["l2"], "type": "length", "value": h}},
        {"command": "sketch.finish", "params": {}},
    ]


def commands(params=None, name="Door", export=None, relief_key="door_field", relief_file=None, carving=True):
    """carving=False: a plain raised panel - no carving pocket, no relief (10-22 L11 #111: New Door always came carved)"""
    p = {**fpd.DEFAULTS, **(params or {})}
    C = [{"command": "document.units", "params": {"units": "in"}}]
    for k, (v, note) in fpd.PARAMS.items():
        C.append({"command": "parameters.add", "params": {"name": k, "expression": repr(float(p[k])) + ("" if k in UNITLESS else " in"),
                                                           "comment": note, **({"unit": ""} if k in UNITLESS else {})}})
    for k, e, note in DERIVED:
        C.append({"command": "parameters.add", "params": {"name": k, "expression": e, "comment": note}})
    groups = {}

    def g(comp, feat):
        groups.setdefault(comp, []).append(feat)

    # ---- stiles: right = the definition, left = its mirror (x' = DoorWidth - x)
    for comp, xr in (("stile_R", "DoorWidth - FrameWidth"), ("stile_L", "0 in")):
        C.append(_box(f"{comp}:stock", [xr, "0 in", "0 in"], "FrameWidth", "DoorThick", "DoorHeight", body=comp))
        g(comp, f"{comp}:stock")
        mx = "DoorWidth - FrameWidth" if comp == "stile_R" else "FrameWidth - MortiseDepth"
        rx = "DoorWidth - FrameWidth" if comp == "stile_R" else "FrameWidth - Rabbet"
        for cut, zc in (("mortise_bot", "FrameWidth / 2"), ("mortise_top", "DoorHeight - FrameWidth / 2")):
            nm = f"{comp}:{cut}"
            C.append(_box(nm, [mx, f"DoorThick / 2 - TenonThick / 2 - Fit", f"({zc}) - TenonWidth / 2 - Fit"],
                          "MortiseDepth", "TenonThick + 2 * Fit", "TenonWidth + 2 * Fit", "cut", [comp]))
            g(comp, nm)
        nm = f"{comp}:rabbet"
        C.append(_box(nm, [rx, "Lip", "FrameWidth - Rabbet"], "Rabbet", "DoorThick - Lip", "OpenH + 2 * Rabbet", "cut", [comp]))
        g(comp, nm)
    # ---- rails: bottom = the definition (tenons included), top = its mirror (z' = DoorHeight - z)
    for comp, z0 in (("rail_bot", "0 in"), ("rail_top", "DoorHeight - FrameWidth")):
        C.append(_box(f"{comp}:stock", ["FrameWidth - TenonLength", "0 in", z0], "OpenW + 2 * TenonLength", "DoorThick", "FrameWidth", body=comp))
        g(comp, f"{comp}:stock")
        # shoulder 3 = below the tenon, 4 = above it on the BOTTOM rail; the top rail is its mirror, so there 3 is above and 4 below
        lo, hi = z0, f"({z0}) + FrameWidth / 2 + TenonWidth / 2"
        z3, z4 = (lo, hi) if comp == "rail_bot" else (hi, lo)
        for end, x0 in (("left", "FrameWidth - TenonLength"), ("right", "DoorWidth - FrameWidth")):
            tl = "TenonLength"
            boxes = [([x0, "0 in", z0], tl, "DoorThick / 2 - TenonThick / 2", "FrameWidth"),
                     ([x0, "DoorThick / 2 + TenonThick / 2", z0], tl, "DoorThick / 2 - TenonThick / 2", "FrameWidth"),
                     ([x0, "DoorThick / 2 - TenonThick / 2", z3], tl, "TenonThick", "FrameWidth / 2 - TenonWidth / 2"),
                     ([x0, "DoorThick / 2 - TenonThick / 2", z4], tl, "TenonThick", "FrameWidth / 2 - TenonWidth / 2")]
            for k, (corner, l, w, h) in enumerate(boxes):
                nm = f"{comp}:shoulder_{end}_{k + 1}"
                C.append(_box(nm, corner, l, w, h, "cut", [comp]))
                g(comp, nm)
        nm = f"{comp}:rabbet"
        rz = "FrameWidth - Rabbet" if comp == "rail_bot" else "DoorHeight - FrameWidth"
        C.append(_box(nm, ["FrameWidth", "Lip", rz], "OpenW", "DoorThick - Lip", "Rabbet", "cut", ["rail_bot" if comp == "rail_bot" else "rail_top"]))
        g(comp, nm)
    # ---- panel: the tongue (floats in the rabbets with the movement gap) + the raised field (planar bevels) + the carving seat
    C.append(_box("panel:tongue", ["FrameWidth - Rabbet + PanelGap", "Lip", "FrameWidth - Rabbet + PanelEndGap"],
                  "PanelW", "PanelThick", "PanelH", body="panel"))
    g("panel", "panel:tongue")
    mm = 25.4
    S, m, bev = p["FrameWidth"], p["FieldMargin"], p["FieldBevel"]
    W, H = p["DoorWidth"], p["DoorHeight"]
    C += _rect_sketch("panel:field_base", "Lip", "FrameWidth + FieldMargin", "FrameWidth + FieldMargin",
                      "OpenW - 2 * FieldMargin", "OpenH - 2 * FieldMargin",
                      [(S + m) * mm + 3, (S + m) * mm + 3, (W - S - m) * mm - 3, (H - S - m) * mm - 3])
    C += _rect_sketch("panel:field_top", "Lip - FieldRise", "FrameWidth + FieldMargin + FieldBevel", "FrameWidth + FieldMargin + FieldBevel",
                      "OpenW - 2 * FieldMargin - 2 * FieldBevel", "OpenH - 2 * FieldMargin - 2 * FieldBevel",
                      [(S + m + bev) * mm + 3, (S + m + bev) * mm + 3, (W - S - m - bev) * mm - 3, (H - S - m - bev) * mm - 3])
    C.append({"command": "solid.loft", "params": {"sections": [{"sketch": "panel:field_base"}, {"sketch": "panel:field_top"}],
                                                   "operation": "join", "targets": ["panel"], "name": "panel:raised_field"}})
    g("panel", "panel:field_base")
    g("panel", "panel:field_top")
    g("panel", "panel:raised_field")
    if carving:
        nm = "panel:carving_seat"
        C.append(_box(nm, ["DoorWidth / 2 - CarvingWidth / 2", "Lip - FieldRise", "DoorHeight / 2 - CarvingHeight / 2"],
                      "CarvingWidth", "FieldRise", "CarvingHeight", "cut", ["panel"]))
        g("panel", nm)
    order = ["stile_R", "stile_L", "rail_bot", "rail_top", "panel"]
    C.append({"command": "component.from_bodies", "params": {"bodies": order}})
    for comp in order:
        C.append({"command": "timeline.group", "params": {"name": comp, "features": groups[comp]}})
    meta = {
        "schema": 1, "made_by": "cozy.sc.door_script", "part_type": "frame_panel_door", "assembly": "door", "species": fpd.SPECIES,
        "order": order,
        "components": {
            "stile_R": dict(role="door_stile", cutlist="Door stile", grain="z", setup="flat",
                            note="defined as the RIGHT stile; the left stile is its mirrored instance"),
            "stile_L": dict(role="door_stile", mirror_of="stile_R", mirror="x", side="LEFT"),
            "rail_bot": dict(role="door_rail", cutlist="Door rail", grain="x", setup="flat",
                             note="defined as the BOTTOM rail, tenons included; the top rail is its mirrored instance"),
            "rail_top": dict(role="door_rail", mirror_of="rail_bot", mirror="z"),
            "panel": dict(role="door_panel", cutlist="Door panel", grain="z", setup="flat",
                          **(dict(relief=dict(name="carving", key=relief_key, seat="carving_seat", **({"file": relief_file} if relief_file else {}),
                                              note="carved into the raised field (Firefly + Hi3D, door try 1)")) if carving else {})),
        },
        "joints": [dict(a="rail_bot", b="stile_L", kind="M&T"), dict(a="rail_bot", b="stile_R", kind="M&T"),
                   dict(a="rail_top", b="stile_L", kind="M&T"), dict(a="rail_top", b="stile_R", kind="M&T"),
                   dict(a="panel", b="rail_bot", kind="floats (rabbet, turn-buttons)", contact=False)],
    }
    C.append({"command": "document.metadata.set", "params": {"values": {META_KEY: meta, "project": name,
                                                                         "description": "Bois D'Arc Design frame-and-panel door (19 parameters)"}}})
    C.append({"command": "inspect.interference", "params": {}})
    if export:
        C.append({"command": "file.export", "params": {"path": export, "format": "json"}})
    return C


def write(path, params=None, name="Door", export=None, carving=True):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"commands": commands(params, name, export, carving=carving)}, f, indent=1)
    return path
