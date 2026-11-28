"""The vector CAM workspace (M3) - the same rules as the M2 CAM workspace (cozy/cam/workspace.py), for vector jobs and nested sheets:

  HELPER  every op gets its bit, feeds, depth per pass, side, direction, tabs ... from the decision helper, each with a WHY line
  JOE     vector_set() stores Joe's choice in the recipe (versioned + logged); it always wins and is remembered
  LIGHTS  green = generated from the CURRENT recipe + choices (inputs hash), file sha unchanged, own audit PASS and CozyCheck PASS;
          yellow = never generated / stale / file changed; red = generated and failed
  ORDER   one piece at a time: a program is generated only when every program before it is green; publish needs all green
  NEVER   the REMOVABLE_USB_DRIVE or the Masso (publish goes to a River folder through cozy.publish, which refuses removable drives)

A PLAN is a list of setups (one zero each); each setup has programs (one bit each, one file each). A vector job is one setup; a nested
job is one setup per sheet (cozy/nest)."""
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time

import numpy as np

from ..post.masso import program_name
from ..post import redline as _RL
from .. import safefile as SF  # T3d: the one safe save for every shared file
from .. import rundate as _RD
from ..units import frac_in as _frac_in
from . import bits as B
from . import geom as G
from . import job as J
from . import program as PG
from . import sim
from . import toolpaths as TP

GEN_VERSION = "cozy-vector-1"
CAM3D_SAFETY_VERSION = "plunge-safety-1"
TABS_CHECK_VERSION = "tabs-hold-4"            # T1 11-17-2026: a cut-out with tabs made green before the tab check is checked again
#                                               (T1b: -2, nested parts, the least tab height, on-the-line cuts;
#                                                T1c: -3, parts on one ring, a part inside a hole;
#                                                W409: -4, through cut-out whose tabs run together / not cut free)
# RV (11-17): the version of the ROTARY checks (cozy/cam/cozycheck_m4.run_rotary, the own audit and CozyCheck M4) - part of what makes a
# rotary program current (_inputs_hash), as CAM3D_SAFETY_VERSION is for 3D programs, so a program checked by other rotary checks goes
# STALE and Publish refuses it until it is generated again. Bump it with every change that can change a rotary verdict.
#   (none) bb7c9f29: Masso words, rapids into wood, the core, the gouge.   rotary-check-2: + R2 bit load / plunges, R3 table turns (the
#   first drafts, R1 to R4).   rotary-check-3: R2b - the load measured on exact sections, a cut AT the limit allowed, plunges in steps /
#   steep / while the table turns.   rotary-check-4: RF - what each check did is kept with the program (its READ FIRST says it).
#   rotary-check-5: R3 follow-up - a turn with a hair of X / Z travel is tested as a turn; a rapid turn is said by its deepest place.
#   rotary-check-6: R2c-1 - no made-up figure: a bit with no load limit refused, no silent plunge limit, one bit per program.
#   rotary-check-7: R2d - every T word read; a job's table read with string keys and refused when it raises; the core radius said.
#   rotary-check-8: TASK_004 - a program is not blamed for wood an EARLIER OP took (a Twist after a Turned Profile): run_rotary's `met`.
#   rotary-check-9: W428 + M4 chaining - run_rotary checks clamp / screw-head keep-outs; same-side initial_from loaded cleanly.
ROTARY_CHECK_VERSION = "rotary-check-9"
# R2d: the check's own source as each version was made. A change to the rotary check's code (cozy/cam/cozycheck_m4.py, the core and job
# _generate_rotary hands it, the bit library's limits) changes rotary_check_fingerprint(); tests/test_rotary_r2d.py asserts the
# fingerprint of the code is the one recorded for ROTARY_CHECK_VERSION - so the check cannot change without the version (and every
# program it judged going stale), and the version cannot be put back without the code.
ROTARY_CHECK_SOURCES = {"rotary-check-7": "76f5a9000f89ee91", "rotary-check-8": "60e57044facc51b0", "rotary-check-9": "a7fdb0ce7b09be90"}   # (as rotary_check_fingerprint() gives them)


def rotary_check_fingerprint():
    """sha256 (16 hex) of what decides a rotary verdict: cozy/cam/cozycheck_m4.py whole, _generate_rotary, the bit library's limits"""
    import inspect
    from ..cam import cozycheck_m4 as _CC4
    with open(inspect.getsourcefile(_CC4), encoding="utf-8") as fh:
        text = fh.read().replace("\r\n", "\n")
    text += inspect.getsource(_generate_rotary).replace("\r\n", "\n")
    text += repr(sorted(B.LOAD_LIMIT.items())) + repr(sorted(B.PECK_MAX.items()))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
_LOCKS, _GUARD = {}, threading.Lock()
EDITABLE = {
    "profile": {"tool", "feed", "plunge", "depth_per_pass", "depth", "side", "direction", "tabs", "tab_height", "tab_width", "ramp",
                "tab_width_is_wood"},
    "pocket": {"tool", "feed", "plunge", "depth_per_pass", "depth", "stepover", "strategy", "angle"},
    "drill": {"tool", "plunge", "depth", "depth_per_pass"},
    "vcarve": {"tool", "feed", "plunge", "max_depth", "depth_per_pass", "flat_tool"},
    "engrave": {"tool", "feed", "plunge", "depth", "depth_per_pass"},
    "chamfer": {"tool", "feed", "plunge", "width", "depth_per_pass", "angle", "stepover", "side"},
    "dado": {"tool", "feed", "plunge", "depth", "depth_per_pass"},
    "fluting": {"tool", "feed", "plunge", "depth", "depth_per_pass", "ramp"},
    "prism": {"tool", "feed", "plunge", "max_depth"},
    "texture": {"tool", "feed", "plunge", "depth", "spacing", "angle", "seed"},
    "moulding": {"tool", "feed", "plunge", "step_across", "depth_per_pass"},
    "inlay": {"tool", "feed", "plunge", "female_depth", "start_depth", "glue_gap", "flat_tool"},
    "relief": {"tool", "rough_tool", "detail_tool", "feed", "plunge", "angle", "stepover", "detail_stepover", "allowance", "depth_per_pass",
               "cross", "detail_objects", "fine_tool", "fine_stepover", "fine_objects"},
}
EDITABLE["pocket"] = EDITABLE["pocket"] | {"rest_tool"}
EDITABLE["texture"] = EDITABLE["texture"] | {"min_depth", "change_rate", "change_rate_max", "cut_direction", "alternate_every", "rotate_every"}
EDITABLE.update({                             # 10-19 gadgets batch 2 (cozy/vector/gadgets_ops.py)
    "clear": {"tool", "feed", "plunge", "depth_per_pass", "depth", "stepover"},
    "halftone": {"tool", "feed", "plunge", "max_radius", "angle", "spacing", "min_radius", "gamma"},
    "turned": {"tool", "rough_tool", "rest_tool", "feed", "plunge", "depth_per_pass", "stepover", "allowance"},
    "rotary3d": {"tool", "rough_tool", "rest_tool", "deep_rough_tool", "deep_tool", "feed", "plunge", "depth_per_pass", "stepover", "allowance"},
    "twist": {"tool", "feed", "plunge", "depth_per_pass", "stepover"},
    "dovetail_bit": {"feed", "plunge"},
    "sliding_dovetail": {"feed", "plunge"},       # 10-23 the Sliding Dovetail joint (cozy/vector/sliding_dovetail.py)
    "four_turn": {"tool", "rough_tool", "feed", "plunge", "depth_per_pass", "stepover", "allowance", "angle", "end_block", "overlap", "sprue"},
})
TEXT_FIELDS = {"side": ("outside", "inside", "on"), "direction": ("climb", "conventional"), "strategy": ("offset", "raster"),
               "half": ("female", "male"), "cut_direction": ("normal", "alternate", "random", "alternate_until")}
from . import cam_ops as _CO, dressups as _DR    # noqa: E402  (checklist D 10-20: 3D strategies, adaptive, face, bore, photo V, custom NC, dressups)
EDITABLE.update(_CO.EDITABLE)
from . import cam2d_more as _C2    # noqa: E402  (CAM full coverage batch 3 10-20: slot, stock to leave, last pass, pocket ramp, drill cycles)
for _k, _v in _C2.EDITABLE_MORE.items():
    EDITABLE[_k] = EDITABLE[_k] | _v
EDITABLE["merged"] = set()
TEXT_FIELDS.update(_CO.TEXT_FIELDS)
TEXT_FIELDS["cycle"] = _C2.CYCLES
# lengths Joe types on a choice, and a stepover typed as a fraction (a share of the bit, or inches apart on a finish).
# An angle, a feed, a plunge, gamma, and a ramp angle stay numbers.
_LENGTHS = {"depth_per_pass", "depth", "tab_height", "tab_width", "ramp", "width", "max_depth", "spacing", "step_across",
            "female_depth", "start_depth", "glue_gap", "allowance", "detail_stepover", "fine_stepover", "max_radius",
            "min_radius", "min_depth", "center_x", "center_y", "stepdown", "cut_depth", "step", "last_pass", "stepover",
            "end_block", "overlap", "sprue"}
V_OPS = ("vcarve", "prism", "inlay")          # (a chamfer may also be a FLAT bit stepped down the bevel - the Chamfer gadget's way)



def _need(op, key, msg):
    """an op's own input the helper cannot choose (found by the full UI walk 10-19: a missing one was a bare KeyError)"""
    v = op.get(key)
    if v is None or v == "" or v == []:
        raise ValueError(f"{op.get('id', 'the op')}: {msg}")
    return v


def _size(v):
    """a length the window or a caller typed: 1/4, 3/8, 1-1/2, 0.25, or a number already"""
    from ..units import parse
    return parse(v)


def _switch(v, name):
    """a yes / no setting, read strictly: nothing or false is OFF, true is ON, the text "false" never turns it on, and a value it does
    not know is refused (T2 11-17-2026: tab_width_is_wood)"""
    if v is None or isinstance(v, bool):
        return bool(v)
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    if isinstance(v, str) and v.strip().lower() in ("true", "yes", "on", "1"):
        return True
    if isinstance(v, str) and v.strip().lower() in ("false", "no", "off", "0", ""):
        return False
    raise ValueError(f"{name} must be true or false (got {v!r})")


def _sliding_recipe_check(op):
    """New geometry cannot fall back to a legacy through-joint recipe with missing dimensions."""
    if not (op.get("variant") or op.get("stopped") or op.get("tapered")):
        return
    for key in ("start", "stop", "taper", "run_length", "fit", "stopped", "tapered", "front_high"):
        if key not in op:
            raise ValueError(f"{op.get('id', 'sliding dovetail')}: new-variant recipe is missing {key}; Send the design again")
    if op.get("variant") != 1:
        raise ValueError(f"{op.get('id', 'sliding dovetail')}: unsupported sliding dovetail recipe version; Send the design again")
    for key in ("start", "stop", "taper", "run_length", "fit"):
        try:
            n = _size(op[key])
        except (TypeError, ValueError):
            n = None
        if n is None or not math.isfinite(n):
            raise ValueError(f"{op.get('id', 'sliding dovetail')}: {key} must be finite inches")

def doc_lock(doc):
    with _GUARD:
        return _LOCKS.setdefault(doc, threading.RLock())


def _h(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


class NothingToCut(ValueError):
    """TASK_017 (TT121): an AUTO-ADDED program that finds no wood left for it (a rest rough after a rough that already cleared every
    valley). _generate records it as SKIPPED - green, no file, said why - and the job goes on; any other empty op is still an error."""


def _file_hash(p):
    if not p or not os.path.exists(p):
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]


def _refuse_past_reach(tool, asked, bit):
    """A flat or ball cut stays inside the length this bit can go. A reduced neck is judged by its reach. A V cone is judged apart from this."""
    if asked is None:
        return
    limit = float(bit.get("reach") or bit["flute"])
    if float(asked) <= limit + 1e-9:
        return
    if limit > bit["flute"] + 1e-9:
        raise ValueError(f"T{tool}: {float(asked)} deep is past the {limit} in T{tool} can reach ({bit['source']})")
    raise ValueError(f"T{tool}: {float(asked)} deep is past the {bit['flute']} in flute ({bit['source']})")


def _refuse_board_beside(cozy, doc, s, p, segs):
    """Wood the cutter meets beside the line stays inside the flute.
    A long neck does not clear a wall inside the cutter radius, so this is the flute, not the reach.
    The neighborhood is a circle the size of the cutter. A step the cutter does not reach still cuts."""
    if not s.get("surface") or s.get("rotary"):
        return
    from scipy.spatial import cKDTree
    from . import probegrid as PGR
    surf = PGR.load(cozy, doc, s["surface"])
    bit = B.bit(int(p["tool"]))
    limit = float(bit["flute"])
    radius = float(bit["dia"]) / 2.0
    chunks = []
    for sg in segs:
        raw = sg.get("pts")
        if raw is None:
            continue
        pts = np.asarray(raw, float)
        if pts.ndim != 2 or len(pts) == 0:
            continue
        chunks.append(pts[:, :3])
    if not chunks:
        return
    drawn = np.vstack(chunks)
    surf_z = np.asarray(surf(drawn[:, 0], drawn[:, 1]), float).ravel()
    xs = [drawn[:, 0]]
    ys = [drawn[:, 1]]
    zs = [drawn[:, 2] + surf_z]
    # The writer splits a long line and lifts each piece by the board under it. A step between the stored
    # points is still on that cut. Sample the posted line, at the height the machine will be.
    msegs, _, hi = PGR.map_segs(segs, surf)
    for sg in msegs:
        raw = sg.get("pts")
        if raw is None:
            continue
        pts = np.asarray(raw, float)
        if pts.ndim != 2 or len(pts) < 2:
            continue
        for a, b in zip(pts[:-1], pts[1:]):
            dist = math.hypot(float(b[0] - a[0]), float(b[1] - a[1]))
            if dist < 1e-6:
                continue
            n = max(2, int(math.ceil(dist / 0.02)) + 1)
            t = np.linspace(0.0, 1.0, n)
            xs.append(a[0] + (b[0] - a[0]) * t)
            ys.append(a[1] + (b[1] - a[1]) * t)
            zs.append(a[2] + (b[2] - a[2]) * t)
    # A short hop is a rapid at the clearance height, in a straight line. The surface is not added to that
    # rapid. A ridge between two cuts can stand past the flute while neither cut touches it.
    clear = PG.CLEAR + max(0.0, float(hi))
    safe = PG.SAFE + max(0.0, float(hi))
    pos = None
    for sg in segs:
        raw = sg.get("pts")
        if raw is None:
            continue
        pts = np.asarray(raw, float)
        if pts.ndim != 2 or len(pts) == 0:
            continue
        x, y = float(pts[0, 0]), float(pts[0, 1])
        if pos is not None:
            dist = math.hypot(x - pos[0], y - pos[1])
            if dist >= 1e-6:
                zhop = safe if dist >= PG.HOP else clear
                n = max(2, int(math.ceil(dist / 0.02)) + 1)
                t = np.linspace(0.0, 1.0, n)
                xs.append(pos[0] + (x - pos[0]) * t)
                ys.append(pos[1] + (y - pos[1]) * t)
                zs.append(np.full(n, zhop))
        pos = (float(pts[-1, 0]), float(pts[-1, 1]))
    xy = np.column_stack([np.concatenate(xs), np.concatenate(ys)])
    tip = np.concatenate(zs)
    groups = cKDTree(surf.P[:, :2]).query_ball_point(xy, radius + 1e-9)
    worst = 0.0
    for z, ix in zip(tip, groups):
        if len(ix) == 0:
            continue
        gap = float(surf.P[ix, 2].max()) - float(z)
        if gap > worst:
            worst = gap
    if worst > limit + 1e-9:
        raise ValueError(f"T{int(p['tool'])}: the board beside this cut stands {worst:.3f} above the tip, "
                         f"past the {limit:g} in flute ({bit['source']})")


def _project_surface_below(cozy, recipe, vectors, eff, room):
    """How far below the blank top the surface under a projected line sits. The groove is cut below that.
    A raw sample that still fits in `room` is enough, because the bit rides at or above the surface. When that
    sample is already past the flute, the drop-cutter decides, so a valley the bit cannot enter is not counted.
    A V line is not asked: its cone is judged on the groove, and a curve in the bottom of a bowl still cuts."""
    try:
        f = eff.get("file")
        if not f:
            return 0.0
        path = _CO.model_path(cozy, recipe, f)
        if not os.path.exists(path):
            return 0.0
        from . import relief_cam as RC
        st = recipe.get("stock") or {}
        Z, x0, y0, res = RC.load(path, float(st.get("x") or 0.0) + float(eff.get("x") or 0.0),
                                 float(st.get("y") or 0.0) + float(eff.get("y") or 0.0), eff.get("depth"))
        if eff.get("depth_limit"):
            Z = np.maximum(Z, -float(eff["depth_limit"]))
        step = max(float(res), 1e-3)
        pts = []
        for v in vectors:
            p = np.asarray(v.get("pts") or [], float)
            if len(p) < 2:
                continue
            xy = p[:, :2]
            # A closed curve is cut back to its first point. That side is stored once.
            if v.get("closed") and not np.allclose(xy[0], xy[-1]):
                xy = np.vstack([xy, xy[:1]])
            for a, bseg in zip(xy[:-1], xy[1:]):
                n = max(1, int(math.ceil(float(np.hypot(*(bseg - a))) / step)))
                t = np.linspace(0.0, 1.0, n + 1)
                pts.append(a + (bseg - a) * t[:, None])
        if not pts:
            return 0.0
        back = np.vstack(pts)
        below = max(0.0, -float(np.min(RC._safe_sample(Z, x0, y0, res, back[:, 0], back[:, 1]))))
        if below <= room + 1e-9:
            return below
        tip = RC.drop(Z, res, int(eff["tool"]))
        return max(0.0, -float(np.min(RC._safe_sample(tip, x0, y0, res, back[:, 0], back[:, 1]))))
    except (OSError, ValueError, TypeError, KeyError):
        return 0.0


