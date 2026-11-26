"""4-SIDED TURN METHOD (0 / 90 / 180 / 270 deg indexed 3D carving on a square blank).

Standing shop rule (joe-four-turn-method-channel-and-workholding, 11-22-2026):
  1. Four 90-degree indexed setups on a square-section blank (W = length along X, H = T = square section S).
     Supports blanks up to 46 in long on Cash's adjustable-height lift table (44 in carved + 1 in square stock each end).
  2. MANDATORY 1 in square clamping & indexing blocks on BOTH ends (X in [0 .. end_block] and [W - end_block .. W]).
     Those end blocks stay 100 % untouched square stock so all four 90 deg turns register dead-flat against the fence
     and hold-down clamps, with integral tenon sprues holding the carved part centered until trimmed at the saws.
  3. Each turn cuts down to centerline + overlap (S/2 + 1/16 in, never through the bottom of the S-thick blank) using
     the proven relief rough -> rest-rough -> ball-finish cascade, audited by both our own heightfield check and CozyCheck
     for Cash (.nc) and Tango (.ngc).

This file holds TWO ways to carve the four faces. The one above is the FLAT-BED method (the `four_turn` op: helper /
plan_four_turn). The ROTARY method (A axis, Rotary 3D) is in the second half of the file: new_job / development, with
a_turns / corner_report - the check that every A turn clears the square's corners."""
import copy
import hashlib
import json
import math
import os
import re
import struct
import time

import numpy as np

from ..units import frac, parse as _size
from . import bits as B
from . import geom as G

ANGLES = (0, 90, 180, 270)
MIN_END_BLOCK = 1.0       # mandatory >= 1 in untouched square block at BOTH ends
DEFAULT_OVERLAP = 0.0625  # 1/16 in past centerline so adjacent 90 deg turns meet cleanly
DEFAULT_SPRUE = 0.75      # 3/4 in x 3/4 in end-tenon sprue connecting carved part into both 1 in end blocks


def validate_four_turn_blank(stock, end_block=MIN_END_BLOCK, carved_length=None):
    """Verify the blank has a square cross-section (H == T within 1/32 in) and >= 1 in square blocks on BOTH ends."""
    w = float(stock["w"])
    h = float(stock["h"])
    t = float(stock["t"])
    eb = float(end_block)
    if eb < MIN_END_BLOCK - 1e-6:
        raise ValueError(
            f"4-Sided Turn end block {frac(eb)} in is under 1 in: mandatory 1 in square stock is required on BOTH ends "
            "for 90 deg indexing and clamping"
        )
    if abs(h - t) > 0.032:
        raise ValueError(
            f"4-Sided Turn needs square stock (depth Y = thickness Z), got {frac(w)} x {frac(h)} x {frac(t)} in "
            f"- set H and T equal (e.g. {frac(w)} x {frac(max(h, t))} x {frac(max(h, t))} in)"
        )
    if carved_length is not None:
        cl = float(carved_length)
        need_w = cl + 2.0 * eb
        if w < need_w - 1e-6:
            raise ValueError(
                f"4-Sided Turn refused: a {frac(cl)} in carved part needs {frac(eb)} in square clamping blocks on BOTH ends "
                f"(minimum blank length {frac(need_w)} in, got {frac(w)} in)"
            )
    if w < 2.0 * eb + 1.0 - 1e-6:
        raise ValueError(
            f"4-Sided Turn blank length {frac(w)} in leaves less than 1 in to carve between the two {frac(eb)} in square end blocks"
        )
    return w, h, eb


def _load_stl_tris(stl_path):
    """Read binary or ASCII STL triangles as float64 (N, 3, 3) in inches (auto-converting mm STLs when > 60 units)."""
    with open(stl_path, "rb") as f:
        raw = f.read()
    if len(raw) >= 84:
        n = struct.unpack("<I", raw[80:84])[0]
        if 0 < n <= 5_000_000 and 84 + n * 50 == len(raw):
            dt = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
            tris = np.frombuffer(raw, dtype=dt, offset=84, count=n)["v"].astype(np.float64).copy()
        else:
            tris = _parse_ascii_stl(raw.decode("utf-8", errors="ignore"))
    else:
        tris = _parse_ascii_stl(raw.decode("utf-8", errors="ignore"))
    if len(tris) == 0:
        raise ValueError(f"{stl_path}: STL has 0 triangles")
    pts = tris.reshape(-1, 3)
    span = float((pts.max(axis=0) - pts.min(axis=0)).max())
    # SolidCraft exports meshes in mm; if longest dimension > 50, convert mm -> inches unless flagged.
    if span > 50.0:
        tris /= 25.4
    return tris


