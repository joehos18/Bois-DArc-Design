"""OpenCAMLib (LGPL, aewallin/opencamlib; pip "opencamlib", installed 10-19 under Joe's go, logged in SPEND.md) - the SECOND CAM kernel.
Where it beats our own grid drop-cutter: it drops the bit onto the TRIANGLES of a mesh (exact - no heightmap sampling), so

  drop_mesh     tip heights of a real bit (flat / ball / V / tapered ball as OCL cutters) over any XY points, onto an STL or a mesh
  heightmap     an STL -> a relief heightmap by dropping a needle-fine ball (the true top surface at every grid point) - the STL ->
                relief route for 3D CAM (our own rasteriser stays as the fallback when OCL is missing)
  cross_check   OCL vs our relief_cam.drop on the same relief: an independent second opinion on a toolpath's reach

Our own path stays the default everywhere; OCL is used when it is installed, and every result says which kernel made it."""
import math

import numpy as np

try:
    import opencamlib as _ocl
    OCL = _ocl.ocl if hasattr(_ocl, "ocl") else _ocl
except Exception:                                              # not installed on this machine: our own kernel only
    _ocl = OCL = None


def status():
    if OCL is None:
        return dict(installed=False, note="pip install opencamlib (free, LGPL) - Bois D'Arc Design falls back to its own drop-cutter")
    return dict(installed=True, version=str(_ocl.version()) if hasattr(_ocl, "version") else "?", threads=int(_ocl.max_threads()) if hasattr(_ocl, "max_threads") else None,
                used_by=["ocl.heightmap (STL -> relief)", "ocl.drop_mesh (exact drop onto triangles)", "ocl.cross_check (second opinion on relief reach)"])


def cutter(tool):
    """our bit number -> an OCL cutter (inches; OCL wants diameter + length)"""
    from ..vector import bits as B
    b = B.bit(tool)
    L = float(b.get("reach") or b["flute"]) + 1.0
    if b["shape"] in ("flat", "dovetail"):
        return OCL.CylCutter(b["dia"], L)
    if b["shape"] == "ball":
        return OCL.BallCutter(b["dia"], L)
    if b["shape"] == "v":
        return OCL.ConeCutter(b["dia"], math.radians(b["angle"] / 2.0), L)
    if b["shape"] == "tapered_ball":
        R, a = b["ball_r"], math.radians(b["taper"])
        return OCL.BallConeCutter(2 * R, 2 * 0.2, a, L) if hasattr(OCL, "BallConeCutter") else OCL.BallCutter(2 * R, L)
    raise ValueError(b["shape"])


_KEEP = []          # the OCL binding keeps POINTERS to the Python Point / Triangle / cutter / surface objects: they must outlive run()
                    # (letting them be collected gave garbage drops and access violations - found 10-19)


def _surf(tris):
    s = OCL.STLSurf()
    keep = [s]
    for a, b, c in tris:
        P = [OCL.Point(*map(float, a)), OCL.Point(*map(float, b)), OCL.Point(*map(float, c))]
        t = OCL.Triangle(*P)
        keep += P + [t]
        s.addTriangle(t)
    _KEEP.append(keep)
    return s


def _done():
    _KEEP.clear()


def tris_of_heightmap(Z, x0, y0, res, step=1):
    """a heightmap as triangles (two per cell)"""
    Zs = Z[::step, ::step]
    ny, nx = Zs.shape
    xs = x0 + np.arange(nx) * res * step
    ys = y0 + np.arange(ny) * res * step
    X, Y = np.meshgrid(xs, ys)
    P = np.dstack([X, Y, Zs])
    a, b, c, d = P[:-1, :-1].reshape(-1, 3), P[:-1, 1:].reshape(-1, 3), P[1:, 1:].reshape(-1, 3), P[1:, :-1].reshape(-1, 3)
    return np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])


