"""The batch-2 gadget OPS inside the vector CAM workspace (cozy/vector/workspace.py dispatches here): the helper's choices with their
Why lines, the programs each op makes, and how each is built + audited. Plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026".

  clear         waste cleared THROUGH the board (dovetail sockets on a tail board, any through window): a raster pocket to the blank's
                bottom + 0.035, 1/8 per pass at 100 IPM, both directions (Joe 10-11 / 10-14)
  halftone      a picture -> holes on a screen (cozy/vector/halftone.py)
  turned        a profile spun round the axis on the rotary: z-level rough + ball finish (cozy/vector/turned.py)
  rotary3d      a part far off the round (a cabriole leg) carved round the axis: the bit dropped RADIALLY onto the part at every A,
                1/2 rough -> 1/4 rest -> ball finish, reach judged by the wood under the collet nut (cozy/vector/rotary3d.py)
  dovetail_bit  tails END UP with T10 (1/2 x 14 deg): a T2 slot down each socket, then one full-depth T10 pass from air to air
                (cozy/vector/dovetails.py)
plus the TEXTURE options (the Texture Toolbox's capability): depth change rate along each stroke, cut direction normal / alternate /
random / alternate-until-every-N, turn every Nth stroke 180 deg."""
import math
import os

import numpy as np

from ..units import parse as _size
from . import bits as B
from . import geom as G

KINDS = ("clear", "halftone", "turned", "dovetail_bit", "rotary3d", "twist")

# the rotary programs' proven PINE numbers (the T1B cabriole, 10-17: T1 150 IPM at 1/4 a level; Joe's 1/8 at 100 for the rest)
ROT_PINE = {"rough": dict(feed=150, plunge=30, depth_per_pass=0.25), "rough_small": dict(feed=100, plunge=15, depth_per_pass=0.125),
            "rest": dict(feed=100, plunge=15, depth_per_pass=0.125), "deeprough": dict(feed=120, plunge=30, depth_per_pass=0.125),
            "deepfinish": dict(feed=150, plunge=20, depth_per_pass=0.125), "finish": dict(feed=200, plunge=30, depth_per_pass=0.125),
            "twist": dict(feed=120, plunge=20, depth_per_pass=0.125)}
R3_ROUGH_STEP = 0.1875   # the rotary 3D rough's deepest level on square stock (102d557)


def round_first(op, ro, eff, why):
    """TASK_007 (Joe turns SQUARE stock only, never a round blank): on a square / block blank the FIRST program is a 1/2 in flat (T1)
    rounding the corners off in radius levels - before any 1/4 rest rough or ball finish. A smaller or non-flat rough bit is refused
    there (a 1/4 bit stepping round a square's corners is the slow, deflecting way to make it round). The blank's corners must also
    swing inside the job's diameter (rotary.check_swing). Nothing changes on a round blank."""
    from . import rotary as RW
    if not RW.is_square(ro):
        return False
    RW.check_swing(ro, op["id"])
    b = B.bit(eff["rough_tool"])
    if b["shape"] != "flat" or b["dia"] < 0.5 - 1e-6:
        raise ValueError(f"{op['id']}: square stock is rounded first by a 1/2 in flat (T1) - T{eff['rough_tool']} {b['label']} is "
                         f"{'not a flat end mill' if b['shape'] != 'flat' else 'smaller than 1/2 in'}; leave rough_tool empty (T1) or pick "
                         "a 1/2 in flat")
    why["rough_tool"] += (" - SQUARE stock: this 1/2 in pass rounds the corners off first, before any 1/4 rest rough or ball finish")
    return True


def rot_feeds(cozy, tool, material, op):
    """feeds for one rotary program: the shop's table first (tool | wood | rotary_<op> - Joe's own numbers once a test cut proves
    them), else the proven pine numbers for pine. Any other wood without its own entry is refused (Joe 10-22: "the feed for pine will
    be different for ... cherry or white oak") - pine's numbers are never used for a hardwood."""
    key = "rough_small" if op == "rough" and int(tool) != 1 else op
    if cozy is not None:
        try:
            f = cozy.shop.feed(int(tool), material, f"rotary_{op}")
            return dict(feed=f["feed"], plunge=f["plunge"], depth_per_pass=f.get("depth_per_pass") or ROT_PINE[key]["depth_per_pass"]), \
                f"shop feeds {f['key']}"
        except KeyError:
            pass
    if material == "pine":
        return dict(ROT_PINE[key]), "pine: the proven T1B leg rotary numbers"
    raise ValueError(f"no rotary {op} feeds for T{tool} in {material} - set them (set_feed T{tool} {material} rotary_{op}) after a test "
                     f"cut; pine's are not used for {material}")
TEXTURE_KEYS = ("min_depth", "change_rate", "change_rate_max", "cut_direction", "alternate_every", "rotate_every")


