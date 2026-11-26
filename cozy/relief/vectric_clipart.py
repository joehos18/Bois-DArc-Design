"""Joe's PURCHASED Vectric clipart -> Bois D'Arc Design reliefs (10-20: "We need to figure out how to add these to our CC because I have
already paid for them" - /path/to/shop-drive\\1 Joes Folder\\Vetric Clipart).

What is in the folder:
  *.v3m     the 3D models (a Microsoft compound file: PreviewData/Preview3D_PNG, ReliefData/ViewData, VectorData/Boundary,
            VersionData/Version). ViewData = 4-byte size + zlib: float32 0, float32 top height (mm), then W x H uint16 heights
            row by row (0 = background). W x H is about 4 million samples; the row width is found from the data itself.
            VectorData/Boundary holds the outline in mm (its extent sizes the model).
  *.vclipp  only a JPEG preview of a clip in Vectric's online library; the model itself is downloaded inside VCarve, under
            Joe's own account, the first time it is used. listings.VCarve Pro.12.json lists each category's clips.

This reads Joe's own data files - no Vectric program is opened, run or taken apart - and writes our own copies in OPEN formats
(Joe 10-20: "I wished we could change them to a non proprietary file name so we don't have anything that is someone else"):
a 16-bit heightmap PNG (what Bois D'Arc Design carves), a binary STL in mm (any program opens it) and a JSON note with the size, in
/path/to/shop-drive\\1 Joes Folder\\Cozy Clipart. Joe's Vectric folder is read in place, never moved or changed. The art is still
Vectric's licensed design whatever the format: carve and sell what is made from it, never share the files."""
import json
import os
import re
import struct
import zlib

import numpy as np

from ..libs.shop import SHOPDATA

SRC = r"/path/to/shop-drive\1 Joes Folder\Vetric Clipart"
OUT = r"/path/to/shop-drive\1 Joes Folder\Cozy Clipart"                  # open formats, in Joe's Drive (backed up, on every machine)
OLD_OUT = os.path.join(SHOPDATA, "clipart_vectric")               # the first copies (10-20 morning); superseded by OUT
STL_STEP_IN = 0.01                                                 # STL grid: 0.01 in (the PNG keeps the full 2000-point detail)