def _parse_ascii_stl(txt):
    verts = []
    for line in txt.splitlines():
        s = line.strip()
        if s.lower().startswith("vertex "):
            p = s.split()
            if len(p) >= 4:
                verts.append([float(p[1]), float(p[2]), float(p[3])])
    n = (len(verts) // 3) * 3
    if n == 0:
        return np.zeros((0, 3, 3), dtype=np.float64)
    return np.asarray(verts[:n], dtype=np.float64).reshape(-1, 3, 3)


def _rasterize_top_z(tris, xs, ys, floor_z):
    """Rasterize highest Z of triangles (N, 3, 3) onto grid (len(ys), len(xs)), initialized to floor_z."""
    nx, ny = len(xs), len(ys)
    x0, y0 = float(xs[0]), float(ys[0])
    res = float(xs[1] - xs[0]) if nx > 1 else 0.025
    Z = np.full((ny, nx), float(floor_z), dtype=np.float64)

    # Keep only triangles whose top vertex is above floor_z
    tmax_z = tris[:, :, 2].max(axis=1)
    active = tris[tmax_z > floor_z + 1e-6]
    if len(active) == 0:
        return Z

    x_min = np.clip(np.floor((active[:, :, 0].min(axis=1) - x0) / res).astype(int), 0, nx - 1)
    x_max = np.clip(np.ceil((active[:, :, 0].max(axis=1) - x0) / res).astype(int), 0, nx - 1)
    y_min = np.clip(np.floor((active[:, :, 1].min(axis=1) - y0) / res).astype(int), 0, ny - 1)
    y_max = np.clip(np.ceil((active[:, :, 1].max(axis=1) - y0) / res).astype(int), 0, ny - 1)

    for idx in range(len(active)):
        ix0, ix1 = int(x_min[idx]), int(x_max[idx])
        iy0, iy1 = int(y_min[idx]), int(y_max[idx])
        if ix1 < ix0 or iy1 < iy0:
            continue
        p0, p1, p2 = active[idx]
        denom = (p1[1] - p2[1]) * (p0[0] - p2[0]) + (p2[0] - p1[0]) * (p0[1] - p2[1])
        if abs(denom) < 1e-12:
            continue
        gx = xs[ix0:ix1 + 1]
        gy = ys[iy0:iy1 + 1]
        GX, GY = np.meshgrid(gx, gy)
        w0 = ((p1[1] - p2[1]) * (GX - p2[0]) + (p2[0] - p1[0]) * (GY - p2[1])) / denom
        w1 = ((p2[1] - p0[1]) * (GX - p2[0]) + (p0[0] - p2[0]) * (GY - p2[1])) / denom
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-5) & (w1 >= -1e-5) & (w2 >= -1e-5)
        if not inside.any():
            continue
        zt = w0 * p0[2] + w1 * p1[2] + w2 * p2[2]
        patch = Z[iy0:iy1 + 1, ix0:ix1 + 1]
        Z[iy0:iy1 + 1, ix0:ix1 + 1] = np.where(inside, np.maximum(patch, zt), patch)
    return Z