def _stl_to_rotary_npy(stl_path, ro):
    """Convert a binary STL into a cached cylindrical development .npy + .json sidecar aligned along X with safe medial-axis centering."""
    import json as _json
    import struct
    from . import cam_rotary_more as CRM
    dia = float(ro["dia"])
    length = float(ro["length"])
    R = dia / 2.0
    stem = os.path.splitext(stl_path)[0]
    cache = f"{stem}_rotary_{dia:g}x{length:g}.npy"
    meta_path = os.path.splitext(cache)[0] + ".json"
    if os.path.exists(cache) and os.path.exists(meta_path) and os.path.getmtime(cache) >= os.path.getmtime(stl_path):
        return cache
    with open(stl_path, "rb") as f:
        f.read(80)
        n = struct.unpack("<I", f.read(4))[0]
        dt = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
        tris = np.fromfile(f, dtype=dt, count=n)["v"].astype(np.float64)
    # Ensure longest extent runs along X (rotary axis)
    pts = tris.reshape(-1, 3)
    ext = pts.max(axis=0) - pts.min(axis=0)
    long_ax = int(np.argmax(ext))
    if long_ax == 1:
        tris = tris[:, :, [1, 2, 0]]
    elif long_ax == 2:
        tris = tris[:, :, [2, 0, 1]]
    pts = tris.reshape(-1, 3)
    # Center along X inside [0..length]
    x0, x1 = pts[:, 0].min(), pts[:, 0].max()
    tris[:, :, 0] += 0.5 * (length - (x1 - x0)) - x0
    pts = tris.reshape(-1, 3)
    # Shift (yc, zc) to medial intersection of lower & upper thirds so S-curve cabriole ankles stay inside solid wood
    span = max(x1 - x0, 1e-3)
    low = pts[(pts[:, 0] > x0 + 0.15 * span) & (pts[:, 0] < x0 + 0.50 * span)]
    high = pts[(pts[:, 0] > x0 + 0.55 * span) & (pts[:, 0] < x0 + 0.90 * span)]
    if len(low) > 10 and len(high) > 10:
        yc = 0.5 * (max(low[:, 1].min(), high[:, 1].min()) + min(low[:, 1].max(), high[:, 1].max()))
        zc = 0.5 * (max(low[:, 2].min(), high[:, 2].min()) + min(low[:, 2].max(), high[:, 2].max()))
    else:
        yc = 0.5 * (pts[:, 1].min() + pts[:, 1].max())
        zc = 0.5 * (pts[:, 2].min() + pts[:, 2].max())
    tris[:, :, 1] -= yc
    tris[:, :, 2] -= zc
    res = 0.05
    xs = np.arange(0.0, length + 1e-9, res)
    circ = 2.0 * math.pi * R
    n_ang = max(36, int(round(circ / res)))
    angs = np.linspace(0.0, 2.0 * math.pi, n_ang + 1)
    rmap = CRM.radius_map(tris, xs, angs)
    rmap = np.maximum(rmap, 0.45)  # preserve safe 0.45 in solid core at chuck/tailstock tips
    dev = np.minimum(rmap - R, 0.0)
    np.save(cache, dev)
    with open(meta_path, "w", encoding="utf-8") as mf:
        _json.dump({
            "res_in": res, "res": res,
            "width_in": length, "height_in": circ,
            "w": length, "h": circ,
            "dia": dia, "length": length, "rotary": True,
            "shape": list(dev.shape), "origin_in": [0.0, 0.0],
            "source_stl": stl_path,
        }, mf, indent=2)
    return cache


# ------------------------------------------------------------------------------------------------ the decision helper
def _turned_before(recipe, op, radius, length):
    """(label, profile [[x, r], ...]) of the last Turned Profile op before `op` in the job, as its own helper reads it - None when there
    is none, or it is drawn as a vector (its points are not in the recipe: the twist then needs its base typed)"""
    from . import turned as TU
    found = None
    for o in recipe.get("ops") or []:
        if o.get("id") == op.get("id"):
            break
        if o.get("type") == "turned" and not o.get("suppressed") and o.get("profile"):
            found = o
    if found is None:
        return None
    P = TU.profile(found["profile"], radius, length)
    return found.get("label") or "Turned", [[round(float(a), 5), round(float(b), 5)] for a, b in P]


