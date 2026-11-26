# COZY CAD COPY of /path/to/workspace\Claude\designs\grain\ncgen.py (sha256 9a1983f6dadd2a33, 10-17-2026). The original is never edited; changes here are marked "COZY".
"""Shared direct-Masso G-code writer + independent 2.5D heightfield audit (Rowan 10-10-26), lifted from wardrobe_cam.py
# 10-11-26: MASSO G4 P is MILLISECONDS (research cozycheck/research). Was "G4 P8." (= 8 ms); now P2000 = 2 s on top of the controller's own 6 s spin-up wait.
(R02 door method). Used by the chair joinery generator and future flat jobs. One tool per program; comments sanitized
(no nesting - CAMotics/Masso trap 10-10); FIRST RUN = air pass then pine.
Set ncgen.JOB = "<job title>" before building programs. Tools: TOOLS dict (Joe's catalog R2 ids)."""
import math
import numpy as np
from shapely.geometry import box as sbox, Polygon, Point
from shapely.ops import unary_union
from shapely import affinity
from ..post.masso import comment as nc_comment, MassoPost      # COZY: the post owns the sanitizer, header and trailer
from ..libs.shop import Shop
POST = MassoPost(Shop().machine())
JOB = "OUR COZY SHOP"
TOOLS_ORIGINAL = {   # T#: (shop id, vendor model, description, dia, flute, rpm)
    1: ("SHOP-010", "SpeTool W02012 SPXL", "1/2 compression, 3 in flute", 0.5, 3.0, 15000),
    2: ("SHOP-026", "EANOSIC E218", "1/4 upcut, 1 in flute", 0.25, 1.0, 18000),
    4: ("SHOP-005", "SpeTool W04006", "1/8 downcut, 1/2 in flute", 0.125, 0.5, 18000),
    5: ("SHOP-044", "EANOSIC E104", "1/4 compression, 1 in flute", 0.25, 1.0, 18000),
    6: ("SHOP-127", "Genmitsu 3.175 mm flat (40-pc set)", "1/8 flat, 1/8 shank, 17 mm flute", 0.125, 0.669, 18000),
    10: ("SHOP-MF", "Amana 45804", "1/2 x 14 deg dovetail - MATCHFIT", 0.5, 0.5, 16000),   # 10-12 leaf MATCHFIT; heightfield sees it as a 1/2 flat column
}
TOOLS = Shop().ncgen_tools()       # COZY: tool numbers + geometry come from the tool library (numbers owned by the library)
SAFE = 0.75
RAPID_IPM = 200.0

