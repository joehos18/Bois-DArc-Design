"""Reliefs inside a design (plan 3h-3, 3h-7): every relief a design uses is a COPY in projects/<doc>/assets/ (the library is read in
place and never changed), so a design works on every machine and an improved library relief never changes a design silently.
Every edit writes a NEW version (<slot>_v<n>.png, 16-bit) with a sidecar that records how it was made; the recipe points at it."""
import json
import os
import re
import shutil
import time

import numpy as np

from . import library

OPS = ("scale_depth", "smooth", "flatten", "lift_background", "feather", "mirror", "crop", "combine")


def slot_sizes(design_recipe, base_dir=None):
    """{slot: (width_in, height_in, depth_in)} from the part types that own the slots (base_dir: the project folder, where a
    SolidCraft design's source lives)"""
    from ..model import partlib
    # a sculpted relief that no part type owns (the window's SCULPT workspace, M5) carries its own size: relief_sizes {slot: [w, h, depth]}
    out = {k: tuple(float(x) for x in v) for k, v in design_recipe.get("relief_sizes", {}).items()}
    params = design_recipe.get("params", {})
    for c in design_recipe.get("components", {}).values():
        if "type" in c:
            pt = partlib.get(partlib.resolve(c, base_dir) if c["type"] == "solidcraft" else c["type"])
            if hasattr(pt, "relief_slots"):
                out.update(pt.relief_slots({**pt.DEFAULTS, **{k: v for k, v in params.items() if k in pt.DEFAULTS}}))
    return out


def resolve(store, doc, path):
    if not path:
        return path
    full = path if os.path.isabs(path) else os.path.join(store.dir(doc), path)
    from ..model.relief import locate
    return locate(full)


def _sidecar(p):
    return p[:-4] + ".json"


def check_slot(slot, known=None):
    """a slot name ends up in a file name: letters, digits and _ only, and (when known) one the design's part types own"""
    if not isinstance(slot, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", slot):
        raise ValueError(f"bad relief slot name {slot!r}")
    if known is not None and slot not in known:
        raise KeyError(f"no relief slot {slot!r} here (slots: {sorted(known)})")
    return slot


def _inside(store, doc, path):
    root = os.path.realpath(store.p(doc, "assets"))
    if not os.path.realpath(path).startswith(root + os.sep):
        raise PermissionError(f"{path} is outside the design's assets folder")
    return path


def _next(store, doc, slot):
    check_slot(slot)
    d = store.p(doc, "assets")
    os.makedirs(d, exist_ok=True)
    n = 1
    while os.path.exists(os.path.join(d, f"{slot}_v{n}.png")):
        n += 1
    return _inside(store, doc, os.path.join(d, f"{slot}_v{n}.png")), n


def _write16(h, path):
    import cv2
    cv2.imwrite(path, np.clip(np.round(h * 65535.0), 0, 65535).astype(np.uint16))


def adopt(store, doc, slot, src_path, how):
    """copy a relief file into the design (bytes copied exactly for 16-bit PNGs, so CAM stays identical)"""
    dst, n = _next(store, doc, slot)
    if src_path.lower().endswith(".png") and library.load_ok16(src_path):
        shutil.copy2(src_path, dst)
    else:
        _write16(library.heightmap(dict(path=src_path, kind=library.EXT.get(os.path.splitext(src_path)[1].lower(), "png"))), dst)
    side = dict(slot=slot, version=n, made=time.strftime("%Y-%m-%d %H:%M:%S"), history=[how])
    with open(_sidecar(dst), "w") as f:
        json.dump(side, f, indent=1)
    return os.path.relpath(dst, store.dir(doc)).replace("\\", "/"), n


def edit(store, doc, slot, cur_rel, op, size, caller, **p):
    """apply ONE relief tool to the slot's current version -> a new version (returns its relative path, n)"""
    if op not in OPS:
        raise ValueError(f"{op}: not a relief tool ({', '.join(OPS)})")
    cur = resolve(store, doc, cur_rel)
    from ..model.relief import load_map
    from scipy import ndimage as ndi
    h = load_map(cur)
    w_in, h_in, depth_in = size
    px_in = h.shape[1] / w_in                                     # pixels per inch at the carved size
    if op == "scale_depth":
        h = np.clip(h * float(p["factor"]), 0, 1)
    elif op == "smooth":
        h = ndi.gaussian_filter(h, float(p["sigma_in"]) * px_in)
    elif op == "flatten":                                          # bas-relief squash: lifts the lows, keeps the highs
        pw = float(p["power"])
        if not 0.2 <= pw <= 1.0:
            raise ValueError("flatten power is 0.2 (very flat) .. 1.0 (unchanged)")
        h = h ** pw
    elif op == "lift_background":
        f = min(0.9, float(p["amount"]) / depth_in)
        h = f + h * (1 - f)
    elif op == "feather":                                          # ease the relief down to the floor near its outline
        wpx = max(1.0, float(p["width_in"]) * px_in)
        yy, xx = np.mgrid[0:h.shape[0], 0:h.shape[1]]
        d = np.minimum.reduce([xx, yy, h.shape[1] - 1 - xx, h.shape[0] - 1 - yy]).astype(float)
        t = np.clip(d / wpx, 0, 1)
        h = h * (t * t * (3 - 2 * t))
    elif op == "mirror":
        h = h[:, ::-1] if p["axis"] == "x" else h[::-1, :]
    elif op == "crop":
        x0, y0, x1, y1 = (float(p[k]) for k in ("x0", "y0", "x1", "y1"))
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError("crop fractions must be 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")
        H, W = h.shape
        h = h[int(y0 * H):int(np.ceil(y1 * H)), int(x0 * W):int(np.ceil(x1 * W))]
        h = (h - h.min()) / max(h.max() - h.min(), 1e-12)
    elif op == "combine":
        import cv2
        o = library.heightmap(library.get(p["other_id"]))
        o = cv2.resize(o, (h.shape[1], h.shape[0]), interpolation=cv2.INTER_AREA)
        wgt = float(p.get("weight", 1.0))
        mode = p.get("mode", "max")
        h = {"add": lambda: h + wgt * o, "max": lambda: np.maximum(h, wgt * o), "subtract": lambda: h - wgt * o}[mode]()
        h = np.clip(h, 0, 1)
    dst, n = _next(store, doc, slot)
    _write16(h, dst)
    prev = {}
    if os.path.exists(_sidecar(cur)):
        with open(_sidecar(cur)) as f:
            prev = json.load(f)
    side = dict(slot=slot, version=n, made=time.strftime("%Y-%m-%d %H:%M:%S"),
                history=prev.get("history", []) + [dict(op=op, params=p, by=caller, from_version=prev.get("version"))])
    with open(_sidecar(dst), "w") as f:
        json.dump(side, f, indent=1, default=str)
    return os.path.relpath(dst, store.dir(doc)).replace("\\", "/"), n


def history(store, doc, rel):
    p = _sidecar(resolve(store, doc, rel))
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f).get("history", [])
    return []


def preview(store, doc, slot, rel, size, px_per_in=60):
    """shaded picture at the real carved size (px_per_in), dark background"""
    import cv2
    from ..model.relief import load_map
    h = load_map(resolve(store, doc, rel))
    w_in, h_in, _ = size
    nx, ny = max(16, int(w_in * px_per_in)), max(16, int(h_in * px_per_in))
    h = cv2.resize(h, (nx, ny), interpolation=cv2.INTER_AREA)
    out = _inside(store, doc, store.p(doc, "assets", f"{check_slot(slot)}_preview.png"))
    library.shaded_png(h, out)
    return out
