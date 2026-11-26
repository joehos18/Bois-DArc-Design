"""The checklist-D OPS inside the vector CAM workspace (cozy/vector/workspace.py dispatches here, like gadgets_ops): the decision
helper's choices with their Why lines, the programs each op makes, how each is built and how each is audited. 10-20.

  3D (cozy/vector/cam3d.py)  zlevel / pocket3d / adaptive3d roughing and parallel / contour / horizontal / flat / scallop / pencil /
                             spiral / radial / morphed_spiral / steep_shallow / corner / project finishing, on the job's MANUFACTURING
                             MODEL (mfg_model: the design's part as a heightmap) or a relief heightmap; stock aware (each meets the wood
                             the 3D ops before it in the setup leave) and judged by our audit on the wood the earlier programs left
  adaptive                   2D adaptive clearing: deep levels without slotting (cam3d.adaptive_paths)
  face                       surface the blank top flat (or just the picked areas), rows both directions
  bore                       helical bores: circles bigger than the bit, helixed down level by level and spiralled out flat
  photo_vcarve               a photo as V grooves: rows whose depth (and so their width) follows the darkness
  custom                     a CUSTOM NC block (a pause to add a clamp, a dwell, a dust-boot output, a park move) as its own small
                             program - only words the Masso runs, no cutting moves, checked by the post and CozyCheck

Same rules as every op: the helper's every choice has a Why line, Joe's values win (cam.overrides), one piece at a time, own audit +
CozyCheck must both pass, never the REMOVABLE_USB_DRIVE or the Masso."""
import math
import os
import re

import numpy as np

from . import bits as B
from . import cam3d as C3
from . import geom as G

KINDS3D = C3.KINDS + ("profile3d",)
KINDS2D = ("adaptive", "face", "bore", "photo_vcarve", "custom", "slot", "indexed")
KINDS = KINDS3D + KINDS2D
NO_OBJECTS = tuple(k for k in KINDS3D if k != "project") + ("face", "photo_vcarve", "custom")        # (project needs its curves)
REST_KINDS = ("parallel", "contour", "horizontal", "scallop", "pencil", "spiral", "radial", "morphed_spiral", "steep_shallow", "ramp", "morph",
              "blend")
STOCK_AWARE = KINDS3D
_F3 = {"tool", "feed", "plunge", "depth_per_pass", "allowance"}
EDITABLE = {
    "zlevel": _F3 | {"stepover"},
    "pocket3d": _F3 | {"stepover"},
    "adaptive3d": _F3 | {"stepover", "ramp_angle"},
    "parallel": _F3 | {"stepover", "angle", "row_direction", "step"},
    "contour": _F3 | {"stepdown", "min_slope", "step"},
    "horizontal": _F3 | {"stepover", "max_slope", "step"},
    "flat": _F3 | {"stepover", "max_slope"},
    "scallop": _F3 | {"stepover", "step"},
    "pencil": _F3 | {"stepover", "bitangency", "passes", "step"},
    "spiral": _F3 | {"stepover", "center_x", "center_y", "spiral_way", "step"},
    "radial": _F3 | {"stepover", "center_x", "center_y", "step"},
    "morphed_spiral": _F3 | {"stepover", "step"},
    "steep_shallow": _F3 | {"stepover", "stepdown", "angle", "threshold", "overlap", "step"},
    "corner": _F3 | {"stepover", "angle", "rest_tool", "step"},
    "project": {"tool", "feed", "plunge", "depth_per_pass", "cut_depth"},
    "ramp": _F3 | {"stepdown", "min_slope", "step"},
    "morph": _F3 | {"stepover", "step"},
    "blend": _F3 | {"stepover", "step"},
    "profile3d": {"tool", "rough_tool", "feed", "plunge", "depth_per_pass", "allowance", "stepdown", "cut_depth"},
    "adaptive": {"tool", "feed", "plunge", "depth_per_pass", "depth", "stepover", "ramp_angle"},
    "face": {"tool", "feed", "plunge", "depth_per_pass", "depth", "stepover", "angle"},
    "bore": {"tool", "feed", "plunge", "depth_per_pass", "depth", "stepover", "ramp_angle"},
    "slot": {"tool", "feed", "plunge", "depth_per_pass", "depth", "width", "ramp_angle"},
    "indexed": {"tool", "feed", "plunge", "depth_per_pass", "width"},
    "photo_vcarve": {"tool", "feed", "plunge", "max_depth", "spacing", "angle", "gamma", "min_depth", "white_bg_skip", "cross_hatch"},
    "custom": {"tool"},
}
TEXT_FIELDS = {"row_direction": ("both", "climb", "conventional"), "spiral_way": ("outward", "inward"), "rest_only": ("no", "yes")}
for _k in REST_KINDS:                                       # Fusion's rest machining, on every 3D finish
    EDITABLE[_k] = EDITABLE[_k] | {"rest_only"}
FLOAT_LIMITS = {"stepdown": 0.25, "min_slope": 89.0, "max_slope": 15.0, "bitangency": 4.0, "passes": 12, "threshold": 89.0, "overlap": 30.0,
                "allowance": 0.25, "cut_depth": 0.5, "ramp_angle": 30.0, "gamma": 5.0, "min_depth": 0.1, "spacing": 2.0, "step": 0.5,
                "center_x": 48.0, "center_y": 48.0}
# words a custom block may use: pauses, dwell (ms), coolant / dust outputs, the Masso's outputs, comments, and G0 park moves above the safe height
CUSTOM_OK = re.compile(r"^(M0|M00|M1|M01|M7|M07|M8|M08|M9|M09|M62 P\d+|M63 P\d+|M64 P\d+|M65 P\d+|G4 P\d{1,6}(\.\d+)?|G0( [XY]-?\d+(\.\d+)?){1,2}|G0 Z-?\d+(\.\d+)?)$")


def _size(v):
    from ..units import parse
    return parse(v)


def _model(cozy, recipe, op):
    """(file, x, y, depth, absolute?) of the op's target: its own relief file, else the job's manufacturing model"""
    if op.get("file"):
        return op["file"], _size(op.get("x", 0)), _size(op.get("y", 0)), (_size(op["depth"]) if op.get("depth") is not None else None), False
    m = recipe.get("model")
    if not m:
        raise ValueError(f"{op['id']}: no 3D target - make the job's Manufacturing Model first (SETUP > Manufacturing Model: pick the part) "
                         "or give a relief heightmap (file)")
    if op.get("face") == "bottom" and m.get("file_b"):         # ladder #169 (10-23): a part laid on the blank has its own side B model
        return m["file_b"], 0.0, 0.0, None, True               # (its bottom surface seen from below; the bottom setup mirrors it)
    return m["file"], 0.0, 0.0, None, True


def model_path(cozy, recipe, f):
    return f if os.path.isabs(f) else cozy.store.p(recipe["name"], *f.split("/"))