def helper(cozy, recipe, op, vectors, eff, why, region):
    """fills eff / why for a batch-2 op; returns (feeds, source)"""
    T = float(recipe["stock"]["t"])
    mat = recipe.get("material", "pine")
    t = op["type"]
    if t == "clear":
        eff["tool"] = int(op.get("tool") or 2)
        why["tool"] = ("T2 1/4 upcut: clears the waste THROUGH the board (chips lift out; the part's walls stay square to the face)"
                       if not op.get("tool") else f"asked for T{eff['tool']}")
        raw = op.get("depth")
        through = raw in (None, "") or _size(raw) >= T
        eff["depth"] = round(T + 0.035, 4) if through else _size(raw)
        why["depth"] = (f"through: stock {T} + 0.035 into the spoilboard (the floor CozyCheck allows)" if through
                        else f"asked for {eff['depth']}")
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        f = dict(f, depth_per_pass=min(float(f.get("depth_per_pass") or 0.125), 0.125), feed=min(float(f["feed"]), 100.0))
        src = f"{src}; 1/8 per pass at 100 IPM, raster both directions (Joe 10-14 / 10-11)"
        eff["stepover"] = _size(op.get("stepover") or 0.4)
        why["stepover"] = f"raster {eff['stepover']:.0%} of the bit apart, then one ring round the walls"
        return f, src
    if t == "halftone":
        from . import halftone as HT
        eff["tool"] = int(op.get("tool") or 25)
        b = B.bit(eff["tool"])
        if b["shape"] not in ("v", "ball", "tapered_ball"):
            raise ValueError(f"T{eff['tool']}: a halftone needs a V or ball bit")
        why["tool"] = (f"T25 90 deg V: a hole's size follows its depth, the cone known to its 1/4 shank width" if not op.get("tool") else
                       f"asked for T{eff['tool']} ({b['label']})")
        for k in ("file", "x", "y", "width"):
            if op.get(k) is None:
                raise ValueError(f"{op['id']}: a halftone needs {k}")
        eff["file"], eff["x"], eff["y"], eff["width"] = op["file"], _size(op["x"]), _size(op["y"]), _size(op["width"])
        path = op["file"] if os.path.isabs(op["file"]) else cozy.store.p(recipe["name"], *op["file"].split("/"))
        if os.path.exists(path):                              # the picture must fit the blank (no dots in the air past its edge)
            if path.lower().endswith(".npy"):
                ny, nx = np.load(path, mmap_mode="r").shape[:2]
            else:
                from PIL import Image
                nx, ny = Image.open(path).size
            hgt = eff["width"] * ny / nx
            st = recipe["stock"]
            if eff["x"] < 0 or eff["y"] < 0 or eff["x"] + eff["width"] > st["w"] + 1e-9 or eff["y"] + hgt > st["h"] + 1e-9:
                raise ValueError(f"{op['id']}: the picture is {eff['width']:g} x {hgt:.3f} at ({eff['x']:g}, {eff['y']:g}) - past the "
                                 f"{st['w']:g} x {st['h']:g} blank; make it narrower or move it")
            why["width"] = f"the picture {eff['width']:g} x {hgt:.3f} in at ({eff['x']:g}, {eff['y']:g}) on the blank"
        rb = HT.max_radius_for(eff["tool"])
        eff["max_radius"] = _size(op.get("max_radius") or rb)
        if eff["max_radius"] > rb + 1e-9:
            raise ValueError(f"max_radius {eff['max_radius']}: T{eff['tool']} makes holes up to {rb:.4f} in radius inside what we know of it")
        why["max_radius"] = (f"holes up to {eff['max_radius']:.4f} radius ({2 * eff['max_radius']:.3f} across) at full black, "
                             f"{HT.depth_for(eff['tool'], eff['max_radius']):.4f} deep")
        eff["angle"] = float(op.get("angle", 45.0))
        eff["spacing"] = _size(op["spacing"]) if op.get("spacing") else round(2 * eff["max_radius"] * 1.08, 4)
        why["angle"] = f"screen at {eff['angle']:g} deg (45 = the eye sees the rows least), dots {eff['spacing']:.4f} apart (they never touch)"
        eff["min_radius"] = _size(op.get("min_radius", 0.008))
        eff["gamma"] = float(op.get("gamma", 1.0))
        eff["invert"] = bool(op.get("invert", False))
        why["min_radius"] = f"dots under {eff['min_radius']} radius are left out - white stays wood"
        f, src = B.feeds(cozy.shop, eff["tool"], "vcarve" if b["shape"] == "v" else "engrave", mat)
        return f, src
    if t == "turned":
        from . import turned as TU
        ro = recipe.get("rotary")
        if not ro:
            raise ValueError(f"{op['id']}: a turned profile is a ROTARY op (vector_new_rotary)")
        prof = op.get("profile")
        if not prof and vectors:
            prof = next((v["pts"] for v in vectors if not v.get("closed")), None)
        if not prof:
            raise ValueError(f"{op['id']}: give profile = [[x, r], ...] (or an open vector: x along the axis, y = radius)")
        R0 = ro["dia"] / 2.0
        P = TU.profile(prof, R0, ro["length"])
        eff["profile"] = [[round(float(a), 5), round(float(b), 5)] for a, b in P]
        deep = R0 - float(P[:, 1].min())
        if op.get("tool"):
            eff["tool"] = int(op["tool"])
            why["tool"] = f"asked for T{eff['tool']}"
        else:
            # the smallest proven ball that reaches the deepest cut (10-22 L13: a 2-1/2 square leg turned to 1.2 dia is 1.17 deep -
            # past T7's 1-1/8 flute; a tapered tiny-tip bit asked for by hand ran 10+ min and is the wrong bit for a turning)
            fits = [n for n in (7, 29) if deep <= B.reach(n) + 1e-6]
            if not fits:
                raise ValueError(f"{op['id']}: the profile goes {deep:.3f} below the blank - deeper than any proven ball reaches "
                                 f"(T7 1/4 ball {B.reach(7)}, T29 1/2 ball {B.reach(29)}); measure the flute and neck of T92/T93 "
                                 f"(1/4 ball, 1-1/4 flute) or T81 (1/2 ball) in Tool Library, or start from a smaller blank")
            eff["tool"] = fits[0]
            why["tool"] = (f"T{fits[0]} {B.bit(fits[0])['label']} finishes the profile along X at every A step - the smallest proven "
                           f"ball that reaches {deep:.3f} deep (a turned surface curves away from it round the axis)")
        from . import rotary as RW
        eff["rough_tool"] = int(op.get("rough_tool") or (1 if (R0 >= 1.0 or RW.is_square(ro)) else 2))   # TASK_007: square -> T1
        why["rough_tool"] = (f"T{eff['rough_tool']} {B.bit(eff['rough_tool'])['label']} roughs it in radius levels (z-level), passes along X "
                             "all round at each level, only where there is wood above it")
        round_first(op, ro, eff, why)
        eff["allowance"] = _size(op.get("allowance", 0.02))
        why["allowance"] = f"the rough stays {eff['allowance']} off the profile everywhere (its whole width dropped onto it)"
        eff["stepover"] = _size(op.get("stepover", 0.06))
        n = int(math.ceil(2 * math.pi * float(P[:, 1].max()) / eff["stepover"]))
        why["stepover"] = (f"finish passes {eff['stepover']} apart round the biggest radius ({n} A steps, "
                           f"scallop {eff['stepover'] ** 2 / (8 * B.bit(eff['tool'])['dia'] / 2):.4f})")
        eff["max_depth"] = round(deep, 4)
        for key in ("tool", "rough_tool"):
            if deep > B.reach(eff[key]) + 1e-6:
                raise ValueError(f"the profile goes {deep:.3f} below the blank - past the {B.reach(eff[key])} in T{eff[key]} can reach")
        # the T1B cabriole rough (leg_rotary_cam.py, 10-17): T1 at 150 IPM, 1/4 per level (DZ = 0.25) - Joe's 1/8 rule is for CHANNELS
        eff["rough_feeds"], src = rot_feeds(cozy, eff["rough_tool"], mat, "rough")
        why["rough_feeds"] = f"rough: {eff['rough_feeds']['feed']:g} IPM, {eff['rough_feeds']['depth_per_pass']:g} a level ({src})"
        # a 1/4 end mill REST rough where the 1/2 left wood (coves, beads), so the ball only finishes (Joe 10-22: tool changes are
        # fine - they save time, bits and the clarity of the carve)
        rest = op.get("rest_tool", 2 if eff["rough_tool"] != 2 else 0)
        if rest:
            rest = int(rest)
            more, rdeep = TU.rest_left(P, R0, ro["length"], rest, eff["rough_tool"], eff["allowance"], eff["tool"])
            if more <= 0.02:
                why["rest_tool"] = f"no rest rough: T{rest} would take only {more:.3f} more than T{eff['rough_tool']} left"
            elif rdeep > B.reach(rest) + 1e-6:
                why["rest_tool"] = (f"no rest rough: T{rest} would go {rdeep:.3f} deep - past its {B.reach(rest)} reach; "
                                    f"the finish takes what T{eff['rough_tool']} left")
            else:
                eff["rest_tool"] = rest
                eff["rest_feeds"], _ = rot_feeds(cozy, rest, mat, "rest")
                why["rest_tool"] = (f"T{rest} {B.bit(rest)['label']} rest-roughs only where T{eff['rough_tool']} left wood (up to "
                                    f"{more:.3f} more, in the coves and beads), never below what T{eff['tool']} will leave nor past its "
                                    f"{B.reach(rest)} reach, 1/8 per level at 100 IPM - so the ball only finishes")
        return rot_feeds(cozy, eff["tool"], mat, "finish")
    if t == "rotary3d":
        ro = recipe.get("rotary")
        if not ro:
            raise ValueError(f"{op['id']}: Rotary 3D is a ROTARY op (Rotary Projection makes it on a rotary job)")
        f_ = op.get("file")
        if not f_ or not os.path.exists(f_):
            raise ValueError(f"{op['id']}: give the part's 3D STL or development .npy (file=...)")
        if str(f_).lower().endswith(".stl"):
            f_ = _stl_to_rotary_npy(f_, ro)
        eff["file"] = f_
        eff["tool"] = int(op.get("tool") or 7)
        why["tool"] = (f"T{eff['tool']} {B.bit(eff['tool'])['label']} finishes along X at every A step, dropped radially onto the part"
                       if not op.get("tool") else f"asked for T{eff['tool']}")
        eff["rough_tool"] = int(op.get("rough_tool") or 1)
        why["rough_tool"] = f"T{eff['rough_tool']} {B.bit(eff['rough_tool'])['label']} roughs the bulk in radius levels, all round each level"
        round_first(op, ro, eff, why)                          # TASK_007: square stock -> the 1/2 in rounds it first
        rest = op.get("rest_tool", 2)
        eff["rest_tool"] = int(rest) if rest else 0
        why["rest_tool"] = ("no rest rough" if not rest else f"T{eff['rest_tool']} rest-roughs only what T{eff['rough_tool']} left, never below "
                            f"what T{eff['tool']} will leave (Joe 10-22: tool changes are fine)")
        # the long bits for the deep places (Joe 10-22: the 7 in + 6 in Amanas and the extender - tool changes are fine)
        dr, dp = op.get("deep_rough_tool", 47), op.get("deep_tool", 29)
        eff["deep_rough_tool"], eff["deep_tool"] = (int(dr) if dr else 0), (int(dp) if dp else 0)
        why["deep_rough_tool"] = (f"T{eff['deep_rough_tool']} {B.bit(eff['deep_rough_tool'])['label']} roughs only where T{eff['rough_tool']} "
                                  "could not reach, set to the stick-out its program names" if eff["deep_rough_tool"] else "no deep rough")
        why["deep_tool"] = (f"T{eff['deep_tool']} {B.bit(eff['deep_tool'])['label']} finishes the deep places (150 IPM: stuck out further, "
                            f"lighter), then T{eff['tool']} the detail wherever it reaches" if eff["deep_tool"] else "no deep finish")
        eff["allowance"] = _size(op.get("allowance", 0.02))
        why["allowance"] = f"the roughs stay {eff['allowance']} off the part (each bit's whole shape dropped onto it)"
        eff["stepover"] = _size(op.get("stepover", 0.06))
        why["stepover"] = f"finish passes {eff['stepover']} apart round the part's biggest radius (closer everywhere nearer the axis)"
        why["reach"] = ("each bit goes no deeper below the highest part wood under its holder than it reaches: a long Amana its stick-out "
                        "(7 in / 6 in less the collet's grip, + 1-3/8 in the extender), any other bit its flute; what no bit reaches stays "
                        "wood (the program says how much) - never forced")
        eff["rough_feeds"], src = rot_feeds(cozy, eff["rough_tool"], mat, "rough")
        # 102d557 (11-22) took the rotary 3D rough to 3/16 a level for square stock - here only: the shared pine table is Joe's proven
        # T1B cabriole rough (1/4 a level), which the Turned Profile and every other rotary rough still read (TASK_005)
        eff["rough_feeds"] = dict(eff["rough_feeds"], depth_per_pass=min(eff["rough_feeds"]["depth_per_pass"], R3_ROUGH_STEP))
        if eff.get("rest_tool"):
            eff["rest_feeds"], _ = rot_feeds(cozy, eff["rest_tool"], mat, "rest")
        if eff.get("deep_rough_tool"):
            eff["deep_rough_feeds"], _ = rot_feeds(cozy, eff["deep_rough_tool"], mat, "deeprough")
        if eff.get("deep_tool"):
            eff["deep_feeds"], _ = rot_feeds(cozy, eff["deep_tool"], mat, "deepfinish")
        why["rough_feeds"] = (f"the bulk: {eff['rough_feeds']['feed']:g} IPM, {eff['rough_feeds']['depth_per_pass']:g} a level ({src}); the "
                              f"long T47 and the 1/4 rest 1/8 a level (stuck out further / a smaller bit); {mat} - each wood its own feeds")
        return rot_feeds(cozy, eff["tool"], mat, "finish")
    if t == "twist":
        from . import spiral as SP
        ro = recipe.get("rotary")
        if not ro:
            raise ValueError(f"{op['id']}: a twist is a ROTARY op (vector_new_rotary)")
        R0 = ro["dia"] / 2.0
        from . import rotary as RW
        if RW.is_square(ro):                                    # TASK_007: the corners must swing inside the job's diameter
            RW.check_swing(ro, op["id"])
        for k_ in ("x0", "x1", "pitch", "width", "depth"):
            if op.get(k_) is None:
                raise ValueError(f"{op['id']}: give {k_} (twist: x0, x1, starts, pitch, hand, width, depth)")
        eff.update({k_: _size(op[k_]) for k_ in ("x0", "x1", "pitch", "width", "depth")})
        eff["starts"] = int(op.get("starts", 1))
        eff["hand"] = "left" if str(op.get("hand", "right")).lower().startswith("l") else "right"
        eff["profile"] = op.get("profile")                      # the turned surface it is cut into (the Turned Profile's), else round
        if not eff["profile"] and op.get("r0") is None:
            # TASK_004 (11-22 TT14C): no base typed, and a Turned Profile runs before it in this job - THAT is the wood it meets. Laid
            # out on the blank's radius instead, the twist passed 0.7 in over the baluster and cut air (load 0.0)
            turned = _turned_before(recipe, op, R0, ro["length"])
            if turned:
                eff["profile"] = turned[1]
                why["base"] = (f"cut into the surface the Turned Profile before it leaves ({turned[0]}): no base was typed for the twist. "
                               "Type r0 or a profile to cut it into another surface")
        eff["r0"] = _size(op.get("r0") or R0)
        eff["fade"] = _size(op["fade"]) if op.get("fade") is not None else (eff["pitch"] / 4.0 if eff["pitch"] else eff["width"])
        eff["tool"] = int(op.get("tool") or 7)
        eff["stepover"] = _size(op.get("stepover") or B.bit(eff["tool"])["dia"] * 0.25)
        SP.plan(eff["x0"], eff["x1"], eff["starts"], eff["pitch"], eff["hand"], eff["width"], eff["depth"], eff["tool"],
                profile=eff["profile"], r0=eff["r0"], stepover=eff["stepover"], fade_len=eff["fade"],
                outside_r=R0 if eff["profile"] else None)                                                   # (refuses what it cannot cut)
        why["tool"] = (f"T{eff['tool']} {B.bit(eff['tool'])['label']} - several passes across each groove make the cove "
                       f"{eff['width']:g} wide, {eff['depth']:g} deep (any ball up to the groove's width)")
        why["pitch"] = ((f"{eff['starts']} start{'s' if eff['starts'] > 1 else ''}, {eff['hand']}-hand, {eff['pitch']:g} in a turn; the grooves "
                         f"ease in and out over {eff['fade']:g} at the ends (no plunge, no separate end cuts)") if eff["pitch"] else
                        (f"{eff['starts']} straight flutes following the turned profile at a constant depth, stopped with teardrop ends "
                         f"{eff['fade']:g} long"))
        why["moves"] = "X, A and Z together (G93 inverse time); passes alternate along X so A never winds up - AIR PASS FIRST (the first X+A program)"
        f, src = rot_feeds(cozy, eff["tool"], mat, "twist")
        return f, src
    if t == "dovetail_bit":
        from . import dovetails as DV
        if not recipe.get("vertical"):
            raise ValueError(f"{op['id']}: the dovetail-bit tails are cut END UP - a vertical job (dovetail_joint / vector_new_vertical)")
        lay = op.get("layout")
        if not lay:
            raise ValueError(f"{op['id']}: needs the joint layout (dovetail_joint makes it)")
        eff["tool"] = DV.DOVETAIL_BIT
        why["tool"] = ("T10 Amana 45804 1/2 x 14 deg dovetail (SHOP-051): one pass per socket at the baseline depth, from air to air "
                       "through the thickness - a dovetail bit cannot step down or lift through the mouth")
        eff["clear_tool"] = 2
        why["clear_tool"] = "first T2 1/4 slots each socket down its centre, 1/8 per pass, inside the narrow mouth: T10 then takes only the flanks"
        eff["layout"], eff["tail_t"] = lay, _size(op["tail_t"])
        eff["depth"] = float(lay["tail_len"])
        why["depth"] = f"tails {lay['tail_len']:g} long (the pin board's thickness); T10 cuts {DV.DOVETAIL_BIT_CUT} so it reaches"
        return dict(feed=45, plunge=15, depth_per_pass=float(lay["tail_len"])), "the Bath Hutch dovetail feeds: D14 bits at 45 IPM, 15 plunge"
    raise ValueError(t)


