"""Bois D'Arc Design SCULPT workspace (M5, plan 7c "Carveco no longer needed"), the engine side.

The brushes run in the window (crates/ui-egui/src/sculpt_brush.rs: live, on the relief at its real size). The engine gives the
window what it cannot do alone and keeps what CAM reads:

  open        a relief to sculpt, from a design's relief slot, a file (.npy / .npz, 16-bit or 8-bit PNG / TIFF, EXR, STL, Carveco .rlf
              through Carveco's own STL export) or a new flat blank
  shape       the shape editor's profiles (dome / round / angle / flat / plane, cozy/relief/shapes.py) over closed vectors, ON the
              relief's own grid, so the window merges it cell for cell
  save        the sculpted relief back into a design's relief slot: a new version (<slot>_vN.png, 16-bit, + the exact float heights
              <slot>_vN.npy) - the relief CAM (cozy/vector/relief_cam.py) reads that .npy, so it cuts exactly what was sculpted
  export      STL (a closed solid, mm or in), heightmap PNG (16-bit) / EXR (float, inches) / NPY

Every relief here is the same heightmap the rest of the engine uses: <name>.npy (inches, float32, rows Y up, 0 = the relief's floor)
with <name>.json (res_in, w_in, h_in, depth_in). The window reads and writes the same files (LOCALAPPDATA\\CozyCAD\\sculpt)."""
import json
import math
import os
import subprocess
import tempfile
import time

import numpy as np

WORK = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "CozyCAD", "sculpt")
MAX_CELLS = 8_000_000                     # a relief bigger than this is opened coarser (the note says so)
IMAGES = (".png", ".tif", ".tiff", ".jpg", ".jpeg", ".bmp")
FORMATS = ("npy", "png", "exr", "stl")
# Carveco's .rlf is closed: we read it through Carveco's OWN STL export (carveco-mcp drives its menus), never its code
CARVECO_MCP = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Claude Code Work Product", "carveco-mcp")
# Joe's Carveco library already exported (8-10): "<category>_<name without spaces>.stl", e.g. Rose\Rose 1.rlf -> Rose_Rose1.stl
CARVECO_STL = (r"/path/to/shop-drive\1 Joes Folder\Our Cozy Shop\3D Reliefs\My Reliefs", r"/path/to/shop-drive\Our Cozy Shop\3D Reliefs\My Reliefs")


def _f(v, name, positive=True):
    v = float(v)
    if not math.isfinite(v) or (positive and v <= 0):
        raise ValueError(f"{name} must be a {'positive ' if positive else ''}number")
    return v


# ------------------------------------------------------------------------------------------------ the heightmap files
def write(z, res, path, **meta):
    """z (inches, rows Y up) -> <path>.npy (float32) + <path>.json; returns the json"""
    z = np.asarray(z, np.float32)
    if z.ndim != 2 or min(z.shape) < 2 or not np.all(np.isfinite(z)):
        raise ValueError("a relief is a finite 2D grid of at least 2 x 2 heights")
    base = os.path.splitext(path)[0]
    os.makedirs(os.path.dirname(os.path.abspath(base)), exist_ok=True)
    np.save(base + ".npy", z)
    side = base + ".json"
    old = {}
    if os.path.exists(side):
        try:
            with open(side) as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = {}
    m = dict(old, **meta)
    m.update(res_in=float(res), nx=int(z.shape[1]), ny=int(z.shape[0]), w_in=round((z.shape[1] - 1) * float(res), 6),
             h_in=round((z.shape[0] - 1) * float(res), 6), depth_in=round(float(z.max() - min(0.0, float(z.min()))), 6), npy=base + ".npy")
    with open(side, "w") as f:
        json.dump(m, f, indent=1, default=str)
    return m


def read(path):
    """a Cozy heightmap .npy (+ .json) -> (z float32, meta)"""
    z = np.load(path).astype(np.float32)
    mp = os.path.splitext(path)[0] + ".json"
    meta = {}
    if os.path.exists(mp):
        with open(mp) as f:
            meta = json.load(f)
    return z, meta


def work_path(name):
    os.makedirs(WORK, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(name))[:60] or "relief"
    return os.path.join(WORK, f"{safe}_{time.strftime('%H%M%S')}_{os.getpid() % 1000}_{int(time.time() * 1000) % 1000:03d}.npy")


