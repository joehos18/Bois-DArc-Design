"""CURVED V-INLAY (Joe 10-20: "the add in that allows inlays on a curve") - Bois D'Arc Design's own code and names. Nothing of anyone's add-in
was downloaded, installed or read; the only thing taken is the public principle: the curved inlay is the flat V-inlay with the
stock played with - the curved surface is machined first and is the top the V-carve works down from, the plug's top is shaped to
the matching (inverted, mirrored) surface, the plug is glued in and the surface is cut again.

THE GEOMETRY (all heights in inches, Z0 = the blank top, the surface S <= 0 so CozyCheck's flat blank always holds the real wood)
  pocket   the V-tip at c goes no deeper than the cone that just touches the design outline ON the surface:
               W(c) = max over outline points q of  S(q) - |q - c| / tan(half angle)
           and no deeper than the flat floor S(c) - F. So the pocket's walls pass exactly through the design outline on the curve,
           whatever the slope (a plain vertical lift of a flat V-carve would move the outline by slope x depth).
  plug     cut on the plug blank whose top is first shaped to the CONJUGATE surface  P(xp, yp) = Smin - S(mirror(xp), yp)  (<= 0);
           its walls touch the mirrored outline on the "virtual" surface P - s (s = start depth), floor (F - glue gap) below that.
           Turned over and pressed in, P - s lands exactly on S: every wall of the plug lies on the pocket's wall, the plug's face
           sits s below the curve, its backing F - gap above it - and the backing is FLAT and parallel to the bed (the seat is a
           constant: z_board = Smin - s - z_plug), so a flat caul presses it home.
  flats    the flat bit's tip = the highest the "deepest allowed" surface D gets under its whole footprint (drop-cutter on D).

THE JOB (one vector job, three setups, one piece at a time, every program own-audited + CozyCheck)
  S-blank   the board:   Surface Rough, Surface Finish (the curve)  ->  per inlay: Pocket Flats, Pocket V
  S-plug    the plug blank: Plug Shape Rough, Plug Shape Finish (the conjugate)  ->  per inlay: Plug Flats, Plug V, Plug Cut-Out
  S-glueup  the board again after glue-up: Plug Back Flatten (down to Z0), Re-Surface Rough, Re-Surface Finish (flush to the curve)"""
import hashlib
import json
import math
import os

import numpy as np
from shapely import contains_xy
from shapely.geometry import mapping as _mapping, shape as _shape

from . import bits as B
from . import geom as G
from . import toolpaths as TP

MARGIN = 0.375          # the plug's flange beyond the design (its backing, cut out with it)
RIM = 1.0               # plug blank rim round the plugs (the screws live there)
GAP = 0.75              # between plugs on the plug blank
PAD = 0.3               # the plug blank's shaped top runs this far past the carving: the V-bit's 1/8 radius + the ball's 1/8 wall + 0.05
SPLIT = 0.05            # no path piece longer than this: a straight move across a curved surface sags (chord) - keep it < 0.0005
OUTLINE_STEP = 0.004    # outline sampling for the cone-touch depth
TOL = 0.003             # gouge tolerance of our own audit (the vector audit's)


# ================================================================================================ the surface
class Height:
    """a height grid Z (rows = y, cols = x), Z <= 0 = below the blank top, origin x0, y0 (blank coordinates unless shifted), cell res"""

    def __init__(self, Z, x0, y0, res):
        self.Z = np.asarray(Z, float)
        self.x0, self.y0, self.res = float(x0), float(y0), float(res)

    @property
    def bounds(self):
        ny, nx = self.Z.shape
        return self.x0, self.y0, self.x0 + (nx - 1) * self.res, self.y0 + (ny - 1) * self.res

    def __call__(self, x, y):
        from scipy import ndimage
        x, y = np.asarray(x, float), np.asarray(y, float)
        j = (x - self.x0) / self.res
        i = (y - self.y0) / self.res
        out = ndimage.map_coordinates(self.Z, [np.ravel(i), np.ravel(j)], order=1, mode="nearest")
        return out.reshape(np.shape(x)) if np.ndim(x) else float(out[0])

    def shifted(self, dx, dy):
        return Height(self.Z, self.x0 + dx, self.y0 + dy, self.res)

    def slope(self):
        gy, gx = np.gradient(self.Z, self.res)
        return float(np.hypot(gx, gy).max())

    def save(self, path, meta=None):
        np.save(path, self.Z.astype(np.float32))
        m = dict(res_in=self.res, absolute=True, x0=self.x0, y0=self.y0, note="Bois D'Arc Design curved inlay surface (Z0 = blank top)")
        m.update(meta or {})
        with open(os.path.splitext(path)[0] + ".json", "w") as f:
            json.dump(m, f, indent=1)

    @classmethod
    def load(cls, path):
        with open(os.path.splitext(path)[0] + ".json") as f:
            m = json.load(f)
        return cls(np.load(path).astype(float), m["x0"], m["y0"], m["res_in"])


def _grid(x0, y0, x1, y1, res):
    xs = np.arange(x0, x1 + res / 2, res)
    ys = np.arange(y0, y1 + res / 2, res)
    return np.meshgrid(xs, ys)


def dome(x, y, w, h, rise, shape="sphere", res=0.02):
    """a design surface on the blank, peak at Z0: sphere = a spherical cap over the circle in the w x h box (a Wood-Eight-Ball style
    dome), barrel = a cylinder running along X (the curve across Y), barrel_y = running along Y, saddle = a gentle hyperbolic
    paraboloid (rise up in X, down in Y). Returns (Height in blank coordinates, its region polygon)."""
    rise = float(rise)
    if rise <= 0:
        raise ValueError("rise must be > 0")
    x, y, w, h = float(x), float(y), float(w), float(h)
    cx, cy = x + w / 2, y + h / 2
    X, Y = _grid(x, y, x + w, y + h, res)
    if shape == "sphere":
        a = min(w, h) / 2.0
        R = (a * a + rise * rise) / (2 * rise)
        r2 = np.minimum((X - cx) ** 2 + (Y - cy) ** 2, a * a)
        Z = np.sqrt(R * R - r2) - R
        region = G.Point(cx, cy).buffer(a, quad_segs=64)
    elif shape in ("barrel", "barrel_y"):
        a = (h if shape == "barrel" else w) / 2.0
        R = (a * a + rise * rise) / (2 * rise)
        u = (Y - cy) if shape == "barrel" else (X - cx)
        Z = np.sqrt(R * R - np.minimum(u * u, a * a)) - R
        region = G.Polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
    elif shape == "saddle":
        u, v = (X - cx) / (w / 2), (Y - cy) / (h / 2)
        Z = rise * 0.5 * (u * u - v * v)
        Z = Z - Z.max()
        region = G.Polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
    else:
        raise ValueError("shape: sphere, barrel, barrel_y or saddle")
    return Height(Z, x, y, res), region


def from_relief(path, x=0.0, y=0.0, depth=None):
    """a relief / turned-panel heightmap (.npy, its .json res) as the design surface, placed at x, y on the blank"""
    from . import relief_cam as RC
    Z, x0, y0, res = RC.load(path, x, y, depth)
    hs = Height(Z, x0, y0, res)
    bx0, by0, bx1, by1 = hs.bounds
    return hs, G.Polygon([(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)])


def from_probe(P, res=0.05):
    """a probed board (x y z points, see probegrid): its highest point becomes Z0 (CozyCheck's flat blank then holds all of it).
    The surface is NOT machined - the board already has it."""
    from . import probegrid as PR
    s = PR.Surface(np.asarray(P, float), "max")
    Z, (x0, y0, r) = s.heightmap(res)
    hs = Height(Z, x0, y0, r)
    bx0, by0, bx1, by1 = hs.bounds
    return hs, G.Polygon([(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)])


