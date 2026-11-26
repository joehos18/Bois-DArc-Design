"""STL / 3MF out for the K1 Max (M3): a relief heightmap at its real size, or a vector / nested job's carved blank (CozyCheck's simulated
wood after the last green program). Files only - written next to the source, or into the document's exports folder."""
import os

import numpy as np

from . import mesh_out


def _hm_from_file(path, w, depth):
    if path.lower().endswith(".npz"):
        d = np.load(path)
        return d["z"].astype(float), float(d["res"])
    if path.lower().endswith(".npy"):
        z = np.load(path).astype(float)
        if w is None or depth is None:
            raise ValueError("a .npy heightmap needs w (inches) and depth (inches)")
        z = (z - z.min()) / max(1e-12, z.max() - z.min()) * float(depth)
        return z, float(w) / (z.shape[1] - 1)
    if w is None or depth is None:
        raise ValueError("a picture heightmap needs w (inches) and depth (inches)")
    from . import raster
    h = raster.picture_to_heightmap(path, float(w), float(depth))
    return np.asarray(h["z"], float), float(h["res_in"])


def export(cozy, doc=None, heightmap=None, w=None, depth=None, fmt="stl", out=None, base_in=0.125):
    if fmt not in ("stl", "3mf"):
        raise ValueError("fmt: stl or 3mf")
    if heightmap:
        z, res = _hm_from_file(heightmap, w, depth)
        z = z - z.min()
        src = heightmap
        out = out or os.path.splitext(heightmap)[0] + f".{fmt}"
    elif doc:
        from ..vector import workspace as W
        st = W.load_state(cozy, doc)
        recs = [r for r in st.values() if r.get("pass") and r.get("folder")]
        if not recs:
            raise ValueError(f"{doc}: no green program yet - generate first")
        last = max(recs, key=lambda r: r["time"])
        import glob
        npz = glob.glob(os.path.join(last["folder"], "cozycheck_run", "**", "*_wood.npz"), recursive=True)
        if not npz:
            raise FileNotFoundError("no simulated wood (CozyCheck *_wood.npz) in the last run")
        z, res = _hm_from_file(npz[0], None, None)
        z = z - z.min()
        src = npz[0]
        out = out or cozy.store.p(doc, "exports", f"{doc} carved blank.{fmt}")
    else:
        raise ValueError("give a heightmap file or a doc")
    if z.size > 4_000_000:                                       # a 3D printer does not need 0.005 in cells: thin to <= 4 M cells
        k = int(np.ceil(np.sqrt(z.size / 4_000_000)))
        z, res = z[::k, ::k], res * k
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    v, f = mesh_out.heightmap_to_mesh(z, res, base_in)
    r = mesh_out.write_stl(out, v, f) if fmt == "stl" else mesh_out.write_3mf(out, v, f, unit="inch", name=os.path.basename(out))
    r.update(source=src, cells=int(z.size), res_in=res, size_in=[round(z.shape[1] * res, 3), round(z.shape[0] * res, 3), round(float(z.max()) + base_in, 3)])
    return r