def build_four_turn_maps(cozy, doc, recipe, op, res=0.025):
    """Generate (or reuse cached) 4 rotated heightmaps (0, 90, 180, 270 deg) with untouched 1 in square end blocks."""
    st = recipe["stock"]
    eb = _size(op.get("end_block", MIN_END_BLOCK))
    carved_req = _size(op["carved_length"]) if op.get("carved_length") not in (None, "") else None
    w, s, eb = validate_four_turn_blank(st, eb, carved_req)
    overlap = _size(op.get("overlap", DEFAULT_OVERLAP))
    sprue = _size(op.get("sprue", DEFAULT_SPRUE))
    # Hard Rule #9: never cut all the way through the S-thick square blank on any single turn
    max_cut_depth = min(s / 2.0 + overlap, s - 0.25)
    if max_cut_depth <= 0.0625:
        raise ValueError(f"4-Sided Turn blank section {frac(s)} in is too thin to leave backing / sprue wood")

    stl_rel = op.get("stl") or op.get("file")
    if not stl_rel:
        raise ValueError(f"{op.get('id', 'four_turn')}: give a 3D mesh / body (`stl`) or select a body in the design")
    stl_path = stl_rel if os.path.isabs(stl_rel) else cozy.store.p(doc, *stl_rel.split("/"))
    if not os.path.exists(stl_path):
        raise FileNotFoundError(f"4-Sided Turn mesh not found: {stl_path}")

    # 11-25: a body that does not fit the blank is REFUSED - it is the part Joe drew, at the size he drew it. It is shrunk to fit
    # only when the op asks (fit_length / fit_section), and then the Why says by how much. (It was shrunk without a word.)
    fit_len, fit_sec = bool(op.get("fit_length", False)), bool(op.get("fit_section", False))
    with open(stl_path, "rb") as fh:
        stl_sha = hashlib.sha256(fh.read()).hexdigest()[:12]
    cfg_key = hashlib.sha256(
        json.dumps([stl_sha, round(w, 4), round(s, 4), round(eb, 4), round(max_cut_depth, 4), round(sprue, 4), round(res, 4),
                    fit_len, fit_sec]).encode()
    ).hexdigest()[:10]

    assets_dir = cozy.store.p(doc, "assets")
    os.makedirs(assets_dir, exist_ok=True)
    rel_files = {deg: f"assets/{op['id']}_turn{deg}_{cfg_key}.npy" for deg in ANGLES}
    if all(os.path.exists(cozy.store.p(doc, *rf.split("/"))) for rf in rel_files.values()):
        with open(os.path.splitext(cozy.store.p(doc, *rel_files[0].split("/")))[0] + ".json", encoding="utf-8") as mf:
            fit = json.load(mf).get("fit")
        return dict(files=rel_files, w=w, section=s, end_block=eb, cut_depth=max_cut_depth, sprue=sprue, sha=cfg_key, fit=fit)
    fit = []

    tris = _load_stl_tris(stl_path)
    pts = tris.reshape(-1, 3)
    ext = pts.max(axis=0) - pts.min(axis=0)
    long_ax = int(np.argmax(ext))
    if long_ax == 1:
        tris = tris[:, :, [1, 2, 0]]
    elif long_ax == 2:
        tris = tris[:, :, [2, 0, 1]]

    pts = tris.reshape(-1, 3)
    x0, x1 = float(pts[:, 0].min()), float(pts[:, 0].max())
    part_len = x1 - x0
    avail_len = w - 2.0 * eb
    if part_len > avail_len + 1e-3:
        # Scale / fit along X only if user requested auto_fit, else refuse if part exceeds carved window
        if fit_len:
            scale_x = avail_len / max(part_len, 1e-6)
            tris[:, :, 0] = eb + (tris[:, :, 0] - x0) * scale_x
            fit.append(f"the body is {frac(part_len)} in long - shrunk along its length to the {frac(avail_len)} in between the end "
                       "blocks (fit_length asked)")
        else:
            raise ValueError(
                f"3D body is {frac(part_len)} in long, exceeding the {frac(avail_len)} in carved window inside a "
                f"{frac(w)} in blank with two {frac(eb)} in square end blocks (grow blank to {frac(part_len + 2.0 * eb)} in)"
            )
    else:
        tris[:, :, 0] = eb + 0.5 * (avail_len - part_len) + (tris[:, :, 0] - x0)

    # Center Y and Z around centerline (0, 0) in local part coords before rotating
    pts = tris.reshape(-1, 3)
    yc = 0.5 * (float(pts[:, 1].min()) + float(pts[:, 1].max()))
    zc = 0.5 * (float(pts[:, 2].min()) + float(pts[:, 2].max()))
    tris[:, :, 1] -= yc
    tris[:, :, 2] -= zc

    # Fit cross-section inside square blank if marginally oversized, else validate
    max_r_yz = float(max(np.abs(tris[:, :, 1]).max(), np.abs(tris[:, :, 2]).max()))
    half_s = 0.5 * s - 0.03125
    if max_r_yz > half_s + 1e-6:
        if not fit_sec:
            raise ValueError(
                f"3D body is {frac(2.0 * max_r_yz)} in across - more than a {frac(s)} in square holds with 1/32 in of wood left around "
                f"it (grow the square blank to {frac(math.ceil((2.0 * max_r_yz + 0.0625) * 8.0) / 8.0)} in)"
            )
        scale_yz = half_s / max(max_r_yz, 1e-6)
        tris[:, :, 1] *= scale_yz
        tris[:, :, 2] *= scale_yz
        fit.append(f"the body is {frac(2.0 * max_r_yz)} in across - shrunk across to {frac(2.0 * half_s)} in to fit the {frac(s)} in "
                   "square (fit_section asked)")
    fit = "; ".join(fit) or None

    xs = np.arange(0.0, w + 1e-9, res)
    ys = np.arange(0.0, s + 1e-9, res)
    floor_local = half_s - max_cut_depth  # in centered coords where top of blank is +s/2

    # Build end-block & sprue mask along X
    in_end_block = (xs < eb + 1e-6) | (xs > w - eb - 1e-6)
    sprue_zone = ((xs >= eb) & (xs <= eb + 0.375)) | ((xs >= w - eb - 0.375) & (xs <= w - eb))
    sprue_half = 0.5 * sprue

    for deg in ANGLES:
        rad = math.radians(-deg)
        c, sn = math.cos(rad), math.sin(rad)
        rot = tris.copy()
        y_old = tris[:, :, 1]
        z_old = tris[:, :, 2]
        rot[:, :, 1] = c * y_old - sn * z_old + 0.5 * s
        rot[:, :, 2] = sn * y_old + c * z_old

        z_centered = _rasterize_top_z(rot, xs, ys, floor_local)
        # Convert centered Z (blank top = +s/2) to relief Z <= 0 below blank top
        Z = np.clip(z_centered - 0.5 * s, -max_cut_depth, 0.0)

        # Enforce integral tenon sprues at both transitions into the 1 in square end blocks
        if sprue > 0.0:
            y_in_sprue = np.abs(ys - 0.5 * s) <= sprue_half
            sprue_top = np.clip(sprue_half - 0.5 * s, -max_cut_depth, 0.0)
            for ix in np.where(sprue_zone)[0]:
                Z[y_in_sprue, ix] = np.maximum(Z[y_in_sprue, ix], sprue_top)

        # Enforce 100 % untouched full square stock on BOTH 1 in end blocks and outer Y rim guard
        Z[:, in_end_block] = 0.0

        dst = cozy.store.p(doc, *rel_files[deg].split("/"))
        np.save(dst, Z.astype(np.float32))
        with open(os.path.splitext(dst)[0] + ".json", "w", encoding="utf-8") as mf:
            json.dump(
                dict(
                    res_in=res,
                    absolute=True,
                    x0=0.0,
                    y0=0.0,
                    turn_deg=deg,
                    end_block_in=eb,
                    cut_depth_in=max_cut_depth,
                    fit=fit,
                    note=f"4-Sided Turn {deg} deg indexed heightmap ({frac(eb)} in square blocks kept at both ends)",
                ),
                mf,
                indent=1,
            )

    return dict(files=rel_files, w=w, section=s, end_block=eb, cut_depth=max_cut_depth, sprue=sprue, sha=cfg_key, fit=fit)


