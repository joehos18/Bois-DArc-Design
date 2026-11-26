"""Sample floor plans drawn the way an architect's CAD draws them (for the proof and the tests): walls as their outline with clean joins
(the union of the wall rectangles, door gaps cut out), door leaves + 90 deg swing arcs, windows as glass lines inside the wall, dimension
strings with ticks, room names, a title block with the scale, a sheet border, counters and a tub.

  cottage()  40 x 28 ft: living, kitchen / dining, 2 bedrooms, bath, closet  -> to_pdf (1/4" = 1'-0" on a 24 x 18 sheet)
  ranch()    an L-shaped 3-bedroom ranch, 2x6 outside walls                  -> to_dxf (full size, inches)"""
import math

from shapely.geometry import box
from shapely.ops import unary_union

from . import scale as SC

E, I = 6.5, 4.5                       # exterior / interior wall thickness


def _H(x0, x1, y0, t):
    return (x0, y0, x1, y0 + t)


def _V(y0, y1, x0, t):
    return (x0, y0, x0 + t, y1)


def cottage():
    W, D = 480.0, 336.0
    walls = {
        "S": _H(0, W, 0, E), "N": _H(0, W, D - E, E), "Wst": _V(0, D, 0, E), "Est": _V(0, D, W - E, E),
        "A": _H(E, W - E, 180, I), "B": _V(E, 180, 216, I), "C": _V(184.5, D - E, 168, I), "Dw": _V(184.5, D - E, 264, I),
        "F": _V(255.5, D - E, 410, I), "G": _H(410, W - E, 255.5, I),
    }
    openings = [
        # wall, kind, from, to (along the wall's long axis), swing: +1 into +y / +x side
        ("S", "door", 96, 132, +1, "a"), ("Est", "door", 40, 76, -1, "a"),
        ("B", "cased", 60, 132, 0, None), ("A", "door", 100, 132, +1, "a"), ("A", "door", 180, 210, +1, "b"),
        ("A", "door", 300, 332, +1, "a"), ("G", "door", 425, 455, -1, "b"),
        ("S", "window", 30, 78), ("Wst", "window", 60, 108), ("S", "window", 300, 360), ("N", "window", 50, 98),
        ("Wst", "window", 230, 266), ("N", "window", 200, 230), ("N", "window", 320, 368), ("Est", "window", 200, 236),
    ]
    labels = [("LIVING ROOM", 100, 120, 9), ("9'-0\" CLG", 100, 100, 6), ("KITCHEN / DINING", 340, 120, 9), ("BEDROOM 1", 86, 270, 9),
              ("BATH", 216, 270, 9), ("BEDROOM 2", 330, 220, 9), ("CLOSET", 444, 300, 7)]
    furniture = [
        [(380, E), (380, E + 25), (W - E - 0.5, E + 25)],                  # kitchen counter front (open polyline)
        [(W - E - 25, E + 25), (W - E - 25, 120)],
        [(176, D - E - 32), (236, D - E - 32), (236, D - E - 1), (176, D - E - 1), (176, D - E - 32)],     # tub 60 x 31
    ]
    return dict(name="Cozy Cottage", W=W, D=D, walls=walls, openings=openings, labels=labels, furniture=furniture,
                title=["COZY COTTAGE - FLOOR PLAN", "SCALE: 1/4\" = 1'-0\"", "SHEET A-1", "SAMPLE PLAN - OUR COZY SHOP"])