def from_mesh(tris, res=0.02):
    """a part's curved face from the window (triangles, inches, blank coordinates, z from the blank top) -> the top-down height
    grid of it (the highest triangle over every cell) and its outline. A face standing above the blank top is refused."""
    T = np.asarray(tris, float).reshape(-1, 3, 3)
    if not len(T):
        raise ValueError("no triangles - pick a curved face of a body")
    if T[:, :, 2].max() > 0.002:
        raise ValueError(f"the face stands {T[:, :, 2].max():.3f} in above the blank top - the blank (Setup) must hold the whole part")
    x0, y0 = T[:, :, 0].min(), T[:, :, 1].min()
    x1, y1 = T[:, :, 0].max(), T[:, :, 1].max()
    nx, ny = int(math.ceil((x1 - x0) / res)) + 1, int(math.ceil((y1 - y0) / res)) + 1
    Z = np.full((ny, nx), -np.inf)
    xs, ys = x0 + np.arange(nx) * res, y0 + np.arange(ny) * res
    for t in T:
        (ax, ay, az), (bx, by, bz), (qx, qy, qz) = t
        det = (by - qy) * (ax - qx) + (qx - bx) * (ay - qy)
        if abs(det) < 1e-12:
            continue                                                  # a vertical (edge-on) triangle: no top area
        j0, j1 = max(int((min(ax, bx, qx) - x0) / res), 0), min(int(math.ceil((max(ax, bx, qx) - x0) / res)), nx - 1)
        i0, i1 = max(int((min(ay, by, qy) - y0) / res), 0), min(int(math.ceil((max(ay, by, qy) - y0) / res)), ny - 1)
        X, Y = np.meshgrid(xs[j0:j1 + 1], ys[i0:i1 + 1])
        l1 = ((by - qy) * (X - qx) + (qx - bx) * (Y - qy)) / det
        l2 = ((qy - ay) * (X - qx) + (ax - qx) * (Y - qy)) / det
        l3 = 1 - l1 - l2
        e = -1e-6
        inside = (l1 >= e) & (l2 >= e) & (l3 >= e)
        z = l1 * az + l2 * bz + l3 * qz
        blk = Z[i0:i1 + 1, j0:j1 + 1]
        np.maximum(blk, np.where(inside, z, -np.inf), out=blk)
    have = np.isfinite(Z)
    if have.sum() < 4:
        raise ValueError("the face covers less than 4 grid cells - pick a bigger face or a finer res")
    from scipy import ndimage
    idx = ndimage.distance_transform_edt(~have, return_distances=False, return_indices=True)
    Zf = Z[tuple(idx)]                                                # cells just off the face take the nearest face height
    from shapely.ops import unary_union
    outline = unary_union([G.Polygon(t[:, :2]).buffer(1e-4) for t in T if abs(G.Polygon(t[:, :2]).area) > 1e-9]).buffer(-1e-4)
    outline = outline.simplify(res / 4)
    return Height(Zf, x0, y0, res), outline


# ================================================================================================ the cone-touch depth
class OutlineCone:
    """W(c) = max over outline samples q of  H(q) - |q - c| / tan  (the deepest V-tip whose cone stays on / above H at the outline)"""

    def __init__(self, outline_geom, H, tan, slope, step=OUTLINE_STEP):
        from scipy.spatial import cKDTree
        pts = []
        for poly in G.polys(outline_geom):
            for rg in G.rings_of(poly):
                rg = np.vstack([rg, rg[:1]])
                for a, b in zip(rg[:-1], rg[1:]):
                    n = max(1, int(math.ceil(math.hypot(*(b - a)) / step)))
                    t = np.linspace(0, 1, n, endpoint=False)[:, None]
                    pts.append(a + (b - a) * t)
        self.q = np.vstack(pts)
        self.h = np.asarray(H(self.q[:, 0], self.q[:, 1]), float)
        self.tree = cKDTree(self.q)
        self.tan = float(tan)
        self.m = min(float(slope), 0.95 / self.tan)                  # (the helper refuses slopes past the cone's own)

    def __call__(self, X, Y, floor, K=96):
        """max(W, floor) at the points (floor = the flat floor height there)"""
        C = np.c_[np.ravel(X), np.ravel(Y)]
        fl = np.asarray(floor, float).ravel().copy()
        out = fl.copy()
        k = min(K, len(self.q))
        inv = 1.0 / self.tan
        for a in range(0, len(C), 40000):
            c = C[a:a + 40000]
            d, ix = self.tree.query(c, k=k)
            d, ix = d.reshape(len(c), k), ix.reshape(len(c), k)
            w = (self.h[ix] - d * inv).max(1)
            best = np.maximum(w, fl[a:a + len(c)])
            # nothing farther than the k-th sample can beat `best`: its height is at most h(nearest) + m (|q - c| + d_nearest)
            bound = self.h[ix[:, 0]] + self.m * d[:, 0] - d[:, -1] * (inv - self.m)
            redo = np.nonzero(bound > best + 1e-9)[0]
            for i in redo:                                             # rare: a steep or far point - the exact ball query
                R = (self.h.max() - best[i]) * self.tan + 1e-6
                js = self.tree.query_ball_point(c[i], R)
                if js:
                    js = np.asarray(js)
                    best[i] = max(best[i], float((self.h[js] - np.hypot(*(self.q[js] - c[i]).T) * inv).max()))
            out[a:a + len(c)] = best
        return out.reshape(np.shape(X))

    def up(self, X, Y, K=48):
        """the wall rising INTO the kept side: min over outline samples of  H(q) + |q - c| / tan"""
        C = np.c_[np.ravel(X), np.ravel(Y)]
        out = np.empty(len(C))
        k = min(K, len(self.q))
        for a in range(0, len(C), 40000):
            d, ix = self.tree.query(C[a:a + 40000], k=k)
            d, ix = d.reshape(-1, k), ix.reshape(-1, k)
            out[a:a + len(d)] = (self.h[ix] + d / self.tan).min(1)
        return out.reshape(np.shape(X))


class Half:
    """one half of the inlay as its 'deepest allowed' surface D (= where every tip goes):
       surf    the wood's top before this half is carved (S: the curved board; P: the shaped plug blank) - G54 of its setup
       region  where the tools travel (the design; the male: its footprint less the plug SHRUNK by start x tan - the plug's top edge is
               bevelled by the same cones that make its walls, as in the flat inlay)
       keep    the male only: the plug (the mirrored design) - inside it the wood stays up to the wall that rises from the outline
       outline the line the walls pass through; wall_h its height (the female: S; the male: P - start)
       depth   the flat floor below `surf`"""

    def __init__(self, surf, region, outline, wall_h, depth, tool, slope, keep=None, start=0.0):
        self.surf, self.region, self.depth, self.tool, self.keep, self.start = surf, region, float(depth), int(tool), keep, float(start)
        b = B.bit(tool)
        self.tan = math.tan(math.radians(b["angle"] / 2.0))
        self.cone = OutlineCone(outline, wall_h, self.tan, slope)

    def deepest(self, X, Y, L=None):
        lvl = self.depth if L is None else np.minimum(L, self.depth)
        s = self.surf(X, Y)
        z = self.cone(X, Y, s - lvl)
        inside = contains_xy(self.region, X, Y)
        if self.keep is not None:
            k = contains_xy(self.keep, X, Y)
            if np.any(k):
                z = np.where(k, np.minimum(s, self.cone.up(X, Y)), z)
            inside = inside | k
        return np.where(inside, z, s)

    def raster(self, rect, res):
        x0, y0, x1, y1 = rect
        X, Y = _grid(x0, y0, x1, y1, res)
        return self.deepest(X, Y), (x0, y0, res)


# ================================================================================================ toolpaths
def _split(P, step=SPLIT):
    P = np.asarray(P, float)
    out = [P[:1]]
    for a, b in zip(P[:-1], P[1:]):
        n = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / step)))
        t = np.linspace(0, 1, n + 1)[1:, None]
        out.append(a + (b - a) * t)
    return np.vstack(out)


def flat_drop(Draster, origin, tool, X, Y, lift=0.004):
    """the flat bit's tip over a 'deepest allowed' raster: the highest D under its footprint (+ lift: the floor is hidden under the plug,
    a hair of wood there costs nothing and the raster is only known at its nodes)"""
    from scipy import ndimage
    D, (x0, y0, res) = Draster, origin
    r = B.bit(tool)["dia"] / 2.0 + res                                 # the footprint taken a cell wider (between the nodes)
    n = int(math.ceil(r / res))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    M = ndimage.maximum_filter(D, footprint=np.hypot(xx, yy) <= r, mode="nearest")
    v = ndimage.map_coordinates(M, [(np.ravel(Y) - y0) / res, (np.ravel(X) - x0) / res], order=1, mode="nearest")
    return v.reshape(np.shape(X)) + lift


def _mask_polys(mask, x0, y0, res):
    """a raster mask -> shapely (multi)polygon in world coordinates (cells' outlines, holes kept)"""
    import cv2
    from shapely.ops import unary_union
    m = np.ascontiguousarray(mask.astype(np.uint8))
    cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        return G.Polygon()
    polys = []
    hier = hier[0]
    for k, c in enumerate(cs):
        if hier[k][3] != -1 or len(c) < 3:
            continue
        outer = c[:, 0, :].astype(float)
        holes = []
        ch = hier[k][2]
        while ch != -1:
            if len(cs[ch]) >= 3:
                holes.append(cs[ch][:, 0, :].astype(float))
            ch = hier[ch][0]
        to = lambda a: np.c_[x0 + a[:, 0] * res, y0 + a[:, 1] * res]           # noqa: E731
        pg = G.Polygon(to(outer), [to(h) for h in holes]).buffer(0)
        if not pg.is_empty:
            polys.append(pg)
    if not polys:
        return G.Polygon()
    return unary_union(polys).buffer(res / 2, join_style="mitre")       # cell centres -> the cells' own edge


