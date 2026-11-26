"""Plan, elevation and section drawings of a Bois D'Arc Design building (10-20) -> SVG + PDF + PNG + a line JSON for the shop drawings.

Every view is built as 2D linework in MODEL INCHES (lines, polylines, filled polygons, arcs, texts, dimensions - each with a layer
name), then drawn by matplotlib at a true architectural scale on letter or 11x17 landscape: 1/4" = 1'-0" when it fits, else 1/8",
else 1/16". Black lines on white, labels black, text 10 pt and up at the printed size. The same linework is saved as JSON (with the
view's frame: h / v axes in model space and the origin) so the shop-drawing session can place it on its own sheet.

Readings (Joe to confirm):
  door swing   'in' = the leaf swings to the wall's INSIDE (the left of the wall going start -> end, model.frame n); 'left' / 'right'
               = the hinge side as seen standing on the side the door swings TOWARD, facing the door. So for an in-swing door the
               hinge is at the +u end (toward the wall's end) for in-left and at the -u end for in-right; for an out-swing door the
               hinge is at the -u end for out-left and the +u end for out-right. The leaf is drawn open 90 deg, pivoting on the inside
               (in) or outside (out) finish face, with its swing arc (radius = the door's unit width).
  elevations   front = standing at the front (y-min) looking toward +y (x to the right); back = looking toward -y; left = standing at
               the x-min side looking toward +x (so the front is on the RIGHT of the drawing); right = looking toward -x.
  sections     axis='x': the cut plane is PERPENDICULAR to x (the plane x = at), looking toward +x - the same way as the left
               elevation (h = -y, the front on the right); axis='y': the plane y = at, looking toward +y like the front elevation
               (h = x). Default `at` = the middle of the footprint.
  plan         cut `cut` inches above the level (48 in), looking down (h = x, v = y).

Hidden lines come from FreeCAD TechDraw.projectEx (runs headless); the projection frame TechDraw picks is calibrated once per
direction on a test box, so the 2D results land in our (h, v) frame."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import json
import math
import os
import re

from . import model as M
from . import geometry as G

PAPERS = {"letter": (11.0, 8.5), "tabloid": (17.0, 11.0)}
SCALE_TEXT = {48.0: '1/4" = 1\'-0"', 96.0: '1/8" = 1\'-0"', 192.0: '1/16" = 1\'-0"'}
CANDIDATES = (("letter", 48.0), ("tabloid", 48.0), ("tabloid", 96.0), ("tabloid", 192.0))   # k = model inches per paper inch
MARGIN = 0.4                       # paper inches
TB_H = 0.95                        # title block strip
EXT_GAP, EXT_OVER, TICK = 0.06, 0.06, 0.05
T1, T2 = 0.6, 0.95                 # dimension tiers (paper inches out from the outside of the framing)
TEXT = 10                          # the smallest text, points at the printed size
EPS_CUT = 0.001                    # sections slice this far past the plane (toward the far side)

# fills: grey levels as matplotlib colour strings; lines are always black
STYLE = {
    "finish": dict(fill="white"),
    "sheathing": dict(fill="0.45"),
    "framing": dict(fill="0.85", hatch=45.0),
    "insulation": dict(fill="white", hatch=-45.0),
    "structure": dict(fill="0.9", hatch=45.0, cross=True),
    "roofing": dict(fill="0.2"),
    "member": dict(fill="0.92", xbox=True),
    "opening": dict(fill="white"),
    "glass": dict(fill="0.75"),
    "builtin": dict(fill="white"),
    "other": dict(fill="white"),
}


# ------------------------------------------------------------------------------------------------ small helpers


def FI(v):
    """model.feet_inches, with the 0 inches written out under a foot and a fraction (3'-0 1/2", not 3'-1/2")"""
    s = M.feet_inches(v)
    m = re.search(r"'-(\d+/\d+)\"$", s)
    return s[:m.start()] + "'-0 " + m.group(1) + '"' if m else s


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def _today(date=None):
    if date:
        return date
    return _RD.job_date()


def _safe(s):
    return re.sub(r'[\\/:*?"<>|]+', "-", s).strip()


def _r(v):
    return round(float(v), 4)


def _pt(p):
    return [_r(p[0]), _r(p[1])]


def _fc():
    from .. import fc
    FreeCAD = fc.load()
    import Part
    return FreeCAD, Part


def _elements(b, framed):
    """the building's elements; framed falls back to unframed (and built-ins are left out) while framing.py / builtins.py are missing"""
    notes = []
    try:
        return G.elements(b, framed=framed), framed, notes
    except ImportError as e:
        notes.append(f"{e} - drawn without it")
    if framed:
        try:
            return G.elements(b, framed=False), False, notes
        except ImportError as e:
            notes.append(str(e))
    bb = dict(b, builtins=[])
    return G.elements(bb, framed=False), False, notes


def _shapes(els):
    out = []
    for el in els:
        try:
            out.append(G.to_part(el))
        except Exception:
            out.append(None)
    return out


def _poly_from(pts):
    from shapely.geometry import Polygon
    if len(pts) < 3:
        return None
    p = Polygon(pts)
    if not p.is_valid:
        p = p.buffer(0)
    return p if p.area > 1e-6 else None


def _slice(sh, normal, d, to2d):
    """the solid cut by the plane normal . p = d -> shapely (multi)polygon in the view's 2D (even-odd: inner rings are holes)"""
    FreeCAD, _ = _fc()
    try:
        wires = sh.slice(FreeCAD.Vector(*normal), float(d))
    except Exception:
        return None
    g = None
    for w in wires:
        p = _poly_from([to2d(v.Point) for v in w.OrderedVertexes])
        if p is None:
            continue
        g = p if g is None else g.symmetric_difference(p)
    return g


def _proj_union(sh, to2d):
    """the shape's outline seen along the view (the union of its faces projected) -> shapely"""
    from shapely.ops import unary_union
    polys = []
    for f in sh.Faces:
        p = _poly_from([to2d(v.Point) for v in f.OuterWire.OrderedVertexes])
        if p is not None and p.area > 1e-4:
            polys.append(p)
    return unary_union(polys) if polys else None


def _polys(g):
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    return [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]


def _hatch(g, spacing, angle):
    """parallel hatch lines (in phase across neighbouring polygons) clipped to g -> [[p0, p1], ..]"""
    from shapely import affinity
    from shapely.geometry import MultiLineString
    if g is None or g.is_empty:
        return []
    rg = affinity.rotate(g, -angle, origin=(0, 0))
    x0, y0, x1, y1 = rg.bounds
    j0, j1 = math.floor(y0 / spacing), math.ceil(y1 / spacing)
    if j1 - j0 > 3000:
        return []
    ml = MultiLineString([((x0 - 1, j * spacing), (x1 + 1, j * spacing)) for j in range(j0, j1 + 1)])
    inter = affinity.rotate(rg.intersection(ml), angle, origin=(0, 0))
    out = []
    for ln in getattr(inter, "geoms", [inter]):
        if ln.geom_type == "LineString" and ln.length > 1e-6:
            c = list(ln.coords)
            out.append([c[0], c[-1]])
    return out


# ------------------------------------------------------------------------------------------------ hidden-line projection (TechDraw)

_CAL = {}
TECHDRAW = {"ok": None, "error": None}


def _calibrate(d):
    """TechDraw.projectEx's 2D frame for an axis direction: (X, Y) world axes so 2D (px, py) = (P . X, P . Y)"""
    key = tuple(round(c, 6) for c in d)
    if key in _CAL:
        return _CAL[key]
    FreeCAD, Part = _fc()
    import TechDraw
    V = FreeCAD.Vector
    bx = Part.makeBox(1, 2, 3, V(10, 20, 30))
    r = TechDraw.projectEx(bx, V(*d))
    got = set()
    for comp in r[:5]:
        if comp is None or comp.isNull():
            continue
        for e in comp.Edges:
            for v in e.Vertexes:
                got.add((round(v.Point.x, 3), round(v.Point.y, 3)))
    corners = [(10 + i, 20 + 2 * j, 30 + 3 * k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    axes = [a for a in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)) if abs(_dot(a, d)) < 1e-9]
    for X in axes:
        for Y in axes:
            if _dot(X, Y) != 0:
                continue
            pred = {(round(_dot(c, X), 3), round(_dot(c, Y), 3)) for c in corners}
            if pred == got:
                _CAL[key] = (X, Y)
                return X, Y
    raise RuntimeError(f"could not calibrate TechDraw's projection frame for {d}")


def _project(shapes, look, H, Vv):
    """visible edges looking along `look` (hidden lines removed) -> [[(h, v), ..], ..]"""
    FreeCAD, Part = _fc()
    shapes = [s for s in shapes if s is not None and not s.isNull()]
    if not shapes:
        return []
    d = tuple(-c for c in look)                     # TechDraw's direction points toward the viewer
    comp = Part.makeCompound(shapes)
    out = []
    try:
        import TechDraw
        X, Y = _calibrate(d)
        r = TechDraw.projectEx(comp, FreeCAD.Vector(*d))
        TECHDRAW["ok"] = True
        for c in (r[0], r[1], r[3]):                # visible sharp, smooth and outline edges
            if c is None or c.isNull():
                continue
            for e in c.Edges:
                if e.Length < 1e-4:
                    continue
                if e.Curve.TypeId == "Part::GeomLine":
                    pts = [e.Vertexes[0].Point, e.Vertexes[-1].Point]
                else:
                    pts = e.discretize(Number=24)
                line = []
                for p in pts:
                    P = [p.x * X[i] + p.y * Y[i] for i in range(3)]
                    line.append((_dot(P, H), _dot(P, Vv)))
                out.append(line)
        return out
    except Exception as ex:                         # no TechDraw: every edge, no hidden-line removal
        TECHDRAW["ok"] = False
        TECHDRAW["error"] = str(ex)
        for e in comp.Edges:
            pts = [e.Vertexes[0].Point, e.Vertexes[-1].Point] if len(e.Vertexes) > 1 else e.discretize(Number=24)
            out.append([(_dot(p, H), _dot(p, Vv)) for p in pts])
        return out


# ------------------------------------------------------------------------------------------------ the 2D drawing


class Drawing:
    """2D linework in model inches; k = model inches per paper inch (the scale)"""

    def __init__(self, kind, title, frame, k):
        self.kind, self.title, self.frame, self.k = kind, title, frame, k
        self.items = []
        self.meta = {}

    def line(self, p0, p1, layer, lw=0.35, ls="-", z=3):
        self.items.append(dict(type="line", layer=layer, pts=[_pt(p0), _pt(p1)], lw=lw, ls=ls, z=z))

    def poly(self, pts, layer, closed=False, lw=0.35, ls="-", z=3):
        self.items.append(dict(type="polyline", layer=layer, pts=[_pt(p) for p in pts], closed=closed, lw=lw, ls=ls, z=z))

    def shape(self, g, layer, fill=None, lw=0.5, z=2, edge=True):
        from shapely.geometry.polygon import orient
        for p in _polys(g):
            p = orient(p, 1.0)
            rings = [[_pt(c) for c in list(p.exterior.coords)[:-1]]] + [[_pt(c) for c in list(i.coords)[:-1]] for i in p.interiors]
            self.items.append(dict(type="polygon", layer=layer, rings=rings, fill=fill, lw=lw if edge else 0.0, z=z))

    def outline(self, g, layer, lw=0.9, ls="-", z=4):
        for p in _polys(g):
            self.poly(list(p.exterior.coords), layer, closed=True, lw=lw, ls=ls, z=z)
            for i in p.interiors:
                self.poly(list(i.coords), layer, closed=True, lw=lw, ls=ls, z=z)

    def arc(self, c, r, a0, a1, layer, lw=0.3, ls="-", z=3):
        """counter-clockwise from a0 to a1 (degrees)"""
        self.items.append(dict(type="arc", layer=layer, center=_pt(c), r=_r(r), a0=_r(a0), a1=_r(a1), lw=lw, ls=ls, z=z))

    def text(self, at, s, layer="text", size=TEXT, ha="center", va="center", rot=0.0, weight="normal", tag=None, z=6):
        it = dict(type="text", layer=layer, at=_pt(at), text=s, size=max(TEXT, size), ha=ha, va=va, rot=_r(rot), weight=weight, z=z)
        if tag:
            it["tag"] = tag
        self.items.append(it)

    def dim(self, p0, p1, nrm, off, layer="dim", text=None, gap=None, size=TEXT):
        """a dimension between p0 and p1, its line `off` model inches out along the unit normal `nrm` (architectural ticks)"""
        k = self.k
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        L = math.hypot(dx, dy)
        if L < 1e-6:
            return
        gap = EXT_GAP * k if gap is None else gap
        n = nrm
        a0 = (p0[0] + n[0] * off, p0[1] + n[1] * off)
        a1 = (p1[0] + n[0] * off, p1[1] + n[1] * off)
        ext = [[_pt((p[0] + n[0] * gap, p[1] + n[1] * gap)), _pt((p[0] + n[0] * (off + EXT_OVER * k), p[1] + n[1] * (off + EXT_OVER * k)))]
               for p in (p0, p1)]
        ux, uy = dx / L, dy / L
        if ux < -1e-9 or (abs(ux) <= 1e-9 and uy < 0):
            ux, uy = -ux, -uy
        lx, ly = -uy, ux                                   # "above" the line as it reads
        mid = ((a0[0] + a1[0]) / 2, (a0[1] + a1[1]) / 2)
        t_at = (mid[0] + lx * 0.035 * k, mid[1] + ly * 0.035 * k)
        rot = math.degrees(math.atan2(uy, ux))
        self.items.append(dict(type="dim", layer=layer, p0=_pt(p0), p1=_pt(p1), a0=_pt(a0), a1=_pt(a1), ext=ext,
                               text=text if text is not None else FI(L), text_at=_pt(t_at), rot=_r(rot), value=_r(L),
                               size=size, tick=_r(TICK * k), z=5))

    # ---- extents (texts estimated at their printed size)

    def _text_box(self, it):
        k = self.k
        lines = it["text"].split("\n")
        w = max(len(s) for s in lines) * it["size"] * 0.56 / 72 * k
        h = len(lines) * it["size"] * 1.25 / 72 * k
        if it.get("tag"):
            w, h = w + 0.12 * k, h + 0.12 * k
        if abs(abs(it["rot"]) - 90) < 1:
            w, h = h, w
        x, y = it["at"]
        hx = {"left": (0, w), "right": (-w, 0)}.get(it["ha"], (-w / 2, w / 2))
        vy = {"bottom": (0, h), "baseline": (0, h), "top": (-h, 0)}.get(it["va"], (-h / 2, h / 2))
        if it["type"] == "dim":
            hx, vy = (-w / 2, w / 2), (-h / 2, h / 2)
        return x + hx[0], y + vy[0], x + hx[1], y + vy[1]

    def extents(self):
        xs, ys = [], []
        for it in self.items:
            t = it["type"]
            if t in ("line", "polyline"):
                pts = it["pts"]
            elif t == "polygon":
                pts = it["rings"][0]
            elif t == "arc":
                c, r = it["center"], it["r"]
                pts = [(c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a)))
                       for a in [it["a0"] + (it["a1"] - it["a0"]) * i / 8 for i in range(9)]] + [c]
            elif t == "text":
                x0, y0, x1, y1 = self._text_box(it)
                pts = [(x0, y0), (x1, y1)]
            elif t == "dim":
                x0, y0, x1, y1 = self._text_box(dict(it, at=it["text_at"], ha="center", va="center"))
                pts = [it["a0"], it["a1"], (x0, y0), (x1, y1)] + [p for e in it["ext"] for p in e]
            else:
                continue
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
        if not xs:
            return (0.0, 0.0, 1.0, 1.0)
        return (min(xs), min(ys), max(xs), max(ys))

    def to_json(self, paper=None, scale_text=None):
        return dict(schema=1, kind=self.kind, title=self.title, units="in", frame=self.frame, k=self.k,
                    scale=scale_text or SCALE_TEXT.get(self.k, f"1:{self.k:g}"), paper=paper, extents=[_r(v) for v in self.extents()],
                    meta=self.meta, items=self.items)