def blank(w_in, h_in, res=0.01, base=0.0):
    w, h, res = _f(w_in, "w"), _f(h_in, "h"), _f(res, "res")
    nx, ny = int(round(w / res)) + 1, int(round(h / res)) + 1
    if nx * ny > MAX_CELLS:
        raise ValueError(f"{w} x {h} in at {res} in is {nx * ny:,} cells - raise the cell size (most {MAX_CELLS:,})")
    return np.full((ny, nx), float(base), np.float32), res


def _resample(z, res, new_res):
    """same footprint, cells of new_res"""
    import cv2
    w, h = (z.shape[1] - 1) * res, (z.shape[0] - 1) * res
    nx, ny = max(2, int(round(w / new_res)) + 1), max(2, int(round(h / new_res)) + 1)
    interp = cv2.INTER_AREA if new_res > res else cv2.INTER_LINEAR
    return cv2.resize(z.astype(np.float32), (nx, ny), interpolation=interp), new_res


def _cap(z, res, note):
    if z.size > MAX_CELLS:
        k = math.sqrt(z.size / MAX_CELLS) * 1.01
        z, res = _resample(z, res, res * k)
        note.append(f"opened at {res:.4f} in cells ({z.shape[1]} x {z.shape[0]}) - the file is finer than the window sculpts")
    return z, res


# ------------------------------------------------------------------------------------------------ open / import
def load(path, width_in=None, depth_in=None, res=None, units=None):
    """any relief file -> (z inches rows Y up, res, notes). Pictures and EXRs without real heights need width_in (+ depth_in)."""
    if not path or not os.path.exists(path):
        raise FileNotFoundError(f"{path}: not on this machine")
    ext = os.path.splitext(path)[1].lower()
    note = []
    if ext == ".npy":
        z, meta = read(path)
        r = float(meta.get("res_in") or meta.get("res") or 0)
        if not r:
            r = _f(width_in, "width_in (the .npy has no .json with its cell size)") / (z.shape[1] - 1)
        z = z - min(0.0, float(z.min()))
    elif ext == ".npz":
        d = np.load(path)
        z, r = d["z"].astype(np.float32), float(d["res"])
        z = z - min(0.0, float(z.min()))
    elif ext in IMAGES or ext == ".exr":
        g = _read_exr(path) if ext == ".exr" else _read_picture(path)
        real = ext == ".exr" and depth_in is None                      # an EXR holds real heights unless told otherwise
        if real:
            g = g / (25.4 if (units or "in") == "mm" else 1.0)
            z = g - float(g.min())
        else:
            if depth_in is None:
                raise ValueError("a picture heightmap needs depth_in (how deep white is) and width_in")
            lo, hi = float(g.min()), float(g.max())
            z = (g - lo) / max(hi - lo, 1e-12) * _f(depth_in, "depth_in", positive=False)
        w = _f(width_in if width_in is not None else (z.shape[1] - 1) * 0.01, "width_in")
        r = w / (z.shape[1] - 1)
        z = z[::-1].copy()                                             # a picture's top row is the relief's back (+Y)
        if width_in is None:
            note.append("no width given: 1 pixel = 0.01 in")
    elif ext == ".stl":
        z, r, u = stl_heightfield(path, res=res or 0.01, units=units)
        note.append(f"STL read in {u}")
    elif ext == ".rlf":
        stl, how = rlf_to_stl(path)
        z, r, u = stl_heightfield(stl, res=res or 0.01, units=units or "mm")
        note.append(f"Carveco relief through {how}")
    else:
        raise ValueError(f"{ext}: a relief is .npy, .npz, .png, .tif, .jpg, .bmp, .exr, .stl or Carveco .rlf")
    z = np.asarray(z, np.float32)
    if res and abs(float(res) - r) > 1e-9 and ext not in (".stl", ".rlf"):
        z, r = _resample(z, r, _f(res, "res"))
    if depth_in is not None and ext in (".npy", ".npz", ".stl", ".rlf"):
        hi = float(z.max())
        if hi > 0:
            z = z / hi * _f(depth_in, "depth_in", positive=False)
    z, r = _cap(z, r, note)
    return z, float(r), note