# ------------------------------------------------------------------------------------------------ the decision helper
def helper(cozy, recipe, op, vectors, eff, why, region):
    """fills eff / why for a checklist-D op; returns (feeds, source)"""
    T = float(recipe["stock"]["t"])
    mat = recipe.get("material", "pine")
    t = op["type"]
    if t in KINDS3D:
        return _helper3d(cozy, recipe, op, vectors, eff, why, region, T, mat)
    if t == "adaptive":
        eff["tool"] = int(op.get("tool") or 2)
        why["tool"] = ("T2 1/4 upcut: adaptive clearing never slots, so the 1/4 takes deep levels at a light bite (chips lift out)"
                       if not op.get("tool") else f"asked for T{eff['tool']}")
        if op.get("depth") is None:
            raise ValueError(f"{op['id']}: adaptive clearing needs its depth (1/2, 3/4 ...)")
        through = _size(op["depth"]) >= T
        eff["depth"] = round(T + 0.035, 4) if through else _size(op["depth"])
        why["depth"] = (f"through: stock {T} + 0.035 into the spoilboard" if through else f"depth {eff['depth']} (drawn)")
        eff["stepover"] = _size(op.get("stepover") or 0.15)
        why["stepover"] = (f"the cleared area grows {eff['stepover']:.0%} of the bit per pass: the bit never cuts more than that sideways "
                           "(constant engagement) - so it can take a deep level at the same load")
        eff["ramp_angle"] = float(op.get("ramp_angle") or 3.0)
        why["ramp_angle"] = f"every start goes down a {eff['ramp_angle']:g} deg helix - no plunge into wood"
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        dpp = min(B.reach(eff["tool"]) - 0.05, 2.0 * B.bit(eff["tool"])["dia"])
        f = dict(f, depth_per_pass=round(dpp, 4))
        return f, f"{src}; levels up to 2 x the bit deep ({dpp:.3f}) - the light side bite keeps the load inside CozyCheck's limit"
    if t == "face":
        eff["tool"] = int(op.get("tool") or 1)
        why["tool"] = ("T1 1/2 compression: the widest proven flat bit (the surfacing cutters' geometry is not measured yet - measure one "
                       "in the Tool Library and choose it here)" if not op.get("tool") else f"asked for T{eff['tool']}")
        eff["depth"] = _size(op.get("depth") or 0.03125)
        why["depth"] = f"take {G_frac(eff['depth'])} off the top (the high spots and the mill marks)" if not op.get("depth") else f"asked for {eff['depth']}"
        if eff["depth"] >= T:
            raise ValueError(f"{op['id']}: facing {eff['depth']} off {T} stock leaves nothing")
        eff["stepover"] = _size(op.get("stepover") or 0.45)
        eff["angle"] = float(op.get("angle", 0.0))
        why["stepover"] = f"rows {eff['stepover']:.0%} of the bit apart at {eff['angle']:g} deg, both directions (Joe 10-11), past the blank's edges"
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        f = dict(f, depth_per_pass=min(float(f.get("depth_per_pass") or 0.125), 0.0625))
        return f, f"{src}; at most 1/16 per pass when facing"
    if t == "bore":
        eff["tool"] = int(op.get("tool") or 2)
        b = B.bit(eff["tool"])
        if b["shape"] != "flat":
            raise ValueError(f"T{eff['tool']}: a bore needs a flat end mill")
        why["tool"] = "T2 1/4 upcut: helixes down inside each hole, chips lift out" if not op.get("tool") else f"asked for T{eff['tool']}"
        circles = circles_of(vectors)
        if not circles:
            raise ValueError(f"{op['id']}: a bore needs circles (holes drawn as circles)")
        small = [c for c in circles if c[2] <= b["dia"] / 2.0 + 0.005]
        if small:
            raise ValueError(f"{op['id']}: {len(small)} circle(s) {2 * small[0][2]:.3f} across are not bigger than the {b['dia']} bit - use Drill")
        if op.get("depth") is None:
            raise ValueError(f"{op['id']}: a bore needs its depth (3/8, 1/2 ... or the stock thickness for through)")
        through = _size(op["depth"]) >= T
        eff["depth"] = round(T + 0.035, 4) if through else _size(op["depth"])
        why["depth"] = f"through: stock {T} + 0.035" if through else f"depth {eff['depth']} (drawn)"
        eff["holes"] = [[round(x, 4), round(y, 4), round(r, 4)] for x, y, r in circles]
        why["holes"] = f"{len(circles)} hole(s): " + ", ".join(sorted({f'{2 * r:.3f}' for _, _, r in circles})) + " across"
        eff["ramp_angle"] = float(op.get("ramp_angle") or 3.0)
        eff["stepover"] = _size(op.get("stepover") or 0.4)
        why["ramp_angle"] = (f"a {eff['ramp_angle']:g} deg helix down each level, then spiralled out {eff['stepover']:.0%} of the bit apart "
                             "to the wall and one lap round it (a flat floor, a round wall)")
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        return f, src
    if t == "slot":
        return _helper_slot(cozy, op, vectors, eff, why, T, mat)
    if t == "indexed":
        return _helper_indexed(cozy, recipe, op, eff, why, mat)
    if t == "photo_vcarve":
        eff["tool"] = int(op.get("tool") or 25)
        b = B.bit(eff["tool"])
        if b["shape"] != "v":
            raise ValueError(f"T{eff['tool']}: photo V-carving needs a V-bit")
        why["tool"] = f"T25 90 deg V: the groove's width follows its depth" if not op.get("tool") else f"asked for T{eff['tool']}"
        for k in ("file", "x", "y", "width"):
            if op.get(k) is None:
                raise ValueError(f"{op['id']}: a photo V-carve needs {k}")
        eff["file"], eff["x"], eff["y"], eff["width"] = op["file"], _size(op["x"]), _size(op["y"]), _size(op["width"])
        known = min(b["flute"], B.PECK_MAX.get(eff["tool"], 0.2))
        eff["max_depth"] = _size(op.get("max_depth") or min(0.08, known))
        if eff["max_depth"] > known + 1e-9:
            raise ValueError(f"max_depth {eff['max_depth']}: T{eff['tool']} is known only {known} deep")
        tan = math.tan(math.radians(b["angle"] / 2.0))
        eff["spacing"] = _size(op.get("spacing") or round(2 * eff["max_depth"] * tan * 1.1, 4))
        eff["angle"] = float(op.get("angle", 0.0))
        eff["gamma"] = float(op.get("gamma", 1.0))
        eff["min_depth"] = _size(op.get("min_depth", 0.004))
        eff["invert"] = bool(op.get("invert", False))
        eff["white_bg_skip"] = bool(op.get("white_bg_skip", False))
        eff["cross_hatch"] = bool(op.get("cross_hatch", False))
        why["photo_options"] = (f"pure-white margin {'skipped' if eff['white_bg_skip'] else 'traversed'} between grooves; "
                                f"rows {'cross-hatched (both ways)' if eff['cross_hatch'] else 'one way'}")
        why["spacing"] = (f"grooves {eff['spacing']:.4f} apart at {eff['angle']:g} deg; the darkest is {eff['max_depth']} deep = "
                          f"{2 * eff['max_depth'] * tan:.3f} wide, so neighbours never touch; both directions")
        why["gamma"] = f"darkness ^ {eff['gamma']:g} -> depth; lighter than {eff['min_depth']} deep stays wood"
        f, src = B.feeds(cozy.shop, eff["tool"], "vcarve", mat)
        return f, src
    if t == "custom":
        eff["tool"] = int(op.get("tool") or 2)
        why["tool"] = ("the bit in the spindle when this block runs (its T M6 asks for it - set it to the bit of the program before, so "
                       "the Masso does not ask for another)" if not op.get("tool") else f"asked for T{eff['tool']}")
        eff["lines"] = check_custom(op.get("lines"), safe=float(((recipe.get("cam") or {}).get("heights") or {}).get("safe") or 0.75))
        why["lines"] = f"{len(eff['lines'])} line(s), every one a word the Masso runs (pause, dwell, outputs, a park move above the safe height)"
        return dict(feed=60, plunge=20, depth_per_pass=0.125), "no cutting in a custom block"
    raise ValueError(t)


def DR_hash(obj):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def G_frac(v):
    from ..units import frac
    return frac(float(v))


def _reach_hint(cozy, deep, shape, rough, mat):
    """Sawyer's L14 #167 / ladder #128 (10-23): a refused depth names the catalog's bits of the same kind that DO reach it here (the bit's
    flute or known reach - the long Amanas reach by stick-out on the rotary only), or says to cut it from both sides"""
    ok = []
    for n in sorted(B.BITS):
        bb = B.BITS[n]
        if bb["shape"] != shape or B.reach(n) < deep - 1e-6:
            continue
        try:
            B.bit(n)
            B.feeds(cozy.shop, n, "relief_rough" if rough else "relief_finish", mat)
        except (KeyError, ValueError):
            if not rough:
                continue
            try:
                B.feeds(cozy.shop, n, "pocket", mat)
            except (KeyError, ValueError):
                continue
        ok.append(f"T{n} ({bb['label'].split(' (')[0]}, {B.reach(n):g} in reach)")
    if ok:
        return f" - try {' or '.join(ok[:2])}, or cut it from both sides (a top and a bottom setup)"
    return " - no bit of that kind in the catalog reaches it from one side: cut it from both sides (a top and a bottom setup)"


