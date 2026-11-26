"""The relief library (plan 3h-4): ONE searchable library over the relief folders we already have, read IN PLACE (never moved).
Each entry: id, name, path, kind, size + depth (from a sidecar when one exists), source folder, engine, tags, thumbnail.
Roots live in shopdata/relief_roots.json (editable); thumbnails + heightmaps of STL/EXR entries are cached in shopdata/relief_cache."""
import hashlib
import json
import os
import re

import numpy as np

from ..libs.shop import SHOPDATA

ROOTS_FILE = os.path.join(SHOPDATA, "relief_roots.json")
CACHE = os.path.join(SHOPDATA, "relief_cache")
DEFAULT_ROOTS = [
    {"path": r"/path/to/shop-drive\1 Joes Folder\Our Cozy Shop\3D Reliefs", "source": "3D Reliefs"},
    {"path": r"/path/to/shop-drive\1 Joes Folder\Our Cozy Shop\Marigold Reliefs - Rowan", "source": "Marigold Reliefs", "engine": "Marigold V2"},
    {"path": r"/path/to/workspace\Claude\designs", "source": "project Carvings", "only": "carvings"},
    {"path": os.path.join(SHOPDATA, "relief_created"), "source": "Cozy Create"},
    {"path": r"/path/to/shop-drive\1 Joes Folder\Cozy Clipart", "source": "Cozy Clipart", "engine": "Vectric clipart", "names": "any",
     "kinds": ["hm16"], "skip": ["Carveco"]},   # Joe's purchased clipart in open formats (the .stl beside each is for other programs)
    {"path": r"/path/to/shop-drive\1 Joes Folder\Cozy Clipart\Carveco", "source": "Carveco library", "engine": "Carveco library",
     "names": "any", "kinds": ["hm16"]},   # Joe's licensed Carveco reliefs, from Carveco's own 16-bit TIFF export (carveco_rlf.py)
]
EXT = {".png": "png", ".stl": "stl", ".exr": "exr", ".tif": "tif", ".tiff": "tif"}
SKIP = re.compile(r"gate|thumb|preview|sheet|crops|firefly|_in\.png$|overview|contact", re.I)


def roots():
    if os.path.exists(ROOTS_FILE):
        with open(ROOTS_FILE) as f:
            return json.load(f)
    return DEFAULT_ROOTS


def _id(path):
    return hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode()).hexdigest()[:8]


def _tags(path, root):
    rel = os.path.relpath(path, root)
    words = re.split(r"[^A-Za-z]+", rel.lower())
    stop = {"png", "stl", "exr", "hm", "relief", "hi", "d", "the", "and", "of", "v", "r", "wd", ""}
    return sorted({w for w in words if len(w) > 2 and w not in stop})


def _sidecar(path):
    """size/depth/engine from the receipt next to a heightmap (adobe_to_relief / marigold json)"""
    base = path[:-len(os.path.splitext(path)[1])]
    for cand in (base.replace("_hm16", "_relief") + ".json", base.replace("_hm16", "_marigold") + ".json", base + ".json"):
        if os.path.exists(cand):
            try:
                with open(cand, encoding="utf-8") as f:
                    j = json.load(f)
            except Exception:
                continue
            w = j.get("width_mm"); d = j.get("depth_mm") or j.get("height_mm")
            out = {}
            if w:
                out["w_in"] = round(w / 25.4, 4)
            if d:
                out["depth_in"] = round(d / 25.4, 4)
            sz = j.get("size_px")
            if w and sz:
                out["h_in"] = round(w / 25.4 * sz[1] / sz[0], 4)
            out["engine"] = "Hi3D" if "hi3d" in json.dumps(j).lower() else ("Marigold V2" if "marigold" in json.dumps(j).lower() else None)
            for k in ("licence", "ok_to_sell", "credit"):          # Free Library art: its licence + credit travel with it
                if k in j:
                    out[k] = j[k]
            if j.get("library_source"):
                out["source"], out["engine"] = j["library_source"], "Free Library"
            return out
    return {}


def scan(limit=5000):
    """walk the roots (read-only) -> entries"""
    out = []
    for r in roots():
        top = r["path"]
        if not os.path.isdir(top):
            continue
        for d, dirs, files in os.walk(top):
            dirs[:] = [x for x in dirs if not x.startswith((".", "_")) and x.lower() not in ("__pycache__", "nc", "tmp")
                       and not (d == top and x in r.get("skip", ()))]   # a sub-folder that is a root of its own
            if r.get("only") and r["only"] not in d.lower():
                continue
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext not in EXT or (SKIP.search(f) and r.get("names") != "any"):   # "Ranch Gate" is a clip, not a gate picture
                    continue
                if r.get("kinds") and ("hm16" if "hm16" in f.lower() else EXT[ext]) not in r["kinds"]:
                    continue
                if ext == ".png" and "hm16" not in f.lower() and "height" not in f.lower():
                    continue                              # pictures are not reliefs: only heightmaps
                p = os.path.join(d, f)
                e = dict(id=_id(p), name=os.path.splitext(f)[0], path=p, kind="hm16" if "hm16" in f.lower() else EXT[ext],
                         w_in=None, h_in=None, depth_in=None, source=r.get("source", top), engine=r.get("engine"), tags=_tags(p, top))
                e.update({k: v for k, v in _sidecar(p).items() if v is not None})
                th = os.path.join(CACHE, e["id"] + ".png")
                e["thumb"] = th if os.path.exists(th) else None
                out.append(e)
                if len(out) >= limit:
                    return out
    return out


