"""Bois D'Arc Design SCULPT workspace (M5, 10-19): the engine commands behind the window's sculpt screens (cozy/relief/sculpt.py does the work).
The brushes themselves run in the window, live; these give it reliefs to sculpt and keep what it saves:

  sculpt_open    a working copy of a relief to sculpt: a design's relief slot, a file (npy / png / tif / exr / stl / Carveco rlf) or a new
                 flat blank -> {npy, res_in, nx, ny, w_in, h_in, depth_in, notes}
  sculpt_shape   dome / round / angle / flat / plane over closed vectors ON the relief's grid -> {npy} (the window merges it high / low /
                 add / subtract, as one undo step)
  sculpt_save    the sculpted relief into a design's relief slot as its next version (16-bit map + the exact .npy the relief CAM reads)
  sculpt_export  STL / PNG (16-bit) / EXR / NPY

Reads change nothing in the store. sculpt_save locks the document for the caller (a new document becomes a relief job: a vector job
whose blank is the relief with 1/2 in all round, ready for Manufacture > Setup to set the real blank) and is logged like every write."""
import json
import math
import os

import numpy as np

from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("Sculpt", None)            # the window's SCULPT workspace; no FreeCAD workbench panel


def _attach(fn):
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _answer(z, res, path, source, notes=(), **extra):
    from .relief import sculpt as S
    m = S.write(z, res, path, source=source)
    return dict(npy=m["npy"], res_in=m["res_in"], nx=m["nx"], ny=m["ny"], w_in=m["w_in"], h_in=m["h_in"], depth_in=m["depth_in"],
                source=source, notes=list(notes), **extra)


@_attach
@read
def sculpt_open(self, doc=None, slot=None, path=None, w=None, h=None, res=0.01, base=0.0, width_in=None, depth_in=None, units=None):
    """a working copy of a relief to sculpt: doc + slot (a design's relief slot), or path (.npy .npz .png .tif .jpg .bmp .exr .stl or
    Carveco .rlf - pictures need width_in + depth_in; STL units mm | in, else guessed), or w + h (a new flat relief, res cells, base
    height) -> {npy, res_in, nx, ny, w_in, h_in, depth_in, notes}. The working copy lives in LOCALAPPDATA\\CozyCAD\\sculpt."""
    from .units import parse
    from .relief import sculpt as S
    if doc and slot:
        z, r, meta = S.open_slot(self.store, doc, slot)
        return _answer(z, r, S.work_path(f"{doc}_{slot}"), f"{doc} / {slot} ({meta.get('asset')})",
                       [] if meta.get("exact") else ["opened from the 16-bit map (no exact sculpt file yet)"], doc=doc, slot=slot)
    if path:
        mesh = os.path.splitext(path)[1].lower() in (".stl", ".rlf")       # only a mesh is sampled at a chosen cell; files keep theirs
        z, r, notes = S.load(path, None if width_in is None else parse(width_in), None if depth_in is None else parse(depth_in),
                             parse(res) if mesh and res is not None else None, units)
        return _answer(z, r, S.work_path(os.path.splitext(os.path.basename(path))[0]), path, notes)
    if w is None or h is None:
        raise ValueError("give doc + slot, a path, or w + h for a new relief")
    z, r = S.blank(parse(w), parse(h), parse(res), parse(base))
    return _answer(z, r, S.work_path("new relief"), "new", [])


@_attach
@read
def sculpt_shape(self, vectors, profile="dome", height=0.25, angle=45.0, base=0.0, x0=0.0, y0=0.0, res=0.01, nx=None, ny=None):
    """the shape editor over closed vectors ([{closed, pts: [[x, y] ..]}] in inches, the relief's frame: its front-left corner 0, 0) on
    the relief's own grid (res, nx, ny): profile dome | round | angle | flat | plane, height (in), angle (deg, angle only), base (in)
    -> {npy, max_in, cells}"""
    from .units import parse
    from .relief import sculpt as S
    if nx is None or ny is None:
        raise ValueError("give the relief's grid: res, nx, ny")
    x0, y0, res = parse(x0), parse(y0), parse(res)
    z = S.shape(vectors, profile, parse(height), float(angle), parse(base), x0, y0, res, int(nx), int(ny),
                outside=np.nan)
    inside = np.isfinite(z)
    path = S.work_path(f"shape_{profile}")
    np.save(path, z)                                                   # NaN outside the vectors (S.write keeps finite reliefs only)
    with open(os.path.splitext(path)[0] + ".json", "w") as f:
        json.dump(dict(res_in=float(res), nx=int(nx), ny=int(ny), source=f"{profile} over {len(vectors)} vectors", outside="NaN"), f)
    return dict(npy=path, max_in=round(float(np.nanmax(z)), 6), cells=int(inside.sum()), nx=int(nx), ny=int(ny))


def sculpt_save(self, doc, slot, npy, note=""):
    """the sculpted relief (npy, the window's working file) into doc's relief slot as its NEXT version: <slot>_vN.png (16-bit) + the
    exact <slot>_vN.npy the relief CAM reads (Manufacture > Relief: file = the answer's npy_rel). A slot no part type owns keeps its own
    size. A new doc becomes a relief job (blank = the relief + 1/2 in all round; set the real one in Manufacture > Setup)."""
    from .relief import assets as ra
    from .relief import sculpt as S
    from .vector import job as J
    ra.check_slot(slot)
    z, meta = S.read(npy)
    res = float(meta.get("res_in") or 0)
    if res <= 0:
        raise ValueError(f"{npy}: no cell size (.json res_in) - open reliefs through sculpt_open")
    exists = self.store.exists(doc)
    before = self._hashes(doc) if exists else None
    self.store.lock(doc, self.caller, "Sculpt save")               # a new doc, or one nobody else holds (someone else's: refused, says who)
    made = None
    if not exists:
        w, h = (z.shape[1] - 1) * res + 1.0, (z.shape[0] - 1) * res + 1.0
        t = max(0.75, math.ceil((float(z.max()) + 0.25) * 4) / 4)
        rec = J.new_recipe(doc, w, h, t, "pine", 2.0, 2.0)
        rec["relief_job"] = True
        self.store.save_recipe(doc, rec)
        made = f"a new relief job {doc}: blank {w:g} x {h:g} x {t:g} in pine - set the real blank in Manufacture > Setup"
    rec, info = S.to_slot(self.store, doc, slot, z, res, self.caller, note)
    v, hh, _ = self.store.save_recipe(doc, rec)
    self.store.log(doc, self.caller, "sculpt_save", dict(slot=slot, npy=npy, note=note), before, self._hashes(doc))
    return dict(info, doc=doc, version=v, made=made)


sculpt_save.cozy_kind = "write"
COMMANDS["sculpt_save"] = sculpt_save
_attach(sculpt_save)


@_attach
@read
def sculpt_export(self, npy, path, fmt=None, units="mm", base_in=0.125):
    """a relief (npy) written as STL (a closed solid, units mm | in, base_in under the floor), PNG (16-bit heightmap), EXR (float inches)
    or NPY; fmt from the path's extension when not given. Never to a removable drive."""
    from .relief import sculpt as S
    z, meta = S.read(npy)
    res = float(meta.get("res_in") or 0)
    if res <= 0:
        raise ValueError(f"{npy}: no cell size (.json res_in)")
    from .units import parse
    return S.export(z, res, path, fmt, units, parse(base_in))