def texture_options(op, eff, why):
    """the Texture Toolbox options - only the ones asked for go into the settings (old texture ops keep their programs)"""
    got = {k: op[k] for k in TEXTURE_KEYS if op.get(k) is not None}
    if "min_depth" in got:
        got["min_depth"] = _size(got["min_depth"])
    for k, v in got.items():
        eff[k] = v
    if "change_rate" in got or "min_depth" in got:
        lo, hi = float(got.get("change_rate", 1)), float(got.get("change_rate_max", got.get("change_rate", 1)))
        why["change_rate"] = (f"the depth changes {lo:g}-{hi:g} times along each stroke, between {float(got.get('min_depth', eff['depth'] * 0.5)):g} "
                              f"and {eff['depth']:g} deep")
    if "cut_direction" in got:
        why["cut_direction"] = {"normal": "every stroke cut the same way", "alternate": "each stroke the other way to the last",
                                "random": "the direction chosen at random per stroke (seeded: repeatable)",
                                "alternate_until": f"alternate, then every {got.get('alternate_every', 3)}th the same way as the last"}[got["cut_direction"]]
    if "rotate_every" in got:
        why["rotate_every"] = f"every {got['rotate_every']}th stroke turned 180 deg"


def texture2(region, tool, depth, spacing, feed, plunge, angle=0.0, seed=7, dash=(0.6, 1.6), min_depth=None, change_rate=None,
             change_rate_max=None, cut_direction="alternate", alternate_every=3, rotate_every=None):
    """the texture op with the Texture Toolbox options. Strokes as before (rows `spacing` apart at `angle`, random dashes); along each
    stroke the depth changes `change_rate`..`change_rate_max` times between min_depth and depth (smoothly, ramping in and out at the
    ends); the cut direction per stroke: normal / alternate / random / alternate_until (alternate, every Nth the same way as the last);
    rotate_every N turns every Nth stroke 180 deg (its depth pattern runs the other way). Same seed = the same texture."""
    from shapely.geometry import LineString
    from . import extras as X
    rng = np.random.default_rng(int(seed))
    A = G.offset(region, -X.cut_half(tool, depth))
    if A.is_empty:
        return []
    rot = G.affinity.rotate(A, -angle, origin=(0, 0), use_radians=False)
    x0, y0, x1, y1 = rot.bounds
    dmin = float(min_depth) if min_depth is not None else 0.6 * depth
    lo = int(change_rate) if change_rate is not None else 0
    hi = int(change_rate_max) if change_rate_max is not None else lo
    segs, n_stroke, last_rev = [], 0, False
    for y in np.arange(y0 + spacing / 2, y1, spacing):
        g = rot.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
        for piece in X._lines_of(g):
            a, c = sorted((piece.coords[0][0], piece.coords[-1][0]))
            x = a + rng.uniform(0, 0.3)
            while x < c - 0.05:
                e = min(c, x + rng.uniform(*dash))
                n = max(6, int((e - x) / 0.04))
                t = np.linspace(0, 1, n)
                k = int(rng.integers(lo, hi + 1)) if hi > 0 else 0
                if k > 0:                                        # depth changes k times along the stroke
                    knots = np.linspace(0, 1, k + 2)
                    vals = rng.uniform(dmin, depth, k + 2)
                    dz = np.interp(t, knots, vals)
                else:
                    dz = np.full(n, depth * rng.uniform(dmin / depth if depth else 0.6, 1.0))
                env = np.clip(np.minimum(t, 1 - t) / 0.15, 0, 1)
                z = -dz * np.sin(np.pi / 2 * env)                # ramp in and out like a gouge stroke
                n_stroke += 1
                if rotate_every and n_stroke % int(rotate_every) == 0:
                    z = z[::-1]                                  # turned 180 deg: the depth pattern runs the other way
                if cut_direction == "normal":
                    rev = False
                elif cut_direction == "alternate":
                    rev = not last_rev
                elif cut_direction == "random":
                    rev = bool(rng.integers(0, 2))
                else:                                            # alternate_until: every Nth the same way as the last
                    rev = last_rev if n_stroke % max(2, int(alternate_every)) == 0 else not last_rev
                last_rev = rev
                pts = np.c_[x + (e - x) * t, np.full(n, y), z]
                if rev:
                    pts = pts[::-1]
                ls = G.affinity.rotate(LineString(pts[:, :2]), angle, origin=(0, 0), use_radians=False)
                segs.append(dict(pts=np.c_[np.asarray(ls.coords), pts[:, 2]], feed=feed, plunge=plunge))
                x = e + rng.uniform(0.15, 0.45)
    return segs