def _read_picture(path):
    import cv2
    g = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if g is None:
        raise ValueError(f"{path}: not a picture OpenCV can read")
    if g.ndim == 3:
        g = cv2.cvtColor(g[..., :3], cv2.COLOR_BGR2GRAY) if g.dtype == np.uint8 else g[..., :3].mean(axis=2)
    scale = 65535.0 if g.dtype == np.uint16 else (255.0 if g.dtype == np.uint8 else 1.0)
    return g.astype(np.float32) / scale


def _read_exr(path):
    try:
        import OpenEXR
    except ImportError as e:                                           # pip install OpenEXR (free; logged in SPEND.md 10-19)
        raise RuntimeError("EXR needs the OpenEXR package on this machine (py -m pip install OpenEXR)") from e
    with OpenEXR.File(path) as f:
        ch = f.channels()
        for k in ("Y", "Z", "R", "depth", "RGB", "RGBA"):
            if k in ch:
                g = np.asarray(ch[k].pixels, np.float32)
                break
        else:
            g = np.asarray(next(iter(ch.values())).pixels, np.float32)
    if g.ndim == 3:
        g = g[..., 0]
    return np.nan_to_num(g, nan=0.0, posinf=0.0, neginf=0.0)


def stl_heightfield(path, res=0.01, units=None):
    """a relief STL seen from above -> (z inches rows Y up, res, units). Units: the file's .json sidecar (our exports), else given,
    else mm when it is wider than the bed (48 in) could hold in inches."""
    import trimesh
    from scipy.interpolate import griddata
    side = os.path.splitext(path)[0] + ".json"
    if units is None and os.path.exists(side):
        try:
            with open(side) as f:
                units = json.load(f).get("stl_units")
        except (OSError, ValueError):
            units = None
    m = trimesh.load(path, force="mesh")
    V = np.asarray(m.vertices, float)
    lo, hi = V.min(axis=0), V.max(axis=0)
    if units is None:
        units = "mm" if max(hi[0] - lo[0], hi[1] - lo[1]) > 48 else "in"
    k = 1 / 25.4 if units == "mm" else 1.0
    V = (V - lo) * k
    res = _f(res, "res")
    w, h = (hi[0] - lo[0]) * k, (hi[1] - lo[1]) * k
    nx, ny = int(round(w / res)) + 1, int(round(h / res)) + 1
    if nx * ny > MAX_CELLS:
        res = math.sqrt(w * h / MAX_CELLS) * 1.01
        nx, ny = int(round(w / res)) + 1, int(round(h / res)) + 1
    # the top surface: per x, y the highest vertex (walls and the bottom share the rim's x, y but sit lower)
    key = np.round(V[:, :2] / (res * 1e-3)).astype(np.int64)
    order = np.lexsort((-V[:, 2], key[:, 1], key[:, 0]))
    ks = key[order]
    first = np.ones(len(ks), bool)
    first[1:] = np.any(ks[1:] != ks[:-1], axis=1)
    top = V[order][first]
    gx, gy = np.meshgrid(np.arange(nx) * res, np.arange(ny) * res)
    z = griddata(top[:, :2], top[:, 2], (gx, gy), method="linear")
    bad = ~np.isfinite(z)                                              # grid nodes a hair outside the hull (float rounding at the rim)
    if bad.any():
        z[bad] = griddata(top[:, :2], top[:, 2], (gx[bad], gy[bad]), method="nearest")
    floor = float(z.min())
    return (z - floor).astype(np.float32), res, units