def ranch():
    """an L: main block 56 x 30 ft + a 24 x 14 ft wing on the right front"""
    W, D = 672.0, 360.0
    walls = {
        "S1": _H(0, 504, 0, E), "S2": _H(504, W, -168, E), "Ewing": _V(-168, D, W - E, E), "Nn": _H(0, W, D - E, E),
        "Wst": _V(0, D, 0, E), "Jog": _V(-168, E, 504, E),
        "A": _H(E, W - E, 196, I), "B": _V(E, 196, 300, I), "C": _V(200.5, D - E, 200, I), "Dw": _V(200.5, D - E, 330, I),
        "Ew": _V(200.5, D - E, 470, I), "Wing": _H(504 + E, W - E, 0, I),
    }
    openings = [
        ("S1", "door", 140, 176, +1, "a"), ("Ewing", "door", -120, -84, -1, "a"),
        ("B", "cased", 70, 142, 0, None), ("A", "door", 120, 152, +1, "a"), ("A", "door", 250, 280, +1, "b"), ("A", "door", 380, 412, +1, "a"),
        ("A", "door", 560, 592, +1, "a"), ("Wing", "door", 600, 632, -1, "a"),
        ("S1", "window", 40, 100), ("S1", "window", 330, 390), ("Wst", "window", 60, 120), ("Wst", "window", 250, 298),
        ("Nn", "window", 60, 108), ("Nn", "window", 240, 270), ("Nn", "window", 370, 418), ("Nn", "window", 540, 600),
        ("Ewing", "window", -60, -12), ("S2", "window", 560, 620), ("Ewing", "window", 250, 298),
    ]
    labels = [("FAMILY ROOM", 150, 100, 14), ("KITCHEN", 400, 100, 14), ("OWNER SUITE", 100, 280, 14), ("BATH", 265, 280, 12),
              ("BEDROOM 2", 400, 280, 14), ("BEDROOM 3", 570, 280, 14), ("DEN", 590, -80, 14)]
    return dict(name="Sample Project", W=W, D=D, walls=walls, openings=openings, labels=labels, furniture=[],
                title=["Sample Project - FIRST FLOOR", "SCALE: 1/4\" = 1'-0\"", "A-101"])


def geometry(h):
    """the plan's line work in real inches: wall outline rings, door leaves + arcs, window glass + jambs, dims"""
    rects = {k: box(*v) for k, v in h["walls"].items()}
    U = unary_union(list(rects.values()))
    cuts, leaves, arcs, glass = [], [], [], []
    for o in h["openings"]:
        wk, kind, s0, s1 = o[0], o[1], o[2], o[3]
        x0, y0, x1, y1 = h["walls"][wk]
        horiz = (x1 - x0) >= (y1 - y0)
        if horiz:
            r = box(s0, y0, s1, y1)
        else:
            r = box(x0, s0, x1, s1)
        if kind in ("door", "cased"):
            cuts.append(r)
        if kind == "door":
            sw, hinge = o[4], o[5]
            w = s1 - s0
            if horiz:
                face = y1 if sw > 0 else y0
                hx = s0 if hinge == "a" else s1
                tip = (hx, face + sw * w)
                leaves.append([(hx, face), tip])
                a0 = 90 if sw > 0 else 270
                if hinge == "a":
                    arcs.append((hx, face, w, 0 if sw > 0 else 270, 90 if sw > 0 else 360))
                else:
                    arcs.append((hx, face, w, 90 if sw > 0 else 180, 180 if sw > 0 else 270))
            else:
                face = x1 if sw > 0 else x0
                hy = s0 if hinge == "a" else s1
                leaves.append([(face, hy), (face + sw * w, hy)])
                if hinge == "a":
                    arcs.append((face, hy, w, 0 if sw > 0 else 90, 90 if sw > 0 else 180))
                else:
                    arcs.append((face, hy, w, 270 if sw > 0 else 180, 360 if sw > 0 else 270))
        if kind == "window":
            if horiz:
                m = (y0 + y1) / 2
                glass += [[(s0, m - 0.75), (s1, m - 0.75)], [(s0, m + 0.75), (s1, m + 0.75)], [(s0, y0), (s0, y1)], [(s1, y0), (s1, y1)]]
            else:
                m = (x0 + x1) / 2
                glass += [[(m - 0.75, s0), (m - 0.75, s1)], [(m + 0.75, s0), (m + 0.75, s1)], [(x0, s0), (x1, s0)], [(x0, s1), (x1, s1)]]
    G = U.difference(unary_union(cuts)) if cuts else U
    rings = []
    for p in (G.geoms if hasattr(G, "geoms") else [G]):
        rings.append(list(p.exterior.coords))
        rings += [list(r.coords) for r in p.interiors]
    minx, miny, maxx, maxy = U.bounds
    dims = [((minx, miny - 36), (maxx, miny - 36), SC.show(maxx - minx)), ((minx - 36, miny), (minx - 36, maxy), SC.show(maxy - miny))]
    # a second string: the bottom wall's pieces between its openings' centres... keep it simple: S1 / S pieces to the first door
    sx = sorted({o[2] for o in h["openings"] if o[0] in ("S", "S1")} | {o[3] for o in h["openings"] if o[0] in ("S", "S1")})
    pts = [minx] + sx
    for a, b in zip(pts, pts[1:]):
        if b - a >= 18:
            dims.append(((a, miny - 18), (b, miny - 18), SC.show(b - a)))
    return dict(rings=rings, leaves=leaves, arcs=arcs, glass=glass, dims=dims, bounds=(minx, miny, maxx, maxy))