def helper(cozy, recipe, op, vectors, eff, why, region):
    """Decision helper for `four_turn`: validates square stock + 1 in end blocks on BOTH ends, builds the 4 turn maps,
    and delegates tool/feed selection to the proven relief cascade."""
    doc = recipe["name"]
    info = build_four_turn_maps(cozy, doc, recipe, op)
    w, s, eb, deep = info["w"], info["section"], info["end_block"], info["cut_depth"]
    mat = recipe.get("material", "pine")

    eff["end_block"] = eb
    eff["cut_depth"] = round(deep, 4)
    eff["turn_files"] = info["files"]
    eff["turn_sha"] = info["sha"]
    eff["sprue"] = info["sprue"]
    if info.get("fit"):
        why["fit"] = info["fit"]
    why["end_block"] = (
        f"MANDATORY {frac(eb)} in full square stock kept untouched on BOTH ends (X 0..{frac(eb)} and "
        f"{frac(w - eb)}..{frac(w)} of the {frac(w)} x {frac(s)} x {frac(s)} in blank) for dead-flat 90 deg clamping & indexing"
    )
    why["turns"] = (
        f"4 indexed setups (0, 90, 180, 270 deg), each carving down to {frac(deep)} in (centerline {frac(s / 2.0)} + 1/16 in overlap, "
        f"leaving {frac(s - deep)} in solid wood below each turn)"
    )

    # Pick bits with sufficient reach for `deep` (same proven rules as workspace.py relief)
    if op.get("tool"):
        eff["tool"] = int(op["tool"])
        why["tool"] = f"asked for T{eff['tool']}"
    elif deep > B.reach(7) + 1e-6:
        eff["tool"] = 29
        why["tool"] = f"T29 1/2 long-reach ball (4-1/2 in reach) auto-selected for {frac(deep)} in 4-turn carving depth"
    elif s >= 1.0 - 1e-6 and 29 in B.BITS:
        eff["tool"] = 29
        why["tool"] = (
            f"T29 1/2 long-reach ball auto-selected for {frac(s)} in square 4-Sided Turn "
            f"(clears steep curved sides cleanly where T7 1/4 ball leaves > 3% uncut)"
        )
    else:
        eff["tool"] = 7
        why["tool"] = "T7 1/4 ball finishes all 4 indexed turns"

    t2_safe = B.reach(2) - 0.125
    if op.get("rough_tool"):
        eff["rough_tool"] = int(op["rough_tool"])
    elif deep > B.reach(1) + 1e-6:
        eff["rough_tool"] = 47
    elif deep > B.reach(2) + 1e-6 or (w * s) >= 96.0:
        eff["rough_tool"] = 1
    elif deep > t2_safe + 1e-6:
        eff["rough_tool"] = 3
    else:
        eff["rough_tool"] = 2
    why["rough_tool"] = f"T{eff['rough_tool']} flat z-level roughs each of the 4 turns inside the middle carved window"

    eff["angle"] = float(op.get("angle", 0.0))  # along-grain X raster on legs/posts leaves cleaner grain lines!
    eff["stepover"] = _size(op.get("stepover", 0.03))
    eff["allowance"] = _size(op.get("allowance", 0.02))
    why["angle"] = f"finish rasters at {eff['angle']:g} deg (along grain on 4-turn legs/posts), {eff['stepover']} stepover"
    why["allowance"] = f"rough leaves {eff['allowance']} in skin for the ball finish"

    try:
        f, src = B.feeds(cozy.shop, eff["tool"], "relief_finish", mat)
    except KeyError:
        f, src = B.feeds(cozy.shop, eff["tool"], "relief_detail" if eff["tool"] == 8 else "relief_fine_detail", mat)
    fr, srcr = B.feeds(cozy.shop, eff["rough_tool"], "relief_rough", mat)
    eff["rough_feeds"] = dict(fr)
    why["rough_feeds"] = f"rough: {srcr}"

    if eff["rough_tool"] in (1, 47) and B.bit(eff["tool"])["dia"] <= 0.26:
        rr = 2 if deep <= t2_safe + 1e-6 else (3 if deep <= B.reach(3) - 0.125 + 1e-6 else None)
        eff["rest_rough_tool"] = rr
        if rr is not None:
            frr, srcrr = B.feeds(cozy.shop, rr, "relief_rough", mat)
            eff["rest_rough_feeds"] = dict(frr)
            why["rest_rough_tool"] = f"T{rr} 1/4 in upcut rest-roughs valleys T{eff['rough_tool']} could not enter ({srcrr})"
    else:
        eff["rest_rough_tool"] = None

    for key in ("tool", "rough_tool", "rest_rough_tool"):
        if eff.get(key) and deep > B.reach(eff[key]) + 1e-6:
            raise ValueError(
                f"4-Sided Turn cuts {deep:.3f} in deep per side - past the {B.reach(eff[key])} in reach of T{eff[key]} "
                f"({B.bit(eff[key])['label']}); pick T47 / T29 long-reach bits"
            )
    return f, src


