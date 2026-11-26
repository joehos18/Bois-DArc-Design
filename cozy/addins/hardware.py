"""The HARDWARE library (plan 7i.3; the Fusion capability of JoinerCAD / fastener libraries: hardware with the holes it needs) - our own
data + code. Each item says what to cut for it in solid wood; vector_hardware() puts those cuts into a vector job as objects + ops
(drill when the hole IS a bit we own, else a pocket), so they come out with Why lines, lights, our audit and CozyCheck like any op.

Joe's standards: M10 bolts into M10 threaded wood inserts (17 OD x 20 long, drill 16 mm) on every bolted wood joint (10-3); keep
~0.4 in of wood round each insert, edge distance 1.5 D for the bolt. Sizes in inches unless the name says mm.
The library lives in shopdata/hardware.json (Joe's edits win); these are the defaults it is seeded with."""
import json
import math
import os

MM = 1 / 25.4
DEFAULTS = {
    "m10_insert": dict(kind="insert", label="M10 threaded wood insert (Joe's standard)", cuts=[dict(shape="circle", d=round(16 * MM, 4),
                       depth=round(20 * MM + 0.03, 4), what="16 mm hole 20 mm deep + 1/32 (the insert sits flush)")],
                       min_wood=0.4, edge_distance=round(1.5 * 10 * MM, 4), note="17 OD x 20 long, drill 16; M10 bore (Joe 10-3)"),
    "m10_clearance": dict(kind="bolt", label="M10 bolt clearance hole", cuts=[dict(shape="circle", d=round(11 * MM, 4), depth="through",
                          what="11 mm clearance, through")], note="carriage head 24 x 5.6"),
    "m10_counterbore": dict(kind="bolt", label="M10 bolt, head counterbored", cuts=[
        dict(shape="circle", d=round(24 * MM + 0.03, 4), depth=round(5.6 * MM + 0.02, 4), what="24 mm head + 1/32, 5.6 mm + 0.02 deep"),
        dict(shape="circle", d=round(11 * MM, 4), depth="through", what="11 mm clearance, through")]),
    "screw_8": dict(kind="screw", label="#8 wood screw (pilot in pine)", cuts=[dict(shape="circle", d=0.125, depth=0.48, what="1/8 pilot, 0.48 deep (T4 reaches 1/2)")],
                    note="pine pilot 1/8 (hardwood 9/64); the T4 reaches 1/2 - finish a deeper pilot by hand; countersink by hand"),
    "screw_8_clear": dict(kind="screw", label="#8 wood screw clearance + counterbore", cuts=[
        dict(shape="circle", d=0.375, depth=0.25, what="3/8 counterbore 1/4 deep (a plug covers it)"),
        dict(shape="circle", d=0.25, depth="through", what="1/4 clearance, through (T2)")]),
    "cup_hinge_35": dict(kind="hinge", label="35 mm concealed (cup) hinge", cuts=[
        dict(shape="circle", d=round(35 * MM, 4), depth=round(13 * MM, 4), what="35 mm cup, 13 mm deep"),
        dict(shape="circle", d=0.125, depth=0.375, dx=round(-22.5 * MM, 4), dy=round(9.5 * MM, 4), what="screw pilot"),
        dict(shape="circle", d=0.125, depth=0.375, dx=round(22.5 * MM, 4), dy=round(9.5 * MM, 4), what="screw pilot")],
        edge_distance=round(22.5 * MM, 4), note="cup centre 22.5 mm from the door edge (3-6 mm boring distance); 45 mm screw spacing"),
    "butt_hinge_2": dict(kind="hinge", label="2 in butt hinge mortise", cuts=[dict(shape="rect", w=2.0, h=0.875, depth=0.075, what="leaf mortise 2 x 7/8, 0.075 deep")],
                         note="the leaf's thickness; square the corners or buy round-corner hinges (the bit leaves R1/8)"),
    "pull_3": dict(kind="pull", label="pull, 3 in centres", cuts=[dict(shape="circle", d=0.25, depth="through", dx=-1.5, what="1/4 for an 8-32 / M4 screw (T2 drills it)"),
                                                                    dict(shape="circle", d=0.25, depth="through", dx=1.5, what="1/4 for an 8-32 / M4 screw (T2 drills it)")]),
    "pull_96mm": dict(kind="pull", label="pull, 96 mm centres", cuts=[dict(shape="circle", d=0.25, depth="through", dx=round(-48 * MM, 4), what="1/4 for an M4 / 8-32 screw"),
                                                                       dict(shape="circle", d=0.25, depth="through", dx=round(48 * MM, 4), what="1/4 for an M4 / 8-32 screw")]),
    "pull_128mm": dict(kind="pull", label="pull, 128 mm centres", cuts=[dict(shape="circle", d=0.25, depth="through", dx=round(-64 * MM, 4), what="1/4 for an M4 / 8-32 screw"),
                                                                         dict(shape="circle", d=0.25, depth="through", dx=round(64 * MM, 4), what="1/4 for an M4 / 8-32 screw")]),
    "knob": dict(kind="pull", label="knob", cuts=[dict(shape="circle", d=0.25, depth="through", what="1/4 for an 8-32 / M4 screw")]),
    "shelf_pin_5mm": dict(kind="shelf", label="5 mm shelf pin", cuts=[dict(shape="circle", d=round(5 * MM + 0.004, 4), depth=0.375, what="5 mm + 0.004, 3/8 deep")],
                          note="32 mm system rows"),
}


def library(shopdata=None):
    from ..libs.shop import SHOPDATA
    p = os.path.join(shopdata or SHOPDATA, "hardware.json")
    lib = {k: dict(v) for k, v in DEFAULTS.items()}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for k, v in json.load(f).get("items", {}).items():
                lib[k] = dict(v, source="joe")                       # Joe's entries win
    return lib


def cuts_for(item, x, y, angle_deg=0.0, T=None, lib=None):
    """the item's cuts placed at x, y (turned angle_deg) -> [{shape, cx, cy | rect pts, d, depth, what}]"""
    lib = lib or library()
    if item not in lib:
        raise KeyError(f"no hardware {item!r}; have {sorted(lib)}")
    c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    out = []
    for k in lib[item]["cuts"]:
        dx, dy = float(k.get("dx", 0.0)), float(k.get("dy", 0.0))
        px, py = x + dx * c - dy * s, y + dx * s + dy * c
        depth = k["depth"]
        if depth == "through":
            if T is None:
                raise ValueError("a through hole needs the stock thickness")
            depth = round(float(T) + 0.035, 4)
        if T is not None and depth != round(float(T) + 0.035, 4) and float(depth) >= float(T):
            raise ValueError(f"{item}: {k['what']} is {depth} deep - the board is only {T} (thicker stock, or a through bolt instead)")
        if k["shape"] == "circle":
            out.append(dict(shape="circle", cx=round(px, 5), cy=round(py, 5), d=float(k["d"]), depth=float(depth), what=k["what"]))
        else:
            w, h = float(k["w"]), float(k["h"])
            corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
            pts = [[round(px + a * c - b * s, 5), round(py + a * s + b * c, 5)] for a, b in corners]
            out.append(dict(shape="rect", pts=pts, depth=float(depth), what=k["what"]))
    return out