def to_pdf(h, path, factor=48.0, paper=(24.0, 18.0)):
    """architect-style vector PDF at 1 : factor (48 = 1/4" = 1'-0")"""
    from ..io.pdfvec import optional_pymupdf
    pymupdf = optional_pymupdf("Sample plan PDF")
    g = geometry(h)
    minx, miny, maxx, maxy = g["bounds"]
    PW, PH = paper[0] * 72, paper[1] * 72
    draw_w = paper[0] - 7.5                                      # the drawing area left of the title block
    ox = 1.5 + (draw_w - (maxx - minx) / factor) / 2 - minx / factor
    oy = 1.5 + (paper[1] - 3.0 - (maxy - miny) / factor) / 2 - miny / factor      # paper inches of the real origin

    def P(x, y):
        return pymupdf.Point((ox + x / factor) * 72, PH - (oy + y / factor) * 72)
    doc = pymupdf.open()
    pg = doc.new_page(width=PW, height=PH)
    sh = pg.new_shape()
    for r in g["rings"]:                                         # walls: heavy
        sh.draw_polyline([P(*p) for p in r])
    sh.finish(color=(0, 0, 0), width=1.4, closePath=False)
    for ln in g["glass"]:
        sh.draw_line(P(*ln[0]), P(*ln[1]))
    for ln in g["leaves"]:
        sh.draw_line(P(*ln[0]), P(*ln[1]))
    sh.finish(color=(0, 0, 0), width=0.6)
    for cx, cy, r, a0, a1 in g["arcs"]:                         # swing: a true arc (pymupdf writes Beziers)
        start = (cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
        sh.draw_sector(P(cx, cy), P(*start), (a1 - a0), fullSector=False)
    sh.finish(color=(0, 0, 0), width=0.4)
    for f in h.get("furniture", []):
        sh.draw_polyline([P(*p) for p in f])
    sh.finish(color=(0, 0, 0), width=0.4)
    for (a, b, txt) in g["dims"]:                                # dimension line, ticks, extension lines, text
        sh.draw_line(P(*a), P(*b))
        vert = abs(a[0] - b[0]) < 1e-9
        for p in (a, b):
            t = 3.0
            sh.draw_line(P(p[0] - t, p[1] - t), P(p[0] + t, p[1] + t))
            if vert:
                sh.draw_line(P(p[0] - 6, p[1]), P(p[0] + 30, p[1]))
            else:
                sh.draw_line(P(p[0], p[1] - 6), P(p[0], p[1] + 30))
    sh.finish(color=(0, 0, 0), width=0.3)
    sh.commit()
    for (a, b, txt) in g["dims"]:
        vert = abs(a[0] - b[0]) < 1e-9
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        fs = 7
        w = pymupdf.get_text_length(txt, "helv", fs)
        if vert:
            p = P(mx - 4, my)
            pg.insert_text(pymupdf.Point(p.x - 2, p.y + w / 2), txt, fontsize=fs, rotate=90)
        else:
            p = P(mx, my + 3)
            pg.insert_text(pymupdf.Point(p.x - w / 2, p.y - 2), txt, fontsize=fs)
    for txt, x, y, fs in h["labels"]:
        w = pymupdf.get_text_length(txt, "helv", fs)
        p = P(x, y)
        pg.insert_text(pymupdf.Point(p.x - w / 2, p.y + fs / 3), txt, fontsize=fs)
    # title block + border (double line) - furniture for the reader to ignore
    sh = pg.new_shape()
    sh.draw_rect(pymupdf.Rect(0.5 * 72, 0.5 * 72, PW - 0.5 * 72, PH - 0.5 * 72))
    sh.draw_rect(pymupdf.Rect(0.75 * 72, 0.75 * 72, PW - 0.75 * 72, PH - 0.75 * 72))
    tb = pymupdf.Rect(PW - 6.75 * 72, PH - 3.25 * 72, PW - 0.75 * 72, PH - 0.75 * 72)
    sh.draw_rect(tb)
    for i in range(1, 4):
        y = tb.y0 + i * tb.height / 4
        sh.draw_line(pymupdf.Point(tb.x0, y), pymupdf.Point(tb.x1, y))
    sh.finish(color=(0, 0, 0), width=0.8)
    sh.commit()
    for i, t in enumerate(h["title"]):
        pg.insert_text(pymupdf.Point(tb.x0 + 10, tb.y0 + (i + 0.6) * tb.height / 4 + 4), t, fontsize=11 if i == 0 else 9)
    doc.save(path)
    return path


def to_dxf(h, path):
    """the plan full size in inches as an ASCII DXF (LINE, ARC, TEXT; $INSUNITS 1)"""
    g = geometry(h)
    out = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "1", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]

    def line(a, b, layer):
        out.extend(["0", "LINE", "8", layer, "10", f"{a[0]:.4f}", "20", f"{a[1]:.4f}", "30", "0", "11", f"{b[0]:.4f}", "21", f"{b[1]:.4f}",
                    "31", "0"])

    for r in g["rings"]:
        for a, b in zip(r, r[1:]):
            line(a, b, "A-WALL")
    for ln in g["glass"]:
        line(ln[0], ln[1], "A-GLAZ")
    for ln in g["leaves"]:
        line(ln[0], ln[1], "A-DOOR")
    for cx, cy, r, a0, a1 in g["arcs"]:
        out.extend(["0", "ARC", "8", "A-DOOR", "10", f"{cx:.4f}", "20", f"{cy:.4f}", "30", "0", "40", f"{r:.4f}", "50", f"{a0:.4f}",
                    "51", f"{a1:.4f}"])
    for (a, b, txt) in g["dims"]:
        line(a, b, "A-DIMS")
        vert = abs(a[0] - b[0]) < 1e-9
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if vert:
            out.extend(["0", "TEXT", "8", "A-DIMS", "10", f"{mx - 3:.4f}", "20", f"{my:.4f}", "30", "0", "40", "6", "1", txt, "50", "90",
                        "72", "1", "11", f"{mx - 3:.4f}", "21", f"{my:.4f}", "31", "0"])
        else:
            out.extend(["0", "TEXT", "8", "A-DIMS", "10", f"{mx:.4f}", "20", f"{my + 3:.4f}", "30", "0", "40", "6", "1", txt, "72", "1",
                        "11", f"{mx:.4f}", "21", f"{my + 6:.4f}", "31", "0"])
    for txt, x, y, fs in h["labels"]:
        out.extend(["0", "TEXT", "8", "A-ANNO", "10", f"{x:.4f}", "20", f"{y:.4f}", "30", "0", "40", f"{fs:.4f}", "1", txt, "72", "1",
                    "11", f"{x:.4f}", "21", f"{y:.4f}", "31", "0"])
    out.extend(["0", "ENDSEC", "0", "EOF"])
    with open(path, "w", newline="\r\n") as f:
        f.write("\n".join(out) + "\n")
    return path


def to_scan(pdf_path, png_path, dpi=150):
    """the PDF printed and scanned: a grey picture (for the scan route)"""
    from ..io.pdfvec import optional_pymupdf
    pymupdf = optional_pymupdf("Sample plan PDF")
    with pymupdf.open(pdf_path) as d:
        pix = d[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        pix.set_dpi(dpi, dpi)
        pix.save(png_path)
    return png_path