def _relief_tip_below(cozy, recipe, eff, tool, allow):
    """How deep this bit's tip is asked to go on a relief. The file is read the same way the cut is built.
    A flat floor is that floor. A valley the bit cannot enter is the drop-cutter, not the raw bottom.
    None means the file could not be read."""
    try:
        f = eff.get("file")
        if not f:
            return None
        path = f if os.path.isabs(str(f)) else os.path.join(cozy.store.dir(recipe["name"]), f)
        if not os.path.exists(path):
            return None
        from . import relief_cam as RC
        Z, _, _, res = RC.load(path, 0.0, 0.0, eff.get("depth"))
        tip = RC.drop(Z + float(allow), res, int(tool))
        r = B.bit(int(tool))["dia"] / 2.0
        n = int(math.ceil((r + float(res)) / float(res)))
        core = tip[n:-n or None, n:-n or None] if tip.shape[0] > 2 * n and tip.shape[1] > 2 * n else tip
        if core.size == 0:
            core = tip
        return max(0.0, -float(np.min(core)))
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _finish_tip_below(cozy, recipe, vectors, eff, extra, limit):
    """How deep a finish tip goes when stock to leave is negative. The file is read the same way the cut is built.
    A flat floor is that floor plus the extra. A valley the bit cannot enter is the drop-cutter, not the raw bottom.
    None means the file could not be read, so the model depth still applies."""
    try:
        f = eff.get("file")
        if not f:
            return None
        path = _CO.model_path(cozy, recipe, f)
        if not os.path.exists(path):
            return None
        from . import relief_cam as RC
        st = recipe.get("stock") or {}
        Z, x0, y0, res = RC.load(path, float(st.get("x") or 0.0) + float(eff.get("x") or 0.0),
                                 float(st.get("y") or 0.0) + float(eff.get("y") or 0.0), eff.get("depth"))
        if eff.get("depth_limit"):
            Z = np.maximum(Z, -float(eff["depth_limit"]))
        region = G.regions(vectors)
        if region is not None and not region.is_empty:
            from shapely import contains_xy
            ny, nx = Z.shape
            X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
            inside = contains_xy(region, X, Y)
            if np.any(inside):
                Z = np.where(inside, Z, 0.0)
        below = max(0.0, -float(np.min(Z)))
        if below + extra <= limit + 1e-9:
            return below + extra
        tip = RC.drop(Z - float(extra), res, int(eff["tool"]))
        return max(0.0, -float(np.min(tip)))
    except (OSError, ValueError, TypeError, KeyError):
        return None