def carve(half, tool, flat_tool, feeds, flat_feeds, res=0.004):
    """(V-bit segments, flat-bit segments, info) of one half, all heights from the curved top:
      V    the region's medial axis (the narrow parts) + the edge of the FLOOR measured on the curve (where the cone that touches the
           outline reaches the floor - on a slope it is nearer the outline downhill and farther uphill than the flat offset), every
           tip at the cone-touch depth; only within reach of a wall (out on the floor the flat bit works)
      flat the floor area (the curved one) cleared in offset rings, the tip held at the highest allowed point under its footprint
      passes by depth below the LOCAL surface; a piece wholly in air is dropped"""
    b = B.bit(tool)
    bx0, by0, bx1, by1 = half.region.bounds
    pad = 0.3
    x0, y0 = bx0 - pad, by0 - pad
    X, Y = _grid(x0, y0, bx1 + pad, by1 + pad, res)
    s = half.surf(X, Y)
    Wraw = half.cone(X, Y, s - half.depth - 0.01)        # (exact wherever it matters: at or above the floor)
    inside = contains_xy(half.region, X, Y)
    if half.keep is not None:
        inside &= ~contains_xy(half.keep, X, Y)
    Dr = half.deepest(X, Y)
    org = (x0, y0, res)
    floor_big = _mask_polys(inside & (Wraw <= s - half.depth + 0.002), x0, y0, res).intersection(half.region)
    floor_cut = G.offset(_mask_polys(inside & (Wraw <= s - half.depth), x0, y0, res).intersection(half.region), -0.002)
    v_xy = []
    for poly in G.polys(half.region):
        stroke = 2.0 * poly.area / max(poly.length, 1e-9)
        rr = float(np.clip(stroke / 60.0, 0.0015, 0.004))
        v_xy += [np.asarray(p, float) for p in TP.medial_paths(poly, rr)]
    # into every sharp corner the walls meet in a crease: the skeleton stops a hair short of it (and the plug's inside corners are not
    # on its carved region's skeleton at all). The pocket: its convex corners, a ray inward. The plug: its INSIDE corners, a ray out
    # into the background, starting where the crease leaves the plug's top.
    sharp = half.keep if half.keep is not None else half.region
    for poly in G.polys(sharp):
        for k, rg in enumerate(G.rings_of(poly)):
            Pr = G.oriented(rg, k == 0)                         # the polygon on the left of every ring
            n = len(Pr)
            for i in range(n):
                a, p, c = Pr[i - 1], Pr[i], Pr[(i + 1) % n]
                v1, v2 = a - p, c - p
                l1, l2 = float(np.hypot(*v1)), float(np.hypot(*v2))
                if l1 < 1e-6 or l2 < 1e-6:
                    continue
                cross = (p - a)[0] * (c - p)[1] - (p - a)[1] * (c - p)[0]
                ang = math.degrees(math.acos(max(-1.0, min(1.0, float(v1 @ v2) / (l1 * l2)))))
                carved_convex = cross > 0 if half.keep is None else cross < 0      # the pocket's outside corners / the plug's inside ones
                if ang > 170 or not carved_convex:
                    continue
                bis = v1 / l1 + v2 / l2
                bis = bis / max(float(np.hypot(*bis)), 1e-12)
                sn = max(math.sin(math.radians(ang) / 2), 0.2)
                ray = min(0.5, half.depth * half.tan / sn + 0.03)
                # (at a plug's inside corner the sum points OUT of the plug: its crease is in the background, from the corner out;
                # inside the plug the wall round that corner is a cone the background's tips already make)
                v_xy.append(np.array([p, p + bis * ray]))
    for fp in G.polys(floor_big):
        for k, rg in enumerate(G.rings_of(fp)):
            rg = G.oriented(rg, k == 0)
            v_xy.append(np.vstack([rg, rg[:1]]))
    flat_polys, f_raw = [], []
    for fp in G.polys(floor_cut):
        done = False
        if flat_tool:
            fz = flat_feeds or {}
            try:
                f_raw += TP.pocket(fp, flat_tool, half.depth, fz.get("depth_per_pass") or 0.125, fz.get("feed") or 100, fz.get("plunge") or 15,
                                   fz.get("stepover") or 0.4, strategy="offset")
                flat_polys.append(fp)
                done = True
            except ValueError:                                         # narrower than the flat bit: the V-bit rings it
                pass
        if not done:
            cur = G.offset(fp, -0.02)
            while not cur.is_empty:
                for q in G.polys(cur):
                    for k, rg in enumerate(G.rings_of(q)):
                        rg = G.oriented(rg, k == 0)
                        v_xy.append(np.vstack([rg, rg[:1]]))
                cur = G.offset(cur, -0.02)
    if flat_tool and flat_polys:                       # the floor's narrow ends the flat bit cannot enter (a star's points): V rings
        rf = B.bit(flat_tool)["dia"] / 2.0
        from shapely.ops import unary_union
        done_area = unary_union([G.offset(G.offset(fp, -rf), rf) for fp in flat_polys])
        rest = unary_union(flat_polys).difference(done_area.buffer(0.004))
        for q in G.polys(rest):
            if q.area < 1e-5:
                continue
            cur = G.offset(q, -0.004)
            while not cur.is_empty:
                for qq in G.polys(cur):
                    for k, rg in enumerate(G.rings_of(qq)):
                        rg = G.oriented(rg, k == 0)
                        v_xy.append(np.vstack([rg, rg[:1]]))
                cur = G.offset(cur, -0.02)
    v_xy = [p for p in v_xy if len(p) >= 2]
    v_xy = [p[:, :2] for p in TP.order([np.c_[p, np.zeros(len(p))] for p in v_xy])]
    lv = TP.levels(half.depth, feeds.get("depth_per_pass") or 0.125)
    reach = half.depth * half.tan + (B.bit(flat_tool)["dia"] / 2 if flat_tool and flat_polys else 9.0) + 0.02
    pieces = []
    step = SPLIT if half.keep is None else 0.01         # the plug's band (its top bevel) has a concave kink: short moves over it
    for P0 in v_xy:                                     # the V-bit works within reach of a wall; out on the floor the flat bit works
        P = _split(np.c_[P0, np.zeros(len(P0))], step)
        d, _ = half.cone.tree.query(P[:, :2])
        keep = d <= reach
        run = []
        for k in range(len(P)):
            if keep[k]:
                run.append(k)
            elif run:
                if len(run) >= 2:
                    pieces.append(P[run])
                run = []
        if len(run) >= 2:
            pieces.append(P[run])
    v_out = []
    for zl in lv:
        for P in pieces:
            sp = half.surf(P[:, 0], P[:, 1])
            Q = P.copy()
            Q[:, 2] = np.round(half.deepest(P[:, 0], P[:, 1], -zl), 4)
            if np.all(Q[:, 2] >= sp - 1e-4):
                continue
            v_out.append(dict(pts=Q, feed=feeds["feed"], plunge=feeds["plunge"]))
    f_out = []
    for sg in f_raw:
        P = _split(sg["pts"])
        L = -P[:, 2]                                                   # the flat program's own level at this point
        sp = half.surf(P[:, 0], P[:, 1])
        lift = np.where(L < half.depth - 1e-9, 0.0, 0.004)
        Dl = np.maximum(flat_drop(Dr, org, flat_tool, P[:, 0], P[:, 1], 0.0), sp - L)
        Q = P.copy()
        Q[:, 2] = np.round(Dl + lift, 4)
        if np.all(Q[:, 2] >= sp - 1e-4):
            continue
        f_out.append(dict(sg, pts=Q))
    info = dict(flat_polys=flat_polys, floor_edge=floor_big, D=(Dr, org), bit=b["label"])
    return v_out, f_out, info