def plan_four_turn(cozy, doc, recipe, base_setup, setups, date, helper_op):
    """Expand each `four_turn` op into 4 sequential indexed setups (turn_0, turn_90, turn_180, turn_270) with clamp keepouts
    strictly on the two 1 in square end blocks and bounded carving windows in between."""
    import re
    from ..post.masso import program_name
    from .workspace import name_machine

    ft_ops = [o for o in recipe["ops"] if o["type"] == "four_turn"]
    if not ft_ops:
        return setups

    # Keep any non-four_turn setups untouched; remove placeholder programs from `four_turn` if any
    out_setups = []
    for s in setups:
        rem = [q for q in s["programs"] if q.get("kind") != "four_turn"]
        if rem:
            s2 = copy.deepcopy(s)
            s2["programs"] = rem
            out_setups.append(s2)

    mach_short = name_machine(recipe)
    st = recipe["stock"]
    sx, sy, w, h, t = float(st["x"]), float(st["y"]), float(st["w"]), float(st["h"]), float(st["t"])
    stock_box = [sx, sy, sx + w, sy + h, t]

    for op in ft_ops:
        eff, why = helper_op(cozy, recipe, op, [])[:2]
        eb = float(eff["end_block"])
        deep = float(eff["cut_depth"])
        # Clamps sit strictly on the centers of the two 1 in square end blocks (in G54 coords: sx + eb/2, sx + w - eb/2)
        clamp_r = min(0.35, 0.4 * eb)
        keepouts = [
            dict(type="circle", name="left 1 in end-block clamp", x=round(sx + 0.5 * eb, 4), y=round(sy + 0.5 * h, 4), r=round(clamp_r, 4), floor=0.0),
            dict(type="circle", name="right 1 in end-block clamp", x=round(sx + w - 0.5 * eb, 4), y=round(sy + 0.5 * h, 4), r=round(clamp_r, 4), floor=0.0),
        ]
        # Carved window in G54 coordinates leaves BOTH 1 in square end blocks + bit radius margin 100 % clear of clamps
        bit_r = 0.5 * max(B.bit(eff["tool"])["dia"], B.bit(eff["rough_tool"])["dia"])
        x_lo = eb + bit_r + 0.04
        x_hi = w - eb - bit_r - 0.04
        y_lo = bit_r + 0.04
        y_hi = h - bit_r - 0.04
        if x_hi <= x_lo + 0.25 or y_hi <= y_lo + 0.25:
            raise ValueError(
                f"4-Sided Turn carved window ({frac(max(0.0, x_hi - x_lo))} x {frac(max(0.0, y_hi - y_lo))} in) is too narrow for "
                f"T{eff['rough_tool']} — grow the square blank"
            )
        window_vec = [dict(
            layer=f"{op['id']}_window",
            closed=True,
            pts=[[sx + x_lo, sy + y_lo], [sx + x_hi, sy + y_lo], [sx + x_hi, sy + y_hi], [sx + x_lo, sy + y_hi]],
        )]

        def _clean_nm(raw_nm):
            s_nm = re.sub(r"(\d+)/(\d+)", r"\1-\2", raw_nm)
            return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", s_nm).strip()

        for turn_idx, deg in enumerate(ANGLES, start=1):
            rel_file = eff["turn_files"][deg]
            turn_id = f"{op['id']}_turn_{deg}" if len(ft_ops) > 1 else f"turn_{deg}"
            rel_op = dict(
                id=f"{op['id']}_t{deg}",
                type="relief",
                file=rel_file,
                x=0.0,
                y=0.0,
                depth=deep,
                tool=eff["tool"],
                rough_tool=eff["rough_tool"],
                angle=eff["angle"],
                stepover=eff["stepover"],
                allowance=eff["allowance"],
            )
            reff, rwhy = helper_op(cozy, recipe, rel_op, window_vec)[:2]
            rwhy["four_turn"] = (
                f"{mach_short} 4-Sided Turn {turn_idx}/4 ({deg} deg): clamp on BOTH {frac(eb)} in square end blocks "
                f"(X 0..{frac(eb)} and {frac(w - eb)}..{frac(w)}), roll 90 deg against fence between turns"
            )
            if why.get("fit"):
                rwhy["fit"] = why["fit"]

            progs = []
            if reff.get("needs_rough", True):
                lbl_r = f"Turn {turn_idx} {deg}deg Rough"
                progs.append(dict(
                    id=f"{op['id']}_t{deg}/rough",
                    op=op["id"],
                    kind="relief",
                    part="rough",
                    face="top",
                    label=lbl_r,
                    tool=reff["rough_tool"],
                    file=program_name(_clean_nm(f"{recipe['name']} {lbl_r}"), date, machine=mach_short),
                    eff=reff,
                    why=rwhy,
                    vectors=window_vec,
                    geo=window_vec,
                    prov=dict(turn_deg=deg, file=rel_file, sha=eff.get("turn_sha")),
                ))
                if reff.get("rest_rough_tool"):
                    lbl_rr = f"Turn {turn_idx} {deg}deg Rest Rough"
                    progs.append(dict(
                        id=f"{op['id']}_t{deg}/rest_rough",
                        op=op["id"],
                        kind="relief",
                        part="rest_rough",
                        face="top",
                        label=lbl_rr,
                        tool=reff["rest_rough_tool"],
                        file=program_name(_clean_nm(f"{recipe['name']} {lbl_rr}"), date, machine=mach_short),
                        eff=reff,
                        why=rwhy,
                        vectors=window_vec,
                        geo=window_vec,
                        prov=dict(turn_deg=deg, file=rel_file, sha=eff.get("turn_sha")),
                    ))
            lbl_f = f"Turn {turn_idx} {deg}deg Finish"
            progs.append(dict(
                id=f"{op['id']}_t{deg}/main",
                op=op["id"],
                kind="relief",
                part="main",
                face="top",
                label=lbl_f,
                tool=reff["tool"],
                file=program_name(_clean_nm(f"{recipe['name']} {lbl_f}"), date, machine=mach_short),
                eff=reff,
                why=rwhy,
                vectors=window_vec,
                geo=window_vec,
                prov=dict(turn_deg=deg, file=rel_file, sha=eff.get("turn_sha")),
            ))

            action = (
                f"TURN 1 of 4 (0 deg): Clamp square blank ({frac(w)} x {frac(h)} x {frac(t)} in {recipe.get('material', 'pine')}) "
                f"against front-left fence ({frac(sx)} in off left, {frac(sy)} in off front), holding ONLY the two {frac(eb)} in square end blocks "
                f"(0 deg face UP). Zero X0 Y0 at fence corner, Z0 at blank top."
                if deg == 0 else
                f"TURN {turn_idx} of 4 ({deg} deg): Unclamp, roll the square blank 90 deg forward to {deg} deg against the fence "
                f"- the face that was UP goes to the BACK, away from the front fence "
                f"(keeping X0 end against the {frac(sx)} in left stop), and re-clamp ONLY on the two {frac(eb)} in square end blocks. Same X0 Y0 Z0."
            )
            out_setups.append(dict(
                id=turn_id,
                label=f"{recipe['name']} - Turn {turn_idx} ({deg} deg)",
                face="top",
                turn_deg=deg,
                four_turn=True,
                date=date,
                job=recipe["name"],
                doc_dir=cozy.store.dir(doc),
                stock=list(stock_box),
                keepouts=keepouts,
                zero="X0 Y0 = the front-left FENCE corner (Do-It-All bed); Z0 = the square blank TOP face",
                setup=action,
                programs=progs,
            ))

    return out_setups