_INDEX = {}


def search(query="", limit=200):
    if not _INDEX:
        for e in scan():
            _INDEX[e["id"]] = e
    q = [w for w in re.split(r"\s+", query.lower().strip()) if w]
    hits = [e for e in _INDEX.values() if all(w in (e["name"] + " " + " ".join(e["tags"]) + " " + e["source"]).lower() for w in q)]
    return sorted(hits, key=lambda e: e["name"].lower())[:int(limit)]


def get(rid):
    if rid not in _INDEX:
        search()
    if rid not in _INDEX:
        raise KeyError(f"no relief {rid} in the library")
    return _INDEX[rid]


def load_ok16(path):
    """True when the file is a 16-bit single-channel PNG (can be adopted byte-for-byte)"""
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.mode in ("I;16", "I;16B", "I;16L", "I")
    except Exception:
        return False


def heightmap(entry_or_path, px_per_in=100):
    """0..1 float heightmap (row 0 = TOP of the picture, image convention) for png / exr / stl entries"""
    e = entry_or_path if isinstance(entry_or_path, dict) else dict(path=entry_or_path, kind=EXT.get(os.path.splitext(entry_or_path)[1].lower(), "png"))
    p = e["path"]
    if e["kind"] in ("hm16", "png", "tif"):
        from ..model.relief import load_map
        return load_map(p)
    if e["kind"] == "exr":
        import cv2
        os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")
        h = cv2.imread(p, cv2.IMREAD_UNCHANGED)
        h = h[..., 0] if h.ndim == 3 else h
        h = h.astype(np.float64)
        return (h - h.min()) / max(h.max() - h.min(), 1e-12)
    if e["kind"] == "stl":
        return stl_heightmap(p, px_per_in)
    raise ValueError(f"cannot read {p}")


def stl_heightmap(path, px_per_in=100):
    """top view of a relief STL -> 0..1 heightmap (max z per pixel), cached"""
    os.makedirs(CACHE, exist_ok=True)
    c = os.path.join(CACHE, _id(path) + "_hm.npy")
    if os.path.exists(c):
        return np.load(c)
    import trimesh
    m = trimesh.load(path, force="mesh")
    lo, hi = m.bounds
    w = hi[0] - lo[0]
    scale = 1.0 if w < 120 else 1 / 25.4                       # mm STLs (Carveco) vs inch STLs
    nx = int(min(2048, max(64, w * scale * px_per_in)))
    ny = int(nx * (hi[1] - lo[1]) / max(w, 1e-9))
    H = np.full((ny, nx), -np.inf)
    V = m.vertices
    for tri in m.faces:
        P = V[tri]
        u = (P[:, 0] - lo[0]) / w * (nx - 1); v = (hi[1] - P[:, 1]) / (hi[1] - lo[1]) * (ny - 1); z = P[:, 2]
        i0, i1 = int(max(0, np.floor(u.min()))), int(min(nx - 1, np.ceil(u.max())))
        j0, j1 = int(max(0, np.floor(v.min()))), int(min(ny - 1, np.ceil(v.max())))
        det = (v[1] - v[2]) * (u[0] - u[2]) + (u[2] - u[1]) * (v[0] - v[2])
        if abs(det) < 1e-12:
            continue
        I, J = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1))
        l0 = ((v[1] - v[2]) * (I - u[2]) + (u[2] - u[1]) * (J - v[2])) / det
        l1 = ((v[2] - v[0]) * (I - u[2]) + (u[0] - u[2]) * (J - v[2])) / det
        l2 = 1 - l0 - l1
        ins = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        zz = l0 * z[0] + l1 * z[1] + l2 * z[2]
        sub = H[j0:j1 + 1, i0:i1 + 1]
        sub[ins] = np.maximum(sub[ins], zz[ins])
    fin = np.isfinite(H)
    base = H[fin].min() if fin.any() else 0
    H = np.where(fin, H, base)
    H = (H - H.min()) / max(H.max() - H.min(), 1e-12)
    np.save(c, H)
    return H


def thumb(rid, size=256):
    """a shaded thumbnail (made once, cached)"""
    e = get(rid)
    os.makedirs(CACHE, exist_ok=True)
    out = os.path.join(CACHE, rid + ".png")
    if not os.path.exists(out):
        shaded_png(heightmap(e), out, size)
    e["thumb"] = out
    return out


def shaded_png(h, out, size=None, dark=True):
    """hillshade picture of a 0..1 map (image rows, row 0 = top)"""
    from matplotlib.colors import LightSource
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    hh = h
    if size:
        k = max(1, int(max(h.shape) / size))
        hh = h[::k, ::k]
    rgb = LightSource(315, 40).shade(hh, cmap=plt.get_cmap("copper"), vert_exag=max(hh.shape) / 40, blend_mode="soft")
    plt.imsave(out, rgb)
    return out
