"""Tiling past the bed (3m): a part longer / wider than the bed inside the fence keep-out is cut in TILES.

Registration (no measuring between tiles):
  * the board slides along X between tiles by a shift S that is a whole number of 4 in dog pitches, so a hole drilled over a dog-hole
    column in tile 1 lands over a dog-hole column again in tile 2;
  * tile 1 drills two 20 mm registration holes through the waste (or the back) over dog holes; for the next tile Joe slides the board,
    drops two 20 mm dog pins through those holes into the bed, and keeps the front edge on the front fence; the zero never changes
    (X0 Y0 = the front-left fence corner);
  * the same in Y when the part is also too wide (the board slides back by a whole number of pitches).

Reliefs over a seam are BLENDED: each tile carves `blend` past its seam; the earlier tile fades its depth to nothing across that zone
and the later tile carves it in full, so a small registration error leaves no step (the later tile removes what the first left)."""
import json
import math
import os

import numpy as np

from . import bed as BED

USABLE = 45.5            # 47.5 cutting area - 2 in fence keep-out


def _axis(total, overlap, S):
    if total <= USABLE - 0.25:
        return [dict(i=1, start=0.0, end=total, shift=0.0)]
    out, k = [], 0
    while True:
        a = k * S
        b = min(total, a + S + overlap)
        out.append(dict(i=k + 1, start=round(a, 4), end=round(b, 4), shift=round(a, 4)))
        if b >= total - 1e-9:
            break
        k += 1
    return out


def plan(w, h, overlap=0.0, waste=1.5):
    """tiles for a w (X, along the grain) x h (Y) part cut from a board w x (h + waste); the registration holes go through the waste strip
    behind the part. Each tile but the last drills TWO 20 mm holes at G54 (first column + S, next column) on the dog row inside the
    waste strip; the slide S (a whole number of 4 in pitches) puts them exactly over the first two dog columns."""
    _, b = BED.profile()
    g = b["dog_grid"]
    pitch = float(g["pitch"])
    fence = float(b.get("nesting", {}).get("fence_keepout_in", 2.0))
    cols, rows = BED.grid_lines(g)
    cols = [x for x in cols if x <= b["area"][0] - 0.5]
    rows = [y for y in rows if y <= b["area"][1] - 0.5]
    s_reg = cols[-1] - pitch - cols[0]                          # the two holes must still be over dog columns after the slide
    S = min(math.floor((USABLE - 0.25 - overlap) / pitch) * pitch, s_reg)
    if h + waste > USABLE - 0.25:
        raise ValueError(f"{h} in wide (+ {waste} waste) does not fit across the bed - tiling in Y is not built yet: rip it and edge-glue")
    xs = _axis(float(w), float(overlap), S)
    row = next((r for r in rows if fence + h + 0.6 <= r <= fence + h + waste - 0.6), None)
    tiles = []
    for tx in xs:
        win = [fence, fence, fence + (tx["end"] - tx["start"]), fence + h]
        n = tx["i"]
        last = n == len(xs)
        drill = [] if last or row is None else [(cols[0] + S, row), (cols[0] + S + pitch, row)]
        if n == 1:
            how = f"Tile 1: board front-left corner {fence:g} in off both fences (2x3x4 block), the waste strip at the BACK."
        elif row is None:
            how = (f"Tile {n}: slide the board LEFT {S:g} in, front edge on the front fence - NOT pinned: there is no dog row in the waste strip "
                   f"(make the waste {pitch + 1.2:g} in wide and re-plan for pinned registration).")
        else:
            how = (f"Tile {n}: slide the board LEFT {S:g} in ({int(S // pitch)} x 4 in) until the 2 registration holes drilled in tile {n - 1} sit "
                   f"over the dog holes at G54 {[(cols[0], row), (cols[0] + pitch, row)]}; drop two 20 mm dog pins through them into the bed; front "
                   "edge on the front fence. The zero does not change (X0 Y0 = the front-left fence corner).")
        if drill:
            how += (f" This tile drills the next pair of registration holes (20 mm, through the waste strip) at G54 {drill}"
                    " - leave those two dog holes EMPTY (no VacuDog, no dog in them): the bit goes through into them, then the pins.")
        tiles.append(dict(n=n, part_x=[tx["start"], tx["end"]], part_y=[0.0, float(h)], g54_window=win, board_corner_g54=[fence - tx["shift"], fence],
                          shift=[tx["shift"], 0.0], registration_drill_g54=drill, read_first=how))
    if row is None:
        note = f"no dog row falls inside a {waste} in waste strip behind the part - widen the waste to {pitch + 1.2:g} in for pinned registration"
    else:
        note = f"slide {S:g} in = {int(S // pitch)} dog pitches; registration on the dog row Y {row:g}"
    return dict(w=float(w), h=float(h), overlap=float(overlap), pitch=pitch, slide=S, board=[float(w), float(h) + waste], tiles=tiles,
                count=len(tiles), note=note)


