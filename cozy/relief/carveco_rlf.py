"""Joe's Carveco relief library -> Bois D'Arc Design reliefs in OPEN formats (Joe 10-20: "CarveCo also has a bunch of Clipart and reliefs we
need to also incorporate ... .rlf files we might be able to convert to something else").

What is in an .rlf (read from Joe's own files; no Carveco program is opened, run or taken apart for this):
  text      CRLF lines: "Relief is W pixels wide by H pixels high", "In real units the relief is 12.00" wide by 6.00" high"
            (mm or "), max / min height, position, vertical resolution, height range - then 0x1A
  binary    04 01 00 01, W and H (big-endian u16), a flag, then length-prefixed number strings: width, height, max, min, the
            height scale (units per file step), 01 02 00 xx, position x y z, 03 00 01 00 00 00 00
  outline   the relief's outline as runs over the W x H grid, row 0 = the picture's top: each byte's top bit = inside (1) or
            background (0), its low 7 bits = how many pixels; runs of one kind simply follow each other (7f 7f 21 = 287)
  tag       32 hex characters (UTF-16BE), different in every file
  heights   13 bytes + 2 bytes for every inside pixel - ENCRYPTED (nothing in it correlates at any spacing; every file has its own
            tag). Carveco protects its library art this way, so we do NOT decode it: that would be getting round a lock on
            licensed art.
  preview   120 x 120 x 3 bytes (BGR, bottom row first), then 65 87 21 43

So the heights come the sanctioned way: Carveco's OWN export, Relief > Export > As File > "16-Bit TIFF Image" (full resolution,
0..65535 = the relief's min..max height; files over 4 million pixels open reduced, Carveco says so). Area51 runs those exports in
Carveco's normal UI (scripts beside this module's proof; posted messages only, Joe's mouse never moves). This module reads the
plain parts directly and turns each TIFF into our own copies: a 16-bit heightmap PNG (what Bois D'Arc Design carves), a watertight binary
STL in mm, a JSON note and a picture, in /path/to/shop-drive\\1 Joes Folder\\Cozy Clipart\\Carveco\\<category>. Joe's .rlf files are read
in place, never moved or changed. The art stays Carveco's licensed design whatever the format: carve and sell what is made from
it, never share the files."""
import json
import os
import re
import struct

import numpy as np

from .vectric_clipart import STL_STEP_IN, write_stl, _slug

SRC = r"/path/to/workspace\OneDrive\Documents\Carveco\Reliefs"
TIF = r"/path/to/workspace\Claude\carveco_tif"                         # Carveco's own TIFF exports (Area51; made by the export run)
OUT = r"/path/to/shop-drive\1 Joes Folder\Cozy Clipart\Carveco"
PREVIEW = 120
STL_MAX_MB = 30                                                    # one STL at most (the grid coarsens past 0.01 in to fit)


def _num(b, k):
    n = b[k]
    return b[k + 1:k + 1 + n].decode("ascii"), k + 1 + n