def _helper3d(cozy, recipe, op, vectors, eff, why, region, T, mat):
    t = op["type"]
    f_, x, y, dsc, absolute = _model(cozy, recipe, op)
    eff["file"], eff["x"], eff["y"], eff["depth"] = f_, x, y, dsc
    why["file"] = ("the job's Manufacturing Model (the part as a heightmap)" if absolute else f"the relief {os.path.basename(f_)} at ({x:g}, {y:g})")
    rough = t in C3.ROUGH
    flatbit = t in ("flat", "horizontal") or rough
    dft = 2 if flatbit else (8 if t == "corner" else (25 if t == "project" else 7))
    eff["tool"] = int(op.get("tool") or dft)
    b = B.bit(eff["tool"])
    why["tool"] = (f"asked for T{eff['tool']}" if op.get("tool") else {
        "zlevel": "T2 1/4 upcut flat: z-level roughing, chips lift out", "pocket3d": "T2 1/4 upcut flat: rings from each level's edge",
        "adaptive3d": "T2 1/4 upcut flat: never slots, so it takes deep levels at a light bite",
        "flat": "T2 1/4 flat: a flat bit leaves the flats flat (a ball would leave ridges)",
        "horizontal": "T2 1/4 flat: the flats finished at their own height with a flat bottom",
        "corner": "T8 1/8 tapered ball: into the corners and coves the 1/4 ball could not reach (rest machining)",
        "project": "T25 90 deg V: a crisp line carried on the curved surface"}.get(t, "T7 1/4 ball: follows the surface; the drop-cutter never lets it dig in"))
    if t == "flat" and b["shape"] != "flat":
        raise ValueError(f"T{eff['tool']}: the Flat strategy needs a flat end mill")
    if rough and b["shape"] != "flat":
        raise ValueError(f"T{eff['tool']}: roughing needs a flat end mill")
    if t == "project" and not vectors:
        raise ValueError(f"{op['id']}: Project carries curves on the surface - pick the curves")
    try:
        zf = np.load(model_path(cozy, recipe, f_), mmap_mode="r")
        deep = _size(op["depth"]) if (op.get("depth") is not None and not absolute) else float(zf.max() - zf.min()) if not absolute else float(-zf.min())
    except Exception:                                           # noqa: BLE001 - the file is checked again when it is built
        deep = 1.0
    if absolute and op.get("depth") not in (None, ""):          # ladder #169 (10-23): a DEPTH LIMIT on the model - the op cuts no deeper
        lim = _size(op["depth"])                                 # than it (its target is clipped there), so a shorter bit takes the top
        if lim <= 0:
            raise ValueError(f"{op['id']}: depth limit {lim}: give a depth below this side's top (in)")
        eff["depth_limit"] = lim
        why["depth_limit"] = (f"cuts no deeper than {lim} below this side's top (the depth limit)" if lim < deep - 1e-9
                              else f"depth limit {lim}: deeper than the model ({deep:.3f}), so it changes nothing")
        deep = min(deep, lim)
    eff["max_depth"] = round(deep, 4)
    if t != "project" and deep > B.reach(eff["tool"]) + 1e-6:
        raise ValueError(f"the model is {deep:.3f} deep - past the {B.reach(eff['tool'])} in T{eff['tool']} can reach ({b['label']})"
                         + _reach_hint(cozy, deep, b["shape"], rough, mat))
    eff["allowance"] = _size(op.get("allowance") if op.get("allowance") is not None else (0.02 if rough else 0.0))
    why["allowance"] = (f"stock to leave: {eff['allowance']} everywhere for the finish" if eff["allowance"]
                        else "no stock to leave: this pass is the finish")
    if rough:
        so_d = 0.15 if t == "adaptive3d" else 0.4
        eff["stepover"] = _size(op.get("stepover") or so_d)
        why["stepover"] = (f"the cleared area grows {eff['stepover']:.0%} of the bit per pass (constant engagement)" if t == "adaptive3d"
                           else f"{eff['stepover']:.0%} of the bit apart")
        try:
            f, src = B.feeds(cozy.shop, eff["tool"], "relief_rough", mat)
        except KeyError:
            f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        if t == "adaptive3d":
            dpp = round(min(B.reach(eff["tool"]) - 0.05, 2.0 * b["dia"], 0.5), 4)
            f = dict(f, depth_per_pass=dpp)
            src += f"; levels {dpp} deep (2 x the bit) - the light side bite keeps the load in CozyCheck's limit"
            eff["ramp_angle"] = float(op.get("ramp_angle") or 3.0)
            why["ramp_angle"] = f"each level starts down a {eff['ramp_angle']:g} deg helix - no plunge into wood"
        why["pattern"] = {"zlevel": "z-levels; each level zig-zag rows (both directions) + a loop round its edge",
                          "pocket3d": "z-levels; each level offset rings from its edge inwards, linked inside the level",
                          "adaptive3d": "z-levels; each level opened by a helix and cleared outwards, never slotting"}[t]
        return f, src
    try:
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket" if b["shape"] == "flat" else ("vcarve" if b["shape"] == "v" else "relief_finish"), mat)
    except KeyError:
        try:
            f, src = B.feeds(cozy.shop, eff["tool"], "relief_detail" if eff["tool"] == 8 else "relief_fine_detail", mat)
        except KeyError:
            f, src = B.feeds(cozy.shop, eff["tool"], "engrave", mat)
    if t in ("flat", "horizontal"):
        eff["stepover"] = _size(op.get("stepover") or 0.4)
        eff["max_slope"] = float(op.get("max_slope") or 1.0)
        why["stepover"] = f"rings {eff['stepover']:.0%} of the bit apart on every flat (within {eff['max_slope']:g} deg of level)"
        if t == "flat":
            why["pattern"] = "each flat found from the model, cleared down to its own height from the wood above in depth-per-pass layers"
    elif t == "profile3d":
        eff["allowance"] = _size(op.get("allowance") if op.get("allowance") is not None else 0.02)
        eff["stepdown"] = _size(op.get("stepdown") or 0.025)
        eff["rough_tool"] = int(op.get("rough_tool") or 2)
        reach = min(B.reach(eff["tool"]), B.reach(eff["rough_tool"]))
        floor = round(T + 0.035, 4)
        raw = op.get("cut_depth")
        if raw in (None, ""):
            eff["cut_depth"] = min(floor, math.floor(reach * 64) / 64)
            why["cut_depth"] = (f"the part cut free {eff['cut_depth']} deep along its outline (through: stock {T} + 0.035)" if eff["cut_depth"] > T
                                else f"cut {eff['cut_depth']} deep round the part - as deep as T{eff['tool']} / T{eff['rough_tool']} reach "
                                     f"(through would be {floor}: band-saw or flip for the rest)")
        else:
            asked = _size(raw)
            if asked >= T and floor <= reach + 1e-9:
                eff["cut_depth"] = floor
                why["cut_depth"] = f"through: stock {T} + 0.035 into the spoilboard so the part comes free (the floor CozyCheck allows)"
            else:
                eff["cut_depth"] = asked
                why["cut_depth"] = f"asked for {eff['cut_depth']}"
        why["rough_tool"] = f"T{eff['rough_tool']} clears the ring round the part in 1/8 levels, leaving {eff['allowance']} on its sides"
        try:
            fr, srcr = B.feeds(cozy.shop, eff["rough_tool"], "relief_rough", mat)
        except KeyError:
            fr, srcr = B.feeds(cozy.shop, eff["rough_tool"], "pocket", mat)
        eff["rough_feed"], eff["rough_plunge"] = float(fr["feed"]), float(fr["plunge"])
        why["rough_feeds"] = f"the ring runs at T{eff['rough_tool']}'s own numbers ({eff['rough_feed']:g} / {eff['rough_plunge']:g} in/min)"
        why["stepdown"] = f"then T{eff['tool']} finishes the part's sides in waterlines {eff['stepdown']} apart, down to the cut depth"
        if eff["cut_depth"] > B.reach(eff["tool"]) + 1e-6 or eff["cut_depth"] > B.reach(eff["rough_tool"]) + 1e-6:
            raise ValueError(f"cut depth {eff['cut_depth']}: past what T{eff['tool']} / T{eff['rough_tool']} can reach")
        why["allowance"] = f"the rough leaves {eff['allowance']} on the sides; the finish takes it to the model"
    elif t in ("contour", "ramp"):
        eff["stepdown"] = _size(op.get("stepdown") or 0.025)
        eff["min_slope"] = float(op.get("min_slope") or 30.0)
        why["stepdown"] = (f"waterlines {eff['stepdown']} apart in Z, only where the surface is steeper than {eff['min_slope']:g} deg "
                           "(on flatter ground the lines would lie far apart - use Steep and Shallow or Parallel there); climb"
                           + ("; each lap ramps down one level (no step mark where a level starts)" if t == "ramp" else ""))
    elif t == "project":
        eff["cut_depth"] = _size(op.get("cut_depth") or (0.04 if b["shape"] == "v" else 0.02))
        why["cut_depth"] = f"{eff['cut_depth']} below the surface, the curve carried on it point for point"
    else:
        eff["stepover"] = _size(op.get("stepover") or f.get("stepover") or (0.012 if eff["tool"] in (8, 9) else 0.03))
        why["stepover"] = f"{eff['stepover']} apart ({src})" + (", measured ON the surface (the same scallop on slopes)" if t == "scallop" else "")
    if t in ("parallel", "steep_shallow", "corner"):
        eff["angle"] = float(op.get("angle", 45.0))
        why["angle"] = f"rows at {eff['angle']:g} deg (across the grain shows fewer lines)"
    if t == "parallel":
        eff["row_direction"] = op.get("row_direction", "both")
        why["row_direction"] = {"both": "both directions, zig-zag (Joe 10-11)", "climb": "every row the same way, climb", "conventional":
                                "every row the same way, conventional"}[eff["row_direction"]]
    if t == "steep_shallow":
        eff["stepdown"] = _size(op.get("stepdown") or 0.025)
        eff["threshold"] = float(op.get("threshold") or 40.0)
        eff["overlap"] = float(op.get("overlap") or 5.0)
        why["threshold"] = (f"steeper than {eff['threshold']:g} deg: waterlines {eff['stepdown']} apart; flatter: rows; "
                            f"{eff['overlap']:g} deg shared so no seam is left")
    if t == "pencil":
        eff["bitangency"] = float(op.get("bitangency") or 1.5)
        eff["passes"] = int(op.get("passes") or 1)
        why["bitangency"] = (f"the valleys where a ball {eff['bitangency']:g} x this one would leave wood - its centre line"
                             + (f" + {eff['passes'] - 1} offsets each side {eff['stepover']} apart" if eff["passes"] > 1 else ""))
    if t in ("spiral", "radial"):
        if op.get("center_x") is not None and op.get("center_y") is not None:
            eff["center_x"], eff["center_y"] = _size(op["center_x"]), _size(op["center_y"])
            why["center_x"] = f"centred at ({eff['center_x']:g}, {eff['center_y']:g}) on the blank"
        else:
            why["center_x"] = "centred on the boundary's middle"
    if t == "spiral":
        eff["spiral_way"] = op.get("spiral_way", "outward")
        why["spiral_way"] = f"an Archimedean spiral {eff['stepover']} pitch, {eff['spiral_way']}"
    if t == "corner":
        eff["rest_tool"] = int(op["rest_tool"]) if op.get("rest_tool") else 7
        why["rest_tool"] = (f"cuts only where T{eff['rest_tool']} (and every 3D op before it in this setup) left more than "
                            f"{C3.REST} - corners, coves, fine detail")
    if t in ("morph", "blend"):
        ncurves = sum(1 for v in vectors if not v.get("closed"))
        why["curves"] = ("between the two open curves picked" if ncurves >= 2 else
                         "between the boundary's front and back edges (pick two open curves to guide it)") + \
                        (" - passes morph from one to the other" if t == "morph" else " - passes run across from one to the other")
    if t in REST_KINDS:
        eff["rest_only"] = op.get("rest_only", "no")
        why["rest_only"] = ("rest machining: only where it improves what the 3D ops before it left by more than 0.004" if eff["rest_only"] == "yes"
                            else "the whole surface (rest only: no)")
    if t not in ("flat", "project", "profile3d"):
        eff["step"] = _size(op.get("step") or round(0.4 * b["dia"], 4))
        why["step"] = (f"where the wood left above the finish is deeper than {eff['step']} (a cove the rough could not enter), the pass "
                       "steps down in layers that deep first")
    return f, src


def check_custom(text, safe=None):
    if not text or not str(text).strip():
        raise ValueError("a custom NC block needs its lines (e.g. M0 (add the clamp), G4 P2000, M8 / M9, G0 X2 Y40)")
    from .program import SAFE as _SAFE
    SAFE = float(safe or _SAFE)
    out = []
    for raw in str(text).replace(";", "\n").splitlines():
        line = raw.strip()
        if not line:
            continue
        cm = re.findall(r"\(([^()]*)\)", line)
        code = re.sub(r"\([^()]*\)", "", line).strip().upper()
        code = re.sub(r"\s+", " ", code)
        if "(" in code or ")" in code:
            raise ValueError(f"{raw!r}: unbalanced or nested comment")
        if code and not CUSTOM_OK.match(code):
            raise ValueError(f"{raw!r}: not allowed in a custom block (pauses M0 / M1, dwell G4 P<ms>, M7 / M8 / M9, M62-M65 P<n>, "
                             "G0 X Y park moves, G0 Z at or above the safe height, comments)")
        m = re.match(r"G0 Z(-?\d+(?:\.\d+)?)$", code)
        if m and float(m.group(1)) < SAFE - 1e-9:
            raise ValueError(f"{raw!r}: a custom block stays at or above the safe height Z{SAFE}")
        m = re.match(r"G4 P(\d+(?:\.\d+)?)$", code)
        if m and float(m.group(1)) < 100:
            raise ValueError(f"{raw!r}: G4 P is MILLISECONDS on the Masso (G4 P2000 = 2 s)")
        for xy in re.findall(r"([XY])(-?\d+(?:\.\d+)?)", code):
            if not -1.0 <= float(xy[1]) <= 48.0:
                raise ValueError(f"{raw!r}: {xy[0]}{xy[1]} is off the bed (0 .. 48)")
        if any(ord(ch) > 126 for ch in line):
            raise ValueError(f"{raw!r}: plain ASCII only (the Masso skips other lines silently)")
        out.append((code + (" " if code and cm else "") + " ".join(f"({c.strip()})" for c in cm)).strip())
    if not out:
        raise ValueError("a custom NC block needs at least one line")
    if not any(re.match(r"G0 [XY]", ln) for ln in out) and len(out) > 200:
        raise ValueError("a custom block is a few lines, not a program")
    return out


def circles_of(vectors, tol=0.004):
    """closed vectors that are circles: (x, y, r)"""
    out = []
    for v in vectors:
        if not v.get("closed") or len(v["pts"]) < 8:
            continue
        P = np.asarray(v["pts"], float)
        c = P.mean(axis=0)
        d = np.hypot(*(P - c).T)
        r = float(d.mean())
        if r > 0 and float(np.abs(d - r).max()) <= max(tol, 0.01 * r):
            out.append((float(c[0]), float(c[1]), r))
    return out


