"""Reliefs from vectors and pictures (plan 7c, the Carveco side): the shape editor (dome / round / angle / flat / plane over closed
vectors), combine two reliefs, picture -> relief. Every result is a FILE set: <name>.npy (inches, rows Y up, 0 = the lowest point),
<name>.png (16-bit, white = high) and <name>.json (size, depth, cell) - the same heightmap the relief CAM and the tiling read.
Not built yet (said plainly): extrude / spin / sweep along a rail, weave - listed in the M3 wrap-up."""
import json
import math
import os

import numpy as np
from scipy import ndimage

PROFILES = ("dome", "round", "angle", "flat", "plane")


def _vectors(cozy, source, layers=None):
    if isinstance(source, list):
        return source
    if os.path.exists(str(source)):
        from ..io import vectors as IV
        d = IV.read(source)
        return [v for v in d["paths"] if not layers or v["layer"] in layers]
    r = cozy.store.recipe(source)
    from ..vector import job as J
    ids = [o["id"] for o in r.get("objects", []) if not layers or o["id"] in layers]
    return J.vectors_of(r, ids, cozy.store, source, shift=False)[0]


def _save(z, res, out, meta):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    base = os.path.splitext(out)[0]
    z = np.asarray(z, np.float32)
    np.save(base + ".npy", z)
    from PIL import Image
    rng = float(z.max() - z.min()) or 1.0
    Image.fromarray(np.clip((z - z.min()) / rng * 65535, 0, 65535).astype(np.uint16)[::-1]).save(base + ".png")
    meta = dict(meta, w_in=round((z.shape[1] - 1) * res, 4), h_in=round((z.shape[0] - 1) * res, 4), depth_in=round(rng, 4), res_in=res,
                npy=base + ".npy", png=base + ".png")
    with open(base + ".json", "w") as f:
        json.dump(meta, f, indent=1)
    return meta


def from_vectors(cozy, source, profile="dome", height=0.25, angle=45.0, base=0.0, res=0.01, out=None, layers=None, mode="add"):
    from ..vector import geom as G
    from ..nest.nester import _raster
    if profile not in PROFILES:
        raise ValueError(f"profile: one of {PROFILES}")
    vecs = _vectors(cozy, source, layers)
    reg = G.regions(vecs)
    if reg.is_empty:
        raise ValueError("no closed vectors to build a relief on")
    x0, y0, x1, y1 = reg.bounds
    pad = 2 * res
    nx, ny = int(math.ceil((x1 - x0 + 2 * pad) / res)) + 1, int(math.ceil((y1 - y0 + 2 * pad) / res)) + 1
    if nx * ny > 40_000_000:
        raise ValueError("relief too big at this cell size - raise res")
    inside = _raster(reg, x0 - pad, y0 - pad, nx, ny, cell=res, grow_cells=0) > 0.5
    z = profile_z(inside, res, profile, height, angle, base)
    h = float(height)
    out = out or (os.path.splitext(source)[0] + f"_{profile}.npy" if isinstance(source, str) and os.path.exists(source)
                  else os.path.join(cozy.store.p(source, "reliefs") if isinstance(source, str) else os.getcwd(), f"{profile}.npy"))
    return _save(z, res, out, dict(profile=profile, height=h, angle=angle, base=base, mode=mode, origin_in=[x0 - pad, y0 - pad]))


def profile_z(inside, res, profile="dome", height=0.25, angle=45.0, base=0.0):
    """the shape editor's profile over a mask of cells (True = inside the closed vectors), res = the cell (in): heights (in), 0 outside.
    Shared by from_vectors and the window's SCULPT workspace (cozy/relief/sculpt.py), so both build the same shape."""
    if profile not in PROFILES:
        raise ValueError(f"profile: one of {PROFILES}")
    d = ndimage.distance_transform_edt(inside) * res                 # distance to the outline (in)
    h = float(height)
    if profile == "flat":
        z = np.where(inside, h, 0.0)
    elif profile == "plane":
        z = np.where(inside, float(base), 0.0)
    elif profile == "angle":
        z = np.minimum(d * math.tan(math.radians(float(angle))), h)
    elif profile == "round":
        z = np.where(d >= h, h, np.sqrt(np.clip(h * h - (h - d) ** 2, 0, None)))
    else:                                                                # dome: the whole shape rises like a pillow
        dm = max(float(d.max()), 1e-9)
        z = h * np.sqrt(np.clip(1.0 - (1.0 - d / dm) ** 2, 0, None))
    return np.where(inside, z + (float(base) if profile != "plane" else 0.0), 0.0)


def _load(p):
    if p.lower().endswith(".npy"):
        mp = os.path.splitext(p)[0] + ".json"                            # Rowan 10-28: no .json, no size - refuse
        if not os.path.isfile(mp):
            raise ValueError(f"no .json beside {os.path.basename(p)}: size unknown, cannot import")
        with open(mp) as f:
            meta = json.load(f)
        return np.load(p).astype(float), meta.get("res_in")
    if p.lower().endswith(".npz"):
        d = np.load(p)
        return d["z"].astype(float), float(d["res"])
    raise ValueError(f"{p}: a .npy (from Cozy) or .npz heightmap")


def combine(a, b, mode="add", out=None):
    za, ra = _load(a)
    zb, rb = _load(b)
    if za.shape != zb.shape:
        raise ValueError(f"the reliefs differ in size {za.shape} vs {zb.shape} - make them on the same vectors / cell")
    if mode == "add":
        z = za + zb
    elif mode == "subtract":
        z = za - zb
    elif mode == "merge_high":
        z = np.maximum(za, zb)
    elif mode == "merge_low":
        z = np.minimum(za, zb)
    elif mode == "multiply":
        z = za * (zb / max(float(zb.max()), 1e-12))             # b (scaled 0..1) as a mask / fade on a
    elif mode == "zero":
        z = np.where(zb > 1e-9, 0.0, za)                        # a, flattened to zero wherever b stands
    else:
        raise ValueError("mode: add, subtract, merge_high, merge_low, multiply or zero")
    z = z - min(0.0, float(z.min()))
    out = out or os.path.splitext(a)[0] + f"_{mode}.npy"
    if not (ra or rb):                                                     # neither .json has a resolution: refuse, no 0.01
        raise ValueError(f"{os.path.basename(os.path.splitext(a)[0] + '.json')} has no resolution (res_in): size unknown, cannot import")
    return _save(z, ra or rb, out, dict(combined=[a, b], mode=mode))


def from_picture(picture, width_in, depth_in, invert=False, smooth=0.0, out=None):
    from ..io import raster
    h = raster.picture_to_heightmap(picture, float(width_in), float(depth_in), invert=bool(invert))
    z = np.asarray(h["z"], float)
    res = float(h["res_in"])
    if smooth > 0:
        z = ndimage.gaussian_filter(z, smooth / res)
    out = out or os.path.splitext(picture)[0] + "_relief.npy"
    return _save(z, res, out, dict(picture=picture, invert=bool(invert), smooth_in=smooth))