# ------------------------------------------------------------------------------------------------ the decision helper
def helper_op(cozy, recipe, op, vectors):
    """the effective settings of one op: helper choices + Why lines, then Joe's overrides (they win)"""
    T = float(recipe["stock"]["t"])
    mat = recipe.get("material", "pine")
    t = op["type"]
    why = {}
    eff = dict(type=t, label=op.get("label", t))
    closed = [v for v in vectors if v.get("closed")]
    region = G.regions(vectors)
    if t == "profile":
        raw = op.get("depth")
        through = raw in (None, "") or _size(raw) >= T
        eff["depth"] = round(T + 0.035, 4) if through else _size(raw)
        if op.get("tool"):
            eff["tool"] = int(op["tool"])
            why["tool"] = f"asked for T{eff['tool']}"
        elif through:
            if eff["depth"] <= B.reach(5) + 1e-6:
                eff["tool"] = 5
                why["tool"] = "T5 1/4 compression: a through cut-out - clean top AND bottom edge in pine (shop cut-out bit)"
            else:
                eff["tool"] = 1
                why["tool"] = (f"T1 1/2 compression (3 in flute): through cut {_frac_in(eff['depth'])} is deeper than T5's 1 in flute "
                               "- clean top AND bottom edge on thick stock")
        else:
            if eff["depth"] <= B.reach(2) + 1e-6:
                eff["tool"] = 2
                why["tool"] = "T2 1/4 upcut: a part-depth profile, chips lift out"
            elif eff["depth"] <= B.reach(3) + 1e-6:
                eff["tool"] = 3
                why["tool"] = f"T3 1/4 upcut (2 in flute): profile {_frac_in(eff['depth'])} deep is past T2's 1 in flute"
            else:
                eff["tool"] = 1
                why["tool"] = f"T1 1/2 compression (3 in flute): profile {_frac_in(eff['depth'])} deep is past T3's 2 in flute"
        why["depth"] = (f"through: stock {_frac_in(T)} + 0.035 in into the spoilboard so the part comes free (the floor CozyCheck allows)" if through
                        else f"depth {_frac_in(eff['depth'])} (drawn)")
        eff["side"] = op.get("side", "outside")
        why["side"] = {"outside": "outside the line: the part keeps its drawn size", "inside": "inside the line: the hole keeps its drawn size",
                       "on": "on the line"}[eff["side"]]
        eff["direction"] = op.get("direction", "climb")
        why["direction"] = "climb (kept edge on the bit's right, M3): cleaner pine edge, less tear-out" if eff["direction"] == "climb" else "conventional"
        cut_out = through and eff["side"] == "outside"
        eff["tabs"] = int(op.get("tabs", 4 if cut_out else 0))
        eff["tab_height"] = _size(op.get("tab_height", 0.125))
        eff["tab_width"] = _size(op.get("tab_width", 0.375))
        why["tabs"] = (f"{eff['tabs']} tabs {_frac_in(eff['tab_width'])} wide x {_frac_in(eff['tab_height'])} of wood hold the part on the last passes (shop: 4 tabs on the door panel)"
                       if eff["tabs"] else "no tabs (not a through cut-out)")
        eff["ramp"] = _size(op.get("ramp", 1.0))
        why["ramp"] = f"ramp down along {_frac_in(eff['ramp'])} of the path instead of plunging: no plunge mark on the edge" if eff["ramp"] else "plunge"
        f, src = B.feeds(cozy.shop, eff["tool"], "profile", mat)
    elif t == "pocket":
        eff["depth"] = _size(_need(op, "depth", "a pocket needs its depth (3/16, 1/4 ...)"))
        why["depth"] = f"pocket depth {_frac_in(eff['depth'])} (drawn)"
        if eff["depth"] >= T:
            raise ValueError(f"{op['id']}: a pocket {_frac_in(eff['depth'])} deep in {_frac_in(T)} stock goes through - use a profile")
        if op.get("tool"):
            eff["tool"] = int(op["tool"])
            why["tool"] = f"asked for T{eff['tool']}"
        elif eff["depth"] <= B.reach(2) + 1e-6:
            eff["tool"] = 2
            why["tool"] = "T2 1/4 upcut: the shop pocket bit (chips lift out of the pocket)"
        elif eff["depth"] <= B.reach(3) + 1e-6:
            eff["tool"] = 3
            why["tool"] = f"T3 1/4 upcut (2 in flute): pocket {_frac_in(eff['depth'])} deep is past T2's 1 in flute"
        else:
            eff["tool"] = 1
            why["tool"] = f"T1 1/2 compression (3 in flute): pocket {_frac_in(eff['depth'])} deep is past T3's 2 in flute"
        eff["strategy"] = op.get("strategy", "offset")
        eff["angle"] = float(op.get("angle", 0.0))
        why["strategy"] = ("offset rings from the centre out, linked inside the pocket: the wall is cut last and climb" if eff["strategy"] == "offset"
                           else f"raster lines at {eff['angle']} deg, zig-zag BOTH directions (Joe 10-11), then one ring round the wall")
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
    elif t == "dado":
        from shapely.geometry import box as _box
        short = min(min(P.bounds[2] - P.bounds[0], P.bounds[3] - P.bounds[1]) for P in G.polys(region)) if not region.is_empty else 0.0
        if short <= 0:
            raise ValueError(f"{op['id']}: a dado needs closed rectangles")
        fits = [n for n in (1, 2, 4) if abs(B.bit(n)["dia"] - short) <= 0.005]
        eff["tool"] = int(op.get("tool") or (fits[0] if fits else (1 if short >= 0.5 else 2)))
        bd = B.bit(eff["tool"])["dia"]
        why["tool"] = (f"T{eff['tool']} {_frac_in(bd)}: exactly the dado's width ({_frac_in(short)}) - one centre-line pass per level" if abs(bd - short) <= 0.005
                       else f"T{eff['tool']} {_frac_in(bd)}: the dado ({_frac_in(short)} wide) is pocketed" if not op.get("tool") else f"asked for T{eff['tool']}")
        eff["depth"] = _size(_need(op, "depth", "a dado needs its depth (1/4, 3/8 ...)"))
        why["depth"] = f"dado depth {_frac_in(eff['depth'])} (drawn)"
        if eff["depth"] >= T:
            raise ValueError(f"{op['id']}: a dado {_frac_in(eff['depth'])} deep in {_frac_in(T)} stock goes through")
        f, src = B.feeds(cozy.shop, eff["tool"], "pocket", mat)
        f = dict(f, depth_per_pass=min(float(f.get("depth_per_pass") or 0.125), 0.125), feed=min(float(f["feed"]), 100.0))
        src = f"{src}; channels 1/8 per pass at 100 IPM (Joe 10-14)"
    elif t == "drill":
        eff["tool"] = int(op.get("tool") or 2)
        why["tool"] = "T2 1/4: holes drawn at 1/4 are drilled straight (peck)" if not op.get("tool") else f"asked for T{eff['tool']}"
        raw = op.get("depth")
        through = raw in (None, "") or _size(raw) >= T
        eff["depth"] = round(T + 0.035, 4) if through else _size(raw)
        why["depth"] = f"through + 0.035 in (stock {_frac_in(T)})" if through else f"asked for {_frac_in(eff['depth'])}"
        f, src = B.feeds(cozy.shop, eff["tool"], "drill", mat)
    elif t == "vcarve":
        eff["tool"] = int(op.get("tool") or 25)
        b = B.bit(eff["tool"])
        why["tool"] = (f"T25 90 deg V: the V-bit whose angle is CONFIRMED (shank marking 1/4 x 2 x 90); the fully specified Whiteside 1541 is library "
                       f"#101 and the Masso takes T1-T100 only" if not op.get("tool") else f"asked for T{eff['tool']}")
        centre = region.is_empty and any(not v.get("closed") and len(v.get("pts", [])) >= 2 for v in vectors)
        if centre:
            # a centre-line font has no outline for the cone to meet. Follow the stroke, the same groove an engrave cuts.
            raw = op.get("max_depth")
            eff["max_depth"] = _size(raw) if raw not in (None, "") else 0.0625
            if eff["max_depth"] > b["flute"] + 1e-9:
                raise ValueError(f"T{eff['tool']}: {eff['max_depth']} deep is past the {b['flute']} in of the cone we know ({b['source']})")
            wide = B.v_width_at_depth(eff["tool"], eff["max_depth"])
            why["max_depth"] = (f"centre-line letters: the V follows the stroke {eff['max_depth']} deep ({wide:.3f} wide)"
                                if raw not in (None, "") else
                                f"centre-line letters have no outline, so the V follows the stroke 1/16 deep ({wide:.3f} wide). "
                                f"Type a depth to go deeper, up to the {b['flute']} in cone we know")
        else:
            eff["max_depth"] = _size(op.get("max_depth", b["flute"]))
            why["max_depth"] = (f"{eff['max_depth']} = the deepest the {b['angle']:.0f} deg cone is KNOWN ({b['source']}); wider strokes are flat-bottomed"
                                if not op.get("max_depth") else f"asked for {eff['max_depth']}")
        has_flats = (not centre) and not G.offset(region, -(eff["max_depth"] * math.tan(math.radians(b["angle"] / 2.0)) + 0.0625)).is_empty   # floors a 1/8 bit fits
        eff["flat_tool"] = int(op["flat_tool"]) if op.get("flat_tool") else (4 if has_flats else None)
        ov = recipe.get("cam", {}).get("overrides", {}).get(op["id"], {})
        ft = int(ov.get("flat_tool") or eff["flat_tool"] or 0)
        if ft:
            ff, fsrc = B.feeds(cozy.shop, ft, "pocket", mat)
            eff["flat_feeds"] = {k: v for k, v in ff.items() if v is not None}
            why["flat_feeds"] = f"flat floor pocket: {fsrc}"
        why["flat_tool"] = ((f"the strokes are wider than the V reaches at {eff['max_depth']} deep, so their floors are flat: T{eff['flat_tool']} "
                             f"({B.bit(eff['flat_tool'])['label']}, downcut = clean top edge) clears them first, the V-bit cuts the walls")
                            if eff["flat_tool"] and not op.get("flat_tool") else f"asked for T{eff['flat_tool']} on the flat floors" if eff["flat_tool"]
                            else "no flat floors: every stroke is carved by the V alone")
        f, src = B.feeds(cozy.shop, eff["tool"], "vcarve", mat)
    elif t == "engrave":
        eff["tool"] = int(op.get("tool") or 25)
        why["tool"] = "T25 90 deg V: single-line engraving" if not op.get("tool") else f"asked for T{eff['tool']}"
        eff["depth"] = _size(op.get("depth", 0.0625))
        why["depth"] = f"{eff['depth']} deep = a {B.v_width_at_depth(eff['tool'], eff['depth']) if B.bit(eff['tool'])['shape'] == 'v' else B.bit(eff['tool'])['dia']:.3f} in line"
        f, src = B.feeds(cozy.shop, eff["tool"], "engrave", mat)
    elif t in ("chamfer", "prism", "inlay"):
        eff["tool"] = int(op.get("tool") or 25)
        b = B.bit(eff["tool"])
        why["tool"] = ("T25 90 deg V: the V-bit whose angle is CONFIRMED (shank marking 1/4 x 2 x 90)" if not op.get("tool") else f"asked for T{eff['tool']}")
        if t == "chamfer":
            eff["width"] = _size(op.get("width", 0.0625))
            if b["shape"] == "flat":                              # no chamfer bit needed: a flat bit stepped down the bevel
                eff["method"] = "stepped"
                eff["angle"] = float(op.get("angle", 45.0))
                eff["side"] = op.get("side", "outside")
                why["tool"] = (f"T{eff['tool']} FLAT {B.bit(eff['tool'])['label']}: the bevel is cut as small z-steps, no chamfer bit needed "
                               "(what the VCarve Chamfer gadget does)")
                why["width"] = (f"a {eff['width']} in bevel at {eff['angle']:g} deg on the {eff['side']} top edge, "
                                f"{eff['width'] * math.tan(math.radians(eff['angle'])):.4f} deep")
            else:
                why["width"] = f"a {eff['width']} in bevel on the top edge (tip on the outline, {eff['width'] / math.tan(math.radians(b['angle'] / 2)):.4f} deep)"
        elif t == "prism":
            raw = op.get("max_depth")
            eff["max_depth"] = _size(raw) if raw not in (None, "") else b["flute"]
            why["max_depth"] = (f"a full V to the centre, no deeper than {eff['max_depth']} (the cone we know; wide shapes stop there flat); "
                                f"rings 0.03 apart so each pass shaves only a sliver" if raw in (None, "") else
                                f"asked for {eff['max_depth']} (wide shapes stop there flat); rings 0.03 apart so each pass shaves only a sliver")
        else:
            eff["half"] = op.get("half", "female")
            eff["female_depth"] = _size(op.get("female_depth", 0.08))
            eff["start_depth"] = _size(op.get("start_depth", 0.04))
            eff["glue_gap"] = _size(op.get("glue_gap", 0.02))
            why["half"] = ("FEMALE: the pocket in the base board (V-carved, flat floors by T4)" if eff["half"] == "female" else
                           "MALE: the plug board - the design MIRRORED, its background V-carved so the plug drops into the pocket face down")
            why["female_depth"] = (f"pocket {eff['female_depth']} deep; male start {eff['start_depth']}, glue gap {eff['glue_gap']} "
                                   "(all inside the 0.125 in of T25's cone we know)")
        has_flats = t == "inlay" and not G.offset(region, -(0.125 * math.tan(math.radians(b["angle"] / 2.0)) + 0.0625)).is_empty
        eff["flat_tool"] = int(op["flat_tool"]) if op.get("flat_tool") else (4 if (t == "inlay" and (has_flats or eff.get("half") == "male"
                                                                                                    or op.get("curved"))) else None)
        if eff["flat_tool"]:
            ff, fsrc = B.feeds(cozy.shop, eff["flat_tool"], "pocket", mat)
            eff["flat_feeds"] = {k: v for k, v in ff.items() if v is not None}
            why["flat_tool"] = f"flat floors by T{eff['flat_tool']} ({fsrc})"
        if t == "inlay" and op.get("curved"):                  # Joe 10-20: the CURVED V-inlay (cozy/vector/curved_inlay.py)
            from . import curved_inlay as CI
            CI.helper(cozy, recipe, op, eff, why, region)
        f, src = B.feeds(cozy.shop, eff["tool"], "profile" if eff.get("method") == "stepped" else "vcarve", mat)
    elif t in ("fluting", "texture"):
        eff["tool"] = int(op.get("tool") or (7 if t == "fluting" else 25))
        if op.get("tool"):
            why["tool"] = f"asked for T{eff['tool']}"
        else:
            why["tool"] = "T7 1/4 ball: round-bottom flutes" if eff["tool"] == 7 else f"T{eff['tool']} {B.bit(eff['tool'])['label']}: gouge-like strokes"
        eff["depth"] = _size(op.get("depth", 0.125 if t == "fluting" else 0.04))
        why["depth"] = f"{eff['depth']} deep"
        if t == "fluting":
            eff["ramp"] = _size(op.get("ramp", 0.75))
            why["ramp"] = f"ramps in and out over {eff['ramp']} in at both ends (tapered flute ends, no plunge marks)"
        else:
            eff["spacing"] = _size(op.get("spacing", 0.15))
            eff["angle"] = float(op.get("angle", 0.0))
            eff["seed"] = int(op.get("seed", 7))
            why["spacing"] = f"strokes {eff['spacing']} apart at {eff['angle']} deg, random lengths/depths from seed {eff['seed']} (repeatable)"
            from . import gadgets_ops as GO
            GO.texture_options(op, eff, why)
        f, src = B.feeds(cozy.shop, eff["tool"], "engrave", mat)
    elif t == "relief":
        eff["file"], eff["x"], eff["y"] = op["file"], _size(op.get("x", 0)), _size(op.get("y", 0))
        eff["depth"] = _size(op["depth"]) if op.get("depth") is not None else None
        try:                                                  # measure depth FIRST so deep reliefs / 4-Turn legs auto-select long-reach bits
            zf = np.load(op["file"] if os.path.isabs(op["file"]) else cozy.store.p(recipe["name"], *op["file"].split("/")))
            deep = _size(op["depth"]) if op.get("depth") is not None else float(zf.max() - zf.min())
        except Exception:
            deep = float(eff["depth"] or 1.0)
        _st = recipe.get("stock") or {}
        _area = float(_st.get("w") or 0) * float(_st.get("h") or 0)
        # Auto-pick long-reach finish ball (T29, 4-1/2 in reach) when relief / 4-Turn depth exceeds T7's 1-1/8 in flute
        if op.get("tool"):
            eff["tool"] = int(op["tool"])
            why["tool"] = f"asked for T{eff['tool']}"
        elif deep > B.reach(7) + 1e-6:
            eff["tool"] = 29
            why["tool"] = f"T29 1/2 long-reach ball (4-1/2 in reach) auto-selected for {deep:.3f} in deep carving (past T7 1-1/8 in flute)"
        else:
            eff["tool"] = 7
            why["tool"] = "T7 1/4 ball finishes the relief (drop-cutter: it never digs below the surface)"
        # Auto-pick roughing flat bit with enough reach for the full depth (T47 > 3 in, T1 > 1 in or >= 144 sq in, else a 1/4 in upcut).
        # TASK_017: the 1/4 in upcut on a small blank keeps 1/8 in of flute above the wood, as the rest rough does (TASK_015, TT121):
        # T2 (1 in flute) only to 7/8 in deep; past that, to 1 in, T3 (the same 1/4 in upcut with a 2 in flute); past 1 in, T1 as before
        _t2_safe = B.reach(2) - 0.125
        if op.get("rough_tool"):
            eff["rough_tool"] = int(op["rough_tool"])
        elif deep > B.reach(1) + 1e-6:
            eff["rough_tool"] = 47
        elif deep > B.reach(2) + 1e-6 or _area >= 144.0:
            eff["rough_tool"] = 1
        elif deep > _t2_safe + 1e-6:
            eff["rough_tool"] = 3
        else:
            eff["rough_tool"] = 2
        why["rough_tool"] = f"T{eff['rough_tool']} flat clears it first in z-levels, leaving the allowance for the ball"
        if not op.get("rough_tool") and eff["rough_tool"] == 3:
            why["rough_tool"] += (f" - T3, not T2: the relief is {deep:.3f} in deep, past the 7/8 in T2's 1 in flute may cut with 1/8 in "
                                  "of flute left above the wood")
        eff["angle"] = float(op.get("angle", 45.0))
        eff["stepover"] = _size(op.get("stepover", 0.03))
        eff["allowance"] = _size(op.get("allowance", 0.02))
        why["angle"] = f"finish rasters at {eff['angle']} deg (across the grain shows fewer lines), {eff['stepover']} apart, both directions"
        why["allowance"] = f"the rough leaves {eff['allowance']} everywhere for the finish"
        try:
            f, src = B.feeds(cozy.shop, eff["tool"], "relief_finish", mat)
        except KeyError:                                          # a tapered ball as the finish bit: its detail feeds
            f, src = B.feeds(cozy.shop, eff["tool"], "relief_detail" if eff["tool"] == 8 else "relief_fine_detail", mat)
        fr, srcr = B.feeds(cozy.shop, eff["rough_tool"], "relief_rough", mat)
        eff["rough_feeds"] = dict(fr)
        why["rough_feeds"] = f"rough: {srcr}"
        # Automatic 1/4 in Rest Rough (T2 <= 1 in, T3 <= 2 in) only when 1/2 in roughs ahead of a <= 1/4 in finish ball
        if eff["rough_tool"] in (1, 47) and B.bit(eff["tool"])["dia"] <= 0.26:
            # T2's 1 in flute is NOT enough at 1 in deep (TT121, walnut saddle seat RED): keep 1/8 in of flute above the wood,
            # so past 7/8 in the rest rough goes to T3 (same 1/4 in upcut, 2 in flute); past T3 there is no rest rough
            _t2_safe = B.reach(2) - 0.125
            _rr = 2 if deep <= _t2_safe + 1e-6 else (3 if deep <= B.reach(3) - 0.125 + 1e-6 else None)
            eff["rest_rough_tool"] = _rr
            if _rr is not None:
                frr, srcrr = B.feeds(cozy.shop, _rr, "relief_rough", mat)
                eff["rest_rough_feeds"] = dict(frr)
                why["rest_rough_tool"] = f"T{_rr} 1/4 in upcut rest-roughs valleys T{eff['rough_tool']} 1/2 in could not fit into ({srcrr})"
        else:
            eff["rest_rough_tool"] = None
        eff["needs_rough"] = deep > eff["allowance"] + 0.06
        eff["max_depth"] = round(deep, 4)
        for key in ("tool", "rough_tool", "rest_rough_tool", "detail_tool"):     # every bit must REACH the deepest point (CozyCheck does not model the shank)
            if eff.get(key) and deep > B.reach(eff[key]) + 1e-6:
                raise ValueError(f"the relief is {deep:.3f} deep - past the {B.reach(eff[key])} in T{eff[key]} can reach "
                                 f"({B.bit(eff[key])['label']}); use a longer bit or cut it from both sides")
        if not eff["needs_rough"]:
            why["rough_tool"] = f"no rough: the relief is only {deep:.3f} deep - the ball finish takes it in one pass"
        eff["stepover"] = _size(op.get("stepover") or f.get("stepover") or 0.03)
        why["angle"] = f"finish rasters at {eff['angle']} deg, {eff['stepover']} apart ({src}), both directions"
        why["rest"] = "each ball pass cuts only where the bit before it left more than 0.004 in (the frame top and finished floors are skipped)"
        if op.get("detail_objects"):
            why["detail_objects"] = f"the detail ball works only inside {', '.join(op['detail_objects'])} (the waste round it needs no detail)"
        if op.get("cross") or (deep > 1.125 and op.get("cross") is not False):
            eff["cross"] = True
            why["cross"] = (f"a second raster at {eff['angle'] + 90:g} deg: walls and coves running WITH the first rows are only reached by rows "
                            "running into them")
        why["step_down"] = (f"where the earlier bit left more than {0.4 * B.bit(eff['tool'])['dia']:.2f} in over the finish (a cove it could not "
                            f"enter), the ball steps down in layers that deep first (T{eff['tool']} load limit)")
        eff["detail_tool"] = int(op["detail_tool"]) if op.get("detail_tool") else None
        if eff["detail_tool"]:
            try:
                fd, srcd = B.feeds(cozy.shop, eff["detail_tool"], "relief_fine_detail" if eff["detail_tool"] == 9 else "relief_detail", mat)
            except KeyError:
                fd, srcd = B.feeds(cozy.shop, eff["detail_tool"], "relief_finish", mat)
            eff["detail_feeds"] = dict(fd)
            eff["detail_stepover"] = _size(op.get("detail_stepover") or fd.get("stepover") or 0.012)
            why["detail_tool"] = (f"then T{eff['detail_tool']} {B.bit(eff['detail_tool'])['label']} the whole relief at {eff['detail_stepover']} "
                                  f"stepover for the fine detail ({srcd})")
        eff["fine_tool"] = int(op["fine_tool"]) if op.get("fine_tool") else None
        if eff["fine_tool"]:                                  # a third ball: what the detail ball cannot reach (Fusion's tapered rest)
            try:
                ff, srcf = B.feeds(cozy.shop, eff["fine_tool"], "relief_fine_detail" if eff["fine_tool"] == 9 else "relief_detail", mat)
            except KeyError:
                ff, srcf = B.feeds(cozy.shop, eff["fine_tool"], "relief_finish", mat)
            eff["fine_feeds"] = dict(ff)
            eff["fine_stepover"] = _size(op.get("fine_stepover") or ff.get("stepover") or 0.012)
            why["fine_tool"] = (f"last, T{eff['fine_tool']} {B.bit(eff['fine_tool'])['label']} at {eff['fine_stepover']} stepover, only where "
                                f"T{eff['detail_tool'] or eff['tool']} could not reach" +
                                (f", inside {', '.join(op['fine_objects'])}" if op.get("fine_objects") else "") + f" ({srcf})")
    elif t == "moulding":
        eff["tool"] = int(op.get("tool") or 7)
        why["tool"] = "T7 1/4 ball: follows the moulding's curves" if not op.get("tool") else f"asked for T{eff['tool']}"
        raw = _need(op, "profile", "a moulding needs its profile: pairs across, height - below the top is negative (0, 0; 1/4, -1/8; 1/2, 0)")
        from .cam_rotary_more import parse_rows
        rows = parse_rows(raw, 2, f"{op.get('id', 'the op')}: a moulding profile is pairs across, height")
        rows.sort(key=lambda r: r[0])
        if len(rows) < 2 or any(rows[i][0] <= rows[i - 1][0] + 1e-9 for i in range(1, len(rows))):
            raise ValueError(f"{op.get('id', 'the op')}: a moulding profile needs at least two pairs, each further across than the last "
                             "(0, 0; 1/4, -1/8; 1/2, 0)")
        eff["profile"] = [[float(u), float(h)] for u, h in rows]
        # TT119: an ogee typed as depths (0, 0; 0.4, 0.25; 0.8, 0.375; ...) lies wholly ABOVE the top - the ball cuts air on every pass
        # and the op went RED with "made no toolpath". Heights all at or above the top can only mean depths into the wood: read them so.
        hs = [h for _, h in eff["profile"]]
        if all(h >= -1e-9 for h in hs) and max(hs) > 1e-9:
            eff["profile"] = [[u, -h if abs(h) > 1e-12 else 0.0] for u, h in eff["profile"]]
            why["profile"] = ("the profile's heights were all above the top, so they are read as depths into the wood "
                              "(below the top is negative: 0, 0; 1/4, -1/8; 1/2, 0)")
        elif max(abs(h) for h in hs) <= 1e-9:
            raise ValueError(f"{op.get('id', 'the op')}: the moulding profile never goes below the top - nothing to cut "
                             "(below the top is negative: 0, 0; 1/4, -1/8; 1/2, 0)")
        eff["step_across"] = _size(op.get("step_across", 0.03))
        why["step_across"] = (f"passes {eff['step_across']} apart across the profile "
                              f"(scallop {eff['step_across'] ** 2 / (8 * B.bit(eff['tool'])['dia'] / 2):.4f} in on a flat)")
        f, src = B.feeds(cozy.shop, eff["tool"], "engrave", mat)
    elif t in ("clear", "halftone", "turned", "dovetail_bit", "rotary3d", "twist"):     # gadgets batch 2 (cozy/vector/gadgets_ops.py)
        from . import gadgets_ops as GO
        f, src = GO.helper(cozy, recipe, op, vectors, eff, why, region)
    elif t in _CO.KINDS:                                      # checklist D 10-20 (cozy/vector/cam_ops.py)
        f, src = _CO.helper(cozy, recipe, op, vectors, eff, why, region)
    elif t == "sliding_dovetail":                             # 10-23 the Sliding Dovetail joint's socket / tail
        from . import sliding_dovetail as SD
        _sliding_recipe_check(op)
        f, src = SD.helper(cozy, recipe, op, vectors, eff, why)
    elif t == "four_turn":                                    # 11-24 4-Sided Turn Method (0/90/180/270 deg + 1 in square end blocks)
        from . import four_turn as FT
        f, src = FT.helper(cozy, recipe, op, vectors, eff, why, region)
    else:
        raise ValueError(t)
    if recipe.get("rotary"):                                  # rotary wrap: passes along X only
        if t not in ("relief", "turned", "rotary3d", "twist", "indexed"):            # (indexed: batch 4, cam_rotary_more.py - passes along X at set A too)
            raise ValueError(f"{op['id']}: a rotary job wraps relief passes only (rows along X at a fixed A); {t} would need X+A moves")
        eff["angle"] = 0.0
        why["angle"] = "rows ALONG X at a fixed A; A turns only between rows, in G93 (shop rule, T1B legs)"
    if op.get("face", "top") not in ("top", "bottom"):
        raise ValueError("face: top or bottom")
    eff["face"] = op.get("face", "top")
    if eff["face"] == "bottom":
        why["face"] = "BOTTOM face: the blank is flipped left-right (top face down) and this op is cut in its own setup, mirrored"
    if t == "pocket" and op.get("rest_tool"):
        eff["rest_tool"] = int(op["rest_tool"])
        why["rest_tool"] = f"then T{eff['rest_tool']} cleans the corners / narrow places the T{eff['tool']} could not reach (rest machining)"
    eff["feed"] = float(op.get("feed") or f["feed"])
    eff["plunge"] = float(op.get("plunge") or f["plunge"])
    eff["depth_per_pass"] = _size(op.get("depth_per_pass") or f.get("depth_per_pass") or 0.125)
    why["feed"] = why["plunge"] = f"{src}: feed {eff['feed']:.0f}, plunge {eff['plunge']:.0f} ipm"
    why["depth_per_pass"] = f"{eff['depth_per_pass']} per pass ({src})"
    if t == "pocket":
        eff["stepover"] = _size(op.get("stepover") or f.get("stepover") or 0.4)
        why["stepover"] = f"stepover {eff['stepover']:.0%} of the bit ({src})"
    _C2.helper_extras(t, op, eff, why, T)                     # batch 3: stock to leave, last pass, pocket ramp, drill cycle
    if t == "vcarve" and eff.get("start_depth") and region.is_empty and any(
            not v.get("closed") and len(v.get("pts", [])) >= 2 for v in vectors):
        total = eff["max_depth"] + eff["start_depth"]
        wide = B.v_width_at_depth(eff["tool"], total)
        why["start_depth"] = (f"the V starts {eff['start_depth']} below the top, so the stroke ends {total} deep ({wide:.3f} wide)")
    # Joe's overrides win (stored in recipe cam.overrides)
    for k, v in recipe.get("cam", {}).get("overrides", {}).get(op["id"], {}).items():
        old = eff.get(k)
        eff[k] = v
        why[k] = f"Joe's choice: {v} (the helper said {old})"
    # A depth offset drops every pass after the toolpath is built. The tip is the typed depth plus that drop.
    drop = 0.0
    raw_off = op.get("z_offset")
    if raw_off not in (None, "", 0, 0.0, False):
        drop = max(0.0, -_size(raw_off))
    bnow = B.bit(eff["tool"])
    if t == "profile":                                         # T2 11-17-2026: tab width = the WOOD LEFT, only when asked for
        if _switch(eff.pop("tab_width_is_wood", op.get("tab_width_is_wood")), "tab_width_is_wood"):
            eff["tab_width_is_wood"] = True                    # (off: the key is not in the settings at all - nothing goes stale)
            why.setdefault("tab_width_is_wood", "asked for: the tab width is the wood left across the cut")
    if t == "profile" and eff.get("tabs") and eff.get("side") == "on":            # T1b: no tab is placed on the line
        # T1d: "goes through" is the own audit's one rule (sim.goes_through), asked of the lowest pass the program will have: the depth
        # with the depth offset taken in, as dressups.apply moves every pass. Deleted passes: only the written program can say.
        lowest = -float(eff.get("depth") or 0) + (_size(raw_off) if raw_off not in (None, "", 0, 0.0, False) else 0.0)
        why["tabs"] = (f"{why['tabs']} - ON THE LINE the engine places NO tabs (only an outside cut-out gets them): "
                       + ("whether it goes through depends on the passes deleted - if it does, the inside piece comes loose and the own "
                          "audit fails it" if op.get("delete_passes") else
                          "a through cut leaves the piece inside loose, and the own audit fails it" if sim.goes_through(lowest, T)
                          else "this cut does not go through, so nothing comes loose"))
    elif t == "profile" and eff.get("tabs") and eff.get("tab_width_is_wood"):
        why["tabs"] = (f"{why['tabs']} - tab_width_is_wood is ON: the tab width is the WOOD LEFT across the cut on a straight run; "
                       f"the {bnow['dia']:g} in bit T{eff['tool']} is lifted over {float(eff['tab_width']) + bnow['dia']:g} in of path "
                       "(the width plus the bit's diameter)")
    elif t == "profile" and eff.get("tabs"):                  # T1 11-17-2026: what the tab width really leaves, after Joe's choices
        why["tabs"] = (f"{why['tabs']} - the tab width is the length of PATH the bit is lifted over: the {bnow['dia']:g} in bit "
                       f"T{eff['tool']} leaves {max(0.0, float(eff['tab_width']) - bnow['dia']):g} in of wood across the cut on a "
                       "straight run (the width less the bit's diameter)")
    if t == "profile" and eff.get("side", "outside") in ("outside", "on") and not op.get("delete_passes"):
        # T1e: the Why line says what the audit will find - goes_through of the lowest pass (the depth offset taken in). The bit and
        # the tabs stay as the helper chose them: changing them would change programs, and that is Joe's call.
        bottom = -float(eff.get("depth") or 0) + (_size(raw_off) if raw_off not in (None, "", 0, 0.0, False) else 0.0)
        if not eff.get("tabs") and sim.goes_through(bottom, T):
            why["tabs"] = (why["tabs"].replace("no tabs (not a through cut-out)", "no tabs") + " - BUT this cut goes through the board"
                           + (" (the depth offset takes it down)" if bottom < -float(eff.get("depth") or 0) else "")
                           + (": with no tabs the piece inside the line" if eff.get("side") == "on" else ": with no tabs the part")
                           + " comes loose, and the own audit fails it unless a screw or a VacuDog holds the part"
                           " - add tabs or cut it 0.02 short")
        elif eff.get("tabs") and eff.get("side", "outside") != "on" and not sim.goes_through(bottom, T) and sim.goes_through(-float(eff.get("depth") or 0), T):
            why["tabs"] += (" - the depth offset lifts this cut off the board's bottom: it does not go through, so the part is not cut "
                            "free and the tabs hold nothing")
    if bnow["shape"] == "v":
        # The check is after Joe's choices. A depth typed later, or a start depth added to a centre-line stroke, still has to fit the cone.
        # An outline V-carve keeps its own rule: the start is already down in the pocket, and only the cone below that is judged.
        centre = t == "vcarve" and region.is_empty and any(
            not v.get("closed") and len(v.get("pts", [])) >= 2 for v in vectors)
        if centre:
            asked = eff["max_depth"] + float(eff.get("start_depth") or 0.0)
        elif t == "prism":
            asked = eff["max_depth"]
        elif t == "project":
            asked = eff.get("cut_depth")
        elif t in ("engrave", "fluting", "texture"):
            asked = eff["depth"]
        elif t == "photo_vcarve":
            # The darkest groove is this deep. A depth offset drops it after the picture is built.
            asked = eff["max_depth"]
        else:
            asked = None
        if asked is not None and float(asked) + drop > bnow["flute"] + 1e-9:
            tip = float(asked) + drop
            raise ValueError(f"T{eff['tool']}: {tip} deep is past the {bnow['flute']} in of the cone we know ({bnow['source']})")
    elif t == "engrave":
        _refuse_past_reach(eff["tool"], float(eff["depth"]) + drop, bnow)
    elif t in ("profile", "pocket", "dado", "drill", "slot", "bore", "adaptive", "face", "clear"):
        # The check is after Joe's choices. A depth typed later still has to fit the bit.
        # A spot only marks 1/16, so the hole depth it remembers is not the cut.
        asked = eff.get("depth")
        if t == "drill" and eff.get("cycle") == "spot":
            asked = min(_C2.SPOT_DEPTH, float(asked or 0.0))
        if asked is not None:
            asked = float(asked) + drop
        _refuse_past_reach(eff["tool"], asked, bnow)
    elif t == "fluting":
        _refuse_past_reach(eff["tool"], float(eff["depth"]) + drop, bnow)
    elif t == "chamfer" and eff.get("method") == "stepped":
        asked = float(eff["width"]) * math.tan(math.radians(float(eff["angle"]))) + drop
        _refuse_past_reach(eff["tool"], asked, bnow)
    if t == "moulding":
        from .extras import moulding_depth
        _refuse_past_reach(eff["tool"], moulding_depth(eff["profile"], eff["tool"], eff["step_across"]) + drop, bnow)
    if t == "twist":
        # The tip, not the typed cove. A ball cannot sit in the bottom of the ellipse, and a reduced neck is judged by its reach.
        from . import spiral as SP
        ro = recipe.get("rotary") or {}
        R0 = float(ro.get("dia") or 0.0) / 2.0
        passes, _tw = SP.plan(eff["x0"], eff["x1"], eff["starts"], eff["pitch"], eff["hand"], eff["width"], eff["depth"],
                              eff["tool"], profile=eff.get("profile"), r0=eff["r0"], stepover=eff["stepover"],
                              fade_len=eff["fade"], outside_r=R0 if eff.get("profile") else None)
        deep = R0 - min(float(min(p[-1])) for p in passes)
        _refuse_past_reach(eff["tool"], deep + drop, bnow)
    if t == "pocket" and eff.get("rest_tool"):
        # The corner cleanup is its own program. It goes to the pocket depth, so the small bit has to reach it too.
        _refuse_past_reach(eff["rest_tool"], float(eff.get("depth") or 0.0) + drop, B.bit(int(eff["rest_tool"])))
    if t == "texture" and bnow["shape"] != "v":
        # A V texture is judged by its cone, above. A flat or a ball stroke goes to this depth, so the bit has to reach it.
        _refuse_past_reach(eff["tool"], float(eff["depth"]) + drop, bnow)
    if t == "vcarve" and eff.get("flat_tool"):
        # The flat clears the floor. A start depth drops that floor, so the small bit has to reach the bottom, not just the V's cone.
        _refuse_past_reach(eff["flat_tool"], float(eff.get("max_depth") or 0.0) + float(eff.get("start_depth") or 0.0) + drop,
                           B.bit(int(eff["flat_tool"])))
    if t == "project" and bnow["shape"] != "v":
        # A V line is judged by its cone, above. A ball or a flat line goes this deep below the surface,
        # and the surface may already sit below the blank top.
        asked = eff.get("cut_depth")
        if asked is not None:
            asked = float(asked) + drop
            limit = float(bnow.get("reach") or bnow["flute"])
            asked += _project_surface_below(cozy, recipe, vectors, eff, limit - asked)
            _refuse_past_reach(eff["tool"], asked, bnow)
    if t in _CO.C3.ROUGH or (t in _CO.C3.FINISH and t != "project"):
        # A finish follows the surface. A rough rides it too. Stock to leave sits above it, so a negative one cuts deeper and a positive one holds the tip up.
        # A depth offset drops the same passes after they are built. A file floor has no height span, so the model depth is not the cut.
        allow = float(eff.get("allowance") or 0.0)
        extra = max(0.0, -allow)
        leave = max(0.0, allow)
        asked = _finish_tip_below(cozy, recipe, vectors, eff, extra, float(bnow.get("reach") or bnow["flute"]))
        if asked is None:
            asked = float(eff.get("max_depth") or 0.0) + extra
        else:
            asked = max(0.0, float(asked) - leave)
        _refuse_past_reach(eff["tool"], float(asked) + drop, bnow)
    if t == "profile3d":
        # The rough clears the ring to the cut. Stock to leave sits on the sides, so a negative one cuts that floor deeper.
        # A depth offset drops the same passes after they are built.
        extra = max(0.0, -float(eff.get("allowance") or 0.0))
        _refuse_past_reach(eff["rough_tool"], float(eff["cut_depth"]) + extra + drop, B.bit(int(eff["rough_tool"])))
        _refuse_past_reach(eff["tool"], float(eff["cut_depth"]) + drop, bnow)
    if t == "relief":
        # The span of the file is not the cut. An absolute floor can sit past the bit while the high and the low are close together.
        # The rough rides that floor plus the stock to leave. A depth offset drops both passes after they are built.
        allow = float(eff.get("allowance") or 0.0)
        asked = _relief_tip_below(cozy, recipe, eff, eff["tool"], 0.0)
        if asked is not None:
            _refuse_past_reach(eff["tool"], asked + drop, bnow)
            if eff.get("needs_rough", True):
                rough_tip = _relief_tip_below(cozy, recipe, eff, eff["rough_tool"], allow)
                if rough_tip is not None:
                    _refuse_past_reach(eff["rough_tool"], rough_tip + drop, B.bit(int(eff["rough_tool"])))
            for key in ("detail_tool", "fine_tool"):
                if eff.get(key):
                    tip = _relief_tip_below(cozy, recipe, eff, eff[key], 0.0)
                    if tip is not None:
                        _refuse_past_reach(eff[key], tip + drop, B.bit(int(eff[key])))
    if t == "dovetail_bit":
        # The tail length is already inside what T10 cuts. A depth offset drops the slot and that pass after they are built.
        _refuse_past_reach(eff["tool"], float(eff["depth"]) + drop, bnow)
        _refuse_past_reach(eff["clear_tool"], float(eff["depth"]) + drop, B.bit(int(eff["clear_tool"])))
    if eff.get("flat_tool"):
        B.bit(eff["flat_tool"])
    peck = B.PECK_MAX.get(eff["tool"], {1: 0.30, 2: 0.25, 5: 0.20, 7: 0.20, 4: 0.15}.get(eff["tool"], 0.2))
    if eff["depth_per_pass"] > peck + 1e-9 and t not in ("drill", "adaptive", "adaptive3d", "bore", "sliding_dovetail"):   # (helix entries: no plunge; the dovetail enters from air)
        eff["depth_per_pass"] = peck
        why["depth_per_pass"] += f" - held to {peck}, the deepest single plunge T{eff['tool']} may take (CozyCheck)"
    _DR.check(op)
    return eff, why, region, closed