class Prog:
    def __init__(self, name, title, area, tool, datum, setup, runs, dom, part, thick, holddown=None):
        """dom = (x0,y0,x1,y1) audit domain; part = shapely polygon of the part (or blank) top face; thick = part depth below Z0."""
        self.name, self.title, self.area, self.tool, self.datum, self.setup, self.runs = name, title, area, tool, datum, setup, runs
        self.dom, self.part, self.thick = dom, part, thick
        self.holddown = list(holddown or [])   # F03: screw/clamp keep-outs on the blank (blank coords: x, y, r, floor)
        self.allow = []          # (shapely region, min z allowed)  - inside the part; outside the part air is allowed to -thick-0.03
        self.must = []           # (shapely region, z that must be reached)
        self.floor = -(thick + 0.03)
        self.moves = []; self.pos = [0.0, 0.0, SAFE]; self.feed = 60.0
        sid, model, desc, dia, flute, rpm = TOOLS[tool]; self.r = dia / 2
        self.lines = POST.header(JOB, name, title, area, tool, TOOLS[tool], datum, setup, runs, SAFE)   # COZY: the Masso post

    def _emit(self, g, x=None, y=None, z=None, f=None):
        s = g
        for k, v in (("X", x), ("Y", y), ("Z", z)):
            if v is not None:
                s += f" {k}{v:.4f}"; self.pos["XYZ".index(k)] = v
        if f: s += f" F{f:.1f}"; self.feed = f
        self.lines.append(s); self.moves.append((g, *self.pos, self.feed))

    def rapid_to(self, x, y): self._emit("G0", z=SAFE); self._emit("G0", x=x, y=y)
    def down(self, z, f): self._emit("G1", z=z, f=f)
    def line(self, x, y, f=None): self._emit("G1", x=x, y=y, f=f)
    def up(self): self._emit("G0", z=SAFE)

    def levels(self, depth, step):
        z, out = 0.0, []
        while z < depth - 1e-9: z = min(z + step, depth); out.append(z)
        return out

    def slot(self, x0, y0, x1, y1, depth, step, feed, plunge):
        """Bit-width slot along a centreline, back and forth, multi-depth."""
        for z in self.levels(depth, step):
            self.rapid_to(x0, y0); self._emit("G0", z=0.05); self.down(-z, plunge); self.line(x1, y1, feed); self.line(x0, y0)
        self.up()

    def loop(self, pts, depth, step, feed, plunge, lead=None, tabs=None):
        """Closed tool-centre path (already offset), multi-depth. lead = an air point to plunge at. tabs = (z_top, [(x,y,half_len)])."""
        for z in self.levels(depth, step):
            sx, sy = lead or pts[0]
            self.rapid_to(sx, sy); self._emit("G0", z=0.05); self.down(-z, plunge)
            if lead: self.line(*pts[0], feed)
            for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                if tabs and -z < tabs[0] - 1e-9:
                    for (tx, ty, hl) in sorted(tabs[1], key=lambda t: (t[0] - ax) ** 2 + (t[1] - ay) ** 2):
                        ln = math.hypot(bx - ax, by - ay)
                        if ln < 1e-9: continue
                        ux, uy = (bx - ax) / ln, (by - ay) / ln; s_ = (tx - ax) * ux + (ty - ay) * uy
                        off = abs(-(tx - ax) * uy + (ty - ay) * ux)
                        if off > 1e-6 or s_ - hl < 0 or s_ + hl > ln: continue
                        self.line(ax + ux * (s_ - hl), ay + uy * (s_ - hl), feed); self._emit("G1", z=tabs[0])
                        self.line(ax + ux * (s_ + hl), ay + uy * (s_ + hl)); self._emit("G1", z=-z)
                self.line(bx, by, feed)
        self.up()

    def loop_arc(self, pts, depth, step, feed, plunge, tab_top, tabs_s, hl):
        """closed tool-centre path, multi-depth, with TABS placed by ARC LENGTH (works on outlines made of many tiny segments):
        while a pass is below tab_top, the tool rides up to tab_top for |s - s_tab| < hl (10-11: small carved parts had no tabs)"""
        P = list(pts) + [pts[0]]; seg = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(P, P[1:])]
        cum = [0.0]
        for L_ in seg: cum.append(cum[-1] + L_)
        ivs = sorted((max(0.0, s - hl), min(cum[-1], s + hl)) for s in tabs_s)
        intab = lambda s: any(a - 1e-9 <= s <= b + 1e-9 for a, b in ivs)
        for z in self.levels(depth, step):
            low = -z < tab_top - 1e-9
            self.rapid_to(*P[0]); self._emit("G0", z=0.05); self.down(-z, plunge); cur = -z
            for i, ((ax, ay), (bx, by)) in enumerate(zip(P, P[1:])):
                s0, s1 = cum[i], cum[i + 1]; cuts = [s0] + [v for a, b in ivs for v in (a, b) if s0 < v < s1] + [s1]
                cuts = sorted(set(cuts))
                for u, v in zip(cuts, cuts[1:]):
                    want = tab_top if (low and intab((u + v) / 2)) else -z
                    if abs(want - cur) > 1e-9: self._emit("G1", z=want, f=plunge if want < cur else None); cur = want
                    t = (v - s0) / (s1 - s0) if s1 > s0 else 1.0
                    self.line(ax + (bx - ax) * t, ay + (by - ay) * t, feed)
            if abs(cur + z) > 1e-9: self._emit("G1", z=-z)
        self.up()

    def helix(self, cx, cy, dia, depth, feed, pitch=0.04):
        rr = dia / 2 - self.r
        self.rapid_to(cx + rr, cy); self._emit("G0", z=0.05); self.down(0.0, 20)
        z, n = 0.0, 24
        while z < depth - 1e-9:
            z1 = min(z + pitch, depth)
            for k in range(1, n + 1):
                a = 2 * math.pi * k / n
                self._emit("G1", x=cx + rr * math.cos(a), y=cy + rr * math.sin(a), z=-(z + (z1 - z) * k / n), f=feed if k == 1 else None)
            z = z1
        for k in range(1, n + 1):
            a = 2 * math.pi * k / n; self._emit("G1", x=cx + rr * math.cos(a), y=cy + rr * math.sin(a))
        self._emit("G1", x=cx, y=cy); self.up()

    def done(self):
        return "\n".join(self.lines + POST.trailer(SAFE)) + "\n"     # COZY: the Masso post


def offset_path(poly, r):
    """Tool-centre path around the OUTSIDE of a rectilinear polygon: mitred offset (sharp outer corners, r fillets inside)."""
    off = poly.buffer(r, join_style=2, mitre_limit=10)
    c = list(off.exterior.coords)[:-1]
    if Polygon(c + [c[0]]).exterior.is_ccw: c = c[::-1]                     # climb on the outside (clockwise)
    return [(round(x, 5), round(y, 5)) for x, y in c]