def lines_json(view, path=None):
    """a view's 2D linework (a views.* result dict or a Drawing) as the JSON dict the shop-drawing session places; written to `path`"""
    if isinstance(view, Drawing):
        data = view.to_json()
    elif isinstance(view, dict) and view.get("json") and os.path.exists(view["json"]):
        with open(view["json"], encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = view
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
    return data


# ------------------------------------------------------------------------------------------------ the page (matplotlib)


def _area(paper):
    W, H = PAPERS[paper]
    x0, y0 = MARGIN + 0.15, MARGIN + TB_H + 0.15
    return W, H, x0, y0, W - x0 - MARGIN - 0.15, H - y0 - MARGIN - 0.15


def _fits(D, paper):
    _, _, _, _, aw, ah = _area(paper)
    x0, y0, x1, y1 = D.extents()
    return (x1 - x0) / D.k <= aw and (y1 - y0) / D.k <= ah


def _choose(builders, paper=None, scale=None):
    """the first (paper, k) - letter 1/4", 11x17 1/4", 11x17 1/8", 11x17 1/16" - every view fits; -> (paper, k, drawings)"""
    cands = [(p, k) for p, k in CANDIDATES if (paper is None or p == paper) and (scale is None or k == scale)]
    if not cands:
        cands = [(paper or "tabloid", float(scale or 96.0))]
    last = None
    for p, k in cands:
        ds = [bld(k) for bld in builders]
        last = (p, k, ds)
        if all(_fits(D, p) for D in ds):
            return last
    return last


def _figure(D, paper, info):
    from matplotlib.figure import Figure
    from matplotlib.patches import Arc, PathPatch, Rectangle
    from matplotlib.path import Path
    W, H, ax0, ay0, aw, ah = _area(paper)
    fig = Figure(figsize=(W, H))
    fig.patch.set_facecolor("white")
    # ---- the sheet: border + title block, in paper inches
    pg = fig.add_axes([0, 0, 1, 1])
    pg.set_xlim(0, W)
    pg.set_ylim(0, H)
    pg.axis("off")
    pg.add_patch(Rectangle((MARGIN, MARGIN), W - 2 * MARGIN, H - 2 * MARGIN, fill=False, ec="black", lw=1.2))
    pg.plot([MARGIN, W - MARGIN], [MARGIN + TB_H] * 2, color="black", lw=1.0)
    cells = [(0.36, info["building"], "Bois D'Arc Design BIM"), (0.28, info["title"], info.get("subtitle", "")), (0.14, "Scale", info["scale"]),
             (0.11, "Date", info["date"]), (0.11, "Sheet", info.get("sheet", "1 of 1"))]
    x = MARGIN
    tw = W - 2 * MARGIN
    for i, (fr, top, bot) in enumerate(cells):
        cw = fr * tw
        if i:
            pg.plot([x, x], [MARGIN, MARGIN + TB_H], color="black", lw=0.8)
        big = i < 2
        pg.text(x + 0.12, MARGIN + TB_H * 0.64, top, fontsize=14 if big else 10, weight="bold" if big else "normal", color="black",
                va="center", ha="left")
        pg.text(x + 0.12, MARGIN + TB_H * 0.27, bot, fontsize=11 if not big else 10, color="black", va="center", ha="left")
        x += cw
    # ---- the drawing at scale
    ax = fig.add_axes([ax0 / W, ay0 / H, aw / W, ah / H])
    ax.axis("off")
    k = D.k
    ex0, ey0, ex1, ey1 = D.extents()
    cx, cy = (ex0 + ex1) / 2, (ey0 + ey1) / 2
    ax.set_xlim(cx - aw * k / 2, cx + aw * k / 2)
    ax.set_ylim(cy - ah * k / 2, cy + ah * k / 2)
    for it in sorted(D.items, key=lambda i: i.get("z", 3)):
        t = it["type"]
        z = it.get("z", 3)
        ls = "--" if it.get("ls") == "--" else "-"
        if t in ("line", "polyline"):
            pts = it["pts"] + ([it["pts"][0]] if it.get("closed") else [])
            kw = dict(color="black", lw=it["lw"], zorder=z, solid_capstyle="butt")
            if ls == "--":
                kw["dashes"] = (4, 3)
            ax.plot([p[0] for p in pts], [p[1] for p in pts], **kw)
        elif t == "polygon":
            verts, codes = [], []
            for ring in it["rings"]:
                verts += ring + [ring[0]]
                codes += [Path.MOVETO] + [Path.LINETO] * (len(ring) - 1) + [Path.CLOSEPOLY]
            fill = it.get("fill")
            ax.add_patch(PathPatch(Path(verts, codes), facecolor=fill if fill else "none", edgecolor="black" if it["lw"] > 0 else "none",
                                   lw=it["lw"], zorder=z))
        elif t == "arc":
            ax.add_patch(Arc(it["center"], 2 * it["r"], 2 * it["r"], theta1=it["a0"], theta2=it["a1"], color="black", lw=it["lw"],
                             zorder=z, ls=ls))
        elif t == "text":
            bbox = None
            if it.get("tag") == "circle":
                bbox = dict(boxstyle="circle,pad=0.25", fc="white", ec="black", lw=0.7)
            elif it.get("tag") == "box":
                bbox = dict(boxstyle="square,pad=0.3", fc="white", ec="black", lw=0.7)
            elif it.get("tag") == "white":
                bbox = dict(boxstyle="square,pad=0.1", fc="white", ec="none")
            ax.text(it["at"][0], it["at"][1], it["text"], fontsize=it["size"], ha=it["ha"], va=it["va"], rotation=it["rot"],
                    rotation_mode="anchor", weight=it.get("weight", "normal"), color="black", zorder=z, bbox=bbox, linespacing=1.15)
        elif t == "dim":
            a0, a1 = it["a0"], it["a1"]
            ax.plot([a0[0], a1[0]], [a0[1], a1[1]], color="black", lw=0.35, zorder=z)
            for e in it["ext"]:
                ax.plot([e[0][0], e[1][0]], [e[0][1], e[1][1]], color="black", lw=0.3, zorder=z)
            tk = it["tick"]
            for a in (a0, a1):                             # 45 deg architectural ticks
                ang = math.radians(it["rot"] + 45)
                ax.plot([a[0] - tk * math.cos(ang), a[0] + tk * math.cos(ang)], [a[1] - tk * math.sin(ang), a[1] + tk * math.sin(ang)],
                        color="black", lw=0.9, zorder=z)
            ax.text(it["text_at"][0], it["text_at"][1], it["text"], fontsize=it["size"], ha="center", va="bottom", rotation=it["rot"],
                    rotation_mode="anchor", color="black", zorder=z + 1)
    return fig


def _write(D, paper, out_dir, base, info):
    import matplotlib
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, _safe(base))
    paths = dict(svg=stem + ".svg", pdf=stem + ".pdf", png=stem + ".png", json=stem + ".json")
    with matplotlib.rc_context({"svg.fonttype": "none", "pdf.fonttype": 42}):
        fig = _figure(D, paper, info)
        fig.savefig(paths["png"], dpi=150, facecolor="white")
        fig.savefig(paths["svg"], facecolor="white")
        fig.savefig(paths["pdf"], facecolor="white")
    data = D.to_json(paper, info["scale"])
    data["view_origin"] = D.frame.get("origin")
    lines_json(data, paths["json"])
    return paths