def shank_check(segs, surf, tool, label):
    """the V-bit cuts with its cone only: the surface under the cone's top ring must stay within the cone we know (T25: 0.125)"""
    b = B.bit(tool)
    r = b["dia"] / 2.0
    ang = np.linspace(0, 2 * math.pi, 16, endpoint=False)
    worst = 0.0
    for sg in segs:
        P = sg["pts"][:: max(1, len(sg["pts"]) // 400)]
        rim = np.max([surf(P[:, 0] + r * math.cos(a), P[:, 1] + r * math.sin(a)) for a in ang], axis=0)
        worst = max(worst, float((rim - P[:, 2]).max()))
    if worst > b["flute"] + 0.004:
        raise ValueError(f"{label}: the curve rises {worst:.3f} in above the V-tip within its 1/8 in radius - past the {b['flute']} in of "
                         f"T{tool}'s cone we know (the shank would rub). Use a flatter surface or a shallower inlay")
    return round(worst, 4)


# ================================================================================================ the job
def curved_info(cozy, doc, r):
    """the job's stored curved surface (blank coordinates) + its region"""
    cs = r.get("curved")
    if not cs:
        raise ValueError("a curved inlay needs the job's surface first: curved_surface (a part's face, a relief, a probe grid or a dome)")
    hs = Height.load(cozy.store.p(doc, *cs["file"].split("/")))
    region = G.Polygon(cs["region"][0], cs["region"][1:] if len(cs["region"]) > 1 else None)
    return cs, hs, region


def thinnest(region):
    """the design's thinnest stroke (in): the widest negative buffer that still leaves every part of it"""
    lo, hi = 0.0, 1.0
    n0 = len(G.polys(region))
    for _ in range(18):
        m = (lo + hi) / 2
        g = G.offset(region, -m)
        if g.is_empty or len(G.polys(g)) < n0:
            hi = m
        else:
            lo = m
    return 2 * lo


def layout(cozy, r, ops_vecs, cs, hs_g54, plug_xy=(2.0, 2.0)):
    """where each plug goes on the plug blank, and the plug blank: left to right along X, MARGIN flange, RIM round them"""
    px, py = plug_xy
    out, xk, hmax = [], px + RIM + PAD, 0.0
    for op, region, eff in ops_vecs:
        tan = math.tan(math.radians(B.bit(eff["tool"])["angle"] / 2.0))
        dm = eff["start_depth"] + eff["female_depth"] - eff["glue_gap"]
        grow = MARGIN + dm * tan + B.bit(int(op.get("plug_flat_tool") or 2))["dia"] + 0.06   # the carving runs past the cut-out line
        dx0, dy0, dx1, dy1 = region.bounds
        w, h = dx1 - dx0 + 2 * grow, dy1 - dy0 + 2 * grow
        X0, Y0 = xk, py + RIM + PAD
        A = dx1 + grow + X0                                            # female x = A - xp
        Bm = dy0 - grow - Y0                                           # female y = yp + Bm
        out.append(dict(op=op["id"], A=A, B=Bm, x0=X0, y0=Y0, w=w, h=h, grow=grow, dm=dm))
        xk += w + 2 * PAD + GAP
        hmax = max(hmax, h + 2 * PAD)
    W = xk - PAD - GAP + RIM - px
    H = hmax + 2 * RIM
    return out, (px, py, px + W, py + H)


def conjugate(hs_g54, L, region_f, res=0.01):
    """the plug's shaped top over one plug footprint + PAD (plug G54): P = Smin - S(mirror) with Smin = the lowest S it covers"""
    x0, y0 = L["x0"] - PAD, L["y0"] - PAD
    X, Y = _grid(x0, y0, x0 + L["w"] + 2 * PAD, y0 + L["h"] + 2 * PAD, res)
    Sv = hs_g54(L["A"] - X, Y + L["B"])
    smin = float(Sv.min())
    return Sv, smin, (x0, y0, res)


def _name_machine(r):
    """TASK_011: "Tango" for a Tango job's program names, None for Cash (its names as before)"""
    from ..post import redline as _RL
    return "Tango" if _RL.is_tango(r.get("machine")) else None


def plan_curved(cozy, doc, r, base, setups, date, helper):
    """add the curved inlay's programs to a vector job's plan: the board's surfacing + pockets into S-blank (first), the plug blank's
    setup and the glue-up setup at the end"""
    from ..post.masso import program_name
    from . import job as J
    ops = [o for o in r["ops"] if o["type"] == "inlay" and o.get("curved")]
    if not ops:
        return setups
    cs, hs, sregion = curved_info(cozy, doc, r)
    st = r["stock"]
    sx, sy = st["x"], st["y"]
    hsg = hs.shifted(sx, sy)
    sreg = G.affinity.translate(sregion, sx, sy)
    slope = hs.slope()
    prov_s = dict(surface_sha=cs["sha256"])
    first = ops[0]["id"]
    rel_vecs = [dict(closed=True, pts=[[round(a - sx, 6), round(b - sy, 6)] for a, b in np.asarray(sreg.exterior.coords)[:-1]])]
    f_progs, p_progs, g_progs, ops_vecs = [], [], [], []
    machine = cs.get("machine", True)
    why_order = {}
    if machine:                                                        # 1-2: the curve itself
        sop = dict(id=f"{first}/surface", type="relief", file=cs["file"], x=cs["x0"], y=cs["y0"], objects=[], label="Surface")
        vec_g = [dict(closed=True, pts=[[a + sx, b + sy] for a, b in v["pts"]]) for v in rel_vecs]
        eff, why, _, _ = helper(cozy, r, sop, vec_g)
        why = dict(why, order="FIRST: the curved surface is machined into the flat board - it is the top every V-carve works down from "
                              "(the pocket's depth is measured from it, point by point)")
        base_p = dict(op=first, kind="relief", eff=eff, why=why, geo=_hash([cs["sha256"], rel_vecs]), prov=prov_s, vectors=vec_g, face="top",
                      detail_vectors=None, fine_vectors=None)
        if eff.get("needs_rough", True):
            f_progs.append(dict(base_p, id=f"{first}/surface_rough", label="Surface Rough", tool=eff["rough_tool"], part="rough"))
        f_progs.append(dict(base_p, id=f"{first}/surface", label="Surface Finish", tool=eff["tool"], part="main"))
    for op in ops:
        vecs, prov = J.vectors_of(r, op["objects"], cozy.store, doc)
        eff, why, region, _ = helper(cozy, r, op, vecs)
        if region.is_empty:
            raise ValueError(f"{op['id']}: a curved inlay needs closed shapes")
        if not sreg.buffer(1e-6).contains(region.buffer(MARGIN + 0.15)):
            raise ValueError(f"{op['id']}: the design + its {MARGIN} in flange + 0.15 must lie inside the curved surface's area "
                             f"(surface X {sreg.bounds[0]:.2f}..{sreg.bounds[2]:.2f} Y {sreg.bounds[1]:.2f}..{sreg.bounds[3]:.2f})")
        ops_vecs.append((op, region, eff))
    lay, pstock = layout(cozy, r, ops_vecs, cs, hsg)
    tp = float(cs.get("plug_t", 0.75))
    pst = (pstock[0], pstock[1], pstock[2], pstock[3], tp)
    conj, back = [], 0.0
    for (op, region, eff), L in zip(ops_vecs, lay):
        Sv, smin, org = conjugate(hsg, L, region)
        conj.append((Sv, smin, org))
        need = (float(Sv.max()) - smin) + L["dm"] + 0.125
        if need > tp + 1e-9:
            raise ValueError(f"{op['id']}: the plug blank must be at least {need:.3f} thick (the curve drops {float(Sv.max()) - smin:.3f} "
                             f"under the plug + {L['dm']:.3f} carved + 1/8 backing) - set plug_t")
        back = max(back, tp + smin - eff["start_depth"])
    # ---- the plug blank's shaped top: every footprint's conjugate on one grid (untouched wood between them)
    pres = 0.01
    PX0, PY0, PX1, PY1 = pst[:4]
    PX, PY = _grid(PX0, PY0, PX1, PY1, pres)
    PZ = np.zeros_like(PX)
    for (Sv, smin, org), L in zip(conj, lay):
        x0, y0, res = org
        j0, i0 = int(round((x0 - PX0) / pres)), int(round((y0 - PY0) / pres))
        blk = smin - Sv
        PZ[i0:i0 + blk.shape[0], j0:j0 + blk.shape[1]] = blk[: PZ.shape[0] - i0, : PZ.shape[1] - j0]
    psha = hashlib.sha256(PZ.astype(np.float32).tobytes() + json.dumps(lay, sort_keys=True).encode()).hexdigest()
    prel = f"assets/curved_plug_{psha[:10]}.npy"
    ppath = cozy.store.p(doc, *prel.split("/"))
    if not os.path.exists(ppath):
        os.makedirs(os.path.dirname(ppath), exist_ok=True)
        Height(PZ, 0.0, 0.0, pres).save(ppath, dict(kind="plug conjugate"))
    plug_h = Height(PZ, PX0, PY0, pres)
    foot = [G.Polygon([(L["x0"], L["y0"]), (L["x0"] + L["w"], L["y0"]), (L["x0"] + L["w"], L["y0"] + L["h"]), (L["x0"], L["y0"] + L["h"])])
            .buffer(PAD, join_style="mitre") for L in lay]
    from shapely.ops import unary_union
    fu = unary_union(foot)
    pvec = [dict(closed=True, pts=[list(p) for p in np.asarray(P.exterior.coords)[:-1]]) for P in G.polys(fu)]
    pop = dict(id=f"{first}/plug_shape", type="relief", file=prel, x=0.0, y=0.0, objects=[], label="Plug Shape")
    rp = dict(r, stock=dict(st, x=pst[0], y=pst[1], w=pst[2] - pst[0], h=pst[3] - pst[1], t=tp))
    eff_p, why_p, _, _ = helper(cozy, rp, pop, pvec)
    why_p = dict(why_p, order=("the plug blank's top is shaped to the CONJUGATE surface (the board's curve turned over and mirrored) first: "
                               "turned over, the plug then lies on the curve everywhere"))
    pbase = dict(op=first, kind="relief", eff=eff_p, why=why_p, geo=_hash([psha]), prov=dict(prov_s, plug_sha=psha), vectors=pvec,
                 face="top", detail_vectors=None, fine_vectors=None)
    if eff_p.get("needs_rough", True):
        p_progs.append(dict(pbase, id=f"{first}/plug_shape_rough", label="Plug Shape Rough", tool=eff_p["rough_tool"], part="rough"))
    p_progs.append(dict(pbase, id=f"{first}/plug_shape", label="Plug Shape Finish", tool=eff_p["tool"], part="main"))
    for (op, region, eff), L, (Sv, smin, org) in zip(ops_vecs, lay, conj):
        lbl = op.get("label") or "Inlay"
        tn = thinnest(region)
        grain = ("END GRAIN plug blank: the design has strokes {:.3f} in thin - end grain carves them clean, face grain chips "
                 "(the curved-inlay lesson)".format(tn) if tn < 0.15 else
                 f"face grain is fine (thinnest stroke {tn:.2f} in); END GRAIN carves cleaner if you see chipping")
        cur = dict(op=op["id"], layout=L, smin=smin, start=eff["start_depth"], F=eff["female_depth"], gap=eff["glue_gap"],
                   surface=cs["file"], plug_file=prel, slope=slope, region=_mapping(region), plug_t=tp)
        gy_, gx_ = np.gradient(Sv, org[2])
        gx0, gy0, gres = org                                              # the steepest the shaped top gets under the plug piece
        j0, j1 = int((L["x0"] + L["grow"] - MARGIN - gx0) / gres), int(math.ceil((L["x0"] + L["w"] - L["grow"] + MARGIN - gx0) / gres))
        i0, i1 = int((L["y0"] + L["grow"] - MARGIN - gy0) / gres), int(math.ceil((L["y0"] + L["h"] - L["grow"] + MARGIN - gy0) / gres))
        m_plug = float(np.hypot(gx_, gy_)[max(i0, 0):i1 + 1, max(j0, 0):j1 + 1].max())
        room = (eff["female_depth"] - eff["glue_gap"]) / 2.0
        pft = int(op.get("plug_flat_tool") or (2 if m_plug * B.bit(2)["dia"] / 2 + 0.008 <= room else 4))
        pff, pfsrc = B.feeds(cozy.shop, pft, "pocket", r.get("material", "pine"))
        cur_m = dict(cur, half="male", flat_tool=pft, flat_feeds=dict(pff))
        geo = _hash([op["objects"], [list(v["pts"]) for v in J.vectors_of(r, op["objects"], cozy.store, doc)[0]]])
        geo_f = _hash([geo, cur["F"], cur["surface"], cur["slope"]])          # what the pocket depends on
        geo_m = _hash([geo, cur_m])                                         # the plug: its layout, conjugate, depths too
        common = dict(op=op["id"], kind="inlay", eff=eff, geo=geo, prov=dict(prov, **prov_s), vectors=[], face="top",
                      detail_vectors=None, fine_vectors=None)
        wf = dict(why, half="BOTH halves of a CURVED inlay: the pocket in this board, the plug on the plug blank (setup 2), glue-up and "
                            "re-surface (setup 3)",
                  female_depth=(f"pocket {eff['female_depth']} below the LOCAL surface (flat floor), walls through the outline ON the curve; "
                                f"plug face sits {eff['start_depth']} below the curve (= the inlay's depth after re-surfacing)"))
        if eff.get("flat_tool"):
            f_progs.append(dict(common, id=f"{op['id']}/flat", geo=geo_f, label=f"{lbl} Pocket Flats", tool=eff["flat_tool"], part="flat",
                                curved=dict(cur, half="female"),
                                why=dict(wf, order=f"the pocket's flat floor by T{eff['flat_tool']} first (its tip held on the highest "
                                                   "allowed point under its whole footprint, so it never touches a wall)")))
        f_progs.append(dict(common, id=f"{op['id']}/main", geo=geo_f, label=f"{lbl} Pocket V", tool=eff["tool"], part="main",
                            curved=dict(cur, half="female"),
                            why=dict(wf, order="the V walls: every tip as deep as the cone that just touches the outline on the curve")))
        wm = dict(why, half="the PLUG: the design mirrored, carved on the conjugate-shaped plug blank", grain=grain,
                  start_depth=(f"walls meet the outline {eff['start_depth']} below the plug blank's shaped top; floor "
                               f"{eff['female_depth'] - eff['glue_gap']:.4f} below that (= {eff['female_depth']} pocket - {eff['glue_gap']} glue gap)"))
        if eff.get("flat_tool"):
            p_progs.append(dict(common, id=f"{op['id']}/plug_flat", geo=geo_m, label=f"{lbl} Plug Flats", part="flat",
                                curved=cur_m, eff=dict(eff, flat_tool=pft, flat_feeds=dict(pff)), tool=pft,
                                why=dict(wm, flat_tool=(f"T{pft} {B.bit(pft)['label']} clears the plug's background ({pfsrc}): it is the backing, "
                                                        "cut off after glue-up, so a downcut's clean edge buys nothing" +
                                                        (" - and the 1/4 bit is 4x faster than the 1/8" if pft == 2 else
                                                         f" - the 1/8 because the plug's top slopes {m_plug:.2f}: a 1/4 flat would leave its "
                                                         "floor too high for the backing's room")),
                                         order="the plug's background floor by the flat bit")))
        p_progs.append(dict(common, id=f"{op['id']}/plug_v", geo=geo_m, label=f"{lbl} Plug V", tool=eff["tool"], part="main", curved=cur_m,
                            why=dict(wm, order="the plug's walls: cones touching the mirrored outline on the virtual surface (shaped top - start depth)")))
        cut = G.Polygon([(L["x0"] + L["grow"] - MARGIN, L["y0"] + L["grow"] - MARGIN), (L["x0"] + L["w"] - L["grow"] + MARGIN, L["y0"] + L["grow"] - MARGIN),
                         (L["x0"] + L["w"] - L["grow"] + MARGIN, L["y0"] + L["h"] - L["grow"] + MARGIN),
                         (L["x0"] + L["grow"] - MARGIN, L["y0"] + L["h"] - L["grow"] + MARGIN)])
        cvec = [dict(closed=True, pts=[list(p) for p in np.asarray(cut.exterior.coords)[:-1]])]
        cop = dict(id=f"{op['id']}/plug_cut", type="profile", objects=[], label=f"{lbl} Plug Cut-Out", tabs=2)
        ce, cw, _, _ = helper(cozy, rp, cop, cvec)
        cw = dict(cw, order=(f"the plug comes free on its {MARGIN} in flange (2 tabs): the carving ran past this line, so the flange is "
                             "all floor - nothing of the plug blank's old top is left to hit the curve"))
        p_progs.append(dict(op=op["id"], kind="profile", eff=ce, why=cw, geo=_hash(cvec), prov=prov, vectors=cvec, face="top",
                            detail_vectors=None, fine_vectors=None, id=f"{op['id']}/plug_cut", label=f"{lbl} Plug Cut-Out", tool=ce["tool"], part="main"))
    # ---- glue-up: flatten the plug backs, re-surface over the plugs
    gfoot = unary_union([G.Polygon([(L["A"] - (L["x0"] + L["w"]), L["y0"] + L["B"]), (L["A"] - L["x0"], L["y0"] + L["B"]),
                                    (L["A"] - L["x0"], L["y0"] + L["h"] + L["B"]), (L["A"] - (L["x0"] + L["w"]), L["y0"] + L["h"] + L["B"])])
                         for L in lay])
    flat_reg = gfoot.buffer(0.3, join_style="mitre").intersection(G.Polygon([(st["x"], st["y"]), (st["x"] + st["w"], st["y"]),
                                                                             (st["x"] + st["w"], st["y"] + st["h"]), (st["x"], st["y"] + st["h"])]))
    hb = round(max(back, 0.0), 4)
    gk = dict(op=first, kind="inlay", geo=_hash([lay, hb]), prov=prov_s, vectors=[], face="top", detail_vectors=None, fine_vectors=None)
    ff, fsrc = B.feeds(cozy.shop, 1, "pocket", r.get("material", "pine"))
    if hb > 0.002:
        g_progs.append(dict(gk, id=f"{first}/flatten", label="Plug Back Flatten", tool=1, part="flatten",
                            eff=dict(type="inlay", tool=1, feed=float(ff["feed"]), plunge=float(ff["plunge"]),
                                     depth_per_pass=float(ff.get("depth_per_pass") or 0.125), stepover=float(ff.get("stepover") or 0.4),
                                     back=hb, face="top"),
                            why=dict(tool=f"T1 1/2 compression clears the plug backs in zig-zag rows ({fsrc})",
                                     back=(f"the plug backs stand {hb:.3f} in above Z0 (plug blank {tp:g} + lowest curve {min(c[1] for c in conj):.3f} "
                                           "- start depth); flattened down to Z0 so the re-surface starts on known wood"),
                                     order="AFTER GLUE-UP: the backs first (rapids raised above them)"),
                            curved=dict(op=first, half="flatten", region=_mapping(flat_reg), back=hb), write=dict(lift=hb)))
    rr = sreg.intersection(gfoot.buffer(0.25, join_style="mitre"))
    rvec = [dict(closed=True, pts=[list(p) for p in np.asarray(P.exterior.coords)[:-1]]) for P in G.polys(rr)]
    rop = dict(id=f"{first}/resurface", type="relief", file=cs["file"], x=cs["x0"], y=cs["y0"], objects=[], label="Re-Surface")
    eff_r, why_r, _, _ = helper(cozy, r, rop, rvec)
    why_r = dict(why_r, order="LAST: the same curve cut again over the plugs - the plug comes flush with the curve and the inlay's "
                              "outline is the design's (the walls pass through it exactly at the surface)")
    rbase = dict(op=first, kind="relief", eff=eff_r, why=why_r, geo=_hash([cs["sha256"], rvec]), prov=prov_s, vectors=rvec, face="top",
                 detail_vectors=None, fine_vectors=None)
    if eff_r.get("needs_rough", True):
        g_progs.append(dict(rbase, id=f"{first}/resurface_rough", label="Re-Surface Rough", tool=eff_r["rough_tool"], part="rough"))
    g_progs.append(dict(rbase, id=f"{first}/resurface", label="Re-Surface Finish", tool=eff_r["tool"], part="main"))
    names = {q["file"] for s in setups for q in s["programs"]}
    for q in f_progs + p_progs + g_progs:
        q["file"] = program_name(f"{r['name']} {q['label']}", date, machine=_name_machine(r))   # TASK_011
        if q["file"] in names:
            raise ValueError(f"two programs would be called {q['file']} - give the ops different labels")
        names.add(q["file"])
    sb = next((s for s in setups if s["id"] == "S-blank"), None)
    if sb is None:
        sb = dict(base, programs=[])
        setups.insert(0, sb)
    sb["programs"] = f_progs + sb["programs"]
    sb["setup"] += ("; the CURVED surface is machined first (programs 1-2)" if machine else
                    "; the board is already curved (probed) - zero Z on its highest point")
    keep_p = [dict(type="circle", name=f"screw {k + 1}", x=x, y=y, r=0.25, floor=0.0)
              for k, (x, y) in enumerate([(pst[0] + 0.5, pst[1] + 0.5), (pst[2] - 0.5, pst[1] + 0.5), (pst[0] + 0.5, pst[3] - 0.5),
                                          (pst[2] - 0.5, pst[3] - 0.5)])]
    grain = any("END GRAIN plug" in q["why"].get("grain", "") for q in p_progs if q.get("curved"))
    from ..units import frac
    setups.append(dict(base, id="S-plug", label=f"{r['name']} - PLUG blank", stock=pst, keepouts=keep_p, programs=p_progs,
                       zero="X0 Y0 = the front-left FENCE corner (Do-It-All bed); Z0 = the PLUG blank's TOP",
                       setup=(f"PLUG blank {frac(pst[2] - pst[0])} x {frac(pst[3] - pst[1])} x {frac(tp)} "
                              f"{cs.get('plug_material') or 'walnut (contrast)'}" + (" - END GRAIN (the design has thin strokes)" if grain else "") +
                              f", front-left corner {pst[0]:g} in off both fences, screws at its 4 corners (1/2 in in)")))
    setups.append(dict(base, id="S-glueup", label=f"{r['name']} - GLUE-UP + RE-SURFACE", programs=g_progs,
                       zero=("X0 Y0 = the SAME fence corner (the board goes back exactly where it was); Z0 = the board's untouched rim "
                             "(the old top) - or the spoilboard + the blank thickness"),
                       setup=("GLUE-UP first: glue on the pocket walls (Titebond III), press each plug in until its WALLS seat (its face then sits "
                              "the start depth below the curve, its backing above it); the plug's back is FLAT and parallel to the board - "
                              "a flat caul and one clamp press it home; cure 24 h. Then back on the bed against both fences, same screws; "
                              f"the plug backs stand {hb:.3f} in above Z0 (rapids raised)")))
    return setups


def helper(cozy, recipe, op, eff, why, region):
    """the decision helper's extra checks + Why lines for a CURVED inlay op (called from workspace.helper_op)"""
    doc = recipe["name"]
    cs, hs, sregion = curved_info(cozy, doc, recipe)
    b = B.bit(eff["tool"])
    if b["shape"] != "v":
        raise ValueError(f"T{eff['tool']} is not a V-bit - a curved inlay needs one")
    tan = math.tan(math.radians(b["angle"] / 2.0))
    F, s, g = eff["female_depth"], eff["start_depth"], eff["glue_gap"]
    if not 0 < g < F:
        raise ValueError(f"glue gap {g} must be > 0 and less than the pocket depth {F}")
    if not 0 < s < F:
        raise ValueError(f"start depth {s} (how deep the plug sits = the inlay's depth) must be > 0 and less than the pocket depth {F} - "
                         "else the plug's face lands on the pocket floor before its walls seat")
    dm = s + F - g
    if max(F, dm) > b["flute"] + 1e-9:
        raise ValueError(f"the plug is carved {dm:.3f} deep - past the {b['flute']} in of T{eff['tool']}'s cone we know; lower the depths")
    slope = hs.slope()
    if slope >= 0.9 / tan:
        raise ValueError(f"the surface is {math.degrees(math.atan(slope)):.0f} deg steep somewhere - the V-bit's own side is "
                         f"{90 - b['angle'] / 2:.0f} deg; a curved V-inlay needs the curve gentler than the bit")
    eff["curved"] = True
    eff["surface_kind"] = cs.get("kind")
    why["curved"] = (f"ON A CURVED SURFACE ({cs.get('kind')}, {cs.get('range', 0):.3f} in deep, steepest {math.degrees(math.atan(slope)):.0f} deg): "
                     "every depth is measured from the LOCAL surface; the walls touch the outline ON the curve; the plug is carved on the "
                     "conjugate surface and lands on the curve; glue-up, then the curve is cut again")
    why["glue_gap"] = (f"the plug's background is cut {F - g:.4f} below its walls' line ({F} - {g} glue gap): seated, its backing stays "
                       f"{F - g:.4f} above the curve and its face {F - s:.4f} above the pocket floor - only the WALLS carry the fit, the glue "
                       "fills the rest")


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def male_half(hs_plug, cur, tool):
    """the plug's half: the mirrored design in plug G54, the carved area = the footprint less it, walls on P - start"""
    L = cur["layout"]
    region_f = _shape(cur["region"])
    plug = G.affinity.translate(G.affinity.scale(region_f, xfact=-1, yfact=1, origin=(0, 0)), L["A"], -L["B"])
    foot = G.Polygon([(L["x0"], L["y0"]), (L["x0"] + L["w"], L["y0"]), (L["x0"] + L["w"], L["y0"] + L["h"]), (L["x0"], L["y0"] + L["h"])])
    start = float(cur["start"])
    tan = math.tan(math.radians(B.bit(tool)["angle"] / 2.0))
    shrunk = G.offset(plug, -start * tan)
    carve_reg = foot.difference(shrunk)                                # the plug's top edge is bevelled by the wall cones
    # the walls meet the outline with its CONVEX corners rounded by start x tan: a cone from outside cannot make a sharp convex
    # corner below the plug's top (the flat V-inlay's plug has the same round corner); rounded, the plug's corner stays INSIDE the
    # pocket's sharp one - a drop of glue there, never a high spot that holds the plug up
    rounded = G.offset(shrunk, start * tan)
    virt = lambda x, y: hs_plug(x, y) - start                          # noqa: E731
    dm = start + float(cur["F"]) - float(cur["gap"])
    return Half(hs_plug, carve_reg, rounded, virt, dm, tool, cur["slope"], keep=rounded, start=start), plug


# ================================================================================================ build + audit (workspace hooks)
def _halves_for(p, setup):
    cur = p["curved"]
    cozy_store_dir = setup["doc_dir"]
    hs = Height.load(os.path.join(cozy_store_dir, *cur["surface"].split("/")))
    region = _shape(cur["region"])
    tool = int(p["eff"]["tool"])
    if cur["half"] == "female":
        st = setup["stock"]
        return Half(hs.shifted(st[0], st[1]), region, region, hs.shifted(st[0], st[1]), cur["F"], tool, cur["slope"])     # (keep: none)
    ph = Height.load(os.path.join(cozy_store_dir, *cur["plug_file"].split("/")))
    st = setup["stock"]
    return male_half(ph.shifted(st[0], st[1]), cur, tool)[0]


def build(p, setup):
    """segments + an audit spec for one curved program (flats / V of either half, or the plug-back flatten)"""
    cur, eff = p["curved"], p["eff"]
    if cur["half"] == "flatten":
        reg = _shape(cur["region"])
        hb = float(cur["back"])
        segs = TP.pocket(reg, 1, hb, eff["depth_per_pass"], eff["feed"], eff["plunge"], eff.get("stepover", 0.4), "raster", 0.0)
        for sg in segs:
            sg["pts"] = np.asarray(sg["pts"], float).copy()
            sg["pts"][:, 2] = np.round(sg["pts"][:, 2] + hb, 4)       # from the plug backs' top down to Z0, never below
        return segs, dict(kind="curved", half="flatten", stock=setup["stock"], tool=1, region=reg, back=hb)
    half = _halves_for(p, setup)
    fe = dict(feed=eff["feed"], plunge=eff["plunge"], depth_per_pass=eff["depth_per_pass"])
    ft, ffd = (cur.get("flat_tool") or eff.get("flat_tool"), cur.get("flat_feeds") or eff.get("flat_feeds"))
    vs, fs, info = carve(half, int(eff["tool"]), ft, fe, ffd)
    if p["part"] == "flat":
        segs = fs
    else:
        segs = vs
        shank_check(vs, half.surf, int(eff["tool"]), p["label"])
    F, s_, g = float(cur["F"]), float(cur["start"]), float(cur["gap"])
    return segs, dict(kind="curved", half=cur["half"], part=p["part"], stock=setup["stock"], tool=p["tool"], region=half.region, D=info["D"],
                      surf=half.surf, depth=half.depth, outline=half.cone.q,
                      wall_band=(F if cur["half"] == "female" else F - g) * half.tan + 0.01,     # the wall: outline line down to the floor
                      # the floor only has to stay clear of its mate: the pocket's floor under the plug's face (F - s of room), the plug's
                      # backing over the curve (F - gap of room) - judged where it meets the mate (the plug piece: MARGIN round the design)
                      floor_room=((F - s_) if cur["half"] == "female" else (F - g)) - 1.0 / 64,
                      floor_band=None if cur["half"] == "female" else MARGIN + 0.02)


def audit(nc_path, spec, setup, state):
    """our own audit of a curved program: read it back, cut it into a fine field that already holds every earlier program of the
    setup (the curve, the flats), and check
      - nothing removed outside the carved region (the curve and the plug stay exactly as the programs before left them)
      - inside: never below the 'deepest allowed' D (the walls through the outline, the floor) - and never below the floor
      - after the V program: wood left above D on no more than 4 % of the region
      - the flatten never goes below Z0"""
    from . import sim
    tool, mv = sim.read_nc(nc_path)
    fails = []
    if spec["half"] == "flatten":
        zs = [z for k, x, y, z, ln in mv if k == 1 and z is not None]
        low = min(zs) if zs else 0.0
        if low < -1e-4:
            fails.append(f"the flatten cuts to Z {low:.4f} - below Z0 (it must stop at the old top)")
        reg = spec["region"].buffer(B.bit(1)["dia"] / 2 + 0.01)
        outside = [(x, y) for k, x, y, z, ln in mv if k == 1 and None not in (x, y) and not reg.contains(G.Point(x, y))]
        if outside:
            fails.append(f"{len(outside)} cutting moves outside the plug footprint")
        bx0, by0, bx1, by1 = spec["region"].bounds
        fld = sim.Field((bx0, by0, bx1, by1), 0.02)                     # (Z0 and above: the board's own wood is not touched)
        return dict(pass_=not fails, fails=fails, gouge_in=0.0, uncut_pct=0.0, max_plunge_in=0.0, lowest_z=round(low, 4), field=fld, stats={})
    res = 0.005
    x0, y0, x1, y1 = spec["region"].bounds
    fld = sim.Field((x0 - 0.35, y0 - 0.35, x1 + 0.35, y1 + 0.35), res)
    for q in setup["programs"]:                                          # the wood this program meets
        if q["id"] == spec.get("_id"):
            break
        rec = state.get(q["id"]) or {}
        if rec.get("file") and os.path.exists(rec["file"]):
            sim.prestamp(fld, rec["file"])
    before = fld.S.copy()
    sim.prestamp(fld, nc_path)
    S = fld.S.astype(float)
    X, Y = np.meshgrid(fld.xs, fld.ys)
    Dr, (dx0, dy0, dres) = spec["D"]
    from scipy import ndimage
    D = ndimage.map_coordinates(Dr, [(Y - dy0) / dres, (X - dx0) / dres], order=1, mode="nearest")
    reg = spec["region"]
    sh = 1.5 * res
    inside = contains_xy(G.offset(reg, -sh), X, Y)
    near = contains_xy(G.offset(reg, sh), X, Y)
    tan = math.tan(math.radians(B.bit(tool)["angle"] / 2.0)) if B.bit(tool)["shape"] == "v" else 1.0
    gtol = max(TOL, 0.75 * res / tan + 0.001)
    removed_out = float(np.max(np.where(~near, before - S, 0.0)))
    gouge_in = float(np.max(np.where(inside, D - S, -1.0)))
    gouge = max(removed_out, gouge_in, 0.0)
    if removed_out > gtol:
        fails.append(f"GOUGE: removes {removed_out:.4f} in OUTSIDE the carved region (above the surface's kept wood)")
    if gouge_in > gtol:
        fails.append(f"GOUGE {gouge_in:.4f} in below the allowed walls / floor")
    floor = spec["surf"](X, Y) - spec["depth"]
    below = float(np.max(np.where(inside, floor - S, -1.0)))
    if below > gtol:
        fails.append(f"cuts {below:.4f} below the pocket floor")
    uncut = 0.0
    floor_left = 0.0
    if spec.get("part") == "main":                                       # after the V program the half is finished
        from scipy.spatial import cKDTree
        core = contains_xy(G.offset(reg, -2 * sh), X, Y)
        dq, _ = cKDTree(spec["outline"]).query(np.c_[X[core], Y[core]])
        left = (S - D)[core]
        wall = dq <= spec["wall_band"]
        uncut = float(np.mean(left[wall] > 0.012) * 100) if wall.any() else 0.0
        if uncut > 4.0:
            fails.append(f"{uncut:.1f} % of the WALLS left uncut (limit 4 %) - the fit is made there")
        fl = ~wall if spec.get("floor_band") is None else (~wall & (dq <= spec["floor_band"]))
        floor_left = float(left[fl].max()) if fl.any() else 0.0
        if floor_left > spec["floor_room"]:
            fails.append(f"{floor_left:.4f} in of floor left - its mate needs the room: at most {spec['floor_room']:.4f} "
                         "(the room less 1/64 for glue)")
    lowest = min((z for k, x, y, z, ln in mv if k == 1 and z is not None), default=0.0)
    return dict(pass_=not fails, fails=fails, gouge_in=round(gouge, 4), uncut_pct=round(uncut, 2), max_plunge_in=0.0, lowest_z=round(lowest, 4),
                field=fld, stats=dict(below_floor_in=round(max(below, 0.0), 4), removed_outside_in=round(max(removed_out, 0.0), 4),
                                      floor_left_in=round(floor_left, 4)))


# ================================================================================================ the seat proof
def woods(files, rect, res):
    """the wood after these programs, on a field over rect"""
    from . import sim
    fld = sim.Field(rect, res)
    for f in files:
        sim.prestamp(fld, f)
    return fld


def woods_from_segs(seglists, rect, res, start=None):
    """the same from toolpath segments (no G-code): [(segments, tool), ...]"""
    from . import sim
    fld = sim.Field(rect, res)
    if start is not None:
        X, Y = np.meshgrid(fld.xs, fld.ys)
        fld.S = np.minimum(fld.S, start(X, Y).astype(np.float32))
    for segs, tool in seglists:
        for sg in segs:
            fld.stamp_path(np.asarray(sg["pts"], float), tool)
    return fld


def seat(female_fld, male_fld, cur, region, S, tan, levels=6, every=0.08):
    """turn the plug over and press it in: the plug occupies z >= c - Hm(A - x, y + ... ) (Hm = the plug's wood in plug G54); it comes
    down until it touches the board's wood anywhere. Then, at outline samples every `every` in, the AIR between the pocket wall and
    the plug wall along the outward normal at levels from the curve down to the plug face. Returns the numbers + the sample rows."""
    from scipy import ndimage
    L = cur["layout"]
    X, Y = np.meshgrid(female_fld.xs, female_fld.ys)
    xp, yp = L["A"] - X, Y - L["B"]
    Hm = ndimage.map_coordinates(male_fld.S.astype(float), [(yp - male_fld.ys[0]) / male_fld.res, (xp - male_fld.xs[0]) / male_fld.res],
                                 order=1, mode="constant", cval=np.nan)
    Fw = female_fld.S.astype(float)
    ok = np.isfinite(Hm)
    c_star = float(np.max((Fw + Hm)[ok]))
    c_theory = float(cur["smin"]) - float(cur["start"])
    U = c_star - Hm                                                      # the plug's underside, board coordinates

    def prof(F2, x, y):
        return ndimage.map_coordinates(F2, [(y - female_fld.ys[0]) / female_fld.res, (x - female_fld.xs[0]) / female_fld.res], order=1,
                                       mode="nearest")
    Uf = np.where(ok, U, 9.0)
    rows, gaps = [], []
    s = float(cur["start"])
    for poly in G.polys(region):
        for rg in G.rings_of(poly):
            ring = G.LineString(np.vstack([rg, rg[:1]]))
            corners = []
            for i in range(len(rg)):
                v1, v2 = rg[i] - rg[i - 1], rg[(i + 1) % len(rg)] - rg[i]
                l1, l2 = np.hypot(*v1), np.hypot(*v2)
                if l1 > 1e-9 and l2 > 1e-9 and float(v1 @ v2) / (l1 * l2) < math.cos(math.radians(25)):
                    corners.append((float(rg[i][0]), float(rg[i][1])))
            n = max(4, int(ring.length / every))
            for k in range(n):
                d = ring.length * (k + 0.5) / n
                p, p2 = ring.interpolate(d), ring.interpolate(min(d + 0.01, ring.length))
                tx, ty = p2.x - p.x, p2.y - p.y
                tl = math.hypot(tx, ty) or 1.0
                nx, ny = ty / tl, -tx / tl                               # one of the normals: make it point OUT of the design
                if region.contains(G.Point(p.x + nx * 0.02, p.y + ny * 0.02)):
                    nx, ny = -nx, -ny
                if corners and min(math.hypot(p.x - cx_, p.y - cy_) for cx_, cy_ in corners) < 0.1:
                    continue                                     # a corner's wall is two walls meeting: judged along the edges
                if region.boundary.distance(G.Point(p.x - nx * 0.15, p.y - ny * 0.15)) < 0.14:
                    continue                                     # the line would meet another wall (an acute corner, a thin stroke)
                t = np.linspace(-0.2, 0.2, 401)
                xs_, ys_ = p.x + nx * t, p.y + ny * t
                fw, uw = prof(Fw, xs_, ys_), prof(Uf, xs_, ys_)
                se = float(S(np.array([p.x]), np.array([p.y]))[0])
                for zl in np.linspace(se - 0.85 * s, se - 0.1 * s, levels):
                    # the pocket wall: wood (fw >= z) starts at t_f going outward; the plug (uw <= z) ends at t_p
                    iw = np.nonzero((fw >= zl) & (t > -0.15))[0]
                    ip = np.nonzero((uw <= zl) & (t < 0.15))[0]
                    if not len(iw) or not len(ip):
                        continue
                    t_f, t_p = t[iw[0]], t[ip[-1]]
                    g = (t_f - t_p) * math.cos(math.atan(tan))            # horizontal air -> square to the slanted walls
                    gaps.append(g)
                    rows.append(dict(x=round(p.x, 4), y=round(p.y, 4), z=round(float(zl), 4), wall_gap_in=round(float(g), 4)))
    G_ = np.asarray(gaps) if gaps else np.zeros(1)
    return dict(seat_in=round(c_star, 4), seat_theory_in=round(c_theory, 4), seat_error_in=round(c_star - c_theory, 4),
                samples=len(gaps), wall_gap_max_in=round(float(G_.max()), 4), wall_gap_mean_in=round(float(np.mean(np.abs(G_))), 4),
                wall_gap_min_in=round(float(G_.min()), 4), rows=rows, underside=U, ok=ok)


def proof_from_segs(cozy, doc, op_id, res=0.004):
    """the seat proof from the toolpaths themselves (no G-code needed): the board = the curve (ideal) then the pocket's flats + V; the
    plug = its conjugate top (ideal) then its flats + V; seated, the wall gaps along the outline"""
    from . import workspace as W
    pl = W.plan(cozy, doc)
    progs = {q["id"]: (s, q) for s in pl["setups"] for q in s["programs"]}
    fs_, fq = progs[f"{op_id}/main"]
    cur = fq["curved"]
    hf = _halves_for(fq, fs_)
    ms_, mq = progs[f"{op_id}/plug_v"]
    hm = _halves_for(mq, ms_)
    reg = hf.region
    x0, y0, x1, y1 = reg.bounds
    rect_f = (x0 - 0.4, y0 - 0.4, x1 + 0.4, y1 + 0.4)
    L = cur["layout"]
    rect_m = (L["x0"] - 0.05, L["y0"] - 0.05, L["x0"] + L["w"] + 0.05, L["y0"] + L["h"] + 0.05)
    segs_f = [(build(q, fs_)[0], q["tool"]) for q in (progs.get(f"{op_id}/flat", (None, None))[1], fq) if q]
    segs_m = [(build(q, ms_)[0], q["tool"]) for q in (progs.get(f"{op_id}/plug_flat", (None, None))[1], mq) if q]
    ff = woods_from_segs(segs_f, rect_f, res, start=hf.surf)
    mf = woods_from_segs(segs_m, rect_m, res, start=hm.surf)
    out = seat(ff, mf, cur, reg, hf.surf, hf.tan)
    out.update(female=ff, male=mf, cur=cur, half_f=hf, half_m=hm)
    return out


def proof_from_programs(cozy, doc, op_id, res=0.004):
    """the same from the WRITTEN, checked programs (state files): the board after S-blank, the plug after S-plug (before its cut-out)"""
    from . import workspace as W
    pl = W.plan(cozy, doc)
    st = W.load_state(cozy, doc)
    progs = {q["id"]: (s, q) for s in pl["setups"] for q in s["programs"]}
    fs_, fq = progs[f"{op_id}/main"]
    ms_, mq = progs[f"{op_id}/plug_v"]
    cur = fq["curved"]
    hf = _halves_for(fq, fs_)
    hm = _halves_for(mq, ms_)

    def files(setup, upto):
        out = []
        for q in setup["programs"]:
            rec = st.get(q["id"]) or {}
            if not rec.get("pass") or not rec.get("file") or not os.path.exists(rec["file"]):
                raise RuntimeError(f"{q['id']} is not generated + green yet - Generate first")
            out.append(rec["file"])
            if q["id"] == upto:
                return out
        return out
    reg = hf.region
    x0, y0, x1, y1 = reg.bounds
    L = cur["layout"]
    ff = woods(files(fs_, f"{op_id}/main"), (x0 - 0.4, y0 - 0.4, x1 + 0.4, y1 + 0.4), res)
    mf = woods(files(ms_, f"{op_id}/plug_v"), (L["x0"] - 0.05, L["y0"] - 0.05, L["x0"] + L["w"] + 0.05, L["y0"] + L["h"] + 0.05), res)
    out = seat(ff, mf, cur, reg, hf.surf, hf.tan)
    out.update(female=ff, male=mf, cur=cur, half_f=hf, half_m=hm)
    return out


def pictures(proof, out_dir, title):
    """the two halves' simulated wood + the seated cross-section through the design's middle -> PNGs"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    os.makedirs(out_dir, exist_ok=True)
    paths = {}

    def shade(fld):
        S = fld.S.astype(float)
        gy, gx = np.gradient(S, fld.res)
        sh = np.clip(0.55 + 0.45 * (-gx - gy) / np.sqrt(1 + gx ** 2 + gy ** 2), 0, 1)
        return sh

    for key, fld, col, ttl in (("female", proof["female"], (0.85, 0.70, 0.45), "BOARD (pocket in the curve)"),
                               ("male", proof["male"], (0.45, 0.30, 0.18), "PLUG (carved on the conjugate top)")):
        sh = shade(fld)
        rgb = np.stack([col[0] * sh + 0.08, col[1] * sh + 0.06, col[2] * sh + 0.04], -1)
        fig, ax = plt.subplots(figsize=(6, 6 * max(0.35, fld.ny / max(fld.nx, 1))))
        ax.imshow(np.clip(rgb, 0, 1), origin="lower", extent=(fld.xs[0], fld.xs[-1], fld.ys[0], fld.ys[-1]))
        ax.set_title(f"{title} - {ttl}", fontsize=9)
        ax.set_xlabel("X (in, G54)")
        fig.tight_layout()
        p = os.path.join(out_dir, f"{key}.png")
        fig.savefig(p, dpi=110, facecolor="white")
        plt.close(fig)
        paths[key] = p
    ff = proof["female"]
    jm = ff.ny // 2
    U = proof["underside"]
    fig, ax = plt.subplots(figsize=(8, 3.2))
    ax.fill_between(ff.xs, ff.S[jm].astype(float), ff.S[jm].min() - 0.15, color=(0.85, 0.70, 0.45), label="board")
    uu = np.where(proof["ok"][jm], U[jm], np.nan)
    ax.fill_between(ff.xs, uu, np.nanmax(uu) + 0.05 if np.isfinite(uu).any() else 0, color=(0.45, 0.30, 0.18), alpha=0.85, label="plug (seated)")
    ax.plot(ff.xs, proof["half_f"].surf(ff.xs, np.full_like(ff.xs, ff.ys[jm])), "k--", lw=0.8, label="the curve (re-surface line)")
    ax.set_title(f"{title} - seated, section at Y {ff.ys[jm]:.2f}: wall gap max {proof['wall_gap_max_in']:.4f} in, "
                 f"seat {proof['seat_error_in']:+.4f} in vs theory", fontsize=9)
    ax.set_xlabel("X (in)")
    ax.set_ylabel("Z (in)")
    ax.legend(fontsize=7, loc="lower right")
    fig.tight_layout()
    p = os.path.join(out_dir, "seated_section.png")
    fig.savefig(p, dpi=110, facecolor="white")
    plt.close(fig)
    paths["section"] = p
    return paths
