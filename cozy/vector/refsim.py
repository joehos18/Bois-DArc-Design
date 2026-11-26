"""Shim (10-18): M3's reference simulator was merged into the ONE Fusion-comparison simulator, cozy/cam/accuracy.py.
These names stay so older scripts keep working; new code imports cozy.cam.accuracy."""
import numpy as np

from ..cam import accuracy as A

compare = A.compare_surfaces
section_minutes = A.section_minutes


def cut(paths, rect, res=0.01, top=0.0, bottom=-0.75, tool_map=None):
    """the wood after every program in `paths` (in order) over exactly `rect`: S (ny, nx), xs, ys"""
    if tool_map:
        raise NotImplementedError("tool_map: pass tools= to cozy.cam.accuracy.simulate")
    X, Y, S, _ = A.simulate(list(paths), dict(rect=list(rect), top=top, bottom=bottom), res, pad=0.0)
    return np.maximum(S, bottom - 0.05), X[0], Y[:, 0]
