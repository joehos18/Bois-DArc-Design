"""VECTOR ARTWORK OUT as EPS, PDF and AI (Checklist E 10-20: VCarve's File > Export > Selected Vectors to EPS / AI / PDF) - our own
writers, no code from anyone. Items are svg_export's: {kind: outside|inside|pocket|online|guide, geom (shapely, inches, Y up), depth,
name}. The look is the SVG export's cut encoding: outside cuts filled black, holes white, pockets grey, on-line cuts grey strokes,
guides blue. True size: 72 points an inch, the blank's lower-left corner at (0, 0).

  EPS  Encapsulated PostScript 3.0 (Illustrator, Inkscape, CorelDRAW, sign software)
  PDF  one page the blank's size (any viewer; Illustrator opens it as artwork)
  AI   the PDF-based Illustrator format: a PDF whose name ends .ai (Illustrator 9 and later read it as their own)"""
import os

import numpy as np

COLOR = {"outside": ((0, 0, 0), (0, 0, 0)), "inside": ((1, 1, 1), (0, 0, 0)), "pocket": ((0.5, 0.5, 0.5), None),
         "online": (None, (0.5, 0.5, 0.5)), "guide": (None, (0.0, 0.41, 1.0))}
ORDER = {"outside": 0, "inside": 1, "pocket": 2, "online": 3, "guide": 4}


def _parts(geom):
    """[(points Nx2 inches, closed)] of a shapely geometry"""
    out = []
    if geom is None or geom.is_empty:
        return out
    t = geom.geom_type
    if t in ("LineString", "LinearRing"):
        out.append((np.asarray(geom.coords), t == "LinearRing"))
    elif t == "Polygon":
        out.append((np.asarray(geom.exterior.coords)[:-1], True))
        out += [(np.asarray(h.coords)[:-1], True) for h in geom.interiors]
    elif hasattr(geom, "geoms"):
        for g in geom.geoms:
            out += _parts(g)
    return out


def _ops(items, pdf):
    """the drawing as PostScript (pdf=False) or PDF content operators, points"""
    k = 72.0
    L = ["1 setlinejoin 1 setlinecap" if not pdf else "1 j 1 J"]
    for it in sorted(items, key=lambda i: ORDER.get(i["kind"], 9)):
        fill, stroke = COLOR.get(it["kind"], (None, (0, 0, 0)))
        parts = _parts(it["geom"])
        if not parts:
            continue
        path = []
        for P, closed in parts:
            if len(P) < 2:
                continue
            x0, y0 = P[0]
            path.append(f"{x0 * k:.3f} {y0 * k:.3f} {'m' if pdf else 'moveto'}")
            for x, y in P[1:]:
                path.append(f"{x * k:.3f} {y * k:.3f} {'l' if pdf else 'lineto'}")
            if closed:
                path.append("h" if pdf else "closepath")
        body = " ".join(path)
        is_area = it["geom"].geom_type in ("Polygon", "MultiPolygon")
        if pdf:
            if fill is not None and is_area:
                L.append(f"{fill[0]:.3f} {fill[1]:.3f} {fill[2]:.3f} rg")
            if stroke is not None:
                L.append(f"{stroke[0]:.3f} {stroke[1]:.3f} {stroke[2]:.3f} RG 0.72 w")
            if fill is not None and is_area and stroke is not None:
                L.append(body + " B*")
            elif fill is not None and is_area:
                L.append(body + " f*")
            else:
                L.append(body + " S")
        else:
            if fill is not None and is_area:
                L.append(f"newpath {body} {fill[0]:.3f} {fill[1]:.3f} {fill[2]:.3f} setrgbcolor eofill")
            if stroke is not None or not is_area:
                s = stroke or (0, 0, 0)
                L.append(f"newpath {body} {s[0]:.3f} {s[1]:.3f} {s[2]:.3f} setrgbcolor 0.72 setlinewidth stroke")
    return "\n".join(L) + "\n"


def write_eps(path, items, w, h, title="Bois D'Arc Design"):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    bw, bh = int(np.ceil(w * 72)), int(np.ceil(h * 72))
    head = ("%!PS-Adobe-3.0 EPSF-3.0\n"
            f"%%BoundingBox: 0 0 {bw} {bh}\n"
            f"%%HiResBoundingBox: 0 0 {w * 72:.3f} {h * 72:.3f}\n"
            f"%%Title: {title}\n%%Creator: Bois D'Arc Design - Our Cozy Shop\n%%Pages: 1\n%%EndComments\n")
    with open(path, "w", encoding="ascii", errors="replace", newline="\n") as f:
        f.write(head + "gsave\n" + _ops(items, False) + "grestore\nshowpage\n%%EOF\n")
    return path


def _pdf_bytes(items, w, h, title, ai=False):
    content = _ops(items, True).encode("ascii")
    safe = title.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w * 72:.3f} {h * 72:.3f}] /Contents 4 0 R /Resources << >> >>".encode(),
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"endstream",
            f"<< /Title ({safe}) /Producer (Bois D'Arc Design - Our Cozy Shop){' /Creator (Adobe Illustrator compatible)' if ai else ''} >>".encode()]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offs = []
    for i, o in enumerate(objs):
        offs.append(len(out))
        out += f"{i + 1} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offs:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 5 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def write_pdf(path, items, w, h, title="Bois D'Arc Design", ai=False):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(_pdf_bytes(items, w, h, title, ai))
    return path


def write(path_base, items, w, h, fmt, title="Bois D'Arc Design"):
    """fmt eps | pdf | ai (| svg | dxf through svg_export) -> the file written"""
    from . import svg_export as SV
    fmt = fmt.lower()
    p = f"{path_base}.{fmt}"
    if fmt == "eps":
        return write_eps(p, items, w, h, title)
    if fmt == "pdf":
        return write_pdf(p, items, w, h, title)
    if fmt == "ai":
        return write_pdf(p, items, w, h, title, ai=True)
    if fmt == "svg":
        return SV.write_svg(p, items, w, h, title=title)
    if fmt == "dxf":
        return SV.write_dxf(p, items)
    raise ValueError("fmt: eps | pdf | ai | svg | dxf")