def job_machine(recipe):
    """TASK_011: the machine id a job is posted for - the recipe's "machine" (vector_new(..., machine="Tango")), else Cash: every job made
    before stores none, and stays Cash, byte for byte"""
    return _RL.machine_id((recipe or {}).get("machine"))


def name_machine(recipe):
    """what program_name gets: "Tango" for a Tango job (Tango - MM-DD-YYYY What.ngc); None for Cash - Cash's names stay as they are"""
    return "Tango" if job_machine(recipe) == _RL.TANGO_ID else None


def machine_of(cozy, doc):
    """the machine PROFILE a job's programs are posted with (Cash's, unless the job says Tango)"""
    return cozy.shop.machine(job_machine(cozy.store.recipe(doc)))


def _tango_gate(mach, f):
    """TASK_011: a Tango program passes the Redline gate (redline.check_file: Tango - name, .ngc, MACHINE line, G54 before any move, no
    G81-G89 / G73 / G76 / G43 / H, A inside 720 deg, G4 P in seconds) or it is RED with the reasons. Cash: nothing new"""
    if not _RL.is_tango(mach):
        return []
    return ["Tango (Redline RTS-2): " + x for x in _RL.check_file(f, mach)]


def plan(cozy, doc):
    """the setups + programs of a vector job (read-only)"""
    r = cozy.store.recipe(doc)
    if name_machine(r) and (r.get("tilted") or r.get("vertical")):
        raise ValueError(f"{doc}: the folding leaf / lift table is on Cash only - Tango (Gen 2) has a fixed table; post this job for Cash")
    if r.get("tilted"):                                       # a TILTED-LEAF job plans its own setups (cozy/vector/tilted_leaf.py, 10-20)
        from . import tilted_leaf as TL
        return TL.plan(cozy, doc, r)
    if not J.is_vector_job(r):
        raise ValueError(f"{doc} is not a vector job")
    # Joe 10-14 / ladder #197: a program carries its generation day; cam.date is the job record.
    # A run that crosses midnight pins its day (COZY_JOB_DATE, MM-DD-YYYY): without it every green program of an unfinished job went
    # stale at midnight and the next one was refused (L14 headless batch, 10-25 00:00). Unset = today, as before.
    # DATE-1: inside a run (a Generate, a Publish, a background job) the date the run fixed at its start; else today, as before.
    date = _RD.job_date()
    st = r["stock"]
    orientation = r.get("machine_orientation")
    if orientation is None and any(o.get("type") == "sliding_dovetail" and o.get("variant") for o in r["ops"]):
        orientation = dict(fixture="vertical") if r.get("vertical") else dict(x="narrow stock dimension", y="long stock dimension", datum="front-left")
    if orientation and orientation.get("fixture") != "vertical" and float(st["w"]) > float(st["h"]) + 1e-6:
        raise ValueError(f"{doc}: new-variant stock must have its narrow dimension across machine X and long dimension along Y")
    stock = (st["x"], st["y"], st["x"] + st["w"], st["y"] + st["h"], st["t"])
    progs = []
    xc = st["x"] + st["w"] / 2.0
    for op in r["ops"]:
        if op.get("suppressed"):                               # MODIFY > Suppress (cam_full_api, batch 5): no program until it is back
            continue
        if op["type"] == "inlay" and op.get("curved"):          # a curved inlay plans its own three setups (curved_inlay.plan_curved)
            continue
        vecs, prov = J.vectors_of(r, op["objects"], cozy.store, doc)
        if op.get("face") == "bottom":                       # drawn as seen from the top; cut with the blank flipped left-right
            vecs = G.transform(vecs, mirror_x=True, about=(xc, 0.0))
            if op["type"] == "sliding_dovetail" and op.get("variant"):
                # Closed contours reverse winding under this mirror helper;
                # an open joint line instead carries its chosen front first.
                vecs = [dict(v, pts=v["pts"][::-1]) if not v.get("closed") else v for v in vecs]
        dress = dx_ = None
        if any(op.get(k) not in (None, [], 0, 0.0, False) for k in _DR.PRE_KEYS + _DR.POST_KEYS):     # dressups (dressups.py)
            vecs, dress, dx_ = _DR.plan_op(cozy, r, doc, op, vecs, helper_op)
        eff, why, region, closed = helper_op(cozy, r, op, vecs)
        geo = _h(vecs) if not dx_ else _h([vecs, dx_])
        dv = fv = None
        if op["type"] == "relief" and op.get("detail_objects"):  # the fine ball works only inside these (the waste needs no detail)
            dv, _ = J.vectors_of(r, op["detail_objects"], cozy.store, doc)
            if op.get("face") == "bottom":
                dv = G.transform(dv, mirror_x=True, about=(xc, 0.0))
            geo = _h([vecs, dv])
        if op["type"] == "relief" and op.get("fine_objects"):
            fv, _ = J.vectors_of(r, op["fine_objects"], cozy.store, doc)
            if op.get("face") == "bottom":
                fv = G.transform(fv, mirror_x=True, about=(xc, 0.0))
            geo = _h([vecs, dv, fv])
        if op["type"] == "relief":                              # the heightmap's bytes are an input too
            prov = dict(prov, relief_sha=op.get("sha256"))
        base = dict(op=op["id"], kind=op["type"], eff=eff, why=why, geo=geo, prov=prov, vectors=vecs, face=eff.get("face", "top"),
                    detail_vectors=dv, fine_vectors=fv)
        lbl = op.get("label") or op["type"].capitalize()
        if r.get("surface"):                                     # carved to a probed surface: its bytes are an input too
            prov = dict(prov, surface_sha=r["surface"].get("sha256"))
            base["prov"] = prov
        if dress:
            base["dress"] = dress
        if op.get("merge"):
            base["merge"] = op["merge"]
        if op["type"] in _CO.KINDS:                             # checklist D 10-20 (cam_ops.py): the model's bytes are an input too
            if op["type"] in _CO.KINDS3D:
                base["prov"] = dict(base["prov"], model_sha=op.get("sha256") or (r.get("model") or {}).get("sha256"))
            progs += _CO.programs(op, eff, base, lbl, progs)
            continue
        if op["type"] in ("clear", "halftone", "turned", "dovetail_bit", "rotary3d", "twist"):
            from . import gadgets_ops as GO
            if op["type"] == "halftone":
                prov = dict(prov, picture_sha=op.get("sha256"))
                base["prov"] = prov
            progs += GO.programs(op, eff, base, lbl)
            continue
        if op["type"] == "sliding_dovetail":
            from . import sliding_dovetail as SD
            progs += SD.programs(op, eff, base, lbl)
            continue
        if op["type"] == "four_turn":
            continue
        if op["type"] in ("vcarve", "inlay") and eff.get("flat_tool"):
            progs.append(dict(base, id=f"{op['id']}/flat", label=f"{lbl} Flats", tool=eff["flat_tool"], part="flat"))
        progs.append(dict(base, id=f"{op['id']}/main", label=lbl, tool=eff["tool"], part="main"))
        if op["type"] == "relief" and eff.get("needs_rough", True):
            progs.insert(len(progs) - 1, dict(base, id=f"{op['id']}/rough", label=f"{lbl} Rough", tool=eff["rough_tool"], part="rough"))
            if eff.get("rest_rough_tool"):
                progs.insert(len(progs) - 1, dict(base, id=f"{op['id']}/rest_rough", label=f"{lbl} Rest Rough", tool=eff["rest_rough_tool"], part="rest_rough"))
            if eff.get("detail_tool"):
                progs.append(dict(base, id=f"{op['id']}/detail", label=f"{lbl} Detail", tool=eff["detail_tool"], part="detail"))
            if eff.get("fine_tool"):
                progs.append(dict(base, id=f"{op['id']}/fine", label=f"{lbl} Fine", tool=eff["fine_tool"], part="fine"))
        if op["type"] == "pocket" and eff.get("rest_tool"):
            progs.append(dict(base, id=f"{op['id']}/rest", label=f"{lbl} Rest", tool=eff["rest_tool"], part="rest"))
    progs = _DR.merge_programs(progs)                          # merged toolpaths (dressups.py)
    if _DR.heights(r):                                         # the job's own rapid heights / park: an input of every program
        for p in progs:
            p["prov"] = dict(p["prov"], heights=_DR.heights(r))
    names = set()
    for p in progs:
        # Sanitize woodshop fractions (e.g. 5/8 -> 5-8) and illegal FAT32 chars in op labels before naming .nc files
        _raw_nm = f"{r['name']} {p['label']}"
        _raw_nm = re.sub(r"(\d+)/(\d+)", r"\1-\2", _raw_nm)
        _raw_nm = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", _raw_nm).strip()
        p["file"] = program_name(_raw_nm, date, machine=name_machine(r))
        if p["file"] in names:
            raise ValueError(f"two programs would be called {p['file']} - give the ops different labels")
        names.add(p["file"])
    hd = r.get("holddown", {})
    keep = hd.get("keepouts") or [dict(type="circle", name=f"{hd.get('kind', 'screw')} {k + 1}", x=st["x"] + x, y=st["y"] + y,
                                       r=float(hd.get("r", 0.25)), floor=0.0) for k, (x, y) in enumerate(hd.get("points", []))]
    top = [q for q in progs if q["face"] == "top"]
    bottom = [q for q in progs if q["face"] == "bottom"]
    setups = []
    setup = dict(id="S-blank", label=f"{r['name']} blank", stock=stock, keepouts=keep, programs=top, date=date, job=r["name"], doc_dir=cozy.store.dir(doc),
                 zero="X0 Y0 = the front-left FENCE corner (Do-It-All bed); Z0 = the blank TOP",
                 setup=(f"blank {G_frac(st['w'])} x {G_frac(st['h'])} x {G_frac(st['t'])} {r.get('material', 'pine')}, front-left corner {G_frac(st['x'])} in "
                        f"off the LEFT fence and {G_frac(st['y'])} in off the FRONT fence (2x3x4 block, 2 in face), held by {hd.get('kind', 'screws')}" +
                        (f" at {len(keep)} points (keep-outs)" if keep else " (no hold-down points recorded)")))
    if _DR.heights(r):
        setup["heights"] = _DR.heights(r)
    if orientation:
        setup["machine_orientation"] = orientation
        setup["setup"] += "; narrow stock dimension across machine X, long dimension along Y; front-left datum"
    if r.get("part") and not any(r.get(k) for k in ("rotary", "vertical", "on_edge")):   # Sawyer's L14 #168 (10-23): a carved part's
        from . import holddown_safety as _HS                                             # 3D ops cut only round it, never the frame
        setup["part_zone"] = _HS.zone_rings(r)                                          # its screws sit in
    if r.get("rotary"):
        ro = r["rotary"]
        from . import rotary as _RWW
        setup.update(id="S-rotary", label=f"{r['name']} on the rotary", rotary=ro, keepouts=[],
                     zero="X0 = the blank end at the CHUCK, Z0 = the rotation centreline, A0 = the drawing's seam (y 0) UP",
                     setup=(f"round blank {_RWW.blank_words(ro)} long, in the 80 mm chuck (LEFT), tailstock right; "
                            "mark the seam line along the blank and turn it UP for A0"))
        if ro.get("square") and not ro.get("section"):        # TASK_007: a SQUARE blank (the shop's rotary stock) is named square
            setup.update(setup=(f"SQUARE blank {_RWW.blank_words(ro)} long, in the 80 mm chuck (LEFT), tailstock right - "   # TASK_015: fractions
                                "its corners swing round the turning line; mark a line along one face and turn it UP for A0"))
        if ro.get("section"):                                 # R1 11-17: a block is named as the block its checks were made for
            from . import rotary as _RW
            _bw = _RW.blank(ro, r.get("material", "pine"))
            setup.update(zero=_bw["zero"], setup=_bw["setup"])
    if r.get("vertical"):                                      # the folding leaf: the board END UP (dovetail pins / tails, tenons)
        ve = r["vertical"]
        leaf = None                                            # T40b: the board's face must fit the leaf's cutting area
        try:
            leaf = cozy.shop.machine()["fixtures"]["vertical_leaf"]["area_with_leaf"]
        except (AttributeError, KeyError, TypeError):
            leaf = None
        if leaf:
            lw, lh = float(leaf[0]), float(leaf[1])
            if st["w"] > lw + 1e-9 or st["h"] > lh + 1e-9:
                raise ValueError(
                    f"{doc}: the board's {G_frac(st['w'])} x {G_frac(st['h'])} face is larger than the folding leaf's "
                    f"{G_frac(lw)} x {G_frac(lh)} in cutting area - split the board or cut it in more than one pass; "
                    f"a pass-through (long-stock) setup is not made yet")
        setup.update(id="S-vertical", label=f"{r['name']} - board END UP", vertical=ve, keepouts=[], runs=ve.get("runs", "1 run"),
                     zero=(f"X0 Y0 = {G_frac(st['x'])} in LEFT of and {G_frac(st['y'])} in in FRONT of the board END's front-left corner (outer face at the "
                           "FRONT) - so every cut is at + X and + Y; Z0 = the END GRAIN"),
                     setup=(f"VERTICAL work area (the folding leaf): the {G_frac(st['w'])} x {G_frac(st['h'])} {r.get('material', 'pine')} board "
                            f"stands END UP, {ve.get('face', 'its OUTER face toward the front')}; clamp it to the leaf with the end "
                            f"{G_frac(st['t'])} or more above the clamps. {ve.get('note', '')}").strip())
    if r.get("on_edge"):                                      # a part ON EDGE (body jobs, cozy/cam/body_jobs.py): slots in its edge
        oe = r["on_edge"]
        setup.update(id="S-edge", label=f"{r['name']} - ON EDGE", keepouts=[],
                     zero=f"X0 Y0 = the part's front-left corner on edge, {G_frac(st['x'])} in in from the front + left fences; Z0 = the TOP of the edge",
                     setup=(f"the part ON EDGE, its {oe.get('edge', 'edge')} up, its {oe.get('face', 'TOP')} face toward the front fence, held in "
                            f"the vise (no screws through a finished part). {oe.get('note', '')}").strip())
    if r.get("surface"):                                       # carved to the probed surface (warped board / spoilboard map)
        setup["surface"] = r["surface"]
        setup["setup"] += (f"; Z FOLLOWS THE PROBED SURFACE ({r['surface']['points']} points, range {r['surface']['range']:.4f} in): zero Z "
                           "where the probe run zeroed it")
    if top:
        setups.append(setup)
    if bottom:
        mk = [dict(k, rect=[round(2 * xc - k["rect"][2], 6), k["rect"][1], round(2 * xc - k["rect"][0], 6), k["rect"][3]]) if k["type"] == "rect"
              else dict(k, x=round(2 * xc - k["x"], 6)) for k in keep]
        setups.append(dict(setup, id="S-bottom", label=f"{r['name']} blank - BOTTOM face", programs=bottom, keepouts=mk,
                           setup=("FLIP the blank LEFT-RIGHT (end over end about the front-back line), top face DOWN; front edge stays at the front "
                                  f"fence, the old RIGHT end now against the 2x3x4 block {G_frac(st['x'])} in off the left fence; hold it with the "
                                  f"{hd.get('kind', 'screws')} at the mirrored points")))
        if orientation:
            setups[-1]["setup"] += "; narrow stock dimension across machine X, long dimension along Y; front-left datum"
    lay = (r.get("model") or {}).get("lay")
    if lay and bottom and not r.get("rotary"):                # ladder #169 (10-23): a part laid on the blank, carved from both sides
        n_sp = len(lay.get("sprues") or [])
        for s_ in setups:
            if s_["id"] == "S-blank":
                s_["setup"] += (f". TWO-SIDED, SIDE A of 2: the part lies flat in the blank (grain along Y); side A carves down to "
                                f"{lay['side_depth_a']:.3f} (the parting plane {lay['parting']:.3f} below the top + {lay['overlap']:g} overlap) "
                                f"and cuts the {lay['moat']:g} in moat round the part; the frame and the screws stay")
            elif s_["id"] == "S-bottom":
                s_["setup"] = (f"SIDE B of 2 - TURN THE BLANK OVER END FOR END about its long (Y) edge (R4's flip, never a WCS flip): the front "
                               f"edge stays on the front fence, the old RIGHT end goes against the 2x3x4 block {G_frac(st['x'])} in off the left fence. "
                               f"REGISTRATION = the squared blank's edges on the fences: X0 Y0 = the front-left FENCE corner again; Z0 = touch off "
                               f"on the NEW top (the old bottom face). Screws back in at the mirrored points (the same frame holes). Side B "
                               f"carves up to {lay['side_depth_b']:.3f} from its top ({lay['overlap']:g} past the parting plane, so the halves "
                               f"meet); the part then hangs on its {n_sp} sprue(s) - saw them off flush and sand")
    if any(o["type"] == "inlay" and o.get("curved") for o in r["ops"]):     # the curved V-inlay: surface + pockets first, plug, glue-up
        from . import curved_inlay as CI
        setups = CI.plan_curved(cozy, doc, r, setup, setups, date, helper_op)
    if any(o["type"] == "four_turn" for o in r["ops"]):                     # 4-Sided Turn Method: 4 indexed 90-deg setups + 1 in end blocks
        from . import four_turn as FT
        setups = FT.plan_four_turn(cozy, doc, r, setup, setups, date, helper_op)
    return dict(doc=doc, date=date, name=r["name"], material=r.get("material", "pine"), setups=setups)