# ======================================================================================================================
# THE ROTARY 4-SIDED TURN (TASK_014, 11-22) - the same leg carved on the A AXIS: kept NEXT TO the flat-bed method above.
# 11-24 the flat-bed method was written over it; 11-25 it is back, unchanged (Joe: no replace, only add). Entry: new_job().
# The flat-bed method turns the blank BY HAND between four flat setups and writes no A word; this one turns it under the
# bit, so it carries the corner check: a_turns() / corner_report() read a written program back and say whether every A turn
# stood clear of the square's corners.
#
# How it is cut. Each face's carving is a depth map d(x, u) >= 0: how far below that flat face the leg's surface stands at X = x (from the
# chuck end) and u across the face (-S/2 .. S/2, u = 0 on the face's centre line). The four maps together ARE the leg: a point of the
# cross-section is wood when, for every face, it lies no farther out along that face's normal than S/2 - d. That leg is projected onto the
# square blank's rotary development (cam_rotary_more's frame: X along the axis, row y = A x R, stock angle -y / R) and carved by the
# proven Rotary 3D op (rotary3d.py): the 1/2 flat rounds / roughs it in radius levels, the ball finishes it, every program written by the
# job's own post (Cash's Masso .nc, Tango's Redline .ngc), checked by our own rotary audit, CozyCheck M4 and - on Tango - the Redline gate.
# The end blocks are never cut (the development is 0 there: the blank as it is).
#
# Square-stock safety (TASK_007 + TASK_014). The job is posted at the corners' swing (rotary.square_dia: S x sqrt(2) up to 1/64), so the
# safe height stands SAFE_ABOVE over R_diag = S x sqrt(2) / 2; the rough turns A over the whole blank; and any A turn of a quarter turn or
# more (rotary.BIG_TURN_DEG - a turn from one face to the next) goes to that full safe height. a_turns() / corner_report() read a written
# program back and say where every A turn was made and how far over the corners' swing it stood.
# ======================================================================================================================
FACES_DEG = (0, 90, 180, 270)      # the four faces: face k's outward normal at stock angle k x 90 deg (from +Z toward +Y, A0 = face 0 UP)
ENDS = 1.0                         # Joe 11-22: 1 in of full square stock left on BOTH ends - the clamping / indexing blocks
MARGIN = 0.1                       # the least an A turn may stand over the corners' swing radius where the square can still be whole