# ------------------------------------------------------------------------------------------------ programs
def programs(op, eff, base, lbl, progs_before):
    """one program per op; a 3D op remembers the 3D programs before it in its setup (the wood they leave = its `top`)"""
    p = dict(base, id=f"{op['id']}/main", label=lbl, tool=eff["tool"], part="main")
    if op["type"] in KINDS3D:
        same = lambda q: all(q["eff"].get(k) == eff.get(k) for k in ("file", "x", "y", "depth"))      # the same target only
        p["earlier"] = [dict(kind=q["kind"], part=q.get("part"), tool=q["tool"], vectors=q.get("vectors"), dressed=bool(q.get("dress")),
                             eff={k: q["eff"].get(k) for k in ("file", "x", "y", "depth", "allowance", "stepover", "angle", "cross",
                                                               "depth_per_pass", "row_direction", "rough_tool", "needs_rough")})
                        for q in progs_before if q.get("face") == base.get("face") and (q["kind"] in KINDS3D or q["kind"] == "relief") and same(q)]
        # the wood they leave is this program's input: a change upstream makes it stale (yellow)
        p["prov"] = dict(p["prov"], earlier=DR_hash([(q["id"], q["eff"], q["geo"], q["prov"], q.get("dress")) for q in progs_before
                                                      if q.get("face") == base.get("face")]))
    if op["type"] == "custom":
        p["write"] = dict(raw=True)
    if op["type"] == "profile3d":
        r = dict(p, id=f"{op['id']}/rough", label=f"{lbl} Rough", tool=eff["rough_tool"], part="rough")
        return [r, p]
    return [p]


# ------------------------------------------------------------------------------------------------ build
def _target(p, setup):
    """the op's target Z in G54 (padded, clipped to the boundary) + its frame and boundary"""
    from shapely import contains_xy
    from . import relief_cam as RC
    eff = p["eff"]
    path = eff["file"] if os.path.isabs(eff["file"]) else os.path.join(setup.get("doc_dir", ""), eff["file"])
    sx, sy = setup["stock"][0], setup["stock"][1]
    Z, rx0, ry0, rres = RC.load(path, sx + eff["x"], sy + eff["y"], eff.get("depth"))
    if eff.get("depth_limit"):                                 # ladder #169: the depth limit clips the target (never below the model)
        Z = np.maximum(Z, -float(eff["depth_limit"]))
    if p.get("face") == "bottom":
        xc = (setup["stock"][0] + setup["stock"][2]) / 2.0
        Z = Z[:, ::-1].copy()
        rx0 = 2 * xc - (rx0 + (Z.shape[1] - 1) * rres)
    ny0, nx0 = Z.shape
    grid = G.Polygon([(rx0, ry0), (rx0 + (nx0 - 1) * rres, ry0), (rx0 + (nx0 - 1) * rres, ry0 + (ny0 - 1) * rres), (rx0, ry0 + (ny0 - 1) * rres)])
    tools = [p["tool"]] + [q["tool"] for q in p.get("earlier", [])] + ([eff["rest_tool"]] if eff.get("rest_tool") else [])
    pad = int(math.ceil((max(B.profile_fn(t)[1] for t in tools) + 0.05) / rres))
    Z = np.pad(Z, pad, constant_values=0.0)
    rx0, ry0 = rx0 - pad * rres, ry0 - pad * rres
    region = G.regions(p["vectors"]) if p.get("vectors") else G.Polygon()
    bnd = region.intersection(grid) if (not region.is_empty and p["kind"] != "project") else grid
    if setup.get("part_zone"):                                  # Sawyer's L14 #168 (10-23): a carved part's ops cut only round the part -
        from . import holddown_safety as HS                     # the frame its screws sit in stays (mirrored like the model on a bottom face)
        bnd = bnd.intersection(HS.zone_polygon(setup["part_zone"], (setup["stock"][0] + setup["stock"][2]) / 2.0
                                               if p.get("face") == "bottom" else None))
    X, Y = C3.grid_xy(Z, rx0, ry0, rres)
    Z = np.where(contains_xy(bnd, X, Y), Z, 0.0)
    return Z, rx0, ry0, rres, bnd


def wood_left(Z, x0, y0, res, bnd, earlier, full=None, nc=None):
    """the wood the earlier 3D programs leave (conservative: a pass that finishes only part of the surface - contour, pencil, flats,
    corner, project - is taken to leave the wood as it was; z-level roughing leaves its stairs).
    full: the target without THIS op's depth limit - each earlier op is estimated on its own target (the model to its own limit),
    not on this op's clipped one. Ladder #208 (10-24): the finish's step-down layers enter `step` below this estimate with a
    straight plunge, so it must not be lower than the wood really is - a 3D Adaptive / Pocket rough stops at C3.rough's own levels
    (evenly spaced from its wood top to its deepest tip, 0.235 apart on the 1.174 deep arm heel, not multiples of its 0.25 step), and
    its level masks are opened and traced on the grid, so its edge lands up to a cell short of the drop-cutter estimate - on a wall's
    top edge one cell is a whole level of wood (arm_heel_R: estimated -0.19, really -0.08: a 0.208 plunge for T7's 0.2). Measured on
    arm_heel_R's real rough: the old estimate sat up to 0.765 below the wood; with its own levels and the one-cell edge, never below."""
    from scipy import ndimage
    from . import relief_cam as RC
    from shapely import contains_xy
    base = Z if full is None else full
    top = np.zeros_like(Z)
    X, Y = C3.grid_xy(Z, x0, y0, res)
    margin = np.ones((3, 3), bool)                              # one cell round (diagonals too): the traced rough's edge
    for q in earlier:
        e, k, t = q["eff"], q["kind"], q["tool"]
        try:
            B.bit(t)
        except ValueError:
            continue
        if q.get("dressed"):                                   # trimmed / offset / passes left out: taken as leaving the wood
            continue
        own = G.regions(q["vectors"]) if q.get("vectors") else None
        qb = bnd.intersection(own) if (own is not None and not own.is_empty) else bnd
        inside_q = contains_xy(qb, X, Y)
        Zq = np.maximum(base, -float(e["depth_limit"])) if e.get("depth_limit") else base       # its own target, to its own limit
        if k in C3.ROUGH or (k == "relief" and q.get("part") == "rough"):
            allow = float(e.get("allowance") or 0.0)
            step = float(e.get("depth_per_pass") or 0.125)
            tip = RC.drop(Zq + allow, res, t)
            clip = C3._inside(C3._clip(qb, t, res), Zq, x0, y0, res)
            traced = k in ("pocket3d", "adaptive3d") or (k == "zlevel" and np.any(top < -1e-6))   # C3.rough (as _build3d calls it)
            if traced and clip.any():
                step = min(step, B.reach(t))
                wtip = RC.drop(top, res, t, inflate=0.0)
                zt, zmin = float(wtip[clip].max()), float(tip[clip].min())
                lv = np.sort(np.array(C3._levels(zt, zmin, step) if zmin < zt - 1e-4 else [0.0]))
                i = np.searchsorted(lv, tip - 1e-6, side="left")              # the lowest level it reaches here (the first at or over the tip)
                stop = np.where(i < len(lv), lv[np.minimum(i, len(lv) - 1)], 0.0)
                hc = np.maximum(tip, stop)
                # each centre taken to stop at the highest stop within one cell (the traced level edge on the model); the zone's own
                # clip is not grown - outside it there is no centre, not a centre at the top
                hc = np.where(clip, ndimage.maximum_filter(np.where(clip, hc, -1e3), footprint=margin, mode="nearest"), 0.0)
                leave = np.minimum(C3.reach_of(hc, res, B.profile_fn(t)), 0.0)
            else:
                hc = np.where(clip, np.maximum(tip, -step * np.floor(-tip / step + 1e-9)), 0.0)     # the levels it stops at (its stairs)
                leave = np.minimum(C3.reach_of(hc, res, B.profile_fn(t)), 0.0)
        elif k in ("parallel", "scallop", "spiral", "radial", "morphed_spiral", "steep_shallow") or (k == "relief" and q.get("part") == "main"):
            so = float(e.get("stepover") or 0.03)
            leave = RC.after(Zq, x0, y0, res, qb, t) + RC.scallop(Zq, res, t, so, float(e.get("angle") or 45.0), bool(e.get("cross")))
        else:
            continue
        top = np.minimum(top, np.where(inside_q, leave, 0.0))     # only inside ITS boundary
    if nc:
        top = np.maximum(top, wood_of_nc(Z, x0, y0, res, nc))
    return np.maximum(top, Z)


def wood_of_nc(Z, x0, y0, res, files):
    """the wood the setup's earlier WRITTEN programs really leave on this op's grid: each .nc cut into the stock top with its own bit,
    the way our audit prestamps them (sim.prestamp) - then each cell raised to the highest within one cell (the audit's field is not
    on this grid; on a wall's top edge one cell is a whole level of wood).
    Ladder 10-24 (chair-engine, side_rail_R Side A Finish T29: a 0.422 plunge): the estimate above models the rough's levels, but the
    rough's posted passes ride higher than its levels wherever cam3d_safety.clear_surface lifts a move off the model (beside a sprue),
    and the wood there stays - wood_left sat below it and the finish's step-down entry plunged into it. Taking the higher of the
    estimate and this, wood_left is never below what the written rough leaves, whatever its entries or lifts."""
    from scipy import ndimage
    from .sim import Field, prestamp
    ny, nx = Z.shape
    fld = Field((x0, y0, x0 + res, y0 + res), res)
    fld.S = np.zeros((ny, nx), np.float32)
    fld.ny, fld.nx = ny, nx
    fld.xs, fld.ys = x0 + np.arange(nx) * res, y0 + np.arange(ny) * res
    for f in files:
        prestamp(fld, f)
    return ndimage.maximum_filter(fld.S.astype(float), size=3, mode="nearest")