# ======================================================= independent audit: 2.5D heightfield of every cutting move
RES = 0.015
# COZY (Dory K01, S2-2): deepest single straight plunge (in) per tool - CozyCheck PECK_MAX
PECK_MAX = {1: 0.30, 2: 0.25, 5: 0.20, 7: 0.20, 8: 0.15, 9: 0.10}
# COZY (Dory K04, S2-2): the 47.5 x 47.5 in cutting area (CozyCheck TRAVEL) - a cut outside it is refused
TRAVEL = (0.0, 0.0, 47.5, 47.5)
# COZY (Dory K05, S2-2): stand-in collet-nut protrusion above the flute (the app's HOLDER stick_extra)
NUT_EXTRA = 0.25
def raster(poly, X, Y):
    from shapely import contains_xy
    return contains_xy(poly, X, Y)

def audit(pr):
    x0, y0, x1, y1 = pr.dom
    xs = np.arange(x0, x1 + RES, RES); ys = np.arange(y0, y1 + RES, RES); X, Y = np.meshgrid(xs, ys)
    inpart = raster(pr.part, X, Y)
    allow = np.where(inpart, 0.0, pr.floor)                         # inside the part nothing below the top unless a feature allows it
    for rg, zmin in pr.allow:
        m = raster(rg.buffer(0.012), X, Y) & inpart; allow[m] = np.minimum(allow[m], zmin - 0.004)
    if getattr(pr, "tabs", None):                                    # cut-out: the kerf ring is waste; spoilboard floor applies
        pass
    cut = np.full(X.shape, 9.0)
    max_plunge = 0.0
    # sample every feed move every RES/2 and stamp the flat end
    for i in range(1, len(pr.moves)):
        g, xa, ya, za, _ = pr.moves[i - 1]; g2, xb, yb, zb, _ = pr.moves[i]
        if g2 != "G1": continue
        # COZY (Dory K01, S2-2): straight plunge deeper than peck limit refused by name
        if abs(xb - xa) < 1e-9 and abs(yb - ya) < 1e-9 and zb < za - 1e-9:
            surf = np.where(cut < 9.0, cut, 0.0)
            pi0 = max(0, int((xb - pr.r - x0) / RES)); pi1 = min(len(xs), int((xb + pr.r - x0) / RES) + 2)
            pj0 = max(0, int((yb - pr.r - y0) / RES)); pj1 = min(len(ys), int((yb + pr.r - y0) / RES) + 2)
            psub = (X[pj0:pj1, pi0:pi1] - xb) ** 2 + (Y[pj0:pj1, pi0:pi1] - yb) ** 2 <= pr.r ** 2
            if psub.any():
                max_plunge = max(max_plunge, float(surf[pj0:pj1, pi0:pi1][psub].max()) - zb)
        n = max(1, int(math.hypot(xb - xa, yb - ya, zb - za) / (RES / 2)))
        for k in range(n + 1):
            px, py, pz = xa + (xb - xa) * k / n, ya + (yb - ya) * k / n, za + (zb - za) * k / n
            if pz > 0.0: continue
            i0 = max(0, int((px - pr.r - x0) / RES)); i1 = min(len(xs), int((px + pr.r - x0) / RES) + 2)
            j0 = max(0, int((py - pr.r - y0) / RES)); j1 = min(len(ys), int((py + pr.r - y0) / RES) + 2)
            sub = (X[j0:j1, i0:i1] - px) ** 2 + (Y[j0:j1, i0:i1] - py) ** 2 <= pr.r ** 2
            blk = cut[j0:j1, i0:i1]; blk[sub] = np.minimum(blk[sub], pz)
    gouge = (cut < allow - 0.004)
    rep = dict(name=pr.name, gouge=int(gouge.sum()))
    if rep["gouge"]:
        j, i = np.argwhere(gouge)[0]; rep["gouge_at"] = [round(float(xs[i]), 3), round(float(ys[j]), 3), round(float(cut[j, i]), 4), round(float(allow[j, i]), 4)]
    unc = 0; tot = 0
    for rg, zt in pr.must:
        m = raster(rg, X, Y); tot += int(m.sum()); u = m & (cut > zt); unc += int(u.sum())
        if u.any() and "uncut_at" not in rep:
            j, i = np.argwhere(u)[0]; rep["uncut_at"] = [round(float(xs[i]), 3), round(float(ys[j]), 3), round(float(cut[j, i]), 4), zt]
    rep["uncut"] = unc; rep["checked"] = tot
    # COZY (Dory K06, S2-2): name the uncut-in-pocket fault, not just report a count
    rep["fails"] = []
    if unc:
        _ux, _uy, _uc, _uz = rep.get("uncut_at", [float("nan")] * 4)
        rep["fails"].append(f"{int(unc)} cells left uncut inside the pocket at X {_ux} Y {_uy} "
                            f"(floor Z {_uz}, tool reached {_uc}) - the path does not clear the pocket")
    zmin = min(m[3] for m in pr.moves); rep["zmin"] = round(zmin, 4)
    rep["flute_ok"] = bool(-zmin <= TOOLS[pr.tool][4] + 1e-6)
    # COZY (Dory K05, S2-2): ER20 collet nut bottom sits flute + 0.25 below tip
    try:
        from ..vector import bits as _B
        _shape = _B.bit(pr.tool).get("shape")
    except Exception:
        _shape = None
    holder_strike = bool(_shape not in ("v", "tapered_ball", "dovetail") and -zmin > TOOLS[pr.tool][4] + NUT_EXTRA + 1e-6)
    rep["holder_strike"] = holder_strike
    if holder_strike:
        rep["fails"].append(f"the collet nut reaches {(-zmin) - (TOOLS[pr.tool][4] + NUT_EXTRA):.3f} into the wood at Z {zmin:.4f} "
                            f"(T{pr.tool} flute {TOOLS[pr.tool][4]}, nut stands {NUT_EXTRA} above it) - a longer bit or less depth")
    t = 0.0
    for a, b in zip(pr.moves, pr.moves[1:]):
        d = math.dist(a[1:4], b[1:4]); t += d / (RAPID_IPM if b[0] == "G0" else max(b[4], 1.0))
    rep["minutes"] = round(t, 1)
    # COZY (K02): rapid below stock top Z0 refused by name
    rapid = 0
    for a, b in zip(pr.moves, pr.moves[1:]):
        if b[0] != "G0": continue
        if abs(b[1] - a[1]) + abs(b[2] - a[2]) < 1e-9 and b[3] >= a[3]: continue
        if min(b[3], a[3]) < 0.0: rapid += 1
    rep["rapid_into_wood"] = rapid
    if rapid:
        rep["fails"].append(f"{rapid} rapid move(s) below the stock top (Z0) into wood")
    # COZY (Dory K01, S2-2): straight plunge check
    peck = PECK_MAX.get(pr.tool, 0.3)
    rep["plunge_in"] = round(max_plunge, 4)
    if max_plunge > peck + 0.005:
        rep["fails"].append(f"a straight plunge {max_plunge:.3f} in into wood - T{pr.tool} limit {peck}")
    # COZY (Dory K04, S2-2): 47.5 x 47.5 travel check (in machine coordinates: program XY + g54_at)
    gx, gy = getattr(pr, "g54_at", (0.0, 0.0))
    mvx = [m[1] + gx for m in pr.moves]; mvy = [m[2] + gy for m in pr.moves]
    travel_fail = None
    if mvx and (min(mvx) < TRAVEL[0] - 1e-6 or min(mvy) < TRAVEL[1] - 1e-6
                or max(mvx) > TRAVEL[2] + 1e-6 or max(mvy) > TRAVEL[3] + 1e-6):
        travel_fail = ("outside the 47.5 x 47.5 travel: "
                       f"X {min(mvx):.3f}..{max(mvx):.3f}  Y {min(mvy):.3f}..{max(mvy):.3f}")
        rep["fails"].append(travel_fail)
    # COZY (Dory F03): hold-down keep-outs on the blank
    hd = []
    for k in getattr(pr, "holddown", None) or []:
        try:
            kx, ky, kr = float(k["x"]), float(k["y"]), float(k.get("r", 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if kr <= 0.0:
            continue
        kfloor = float(k.get("floor", 0.0))
        m = ((X - kx) ** 2 + (Y - ky) ** 2 <= kr ** 2) & (cut < kfloor - 1e-6)
        n = int(m.sum())
        if n:
            hd.append(f"{k.get('name', 'hold-down')} at ({kx:g}, {ky:g}) ({n} points)")
    if hd:
        rep["holddown"] = hd
        rep["fails"].append("cuts through hold-down: " + "; ".join(hd))
    rep["pass"] = (rep["gouge"] == 0 and rep["uncut"] == 0 and rep["flute_ok"] and tot > 0
                   and rapid == 0 and max_plunge <= peck + 0.005
                   and travel_fail is None and not holder_strike and not hd)
    return rep