def corner_r(side):
    """the square's half-diagonal: the farthest its corners stand from the turning line, S x sqrt(2) / 2"""
    return float(side) * math.sqrt(2.0) / 2.0


def _face_fns(faces):
    """faces -> four callables d(x, u) (inches, >= 0). One callable is every face alike; a list / tuple gives each its own (None = that
    face left flat)"""
    if callable(faces):
        return [faces] * 4
    fs = list(faces)
    if len(fs) != 4:
        raise ValueError(f"a 4-Sided Turn has four faces (A {FACES_DEG}) - {len(fs)} given")
    return [f if f is not None else (lambda x, u: np.zeros(np.broadcast(x, u).shape)) for f in fs]


def development(side, length, faces, ends=ENDS, res=0.02, dia=None, iters=6):
    """the leg the four faces make, on the square blank's rotary development: (Z [rows, X] <= 0, info). dia = the job's rotary diameter
    (default rotary.square_dia(side)). Rows are cam_rotary_more.development's: row y at stock angle -y / R. Z = 0 outside the carving
    (the end blocks and anything past them): the blank as it is"""
    from . import rotary as RW
    S, L = float(side), float(length)
    if S <= 0 or L <= 2 * ends + res:
        raise ValueError(f"a {S:g} square, {L:g} long, cannot keep {ends:g} in square on both ends and carve between them")
    dia = float(dia or RW.square_dia(S))
    R = dia / 2.0
    if corner_r(S) > R + 1e-6:
        raise ValueError(f"a {S:g} square's corners swing {2 * corner_r(S):.3f} - more than the {dia:g} job diameter")
    fns = _face_fns(faces)
    nx = int(round(L / res)) + 1
    xs = np.arange(nx) * res
    circ = math.pi * dia
    ny = int(round(circ / res)) + 1
    ys = np.arange(ny) * (circ / (ny - 1))
    s = ((-ys / R) % (2 * math.pi))[:, None]                    # the stock angle under each row
    X = np.broadcast_to(xs[None, :], (ny, nx))
    carve = (xs >= ends - 1e-9) & (xs <= L - ends + 1e-9)       # the carved length, between the end blocks
    r = np.full((ny, nx), np.inf)
    deepest = 0.0
    for k, fn in enumerate(fns):
        rel = s - math.radians(FACES_DEG[k])
        c, sn = np.cos(rel), np.sin(rel)
        facing = np.broadcast_to(c > 1e-9, (ny, nx))           # the ray meets this face's plane (in front of the turning line)
        cc = np.where(c > 1e-9, c, 1.0)
        rk = np.broadcast_to(S / 2.0 / cc, (ny, nx)).copy()   # the flat face
        for _ in range(iters):                                  # r = (S/2 - d(x, r sin)) / cos: a few rounds settle it (d varies slowly)
            u = np.clip(rk * sn, -S / 2.0, S / 2.0)
            d = np.clip(np.asarray(fn(X, u), float), 0.0, S / 2.0 - 0.05)
            rk = (S / 2.0 - np.where(carve[None, :], d, 0.0)) / cc
        deepest = max(deepest, float(np.where(facing & carve[None, :], d, 0.0).max()))
        r = np.where(facing, np.minimum(r, rk), r)
    r = np.minimum(r, R)
    Z = np.where(carve[None, :], np.minimum(r - R, 0.0), 0.0)
    core = float(r[:, carve].min())
    from . import cam_rotary_more as RM
    if core < RM.CORE_R - 1e-6:
        raise ValueError(f"the faces go down to radius {core:.3f} - closer to the turning line than the {RM.CORE_R} core the rotary keeps")
    return Z.astype(np.float32), dict(side=S, length=L, ends=ends, res=res, dia=dia, y_step=round(circ / (ny - 1), 5),
                                      deepest_face_in=round(deepest, 4), core_r=round(core, 4), corner_r=round(corner_r(S), 4),
                                      faces_deg=list(FACES_DEG))


