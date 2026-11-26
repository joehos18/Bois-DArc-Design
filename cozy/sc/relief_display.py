"""The RELIEF BODY in the Bois D'Arc Design window (plan 3h): a carving shown on the part, at real size, as a light mesh.

The engine writes a decimated display mesh of a relief slot in the DESIGN's own coordinates, in millimetres (SolidCraft's units),
so the window inserts it with its own file.insert_mesh and it lands in the carving seat with no move. CAM never reads this mesh:
it always samples the full heightmap (cozy.cam.from_model.heightfield). Same rule as the FreeCAD workbench's CozyRelief.

Surface: the seat's front face is the part's front (local y = 0); the relief rises toward the front by `depth`:
local y = depth * (1 - c), c in 0..1 (1 = the highest point), the same as the CAM composite (z = -depth + depth * c)."""
import os
import struct

import numpy as np

MM = 25.4


def _stl(path, V, F, name):
    """binary STL (mm)"""
    with open(path, "wb") as f:
        f.write(name.encode("ascii", "replace")[:80].ljust(80, b" "))
        f.write(struct.pack("<I", len(F)))
        P = V[F]                                                        # (n, 3, 3)
        N = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        L = np.linalg.norm(N, axis=1, keepdims=True)
        N = np.divide(N, L, out=np.zeros_like(N), where=L > 0)
        rec = np.zeros(len(F), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
        rec["n"], rec["v"] = N, P
        f.write(rec.tobytes())


def display_mesh(des, slot, relief_map, out_path, cell_in=0.05, max_tris=400_000):
    """write the slot's display mesh (STL, mm, design coordinates) -> dict(path, triangles, bbox_mm, cell_in, part)"""
    from ..model import relief as rlm
    hit = None
    for occ in des.occurrences():
        d = des.defs[occ.comp]
        rl = d.get("data", {}).get("relief") if d["kind"] == "part" else None
        if rl and rl["key"] == slot:
            hit = (occ, rl)
            break
    if hit is None:
        raise KeyError(f"no part carries relief slot {slot!r}")
    occ, rl = hit
    cw, ch = rl["size"]
    depth = rl["depth"]
    cell = max(cell_in, float(np.sqrt(cw * ch * 2 / max_tris)))           # decimate: at most max_tris triangles
    nx, ny = max(2, int(round(cw / cell)) + 1), max(2, int(round(ch / cell)) + 1)
    c = rlm.resample(rlm.load_map(relief_map), nx, ny)                     # bottom-up rows, 0..1
    cx0, cz0 = rl["center"][0] - cw / 2, rl["center"][1] - ch / 2
    u = cx0 + np.linspace(0, cw, nx)
    w = cz0 + np.linspace(0, ch, ny)
    U, W = np.meshgrid(u, w)
    Y = depth * (1.0 - c) + rl.get("face_y", 0.0)
    local = np.stack([U.ravel(), Y.ravel(), W.ravel(), np.ones(U.size)], axis=1)
    world = (local @ occ.matrix().T)[:, :3] * MM
    i = np.arange(nx * ny).reshape(ny, nx)
    a, b, cc, dd = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel(), i[1:, :-1].ravel()
    F = np.concatenate([np.stack([a, b, cc], 1), np.stack([a, cc, dd], 1)])
    if np.linalg.det(occ.matrix()[:3, :3]) < 0:                            # a mirrored use: keep the faces pointing out
        F = F[:, ::-1]
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    _stl(out_path, world, F, f"Cozy relief {slot}")
    return dict(path=out_path, triangles=int(len(F)), cell_in=round(cell, 4), part=occ.path,
                bbox_mm=[[round(float(v), 4) for v in world.min(0)], [round(float(v), 4) for v in world.max(0)]])
