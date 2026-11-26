"""PROBE GRID -> a SURFACE, and "carve to the surface", our own code (plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026"; modelled on what
the VCarve Regular Grid Importer DOES - x y z probe points -> a surface - and on bCNC AutoLevel's idea: interpolate the grid, split
every move short, add the surface height. No code taken.)

Reads (detected from the text):
  xyz        one point per line: "x y z" or "x,y,z" (a header line or comments are skipped; the VCarve importer's leading "1" too)
  words      Masso / LinuxCNC probe logs: "X1.000 Y2.000 Z-0.012" (any order, other words ignored)
  bcnc       bCNC .probe: three header lines (xmin xmax xn / ymin ymax yn / zmin zmax feed) then the points
The z values are heights relative to the job's Z0 (probe after zeroing Z on the board), inches unless mm=True.

surface(x, y)  bilinear on the regular grid (scattered points: linear, nearest at the hull) - never extrapolated past `reach` beyond the
               probed area (probe a bigger grid instead)
map_segs()     every cut is split into pieces no longer than `max_seg` and lifted / dropped by the surface under it: a V-carve on a
               cupped board stays the depth it was drawn"""
import math
import re

import numpy as np

REACH = 0.5           # how far past the probed area a cut may go (the edge row's height is used there)


def read(path, mm=False):
    with open(path, encoding="utf-8", errors="ignore") as f:
        lines = [ln.strip() for ln in f if ln.strip()]
    pts, fmt = [], None
    nums = [[float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", ln)] for ln in lines]
    if any(re.search(r"\b[Xx]\s*-?\d", ln) and re.search(r"\b[Zz]\s*-?\d", ln) for ln in lines[:20]):
        fmt = "words"
        for ln in lines:
            w = dict((k.upper(), float(v)) for k, v in re.findall(r"\b([XYZxyz])\s*(-?\d*\.?\d+)", ln))
            if {"X", "Y", "Z"} <= set(w):
                pts.append((w["X"], w["Y"], w["Z"]))
    elif len(nums) > 3 and all(len(n) == 3 for n in nums[:3]) and len(nums) - 3 == int(nums[0][2]) * int(nums[1][2]) \
            and abs(nums[0][2] - round(nums[0][2])) < 1e-9 and nums[0][0] < nums[0][1]:
        fmt = "bcnc"
        pts = [tuple(n[:3]) for n in nums[3:]]
    else:
        fmt = "xyz"
        for n, ln in zip(nums, lines):
            if ln.startswith(("#", ";", "(")) or len(n) < 3:
                continue
            pts.append(tuple(n[:3]))
    if len(pts) < 4:
        raise ValueError(f"{path}: {len(pts)} probe points found - need a grid of at least 2 x 2")
    P = np.asarray(pts, float)
    if mm:
        P = P / 25.4
    return P, fmt


class Surface:
    def __init__(self, P, ref="as_probed"):
        P = np.asarray(P, float)
        if ref == "min":
            P = P - [0, 0, P[:, 2].min()]
        elif ref == "max":
            P = P - [0, 0, P[:, 2].max()]
        elif ref == "first":
            P = P - [0, 0, P[0, 2]]
        elif ref != "as_probed":
            raise ValueError("ref: as_probed, min, max or first")
        self.P = P
        xs = np.unique(np.round(P[:, 0], 4))
        ys = np.unique(np.round(P[:, 1], 4))
        self.bounds = (float(P[:, 0].min()), float(P[:, 1].min()), float(P[:, 0].max()), float(P[:, 1].max()))
        self.regular = len(xs) * len(ys) == len(P) and len(xs) >= 2 and len(ys) >= 2
        if self.regular:
            Z = np.full((len(ys), len(xs)), np.nan)
            ix = np.searchsorted(xs, np.round(P[:, 0], 4))
            iy = np.searchsorted(ys, np.round(P[:, 1], 4))
            Z[iy, ix] = P[:, 2]
            if np.isnan(Z).any():
                self.regular = False
            else:
                from scipy.interpolate import RegularGridInterpolator
                self.xs, self.ys, self.Z = xs, ys, Z
                self._f = RegularGridInterpolator((ys, xs), Z, method="linear")
        if not self.regular:
            from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
            self._lin = LinearNDInterpolator(P[:, :2], P[:, 2])
            self._near = NearestNDInterpolator(P[:, :2], P[:, 2])

    def __call__(self, x, y, reach=REACH):
        x, y = np.asarray(x, float), np.asarray(y, float)
        x0, y0, x1, y1 = self.bounds
        out = (x < x0 - reach) | (x > x1 + reach) | (y < y0 - reach) | (y > y1 + reach)
        if np.any(out):
            k = int(np.argmax(out.ravel()))
            raise ValueError(f"a cut at X {x.ravel()[k]:.3f} Y {y.ravel()[k]:.3f} is more than {reach} in outside the probed area "
                             f"X {x0:.3f}..{x1:.3f} Y {y0:.3f}..{y1:.3f} - probe a bigger grid")
        xc, yc = np.clip(x, x0, x1), np.clip(y, y0, y1)
        if self.regular:
            return self._f(np.c_[yc.ravel(), xc.ravel()]).reshape(xc.shape)
        z = self._lin(xc, yc)
        return np.where(np.isfinite(z), z, self._near(xc, yc))

    def summary(self):
        z = self.P[:, 2]
        return dict(points=len(self.P), regular=self.regular, bounds=[round(v, 4) for v in self.bounds],
                    grid=[len(self.xs), len(self.ys)] if self.regular else None, z_min=round(float(z.min()), 4), z_max=round(float(z.max()), 4),
                    range=round(float(np.ptp(z)), 4),
                    flatten=f"to surface it flat, pocket {float(z.max() - z.min()) + 0.01:.4f} below the highest point (lowest + 0.01)")

    def heightmap(self, res=0.05):
        """the surface as a relief heightmap (inches, row 0 = the front) over the probed area"""
        x0, y0, x1, y1 = self.bounds
        X, Y = np.meshgrid(np.arange(x0, x1 + res / 2, res), np.arange(y0, y1 + res / 2, res))
        return self(X, Y), (x0, y0, res)


def split(P, max_seg):
    """a polyline (n x 3) with no piece longer than max_seg in XY"""
    P = np.asarray(P, float)
    if len(P) < 2:
        return P
    out = [P[:1]]
    for a, b in zip(P[:-1], P[1:]):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(math.ceil(L / max_seg)))
        t = np.linspace(0, 1, n + 1)[1:, None]
        out.append(a + (b - a) * t)
    return np.vstack(out)


def map_segs(segs, surf, max_seg=0.25):
    """the segments carried onto the surface: (mapped segments, the split originals, the surface's highest point under them)"""
    out, orig = [], []
    hi = 0.0
    for sg in segs:
        P = split(sg["pts"], max_seg)
        s = surf(P[:, 0], P[:, 1])
        hi = max(hi, float(np.max(s)))
        Q = P.copy()
        Q[:, 2] = P[:, 2] + s
        Q = np.round(Q, 4)          # on the 4-decimal grid the writer uses: every change is a whole word (no sub-word Z drift)
        m = {k: v for k, v in sg.items() if k not in ("pts", "zair", "link")}   # air / hop heights were for the flat board
        out.append(dict(m, pts=Q))
        orig.append(P)
    return out, orig, hi


def check_mapping(nc_path, orig, surf, tol=2e-4):
    """the written program against the checked one + the surface, point for point: every G1 end point of the file must be a split
    original point lifted by the surface (to the 4-decimal words), and every split point must be in the file"""
    from scipy.spatial import cKDTree
    from . import sim
    _, mv = sim.read_nc(nc_path)
    F = np.array([(x, y, z) for k, x, y, z, ln in mv if k == 1 and None not in (x, y, z)], float)
    Q = np.vstack(orig)
    M = Q.copy()
    M[:, 2] = Q[:, 2] + surf(Q[:, 0], Q[:, 1])
    if not len(F):
        return dict(pass_=False, worst_in=None, missing=len(M), fails=["no cutting moves in the mapped program"])
    d1, _ = cKDTree(M).query(F)
    d2, _ = cKDTree(F).query(M)
    worst = float(max(d1.max(), d2.max()))
    fails = [] if worst <= tol else [f"the mapped program is {worst:.4f} off the checked program + the surface (tol {tol})"]
    return dict(pass_=not fails, worst_in=round(worst, 5), points=len(F), fails=fails)


def load(cozy, doc, info):
    """the job's stored surface (vector_surface saved its points, reference already applied)"""
    P = np.load(cozy.store.p(doc, *info["file"].split("/")))
    return Surface(P, "as_probed")
