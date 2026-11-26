"""Text -> vectors (M3). OUTLINE text from any TrueType/OpenType font on the machine (fontTools reads the glyph outlines; curves are
flattened to 0.001 in); SINGLE-LINE text is the centre line of a light outline font (the same medial axis the V-carve uses), for
engraving with one pass of a V or ball bit.

The font FILE is part of the result (path + sha256) so the CAM lights go yellow if a machine has a different font file."""
import hashlib
import os

import numpy as np

from . import geom as G

FONT_DIRS = [r"C:\Windows\Fonts", os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
ALIASES = {"arial": "arial.ttf", "arial bold": "arialbd.ttf", "arialbd": "arialbd.ttf", "georgia": "georgia.ttf", "georgia bold": "georgiab.ttf",
           "times": "times.ttf", "times bold": "timesbd.ttf", "rockwell": "ROCK.TTF", "rockwell bold": "ROCKB.TTF", "bookman": "BOOKOS.TTF",
           "bookman bold": "BOOKOSB.TTF", "old english": "OLDENGL.TTF", "century": "CENTURY.TTF", "bahnschrift": "bahnschrift.ttf",
           "impact": "impact.ttf", "verdana": "verdana.ttf", "verdana bold": "verdanab.ttf", "script": "SCRIPTBL.TTF", "brush script": "BRUSHSCI.TTF"}
SINGLE_LINE_BASE = "arial"


def font_path(name):
    if os.path.isabs(name) and os.path.exists(name):
        return name
    fn = ALIASES.get(name.lower().strip(), name)
    for d in FONT_DIRS:
        for cand in (fn, fn + ".ttf", fn.lower(), fn.upper()):
            p = os.path.join(d, cand)
            if os.path.exists(p):
                return p
    raise FileNotFoundError(f"font {name!r} is not on this machine (known names: {sorted(ALIASES)})")


def fonts():
    """the fonts we can name (alias -> file present?)"""
    out = {}
    for k in sorted(ALIASES):
        try:
            out[k] = font_path(k)
        except FileNotFoundError:
            out[k] = None
    return out


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()[:16]


class _FlatPen:
    """fontTools pen -> flattened closed contours (font units)"""

    def __init__(self, glyphset, tol):
        self.glyphSet = glyphset
        self.tol = tol
        self.contours = []
        self.cur = []

    def moveTo(self, p):
        self.cur = [p]

    def lineTo(self, p):
        self.cur.append(p)

    def _bez(self, ctrl):
        p0 = np.array(self.cur[-1], float)
        P = [p0] + [np.array(c, float) for c in ctrl]
        L = sum(np.hypot(*(P[k + 1] - P[k])) for k in range(len(P) - 1))
        n = max(2, int(np.ceil(np.sqrt(L / max(self.tol, 1e-9)) * 0.6)) + 1)
        t = np.linspace(0, 1, n)[1:, None]
        if len(P) == 3:
            pts = (1 - t) ** 2 * P[0] + 2 * (1 - t) * t * P[1] + t ** 2 * P[2]
        else:
            pts = (1 - t) ** 3 * P[0] + 3 * (1 - t) ** 2 * t * P[1] + 3 * (1 - t) * t ** 2 * P[2] + t ** 3 * P[3]
        self.cur += [tuple(q) for q in pts]

    def curveTo(self, *pts):
        from fontTools.pens.basePen import decomposeSuperBezierSegment
        if len(pts) <= 3:
            self._bez(pts)
        else:
            for seg in decomposeSuperBezierSegment(pts):
                self._bez(seg)

    def qCurveTo(self, *pts):
        from fontTools.pens.basePen import decomposeQuadraticSegment
        if pts[-1] is None:                                      # a contour of only off-curve points
            pts = pts[:-1]
            mids = [((pts[k][0] + pts[(k + 1) % len(pts)][0]) / 2, (pts[k][1] + pts[(k + 1) % len(pts)][1]) / 2) for k in range(len(pts))]
            self.cur = [mids[-1]]
            for k in range(len(pts)):
                self._bez([pts[k], mids[k]])
            return
        for seg in decomposeQuadraticSegment(pts):
            self._bez(seg)

    def closePath(self):
        if len(self.cur) > 2:
            self.contours.append(self.cur)
        self.cur = []

    endPath = closePath

    def addComponent(self, name, transform):
        from fontTools.pens.transformPen import TransformPen
        self.glyphSet[name].draw(TransformPen(self, transform))


def outline(text, font="arial bold", height=1.0, x=0.0, y=0.0, align="left", spacing=1.0, line_gap=1.0, layer="text", tol=0.001):
    """text -> closed vectors. height = CAP height in inches (the height of 'H'); x, y = the baseline start (align left), centre
    (align center) or end (align right). Several lines with '\\n'. Kerning from the 'kern' table when the font has one."""
    from fontTools.ttLib import TTFont
    path = font_path(font)
    f = TTFont(path, fontNumber=0, lazy=True)
    gs = f.getGlyphSet()
    cmap = f.getBestCmap()
    upm = f["head"].unitsPerEm
    cap = getattr(f["OS/2"], "sCapHeight", 0) or 0
    if not cap:
        pen = _FlatPen(gs, 1)
        gs[cmap[ord("H")]].draw(pen)
        cap = max(p[1] for c in pen.contours for p in c) if pen.contours else upm * 0.7
    s = float(height) / cap
    kern = {}
    if "kern" in f:
        for t in f["kern"].kernTables:
            kern.update(getattr(t, "kernTable", {}))
    hmtx = f["hmtx"]
    vectors = []
    for li, line in enumerate(str(text).split("\n")):
        glyphs = [cmap.get(ord(ch)) or ".notdef" for ch in line]
        xs, cx = [], 0.0
        for k, g in enumerate(glyphs):
            xs.append(cx)
            cx += hmtx[g][0] * spacing
            if k + 1 < len(glyphs):
                cx += kern.get((g, glyphs[k + 1]), 0)
        width = cx * s
        x0 = x - (width / 2 if align == "center" else width if align == "right" else 0.0)
        y0 = y - li * line_gap * (f["hhea"].ascent - f["hhea"].descent) * s
        for g, gx in zip(glyphs, xs):
            pen = _FlatPen(gs, tol / s)
            gs[g].draw(pen)
            for c in pen.contours:
                p = np.asarray(c, float)
                p = np.c_[x0 + (gx + p[:, 0]) * s, y0 + p[:, 1] * s]
                p = G.simplify(p, tol * 0.5)
                if len(p) >= 3:
                    if np.hypot(*(p[0] - p[-1])) < 1e-9:
                        p = p[:-1]
                    vectors.append(dict(layer=layer, closed=True, pts=np.round(p, 6).tolist()))
    f.close()
    return dict(vectors=vectors, font=path, font_sha=_sha(path), cap_height=float(height), bbox=G.bbox(vectors))


def single_line(text, height=1.0, x=0.0, y=0.0, align="left", font=SINGLE_LINE_BASE, layer="text_line"):
    """single-line (centre line) text for engraving: the medial axis of the outline letters, short end spurs trimmed"""
    from .toolpaths import medial_paths
    o = outline(text, font=font, height=height, x=x, y=y, align=align, layer=layer)
    reg = G.regions(o["vectors"])
    vectors = []
    res = max(0.002, height / 250.0)
    for poly in G.polys(reg):
        stroke = 2.0 * poly.area / max(poly.length, 1e-9)       # about the stroke width
        for pth in medial_paths(poly, res):
            if G.length(pth) < 0.6 * stroke and len(pth) < 40:  # a spur into a corner / end
                continue
            p = G.simplify(pth, 0.002)
            if len(p) >= 2:
                vectors.append(dict(layer=layer, closed=False, pts=np.round(p, 6).tolist()))
    return dict(vectors=vectors, font=o["font"], font_sha=o["font_sha"], cap_height=float(height), bbox=G.bbox(vectors) if vectors else o["bbox"])