def G_frac(v):
    from ..units import frac
    return frac(float(v))


def _inputs_hash(setup, p, rotary_check="now", block=True, finish="now"):
    """what a program was made from: when any of it changes, the program is STALE. rotary_check / block (RV 11-17): only to say WHY a
    rotary program is stale - rotary_check=None, block=False is the engine of record bb7c9f29's own hash; None, True the first drafts'
    (R1 put the block in, with no check version). finish (R6 11-18): a rotary 3D FINISH program also carries the version of how a finish
    pass over its bit's limit is made (rotary_steps.VERSION); finish=None is its hash before R6"""
    from . import rotary_steps as _RS
    rotary_check = ROTARY_CHECK_VERSION if rotary_check == "now" else rotary_check
    finish = _RS.VERSION if finish == "now" else finish
    eff = {k: v for k, v in p["eff"].items() if not (k == "face" and v == "top")}   # the default face is not a change (M3b, 10-18)
    zone = [setup["part_zone"]] if setup.get("part_zone") else []                   # (a part job's cutting zone, L14 #168; none: as before)
    if block and (setup.get("rotary") or {}).get("section"):                       # R1 11-17: the block a rotary program's heights and
        zone = zone + [["rotary block", setup["rotary"]["section"]]]                # header were made for (a round rotary job: as before)
    if setup.get("rotary") and rotary_check:                                        # RV 11-17: the rotary checks that judged it
        zone = zone + [["rotary check", rotary_check]]
    if finish and _RS.applies(setup, p):                                            # R6 11-18: how a finish pass over its limit is made
        zone = zone + [["rotary finish", finish]]
    generation = [GEN_VERSION, CAM3D_SAFETY_VERSION] if p.get('kind') in (*_CO.KINDS3D, 'adaptive', 'merged') else GEN_VERSION
    if p.get("kind") == "profile" and p["eff"].get("tabs"):
        generation = [GEN_VERSION, TABS_CHECK_VERSION]
    return _h([generation, setup["date"], setup["job"], setup["stock"], setup["keepouts"], p["id"], p["file"], p["tool"], eff, p["geo"], p["prov"]]
              + zone)


def _stale_why(setup, p, rec):
    """why a program whose inputs changed is STALE. L22: when the ONLY change is the job date (the program was made on the day
    its record says and nothing else moved), say that - the light stays yellow either way. Wording: PLACEHOLDER (Joe names it).
    RV (11-17): when the only change is the engine's ROTARY CHECKS (the program was checked by an engine whose rotary checks were
    others, and nothing in the job moved), say that - not that the vectors, the stock or a choice changed."""
    from . import rotary_steps as _RS
    was = rec.get("rotary_check")
    fin = _RS.applies(setup, p) and rec.get("rotary_finish") != _RS.VERSION      # R6 11-18: a finish made before R6
    r6 = ("the rotary finish changed since this program was made (R6, 11-18: a finish pass that takes more wood than its bit's limit is "
          "now cut in steps, each within the limit; every pass within the limit is made as before)")
    if setup.get("rotary") and was != ROTARY_CHECK_VERSION:
        tries = [(was, True)] if was else [(None, False), (None, True)]           # before RV: bb7c9f29, or the first drafts' R1
        if any(_inputs_hash(setup, p, rotary_check=v, block=b, finish=None if fin else "now") == rec.get("inputs_hash") for v, b in tries):
            return (f"STALE - the engine's rotary checks changed since this program was checked ({'by an engine before rotary check versions' if not was else 'by ' + was}; "
                    f"the checks are now {ROTARY_CHECK_VERSION})" + (f", and {r6}" if fin else "") +
                    ". Nothing in the job changed: Generate it again so the new checks look at it")
    if fin and _inputs_hash(setup, p, finish=None) == rec.get("inputs_hash"):
        return f"STALE - {r6}. Nothing in the job changed: Generate it again"
    day = str(rec.get("time") or "")[:10]
    if re.fullmatch(r"\d{4}-\d\d-\d\d", day):
        then = f"{day[5:7]}-{day[8:10]}-{day[:4]}"
        if then != setup.get("date") and _inputs_hash(dict(setup, date=then), p) == rec.get("inputs_hash"):
            return f"STALE - [PLACEHOLDER L22: Joe names this] only the job date changed ({then} -> {setup['date']}) since it was generated"
    return "STALE - the vectors, the stock or a choice changed since it was generated"

