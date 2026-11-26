"""Free-library downloads -> what Bois D'Arc Design carves, in OPEN formats (the same set as Joe's converted Vectric clipart):
  vectors   the SVG itself (read by our own SVG reader: paths, closed shapes, size) + a line picture
  reliefs   a mesh (GLB / glTF / OBJ / STL) seen from the FRONT -> <name>_hm16.png (16-bit, white = high) + <name>.stl (mm) +
            <name>_relief.json (size, depth) + a shaded picture
  textures  a displacement map -> <name>_hm16.png + _relief.json (one tile at the source's real size)
  terrain   USGS 3DEP elevation for a lat / long box -> <name>_hm16.png + .stl + _relief.json sized to the board
Heights are 0..1 in the PNG; the JSON gives the carved depth. Sizes in the JSON are mm (as the relief library reads them)."""
import json
import math
import os

import numpy as np

from ..relief import vectric_clipart as VC

IN = 25.4
STL_STEP_IN = 0.02                      # free-library STLs on a 0.02 in grid (the PNG keeps every point; Drive space matters)


# ================================================================================ shared
def save_relief(h, width_in, height_in, depth_in, base, meta, stl=True):
    """h: 0..1, row 0 = the picture's TOP -> base_hm16.png (+ base.stl) + base_relief.json + base_picture.png; returns the json"""
    from PIL import Image
    h = np.clip(np.nan_to_num(np.asarray(h, float)), 0, 1)
    os.makedirs(os.path.dirname(base), exist_ok=True)
    png = base + "_hm16.png"
    Image.fromarray(np.round(h * 65535).astype(np.uint16)).save(png)
    out = dict(meta, width_mm=round(width_in * IN, 3), height_mm=round(height_in * IN, 3), depth_mm=round(depth_in * IN, 4),
               size_px=[int(h.shape[1]), int(h.shape[0])], heightmap=png, w_in=round(width_in, 4), h_in=round(height_in, 4),
               depth_in=round(depth_in, 4))
    if stl:
        out["stl"] = base + ".stl"
        out["stl_units"] = "mm"
        VC.write_stl(h, width_in * IN, height_in * IN, depth_in * IN, out["stl"], step_in=STL_STEP_IN)
    out["picture"] = shaded(h, base + "_picture.png")
    with open(base + "_relief.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    return out


def shaded(h, out, size=512):
    """a lit picture of a heightmap (row 0 = top), for the window's thumbnails and the contact sheet"""
    from matplotlib.colors import LightSource
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    k = max(1, int(max(h.shape) / size))
    hh = h[::k, ::k]
    rgb = LightSource(315, 45).shade(hh, cmap=plt.get_cmap("copper"), vert_exag=max(hh.shape) / 30, blend_mode="soft")
    plt.imsave(out, rgb)
    return out


# ================================================================================ vectors
def vector_item(svg, picture=None):
    """read the SVG the way an import will (inches, Y up): paths, closed shapes, size; + a line picture. Raises when unreadable"""
    from ..io import vectors as IV
    d = IV.read(svg)
    paths = d["paths"]
    if not paths:
        raise ValueError("no vector paths in the SVG")
    x0, y0, x1, y1 = d["bbox"]
    closed = sum(1 for p in paths if p["closed"])
    nodes = sum(len(p.get("pts") or p.get("points") or []) for p in paths)
    info = dict(paths=len(paths), closed=closed, nodes=nodes, size_in=[round(x1 - x0, 4), round(y1 - y0, 4)],
                cnc=("ready" if closed and len(paths) <= 1500 else ("busy - many paths" if closed else "open lines only - engrave")))
    if picture:
        info["picture"] = line_picture(paths, d["bbox"], picture)
    return info


def line_picture(paths, bbox, out, px=512):
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = bbox
    s = (px - 20) / max(x1 - x0, y1 - y0, 1e-9)
    im = Image.new("RGB", (px, px), (250, 248, 244))
    dr = ImageDraw.Draw(im)
    ox = (px - (x1 - x0) * s) / 2
    oy = (px - (y1 - y0) * s) / 2
    for p in paths:
        pts = p.get("pts") or p.get("points") or []
        if len(pts) < 2:
            continue
        xy = [(ox + (x - x0) * s, px - (oy + (y - y0) * s)) for x, y in ((q[0], q[1]) for q in pts)]
        if p["closed"]:
            xy.append(xy[0])
        dr.line(xy, fill=(40, 30, 20), width=2)
    im.save(out)
    return out


# ================================================================================ meshes -> reliefs
def load_mesh(path):
    """any mesh file -> one trimesh (a glTF's textures are not needed: we drop them so a missing picture never stops the load)"""
    import trimesh
    if path.lower().endswith(".gltf") and not path.lower().endswith("_geometry.gltf"):
        with open(path, encoding="utf-8") as f:
            g = json.load(f)
        for k in ("images", "textures", "samplers"):
            g.pop(k, None)
        for m in g.get("materials", []):
            pbr = m.get("pbrMetallicRoughness") or {}
            for k in list(pbr):
                if k.endswith("Texture"):
                    pbr.pop(k)
            for k in [k for k in m if k.endswith("Texture")]:
                m.pop(k)
        lean = path[:-5] + "_geometry.gltf"
        with open(lean, "w", encoding="utf-8") as f:
            json.dump(g, f)
        path = lean
    s = trimesh.load(path, force="scene", process=False)
    if isinstance(s, trimesh.Scene):
        geo = (s.to_geometry() if hasattr(s, "to_geometry") else s.dump(concatenate=True)) if s.geometry else None
        if geo is None:
            raise ValueError(f"{os.path.basename(path)}: no geometry")
        m = geo
    else:
        m = s
    if not len(m.faces):
        raise ValueError(f"{os.path.basename(path)}: no triangles")
    return m


VIEWS = {   # glTF convention: +Y up, the object faces +Z. A view = which way we look at it (the relief's height is toward us)
    "front": np.eye(3), "back": np.diag([-1.0, 1.0, -1.0]),
    "left": np.array([[0, 0, 1.0], [0, 1.0, 0], [-1.0, 0, 0]]), "right": np.array([[0, 0, -1.0], [0, 1.0, 0], [1.0, 0, 0]]),
    "top": np.array([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]]), "bottom": np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]]),
}