def attach_part_exact(cozy, doc, s, p, spec):
    """a 3D finish on a part laid on its blank is judged against the part's own mesh (sim.exact_part_dz), not only its heightmap"""
    if spec.get("kind") != "relief" or p["kind"] in C3.ROUGH or s.get("rotary") or s.get("tilted"):
        return
    rec = cozy.store.recipe(doc)
    m = rec.get("model") or {}
    lay = m.get("lay") or {}
    if not lay.get("part"):
        return
    face = "bottom" if p.get("face") == "bottom" else "top"
    if os.path.basename(str(p["eff"].get("file", ""))) != os.path.basename(str(m.get("file_b" if face == "bottom" else "file", ""))):
        return                                                 # its own relief file, not the laid part
    key = "side_depth_b" if face == "bottom" else "side_depth_a"
    if lay.get(key) is None:
        return
    spec["part_exact"] = dict(tris=cozy.store.p(doc, *lay["part"].split("/")), w=float(rec["stock"]["w"]), t=float(rec["stock"]["t"]),
                              x0=float(s["stock"][0]), y0=float(s["stock"][1]), face=face, floor=-float(lay[key]),
                              allow=float(p["eff"].get("allowance") or 0.0), sprues=list(lay.get("sprues") or []))


def build(p, setup, region, vecs):
    """segments + the audit spec for one checklist-D program"""
    eff, k = p["eff"], p["kind"]
    spec = dict(kind=k, stock=setup["stock"], tool=p["tool"])
    if k in KINDS3D:
        return _build3d(p, setup)
    if k == "adaptive":
        segs = []
        from . import toolpaths as TP
        zs = TP.levels(eff["depth"], eff["depth_per_pass"])
        zprev = 0.0
        for z in zs:
            for poly in G.polys(region):
                for path in C3.adaptive_paths(poly, B.bit(eff["tool"])["dia"], eff["stepover"], ramp_deg=eff["ramp_angle"], depth=(zprev - z) + 0.02):
                    if isinstance(path, dict):
                        H = np.asarray(path["pts"], float)
                        P = np.c_[H[:, :2], z + H[:, 2]]
                    else:
                        P = np.c_[path, np.full(len(path), z)]
                    # every start is in air down to the level above (a helix top, or a lead-in inside the area already cleared)
                    segs.append(dict(pts=P, feed=eff["feed"], plunge=eff["plunge"], zair=[round(zprev + 0.02, 4)] * len(P)))
            zprev = z
        spec.update(kind="pocket", region=region, depth=eff["depth"], uncut_limit_pct=1.0)
        return segs, spec
    if k == "face":
        from . import toolpaths as TP
        x0, y0, x1, y1, T = setup["stock"]
        r = B.bit(eff["tool"])["dia"] / 2.0
        area = region if (vecs and not region.is_empty) else G.Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        keep = [G.Point(kk["x"], kk["y"]).buffer(kk["r"] + r + 0.05) if kk["type"] == "circle" else
                G.Polygon([(kk["rect"][0], kk["rect"][1]), (kk["rect"][2], kk["rect"][1]), (kk["rect"][2], kk["rect"][3]), (kk["rect"][0], kk["rect"][3])]).buffer(r + 0.05)
                for kk in setup.get("keepouts", []) if float(kk.get("floor", 0.0)) > -eff["depth"] - 1e-6]
        cut = area.difference(G.unary_union(keep)) if keep else area
        blank = not (vecs and not region.is_empty)
        if blank:
            # Hang past the blank edges only. Offsetting the whole cut grows the screw holes too, and on the
            # 1/2 in facing bit that step is the whole 0.05 pad, so the edge lands on the screw.
            outer = G.offset(area, r * 0.2)
            centre = outer.difference(G.unary_union(keep)) if keep else outer
            judged = G.offset(area, r * 1.2)
            if keep:
                judged = judged.difference(G.unary_union(keep).buffer(-r))
        else:
            centre = G.offset(cut, -r)
            judged = cut
        so = eff["stepover"] * 2 * r
        segs = []
        for poly in G.polys(centre):
            rows = TP._raster(poly, so, eff["angle"], True)
            for z in TP.levels(eff["depth"], eff["depth_per_pass"]):
                for q in rows:
                    segs.append(dict(pts=np.c_[q, np.full(len(q), z)], feed=eff["feed"], plunge=eff["plunge"]))
        spec.update(kind="pocket", region=judged, depth=eff["depth"], uncut_limit_pct=1.0)
        return segs, spec
    if k == "bore":
        segs, disc = bore(eff["holes"], eff["tool"], eff["depth"], eff["depth_per_pass"], eff["stepover"], eff["ramp_angle"], eff["feed"], eff["plunge"])
        spec.update(kind="pocket", region=disc, depth=eff["depth"], uncut_limit_pct=1.0)
        return segs, spec
    if k == "indexed":
        from . import cam_rotary_more as RM
        ro = setup.get("rotary") or {}
        segs, target = RM.indexed(eff["holes"], eff["slots"], eff["tool"], ro["dia"] / 2.0, ro["length"], eff["depth_per_pass"], eff["feed"],
                                  eff["plunge"], eff.get("width"))
        spec.update(kind="relief", target=_with_earlier(target, p, setup))     # the audit's sim holds the earlier programs' cuts too
        return segs, spec
    if k == "slot":
        from . import cam2d_more as C2
        segs, outline = C2.slot(G.lines(vecs), eff["width"], eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"],
                                eff["ramp_angle"])
        spec.update(kind="band", zone=outline.buffer(0.003), depth=eff["depth"])
        return segs, spec
    if k == "photo_vcarve":
        path = eff["file"] if os.path.isabs(eff["file"]) else os.path.join(setup.get("doc_dir", ""), eff["file"])
        sx, sy = setup["stock"][0], setup["stock"][1]
        segs, info = photo_vcarve(path, sx + eff["x"], sy + eff["y"], eff["width"], eff["tool"], eff["max_depth"], eff["spacing"], eff["angle"],
                                  eff["gamma"], eff["min_depth"], eff.get("invert", False), eff["feed"], eff["plunge"],
                                  eff.get("white_bg_skip", False), eff.get("cross_hatch", False))
        zone = G.Polygon([(sx + eff["x"], sy + eff["y"]), (sx + eff["x"] + info["width"], sy + eff["y"]),
                          (sx + eff["x"] + info["width"], sy + eff["y"] + info["height"]), (sx + eff["x"], sy + eff["y"] + info["height"])])
        half = B.v_width_at_depth(eff["tool"], eff["max_depth"]) / 2.0
        spec.update(kind="band", zone=zone.buffer(half + 0.15), depth=info["deepest"] + 1e-4, info=info)
        return segs, spec
    if k == "custom":
        from .program import SAFE
        x0, y0 = setup["stock"][0], setup["stock"][1]
        spec.update(kind="drill", depth=0.0)
        return [dict(pts=np.array([[x0, y0, float((setup.get("heights") or {}).get("safe", SAFE))]]), feed=60, plunge=20)], spec
    raise ValueError(k)