def read_rlf(path, header_only=False):
    """the plain parts of a Carveco relief -> dict(size_px=[W, H], width_mm, height_mm, z_max_mm, z_min_mm, position_mm, units,
    mask (H x W bool, row 0 = top), preview (120 x 120 x 3 RGB, row 0 = top), tag, heights_encrypted=True); header_only = the
    sizes alone (reads the first 4 KB)"""
    with open(path, "rb") as f:
        d = f.read(4096) if header_only else f.read()
    i = d.index(b"\x1a")
    text = d[:i].decode("latin-1")
    m = re.search(r'relief is ([\d.]+)\s*(mm|")', text)
    if not m:
        raise ValueError(f"{path}: no real-size line")
    unit = 25.4 if m.group(2) == '"' else 1.0
    b = d[i + 1:]
    if b[:4] != b"\x04\x01\x00\x01":
        raise ValueError(f"{path}: unknown relief layout {b[:4].hex()}")
    w, h = struct.unpack_from(">HH", b, 4)
    k = 9
    vals = []
    for _ in range(5):
        s, k = _num(b, k); vals.append(float(s))
    k += 4
    pos = []
    for _ in range(3):
        s, k = _num(b, k); pos.append(float(s))
    k += 7
    if header_only:
        return dict(size_px=[w, h], width_mm=vals[0] * unit, height_mm=vals[1] * unit, z_max_mm=vals[2] * unit,
                    z_min_mm=vals[3] * unit, scale=vals[4], position_mm=[v * unit for v in pos], units="in" if unit != 1.0 else "mm")
    n = w * h
    mask = np.zeros(n, bool)
    p = 0
    while p < n:
        c = b[k]; k += 1
        r = c & 0x7F
        if c & 0x80:
            mask[p:p + r] = True
        p += r
    if p != n:
        raise ValueError(f"{path}: outline runs end at {p}, not {n}")
    tag = b[k:k + 64].decode("utf-16-be", "replace")
    k += 64
    inside = int(mask.sum())
    heights_len = 13 + 2 * inside
    pv = b[k + heights_len:k + heights_len + PREVIEW * PREVIEW * 3]
    preview = None
    if len(pv) == PREVIEW * PREVIEW * 3:
        preview = np.frombuffer(pv, np.uint8).reshape(PREVIEW, PREVIEW, 3)[::-1, :, ::-1].copy()
    return dict(size_px=[w, h], width_mm=vals[0] * unit, height_mm=vals[1] * unit, z_max_mm=vals[2] * unit, z_min_mm=vals[3] * unit,
                scale=vals[4], position_mm=[v * unit for v in pos], units="in" if unit != 1.0 else "mm",
                mask=mask.reshape(h, w), inside_px=inside, preview=preview, tag=tag, heights_encrypted=True,
                layout_ok=k + heights_len + PREVIEW * PREVIEW * 3 == len(b) - 4 and b[-4:] == b"\x65\x87\x21\x43")


def tif_name(rel):
    """Carveco export file for a library-relative .rlf path ("Rose\\Petal 1.rlf" -> "Rose__Petal 1.tif")"""
    return os.path.splitext(rel)[0].replace("/", os.sep).replace(os.sep, "__") + ".tif"


def heights_mm(tif_path, info):
    """Carveco's 16-bit TIFF export -> heights in mm (row 0 = top), using the relief's own min / max"""
    from PIL import Image
    with Image.open(tif_path) as im:
        g = np.array(im)
    if g.dtype != np.uint16:
        raise ValueError(f"{tif_path}: not a 16-bit export ({g.dtype})")
    lo, hi = info["z_min_mm"], info["z_max_mm"]
    return lo + g.astype(np.float64) / 65535.0 * (hi - lo), g


def outline_check(g, info):
    """how well the TIFF's outline matches the .rlf's own outline (same pixel count only when Carveco kept full size)"""
    lo, hi = info["z_min_mm"], info["z_max_mm"]
    zero = int(round(-lo / (hi - lo) * 65535)) if hi > lo else 0           # the value 0 mm becomes in the export
    full = list(g.shape[::-1]) == info["size_px"]
    out = dict(full_size=full, export_px=[int(g.shape[1]), int(g.shape[0])])
    if full:
        relief = np.abs(g.astype(np.int64) - zero) > 1                       # Carveco rounds 0 mm down: within one step = background
        diff = relief ^ info["mask"]
        out.update(outline_px=info["inside_px"], export_nonzero_px=int(relief.sum()), outline_mismatch_px=int(diff.sum()),
                   outside_outline_px=int((relief & ~info["mask"]).sum()),               # must be 0: relief where the .rlf has none
                   inside_at_zero_px=int((info["mask"] & ~relief).sum()))                # allowed: inside, crossing 0 mm (dips)
    return out


def stl_bytes(info, step_in):
    """the binary STL's size at this grid (top + walls + back, as write_stl makes it)"""
    nx = max(2, int(round(info["width_mm"] / 25.4 / step_in)) + 1)
    ny = max(2, int(round(info["height_mm"] / 25.4 / step_in)) + 1)
    return 84 + 50 * (2 * (nx - 1) * (ny - 1) + 6 * ((nx - 1) + (ny - 1)))