def new_job(cozy, doc, side, length, faces, ends=ENDS, machine=None, material="pine", date=None, label="4-Sided Turn", res=0.02, **op):
    """a 4-Sided Turn job: the square rotary Setup (vector_new_rotary blank="square", machine "Cash" - the default, .nc - or "Tango",
    .ngc) + the four faces' leg as a Rotary 3D op. op: the op's own settings (tool, rough_tool, rest_tool, deep_rough_tool, deep_tool,
    stepover, allowance ...), anything left out is the helper's. Returns the rotary Setup's summary + the development's info + the op id"""
    out = cozy.vector_new_rotary(doc, side, length, material=material, date=date, blank="square", machine=machine)
    ro = cozy.store.recipe(doc)["rotary"]
    Z, info = development(side, length, faces, ends=ends, res=res, dia=ro["dia"])
    h = hashlib.sha256(Z.tobytes() + json.dumps([Z.shape, res, info["y_step"]]).encode()).hexdigest()
    rel = f"assets/four_turn_{h[:10]}.npy"
    os.makedirs(cozy.store.p(doc, "assets"), exist_ok=True)
    fp = cozy.store.p(doc, *rel.split("/"))
    np.save(fp, Z)
    with open(fp[:-4] + ".json", "w", encoding="utf-8") as f:
        json.dump(dict(res_in=float(res), absolute=True, origin="4-Sided Turn development: X from the chuck end, Y = A x radius",
                       four_turn=info, made=time.strftime("%Y-%m-%d %H:%M:%S")), f)
    r = cozy.mfg_op(doc, "rotary3d", [], label=label, params=dict(file=fp, **op))
    return dict(out, op=r.get("op"), file=fp, sha256=h, **{"four_turn": info})


# ------------------------------------------------------------------------------------------------ reading a program back
_WORD = re.compile(r"([XYZAFGP])\s*(-?\d+(?:\.\d*)?|-?\.\d+)")


def a_turns(path):
    """every A turn a written rotary program makes: [dict(line, a_from, a_to, z, x)] - z / x where the bit stood while the table turned
    (None before the program set them); the program's first A word is a turn from a_from None (the table where the operator left it). Comments are skipped; a G53 machine-top retract (Tango) counts as the highest Z"""
    out, z, x, a = [], None, None, None                       # (the first A word is a turn too: a_from None)
    with open(path, encoding="ascii") as f:
        for n, raw in enumerate(f, 1):
            code = re.sub(r"\([^)]*\)", "", raw).strip().upper()
            if not code:
                continue
            if code.startswith("G53"):
                z = math.inf
                continue
            w = {k: float(v) for k, v in _WORD.findall(code) if k in "XZA"}
            if "X" in w:
                x = w["X"]
            if "Z" in w:
                z = w["Z"]
            if "A" in w and (a is None or abs(w["A"] - a) > 1e-6):
                out.append(dict(line=n, a_from=a, a_to=w["A"], z=z, x=x))
                a = w["A"]
    return out


def corner_report(path, side, length, ends=ENDS, reach=0.75, margin=MARGIN):
    """the A turns of a program that could meet the SQUARE: a turn made where the square still stands whole (within `reach` of an end
    block along X - the bit's and its nut's radius), or a quarter turn or more anywhere, made lower than the corners' swing + margin.
    [] = every such turn clears the corners. Also the lowest such turn's height over the corners' swing."""
    cr = corner_r(side)
    bad, low = [], math.inf
    for t in a_turns(path):
        near_end = t["x"] is None or t["x"] <= ends + reach or t["x"] >= float(length) - ends - reach
        big = t["a_from"] is None or abs(t["a_to"] - t["a_from"]) >= 90.0 - 1e-6
        if not (near_end or big):
            continue
        if t["z"] is None:
            bad.append(dict(t, why="the table turned before any Z was set"))
            continue
        low = min(low, t["z"] - cr)
        if t["z"] < cr + margin - 1e-9:
            bad.append(dict(t, why=f"Z {t['z']:.4f} is under the corners' swing {cr:.4f} + {margin}"))
    return bad, (None if low == math.inf else round(low, 4))