def _build3d(p, setup):
    from . import relief_cam as RC
    eff, k = p["eff"], p["kind"]
    Z, x0, y0, res, bnd = _target(p, setup)
    Zg = _target(dict(p, eff={q: v for q, v in eff.items() if q != "depth_limit"}), setup)[0] if eff.get("depth_limit") else None
    top = wood_left(Z, x0, y0, res, bnd, p.get("earlier", []), full=Zg, nc=p.get("earlier_nc"))
    if k == "corner" and not any(q["kind"] in KINDS3D or q["kind"] == "relief" for q in p.get("earlier", [])):
        top = np.maximum(RC.after(Z, x0, y0, res, bnd, eff["rest_tool"]) + RC.scallop(Z, res, eff["rest_tool"], 0.03, eff["angle"]), Z)
    allow = float(eff.get("allowance") or 0.0)
    Za = Z + allow
    tool, fd, pl = eff["tool"], eff["feed"], eff["plunge"]
    step = eff.get("step")
    spec = dict(kind="relief", stock=setup["stock"], tool=p["tool"], target=(Za, x0, y0, res), region=bnd)
    if Zg is not None:                                         # ladder #169: passes on the clipped target, but judged against the PART -
        spec["target"] = (Zg + allow, x0, y0, res)             # below the limit the earlier ops' deeper cuts are no gouge
        spec["reach_target"] = (Za, x0, y0, res)               # ... and its uncut is what it can reach ABOVE the limit (#196)
    info = None
    if k in C3.ROUGH:
        segs = C3.rough(Z, x0, y0, res, bnd, tool, min(eff["depth_per_pass"], B.reach(tool)), allow, fd, pl, eff["stepover"],
                        pattern=k, top=top if np.any(top < -1e-6) or k != "zlevel" else None, ramp_angle=eff.get('ramp_angle', 3.0))
        spec.update(target=(Z, x0, y0, res), allowance=allow * 0.5)
        return segs, spec
    if k == "parallel":
        segs, info = C3.parallel(Za, x0, y0, res, bnd, tool, eff["angle"], eff["stepover"], fd, pl, top=top, step=step,
                                 direction=eff.get("row_direction", "both"))
    elif k == "contour":
        segs, info = C3.contour(Za, x0, y0, res, bnd, tool, eff["stepdown"], fd, pl, top=top, min_slope=eff["min_slope"], step=step)
    elif k in ("horizontal", "flat"):
        segs, info = C3.horizontal(Za, x0, y0, res, bnd, tool, eff["stepover"], fd, pl, top=top,
                                   step=eff["depth_per_pass"] if k == "flat" else step, max_slope=eff["max_slope"], clear=k == "flat")
    elif k == "scallop":
        segs, info = C3.scallop(Za, x0, y0, res, bnd, tool, eff["stepover"], fd, pl, top=top, step=step)
    elif k == "pencil":
        segs, info = C3.pencil(Za, x0, y0, res, bnd, tool, eff["stepover"], fd, pl, top=top, step=step, bitangency=eff["bitangency"],
                               passes=eff["passes"])
        if info["zone"] is not None and not info["zone"].is_empty:
            info["zone"] = info["zone"].buffer(B.bit(tool)["dia"] / 2.0)
    elif k == "spiral":
        segs, info = C3.spiral(Za, x0, y0, res, bnd, tool, eff["stepover"], fd, pl, top=top, step=step, cx=_c(setup, eff, "center_x"),
                               cy=_c(setup, eff, "center_y"), outward=eff.get("spiral_way", "outward") == "outward")
    elif k == "radial":
        segs, info = C3.radial(Za, x0, y0, res, bnd, tool, eff["stepover"], fd, pl, top=top, step=step, cx=_c(setup, eff, "center_x"),
                               cy=_c(setup, eff, "center_y"))
    elif k == "morphed_spiral":
        segs, info = C3.morphed_spiral(Za, x0, y0, res, bnd, tool, eff["stepover"], fd, pl, top=top, step=step)
    elif k == "steep_shallow":
        segs, info = C3.steep_shallow(Za, x0, y0, res, bnd, tool, eff["stepover"], eff["stepdown"], eff["angle"], fd, pl, top=top, step=step,
                                      threshold=eff["threshold"], overlap=eff["overlap"])
    elif k == "corner":
        segs, info = C3.corner(Za, x0, y0, res, bnd, tool, eff["angle"], eff["stepover"], fd, pl, top, step=step)
    elif k == "ramp":
        segs, info = C3.ramp(Za, x0, y0, res, bnd, tool, eff["stepdown"], fd, pl, top=top, min_slope=eff["min_slope"], step=step)
    elif k in ("morph", "blend"):
        curves = [np.asarray(v["pts"], float) for v in (p.get("vectors") or []) if not v.get("closed")]
        segs, info = (C3.morph if k == "morph" else C3.blend)(Za, x0, y0, res, bnd, tool, eff["stepover"], fd, pl, top=top, step=step,
                                                             curves=curves)
    elif k == "profile3d":
        return _build_profile3d(p, setup, Z, x0, y0, res, bnd, top)
    elif k == "project":
        lines_ = [np.asarray(v["pts"], float) for v in p["vectors"]]
        lines_ = [np.vstack([L, L[:1]]) if v.get("closed") else L for L, v in zip(lines_, p["vectors"])]
        segs, _ = C3.project(Z, x0, y0, res, lines_, tool, eff["cut_depth"], min(eff["depth_per_pass"], eff["cut_depth"]), fd, pl,
                             top=top)
        from shapely.ops import unary_union
        b = B.bit(tool)
        if b["shape"] == "v":
            # A finished groove is only cut_depth wide. Through a blank the cone is as wide as the wood
            # still above the tip, and it stops at the flute. Judging that cone as a 0.04 groove failed
            # a bowl-floor line at 0.52. On wood already at the surface the zone stays the groove.
            tan = math.tan(math.radians(b["angle"] / 2.0))
            rbit = b["dia"] / 2.0
            tipg = RC.drop(Z, res, tool)
            under = RC.drop(top, res, tool, inflate=0.0)
            pads = []
            for L in lines_:
                if len(L) < 2:
                    continue
                back = C3.dense(np.asarray(L, float)[:, :2], max(res, 1e-3))
                zt = RC._safe_sample(tipg, x0, y0, res, back[:, 0], back[:, 1])
                wt = RC._safe_sample(under, x0, y0, res, back[:, 0], back[:, 1])
                rad = np.minimum(rbit, np.maximum(0.0, wt - (zt - eff["cut_depth"])) * tan) + 0.01
                for a, c, ra, rc in zip(back[:-1], back[1:], rad[:-1], rad[1:]):
                    pads.append(G.LineString([tuple(a), tuple(c)]).buffer(float(max(ra, rc))))
            zone = unary_union(pads) if pads else unary_union([G.LineString(L[:, :2]) for L in lines_ if len(L) >= 2])
        else:
            zone = unary_union([G.LineString(L[:, :2]) for L in lines_ if len(L) >= 2]).buffer(b["dia"] / 2.0 + 0.01)
        lowest = min(float(np.asarray(s["pts"])[:, 2].min()) for s in segs) if segs else 0.0
        spec = dict(kind="band", stock=setup["stock"], tool=p["tool"], zone=zone, depth=-lowest + 1e-4,
                    project=dict(target=(Z, x0, y0, res), cut_depth=eff["cut_depth"]))
        return segs, spec
    else:
        raise ValueError(k)
    if not segs and k in ("contour", "ramp"):
        raise ValueError(f"{p['id']}: nothing inside the boundary is steeper than {eff['min_slope']:g} deg - lower its Min slope, or use "
                         "3D Parallel / 3D Steep and Shallow there")
    zone = info.get("zone") if info else None
    if eff.get("rest_only") == "yes":                          # rest machining on any strategy: only where the earlier ops left wood
        segs, R = C3.rest_filter(segs, Za, x0, y0, res, bnd, tool, top, eff.get("stepover") or 0.03, eff.get("angle") or 45.0)
        if not segs or R.is_empty:
            raise ValueError(f"{p['id']}: rest only - the 3D ops before it leave nothing this bit can improve")
        Rb = R.buffer(B.bit(tool)["dia"] / 2.0)
        zone = (zone.intersection(Rb) if (zone is not None and not zone.is_empty) else Rb)
    spec.update(finish=True, uncut_limit_pct=3.0, scallop=0.012)
    if zone is not None and not zone.is_empty:
        spec["uncut_region"] = zone.intersection(bnd) if zone.intersection(bnd).area > 1e-6 else zone
    cliffs = _cliffs(Z, x0, y0, res)                          # a heightmap cannot hold a vertical wall: its one-cell cliff is not "wood left"
    if cliffs is not None:
        spec["uncut_region"] = (spec.get("uncut_region") or bnd).difference(cliffs)
    elif k in ("contour", "ramp", "pencil", "horizontal", "flat", "corner"):
        spec["finish"] = False                                 # waterlines, not an area finish; the audit still checks every gouge
    if info and info.get("ridges") is not None:
        spec["scallop_grid"] = info["ridges"]
    return segs, spec


def _cliffs(Z, x0, y0, res, deg=85.0):
    """the model's vertical walls (steeper than deg between neighbouring cells), grown by two cells, as a region - or None"""
    from scipy import ndimage
    gy, gx = np.gradient(Z, res)
    m = np.hypot(gx, gy) > math.tan(math.radians(deg))
    if not m.any():
        return None
    m = ndimage.binary_dilation(m, iterations=2)
    P = C3.mask_polys(m, x0, y0, res)
    return P.buffer(res) if not P.is_empty else None


def _build_profile3d(p, setup, Z, x0, y0, res, bnd, top):
    """Aspire's 3D Profile: the part cut free along its outline - the ring round it z-level roughed to the cut depth (leaving the
    allowance on its sides), then its sides finished in waterlines down to the cut depth; the target is the model inside its outline, the cut depth out"""
    from shapely import contains_xy
    from . import relief_cam as RC
    eff = p["eff"]
    cover = _cover(p, setup, Z, x0, y0, res, bnd)
    foot = C3.mask_polys(cover, x0, y0, res)
    if foot.is_empty:
        raise ValueError(f"{p['id']}: the model has no outline to profile")
    from scipy import ndimage as _nd
    rim = cover & ~_nd.binary_erosion(cover)
    if rim.any() and float(Z[rim].min()) < -eff["cut_depth"] - 0.005:
        raise ValueError(f"{p['id']}: the part's edge goes down to {-float(Z[rim].min()):.3f} - a cut {eff['cut_depth']} deep would not reach "
                         f"round it; set the cut depth to at least {-float(Z[rim].min()):.3f} (or through)")
    dmax = max(B.bit(eff["tool"])["dia"], B.bit(eff["rough_tool"])["dia"])
    band = foot.buffer(dmax + 0.1).difference(foot.buffer(-0.05)).intersection(bnd.buffer(dmax + 0.1))
    X, Y = C3.grid_xy(Z, x0, y0, res)
    Zp = np.where(cover, Z, -eff["cut_depth"])
    Zp = np.where(contains_xy(band.union(foot), X, Y), Zp, 0.0)
    spec = dict(kind="relief", stock=setup["stock"], tool=p["tool"], target=(Zp, x0, y0, res), region=band)
    leave = float(eff.get("allowance", 0.02))
    if p["part"] == "rough":
        segs = RC.rough(Zp, x0, y0, res, band, eff["rough_tool"], 0.125, leave,
                        float(eff.get("rough_feed", 100.0)), float(eff.get("rough_plunge", 15.0)))
        spec.update(allowance=0.01)
        return segs, spec
    # The rough ring stays a lip outside the outline. The finish ball's centre sits on the side, up to a
    # radius inside that outline. Contouring only the 0.05 lip put every centre on the floor (the tip was
    # flat, so a sloped boss posted nothing). min_slope stays 0: a heightmap cliff is one cell, a radius
    # away from the centre that cuts it, and a slope filter would drop that line.
    dia = B.bit(eff["tool"])["dia"]
    side = foot.buffer(dmax + 0.1).difference(foot.buffer(-dia)).intersection(bnd.buffer(dmax + 0.1))
    spec["region"] = side
    # The rough clears only the ring. On the side itself the blank (or an earlier op) is still there.
    # Treating that side as already roughed posted one plunge to the floor (T7, 0.365).
    rough_left = RC.after(Zp + leave, x0, y0, res, band, eff["rough_tool"])
    wood = top if top is not None else np.zeros_like(Z)
    in_band = contains_xy(band, X, Y)
    finish_top = np.where(in_band, np.minimum(wood, rough_left), wood)
    segs, info = C3.contour(Zp, x0, y0, res, side, eff["tool"], eff["stepdown"], eff["feed"], eff["plunge"], top=finish_top, min_slope=0.0,
                            step=0.4 * dia)
    spec.update(finish=True, uncut_limit_pct=3.0, scallop=0.012, scallop_grid=info["ridges"])
    z = info.get("zone")
    if z is not None and not z.is_empty:
        spec["uncut_region"] = z.intersection(band)
    cl = _cliffs(Zp, x0, y0, res)
    if cl is not None and spec.get("uncut_region") is not None:
        spec["uncut_region"] = spec["uncut_region"].difference(cl)
    return segs, spec


def _cover(p, setup, Z, x0, y0, res, bnd):
    """the cells the part covers: the model's own cover file (mfg_model writes it; mirrored as _target mirrors the model on a bottom
    face), else wherever the model (not its padding) stands above its lowest point"""
    from shapely import contains_xy
    eff = p["eff"]
    path = eff["file"] if os.path.isabs(eff["file"]) else os.path.join(setup.get("doc_dir", ""), eff["file"])
    cp = os.path.splitext(path)[0] + "_cover.npy"
    if os.path.exists(cp):
        c = np.load(cp)
        sx, sy = setup["stock"][0] + eff["x"], setup["stock"][1] + eff["y"]
        X, Y = C3.grid_xy(Z, x0, y0, res)
        if p.get("face") == "bottom":
            X = (setup["stock"][0] + setup["stock"][2]) - X        # 2 * the blank's centre - x
        j = np.round((X - sx) / res).astype(int)
        i = np.round((Y - sy) / res).astype(int)
        ok = (i >= 0) & (j >= 0) & (i < c.shape[0]) & (j < c.shape[1])
        out = np.zeros(Z.shape, bool)
        out[ok] = c[i[ok], j[ok]]
        return out
    X, Y = C3.grid_xy(Z, x0, y0, res)
    return (Z > float(Z.min()) + 0.003) & contains_xy(bnd, X, Y)