def rlf_to_stl(rlf):
    """Carveco .rlf -> an STL Carveco itself exported: one already beside it / in My Reliefs / our cache, else Carveco's own
    Relief > Export > Create Triangle Mesh driven through carveco-mcp (Carveco Maker must be open on this machine)."""
    stem = os.path.splitext(os.path.basename(rlf))[0]
    category = os.path.basename(os.path.dirname(os.path.abspath(rlf)))
    cache = os.path.join(WORK, "rlf")
    names = (stem + ".stl", f"{category}_{stem.replace(' ', '')}.stl")
    for d in (os.path.dirname(os.path.abspath(rlf)),) + tuple(CARVECO_STL) + (cache,):
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return p, f"Carveco's STL export ({os.path.basename(p)})"
    py = os.path.join(CARVECO_MCP, ".venv", "Scripts", "python.exe")
    if not os.path.exists(py):
        raise RuntimeError(f"{rlf}: export it to STL in Carveco (Relief > Export > Create Triangle Mesh) - carveco-mcp is not on this machine")
    os.makedirs(cache, exist_ok=True)
    out = os.path.join(cache, stem + ".stl")
    code = ("import sys; sys.path.insert(0, sys.argv[3]); from carveco_mcp.relief import convert_relief_to_stl; "
            "convert_relief_to_stl(sys.argv[1], sys.argv[2])")
    try:
        r = subprocess.run([py, "-c", code, os.path.abspath(rlf), out, os.path.join(CARVECO_MCP, "src")], capture_output=True, text=True,
                           timeout=240, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"{rlf}: Carveco's export did not finish in 4 minutes") from e
    if r.returncode != 0 or not os.path.exists(out):
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["no answer"]
        raise RuntimeError(f"{rlf}: Carveco's STL export failed ({tail[0]}) - open Carveco Maker on this machine and try again")
    return out, "Carveco's own STL export (carveco-mcp)"


# ------------------------------------------------------------------------------------------------ shapes from vectors, on the grid
def shape(vectors, profile, height, angle, base, x0, y0, res, nx, ny, outside=0.0):
    """the shape editor's profile over closed vectors ([{closed, pts: [[x, y] ..]}], inches in the relief's frame) on the relief's own
    grid (node i, j at x0 + i res, y0 + j res) -> z (ny, nx); cells outside the vectors get `outside` (NaN: the window merges the shape
    inside its vectors only)"""
    from ..nest.nester import _raster
    from ..vector import geom as G
    from .shapes import profile_z
    reg = G.regions(vectors)
    if reg.is_empty:
        raise ValueError("no closed vectors: pick closed sketch profiles")
    nx, ny, res = int(nx), int(ny), _f(res, "res")
    if nx * ny > MAX_CELLS * 2:
        raise ValueError("the grid is too big")
    inside = _raster(reg, float(x0), float(y0), nx, ny, cell=res, grow_cells=0) > 0.5
    if not inside.any():
        raise ValueError("the vectors are outside the relief")
    z = profile_z(inside, res, profile, _f(height, "height", positive=False), float(angle), float(base)).astype(np.float32)
    return np.where(inside, z, np.float32(outside)).astype(np.float32)


# ------------------------------------------------------------------------------------------------ export
def export(z, res, path, fmt=None, units="mm", base_in=0.125):
    """write a relief as STL (closed solid: the surface, walls and a bottom base_in under the floor; mm or in), PNG (16-bit, white =
    high, + .json with its size), EXR (float heights in inches) or NPY. Returns {path, fmt, ...}."""
    fmt = (fmt or os.path.splitext(path)[1].lstrip(".")).lower()
    if fmt not in FORMATS:
        raise ValueError(f"export as one of {FORMATS}")
    if not path.lower().endswith("." + fmt):
        path = os.path.splitext(path)[0] + "." + fmt
    _not_removable(path)
    z = np.asarray(z, np.float32)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    w_in, h_in = (z.shape[1] - 1) * res, (z.shape[0] - 1) * res
    out = dict(path=path, fmt=fmt, w_in=round(w_in, 4), h_in=round(h_in, 4), depth_in=round(float(z.max() - z.min()), 4), res_in=res)
    if fmt == "npy":
        write(z, res, path, exported=time.strftime("%Y-%m-%d %H:%M:%S"))
    elif fmt == "png":
        import cv2
        lo, hi = float(z.min()), float(z.max())
        g = np.clip(np.round((z - lo) / max(hi - lo, 1e-12) * 65535), 0, 65535).astype(np.uint16)[::-1]
        if not cv2.imwrite(path, g):
            raise OSError(f"could not write {path}")
        _side(path, dict(out, kind="16-bit heightmap, white = high, top row = back"))
    elif fmt == "exr":
        try:
            import OpenEXR
        except ImportError as e:
            raise RuntimeError("EXR needs the OpenEXR package on this machine (py -m pip install OpenEXR)") from e
        with OpenEXR.File({"compression": OpenEXR.ZIP_COMPRESSION, "type": OpenEXR.scanlineimage}, {"Y": np.ascontiguousarray(z[::-1])}) as f:
            f.write(path)
        _side(path, dict(out, kind="float heights in inches, top row = back"))
    else:
        tris = solid(z, res, base_in) * (25.4 if units == "mm" else 1.0)
        write_stl(path, tris, f"Bois D'Arc Design relief {w_in:.3f} x {h_in:.3f} in")
        out.update(units=units, triangles=int(len(tris)), base_in=base_in)
        _side(path, dict(out, stl_units=units))
    return out