# ------------------------------------------------------------------------------------------------ programs
def deep_rough_has_nothing(eff):
    """R4 (11-17, the Queen Anne leg: at the window's defaults Generate stopped at the Deep Rough - "the op made no toolpath" - and the
    Rest Rough and both finishes were never reached). The deep rough (rotary3d.rough with after = the rough bit) cuts only where the
    wood the rough bit left stands more than REST_MIN over the deep bit's own tip. A flat no smaller than the rough bit can go no lower
    than the rough bit went wherever that bit reached; and the rough bit reaches everywhere when the part's whole depth below its
    highest wood is within its reach (+ the allowance). Then the deep rough has nothing to cut: (that depth, the rough bit's reach).
    None when it may have work - it is planned as before."""
    from . import rotary3d as R3
    dr, rt = eff.get("deep_rough_tool"), eff["rough_tool"]
    if not dr or B.bit(dr)["shape"] != "flat" or B.bit(dr)["dia"] < B.bit(rt)["dia"] - 1e-9:
        return None
    Z = np.load(eff["file"], mmap_mode="r")
    span, r1 = float(Z.max() - Z.min()), float(R3.reach(rt, "nut"))
    return (span, r1) if span <= r1 + eff["allowance"] + R3.REST_MIN else None


def programs(op, eff, base, lbl):
    if op["type"] == "rotary3d":
        none = deep_rough_has_nothing(eff)                      # (after Joe's choices: workspace.effective has applied them)
        if none:                                               # R4: not planned, said in every program's Why (the tree and READ FIRST)
            from ..units import frac
            dr, rt = eff["deep_rough_tool"], eff["rough_tool"]
            eff["deep_rough_tool"] = 0                         # the same job as the Deep Rough switched off by hand
            base["why"]["deep_rough_tool"] = (
                f"SKIPPED - no Deep Rough program, and the job goes on: T{dr} would have nothing to cut. The part goes {none[0]:.3f} in "
                f"({frac(none[0])}) below its highest wood and T{rt} reaches {none[1]:.3f} in ({frac(none[1])}), so T{rt} already roughs "
                f"everything T{dr} could")
        q = lambda part, label, tool: [dict(base, id=f"{op['id']}/{part}", label=f"{lbl} {label}", tool=tool, part=part)] if tool else []
        return q("rough", "Rough", eff["rough_tool"]) + q("deeprough", "Deep Rough", eff.get("deep_rough_tool")) + \
            q("rest", "Rest Rough", eff.get("rest_tool")) + q("deep", "Deep Finish", eff.get("deep_tool")) + \
            [dict(base, id=f"{op['id']}/main", label=f"{lbl} {'Detail Finish' if eff.get('deep_tool') else 'Finish'}", tool=eff["tool"],
                  part="main")]
    if op["type"] == "turned":
        rest = [dict(base, id=f"{op['id']}/rest", label=f"{lbl} Rest Rough", tool=eff["rest_tool"], part="rest")] \
            if eff.get("rest_tool") else []
        return [dict(base, id=f"{op['id']}/rough", label=f"{lbl} Rough", tool=eff["rough_tool"], part="rough")] + rest + \
               [dict(base, id=f"{op['id']}/main", label=lbl, tool=eff["tool"], part="main")]
    if op["type"] == "dovetail_bit":
        return [dict(base, id=f"{op['id']}/slot", label=f"{lbl} Slots", tool=eff["clear_tool"], part="slot"),
                dict(base, id=f"{op['id']}/main", label=lbl, tool=eff["tool"], part="main")]
    return [dict(base, id=f"{op['id']}/main", label=lbl, tool=eff["tool"], part="main")]