def read_v3m(path):
    """-> dict(h = W x H float 0..1 (row 0 = TOP of the picture), depth_mm, width_mm, height_mm, preview_png bytes)"""
    import olefile
    with olefile.OleFileIO(path) as o:
        raw = o.openstream("ReliefData/ViewData").read()
        prev = o.openstream("PreviewData/Preview3D_PNG").read() if o.exists("PreviewData/Preview3D_PNG") else None
        bnd = o.openstream("VectorData/Boundary").read() if o.exists("VectorData/Boundary") else b""
        made_by = version_strings(o.openstream("VersionData/Version").read())[:1] if o.exists("VersionData/Version") else []
    # EasyCreate pieces ("Vectric AI": Joe's own, 10-20) keep their size in INCHES (15 in wide, about 1 in deep); clipart is mm
    unit = 25.4 if made_by and made_by[0].strip().lower() == "vectric ai" else 1.0
    d = zlib.decompress(raw[4:])
    z0, z1 = struct.unpack_from("<ff", d, 0)
    a = np.frombuffer(d, "<u2", offset=8)
    w = row_width(a)
    g = a[: w * (len(a) // w)].reshape(-1, w).astype(np.float64)
    g = g[::-1]                                                   # stored bottom row first (Y up) -> picture rows
    top = g.max()
    h = g / top if top > 0 else g
    span = outline_span(bnd)
    longest = span * unit if span else 140.0                     # the grid's longer side spans the outline (mm)
    if g.shape[1] >= g.shape[0]:
        width_mm, height_mm = longest, longest * g.shape[0] / g.shape[1]
    else:
        width_mm, height_mm = longest * g.shape[1] / g.shape[0], longest
    return dict(h=h, depth_mm=float(z1 - z0) * unit, width_mm=float(width_mm), height_mm=float(height_mm), preview_png=prev,
                size_px=[int(g.shape[1]), int(g.shape[0])], made_by=made_by[0] if made_by else None)


def version_strings(v):
    """the Version record's texts (made by, name, link): each is ff fe ff + a 1-byte length + UTF-16"""
    out, i = [], 0
    while True:
        j = v.find(b"\xff\xfe\xff", i)
        if j < 0 or j + 4 > len(v):
            return out
        n = v[j + 3]
        out.append(v[j + 4:j + 4 + 2 * n].decode("utf-16-le", "replace"))
        i = j + 4 + 2 * n


def row_width(a, lo=500, hi=8000):
    """the grid's row width: the shift at which the data best repeats itself (rows of a relief look like their neighbours),
    among widths that divide the sample count"""
    n = len(a)
    cands = [w for w in range(lo, min(hi, n // 100) + 1) if n % w == 0 and 0.1 < (n // w) / w < 10]
    if not cands:
        cands = list(range(lo, min(hi, n // 100) + 1))
    f = a.astype(np.float32)
    step = max(1, n // 400000)                                    # a sample of the data is enough to rank the widths
    best = min(cands, key=lambda w: float(np.abs(f[w::step][: (n - w) // step] - f[: n - w:step][: (n - w) // step]).mean()))
    return best


def outline_span(b):
    """the outline's size (mm) along its longer side. The boundary record names each span type once and tags the rest, so its
    points are read as they come: every believable pair of doubles, 1st..99th percentile so a stray pair never sizes the model"""
    vals, i = [], 0
    while i <= len(b) - 16:
        x, y = struct.unpack_from("<dd", b, i)
        if _coord(x) and _coord(y) and (x != 0.0 or y != 0.0):
            vals += [x, y]
            i += 16
        else:
            i += 1
    if len(vals) < 8:
        return None
    lo, hi = np.percentile(vals, [1, 99])
    return float(hi - lo) if hi > lo else None


def _coord(v):
    return bool(np.isfinite(v)) and (v == 0.0 or 1e-3 < abs(v) < 3000)


def _slug(s):
    return re.sub(r"[^A-Za-z0-9 ._()&-]+", "_", s).strip()


def catalog(src=SRC):
    """every clip Joe owns: the 3D models here (ready) and the online-library previews (download in VCarve first)"""
    out = []
    everywhere = {os.path.splitext(f)[0].lower() for _d, _s, fs in os.walk(src) for f in fs if f.lower().endswith(".v3m")}
    for d, dirs, files in os.walk(src):
        cat = os.path.relpath(d, src)
        listing = {}
        for f in files:
            if f.startswith("listings.") and f.endswith(".json"):
                try:
                    with open(os.path.join(d, f), encoding="utf-8") as fh:
                        for o in json.load(fh).get("objects", []):
                            listing[o.get("name")] = o
                except Exception:
                    pass
        models = {os.path.splitext(f)[0] for f in files if f.lower().endswith(".v3m")}
        for f in sorted(files):
            stem, ext = os.path.splitext(f)
            ext = ext.lower()
            if ext == ".v3m":
                out.append(dict(name=stem, category=cat, path=os.path.join(d, f), state="ready"))
            elif ext == ".vclipp" and stem not in models and stem.lower() not in everywhere:   # its model may be in another folder (Design&Make)
                crv = os.path.join(d, stem + ".crv")
                if os.path.exists(crv):                          # a 2D clip (lettering, profiles, layouts): vectors, not a relief
                    out.append(dict(name=stem, category=cat, path=crv, preview=os.path.join(d, f), state="2D vectors (.crv) - not a relief"))
                else:
                    out.append(dict(name=stem, category=cat, preview=os.path.join(d, f), state="preview only - download it in VCarve",
                                    in_listing=stem in listing))
    return out


def convert(path, category="", out_root=OUT, force=False):
    """one .v3m -> <out>/<category>/<name>_hm16.png + _relief.json (+ preview); returns the sidecar"""
    from PIL import Image
    name = os.path.splitext(os.path.basename(path))[0]
    folder = os.path.join(out_root, *[_slug(p) for p in category.split(os.sep) if p and p != "."])
    os.makedirs(folder, exist_ok=True)
    png = os.path.join(folder, _slug(name) + "_hm16.png")
    side = os.path.join(folder, _slug(name) + "_relief.json")
    if not force and os.path.exists(png) and os.path.exists(side) and os.path.getmtime(side) >= os.path.getmtime(path):
        with open(side, encoding="utf-8") as f:
            return json.load(f)
    r = read_v3m(path)
    Image.fromarray(np.round(r["h"] * 65535).astype(np.uint16)).save(png)
    if r["preview_png"]:
        with open(os.path.join(folder, _slug(name) + "_picture.png"), "wb") as f:   # "picture": the library skips it as a relief
            f.write(r["preview_png"])
    stl = os.path.join(folder, _slug(name) + ".stl")
    write_stl(r["h"], r["width_mm"], r["height_mm"], r["depth_mm"], stl)
    meta = dict(name=name, category=category, source="Vectric clipart (Joe's purchase)", from_file=path,
                width_mm=round(r["width_mm"], 3), height_mm=round(r["height_mm"], 3), depth_mm=round(r["depth_mm"], 4),
                size_px=r["size_px"], heightmap=png, stl=stl, stl_units="mm", engine="Vectric clipart")
    with open(side, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    return meta


def write_stl(h, width_mm, height_mm, depth_mm, path, step_in=STL_STEP_IN, base_mm=1.0):
    """a closed relief solid as binary STL (mm): the carved top on a grid of step_in, a flat back base_mm below the background,
    four walls - opens in Fusion, VCarve, Carveco, slicers. h: 0..1, row 0 = the picture's top (= +Y)"""
    rows, cols = h.shape
    nx = max(2, int(round(width_mm / 25.4 / step_in)) + 1)
    ny = max(2, int(round(height_mm / 25.4 / step_in)) + 1)
    ri = np.linspace(0, rows - 1, ny).round().astype(int)
    ci = np.linspace(0, cols - 1, nx).round().astype(int)
    Z = h[np.ix_(ri, ci)] * depth_mm                               # [ny, nx], row 0 = top
    X = np.linspace(0, width_mm, nx)
    Y = np.linspace(height_mm, 0, ny)
    P = np.stack(np.broadcast_arrays(X[None, :], Y[:, None], Z), -1)          # [ny, nx, 3]
    a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, :-1], P[1:, 1:]
    top = np.concatenate([np.stack([a, c, b], -2), np.stack([b, c, d], -2)]).reshape(-1, 3, 3)   # outward = +Z
    zb = -base_mm
    centre = np.array([width_mm / 2, height_mm / 2, zb])
    walls, back = [], []
    for e in (P[-1, :], P[::-1, -1], P[0, ::-1], P[:, 0]):         # round the edge counter-clockwise: front, right, back, left
        lo = e.copy(); lo[:, 2] = zb
        q0, q1, l0, l1 = e[:-1], e[1:], lo[:-1], lo[1:]
        walls.append(np.stack([q0, l0, q1], -2)); walls.append(np.stack([q1, l0, l1], -2))
        back.append(np.stack([np.broadcast_to(centre, l0.shape), l1, l0], -2))   # the back shares the walls' edges: watertight
    W = np.concatenate(walls)
    bottom = np.concatenate(back)
    T = np.concatenate([top, bottom, W]).astype(np.float32)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(T), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, T
    with open(path, "wb") as f:
        f.write(b"Bois D'Arc Design relief (mm)".ljust(80, b" "))
        f.write(struct.pack("<I", len(T)))
        f.write(rec.tobytes())
    return len(T)


def convert_all(src=SRC, out_root=OUT, force=False):
    done, failed = [], []
    for e in catalog(src):
        if e["state"] != "ready":
            continue
        try:
            done.append(convert(e["path"], e["category"], out_root, force))
        except Exception as x:                                     # one bad file never stops the rest
            failed.append(dict(path=e["path"], error=f"{type(x).__name__}: {x}"))
    return dict(converted=len(done), failed=failed, folder=out_root, items=done)