def _with_earlier(target, p, setup):
    """an indexed op's design on the rotary = its holes / slots AND what the setup's earlier relief / indexed programs cut (the audit
    simulates them first): the lowest of their targets, resampled onto its grid"""
    from scipy.ndimage import map_coordinates
    from . import relief_cam as RC
    Z, x0, y0, res = target
    Z = Z.copy()
    X, Y = C3.grid_xy(Z, x0, y0, res)
    for q in setup.get("programs", []):
        if q["id"] == p["id"]:
            break
        e = q.get("eff") or {}
        if q.get("kind") == "relief" and e.get("file"):
            path = e["file"] if os.path.isabs(e["file"]) else os.path.join(setup.get("doc_dir", ""), e["file"])
            Zr, rx, ry, rr = RC.load(path, e.get("x", 0.0), e.get("y", 0.0), e.get("depth"))
        elif q.get("kind") == "indexed":
            from . import cam_rotary_more as RM
            ro = setup["rotary"]
            Zr, rx, ry, rr = RM.indexed(e["holes"], e["slots"], q["tool"], ro["dia"] / 2.0, ro["length"], 0.125, 100, 15, e.get("width"))[1]
        else:
            continue
        Zq = map_coordinates(Zr, [(Y - ry) / rr, (X - rx) / rr], order=1, mode="constant", cval=0.0)
        Z = np.minimum(Z, Zq)
    return Z, x0, y0, res


def _helper_indexed(cozy, recipe, op, eff, why, mat):
    """VCarve's 4-axis indexed work on the rotary: holes 'x, A, depth; ...' and slots along X 'x0, x1, A, depth; ...' (A in degrees from
    the seam line); each cut at a fixed A, A turning between them (the shop rule)"""
    from . import cam_rotary_more as RM
    ro = recipe.get("rotary")
    if not ro:
        raise ValueError(f"{op['id']}: indexed holes and slots are for a rotary job (the Setup's rotary blank)")
    R, Lr = float(ro["dia"]) / 2.0, float(ro["length"])
    holes = RM.parse_rows(op.get("holes"), 3, "holes (x, A, depth)")
    slots = RM.parse_rows(op.get("slots"), 4, "slots (x0, x1, A, depth)")
    if not holes and not slots:
        raise ValueError(f"{op['id']}: type the holes (x, A, depth; ...) and / or the slots along X (x0, x1, A, depth; ...)")
    eff["tool"] = int(op.get("tool") or 2)
    b = B.bit(eff["tool"])
    if b["shape"] not in RM.INDEXED_SHAPES:
        raise ValueError(f"T{eff['tool']}: indexed holes and slots need a flat end mill or a ball nose (a {b['shape']} bit is not one)")
    # TASK_010: a ball nose cuts the classic round-bottom column flute (T7 1/4 ball, T29 1/2 ball, the T8 tapered ball) - the audit's
    # design follows its round floor on the cylinder (cam_rotary_more._carve_bit), a flat end mill's stays the flat floor it always was
    kind_ = "flat" if b["shape"] == "flat" else ("ball nose: round-bottom flutes" if b["shape"] == "ball" else "tapered ball: round-bottom flutes")
    why["tool"] = f"T{eff['tool']} {b['dia']} in {kind_}: the holes are its size, the slots its width" if not op.get("tool") else f"asked for T{eff['tool']}"
    deep = max([h[2] for h in holes] + [s_[3] for s_ in slots])
    if R - deep < RM.CORE_R - 1e-6:
        raise ValueError(f"depth {deep}: goes past the {RM.CORE_R} core of the {2 * R:g} blank")
    if deep > B.reach(eff["tool"]) + 1e-6:
        raise ValueError(f"depth {deep}: past what T{eff['tool']} can reach ({B.reach(eff['tool'])})")
    for x in [h[0] for h in holes] + [v for s_ in slots for v in s_[:2]]:
        if not 0.0 <= x <= Lr:
            raise ValueError(f"X {x}: off the {Lr:g} blank")
    eff["holes"], eff["slots"] = holes, slots
    why["holes"] = (f"{len(holes)} hole(s), each pecked straight down at its A" if holes else "no holes")
    why["slots"] = (f"{len(slots)} slot(s) along X, each ramped down at its A (both directions)" if slots else "no slots")
    eff["width"] = _size(op.get("width") or b["dia"])
    why["width"] = f"slots {eff['width']} wide"
    if b["shape"] == "flat":
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        f = dict(f, depth_per_pass=min(float(f.get("depth_per_pass") or 0.125), 0.125), feed=min(float(f["feed"]), 100.0))
        return f, f"{src}; channels 1/8 per pass at 100 IPM (Joe 10-14)"
    # TASK_010: a ball has no pocket feed in the shop's library - its slotting feed is its pocket one if Joe set it, else its engrave one
    # (T7: 'ball14' MIDLINE), else its relief one; never past 100 IPM, and never deeper per pass than 1/4 of the bit (a ball slots
    # full-width on its small tip: T7 1/16, T8 1/32, T29 1/8)
    for kind in ("pocket", "engrave", "relief_finish", "relief_detail"):
        try:
            f, src = B.feeds(cozy.shop, eff["tool"], kind, mat)
            break
        except KeyError:
            continue
    else:
        raise ValueError(f"T{eff['tool']}: no feed to slot with - set its pocket feed in Libraries (set_feed) first")
    cap = min(0.125, round(b["dia"] / 4.0, 4))
    f = dict(f, depth_per_pass=min(float(f.get("depth_per_pass") or cap), cap), feed=min(float(f["feed"]), 100.0))
    return f, f"{src}; a ball's flutes {cap} per pass (1/4 of the bit) at no more than 100 IPM"


def _helper_slot(cozy, op, vectors, eff, why, T, mat):
    """Fusion's Slot: open lines are slot centre lines; the bit the slot's width if the shop has one, else narrower and widened"""
    lines_ = [v for v in vectors if not v.get("closed") and len(v.get("pts", [])) >= 2]
    if not lines_:
        raise ValueError(f"{op['id']}: a slot runs along open lines (its centre lines)")
    if op.get("depth") is None:
        raise ValueError(f"{op['id']}: a slot needs its depth (1/4, 3/8 ... or the stock thickness for through)")
    flats = {n: B.bit(n)["dia"] for n in (4, 2, 1)}             # 1/8, 1/4, 1/2 flats
    want = _size(op["width"]) if op.get("width") else None
    if op.get("tool"):
        eff["tool"] = int(op["tool"])
        why["tool"] = f"asked for T{eff['tool']}"
    else:
        fit = [n for n, d in flats.items() if want is not None and abs(d - want) <= 0.005]
        eff["tool"] = fit[0] if fit else (2 if (want is None or want >= 0.25) else 4)
        why["tool"] = (f"T{eff['tool']} {flats[eff['tool']]} in: exactly the slot's width - one pass per level" if fit else
                       f"T{eff['tool']} {flats[eff['tool']]} in" + (f": the slot ({want}) is widened in side passes" if want else
                                                                   ": the slot is the bit's width"))
    b = B.bit(eff["tool"])
    if b["shape"] != "flat":
        raise ValueError(f"T{eff['tool']}: a slot needs a flat end mill")
    if want is None:                            # T42: no silent "the slot is the bit's width" for a stile mortise
        raise ValueError(f"{op['id']}: the slot's width is not stated - refusing rather than assume the bit's width "
                         f"(T{eff['tool']} {b['dia']} in); give the width (1/4, 3/8 ...) or the tenon width + 2 x fit")
    eff["width"] = want if want is not None else b["dia"]
    if eff["width"] < b["dia"] - 0.002:
        raise ValueError(f"width {eff['width']}: narrower than T{eff['tool']} ({b['dia']})")
    why["width"] = f"{eff['width']} wide (round ends a bit radius past each line's ends)"
    through = _size(op["depth"]) >= T
    eff["depth"] = round(T + 0.035, 4) if through else _size(op["depth"])
    why["depth"] = f"through: stock {T} + 0.035" if through else f"depth {eff['depth']} (drawn)"
    eff["ramp_angle"] = float(op.get("ramp_angle") or 10.0)
    why["ramp_angle"] = (f"each level ramps down along the line at {eff['ramp_angle']:g} deg or flatter (back and forth), then comes back "
                         "flat at full depth - both directions cut, no plunge")
    if b["shape"] == "flat":
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        f = dict(f, depth_per_pass=min(float(f.get("depth_per_pass") or 0.125), 0.125), feed=min(float(f["feed"]), 100.0))
        return f, f"{src}; channels 1/8 per pass at 100 IPM (Joe 10-14)"
    # TASK_010: a ball has no pocket feed in the shop's library - its slotting feed is its pocket one if Joe set it, else its engrave one
    # (T7: 'ball14' MIDLINE), else its relief one; never past 100 IPM, and never deeper per pass than 1/4 of the bit (a ball slots
    # full-width on its small tip: T7 1/16, T8 1/32, T29 1/8)
    for kind in ("pocket", "engrave", "relief_finish", "relief_detail"):
        try:
            f, src = B.feeds(cozy.shop, eff["tool"], kind, mat)
            break
        except KeyError:
            continue
    else:
        raise ValueError(f"T{eff['tool']}: no feed to slot with - set its pocket feed in Libraries (set_feed) first")
    cap = min(0.125, round(b["dia"] / 4.0, 4))
    f = dict(f, depth_per_pass=min(float(f.get("depth_per_pass") or cap), cap), feed=min(float(f["feed"]), 100.0))
    return f, f"{src}; a ball's flutes {cap} per pass (1/4 of the bit) at no more than 100 IPM"


def _c(setup, eff, key):
    v = eff.get(key)
    if v is None:
        return None
    return float(v) + (setup["stock"][0] if key == "center_x" else setup["stock"][1])