def zbuffer(V, F, nx, ny):
    """max Z per pixel of a mesh already scaled to pixels (x 0..nx-1 left->right, y 0..ny-1 bottom->top) -> [ny, nx], -inf = none.
    Triangles go in bunches by pixel-box size (1, 2, 4 ... 64 points square; numpy, no per-triangle Python loop), the few bigger
    ones one at a time."""
    H = np.full(ny * nx, -np.inf)
    T = V[F]                                                       # [n, 3, 3]
    lo = np.maximum(np.floor(T[:, :, :2].min(1)).astype(int), 0)
    hi = np.minimum(np.ceil(T[:, :, :2].max(1)).astype(int), [nx - 1, ny - 1])
    size = hi - lo + 1
    keep = (size[:, 0] > 0) & (size[:, 1] > 0)
    T, lo, size = T[keep], lo[keep], size[keep]
    side = size.max(1)
    prev = 0
    for b in (1, 2, 4, 8, 16, 32, 64):
        sel = np.where((side > prev) & (side <= b))[0]
        prev = b
        step = max(1, 2_000_000 // (b * b))
        for c in range(0, len(sel), step):
            _raster(H, nx, T[sel[c:c + step]], lo[sel[c:c + step]], b, b)
    for i in np.where(side > 64)[0]:
        _raster(H, nx, T[i:i + 1], lo[i:i + 1], int(size[i, 0]), int(size[i, 1]))
    return H.reshape(ny, nx)


def _raster(H, nx, T, lo, w, h):
    ny = len(H) // nx
    gx, gy = np.meshgrid(np.arange(w), np.arange(h))
    px = lo[:, 0, None] + gx.ravel()[None, :]                       # [n, w*h]
    py = lo[:, 1, None] + gy.ravel()[None, :]
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    ok = np.abs(det) > 1e-12
    det = np.where(ok, det, 1.0)
    l0 = ((b[:, 1, None] - c[:, 1, None]) * (px - c[:, 0, None]) + (c[:, 0, None] - b[:, 0, None]) * (py - c[:, 1, None])) / det[:, None]
    l1 = ((c[:, 1, None] - a[:, 1, None]) * (px - c[:, 0, None]) + (a[:, 0, None] - c[:, 0, None]) * (py - c[:, 1, None])) / det[:, None]
    l2 = 1 - l0 - l1
    ins = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6) & ok[:, None] & (px < nx) & (py < ny)
    z = l0 * a[:, 2, None] + l1 * b[:, 2, None] + l2 * c[:, 2, None]
    idx = (py * nx + px)[ins]
    np.maximum.at(H, idx, z[ins])


