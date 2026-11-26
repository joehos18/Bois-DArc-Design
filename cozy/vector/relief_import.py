"""A picked relief file -> the heightmap .npy + .json the relief CAM reads (CAM2).

The Relief dialog lets Joe pick a picture (.png/.tif/.jpg/.bmp/.exr) or an .stl straight off disk, but the
relief op needs a Cozy heightmap (.npy) with its .json sidecar (Rowan 10-28: no sidecar, no size, refuse).
Before this card the op copied the PICKED file's raw bytes into relief_<sha>.npy, so the job failed later at
build time with "no .json beside relief_*.npy: size unknown, cannot import". This turns a picked picture/STL
into that .npy + .json pair, and refuses BY NAME when the size the file needs is missing."""
import os

IMAGE_EXT = (".png", ".tif", ".tiff", ".jpg", ".jpeg", ".bmp", ".exr")
STL_EXT = (".stl",)
NPY_EXT = (".npy", ".npz")


def needs_import(path):
    """True when `path` is a picture or an .stl (not a Cozy .npy/.npz heightmap)"""
    return os.path.splitext(str(path))[1].lower() in (IMAGE_EXT + STL_EXT)


def convert(src, out, width_in=None, depth_in=None, res_in=None):
    """src (a picture or an .stl) -> a heightmap at `out` (a .npy path, + its .json sidecar). Returns (npy, json)."""
    from ..relief import shapes as SH
    e = os.path.splitext(src)[1].lower()
    name = os.path.basename(src)
    if e in IMAGE_EXT:
        if not width_in:
            raise ValueError(f"{name}: a picture needs its width (width_in) to import - give the relief's width")
        if not depth_in:
            raise ValueError(f"{name}: a picture needs its depth (depth_in) to import - give the relief's depth")
        SH.from_picture(src, float(width_in), float(depth_in), out=out)
        return out, os.path.splitext(out)[0] + ".json"
    if e in STL_EXT:
        if not width_in:
            raise ValueError(f"{name}: an STL needs its width (width_in) to import - give the relief's width")
        import numpy as np
        from ..cam import ocl
        Z, x0, y0, rr, kernel = ocl.heightmap(src, float(res_in or 0.01), float(width_in))
        SH._save(np.asarray(Z) - float(np.asarray(Z).min()), rr, out,
                 dict(tool="relief_from_stl", origin_in=[0.0, 0.0], params=dict(stl=src, kernel=kernel)))
        return out, os.path.splitext(out)[0] + ".json"
    raise ValueError(f"{name}: a relief is a .npy, .npz, a picture (.png/.tif/.jpg/.bmp/.exr) or an .stl")