def _info(b, D, date, sheet=None, subtitle=""):
    return dict(building=b["name"], title=D.title, subtitle=subtitle, scale=SCALE_TEXT.get(D.k, f"1:{D.k:g}"), date=_today(date),
                sheet=sheet or "1 of 1")


def _result(D, paper, paths, extra=None):
    out = dict(title=D.title, kind=D.kind, scale=SCALE_TEXT.get(D.k, f"1:{D.k:g}"), k=D.k, paper=paper, items=len(D.items),
               techdraw=TECHDRAW["ok"], **paths)
    out.update(D.meta)
    if extra:
        out.update(extra)
    return out


def _style_of(el):
    kind = el["kind"]
    if kind in ("wall_layer", "gable_infill", "floor_layer"):
        return el.get("layer_kind", "other")
    if kind == "member":
        return "member"
    if kind == "builtin":
        return "builtin"
    if kind == "window_glass":
        return "glass"
    if kind in ("door_frame", "door_leaf", "window_frame"):
        return "opening"
    return "other"


def _fill(D, g, style, layer, lw=0.45):
    st = STYLE.get(style, STYLE["other"])
    D.shape(g, layer, fill=st["fill"], lw=lw, z=2)
    k = D.k
    if "hatch" in st:
        for a, c in _hatch_pairs(g, 0.055 * k, st["hatch"]):
            D.line(a, c, "hatch", lw=0.25, z=2.5)
        if st.get("cross"):
            for a, c in _hatch_pairs(g, 0.11 * k, -st["hatch"]):
                D.line(a, c, "hatch", lw=0.25, z=2.5)
    if st.get("xbox"):
        for p in _polys(g):
            r = list(p.minimum_rotated_rectangle.exterior.coords)
            if len(r) >= 4:
                D.line(r[0], r[2], "hatch", lw=0.25, z=2.5)
                D.line(r[1], r[3], "hatch", lw=0.25, z=2.5)