def mesh_heightmap(path, view="front", px=900):
    """a mesh seen from `view` -> (h 0..1 with row 0 = top, aspect w/h, inside mask). The longer side gets `px` points."""
    m = load_mesh(path)
    V = np.asarray(m.vertices, float) @ VIEWS.get(view, VIEWS["front"]).T
    lo, hi = V.min(0), V.max(0)
    span = hi - lo
    if span[0] <= 0 or span[1] <= 0:
        raise ValueError("the model is flat from this view")
    s = (px - 1) / max(span[0], span[1])
    nx, ny = int(round(span[0] * s)) + 1, int(round(span[1] * s)) + 1
    P = np.c_[(V[:, 0] - lo[0]) * s, (V[:, 1] - lo[1]) * s, V[:, 2]]
    H = zbuffer(P, np.asarray(m.faces), nx, ny)[::-1]               # rows: top first
    inside = np.isfinite(H)
    if not inside.any():
        raise ValueError("nothing seen from this view")
    from scipy import ndimage
    inside = ndimage.binary_closing(inside, iterations=1) & ndimage.binary_fill_holes(inside) | inside
    Hf = np.where(np.isfinite(H), H, np.nan)
    if np.isnan(Hf[inside]).any():                                 # pin-holes inside the outline: the neighbours' height
        idx = ndimage.distance_transform_edt(np.isnan(Hf), return_distances=False, return_indices=True)
        Hf = Hf[tuple(idx)]
    zmin, zmax = float(np.nanmin(Hf[inside])), float(np.nanmax(Hf[inside]))
    h = np.where(inside, (Hf - zmin) / max(zmax - zmin, 1e-12), 0.0)
    return np.nan_to_num(h), span[0] / span[1], inside, float(span[2])


def mesh_relief(path, base, meta, width_in=8.0, depth_in=0.375, view="front", lift=0.0, px=900, stl=True):
    """a downloaded model -> a carvable relief `width_in` wide and `depth_in` deep (the model's front squeezed linearly into that
    depth; `lift` raises the whole outline off the background by that share of the depth)"""
    h, aspect, inside, model_depth = mesh_heightmap(path, view, px)
    if lift:
        h = np.where(inside, lift + (1 - lift) * h, 0.0)
    w = float(width_in)
    return save_relief(h, w, w / aspect, float(depth_in), base, dict(meta, view=view, from_mesh=path, squeezed="linear",
                                                                       lift=lift), stl=stl)


def stl_on_demand(relief_json):
    """the STL of a relief that was kept without one (the bulk library): from its 16-bit map + size, beside it"""
    from PIL import Image
    with open(relief_json, encoding="utf-8") as f:
        j = json.load(f)
    out = relief_json.replace("_relief.json", ".stl")
    if not os.path.exists(out):
        h = np.asarray(Image.open(j["heightmap"] if os.path.exists(j.get("heightmap", "")) else relief_json.replace("_relief.json", "_hm16.png")),
                       float) / 65535.0
        VC.write_stl(h, j["width_mm"], j["height_mm"], j["depth_mm"], out, step_in=STL_STEP_IN)
    return out


# ================================================================================ textures
def read_height_image(path):
    """a displacement map (16 / 8-bit PNG, JPG, TIFF, EXR) -> 0..1 float, row 0 = top"""
    if path.lower().endswith(".exr"):
        os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")
        import cv2
        a = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    else:
        from PIL import Image
        with Image.open(path) as im:
            if im.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
                a = np.asarray(im, dtype=np.float64)
            else:
                a = np.asarray(im.convert("L"), dtype=np.float64)
    a = np.asarray(a, float)
    if a.ndim == 3:
        a = a[..., 0]
    lo, hi = np.nanpercentile(a, 0.1), np.nanpercentile(a, 99.9)
    return np.clip((a - lo) / max(hi - lo, 1e-12), 0, 1)


def texture_map(path, base, meta, tile_mm=None, depth_in=0.0625, max_px=1024):
    h = read_height_image(path)
    k = max(1, int(math.ceil(max(h.shape) / max_px)))
    h = h[::k, ::k]
    tw = (tile_mm[0] / IN) if tile_mm and tile_mm[0] else 12.0       # one tile at the source's real size (else 12 in)
    th = (tile_mm[1] / IN) if tile_mm and len(tile_mm) > 1 and tile_mm[1] else tw * h.shape[0] / h.shape[1]
    return save_relief(h, tw, th, depth_in, base, dict(meta, tile=True), stl=False)


# ================================================================================ terrain (USGS 3DEP)
EXPORT = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
R = 6378137.0