def _side(path, meta):
    with open(os.path.splitext(path)[0] + ".json", "w") as f:
        json.dump(meta, f, indent=1)


def _not_removable(path):
    """never a USB stick (the REMOVABLE_USB_DRIVE) - exports go to Joe's folders"""
    if os.name != "nt":
        return
    import ctypes
    drive = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
    if ctypes.windll.kernel32.GetDriveTypeW(drive) == 2:                # DRIVE_REMOVABLE
        raise PermissionError(f"{drive} is a removable drive - Bois D'Arc Design never writes to the REMOVABLE_USB_DRIVE or a stick")


def solid(z, res, base_in=0.125):
    """a closed triangle solid of the relief (inches): the top surface, four walls and a flat bottom base_in below the floor"""
    z = np.asarray(z, np.float64)
    ny, nx = z.shape
    xs, ys = np.arange(nx) * res, np.arange(ny) * res
    X, Y = np.meshgrid(xs, ys)
    P = np.stack([X, Y, z], axis=-1)
    a, b, c, d = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
    top = np.concatenate([np.stack([a, b, c], -2).reshape(-1, 3, 3), np.stack([a, c, d], -2).reshape(-1, 3, 3)])
    zb = float(z.min()) - float(base_in)

    def wall(line, outward):
        p0, p1 = line[:-1], line[1:]
        q0, q1 = p0.copy(), p1.copy()
        q0[:, 2] = zb
        q1[:, 2] = zb
        t1 = np.stack([p0, q0, q1], 1)
        t2 = np.stack([p0, q1, p1], 1)
        t = np.concatenate([t1, t2])
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        flip = (n @ np.asarray(outward, float)) < 0
        t[flip] = t[flip][:, ::-1]
        return t

    walls = [wall(P[0], (0, -1, 0)), wall(P[-1], (0, 1, 0)), wall(P[:, 0], (-1, 0, 0)), wall(P[:, -1], (1, 0, 0))]
    # the bottom: a fan from its middle to every rim point the walls end on (no T-junctions: the solid stays watertight)
    ring = np.concatenate([P[0, :-1], P[:-1, -1], P[-1, :0:-1], P[:0:-1, 0]]).copy()
    ring[:, 2] = zb
    c = np.array([xs[-1] / 2, ys[-1] / 2, zb])
    nxt = np.roll(ring, -1, axis=0)
    bot = np.stack([np.broadcast_to(c, ring.shape), nxt, ring], 1)    # clockwise seen from above = facing down
    return np.concatenate([top] + walls + [bot])


def write_stl(path, tris, name="Bois D'Arc Design relief"):
    tris = np.asarray(tris, np.float32)
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.where(ln > 0, n / np.maximum(ln, 1e-30), 0).astype(np.float32)
    rec = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, tris
    with open(path, "wb") as f:
        f.write(name.encode("ascii", "replace")[:80].ljust(80, b" "))
        f.write(np.uint32(len(tris)).tobytes())
        f.write(rec.tobytes())