def _hatch_pairs(g, spacing, angle):
    return [(s[0], s[1]) for s in _hatch(g, spacing, angle)]


# ------------------------------------------------------------------------------------------------ PLAN


def _plan_data(b, L, cut, els, shapes):
    from shapely.ops import unary_union
    z = L["elevation"] + cut
    to2d = (lambda p: (p.x, p.y))
    roofs = {r["id"] for r in b["roofs"] if r["level"] == L["id"]}
    names = {it["id"]: it.get("name", it["id"]) for it in b.get("builtins", [])}
    cuts, walls_g, roof_fp, builtins = [], [], [], {}
    zlo, zhi = L["elevation"] - 1.0, L["elevation"] + L["height"] + 1.0
    for el, sh in zip(els, shapes):
        if sh is None:
            continue
        kind = el["kind"]
        bb = sh.BoundBox
        if kind == "roof_slab":
            if el["of"] in roofs:
                g = _proj_union(sh, to2d)
                if g is not None:
                    roof_fp.append(g)
            continue
        if kind in ("floor_layer", "stair_step", "door_leaf", "window_frame", "window_glass"):
            continue
        if kind == "builtin":
            if bb.ZMax < zlo or bb.ZMin > zhi:
                continue
            ent = builtins.setdefault(el["of"], dict(name=names.get(el["of"], el["name"]), parts=[], cut=False, above=True))
            if bb.ZMin < z < bb.ZMax:
                g = _slice(sh, (0, 0, 1), z, to2d)
                if g is not None:
                    cuts.append(dict(g=g, style="builtin", layer=f"builtin:{el['of']}"))
                    ent["cut"] = True
            fp = _proj_union(sh, to2d)
            if fp is not None:
                ent["parts"].append(fp)
            ent["above"] = ent["above"] and bb.ZMin > z
            continue
        if not (bb.ZMin < z < bb.ZMax):
            continue
        g = _slice(sh, (0, 0, 1), z, to2d)
        if g is None or g.is_empty:
            continue
        style = _style_of(el)
        layer = f"wall:{el.get('layer', el['kind'])}" if kind in ("wall_layer", "gable_infill") else el["kind"]
        cuts.append(dict(g=g, style=style, layer=layer))
        if kind in ("wall_layer", "gable_infill", "member"):
            walls_g.append(g)
    for ent in builtins.values():
        ent["g"] = unary_union(ent["parts"]) if ent["parts"] else None
    return dict(z=z, cuts=cuts, walls=unary_union(walls_g) if walls_g else None, roof=unary_union(roof_fp) if roof_fp else None,
                builtins=builtins)


def _hinge(o):
    """(+1 | -1 end of the opening along u where the hinge is, +1 = swings to the inside)"""
    sw = o.get("swing", "in-left")
    inside = sw.startswith("in")
    left = sw.endswith("left")
    if inside:
        end = 1 if left else -1
    else:
        end = -1 if left else 1
    return end, (1 if inside else -1)