def bore(holes, tool, depth, step, stepover, ramp_deg, feed, plunge):
    """helical bores: per hole, per level: a helix down at a small radius (the centre stays clear), a spiral out to the wall, a lap round
    it; the last level ends with a full lap at depth. Straight lines only (G1)."""
    from shapely.ops import unary_union
    from . import toolpaths as TP
    b = B.bit(tool)
    r = b["dia"] / 2.0
    so = stepover * b["dia"]
    ramp = math.radians(ramp_deg)
    segs, discs = [], []
    for cx, cy, R in holes:
        Rc = R - r                                            # the bit centre's circle
        r0 = min(Rc, 0.45 * r)                                # the helix radius: its centre post is cut by the bit itself
        zprev = 0.0
        pts = []
        for z in TP.levels(depth, step):
            per = 2 * math.pi * max(r0, 1e-3) * math.tan(ramp)
            turns = max(1.0, (zprev - z) / max(per, 1e-4))
            n = max(24, int(turns * 48))
            th = np.linspace(0, turns * 2 * math.pi, n)
            a0 = th[-1]
            pts.append(np.c_[cx + r0 * np.cos(th), cy + r0 * np.sin(th), zprev - (zprev - z) * th / th[-1]])
            if Rc > r0 + 1e-4:                                 # spiral out at the level
                laps = max(1.0, (Rc - r0) / so)
                m = max(36, int(laps * 72))
                ph = np.linspace(0, laps * 2 * math.pi, m)
                rr = r0 + (Rc - r0) * ph / ph[-1]
                pts.append(np.c_[cx + rr * np.cos(a0 + ph), cy + rr * np.sin(a0 + ph), np.full(m, z)])
                a1 = a0 + ph[-1]
            else:
                a1 = a0
            lap = np.linspace(0, 2 * math.pi, max(36, int(Rc * 2 * math.pi / 0.02)))
            pts.append(np.c_[cx + Rc * np.cos(a1 + lap), cy + Rc * np.sin(a1 + lap), np.full(len(lap), z)])
            back = np.linspace(1, 0, max(12, int(Rc / 0.02)))   # back to the helix radius to start the next level
            ab = a1 + lap[-1]
            pts.append(np.c_[cx + (r0 + (Rc - r0) * back) * np.cos(ab), cy + (r0 + (Rc - r0) * back) * np.sin(ab), np.full(len(back), z)])
            zprev = z
        P = np.vstack(pts)
        segs.append(dict(pts=G.simplify(P, 0.0003), feed=feed, plunge=plunge))
        discs.append(G.Point(cx, cy).buffer(R, 64))
    return segs, unary_union(discs)


def photo_vcarve(path, x, y, width, tool, max_depth, spacing, angle, gamma, min_depth, invert, feed, plunge,
                 white_bg_skip=False, cross_hatch=False):
    """rows `spacing` apart at `angle` over the picture; along each row the V goes as deep as the darkness asks (darkness ^ gamma x
    max_depth), smoothed over a groove's width; rows run in from the picture's edge at Z0 (no plunge into wood), serpentine.
    white_bg_skip: where a row crosses a pure-white run, lift out and lay one segment per dark run instead of dragging the bit along
    Z0 through the blank margin; cross_hatch: also lay the whole set of rows 90 deg across the first; the report carries a pre-run
    cut-time estimate (est_minutes) from the path itself."""
    from scipy import ndimage
    from . import halftone as HT
    dark = HT.load(path, invert)
    ny, nx = dark.shape
    H = width * ny / nx
    px = width / nx
    b = B.bit(tool)
    tan = math.tan(math.radians(b["angle"] / 2.0))
    sm = ndimage.gaussian_filter(dark, sigma=max(0.5, (max_depth * tan) / px / 2.0))

    def _lay(a_deg):
        t = math.radians(a_deg)
        u, v = np.array([math.cos(t), math.sin(t)]), np.array([-math.sin(t), math.cos(t)])
        corners = np.array([[0, 0], [width, 0], [width, H], [0, H]])
        pu, pv = corners @ u, corners @ v
        out = []
        for off in np.arange(pv.min() + spacing / 2, pv.max(), spacing):
            s = np.arange(pu.min() - 0.1, pu.max() + 0.1, min(0.01, px))
            P = np.outer(s, u) + off * v
            inside = (P[:, 0] >= 0) & (P[:, 0] <= width) & (P[:, 1] >= 0) & (P[:, 1] <= H)
            if not inside.any():
                continue
            dv = ndimage.map_coordinates(sm, [P[:, 1] / px - 0.5, P[:, 0] / px - 0.5], order=1, mode="nearest")
            d = np.where(inside, np.clip(dv, 0, 1) ** gamma * max_depth, 0.0)
            d = np.where(d < min_depth, 0.0, d)
            if not (d > 0).any():
                continue
            N = len(s)
            runs, j = [], 0
            while j < N:                                                     # the dark runs of this row (a run = one segment)
                if d[j] > 0:
                    k0 = j
                    while j < N and d[j] > 0:
                        j += 1
                    runs.append((k0, j - 1))
                else:
                    j += 1
            if not white_bg_skip:
                runs = [(runs[0][0], runs[-1][1])]                           # today's single span: air over white between the outer runs
            for k0, k1 in runs:
                a, c = max(0, k0 - 3), min(N - 1, k1 + 3)
                Q = np.c_[x + P[a:c + 1, 0], y + P[a:c + 1, 1], -d[a:c + 1]]
                out.append((Q, float(d[k0:k1 + 1].max())))
        return out

    rows, deepest, k = [], 0.0, 0
    for a_deg in ([angle, angle + 90.0] if cross_hatch else [angle]):
        for Q, dmax in _lay(a_deg):
            if k % 2:
                Q = Q[::-1]
            k += 1
            deepest = max(deepest, dmax)
            rows.append(dict(pts=G.simplify(Q, 0.0005), feed=feed, plunge=plunge))

    # a pre-run estimate from the path itself, following what the post actually writes and the Masso's own acceleration (19.685
    # in/s^2, as CozyCheck uses): the cut at feed, the clearance plunge (0.15 -> the row's start at Z0) at plunge, and each rapid
    # (up to the safe height, across, back down to the clearance plane) as an accelerate/coast/decelerate move. An estimate to plan
    # by; CozyCheck remains the number of record.
    from .program import SAFE as _SAFE
    safe, clear, rapid, acc = float(_SAFE), 0.15, 600.0, 19.685 * 3600.0

    def _move(dist, v):
        if dist <= 1e-9:
            return 0.0
        return dist / v + v / acc if dist >= v * v / acc else 2.0 * math.sqrt(dist / acc)

    cut3d, plunge_in, rap_t, prev_end = 0.0, 0.0, 0.0, None
    for g in rows:
        Pz = np.asarray(g["pts"])
        if len(Pz) > 1:
            cut3d += float(np.sum(np.sqrt(np.diff(Pz[:, 0]) ** 2 + np.diff(Pz[:, 1]) ** 2 + np.diff(Pz[:, 2]) ** 2)))
        if not len(Pz):
            continue
        rap_t += _move(safe - clear, rapid)                                  # rapid down to the clearance plane
        if prev_end is not None:
            rap_t += _move(float(np.hypot(Pz[0, 0] - prev_end[0], Pz[0, 1] - prev_end[1])), rapid)   # rapid across
            rap_t += _move(safe - float(prev_end[2]), rapid)                 # rapid up to the safe height
        plunge_in += max(0.0, clear - float(Pz[0, 2]))                       # the feed plunge into the row
        prev_end = Pz[-1]
    est = cut3d / feed + len(rows) * feed / acc + plunge_in / plunge + rap_t
    return rows, dict(rows=len(rows), width=float(width), height=float(H), deepest=round(deepest, 4), spacing=spacing,
                      cross_hatch=bool(cross_hatch), white_bg_skip=bool(white_bg_skip), cut_length_in=round(cut3d, 3),
                      est_minutes=round(est, 3))


# ------------------------------------------------------------------------------------------------ write (custom) + audit
def write_raw(path, p, head, setup):
    """a custom NC block as its own program: the post's header (T M6 = the bit in the spindle), the block, the trailer - post-checked"""
    from ..post.redline import post_for
    from .program import SAFE
    job, name, title, tool, area, datum, stp, runs, machine = head
    post = post_for(machine)                                   # TASK_011: Tango's profile -> the Redline post; else Masso as before
    hts = setup.get("heights") or {}
    safe = float(hts.get("safe", SAFE))                         # the job's own safe height (Heights and Home) - a clamp may need it
    lines = post.header(job, name, title, area, int(tool), B.header_tool(tool), datum, stp, runs, safe=safe)
    lines += list(p["eff"]["lines"])
    tr = post.trailer(safe=safe)
    if hts.get("park"):
        tr = tr[:-1] + [f"G0 X{float(hts['park'][0]):.4f} Y{float(hts['park'][1]):.4f}", tr[-1]]
    lines += tr
    bad = post.check(lines)
    if bad:
        raise RuntimeError(f"{name}: the post check refused it: {bad[:5]}")
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return dict(file=path, lines=len(lines))


def audit(cozy, f, spec, s, p, st, field=None, pre_cut=False):
    """our own audit: a 3D op on the wood the earlier programs of its setup left (it is stock aware - judged only where IT cut for
    gouges outside its target, and against what it can reach for uncut wood); a 2D op alone, like every vector op. field: the wood a
    bottom-face setup starts from (side A's, flipped, with the earlier programs already in it)"""
    from . import sim
    if p["kind"] not in STOCK_AWARE:
        return sim.audit(f, spec, field=field, pre_cut=pre_cut)
    if field is not None:
        fld = field
    else:
        fld = sim.field_for(spec)
        for q in s["programs"]:
            if q["id"] == p["id"]:
                break
            rec = st.get(q["id"]) or {}
            if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
                sim.prestamp(fld, rec["file"])
    S0 = fld.S.copy()
    a = sim.audit(f, spec, field=fld, pre_cut=True)
    pj = spec.get("project")
    if pj:                                                    # carried on the surface: never deeper than cut_depth below it
        from scipy import ndimage
        Zt, rx0, ry0, rres = pj["target"]
        X, Y = np.meshgrid(fld.xs, fld.ys)
        T_ = ndimage.map_coordinates(Zt, [(Y - ry0) / rres, (X - rx0) / rres], order=1, mode="nearest")
        cut = fld.S < S0 - 1e-6
        if cut.any():
            over = float(np.max((T_ - pj["cut_depth"]) - fld.S, where=cut, initial=-1.0))
            gt = max(0.004, 1.5 * max(fld.res, rres))
            a.setdefault("stats", {})["project_deepest_below_surface_in"] = round(float(np.max(T_ - fld.S, where=cut, initial=0.0)), 4)
            if over > gt:
                a["pass_"] = False
                a["fails"] = list(a["fails"]) + [f"cuts {over:.4f} deeper than {pj['cut_depth']} below the surface"]
    return a