def stl_step_in(info, shape, max_mb=STL_MAX_MB):
    """the STL grid (integrator 10-20, like the Vectric clips): 0.01 in, never finer than the relief's own pixels, then coarser in
    0.005 in steps until the file is at most max_mb (Joe's Drive syncs every one; a 48 in frame at 0.01 in was 2.2 GB). The hm16
    PNG keeps every pixel - it is the master for carving"""
    longest_in = max(info["width_mm"], info["height_mm"]) / 25.4
    step = max(STL_STEP_IN, longest_in / max(shape))
    while stl_bytes(info, step) > max_mb * 2**20:
        step = round(step + 0.005, 4)
    return step


def convert(rel,src=SRC, tif_dir=TIF, out_root=OUT, force=False):
    """one library relief (path relative to src) -> <out>/<category>/<name>_hm16.png + .stl + _relief.json + _picture.png"""
    from PIL import Image
    path = os.path.join(src, rel)
    tif = os.path.join(tif_dir, tif_name(rel))
    cat = os.path.dirname(rel)
    name = os.path.splitext(os.path.basename(rel))[0]
    folder = os.path.join(out_root, *[_slug(p) for p in cat.split(os.sep) if p and p != "."])
    stem = os.path.join(folder, _slug(name))
    png, side, stl = stem + "_hm16.png", stem + "_relief.json", stem + ".stl"
    if not os.path.exists(tif):
        raise FileNotFoundError(f"no Carveco export yet: {tif}")
    if not force and os.path.exists(side) and os.path.exists(png) and os.path.getmtime(side) >= os.path.getmtime(tif):
        with open(side, encoding="utf-8") as f:
            return json.load(f)
    info = read_rlf(path)
    z, g = heights_mm(tif, info)
    os.makedirs(folder, exist_ok=True)
    depth = info["z_max_mm"] - info["z_min_mm"]
    hn = (z - info["z_min_mm"]) / depth if depth > 0 else np.zeros_like(z)
    Image.fromarray(np.round(hn * 65535).astype(np.uint16)).save(png)
    if info["preview"] is not None:
        Image.fromarray(info["preview"]).save(stem + "_picture.png")              # "picture": the library skips it as a relief
    write_stl(hn, info["width_mm"], info["height_mm"], depth, stl, step_in=stl_step_in(info, g.shape))
    meta = dict(name=name, category=cat, source="Carveco relief library (Joe's licence)", from_file=path, carveco_export=tif,
                width_mm=round(info["width_mm"], 4), height_mm=round(info["height_mm"], 4), depth_mm=round(depth, 4),
                z_min_mm=round(info["z_min_mm"], 4), z_max_mm=round(info["z_max_mm"], 4),
                size_px=[int(g.shape[1]), int(g.shape[0])], rlf_size_px=info["size_px"], units_in_file=info["units"],
                heightmap=png, heightmap_zero_mm=round(info["z_min_mm"], 4), stl=stl, stl_units="mm", engine="Carveco library",
                check=outline_check(g, info))
    with open(side, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    return meta


def catalog(src=SRC, tif_dir=TIF):
    """every .rlf Joe has: category, size, depth, and whether Carveco's export of it is here yet"""
    out = []
    for d, _dirs, files in os.walk(src):
        for f in sorted(files):
            if not f.lower().endswith(".rlf"):
                continue
            rel = os.path.relpath(os.path.join(d, f), src)
            e = dict(name=os.path.splitext(f)[0], category=os.path.dirname(rel), rel=rel, path=os.path.join(src, rel))
            try:
                i = read_rlf(e["path"], header_only=True)
                e.update(w_in=round(i["width_mm"] / 25.4, 3), h_in=round(i["height_mm"] / 25.4, 3),
                         depth_in=round((i["z_max_mm"] - i["z_min_mm"]) / 25.4, 4), size_px=i["size_px"])
            except Exception as x:
                e["error"] = f"{type(x).__name__}: {x}"
            e["state"] = "exported" if os.path.exists(os.path.join(tif_dir, tif_name(rel))) else "needs Carveco export"
            out.append(e)
    return out


def convert_all(src=SRC, tif_dir=TIF, out_root=OUT, force=False):
    done, failed = [], []
    for e in catalog(src, tif_dir):
        try:
            done.append(convert(e["rel"], src, tif_dir, out_root, force))
        except Exception as x:                                      # one bad file never stops the rest
            failed.append(dict(rel=e["rel"], error=f"{type(x).__name__}: {x}"))
    return dict(converted=len(done), failed=failed, folder=out_root, items=done)