def _plan_compose(b, L, data, k, title, marks):
    from shapely.geometry import Point, Polygon
    D = Drawing("plan", title, dict(h=[1, 0, 0], v=[0, 1, 0], origin=[0.0, 0.0, _r(data["z"])], looking=[0, 0, -1]), k)
    # roof edge above (dashed)
    if data["roof"] is not None:
        for p in _polys(data["roof"]):
            D.poly(list(p.exterior.coords), "roof_above", closed=True, lw=0.35, ls="--", z=1)
    # what the cut plane cuts: each wall layer its own band
    for c in data["cuts"]:
        _fill(D, c["g"], c["style"], c["layer"])
    if data["walls"] is not None:
        D.outline(data["walls"], "wall_outline", lw=0.9, z=4)
    walls = [w for w in b["walls"] if w["level"] == L["id"]]
    # openings
    for w in walls:
        fr = M.frame(b, w)
        spans = M.layer_spans(b, w)
        fi, _ = M.framing_layer(b, w)
        d_out, d_in = spans[0][2], spans[-1][3]
        for o in [o for o in b["openings"] if o["wall"] == w["id"]]:
            s0, s1, z0, z1 = M.opening_rough(b, o)
            tw = (lambda s, d: M.to_world(fr, s, d))
            if o["kind"] == "window":
                cut_through = o["sill"] < data["z"] - L["elevation"] < M.head_height(o)
                ls = "-" if cut_through else "--"
                dm = (spans[fi][2] + spans[fi][3]) / 2
                for d, lw in ((d_out, 0.35), (dm, 0.5), (d_in, 0.35)):
                    D.line(tw(s0, d), tw(s1, d), "window", lw=lw, ls=ls, z=4)
                if cut_through:
                    for s in (s0, s1):
                        D.line(tw(s, d_out), tw(s, d_in), "window", lw=0.35, z=4)
            else:
                W = o["width"]
                end, side = _hinge(o)
                s_h = o["at"] + end * W / 2
                d_face = d_in if side > 0 else d_out
                H = tw(s_h, d_face)
                n = (fr["n"][0] * side, fr["n"][1] * side)                 # the way it swings
                tl = (-fr["u"][0] * end, -fr["u"][1] * end)                # hinge -> latch along the wall
                lt = 1.75
                leaf = [H, (H[0] + n[0] * W, H[1] + n[1] * W), (H[0] + n[0] * W + tl[0] * lt, H[1] + n[1] * W + tl[1] * lt),
                        (H[0] + tl[0] * lt, H[1] + tl[1] * lt)]
                D.shape(Polygon(leaf), "door", fill="white", lw=0.6, z=4)
                a_l = math.degrees(math.atan2(tl[1], tl[0]))
                a_o = math.degrees(math.atan2(n[1], n[0]))
                cr = tl[0] * n[1] - tl[1] * n[0]
                a0, a1 = (a_l, a_o) if cr > 0 else (a_o, a_l)
                if a1 < a0:
                    a1 += 360
                D.arc(H, W, a0, a1, "door", lw=0.3, z=4)
                # the threshold line across the opening
                D.line(tw(s0, d_out), tw(s1, d_out), "door", lw=0.25, z=4)
            # its mark, just outside the wall, off the dimension's extension line
            tag_d = d_out - 0.24 * k if w.get("line", "exterior") == "exterior" else d_in + 0.24 * k
            D.text(tw(o["at"] - o["width"] * 0.3, tag_d), marks.get(o["id"], o["id"]), o["kind"], tag="circle" if o["kind"] == "door" else "box")
    # stairs
    for st in [s for s in b["stairs"] if s["level"] == L["id"]]:
        dx, dy = st["dir"]
        px, py = -dy, dx
        Wd, T, R = st["width"], st["tread"], st["riser"]
        o0 = (st["start"][0] - px * Wd / 2, st["start"][1] - py * Wd / 2)
        P = (lambda a, c: (o0[0] + dx * a + px * c, o0[1] + dy * a + py * c))
        run = st["treads"] * T
        icut = max(1, min(st["treads"], int((data["z"] - L["elevation"]) // R)))
        D.poly([P(0, 0), P(run, 0), P(run, Wd), P(0, Wd)], "stair", closed=True, lw=0.5, z=4)
        for i in range(1, st["treads"]):
            D.line(P(i * T, 0), P(i * T, Wd), "stair", lw=0.3, ls="-" if i <= icut else "--", z=4)
        ac = icut * T
        D.line(P(ac - 0.3 * T, 0), P(ac + 0.3 * T, Wd), "stair_break", lw=0.6, z=4)
        D.poly([P(0.4 * T, Wd / 2), P(run - 0.5 * T, Wd / 2)], "stair", lw=0.4, z=4)
        tip = P(run - 0.2 * T, Wd / 2)
        for sgn in (1, -1):
            D.line(P(run - 0.75 * T, Wd / 2 + sgn * 0.25 * T), tip, "stair", lw=0.4, z=4)
        D.text(P(0.9 * T, Wd / 2 + 0.12 * k), f"UP {st['risers']}R", "stair", ha="left", va="bottom",
               rot=math.degrees(math.atan2(dy, dx)) if abs(dx) >= abs(dy) else 0.0)
    # built-ins: outlines (dashed when they hang above the cut) + name
    for bid, ent in data["builtins"].items():
        if ent["g"] is None:
            continue
        D.outline(ent["g"], f"builtin:{bid}", lw=0.5, ls="--" if ent["above"] else "-", z=3)
        c = ent["g"].representative_point()
        D.text((c.x, c.y), ent["name"], f"builtin:{bid}", tag="white")
    # rooms: name, area, ceiling at the centroid
    for r in [r for r in b["rooms"] if r["level"] == L["id"]]:
        try:
            ri = M.room_info(b, r)
        except ValueError:
            continue
        poly = Polygon(ri["polygon"])
        c = poly.centroid if poly.contains(poly.centroid) else poly.representative_point()
        cx, cy = c.x, c.y
        for be in data["builtins"].values():                  # keep the label off a built-in
            if be["g"] is not None and be["g"].buffer(0.3 * k).contains(Point(cx, cy)):
                cy -= 0.6 * k
        D.text((cx, cy + 0.2 * k), r["name"].upper(), "room", size=12, weight="bold")
        D.text((cx, cy), f"{ri['area_in2'] / 144.0:.1f} sq ft", "room")
        D.text((cx, cy - 0.18 * k), f"Ceiling {ri['ceiling']}", "room")
    # dimensions: a string to each opening's centre on its wall, overall on the front and left (outside of the framing)
    x0, y0, x1, y1 = M.footprint(b, L["id"])
    chain_sides = set()
    for w in walls:
        ops = sorted((o for o in b["openings"] if o["wall"] == w["id"]), key=lambda o: o["at"])
        if not ops:
            continue
        fr = M.frame(b, w)
        spans = M.layer_spans(b, w)
        ext = w.get("line", "exterior") == "exterior"
        if ext:
            nrm = (-fr["n"][0], -fr["n"][1])
            base_gap = -spans[0][2] + EXT_GAP * k
            off = T1 * k
            chain_sides.add((round(nrm[0]), round(nrm[1])))
        else:
            nrm = fr["n"]
            base_gap = spans[-1][3] + EXT_GAP * k
            off = spans[-1][3] + 0.45 * k
        ss = [0.0] + [o["at"] for o in ops] + [fr["L"]]
        for a, c in zip(ss, ss[1:]):
            D.dim(M.to_world(fr, a, 0.0), M.to_world(fr, c, 0.0), nrm, off, gap=base_gap)
    t_out = max((-M.layer_spans(b, w)[0][2] for w in walls if w.get("line", "exterior") == "exterior"), default=0.0)
    for p0, p1, nrm in (((x0, y0), (x1, y0), (0, -1)), ((x0, y0), (x0, y1), (-1, 0))):
        tier = T2 if nrm in chain_sides else T1
        D.dim(p0, p1, nrm, tier * k, gap=t_out + EXT_GAP * k)
    D.meta["cut_height"] = _r(data["z"] - L["elevation"])
    return D


def _view_title(D, title, k, sub=None):
    ex0, ey0, ex1, ey1 = D.extents()
    cx = (ex0 + ex1) / 2
    D.text((cx, ey0 - 0.3 * k), title.upper(), "title", size=14, weight="bold", va="top")
    D.text((cx, ey0 - 0.58 * k), sub or SCALE_TEXT.get(k, f"1:{k:g}"), "title", va="top")


def plan(b, level=None, out_dir=None, cut=48.0, framed=False, name=None, date=None, paper=None, scale=None, _els=None):
    """floor plan of a level cut `cut` in above it -> {svg, pdf, png, json, title, scale, ...}"""
    out_dir = out_dir or os.getcwd()
    L = M.level(b, level)
    els, framed_used, notes = _els or _elements(b, framed)
    shapes = _shapes(els)
    data = _plan_data(b, L, cut, els, shapes)
    title = f"{L['name']} plan"
    from .schedules import marks
    mk = marks(b)

    def build(k):
        D = _plan_compose(b, L, data, k, title, mk)
        _view_title(D, title, k)
        return D
    paper, k, (D,) = _choose([build], paper, scale)
    base = f"{_today(date)} {name}" if name else f"{_today(date)} {b['name']} {L['name']} Plan"
    paths = _write(D, paper, out_dir, base, _info(b, D, date, subtitle=f"cut {FI(cut)} above the floor"))
    return _result(D, paper, paths, dict(framed=framed_used, notes=notes))


# ------------------------------------------------------------------------------------------------ ELEVATIONS

SIDES = {"front": dict(look=(0, 1, 0), H=(1, 0, 0)), "back": dict(look=(0, -1, 0), H=(-1, 0, 0)),
         "left": dict(look=(1, 0, 0), H=(0, -1, 0)), "right": dict(look=(-1, 0, 0), H=(0, 1, 0))}


def _levels_and_plates(b):
    out = []
    for L in b["levels"]:
        out.append((L["elevation"], L["name"]))
        ws = [w for w in b["walls"] if w["level"] == L["id"]]
        if ws:
            out.append((L["elevation"] + max(w["height"] for w in ws), f"Top of plate {L['name']}" if len(b["levels"]) > 1 else "Top of plate"))
    return out


def _level_markers(D, h_left, marks):
    k = D.k
    for z, nm in marks:
        a, c = h_left - 1.75 * k, h_left - 0.15 * k
        D.line((a, z), (c, z), "level", lw=0.5, z=4)
        D.arc((a, z), 0.06 * k, 0, 360, "level", lw=0.5, z=4)
        D.shape(_wedge(a, z, 0.06 * k), "level", fill="black", lw=0.0, z=4)
        D.text((a + 0.12 * k, z + 0.04 * k), nm, "level", ha="left", va="bottom")
        D.text((a + 0.12 * k, z - 0.04 * k), FI(z), "level", ha="left", va="top")


def _wedge(x, y, r):
    from shapely.geometry import Polygon
    pts = [(x, y)] + [(x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a))) for a in range(0, 91, 10)] + [(x, y)]
    pts2 = [(x, y)] + [(x + r * math.cos(math.radians(a)), y + r * math.sin(math.radians(a))) for a in range(180, 271, 10)] + [(x, y)]
    return Polygon(pts).union(Polygon(pts2))


def _top_label(b, z, cut=False):
    """what a measured roof top is: the ridge (gable / hip, model.ridge_height), the top of a shed (its high eave, which sits
    above model.ridge_height by the overhang's rise) or, in a section that misses both, the roof at the cut"""
    for r in b["roofs"]:
        if r["kind"] in ("gable", "hip") and abs(M.ridge_height(b, r) - z) < 0.05:
            return "Ridge"
    if b["roofs"] and all(r["kind"] == "shed" for r in b["roofs"]) and not cut:
        return "Top of roof"
    if cut and any(r["kind"] == "shed" for r in b["roofs"]):
        return "Top of roof"
    return "Roof at the cut" if cut else "Top of roof"


def _elev_data(b, side, els, shapes):
    from shapely.ops import unary_union
    sd = SIDES[side]
    look, H, Vv = sd["look"], sd["H"], (0, 0, 1)
    use = [(el, sh) for el, sh in zip(els, shapes) if sh is not None and el["kind"] != "member"]
    lines = _project([sh for _, sh in use], look, H, Vv)
    to2d = (lambda p: (p.x * H[0] + p.y * H[1] + p.z * H[2], p.z))
    prof, roof = [], []
    for el, sh in use:
        g = _proj_union(sh, to2d)
        if g is None:
            continue
        prof.append(g)
        if el["kind"] == "roof_slab":
            roof.append(g)
    zmin = min(sh.BoundBox.ZMin for _, sh in use)
    ops = []
    for o in b["openings"]:
        w = M.find(b, "walls", o["wall"])
        fr = M.frame(b, w)
        outward = (-fr["n"][0], -fr["n"][1], 0.0)
        if _dot(outward, look) > -0.5:
            continue
        L = M.level(b, w["level"])
        d_out = M.layer_spans(b, w)[0][2]
        zb = L["elevation"] + o["sill"]
        pts = []
        for s, zz in ((o["at"] - o["width"] / 2, zb), (o["at"] + o["width"] / 2, zb), (o["at"] + o["width"] / 2, zb + o["height"]),
                      (o["at"] - o["width"] / 2, zb + o["height"])):
            x, y = M.to_world(fr, s, d_out)
            pts.append((x * H[0] + y * H[1], zz))
        ops.append(dict(o=o, pts=pts))
    return dict(lines=lines, profile=unary_union(prof) if prof else None, roof=unary_union(roof) if roof else None, zmin=zmin, ops=ops,
                H=H, look=look)


def _elev_compose(b, side, data, k, title, marks):
    sd = data
    D = Drawing("elevation", title, dict(h=list(sd["H"]), v=[0, 0, 1], origin=[0.0, 0.0, 0.0], looking=list(sd["look"]), side=side), k)
    for ln in sd["lines"]:
        D.poly(ln, "visible", lw=0.35, z=3)
    if sd["roof"] is not None:
        D.outline(sd["roof"], "roof", lw=0.7, z=4)
    if sd["profile"] is not None:
        D.outline(sd["profile"], "profile", lw=1.0, z=4)
        ph0, _, ph1, _ = sd["profile"].bounds
    else:
        ph0, ph1 = 0.0, 100.0
    for op in sd["ops"]:
        o = op["o"]
        D.poly(op["pts"], o["kind"], closed=True, lw=0.5, z=4)
        cx = sum(p[0] for p in op["pts"]) / 4
        cy = sum(p[1] for p in op["pts"]) / 4
        D.text((cx, cy), marks.get(o["id"], o["id"]), o["kind"], tag="circle" if o["kind"] == "door" else "box")
    zg = sd["zmin"]
    D.line((ph0 - 0.5 * k, zg), (ph1 + 0.5 * k, zg), "ground", lw=1.6, z=5)
    for i in range(int((ph1 - ph0 + 1.0 * k) / (0.12 * k)) + 1):
        x = ph0 - 0.5 * k + i * 0.12 * k
        if x + 0.08 * k > ph1 + 0.5 * k:
            break
        D.line((x, zg), (x + 0.08 * k, zg - 0.08 * k), "ground", lw=0.3, z=5)
    D.text((ph1 + 0.5 * k, zg - 0.14 * k), "Ground line (bottom of floor framing)", "ground", ha="right", va="top")
    _level_markers(D, ph0, _levels_and_plates(b))
    if sd["roof"] is not None:
        L = b["levels"][0]
        ztop = sd["roof"].bounds[3]
        lab = _top_label(b, ztop)
        D.dim((ph1, L["elevation"]), (ph1, ztop), (1, 0), 0.55 * k, text=f"{lab} {FI(ztop - L['elevation'])}", gap=0.12 * k)
        D.meta["ridge_height"] = _r(ztop - L["elevation"])
        D.meta["ridge_label"] = lab
    D.meta["openings"] = [op["o"]["id"] for op in sd["ops"]]
    return D


def elevation(b, side="front", out_dir=None, name=None, date=None, paper=None, scale=None, _els=None):
    """a hidden-line elevation of the whole building from front / back / left / right -> {svg, pdf, png, json, ...}"""
    if side not in SIDES:
        raise ValueError(f"side {side!r}: front, back, left or right")
    out_dir = out_dir or os.getcwd()
    els, _, notes = _els or _elements(b, False)
    data = _elev_data(b, side, els, _shapes(els))
    title = f"{side.title()} elevation"
    from .schedules import marks
    mk = marks(b)

    def build(k):
        D = _elev_compose(b, side, data, k, title, mk)
        _view_title(D, title, k)
        return D
    paper, k, (D,) = _choose([build], paper, scale)
    base = f"{_today(date)} {name}" if name else f"{_today(date)} {b['name']} {side.title()} Elevation"
    paths = _write(D, paper, out_dir, base, _info(b, D, date))
    return _result(D, paper, paths, dict(side=side, notes=notes))


# ------------------------------------------------------------------------------------------------ SECTIONS


def _section_frame(b, axis, at):
    if axis not in ("x", "y"):
        raise ValueError("axis: 'x' (the cut plane x = at, looking toward +x) or 'y' (the plane y = at, looking toward +y)")
    lv = b["levels"][0]["id"]
    x0, y0, x1, y1 = M.footprint(b, lv)
    if axis == "x":
        at = (x0 + x1) / 2 if at is None else M.length(at)
        return dict(normal=(1, 0, 0), look=(1, 0, 0), H=(0, -1, 0), at=at, fp=sorted((-y0, -y1)),
                    xy=(lambda h, at=at: (at, -h)))
    at = (y0 + y1) / 2 if at is None else M.length(at)
    return dict(normal=(0, 1, 0), look=(0, 1, 0), H=(1, 0, 0), at=at, fp=sorted((x0, x1)), xy=(lambda h, at=at: (h, at)))


def _roof_bands(b, r, g, sf, skip_framing=False):
    """a roof slab's cut split into its layers (roofing / sheathing / rafters), each a band parallel to the slope"""
    from shapely.geometry import Polygon
    rf = M.roof_frame(b, r)
    lays = b["roof_types"][r["type"]]["layers"]            # top -> bottom
    cos = math.cos(rf["theta"])
    h0, _, h1, _ = g.bounds
    hs = sorted({h0 - 1, h1 + 1} | {h0 + (h1 - h0) * i / 40 for i in range(41)} |
                {c[0] for p in _polys(g) for c in p.exterior.coords})
    zu = [M.roof_underside(b, r, *sf["xy"](h), rf=rf) for h in hs]
    out = []
    c = 0.0
    for i, lay in enumerate(reversed(lays)):                # bottom up
        t = lay["thickness"] / cos
        lo = c - (5.0 if i == 0 else 0.0)
        hi = c + t + (5.0 if i == len(lays) - 1 else 0.0)
        c += t
        strip = Polygon([(h, z + lo) for h, z in zip(hs, zu)] + [(h, z + hi) for h, z in reversed(list(zip(hs, zu)))])
        if not strip.is_valid:
            strip = strip.buffer(0)
        band = g.intersection(strip)
        if band.is_empty:
            continue
        kind = "roofing" if i == len(lays) - 1 and lay["kind"] == "finish" else lay["kind"]
        if skip_framing and lay["kind"] == "framing":
            continue
        out.append((band, kind, f"roof:{lay['name']}"))
    return out


def _section_data(b, axis, at, els, shapes):
    from shapely.ops import unary_union
    FreeCAD, Part = _fc()
    sf = _section_frame(b, axis, at)
    nrm, H, look, at = sf["normal"], sf["H"], sf["look"], sf["at"]
    ax = 0 if axis == "x" else 1
    to2d = (lambda p: (p.x * H[0] + p.y * H[1], p.z))
    member_of = {el["of"] for el in els if el["kind"] == "member"}
    cuts, roof_cut, all_cut = [], [], []
    beyond = []
    lo = [min(sh.BoundBox.XMin for sh in shapes if sh), min(sh.BoundBox.YMin for sh in shapes if sh),
          min(sh.BoundBox.ZMin for sh in shapes if sh)]
    hi = [max(sh.BoundBox.XMax for sh in shapes if sh), max(sh.BoundBox.YMax for sh in shapes if sh),
          max(sh.BoundBox.ZMax for sh in shapes if sh)]
    blo = [c - 10 for c in lo]
    bsz = [hi[i] - lo[i] + 20 for i in range(3)]
    blo[ax] = at
    bsz[ax] = max(1.0, hi[ax] + 10 - at)
    half = Part.makeBox(bsz[0], bsz[1], bsz[2], FreeCAD.Vector(*blo))
    for el, sh in zip(els, shapes):
        if sh is None:
            continue
        bb = sh.BoundBox
        mn, mx = (bb.XMin, bb.XMax) if ax == 0 else (bb.YMin, bb.YMax)
        if mx <= at + 1e-6:
            continue                                         # all in front of the cut: not seen
        if mn < at + EPS_CUT < mx:
            g = _slice(sh, nrm, at + EPS_CUT, to2d)           # just past the plane: a face lying ON it (a ridge plumb cut) still cuts
            if g is not None and not g.is_empty:
                all_cut.append(g)
                if el["kind"] == "roof_slab":
                    r = M.find(b, "roofs", el["of"])
                    roof_cut.append(g)
                    for band, kind, layer in _roof_bands(b, r, g, sf, skip_framing=r["id"] in member_of):
                        cuts.append(dict(g=band, style=kind, layer=layer))
                elif el["kind"] == "floor_layer" and el.get("layer_kind") == "framing" and el["of"] in member_of:
                    pass                                      # framed: the joists are drawn as members
                else:
                    layer = (f"wall:{el['layer']}" if el["kind"] in ("wall_layer", "gable_infill") else
                             f"floor:{el['layer']}" if el["kind"] == "floor_layer" else el["kind"])
                    cuts.append(dict(g=g, style=_style_of(el), layer=layer))
        try:
            part = sh if mn >= at else sh.common(half)
            if part is not None and not part.isNull() and part.Volume > 1e-6:
                beyond.append(part)
        except Exception:
            pass
    lines = _project(beyond, look, H, (0, 0, 1))
    return dict(sf=sf, cuts=cuts, roof=unary_union(roof_cut) if roof_cut else None, all=unary_union(all_cut) if all_cut else None,
                lines=lines)


def _pitch_text(p):
    from ..units import frac
    return frac(p, 8).replace("-", " ")


def _section_compose(b, data, k, title):
    sf = data["sf"]
    D = Drawing("section", title, dict(h=list(sf["H"]), v=[0, 0, 1], origin=[0.0, 0.0, 0.0], looking=list(sf["look"]),
                                        plane=dict(normal=list(sf["normal"]), at=_r(sf["at"]))), k)
    for ln in data["lines"]:
        D.poly(ln, "beyond", lw=0.25, z=1)
    for c in data["cuts"]:
        _fill(D, c["g"], c["style"], c["layer"], lw=0.4)
    if data["all"] is not None:
        D.outline(data["all"], "cut_outline", lw=0.9, z=4)
        ch0, cz0, ch1, cz1 = data["all"].bounds
    else:
        ch0, cz0, ch1, cz1 = sf["fp"][0], 0.0, sf["fp"][1], 100.0
    hf0, hf1 = sf["fp"]
    L = b["levels"][0]
    _level_markers(D, ch0, _levels_and_plates(b))
    # the plate height and the ridge, measured from the level, stacked on the right
    ws = [w for w in b["walls"] if w["level"] == L["id"]]
    if ws:
        plate = L["elevation"] + max(w["height"] for w in ws)
        D.dim((ch1, L["elevation"]), (ch1, plate), (1, 0), 0.5 * k, text=f"Plate {FI(plate - L['elevation'])}", gap=0.1 * k)
        D.meta["plate_height"] = _r(plate - L["elevation"])
    if data["roof"] is not None:
        rh0, rz0, rh1, rz1 = data["roof"].bounds
        lab = _top_label(b, rz1, cut=True)
        D.dim((ch1, L["elevation"]), (ch1, rz1), (1, 0), 0.95 * k, text=f"{lab} {FI(rz1 - L['elevation'])}", gap=0.1 * k)
        D.meta["ridge_height"] = _r(rz1 - L["elevation"])
        D.meta["ridge_label"] = lab
        # overhangs past the outside of the framing
        D.meta["overhangs"] = []
        ohs = [(e, t, sg) for e, t, sg in ((hf0, rh0, -1), (hf1, rh1, 1)) if abs(t - e) >= 0.5]
        for n_oh, (edge, tip, sgn) in enumerate(ohs):
            band = [p for p in _polys(data["roof"]) if (p.bounds[0] <= tip + 0.01 if sgn < 0 else p.bounds[2] >= tip - 0.01)]
            ze = min(p.bounds[1] for p in band) if band else rz0
            D.dim((tip, ze), (edge, ze), (0, -1), 0.3 * k, gap=0.04 * k)
            if n_oh == 0:                                   # one label on the left (the dims on the right side stay clear)
                D.text((tip + sgn * 0.1 * k, ze - 0.3 * k), "Overhang" + (" (typ.)" if len(ohs) > 1 else ""), "dim",
                       ha="left" if sgn > 0 else "right", va="center")
            D.meta["overhangs"].append(_r(abs(tip - edge)))
        # pitch on a slope the cut crosses
        for r in [r for r in b["roofs"] if r["level"] == L["id"]][:1]:
            rf = M.roof_frame(b, r)
            hp = hf0 + 0.28 * (hf1 - hf0)
            z1 = M.roof_underside(b, r, *sf["xy"](hp), rf=rf)
            z2 = M.roof_underside(b, r, *sf["xy"](hp + 1.0), rf=rf)
            m = z2 - z1
            if abs(m) < 1e-6:
                continue
            ztop = z1 + rf["vT"]
            Lh = 0.45 * k
            sg = 1 if m > 0 else -1
            Bz = ztop + 0.3 * k
            B = (hp, Bz)
            P1 = (hp + sg * Lh, Bz)
            P2 = (hp + sg * Lh, Bz + abs(m) * Lh)
            D.poly([B, P1, P2, B], "pitch", closed=True, lw=0.5, z=5)
            D.text(((B[0] + P1[0]) / 2, Bz - 0.03 * k), "12", "pitch", va="top")
            D.text((P1[0] + sg * 0.05 * k, (P1[1] + P2[1]) / 2), _pitch_text(r["pitch"]), "pitch", ha="left" if sg > 0 else "right")
            D.text((hp - sg * 0.08 * k, Bz + 0.2 * k), f"{_pitch_text(r['pitch'])}/12 pitch", "pitch", ha="right" if sg > 0 else "left",
                   va="bottom")
            D.meta["pitch"] = f"{_pitch_text(r['pitch'])}/12"
    D.meta["at"] = _r(sf["at"])
    return D


def section(b, out_dir=None, axis="x", at=None, level=None, framed=False, name=None, date=None, paper=None, scale=None, _els=None,
            label="A"):
    """a vertical cut through the building -> {svg, pdf, png, json, ridge_height, plate_height, pitch, overhangs, ...}

    axis='x': the cut plane is perpendicular to x (x = at), looking toward +x; axis='y': the plane y = at, looking toward +y"""
    out_dir = out_dir or os.getcwd()
    els, framed_used, notes = _els or _elements(b, framed)
    data = _section_data(b, axis, at, els, _shapes(els))
    sf = data["sf"]
    title = f"Section {label}-{label}"
    sub = f"cut at {axis} = {FI(sf['at'])}, looking toward +{axis}"

    def build(k):
        D = _section_compose(b, data, k, title)
        _view_title(D, title, k, f"{SCALE_TEXT.get(k, '')}   {sub}")
        return D
    paper, k, (D,) = _choose([build], paper, scale)
    base = f"{_today(date)} {name}" if name else f"{_today(date)} {b['name']} Section {label}-{label}"
    paths = _write(D, paper, out_dir, base, _info(b, D, date, subtitle=sub))
    return _result(D, paper, paths, dict(axis=axis, framed=framed_used, notes=notes))


# ------------------------------------------------------------------------------------------------ the sheet set


def sheet(b, out_dir=None, date=None, framed=False, paper=None, scale=None, name=None):
    """one PDF: each level's plan + 4 elevations + section A-A (one page each, one paper and scale for all) -> {pdf, pages, ...}"""
    from matplotlib.backends.backend_pdf import PdfPages
    import matplotlib
    from .schedules import marks
    out_dir = out_dir or os.getcwd()
    os.makedirs(out_dir, exist_ok=True)
    mk = marks(b)
    els_u = _elements(b, False)
    shp_u = _shapes(els_u[0])
    els_f = _elements(b, framed) if framed else els_u
    shp_f = _shapes(els_f[0]) if framed else shp_u
    builders, subs = [], []
    for L in b["levels"]:
        if not any(w["level"] == L["id"] for w in b["walls"]):
            continue
        pd = _plan_data(b, L, 48.0, els_f[0], shp_f)
        t = f"{L['name']} plan"
        builders.append(lambda k, L=L, pd=pd, t=t: _titled(_plan_compose(b, L, pd, k, t, mk), t, k))
        subs.append(f"cut {FI(48.0)} above the floor")
    for side in ("front", "right", "back", "left"):
        ed = _elev_data(b, side, els_u[0], shp_u)
        t = f"{side.title()} elevation"
        builders.append(lambda k, side=side, ed=ed, t=t: _titled(_elev_compose(b, side, ed, k, t, mk), t, k))
        subs.append("")
    sd = _section_data(b, "x", None, els_f[0], shp_f)
    sub = f"cut at x = {FI(sd['sf']['at'])}, looking toward +x"
    builders.append(lambda k: _titled(_section_compose(b, sd, k, "Section A-A"), "Section A-A", k, f"{SCALE_TEXT.get(k, '')}   {sub}"))
    subs.append(sub)
    paper, k, ds = _choose(builders, paper, scale)
    path = os.path.join(out_dir, _safe(f"{_today(date)} {name or b['name'] + ' Drawings'}") + ".pdf")
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        with PdfPages(path) as pdf:
            for i, (D, sub) in enumerate(zip(ds, subs)):
                fig = _figure(D, paper, _info(b, D, date, sheet=f"{i + 1} of {len(ds)}", subtitle=sub))
                pdf.savefig(fig, facecolor="white")
    return dict(pdf=path, pages=[D.title for D in ds], paper=paper, scale=SCALE_TEXT.get(k, f"1:{k:g}"), k=k, techdraw=TECHDRAW["ok"],
                drawings=[D.to_json(paper) for D in ds])


def _titled(D, title, k, sub=None):
    _view_title(D, title, k, sub)
    return D