# ------------------------------------------------------------------------------------------------ build one program
def build(p, setup):
    """segments + the audit spec for one program"""
    eff, vecs = p["eff"], p["vectors"]
    region = G.regions(vecs)
    lines_ = G.lines(vecs)
    k = p["kind"]
    if p.get("tilted"):                                        # a tilted-leaf program: its cut in the machine frame (tilted_leaf.py)
        from . import tilted_leaf as TL
        segs, spec = TL.build(p, setup)
        spec["keepouts"] = setup.get("keepouts") or []             # T1f: every spec is handed the setup's hold-downs
        return segs, spec
    if p.get("curved"):                                        # a curved inlay's flats / V / plug-back flatten (curved_inlay.py)
        from . import curved_inlay as CI
        segs, spec = CI.build(p, setup)
        spec["keepouts"] = setup.get("keepouts") or []             # T1f
        return segs, spec
    spec = dict(kind=k, stock=setup["stock"], tool=p["tool"])
    if k == "profile":
        T = float(setup["stock"][4])                           # tab height counts from the BLANK's bottom (the cut goes 0.035 below it)
        tabs = dict(count=eff["tabs"], width=TP.tab_lift(eff), height=eff["tab_height"] + max(0.0, eff["depth"] - T)) if eff["tabs"] else None
        if eff.get("allowance") or eff.get("last_pass"):        # batch 3: stock to leave / a separate last pass (cam2d_more.py)
            segs, region = _C2.profile_plus(region, lines_, eff, tabs)
        else:
            segs = TP.profile(region, lines_, eff["side"], eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"],
                              eff["direction"], tabs, eff["ramp"] or None)
        spec.update(region=region, side=eff["side"], depth=eff["depth"])
        if tabs:                                               # T1: the own audit measures the wood the tabs really leave (sim.judge_tabs)
            spec["tabs"] = dict(count=eff["tabs"], width=eff["tab_width"], height=eff["tab_height"])
            if eff.get("tab_width_is_wood"):                   # T2: the width typed is the wood wanted (the lift was width + bit)
                spec["tabs"]["width_is"] = "wood"
    elif k == "pocket" and p.get("part") == "rest":
        from . import extras as X
        segs = X.rest(region, eff["tool"], eff["rest_tool"], eff["depth"], min(eff["depth_per_pass"], B.PECK_MAX.get(eff["rest_tool"], 0.15)),
                      eff["feed"], eff["plunge"], eff.get("stepover", 0.4))
        spec = dict(kind="band", stock=setup["stock"], tool=p["tool"], zone=region.buffer(0.003), depth=eff["depth"])
    elif k == "pocket":
        segs = TP.pocket(region, eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"], eff["stepover"], eff["strategy"], eff["angle"])
        if eff.get("ramp"):                                    # batch 3: ramp entries instead of plunges (cam2d_more.py)
            segs = _C2.ramp_entries(segs, eff["ramp"], eff["tool"])
        spec.update(region=region, depth=eff["depth"], uncut_limit_pct=1.0)
    elif k == "drill":
        pts = TP.drill_points(vecs, eff["tool"])
        if not pts:
            raise ValueError(f"{p['id']}: no circle the size of T{eff['tool']} to drill (use a pocket or profile for bigger holes)")
        segs = _C2.drill(pts, eff["depth"], eff["depth_per_pass"], eff["plunge"], eff.get("cycle") or "peck")   # batch 3: the cycles
        spec.update(depth=eff["depth"] if (eff.get("cycle") or "peck") != "spot" else min(_C2.SPOT_DEPTH, eff["depth"]))
    elif k == "vcarve" and region.is_empty and G.lines(vecs):
        # centre-line letters: no closed outline, so the V follows the stroke at max_depth (an engrave groove).
        # A start depth drops that groove the same way an outline V-carve does.
        from shapely.ops import unary_union
        geoms = G.lines(vecs)
        sd = float(eff.get("start_depth") or 0.0)
        depth = eff["max_depth"] + sd
        segs = TP.engrave(geoms, eff["tool"], depth, eff["depth_per_pass"], eff["feed"], eff["plunge"])
        spec.update(kind="engrave", lines_geom=unary_union(geoms), depth=depth)
    elif k == "vcarve":
        fz = eff.get("flat_feeds")
        sd = float(eff.get("start_depth") or 0.0)               # batch 6: VCarve's Start Depth (cam2d_more.py)
        vs, fs, info = TP.vcarve(region, eff["tool"], eff["max_depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"], eff.get("flat_tool"), fz,
                                 start_depth=sd)
        flat_area = G.offset(region, -eff["max_depth"] * math.tan(math.radians(B.bit(eff["tool"])["angle"] / 2)))
        if p["part"] == "flat":
            from shapely.ops import unary_union
            segs = fs
            spec = dict(kind="pocket", stock=setup["stock"], tool=p["tool"], region=unary_union(info["flat_polys"]), depth=eff["max_depth"] + sd,
                        uncut_limit_pct=3.0)
        else:
            segs = vs
            spec.update(region=region, max_depth=eff["max_depth"], start_depth=sd, uncut_limit_pct=4.0,
                        uncut_exclude=flat_area if (eff.get("flat_tool") and not flat_area.is_empty) else None)
        spec["info"] = {k: v for k, v in info.items() if k != "flat_polys"}
    elif k == "chamfer" and eff.get("method") == "stepped":
        from . import gadgets as GD
        bd = B.bit(eff["tool"])["dia"]
        segs, dep = GD.stepped_chamfer(region, bd, eff["width"], eff["angle"], min(eff["depth_per_pass"], 0.02), 0.8 * bd, eff["feed"],
                                       eff["plunge"], eff.get("side", "outside"))
        out = 1 if eff.get("side", "outside") == "outside" else -1
        zone = region.boundary.buffer(eff["width"] + bd + 0.003)
        spec.update(kind="band", zone=zone, depth=dep)
    elif k == "chamfer":
        from . import extras as X
        segs, dep = X.chamfer(region, eff["tool"], eff["width"], eff["depth_per_pass"], eff["feed"], eff["plunge"])
        spec.update(kind="band", zone=region.boundary.buffer(eff["width"] + 0.003), depth=dep)
    elif k == "dado":
        from . import gadgets as GD
        bd = B.bit(eff["tool"])["dia"]
        segs = []
        for P in G.polys(region):
            s_, how = GD.dado(np.asarray(P.exterior.coords), bd, eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"])
            segs += s_ if s_ is not None else TP.pocket(P, eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"], 0.4,
                                                       "raster", 0.0)
        spec.update(kind="pocket", region=region, depth=eff["depth"], uncut_limit_pct=1.0)
    elif k == "fluting":
        from shapely.ops import unary_union
        from . import extras as X
        segs = X.fluting(lines_, eff["tool"], eff["depth"], eff["ramp"], eff["depth_per_pass"], eff["feed"], eff["plunge"])
        bb = B.bit(eff["tool"])
        half = B.v_width_at_depth(eff["tool"], eff["depth"]) / 2 if bb["shape"] == "v" else bb["dia"] / 2
        spec.update(kind="band", zone=unary_union(lines_).buffer(half + 0.003), depth=eff["depth"])
    elif k == "prism":
        from . import extras as X
        segs = X.prism(region, eff["tool"], eff["max_depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"])
        spec.update(kind="vcarve", region=region, max_depth=eff["max_depth"], uncut_limit_pct=4.0)
    elif k == "texture":
        from . import extras as X
        from . import gadgets_ops as GO
        opts = {q: eff[q] for q in GO.TEXTURE_KEYS if q in eff}
        if opts:                                             # the Texture Toolbox options (gadgets batch 2)
            segs = GO.texture2(region, eff["tool"], eff["depth"], eff["spacing"], eff["feed"], eff["plunge"], eff["angle"], eff["seed"], **opts)
        else:
            segs = X.texture(region, eff["tool"], eff["depth"], eff["spacing"], eff["feed"], eff["plunge"], eff["angle"], eff["seed"])
        spec.update(kind="band", zone=region.buffer(0.003), depth=eff["depth"])
    elif k in ("clear", "halftone", "turned", "dovetail_bit", "rotary3d", "twist"):
        from . import gadgets_ops as GO
        segs, spec = GO.build(p, setup, region, vecs)
    elif k in _CO.KINDS:                                       # checklist D 10-20 (cam_ops.py)
        segs, spec = _CO.build(p, setup, region, vecs)
    elif k == "sliding_dovetail":                              # 10-23 (sliding_dovetail.py)
        from . import sliding_dovetail as SD
        segs, spec = SD.build(p, setup, region, vecs)
    elif k == "merged":                                        # merged toolpaths (dressups.py)
        segs, spec = _DR.build_merged(p, setup, build)
    elif k == "relief":
        from . import relief_cam as RC
        path = eff["file"] if os.path.isabs(eff["file"]) else os.path.join(setup.get("doc_dir", ""), eff["file"])
        sx, sy = setup["stock"][0], setup["stock"][1]
        Z, rx0, ry0, rres = RC.load(path, sx + eff["x"], sy + eff["y"], eff["depth"])
        if p.get("face") == "bottom":                         # drawn from the top view -> the flipped (machine) frame
            xc = (setup["stock"][0] + setup["stock"][2]) / 2.0
            Z = Z[:, ::-1].copy()
            rx0 = 2 * xc - (rx0 + (Z.shape[1] - 1) * rres)
        ny0, nx0 = Z.shape
        grid = G.Polygon([(rx0, ry0), (rx0 + (nx0 - 1) * rres, ry0), (rx0 + (nx0 - 1) * rres, ry0 + (ny0 - 1) * rres), (rx0, ry0 + (ny0 - 1) * rres)])
        pad = int(math.ceil((max(B.bit(eff["tool"])["dia"], B.bit(eff["rough_tool"])["dia"]) / 2 + 0.05) / rres))
        Z = np.pad(Z, pad, constant_values=0.0)               # untouched wood all round: no bit centre near the grid's edge
        rx0, ry0 = rx0 - pad * rres, ry0 - pad * rres
        ny, nx = Z.shape
        bnd = region.intersection(grid) if not region.is_empty else grid
        X_, Y_ = np.meshgrid(rx0 + np.arange(nx) * rres, ry0 + np.arange(ny) * rres)
        from shapely import contains_xy
        Z = np.where(contains_xy(bnd, X_, Y_), Z, 0.0)             # nothing is cut outside the boundary
        if p["part"] == "rough":
            rf = eff["rough_feeds"]
            _max_step = 0.25 if B.bit(eff["rough_tool"])["dia"] >= 0.49 else 0.125
            segs = RC.rough(Z, rx0, ry0, rres, bnd, eff["rough_tool"], min(eff["depth_per_pass"], _max_step), eff["allowance"], rf["feed"], rf["plunge"],
                            loops=not setup.get("rotary"))
            spec = dict(kind="relief", stock=setup["stock"], tool=p["tool"], target=(Z, rx0, ry0, rres), region=bnd, allowance=eff["allowance"] * 0.5)
        elif p["part"] == "rest_rough":
            rrf = eff["rest_rough_feeds"]
            segs = RC.rest_rough(Z, rx0, ry0, rres, bnd, eff["rest_rough_tool"], eff["rough_tool"], min(eff["depth_per_pass"], 0.09375), eff["allowance"], rrf["feed"], rrf["plunge"],
                                 stepover=0.35, loops=not setup.get("rotary"))
            if not segs:                                       # TASK_017 (TT121): the 1/2 in rough left no valley for the 1/4 in bit
                raise NothingToCut(f"T{eff['rough_tool']} rough already cleared all valleys - rest rough not needed")
            spec = dict(kind="relief", stock=setup["stock"], tool=p["tool"], target=(Z, rx0, ry0, rres), region=bnd, allowance=eff["allowance"] * 0.5)
        elif p["part"] == "fine":
            from . import cam3d_safety as _C3S
            ff = eff["fine_feeds"]
            pt, ps = (eff["detail_tool"], eff["detail_stepover"]) if eff["detail_tool"] else (eff["tool"], eff["stepover"])
            top = (RC.after(Z, rx0, ry0, rres, bnd, pt)                              # what the ball before it left: its reach + its ridges
                   + RC.scallop(Z, rres, pt, ps, eff["angle"], bool(eff.get("cross"))))
            _prev_npz = p.get("prev_npz")
            if _prev_npz and os.path.exists(_prev_npz):
                _real = _real_wood_top(setup, _prev_npz, X_, Y_, rres, p.get("id"))
                if _real is not None:
                    top = np.minimum(np.maximum(top, _real), 0.0)
            bf = bnd.intersection(G.regions(p["fine_vectors"])) if p.get("fine_vectors") else bnd
            # Phase 2 (R4): after rough + finish/detail, a tapered ball takes one pass everywhere wood <= peck limit,
            # and steps down only where deeper wood remains (never plunges past CozyCheck peck limit).
            _fstep = (max(0.05, round(_C3S.peck_limit(eff["fine_tool"]) - 0.02, 4))
                      if B.bit(eff["fine_tool"]).get("shape") == "tapered_ball"
                      else 0.4 * B.bit(eff["fine_tool"])["dia"])
            segs, _ = RC.finish(Z, rx0, ry0, rres, bf, eff["fine_tool"], eff["angle"], eff["fine_stepover"], ff["feed"], ff["plunge"],
                                top=top, step=_fstep, cross=bool(eff.get("cross")), rest=0.004)
            spec = dict(kind="relief", stock=setup["stock"], tool=p["tool"], target=(Z, rx0, ry0, rres), region=bnd, uncut_region=bf, finish=True,
                        uncut_limit_pct=3.0, scallop=0.004,
                        scallop_grid=RC.scallop(Z, rres, eff["fine_tool"], eff["fine_stepover"], eff["angle"], bool(eff.get("cross"))))
        elif p["part"] == "detail":
            from . import cam3d_safety as _C3S
            fd = eff["detail_feeds"]
            top = (RC.after(Z, rx0, ry0, rres, bnd, eff["tool"])                    # what the finish ball left: its reach + its ridges
                   + RC.scallop(Z, rres, eff["tool"], eff["stepover"], eff["angle"], bool(eff.get("cross"))))
            _prev_npz = p.get("prev_npz")
            if _prev_npz and os.path.exists(_prev_npz):
                _real = _real_wood_top(setup, _prev_npz, X_, Y_, rres, p.get("id"))
                if _real is not None:
                    top = np.minimum(np.maximum(top, _real), 0.0)
            bd = bnd.intersection(G.regions(p["detail_vectors"])) if p.get("detail_vectors") else bnd
            _dstep = (max(0.05, round(_C3S.peck_limit(eff["detail_tool"]) - 0.02, 4))
                      if B.bit(eff["detail_tool"]).get("shape") == "tapered_ball"
                      else 0.4 * B.bit(eff["detail_tool"])["dia"])
            segs, _ = RC.finish(Z, rx0, ry0, rres, bd, eff["detail_tool"], eff["angle"], eff["detail_stepover"], fd["feed"], fd["plunge"],
                                top=top, step=_dstep, cross=bool(eff.get("cross")), rest=0.004)
            spec = dict(kind="relief", stock=setup["stock"], tool=p["tool"], target=(Z, rx0, ry0, rres), region=bnd, uncut_region=bd, finish=True, uncut_limit_pct=3.0,
                        scallop=0.006,
                        scallop_grid=RC.scallop(Z, rres, eff["detail_tool"], eff["detail_stepover"], eff["angle"], bool(eff.get("cross"))))
        else:
            from . import cam3d_safety as _C3S
            _rr_cut = None if p.get("rest_rough_skipped") else eff.get("rest_rough_tool")   # TASK_017: skipped = the rough's wood
            _prev_rough = _rr_cut or eff["rough_tool"]
            _same_dia_ball = B.bit(eff["tool"])["dia"] >= 0.49 and B.bit(_prev_rough)["dia"] >= 0.49
            _rough_stair = 0.095 if _rr_cut else (0.04 if _same_dia_ball else (0.25 if B.bit(eff["rough_tool"])["dia"] >= 0.49 else 0.125))
            top = (np.minimum(RC.after(Z, rx0, ry0, rres, bnd, _prev_rough, eff["allowance"], inflate=1.1 * rres) + _rough_stair, 0.0) if eff.get("needs_rough", True)
                   else np.zeros_like(Z))                                     # real z-level stair-stepped wood left by rough (+ rest rough)
            _prev_npz = p.get("prev_npz")
            if eff.get("needs_rough", True) and _prev_npz and os.path.exists(_prev_npz):
                _real = _real_wood_top(setup, _prev_npz, X_, Y_, rres, p.get("id"))
                if _real is not None:
                    top = np.minimum(np.maximum(top, _real), 0.0)
            # Phase 2 (R4): when roughed first, a tapered ball finishes in one pass everywhere wood <= peck limit,
            # stepping down only where deeper uncut wood remains (keeps stepped safety if no rough).
            _step = (max(0.05, round(_C3S.peck_limit(eff["tool"]) - 0.02, 4))
                     if (eff.get("needs_rough", True) and B.bit(eff["tool"]).get("shape") == "tapered_ball")
                     else 0.4 * B.bit(eff["tool"])["dia"])
            # Primary finish after flat roughing must NOT use rest=0.004 (scallop on steep walls exceeds 0.02 allowance and skips them)
            segs, _ = RC.finish(Z, rx0, ry0, rres, bnd, eff["tool"], eff["angle"], eff["stepover"], eff["feed"], eff["plunge"],
                                top=top, step=_step, cross=bool(eff.get("cross")), rest=None, walls=not setup.get("rotary"))
            spec = dict(kind="relief", stock=setup["stock"], tool=p["tool"], target=(Z, rx0, ry0, rres), region=bnd, finish=True, uncut_limit_pct=3.0,
                        scallop_grid=RC.scallop(Z, rres, eff["tool"], eff["stepover"], eff["angle"], bool(eff.get("cross"))))
    elif k == "moulding":
        from shapely.ops import unary_union
        from . import extras as X
        rail = list(lines_) or [G.LineString(list(v["pts"]) + [v["pts"][0]]) for v in vecs if v.get("closed")]
        segs, dep = [], 0.0
        for rl in rail:
            sg, dp = X.moulding(list(rl.coords), eff["profile"], eff["tool"], eff["step_across"], eff["feed"], eff["plunge"], eff["depth_per_pass"])
            segs += sg
            dep = max(dep, dp)
        W = max(u for u, h in eff["profile"])
        spec.update(kind="band", zone=unary_union([rl.buffer(W + B.bit(eff["tool"])["dia"] / 2 + 0.01) for rl in rail]), depth=dep)
    elif k == "inlay":
        from shapely.ops import unary_union
        from . import extras as X
        R = X.inlay_regions(region, eff["tool"], eff["female_depth"], eff["start_depth"], eff["glue_gap"])
        reg, dep = (R["female"], eff["female_depth"]) if eff["half"] == "female" else (R["male"], R["male_depth"])
        vs, fs, info = TP.vcarve(reg, eff["tool"], dep, eff["depth_per_pass"], eff["feed"], eff["plunge"], eff.get("flat_tool"), eff.get("flat_feeds"))
        flat_area = G.offset(reg, -dep * math.tan(math.radians(B.bit(eff["tool"])["angle"] / 2)))
        if p["part"] == "flat":
            segs = fs
            spec = dict(kind="pocket", stock=setup["stock"], tool=p["tool"], region=unary_union(info["flat_polys"]), depth=dep, uncut_limit_pct=3.0)
        else:
            segs = vs
            spec.update(kind="vcarve", region=reg, max_depth=dep, uncut_limit_pct=4.0,
                        uncut_exclude=flat_area if (eff.get("flat_tool") and not flat_area.is_empty) else None)
    elif k == "engrave":
        geoms = lines_ + [G.LineString(list(v["pts"]) + [v["pts"][0]]) for v in vecs if v.get("closed")]
        segs = TP.engrave(geoms, eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"])
        from shapely.ops import unary_union
        spec.update(lines_geom=unary_union(geoms), depth=eff["depth"])
    else:
        raise ValueError(k)
    if p.get("dress"):                                         # trim, entry, leads, z offset, deleted passes (dressups.py)
        segs, spec = _DR.apply(p, setup, segs, spec)
    if not segs and not spec.get("twist"):                     # (a twist's passes are helices: spec["twist"], its own writer)
        raise ValueError(f"{p['id']}: the op made no toolpath")
    spec["keepouts"] = setup.get("keepouts") or []             # T1f: EVERY spec is handed the setup's hold-downs (what holds a part)
    return segs, spec


# ------------------------------------------------------------------------------------------------ state + lights
def _state_path(cozy, doc):
    return cozy.store.p(doc, "cam", "vector", "state.json")


def load_state(cozy, doc):
    p = _state_path(cozy, doc)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return {}


def _save_state(cozy, doc, st):
    SF.save_json(_state_path(cozy, doc), st, default=str)  # (T3d: the one safe save)


def tree(cozy, doc, planner=None, wait=True):
    """wait=False: a LOOK at the job (the window's panel) - it never waits for a running Generate (10-22 L13: every look froze the
    window until the Generate ended), it reads what is there, marked busy. Anything that ACTS on the job (combine, publish,
    generate) waits for it (10-23: Combine read a job mid-Generate and called its program not green)."""
    lk = doc_lock(doc)
    if not lk.acquire(blocking=wait):
        # Generate only rewrites state.json whole (os.replace), so a read without the lock is sound
        t = _tree(cozy, doc, (planner or plan)(cozy, doc))
        t["busy"] = "a Generate is running on this job - lights update as each program finishes"
        return t
    try:
        pl = (planner or plan)(cozy, doc)
        return _tree(cozy, doc, pl)
    finally:
        lk.release()


def _tree(cozy, doc, pl):
    st = load_state(cozy, doc)
    out = []
    for s in pl["setups"]:
        progs = []
        for p in s["programs"]:
            h = _inputs_hash(s, p)
            rec = st.get(p["id"])
            if rec is None:
                light, why = "yellow", "not generated yet"
            elif rec.get("inputs_hash") != h:
                light, why = "yellow", _stale_why(s, p, rec)
            elif rec.get("generating"):
                light, why = "yellow", "Generating - building and checking this program"
            elif rec.get("pass") and _file_hash(rec.get("file")) != rec.get("sha"):
                light, why = "yellow", "the checked program file is missing or changed on disk - regenerate"
            elif rec.get("pass") and rec.get("skipped"):        # TASK_017: an auto-added program with nothing to cut
                light, why = "green", f"SKIPPED (no program) - {rec['skipped']}"
            elif rec.get("pass"):
                light, why = "green", "PASS (own audit + CozyCheck)"
                if ((rec.get("audit") or {}).get("tabs") or {}).get("message"):      # T1: the wood the tabs really leave
                    why += " - " + rec["audit"]["tabs"]["message"]
                ws = list((rec.get("audit") or {}).get("warnings") or []) if s.get("rotary") else []
                if ws:                                         # R2b 11-17: a rotary program's warnings, where a person reads the light
                    why = f"PASS with {len(ws)} warning(s) (own audit + CozyCheck): " + " || ".join(ws)
                if (rec.get("stepped") or {}).get("words"):    # R6 11-18: a finish pass over its limit, cut in steps - said
                    why += " || " + rec["stepped"]["words"]
            else:
                light, why = "red", "; ".join(rec.get("fails", [])[:3]) or "FAILED"
            progs.append(dict(id=p["id"], op=p["op"], kind=p["kind"], label=p["label"], file=p["file"], tool=p["tool"], bit=B.bit(p["tool"])["label"],
                              settings={k: v for k, v in p["eff"].items() if k not in ("type", "label")}, why=p["why"], light=light, status=why,
                              inputs_hash=h, masso_min=(rec or {}).get("masso_min"), audit=(rec or {}).get("audit"), generated=(rec or {}).get("time"),
                              picture=(rec or {}).get("picture") if light != "yellow" else None, editable=sorted(EDITABLE[p["kind"]])))
        lights = [q["light"] for q in progs]
        out.append(dict({k: v for k, v in s.items() if k != "programs"}, light="red" if "red" in lights else "yellow" if "yellow" in lights else "green",
                        programs=progs))
    flat = [q for s in out for q in s["programs"]]
    return dict(doc=doc, date=pl["date"], name=pl["name"], setups=out, all_green=bool(flat) and all(q["light"] == "green" for q in flat))


def set_choice(cozy, doc, op_id, field, value):
    """Joe's choice for one op -> the recipe (the API layer versions + logs it)"""
    r = cozy.store.recipe(doc)
    op = next((o for o in r["ops"] if o["id"] == op_id), None)
    if op is None:
        raise KeyError(f"no op {op_id} (have {[o['id'] for o in r['ops']]})")
    if op.get("locked"):                                       # MODIFY > Lock (cam_full_api, batch 5)
        raise ValueError(f"{op_id} is locked - unlock it first (MODIFY > Lock)")
    if field not in EDITABLE[op["type"]]:
        raise ValueError(f"{op_id}: {field} is not a choice here (can change: {sorted(EDITABLE[op['type']])})")
    if field in ("tool", "flat_tool", "rest_tool", "deep_rough_tool", "deep_tool", "tabs", "seed", "rough_tool", "change_rate", "change_rate_max", "alternate_every", "rotate_every"):
        value = int(value)
        if field in ("tool", "flat_tool", "rest_tool", "rough_tool"):
            b = B.bit(value)                                      # refuses T>100, unproven geometry
            if field == "tool" and op["type"] in V_OPS and b["shape"] != "v":
                raise ValueError(f"T{value} is not a V-bit - {op['type']} needs one")
            if field == "tool" and op["type"] in ("profile", "pocket", "drill") and b["shape"] != "flat":
                raise ValueError(f"T{value} is not a flat end mill - this op needs one")
            if field in ("flat_tool", "rest_tool", "rough_tool") and b["shape"] != "flat":
                raise ValueError(f"T{value} is not a flat end mill")
        elif field == "tabs" and not 0 <= value <= 12:
            raise ValueError("tabs: 0 .. 12")
    elif field == "tab_width_is_wood":
        value = _switch(value, field)
    elif field in TEXT_FIELDS:
        if value not in TEXT_FIELDS[field]:
            raise ValueError(f"{field}: one of {TEXT_FIELDS[field]}")
    else:
        value = _size(value) if field in _LENGTHS else float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{field} = {value}")
        lim = {"feed": 600, "plunge": 300, "depth_per_pass": 0.5, "depth": 4.0, "max_depth": 1.0, "stepover": 0.9, "tab_height": 0.5,
               "tab_width": 2.0, "ramp": 6.0, "angle": 180}
        if field in lim and value > lim[field]:
            raise ValueError(f"{field} = {value} is outside the machine's limits ({lim[field]})")
        if field in ("feed", "plunge", "depth_per_pass", "depth", "max_depth", "stepover") and value <= 0:
            raise ValueError(f"{field} must be > 0")
    r.setdefault("cam", {}).setdefault("overrides", {}).setdefault(op_id, {})[field] = value
    return r


# ------------------------------------------------------------------------------------------------ generate (one piece at a time)
@_RD.run                                                     # DATE-1: one job date for the whole run
def generate(cozy, doc, program_id, log=print, planner=None):
    with doc_lock(doc):
        pl = (planner or plan)(cozy, doc)
        t = _tree(cozy, doc, pl)
        order = [q["id"] for s in t["setups"] for q in s["programs"]]
        if program_id not in order:
            raise KeyError(f"no program {program_id}; have {order}")
        blocked = [q["id"] for s in t["setups"] for q in s["programs"]][:order.index(program_id)]
        lights = {q["id"]: q["light"] for s in t["setups"] for q in s["programs"]}
        bad = [b for b in blocked if lights[b] != "green"]
        if bad:
            raise RuntimeError(f"one piece at a time: {', '.join(bad)} must PASS before {program_id}")
        s = next(s for s in pl["setups"] if any(q["id"] == program_id for q in s["programs"]))
        p = next(q for q in s["programs"] if q["id"] == program_id)
        st = load_state(cozy, doc)
        st[p["id"]] = dict(inputs_hash=_inputs_hash(s, p), generating=True, pass_=False, fails=["being generated"], time=time.strftime("%Y-%m-%d %H:%M:%S"))
        _save_state(cozy, doc, st)
        try:
            from . import holddown_safety as _HS                    # Sawyer's L14 #168 (10-23): the blank may have changed since the setup
            _HS.refuse_if_unsafe(cozy, doc, pl, "Generate")
            from . import two_sided as _TS
            _TS.refuse_unsafe_moat(cozy, doc, pl)
            rec = _generate(cozy, doc, s, p, st, log)
        except Exception as e:
            rec = dict(inputs_hash=_inputs_hash(s, p), pass_=False, fails=[f"generation failed: {e}"], time=time.strftime("%Y-%m-%d %H:%M:%S"))
            st = load_state(cozy, doc)
            st[p["id"]] = rec
            _save_state(cozy, doc, st)
            raise
        st = load_state(cozy, doc)
        st[p["id"]] = rec
        _save_state(cozy, doc, st)
        log(f"{p['id']} {p['file']}: {'PASS' if rec['pass'] else 'FAIL ' + '; '.join(rec['fails'][:3])}")
        return dict(program=p["id"], file=rec.get("file"), pass_=rec["pass"], fails=rec["fails"], audit=rec.get("audit"), masso_min=rec.get("masso_min"))


def _check_limit():
    """CozyCheck's time limit, s: 3600 unless COZY_COZYCHECK_LIMIT_S says more (L14 seat 10-25: a 23 x 25 in blank checked from side
    A's flipped wood needs over an hour; the check is the same, only the wait is longer)"""
    try:
        return max(3600.0, float(os.environ.get("COZY_COZYCHECK_LIMIT_S", "3600")))
    except ValueError:
        return 3600.0


def _wait_long(cozy, job, limit):
    """wait for a job up to `limit` s in slices: one engine wait is capped at Jobs.WAIT_MAX (an hour, so an HTTP caller never ties up a
    server thread); a long CozyCheck (the L14 seat, 72 min) waits slice after slice until it ends or its own limit is reached"""
    t0 = time.time()
    while True:
        c = cozy.wait(job, max(1.0, min(3600.0, limit - (time.time() - t0))))
        if c["status"] != "running" or time.time() - t0 >= limit:
            return c


LARGE_RELIEF_SQIN = 200.0     # a relief on a blank this big is checked on the 0.02 grid, by our audit (sim.field_for) and by CozyCheck


def _large_relief(p, stock):
    return p["kind"] == "relief" and (stock[2] - stock[0]) * (stock[3] - stock[1]) >= LARGE_RELIEF_SQIN


def _after_wood(rec):
    """where a program's CozyCheck saved the wood it left (cozycheck_m4.picture: after.png -> after_wood.npz)"""
    return os.path.join(rec.get("folder") or "", "cozycheck_run", "check", "after_wood.npz")


def _real_wood_top(setup, npz_path, X_, Y_, rres, pid=None):
    """the wood an earlier green program REALLY left (its CozyCheck after_wood.npz) at the relief grid's nodes X_, Y_, for the finish's
    `top` - through the one tested loader, sim.field_from_wood (its own checks: the blank's wood only, no air past its edge, a file
    that is not this blank's wood refused). Max-filtered by the relief cell before it is sampled, so a thin roughing wall between two
    nodes is never skipped (it only makes the wood read HIGHER: more is cut, never less). None when it cannot be trusted - said in the
    log, and the finish then works from the modelled rough as before."""
    from scipy.ndimage import map_coordinates, maximum_filter
    try:
        fld = sim.field_from_wood(dict(kind="relief", stock=setup["stock"]), npz_path)
    except (ValueError, OSError) as e:
        import logging
        logging.getLogger(__name__).warning("%s: finish cannot start from %s (%s) - using the modelled rough", pid, npz_path, e)
        return None
    k = max(1, int(math.ceil(rres / max(fld.res, 1e-4))) * 2 + 1)
    sx0, sy0, sx1, sy1 = (float(v) for v in setup["stock"][:4])
    eps = 1e-6
    blank = (((fld.ys >= sy0 - eps) & (fld.ys <= sy1 + eps))[:, None] & ((fld.xs >= sx0 - eps) & (fld.xs <= sx1 + eps))[None, :])
    S = fld.S.astype(float)
    hi = maximum_filter(np.where(blank, S, -np.inf), size=k, mode="nearest")   # the blank's own wood only: the uncut margin round it
    hi = np.where(blank, hi, S)                                                 # would read as wood along the blank's edge
    return map_coordinates(hi, [(Y_ - fld.y0) / fld.res, (X_ - fld.x0) / fld.res], order=0, mode="constant", cval=0.0)


def _relief_start_field(spec, s, p, st, log=None):
    """the wood a relief program that is not the first rough meets, for our own audit: every earlier GREEN program of the setup cut into
    a new field (sim.prestamp, the same written .nc files).

    TASK_001: on a large relief that was most of the audit's time - a 3 hour rough cut again, move by move, before every later program,
    when its own CozyCheck had already saved the wood it left. There the field starts from that saved wood (after_wood.npz, on the
    same 0.02 grid: sim.field_from_wood) and only the green programs AFTER it are cut into it. No such wood, or wood that cannot be
    read or is not this blank's: said in the log, and every earlier program is cut as before - never a guess.

    WHICH saved wood: the LATEST green program's that can be read (TASK_005). Since dead4f4 a later program's CozyCheck starts from
    the earlier wood the same side up (_generate's initial_from same_side=True: plugins/cozycheck_vbits loads it as it is), so every
    green program's after_wood.npz holds the WHOLE wood - its own cuts and every one before it - and the latest one needs nothing cut
    again. (Before dead4f4 the chain went through cozycheck_m4.flip_initial, which handed on an uncut blank, and only the FIRST saved
    wood could be trusted.) A latest wood that cannot be read is said in the log and the one before it is tried; the green programs
    after the wood that is used are cut into it."""
    done = []
    for q in s["programs"]:
        if q["id"] == p["id"]:
            break
        rec = st.get(q["id"]) or {}
        if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
            done.append(rec)
    fld, first = None, 0
    if _large_relief(p, s["stock"]):
        for k in range(len(done) - 1, -1, -1):
            if not os.path.exists(_after_wood(done[k])):
                continue
            try:
                fld, first = sim.field_from_wood(spec, _after_wood(done[k])), k + 1
                break
            except (ValueError, OSError) as e:
                if log:
                    log(f"{p['id']}: own audit cannot start from {_after_wood(done[k])} ({e}) - trying the wood before it, else cutting "
                        f"the earlier programs again")
    if fld is None:
        fld = sim.field_for(spec)
    for rec in done[first:]:
        sim.prestamp(fld, rec["file"])
    return fld


def _generate(cozy, doc, s, p, st, log):
    if s.get("tilted"):                                        # own audit on the SLANTED wood + CozyCheck with it as stock (tilted_leaf.py)
        from . import tilted_leaf as TL
        return TL.generate(cozy, doc, s, p, st, log)
    from ..plugins import loader
    run = cozy.store.p(doc, "cam", "vector", p["id"].replace("/", "_") + "-" + time.strftime("%Y%m%d-%H%M%S"))
    nc = os.path.join(run, "NC")
    os.makedirs(nc)
    if p.get("earlier") and not s.get("surface"):              # the wood the earlier programs REALLY leave: the same written .nc files
        done = []                                              # our audit prestamps (cam_ops.wood_of_nc; 10-24 side_rail_R)
        for q in s["programs"]:
            if q["id"] == p["id"]:
                break
            rec = st.get(q["id"]) or {}
            if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
                done.append(rec["file"])
        if done:
            p = dict(p, earlier_nc=done)
    if p.get("kind") == "relief" and p.get("part") != "rough":
        _pnpz = None
        for q in s["programs"]:
            if q["id"] == p["id"]:
                break
            rec = st.get(q["id"]) or {}
            cand = _after_wood(rec)
            if rec.get("pass") and os.path.exists(cand):
                _pnpz = cand
        if _pnpz:
            p = dict(p, prev_npz=_pnpz)
    if p.get("kind") == "relief" and p.get("part") == "main":          # TASK_017: a skipped rest rough before this finish
        for q in s["programs"]:
            if q["id"] == p["id"]:
                break
            if q["op"] == p["op"] and q.get("part") == "rest_rough" and (st.get(q["id"]) or {}).get("skipped"):
                p = dict(p, rest_rough_skipped=True)
    try:
        segs, spec = build(p, s)
    except NothingToCut as e:
        if not (p.get("kind") == "relief" and p.get("part") == "rest_rough"):
            raise
        return _skipped_record(s, p, run, str(e), log)
    _CO.attach_part_exact(cozy, doc, s, p, spec)              # the seat's 0.032 Detail 'gouge' (10-24): judged on the mesh
    f = os.path.join(nc, p["file"])
    b = B.bit(p["tool"])
    x0, y0, x1, y1, T = s["stock"]
    area = f"{x1 - x0:.3f} x {y1 - y0:.3f} blank at X {x0:g} Y {y0:g} (Do-It-All bed)"
    if s.get("rotary"):
        rec = _generate_rotary(cozy, doc, s, p, st, log, run, f, segs, spec)
        from . import rotary_steps as _RS
        if _RS.applies(s, p):                                  # R6 11-18: a finish pass over its bit's limit is cut in steps
            rec = _RS.step_overloaded(cozy, doc, s, p, st, log, rec, run, f, segs, spec, _generate_rotary)
        return rec
    _refuse_board_beside(cozy, doc, s, p, segs)            # a step the cutter reaches, past the flute, posts nothing
    mapped = None
    head = (f"COZY CAD - {s['job'].upper()}", p["label"], f"{s['job']} - {p['label']} ({p['kind']})", p["tool"], area, s["zero"], s["setup"],
            s.get("runs", "1 run"), machine_of(cozy, doc))
    if s.get("surface"):                                       # carve to the probed surface: our audit checks the program AS DRAWN,
        from . import probegrid as PGR                         # then the written one must be it + the surface, point for point
        surf = PGR.load(cozy, doc, s["surface"])
        msegs, orig, hi = PGR.map_segs(segs, surf)
        flat_f = os.path.join(run, "as_drawn_" + p["file"])
        PG.write(flat_f, segs, *head)
        PG.write(f, msegs, *head, safe=PG.SAFE + max(0.0, hi), clear=PG.CLEAR + max(0.0, hi))
        mapped = (flat_f, orig, surf)
    elif p.get("write", {}).get("lift"):                       # the curved inlay's plug backs stand above Z0: rapids raised over them
        lift = float(p["write"]["lift"])
        PG.write(f, segs, *head, safe=PG.SAFE + lift, clear=PG.CLEAR + lift)
    elif p.get("write", {}).get("raw"):                        # a custom NC block (cam_ops.write_raw)
        _CO.write_raw(f, p, head, s)
    elif s.get("heights"):                                     # the job's own rapid heights / park position (dressups.write)
        _DR.write(f, segs, head, s["heights"])
    else:
        PG.write(f, segs, *head)
    tango = _tango_gate(head[-1], f)                           # TASK_011: Tango's controller rules, on the file as written
    fld0 = None
    flip = _flip_source(cozy, doc, s, st) if s["id"] == "S-bottom" else None
    if flip is not None:                                       # side B meets the wood side A left, turned over
        from ..cam import cozycheck_m4 as CC4
        fld0 = sim.field_for(spec)
        ini = CC4.flip_initial(flip, s["stock"][:4], s["stock"][4])
        from scipy.ndimage import map_coordinates
        Xg, Yg = np.meshgrid(fld0.xs, fld0.ys)
        vals = map_coordinates(ini["z"], [(Yg - ini["y0"]) / ini["res"], (Xg - ini["x0"]) / ini["res"]], order=0, mode="constant", cval=np.nan)
        fld0.S = np.where(np.isfinite(vals), vals, fld0.S).astype(np.float32)
        for q in s["programs"]:
            if q["id"] == p["id"]:
                break
            rec = st.get(q["id"]) or {}
            if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
                sim.prestamp(fld0, rec["file"])
    if fld0 is None and p["kind"] == "relief" and p.get("part") != "rough":     # the finish meets the wood the rough left
        fld0 = _relief_start_field(spec, s, p, st, log)
    if p.get("curved"):                                        # our own audit of a curved program, on the wood the setup left
        from . import curved_inlay as CI
        a = CI.audit(f, dict(spec, _id=p["id"]), s, st)
    elif p["kind"] in _CO.KINDS:                               # checklist D 10-20: a 3D op on the wood the setup left (cam_ops.audit)
        a = _CO.audit(cozy, f, spec, s, p, st, field=fld0, pre_cut=flip is not None)
    elif p["kind"] == "sliding_dovetail":                       # on the wood the setup left + the exact section (sliding_dovetail.py)
        from . import sliding_dovetail as SD
        a = SD.audit(f, spec, s, p, st, field=fld0)
    else:
        # F14c: a relief finish's field carries the earlier cut-out's through kerf (prestamped at :1527-1534), so its own
        # audit must judge only where THIS program cut (pre_cut=True) - else it reads the cut-out's floor as a gouge.
        _pre_cut = flip is not None or (fld0 is not None and p["kind"] == "relief" and p.get("part") != "rough")
        a = sim.audit(mapped[0] if mapped else f, spec, field=fld0, pre_cut=_pre_cut)
    if mapped:
        from . import probegrid as PGR
        mc = PGR.check_mapping(f, mapped[1], mapped[2])
        a["surface_mapping"] = {k: v for k, v in mc.items() if k != "fails"}
        if not mc["pass_"]:
            a["pass_"] = False
            a["fails"] = list(a["fails"]) + mc["fails"]
    fld = a.pop("field")
    pic = os.path.join(run, "own_audit.png")
    _picture(fld, s["stock"], pic, f"{p['file']} - own audit (this program alone)")
    log(f"{p['id']}: own audit {'PASS' if a['pass_'] else 'FAIL'} gouge {a['gouge_in']} uncut {a['uncut_pct']} %")
    if a.get("tabs"):
        log(f"{p['id']}: {a['tabs']['message']}")
    # CozyCheck: every earlier program of this setup (already green, their checked files) + this one, wood carried in order.
    # For large reliefs (area >= 200 sq in), reuse the previous green op's saved after_wood.npz and 0.02 in grid so CozyCheck finishes in seconds instead of timing out.
    files = []
    prev_npz = None
    after_prev = []
    for q in s["programs"]:
        if q["id"] == p["id"]:
            break
        rec = st.get(q["id"]) or {}
        if rec.get("file") and os.path.exists(rec["file"]):
            files.append(rec["file"])
            cand = _after_wood(rec)
            if rec.get("pass") and os.path.exists(cand):
                prev_npz = cand
                after_prev = []
            else:
                after_prev.append(rec["file"])
    large = _large_relief(p, s["stock"])
    if large and prev_npz and flip is None:
        files = after_prev + [f]
    else:
        files.append(f)
    extra = {str(n): dict(shape=B.bit(n)["shape"], dia=B.bit(n)["dia"], angle=B.bit(n).get("angle"), load_limit=B.LOAD_LIMIT.get(n),
                          peck_max=B.PECK_MAX.get(n))
             for n in {p["tool"]} | {(st.get(q["id"]) or {}).get("tool") for q in s["programs"] if (st.get(q["id"]) or {}).get("tool")}
             if n not in cozycheck_catalog()}          # every bit the read-only CozyCheck catalog does not know
    _cc_res = 0.005 if p["kind"] in ("vcarve", "engrave") else (0.02 if large else 0.01)
    job = dict(name=f"{s['job']} - {p['label']}", slug="check", res=_cc_res,
               stock=dict(rect=[x0, y0, x1, y1], top=0.0, bottom=-T), floor=-(T + 0.035), keepouts=s["keepouts"],
               domain=[max(-1.0, x0 - 1.0), max(-1.0, y0 - 1.0), min(48.5, x1 + 1.0), min(48.5, y1 + 1.0)],   # the blank + 1 in, not the whole travel
               programs=[dict(file=q.replace("\\", "/"), expect_offset="G54") for q in files])
    job["programs"][-1].update(picture="after.png", picture_title=f"{p['file']} - simulated wood after this program")
    inputs = dict(jobs=[job], extra_tools=extra)
    if flip is not None:                                       # CozyCheck M4 (a copy of CozyCheck that can start from side A's wood)
        inputs.update(m4=True)
        job["stock"]["initial_from"] = dict(npz=flip, rect=list(s["stock"][:4]), T=s["stock"][4])
    elif large and prev_npz:
        inputs.update(m4=True)
        job["stock"]["initial_from"] = dict(npz=prev_npz, rect=list(s["stock"][:4]), T=s["stock"][4], same_side=True)
    c = _wait_long(cozy, loader.run(cozy, "cozycheck_vbits", inputs, out_dir=os.path.join(run, "cozycheck_run"),
                                    time_limit=_check_limit()), _check_limit())
    if c["status"] != "done":
        raise RuntimeError(f"cozycheck {c['status']}: {c.get('error')}")
    cc = next((q for q in c["result"]["result"]["jobs"][0]["programs"] if q["program"] == p["file"]), None)
    fails = list(tango) + ([] if a["pass_"] else ["own audit: " + x for x in a["fails"]])
    if cc is None:
        fails.append("no CozyCheck result")
    elif cc.get("pass_") is not True:
        fails += ["CozyCheck: " + x for x in (cc.get("fails") or ["FAIL"])]
    cc_pic = os.path.join(c["result"]["out_dir"], "check", "after.png")
    return dict(inputs_hash=_inputs_hash(s, p), file=f, sha=_file_hash(f), tool=p["tool"], pass_=not fails, fails=fails,
                audit={k: v for k, v in a.items() if k != "fails"}, cozycheck=dict(pass_=bool(cc and cc.get("pass_")), masso_min=(cc or {}).get("masso_est_min"),
                                                                                    max_load=(cc or {}).get("max_load_in2"), warnings=(cc or {}).get("warnings")),
                masso_min=(cc or {}).get("masso_est_min"), time=time.strftime("%Y-%m-%d %H:%M:%S"), why=p["why"], gen=GEN_VERSION, folder=run,
                picture=cc_pic if os.path.exists(cc_pic) else pic, own_picture=pic, **{"pass": not fails})


def _skipped_record(s, p, run, note, log):
    """TASK_017 (TT121): a rest rough with no wood to cut - GREEN with no program file (nothing goes on the stick), its note said in
    the tree and in READ FIRST; the finish after it works from the rough's own wood (its after_wood.npz, the last green wood)"""
    import shutil as _sh
    _sh.rmtree(os.path.join(run, "NC"), ignore_errors=True)
    with open(os.path.join(run, "SKIPPED.txt"), "w", encoding="utf-8") as fh:
        print(f"{p['id']}: {note}", file=fh)
    log(f"{p['id']}: SKIPPED - {note}")
    return dict(inputs_hash=_inputs_hash(s, p), file=None, sha=None, tool=p["tool"], pass_=True, fails=[], skipped=note,
                audit=dict(skipped=note, gouge_in=0.0, uncut_pct=None), cozycheck=dict(pass_=True, masso_min=0.0, skipped=note),
                masso_min=0.0, time=time.strftime("%Y-%m-%d %H:%M:%S"), why=dict(p["why"], skipped=note), gen=GEN_VERSION, folder=run,
                picture=None, own_picture=None, **{"pass": True})


def rotary_design(spec, ro, radius):
    """the finished part as the rotary check reads it: radius per (stock angle, X) on CozyCheck M4's grid"""
    from ..cam import cozycheck_m4 as CC4
    from . import rotary as RW
    Zt, rx0, ry0, rres = spec["target"]
    wood = CC4.RotaryWood(ro["dia"], 0.0, ro["length"], 0.02, 1.0, section=ro.get("section"))
    if spec.get("design_cells") == "lowest":
        # a part with walls nearly along the radius (a cabriole's ear undersides, the post's shoulder): the check's 1 deg x 0.02 cells
        # and the development's samples slip against each other there, a right cut reading as a 0.7 in "gouge" (10-22 L13b) - each
        # check cell holds the LOWEST part surface inside it, as much as a cell can honestly say
        from scipy.ndimage import grey_erosion
        Zt = np.where((Zt >= 0).all(axis=0)[None, :], -radius, Zt)          # past the part's ends nothing is the part: any cut there is fine
        rows = int(math.ceil(math.radians(1.0) * radius / rres)) + 2
        Zt = grey_erosion(Zt, size=(rows, int(math.ceil(0.02 / rres)) + 2))
    dr = RW.design_radius(Zt, rx0, ry0, rres, radius, wood.xs, wood.angs)
    if ro.get("section"):                               # a block: past the part the design is the block, not the round (10-22 L13b: its
        dr = np.minimum(dr, wood.R)                     # flats read as a 3.3 in "gouge" at both ends)
    return dict(r=dr, xs=wood.xs, angs=wood.angs)


def _programs_before(s, p):
    out = []
    for q in s["programs"]:
        if q["id"] == p["id"]:
            break
        out.append(q)
    return out


def _rotary_wood_met(s, p, st):
    """the wood the OPS before this program's op left on the rotary: the saved wood (its own audit's rotary_wood.npz) of the last green
    program of an EARLIER op - None when this is the job's first op, or that program saved none.

    TASK_004 (11-22 TT14C): a Twist after a Turned Profile read "GOUGE 0.693 in" - the baluster the Turned Profile had cut, 0.7 under
    the round the twist is drawn on. That wood is not the twist's to answer for (cozycheck_m4.run_rotary, met). An earlier program of
    the SAME op is not excused this way: a rough's gouge into its own op's design still fails the finish that follows it."""
    rec = None
    for q in _programs_before(s, p):
        r_ = st.get(q["id"]) or {}
        if q["op"] != p["op"] and r_.get("pass") and r_.get("file") and os.path.exists(r_["file"]):
            rec = r_
    if rec is None:
        return None
    npz = os.path.join(os.path.dirname(os.path.dirname(rec["file"])), "own_rotary", "rotary_wood.npz")
    return npz if os.path.exists(npz) else None


def _generate_rotary(cozy, doc, s, p, st, log, run, f, segs, spec):
    """a rotary (wrapped) program: written along X at fixed A; our audit = CozyCheck M4's rotary simulation against the WRAPPED design;
    CozyCheck = the same rotary simulation in the plugin process (rules, rapids into wood, the core) - both must pass"""
    from ..cam import cozycheck_m4 as CC4
    from ..plugins import loader
    from . import rotary as RW
    ro = s["rotary"]
    radius = ro["dia"] / 2.0
    # TASK_007 (square stock only): the safe height clears the corners' swing R_diag = S x sqrt(2) / 2; a block swinging past the
    # job's diameter is refused (the uncut wood every pass reads stands at that diameter)
    swing = RW.check_swing(ro, p["id"])
    sq = ro.get("square") if not ro.get("section") else None
    mach = machine_of(cozy, doc)                              # TASK_011: Cash's Masso post, or Tango's Redline post
    if spec.get("twist"):                                      # X, A and Z together (cozy/vector/spiral.py)
        from . import spiral as SP
        SP.write(f, spec["twist"], f"COZY CAD - {s['job'].upper()}", p["label"], f"{s['job']} - {p['label']} (rotary twist)", p["tool"],
                 radius, ro["length"], float(p["eff"]["feed"]), float(p["eff"]["plunge"]), mach, swing=swing, square=sq)
    else:
        RW.write(f, segs, f"COZY CAD - {s['job'].upper()}", p["label"], f"{s['job']} - {p['label']} (rotary)", p["tool"], radius, ro["length"],
                 mach, setup_note=spec.get("setup_note"), section=ro.get("section"), swing=swing, square=sq)
    tango = _tango_gate(mach, f)                               # TASK_011: Tango's controller rules, on the file as written
    earlier = []
    for q in s["programs"]:
        if q["id"] == p["id"]:
            break
        rec = st.get(q["id"]) or {}
        if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
            earlier.append(rec["file"])
    # start from the wood the program before left (its own audit saved it) instead of re-cutting every earlier program from the raw
    # blank, twice (10-22 L13b: the cabriole's 5th program would replay four before it); the earlier ones passed, in order
    init = None
    if earlier:
        npz = os.path.join(os.path.dirname(os.path.dirname(earlier[-1])), "own_rotary", "rotary_wood.npz")
        if os.path.exists(npz):
            init, earlier = npz, []
    from . import cam_rotary_more as _RM                       # R2d: the core radius - the job's, else the rotary's own core rule, said so
    core_r, core_from = ((float(ro["core_r"]), "the job's own core radius") if ro.get("core_r") is not None else
                         (float(_RM.CORE_R), "the rotary's core rule (cam_rotary_more.CORE_R): this job stores no core radius"))
    rot = dict(dia=ro["dia"], x0=0.0, x1=ro["length"], res_x=0.02, res_a=1.0, core_r=core_r,
               section=ro.get("section"),     # a square / glued-up block round its axis (10-22 L13b), else the round blank
               initial=init)
    design = rotary_design(spec, ro, radius) if spec.get("target") is not None else None
    met = _rotary_wood_met(s, p, st) if design is not None else None
    if design is not None and met is None and any(q["op"] != p["op"] for q in _programs_before(s, p)):
        log(f"{p['id']} (rotary): the op before this one saved no wood (own_rotary/rotary_wood.npz) - its cuts are judged with this program's")
    own = CC4.run_rotary(dict(name=f"{s['job']} - {p['label']} (own audit)", out=os.path.join(run, "own_rotary"), rotary=rot, design=design,
                              met=met, tol=0.006, keepouts=s.get("keepouts") or [], programs=[dict(file=x) for x in earlier + [f]]))
    a = dict(pass_=bool(own["pass_all"]), fails=[x for pr in own["programs"] for x in pr["fails"]], gouge_in=own.get("design_gouge_in"),
             uncut_pct=None, design_mean_left_in=own.get("design_mean_left_in"),
             max_load_in2=own["programs"][-1].get("max_load_in2"), warnings=list(own["programs"][-1].get("warnings") or []))   # R2: kept with the audit
    _o = own["programs"][-1]                                   # RF 11-17: what the rotary check DID on this program, for the READ FIRST
    a["checks"] = dict(rotary_check=ROTARY_CHECK_VERSION, tool=_o.get("tool"), load_measured="max_load_in2" in _o, max_load_in2=_o.get("max_load_in2"),
                       load_limit_in2=_o.get("load_limit_in2"), plunges_measured="deep_plunges" in _o, deep_plunges=_o.get("deep_plunges"),
                       plunge_limit_in=_o.get("plunge_limit_in"), turns_tested="table_turns" in _o, table_turns=_o.get("table_turns"),
                       table_turns_tested_low=_o.get("table_turns_tested_low"), table_turns_in_wood=_o.get("table_turns_in_wood"),
                       core_r=core_r, core_from=core_from)                       # R2d: the core the check used, and where it came from
    job = dict(name=f"{s['job']} - {p['label']}", slug="check", rotary=rot, keepouts=s.get("keepouts") or [], programs=[dict(file=x.replace("\\", "/")) for x in earlier + [f]])
    c = _wait_long(cozy, loader.run(cozy, "cozycheck_vbits", dict(jobs=[job], rotary=True), out_dir=os.path.join(run, "cozycheck_run"),
                                    time_limit=_check_limit()), _check_limit())
    if c["status"] != "done":
        raise RuntimeError(f"cozycheck {c['status']}: {c.get('error')}")
    cc = next((q for q in c["result"]["result"]["jobs"][0]["programs"] if q["program"] == os.path.basename(f)), None)
    fails = list(tango) + ([] if a["pass_"] else ["own audit (rotary sim vs the wrapped design): " + x for x in a["fails"]])
    if cc is None:
        fails.append("no CozyCheck result")
    elif cc.get("pass_") is not True:
        fails += ["CozyCheck M4 rotary: " + x for x in (cc.get("fails") or ["FAIL"])]
    pic = os.path.join(run, "own_rotary", "rotary_wood.png")
    log(f"{p['id']} (rotary): {'PASS' if not fails else 'FAIL ' + '; '.join(fails[:2])}" + "".join(f"; {w}" for w in a["warnings"][:2]))
    return dict(inputs_hash=_inputs_hash(s, p), file=f, sha=_file_hash(f), tool=p["tool"], pass_=not fails, fails=fails,
                audit={k: v for k, v in a.items() if k != "fails"}, cozycheck=dict(pass_=bool(cc and cc.get("pass_")), masso_min=(cc or {}).get("masso_est_min")),
                masso_min=(cc or {}).get("masso_est_min"), time=time.strftime("%Y-%m-%d %H:%M:%S"), why=p["why"], gen=GEN_VERSION, folder=run,
                picture=pic, own_picture=pic, rotary_check=ROTARY_CHECK_VERSION, **{"pass": not fails})


def ncgen_tools():
    from ..cam import ncgen
    return set(ncgen.TOOLS)


def cozycheck_catalog():
    """Tool numbers the read-only CozyCheck already knows.

    That checker imports the grain ncgen packet, the same numbers frozen here as TOOLS_ORIGINAL,
    plus relief shapes for T1, T7, T8 and T9. The live library is larger. A bit that is only in the
    live library, such as T3 SHOP-144, is handed over with its shape."""
    from ..cam import ncgen
    return set(ncgen.TOOLS_ORIGINAL) | {1, 7, 8, 9}


def _flip_source(cozy, doc, s, st):
    """side A's final wood (the CozyCheck *_wood.npz of the top setup's last program, all green) for a bottom setup"""
    import glob
    pl = plan(cozy, doc)
    top = next((x for x in pl["setups"] if x["id"] == "S-blank"), None)
    if top is None or not top["programs"]:
        return None
    rec = st.get(top["programs"][-1]["id"]) or {}
    if not rec.get("pass"):
        raise RuntimeError("side A must be green before side B (its wood is where side B starts)")
    npz = glob.glob(os.path.join(rec["folder"], "cozycheck_run", "**", "*_wood.npz"), recursive=True)
    if not npz:
        raise RuntimeError("side A's simulated wood is missing - regenerate side A's last program")
    return npz[0]


def _picture(fld, stock, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    S = fld.S.astype(float)
    gy, gx = np.gradient(S, fld.res)
    shade = np.clip(0.55 + 0.45 * (-gx - gy) / np.sqrt(1 + gx ** 2 + gy ** 2), 0, 1)
    rgb = np.stack([0.85 * shade + 0.1, 0.70 * shade + 0.08, 0.45 * shade + 0.05], -1)
    fig, ax = plt.subplots(figsize=(10, 10 * max(0.3, (fld.ny / max(fld.nx, 1)))))
    ax.imshow(np.clip(rgb, 0, 1), origin="lower", extent=(fld.xs[0], fld.xs[-1], fld.ys[0], fld.ys[-1]))
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("X (in, G54)")
    ax.set_ylabel("Y (in, G54)")
    fig.tight_layout()
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)


@_RD.run                                                     # DATE-1: one job date for the whole run
def generate_all(cozy, doc, log=print, planner=None, progress=None):
    from . import two_sided as _TS
    _TS.refuse_unsafe_moat(cozy, doc, (planner or plan)(cozy, doc))
    out = []
    t = tree(cozy, doc, planner)
    total = sum(len(s["programs"]) for s in t["setups"])
    for s in t["setups"]:
        for q in s["programs"]:
            if progress:
                progress(100 * len(out) / max(1, total), f"Generating {len(out) + 1} of {total}: {q['label']}")
            if q["light"] == "green":
                out.append(dict(program=q["id"], skipped="already green"))
                continue
            r = generate(cozy, doc, q["id"], log, planner)
            out.append(r)
            if not r["pass_"]:
                if progress:
                    progress(100 * len(out) / max(1, total), f"Generate stopped: {q['label']} failed its checks")
                return out
    if progress:
        progress(100, f"Generate done: {total} of {total} programs checked")
    return out


def _refuse_unready_inlay(cozy, doc, pl, CI=None):
    """T49: a curved V-inlay is not RELEASED while (a) its geometry has NO holding seat proof, or (b) its pocket/plug
    fit number (the glue gap) is an engine stand-in (never stated by the operator). Refuses by name; nothing published.
    Extends T21 (the pair-level seat proof) with a distinct 'no seat proof' branch and a stand-in-number branch."""
    if CI is None:
        from . import curved_inlay as CI
    r = cozy.store.recipe(doc)
    for o in [q for q in r.get("ops", []) if q.get("type") == "inlay" and q.get("curved")]:
        if o.get("glue_gap") in (None, ""):
            raise RuntimeError(
                f"{o['id']}: the pocket/plug fit number (glue gap) is an engine STAND-IN (never stated) - a curved "
                f"inlay is not released on stand-in numbers; cut the fit-test coupon, pick the gap and state it; "
                f"nothing published")
        try:
            pr = CI.proof_from_segs(cozy, doc, o["id"])
        except Exception as e:
            raise RuntimeError(f"{o['id']}: no seat proof could be made ({e}) - nothing published")
        if int(pr["samples"]) <= 0:
            raise RuntimeError(f"{o['id']}: no seat proof - the pair gave 0 wall samples to prove the fit; nothing published")
        gap = float(pr["cur"]["gap"])
        if not (pr["wall_gap_max_in"] <= gap and pr["wall_gap_min_in"] >= -0.006 and abs(pr["seat_error_in"]) <= 0.01):
            raise RuntimeError(
                f"{o['id']}: the pair-level seat proof does not hold - the plug's walls lie up to "
                f"{pr['wall_gap_max_in']} in off the pocket's walls (glue gap {gap} in), it seats "
                f"{pr['seat_error_in']:+.4f} in from where the geometry says, at {pr['samples']} points - the plug "
                f"would not seat; nothing published")


# ------------------------------------------------------------------------------------------------ publish (all green)
@_RD.run                                                     # DATE-1: one job date for the whole run
def _refuse_unpublishable(cozy, doc, q, rec, staged):
    """TASK_013: the last word before a program goes into the shop packet, on the STAGED copy - nothing published when
    * its record is not a verified PASS (no own-audit pass, any fail left on it, or CozyCheck not PASS) - a stale "green" never ships;
    * its file is for the other machine: a Tango job ships only "Tango - ... .ngc" programs that pass the Redline gate again here, a Cash
      job only ".nc" programs that do not name Tango (a .ngc on Cash's stick, or a .nc on Tango's, is the wrong controller)"""
    name = q["file"]
    if not rec.get("pass") or rec.get("fails") or (rec.get("cozycheck") or {}).get("pass_") is False:
        raise RuntimeError(f"{name}: not a verified PASS (own audit + CozyCheck) - nothing published")
    mach = machine_of(cozy, doc)
    if _RL.is_tango(mach):
        bad = _RL.check_file(staged, mach)
        if bad:
            raise RuntimeError(f"{name}: Tango (Redline RTS-2) refuses it - {'; '.join(bad[:3])} - nothing published")
    elif not name.lower().endswith(".nc") or name.startswith("Tango - "):
        raise RuntimeError(f"{name}: a Cash (Masso G3) job publishes .nc programs only - nothing published")


def _publish_skipped(t, st):
    """TASK_017: the tree without the SKIPPED programs (no file to ship); each one's note is added to the Why lines of the next program
    of its op (the finish), so READ FIRST says the rest rough was not needed and why"""
    setups = []
    for s in t["setups"]:
        progs, carry = [], {}
        for q in s["programs"]:
            note = (st.get(q["id"]) or {}).get("skipped")
            if note:
                carry.setdefault(q["op"], []).append(f"SKIPPED {q['label']} (T{q['tool']}): {note}")
                continue
            if carry.get(q["op"]):
                q = dict(q, why=dict(q["why"], **{f"skipped_{i + 1}": w for i, w in enumerate(carry.pop(q["op"]))}))
            progs.append(q)
        setups.append(dict(s, programs=progs))
    return dict(t, setups=setups)


def publish(cozy, doc, dest_nc, planner=None, readfirst=None, deliver=None):
    """deliver: what takes the staged run to dest_nc (default: publish.publish). A body publish passes its own, so that every job
    is staged and everything is checked before anything is written (cam.body_jobs.publish)"""
    from .. import publish as pub
    if readfirst is None and cozy.store.recipe(doc).get("tilted"):     # the leaf angle first in a tilted-leaf job's READ FIRST
        from . import tilted_leaf as TL
        readfirst = TL.readfirst
    with doc_lock(doc):
        pl = (planner or plan)(cozy, doc)
        t = _tree(cozy, doc, pl)
        if not t["all_green"]:
            bad = [f"{q['id']} ({q['light']})" for s in t["setups"] for q in s["programs"] if q["light"] != "green"]
            raise RuntimeError(f"not every program is green: {bad} - nothing published")
        from . import curved_inlay as _CI     # T49: no release on no seat proof / stand-in fit numbers
        _refuse_unready_inlay(cozy, doc, pl, _CI)
        from . import holddown_safety as _HS                        # Sawyer's L14 #168 (10-23): checked again - nothing published
        _HS.refuse_if_unsafe(cozy, doc, pl, "Publish")
        from . import two_sided as _TS
        _TS.refuse_unsafe_moat(cozy, doc, pl)
        t = _DR.publish_tree(t, {p["id"] for s in pl["setups"] for p in s["programs"] if p.get("merged_into")})   # merged: its parts stay home
        st = load_state(cozy, doc)
        t = _publish_skipped(t, st)                               # TASK_017: a skipped rest rough ships nothing, its note is said
        out = cozy.store.p(doc, "cam", "vector", "publish-" + time.strftime("%Y%m%d-%H%M%S"))
        base, k = out, 1
        while os.path.exists(out):                                # TASK_013: a second Publish in the same second (a refused one,
            k += 1                                                # then the retry) gets its own staging folder, not a FileExistsError
            out = f"{base}-{k}"
        nc = os.path.join(out, "NC")
        os.makedirs(nc)
        files, progs = [], []
        for s in t["setups"]:
            for q in s["programs"]:
                rec = st[q["id"]]
                if _file_hash(rec["file"]) != rec["sha"]:
                    raise RuntimeError(f"{q['file']} changed on disk after it was checked - regenerate it")
                dst = os.path.join(nc, q["file"])
                shutil.copy2(rec["file"], dst)
                if _file_hash(dst) != rec["sha"]:
                    raise RuntimeError(f"{q['file']}: the staged copy does not match the checked file - nothing published")
                _refuse_unpublishable(cozy, doc, q, rec, dst)
                files.append(q["file"])
                progs.append(dict(program=q["file"], tool=q["tool"], pass_=True, masso_est_min=rec["masso_min"], fails=[]))
        summary = dict(doc=doc, date=t["date"], nc_dir=nc, files=files, machine=machine_of(cozy, doc).get("short") or "Cash", all_pass=True, cozycheck=dict(jobs=[dict(programs=progs)], pass_all=True),
                       joinery=dict(programs=[dict(file=f, audit={"pass": True}) for f in files], all_pass=True), relief=dict(audit={"pass": False}, files=[]))
        from . import readfirst as RF
        extra = (readfirst or RF.write)(cozy, doc, t, st, out)
        man = (deliver or pub.publish)(summary, dest_nc, extra, cozy.caller)
        for e in extra:                                           # the simulation pictures go along, under their own names
            pass
        man["read_first"] = [os.path.basename(e) for e in extra]
        man["machine"] = summary["machine"]                       # TASK_013: the packet says which machine it is for
        return man