# ------------------------------------------------------------------------------------------------ build
def build(p, setup, region, vecs):
    from . import toolpaths as TP
    eff, k = p["eff"], p["kind"]
    spec = dict(kind=k, stock=setup["stock"], tool=p["tool"])
    if k == "clear":
        reach = region.intersection(G.Polygon([(setup["stock"][0] - 1, setup["stock"][1] - 1), (setup["stock"][2] + 1, setup["stock"][1] - 1),
                                               (setup["stock"][2] + 1, setup["stock"][3] + 1), (setup["stock"][0] - 1, setup["stock"][3] + 1)]))
        segs = TP.pocket(reach, eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"], eff["stepover"], "raster", 0.0)
        spec.update(kind="pocket", region=region, depth=eff["depth"], uncut_limit_pct=1.0)
        return segs, spec
    if k == "halftone":
        from . import halftone as HT
        path = eff["file"] if os.path.isabs(eff["file"]) else os.path.join(setup.get("doc_dir", ""), eff["file"])
        sx, sy = setup["stock"][0], setup["stock"][1]
        segs, info = HT.halftone(path, sx + eff["x"], sy + eff["y"], eff["width"], eff["tool"], eff["max_radius"], eff["angle"], eff["spacing"],
                                 eff.get("invert", False), eff["min_radius"], eff["gamma"], eff["feed"], eff["plunge"])
        zone = G.Polygon([(sx + eff["x"], sy + eff["y"]), (sx + eff["x"] + info["width"], sy + eff["y"]),
                          (sx + eff["x"] + info["width"], sy + eff["y"] + info["height"]), (sx + eff["x"], sy + eff["y"] + info["height"])])
        spec.update(kind="band", zone=zone.buffer(eff["max_radius"] + 0.003), depth=info["deepest"] + 1e-4, info=info)
        return segs, spec
    if k == "turned":
        from . import turned as TU
        ro = setup["rotary"]
        R0 = ro["dia"] / 2.0
        P = np.asarray(eff["profile"], float)
        if p["part"] == "rough":
            rf = eff["rough_feeds"]
            segs = TU.rough(P, R0, ro["length"], eff["rough_tool"], float(rf["depth_per_pass"]), eff["allowance"],
                            rf["feed"], rf["plunge"])
        elif p["part"] == "rest":
            rf = eff["rest_feeds"]
            segs = TU.rough(P, R0, ro["length"], eff["rest_tool"], rf["depth_per_pass"], eff["allowance"], rf["feed"], rf["plunge"],
                            after=eff["rough_tool"], finish_tool=eff["tool"])
        else:
            segs, _ = TU.finish(P, R0, ro["length"], eff["tool"], eff["stepover"], eff["feed"], eff["plunge"])
        Z, x0, y0, res = TU.target(P, R0, ro["length"])
        spec.update(kind="relief", target=(Z, x0, y0, res))
        return segs, spec
    if k == "rotary3d":
        import json
        from . import rotary3d as R3
        ro = setup["rotary"]
        R = ro["dia"] / 2.0
        Z = np.load(eff["file"])
        from . import relief_cam as RC
        meta = RC.sidecar(eff["file"])                                  # Rowan 10-28: no .json, no 0.02 guess
        with open(meta, encoding="utf-8") as f:
            res_in = json.load(f).get("res_in")
        if not res_in:
            raise RC.no_resolution(meta)
        res = float(res_in)
        dy = math.pi * ro["dia"] / (Z.shape[0] - 1)
        rg = R3.ring(Z, R)
        sec = ro.get("section")
        fin = eff.get("deep_tool") or eff["tool"]
        if p["part"] == "rough":
            rf = eff["rough_feeds"]
            segs, info = R3.rough(rg, dy, R, res, eff["rough_tool"], rf["depth_per_pass"], eff["allowance"], rf["feed"], rf["plunge"], section=sec)
        elif p["part"] == "deeprough":
            rf = eff["deep_rough_feeds"]
            segs, info = R3.rough(rg, dy, R, res, eff["deep_rough_tool"], rf["depth_per_pass"], eff["allowance"], rf["feed"],
                                  rf["plunge"], section=sec, after=eff["rough_tool"], finish_tool=fin, holder="auto")
        elif p["part"] == "rest":
            rf = eff["rest_feeds"]
            segs, info = R3.rough(rg, dy, R, res, eff["rest_tool"], rf["depth_per_pass"], eff["allowance"], rf["feed"], rf["plunge"], section=sec,
                                  after=eff.get("deep_rough_tool") or eff["rough_tool"], finish_tool=eff["tool"])
        elif p["part"] == "deep":
            df = eff["deep_feeds"]
            segs, info = R3.finish(rg, dy, R, res, eff["deep_tool"], max(eff["stepover"], 0.06), df["feed"], df["plunge"], holder="auto",
                                   before=eff["rough_tool"], allowance=eff["allowance"])
        else:
            # after the deep finish, the 1/4 ball only where the 1/2 ball's surface stands off the carving (the detail, curls, coves).
            # TASK_016: with no deep finish the ball follows the ROUGHS - its come-down height must clear the wood the 1/2 flat left
            # (before: 0.08 stepover on the 4-Sided Turn leg rapided 0.0162 into it; only the Deep Finish was told)
            deep = eff.get("deep_tool") or None
            segs, info = R3.finish(rg, dy, R, res, eff["tool"], eff["stepover"], eff["feed"], eff["plunge"], after=deep,
                                   **({} if deep else dict(before=eff["rough_tool"], allowance=eff["allowance"])))
        spec.update(kind="relief", target=(Z, 0.0, 0.0, res), reach=info, setup_note=info.get("note"), design_cells="lowest")
        return segs, spec
    if k == "twist":
        from . import spiral as SP
        ro = setup["rotary"]
        R = ro["dia"] / 2.0
        passes, info = SP.plan(eff["x0"], eff["x1"], eff["starts"], eff["pitch"], eff["hand"], eff["width"], eff["depth"], eff["tool"],
                               profile=eff["profile"], r0=eff["r0"], stepover=eff["stepover"], fade_len=eff["fade"],
                               depth_per_pass=float(eff.get("depth_per_pass") or 0.125), outside_r=R if eff["profile"] else None)
        # the design on a development grid (rows = stock angles -y/R), the twisted surface below the blank
        res = 0.02
        xs = np.arange(0.0, ro["length"] + res / 2, res)
        circ = 2 * math.pi * R
        ny = int(math.ceil(circ / res)) + 1
        angs = np.degrees((-np.arange(ny) * (circ / (ny - 1)) / R) % (2 * math.pi))
        rr = SP.design(eff["x0"], eff["x1"], eff["starts"], eff["pitch"], eff["hand"], eff["width"], eff["depth"], xs, angs,
                       profile=eff["profile"], r0=eff["r0"], fade_len=eff["fade"])
        Z = np.minimum(rr - R, 0.0)
        spec.update(kind="relief", target=(Z, 0.0, 0.0, circ / (ny - 1)), twist=passes, design_cells="lowest")
        return [], spec
    if k == "dovetail_bit":
        from . import dovetails as DV
        sx, sy = setup["stock"][0], setup["stock"][1]
        T2, T10 = DV.tails_dovetail_bit(eff["layout"], eff["tail_t"], eff["feed"], eff["plunge"], 100.0, 15.0, 0.125, sx, sy)
        lay = eff["layout"]
        L, t = lay["tail_len"], lay["tan"]
        if p["part"] == "slot":
            segs = T2
            zone = G.unary_union([G.LineString(s["pts"][:, :2]).buffer(B.bit(2)["dia"] / 2 + 0.003) for s in T2])
            spec.update(kind="band", zone=zone, depth=L)
        else:
            segs = T10
            # the heightfield sees the dovetail bit as a 1/2 column (it cannot see an undercut): judge it against the sockets' widest
            # outline - the baseline - which is exactly what the column sweeps
            zone = G.unary_union([G.LineString(s["pts"][:, :2]).buffer(DV.DOVETAIL_BIT_R + 0.003) for s in T10])
            spec.update(kind="band", zone=zone, depth=L)
        return segs, spec
    raise ValueError(k)