def drop_mesh(tris, tool, xs, ys, zmin=-10.0):
    """tip height of bit `tool` dropped onto the triangles at every (x, y) of the grid xs x ys -> (ny, nx)"""
    if OCL is None:
        raise RuntimeError("OpenCAMLib is not installed here")
    s = _surf(tris)
    bdc = OCL.BatchDropCutter()
    bdc.setSTL(s)
    cu = cutter(tool)
    bdc.setCutter(cu)
    pts = [OCL.CLPoint(float(x), float(y), float(zmin)) for y in ys for x in xs]
    for p in pts:
        bdc.appendPoint(p)
    bdc.run()
    z = np.array([p.z for p in bdc.getCLPoints()], float).reshape(len(ys), len(xs))
    _done()
    return z


def heightmap(stl_path, res=0.01, width=None, needle=0.002):
    """an STL (any units scaled so its X span = width, if given) -> (Z, x0, y0, res, kernel): the top surface at every grid point.
    OCL drops a needle-fine ball onto the triangles; without OCL, trimesh rays (our fallback)"""
    import trimesh
    m = trimesh.load(stl_path, force="mesh")
    if width:
        m.apply_scale(float(width) / float(np.ptp(m.bounds[:, 0])))
    m.apply_translation([-m.bounds[0, 0], -m.bounds[0, 1], -m.bounds[1, 2]])        # front-left at 0, top at Z 0
    (x0, y0, _), (x1, y1, _) = m.bounds
    if res < 0.002 or (x1 - x0) * (y1 - y0) / res ** 2 > 2e7:
        raise ValueError(f"res {res}: at least 0.002 in and at most 20 million grid points")
    xs = np.arange(x0, x1 + res / 2, res)
    ys = np.arange(y0, y1 + res / 2, res)
    if OCL is not None:
        s = _surf(m.triangles)
        bdc = OCL.BatchDropCutter()
        bdc.setSTL(s)
        cu = OCL.BallCutter(float(needle), 10.0)
        bdc.setCutter(cu)
        pts = [OCL.CLPoint(float(x), float(y), -100.0) for y in ys for x in xs]
        for p in pts:
            bdc.appendPoint(p)
        bdc.run()
        z = np.array([p.z for p in bdc.getCLPoints()], float).reshape(len(ys), len(xs))
        _done()
        Z = np.where(z > -99, z, np.nan)
        kernel = "opencamlib"
    else:
        X, Y = np.meshgrid(xs, ys)
        o = np.c_[X.ravel(), Y.ravel(), np.full(X.size, 10.0)]
        loc, idx, _ = m.ray.intersects_location(o, np.tile([0, 0, -1.0], (len(o), 1)), multiple_hits=False)
        Z = np.full(X.size, np.nan)
        Z[idx] = loc[:, 2]
        Z = Z.reshape(X.shape)
        kernel = "trimesh rays (our fallback)"
    floor = np.nanmin(Z)
    Z = np.where(np.isfinite(Z), Z, floor)
    return Z - Z.max(), float(x0), float(y0), float(res), kernel


def cross_check(Z, res, tool, step=2, sample=4000, seed=1):
    """our relief_cam.drop vs OCL on the same relief: how far apart the two kernels put the tip (in) - at `sample` random grid points"""
    from ..vector import relief_cam as RC
    ours = RC.drop(Z, res, tool)
    tris = tris_of_heightmap(Z, 0.0, 0.0, res, 1)
    rng = np.random.default_rng(seed)
    ny, nx = Z.shape
    pad = int(math.ceil(0.2 / res)) + 1
    jj = rng.integers(pad, nx - pad, sample)
    ii = rng.integers(pad, ny - pad, sample)
    s = _surf(tris)
    bdc = OCL.BatchDropCutter()
    bdc.setSTL(s)
    cu = cutter(tool)
    bdc.setCutter(cu)
    pts = [OCL.CLPoint(float(j * res), float(i * res), -10.0) for i, j in zip(ii, jj)]
    for p in pts:
        bdc.appendPoint(p)
    bdc.run()
    zo = np.array([p.z for p in bdc.getCLPoints()], float)
    _done()
    d = ours[ii, jj] - zo
    return dict(points=int(sample), mean_in=round(float(np.mean(d)), 5), max_above_in=round(float(d.max()), 5), max_below_in=round(float(-d.min()), 5),
                note="positive = our tip sits HIGHER than OCL's (ours conservative: it leaves wood, never digs)")