def merc(lon, lat):
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def unmerc(x, y):
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def terrain_box(lat0, lon0, lat1, lon1, board_w, board_h):
    """the asked box grown (about its centre) to the board's shape, in Web Mercator metres -> (x0, y0, x1, y1), ground metres per
    mercator metre at that latitude"""
    (ax, ay), (bx, by) = merc(min(lon0, lon1), min(lat0, lat1)), merc(max(lon0, lon1), max(lat0, lat1))
    w, h = bx - ax, by - ay
    if w <= 0 or h <= 0:
        raise ValueError("the box has no size: two different latitudes and two different longitudes")
    want = board_w / board_h
    if w / h < want:
        w = h * want
    else:
        h = w / want
    cx, cy = (ax + bx) / 2, (ay + by) / 2
    k = math.cos(math.radians((lat0 + lat1) / 2))
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), k


def fetch_dem(box, nx, ny, dest):
    from . import net
    x0, y0, x1, y1 = box
    url = net.q(EXPORT, bbox=f"{x0:.3f},{y0:.3f},{x1:.3f},{y1:.3f}", bboxSR=3857, imageSR=3857, size=f"{nx},{ny}", format="tiff",
                pixelType="F32", noData=-9999, interpolation="RSP_BilinearInterpolation", f="json")
    j = net.get_json(url, None, timeout=240)                       # the server writes the GeoTIFF and answers its link
    if not j.get("href"):
        raise ValueError(f"USGS answered no elevation file: {str(j)[:200]}")
    return net.fetch(j["href"], dest, timeout=240)


def terrain(lat0, lon0, lat1, lon1, board_w, board_h, depth_in, base, meta, lakes=True, lake_drop_in=1 / 32, res_in=0.01, max_px=1200):
    """a carved topo relief of the box, sized to the board: the box is grown to the board's shape; the lowest ground = the floor,
    the highest = `depth_in`; flat water (lakes, reservoirs) dropped `lake_drop_in` below its shore so it reads as water"""
    import tifffile
    from scipy import ndimage
    box, k = terrain_box(lat0, lon0, lat1, lon1, board_w, board_h)
    nx = int(min(max_px, round(board_w / res_in)))
    ny = int(max(2, round(nx * board_h / board_w)))
    tif = fetch_dem(box, nx, ny, base + "_dem.tif")              # the elevation itself (GeoTIFF, metres) - small, kept with it
    e = np.asarray(tifffile.imread(tif), float)
    if e.ndim == 3:
        e = e[..., 0]
    bad = ~np.isfinite(e) | (e < -1000)
    if bad.all():
        raise ValueError("USGS has no elevation for that box (3DEP covers the United States and its territories)")
    if bad.any():
        idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
        e = e[tuple(idx)]
    lo, hi = float(e.min()), float(e.max())
    h = (e - lo) / max(hi - lo, 1e-9)
    water = np.zeros_like(h, bool)
    if lakes:
        g = ndimage.generic_filter(e, np.ptp, size=5) < 0.05        # dead flat over 5 x 5 points (a lake surface, not a field)
        lab, n = ndimage.label(ndimage.binary_opening(g, iterations=2))
        if n:
            sizes = ndimage.sum(np.ones_like(h), lab, range(1, n + 1))
            big = np.isin(lab, 1 + np.where(sizes > 0.002 * h.size)[0])
            water = big
            h = np.where(water, np.maximum(h - lake_drop_in / max(depth_in, 1e-9), 0.0), h)
            h = (h - h.min()) / max(h.max() - h.min(), 1e-12)
    ground_w_m = (box[2] - box[0]) * k
    m_per_in_h = ground_w_m / board_w
    m_per_in_v = (hi - lo) / max(depth_in, 1e-9)
    nw, se = unmerc(box[0], box[3]), unmerc(box[2], box[1])
    out = save_relief(h, board_w, board_h, depth_in, base, dict(
        meta, box_asked=[lat0, lon0, lat1, lon1], box_carved=dict(north=round(nw[1], 6), west=round(nw[0], 6), south=round(se[1], 6),
                                                                 east=round(se[0], 6)),
        elevation_m=[round(lo, 2), round(hi, 2)], ground_width_m=round(ground_w_m, 1),
        vertical_exaggeration=round(m_per_in_h / max(m_per_in_v, 1e-9), 2), water_share=round(float(water.mean()), 4), dem=tif))
    if water.any():
        from PIL import Image
        Image.fromarray((water * 255).astype(np.uint8)).save(base + "_water.png")
        out["water_mask"] = base + "_water.png"
    return out