def _load_hm(path, w, h, depth, res):
    """a heightmap as the fraction of the depth LEFT standing: 1 (white) = the stock top, 0 (black) = full depth. A .npy with values
    above 1 is scaled by its own maximum (no min-max stretch: a flat map stays flat)"""
    if path.lower().endswith(".npy"):
        z = np.load(path).astype(float)                         # .npy heightmaps are already rows Y up
        if z.max() > 1.0:
            z = z / z.max()
    else:
        from ..io import raster
        d = raster.read_picture(path)
        a = d["array"]
        if a.ndim == 3:
            a = a[..., :3].mean(axis=2)
        a = a.astype(float)
        if a.max() > 1.0:
            a = a / 255.0
        z = a[::-1]                                              # rows Y up
    z = np.clip(z, 0.0, 1.0)
    from scipy.ndimage import zoom
    ny, nx = int(round(h / res)) + 1, int(round(w / res)) + 1
    z = zoom(z, (ny / z.shape[0], nx / z.shape[1]), order=1)
    return z * depth - depth                                     # 0 = the top of the stock, -depth = the deepest


def relief(heightmap, w, h, depth, out_dir=None, blend=0.5, res=0.01, waste=1.5):
    """one heightmap per tile with blended seams + a READ FIRST per tile (files only - each tile is then CAMd like any relief).
    waste: the strip behind the part the registration holes go through, as tile_plan (TASK_012: it was never passed, so a relief was
    always planned on the 1.5 in default - no dog row in it, no pinned registration, however wide Joe's board was).
    Each tile's .json is ABSOLUTE (TASK_012): its Z is the real depth (0 = the stock top). Without it relief_cam.load lifted every tile's
    own highest point to the stock top, so a tile whose relief never reached the top carved higher than the one beside it - a step at the
    seam the blend is there to prevent. It also carries where the tile sits (g54_window, origin_g54) and its registration holes."""
    p = plan(w, h, overlap=blend, waste=waste)
    z = _load_hm(heightmap, float(w), float(h), float(depth), res)
    out_dir = out_dir or os.path.join(os.path.dirname(os.path.abspath(heightmap)), "tiles")
    os.makedirs(out_dir, exist_ok=True)
    files = []
    for t in p["tiles"]:
        x0, x1 = t["part_x"]
        y0, y1 = t["part_y"]
        j0, j1 = int(round(x0 / res)), int(round(x1 / res)) + 1
        i0, i1 = int(round(y0 / res)), int(round(y1 / res)) + 1
        zt = z[i0:i1, j0:j1].copy()
        # fade the trailing overlap (the next tile in X / Y carves it in full)
        if x1 < w - 1e-9 and blend > 0:
            k = int(round(blend / res))
            ramp = np.linspace(1.0, 0.0, k)[None, :]
            zt[:, -k:] = zt[:, -k:] * ramp
        if y1 < h - 1e-9 and blend > 0:
            k = int(round(blend / res))
            ramp = np.linspace(1.0, 0.0, k)[:, None]
            zt[-k:, :] = zt[-k:, :] * ramp
        base = os.path.join(out_dir, f"tile {t['n']}")
        np.save(base + ".npy", zt.astype(np.float32))
        from PIL import Image
        im = np.clip((zt + depth) / max(depth, 1e-9) * 65535, 0, 65535).astype(np.uint16)[::-1]
        Image.fromarray(im).save(base + ".png")
        meta = dict(tile=t["n"], w_in=round(x1 - x0, 4), h_in=round(y1 - y0, 4), depth_in=depth, res_in=res, absolute=True,
                    part_x=t["part_x"], part_y=t["part_y"], origin_g54=t["g54_window"][:2], g54_window=t["g54_window"],
                    board_corner_g54=t["board_corner_g54"], shift=t["shift"], slide=p["slide"],
                    registration_drill_g54=[list(q) for q in t["registration_drill_g54"]], registration_dia_mm=20,
                    blended_trailing=[x1 < w - 1e-9, y1 < h - 1e-9], read_first=t["read_first"])
        with open(base + ".json", "w") as f:
            json.dump(meta, f, indent=1)
        with open(base + " READ FIRST.md", "w", encoding="utf-8") as f:
            f.write(f"# Tile {t['n']} of {p['count']}\n\n{t['read_first']}\n\n- carves the part from X {x0:g} to {x1:g}, Y {y0:g} to {y1:g} "
                    f"(blend {blend:g} in faded on the trailing side, carved in full by the next tile)\n"
                    f"- the relief sits at G54 X {t['g54_window'][0]:g} to {t['g54_window'][2]:g}, Y {t['g54_window'][1]:g} to "
                    f"{t['g54_window'][3]:g}; its depths are real (0 = the stock top)\n")
        files.append(dict(tile=t["n"], npy=base + ".npy", png=base + ".png", meta=base + ".json", g54_window=t["g54_window"],
                          registration_drill_g54=[list(q) for q in t["registration_drill_g54"]]))
    return dict(plan=p, files=files, out_dir=out_dir)