# ------------------------------------------------------------------------------------------------ a design's relief slot
def open_slot(store, doc, slot):
    """a slot's current relief as heights in inches: the exact sculpted .npy when the version has one, else the 16-bit map x depth"""
    from . import assets as ra
    from ..model.relief import load_map
    r = store.recipe(doc)
    if slot not in r.get("reliefs", {}):
        raise KeyError(f"{doc} has no relief slot {slot!r} (slots: {sorted(r.get('reliefs', {}))})")
    rel = r["reliefs"][slot]
    cur = ra.resolve(store, doc, rel)
    side = cur[:-4] + ".json"
    meta = {}
    if os.path.exists(side):
        with open(side) as f:
            meta = json.load(f)
    if meta.get("npy") and os.path.exists(ra.resolve(store, doc, meta["npy"])):
        z, m2 = read(ra.resolve(store, doc, meta["npy"]))
        return z, float(m2.get("res_in") or meta["res_in"]), dict(meta, asset=rel, exact=True)
    sizes = ra.slot_sizes(r, store.dir(doc))
    w_in, h_in, depth = sizes.get(slot, (None, None, None))
    h01 = load_map(cur)[::-1]                                          # bottom-up rows
    if w_in is None:
        raise KeyError(f"{doc}: no size known for slot {slot!r}")
    res = float(w_in) / (h01.shape[1] - 1)
    ny = int(round(float(h_in) / res)) + 1
    if ny != h01.shape[0]:
        import cv2
        h01 = cv2.resize(h01.astype(np.float32), (h01.shape[1], ny), interpolation=cv2.INTER_LINEAR)
    z, res = _cap(np.asarray(h01 * float(depth), np.float32), res, [])
    return z, res, dict(meta, asset=rel, exact=False, w_in=w_in, h_in=h_in, depth_in=depth)


def to_slot(store, doc, slot, z, res, caller, note=""):
    """write the sculpted relief as the slot's NEXT version: <slot>_vN.png (16-bit over the slot's depth) + <slot>_vN.npy (the exact
    float heights the relief CAM reads) + one sidecar (history + size). Changes the recipe IN MEMORY only: returns (recipe, info)."""
    from . import assets as ra
    ra.check_slot(slot)
    z = np.asarray(z, np.float32)
    rec = store.recipe(doc)
    sizes = ra.slot_sizes(rec, store.dir(doc))
    owned = slot in sizes and slot not in rec.get("relief_sizes", {})
    w_in, h_in = (z.shape[1] - 1) * res, (z.shape[0] - 1) * res
    zmax = float(z.max())
    notes = []
    if owned:
        sw, sh, depth = (float(v) for v in sizes[slot])
        if abs(sw - w_in) > res or abs(sh - h_in) > res:
            notes.append(f"the slot is {sw:.3f} x {sh:.3f} in; this relief is {w_in:.3f} x {h_in:.3f} in - the part stretches it to fit")
        if zmax > depth + 1e-6:
            notes.append(f"taller ({zmax:.4f} in) than the slot's depth ({depth:.4f} in): the 16-bit map is scaled to fit; the .npy keeps it")
        scale = max(depth, zmax, 1e-9)
    else:
        depth = zmax
        scale = max(zmax, 1e-9)
    png, n = ra._next(store, doc, slot)
    ra._write16(np.clip(z[::-1] / scale, 0, 1).astype(np.float64), png)
    base = png[:-4]
    prev_rel = rec.get("reliefs", {}).get(slot)
    prev = {}
    if prev_rel and os.path.exists(ra.resolve(store, doc, prev_rel)[:-4] + ".json"):
        with open(ra.resolve(store, doc, prev_rel)[:-4] + ".json") as f:
            prev = json.load(f)
    hist = prev.get("history", []) + [dict(op="sculpt", by=caller, note=note, from_version=prev.get("version"), res_in=res,
                                          time=time.strftime("%Y-%m-%d %H:%M:%S"))]
    side = dict(slot=slot, version=n, made=time.strftime("%Y-%m-%d %H:%M:%S"), history=hist)
    with open(base + ".json", "w") as f:
        json.dump(side, f, indent=1, default=str)
    m = write(z, res, base + ".npy")
    rel_png = os.path.relpath(png, store.dir(doc)).replace("\\", "/")
    rel_npy = os.path.relpath(base + ".npy", store.dir(doc)).replace("\\", "/")
    with open(base + ".json") as f:
        side = json.load(f)
    side["npy"] = rel_npy                                              # relative: the design works on every machine
    with open(base + ".json", "w") as f:
        json.dump(side, f, indent=1, default=str)
    rec.setdefault("reliefs", {})[slot] = rel_png
    if not owned:
        rec.setdefault("relief_sizes", {})[slot] = [round(w_in, 6), round(h_in, 6), round(depth, 6)]
    info = dict(slot=slot, asset=rel_png, npy=base + ".npy", npy_rel=rel_npy, version_of_slot=n, w_in=m["w_in"], h_in=m["h_in"],
                depth_in=round(depth, 6), res_in=res, notes=notes)
    return rec, info

