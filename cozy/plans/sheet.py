"""A plan SHEET: what a contractor's drawing holds before it is understood - polylines and text, in the sheet's own units.

  from_pdf    vector PDF (most plans): lines + curves through cozy/io/pdfvec (pymupdf), text spans with size and angle; paper inches
  from_dxf    DXF: cozy/io/dxf geometry (blocks, arcs, polylines; drawing units -> inches) + TEXT / MTEXT
  from_raster a scanned PDF page or a picture: long straight strokes (OpenCV) + OCR text (rapidocr, local, Apache-2.0)
  from_dwg    DWG -> DXF through a separate converter program (ODA File Converter, or LibreDWG's dwg2dxf - GPL, never linked)

Every sheet = dict(source, format, units ("paper_in" | "in"), paths [{pts, closed, layer}], texts [{text, x, y, h, angle}], bbox,
warnings, raster (only scans: the binary picture and its transform, for the door-swing probe))."""
import math
import os
import re
import shutil
import subprocess
import tempfile

import numpy as np


def _bbox(paths, texts):
    xs = [p[0] for q in paths for p in q["pts"]] + [t["x"] for t in texts]
    ys = [p[1] for q in paths for p in q["pts"]] + [t["y"] for t in texts]
    return [min(xs), min(ys), max(xs), max(ys)] if xs else [0, 0, 0, 0]


# --------------------------------------------------------------------------------------------- PDF
def pdf_texts(page):
    """text lines of a pymupdf page -> [{text, x, y, h, angle}] in paper inches, y up"""
    H = float(page.rect.height)
    out = []
    d = page.get_text("dict")
    for b in d.get("blocks", []):
        for ln in b.get("lines", []):
            spans = [s for s in ln.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            text = "".join(s["text"] for s in ln.get("spans", [])).strip()
            x0, y0, x1, y1 = ln["bbox"]
            c, s = ln.get("dir", (1.0, 0.0))
            out.append(dict(text=text, x=(x0 + x1) / 2 / 72.0, y=(H - (y0 + y1) / 2) / 72.0, h=max(sp["size"] for sp in spans) / 72.0,
                            angle=round(math.degrees(math.atan2(-s, c)), 3)))
    return out


def from_pdf(path, page=0):
    from ..io.pdfvec import optional_pymupdf, read_pdf
    pymupdf = optional_pymupdf("Plan PDF reading")
    with pymupdf.open(path) as doc:
        if page >= len(doc):
            raise ValueError(f"{os.path.basename(path)} has {len(doc)} page(s); page {page + 1} asked")
        pg = doc[page]
        n_draw = len(pg.get_drawings())
        n_img = len(pg.get_images())
        texts = pdf_texts(pg)
        size = (float(pg.rect.width) / 72.0, float(pg.rect.height) / 72.0)
        pages = len(doc)
    if n_draw < 25 and n_img:
        r = from_raster(path, page=page)
        r["warnings"].insert(0, f"page {page + 1} is a scan (a picture, {n_draw} vector items): read with OCR + line detection - check it")
        return r
    v = read_pdf(path, page=page, tol=0.001, join_tol=0.0005)
    return dict(source=os.fspath(path), format="pdf", units="paper_in", paths=v["paths"], texts=texts, bbox=v["bbox"],
                warnings=list(v["warnings"]), page=page, pages=pages, paper=size)


# --------------------------------------------------------------------------------------------- DXF
_MT = [(r"\\P", " "), (r"\\[A-Za-z][^;\\{}]*;", ""), (r"[{}]", ""), (r"\\~", " "), (r"%%[cC]", "dia "), (r"%%[dD]", "deg"), (r"%%[pP]", "+/-")]


def _mtext(s):
    for a, b in _MT:
        s = re.sub(a, b, s)
    return s.strip()


def dxf_texts(path):
    """TEXT / MTEXT of the model space -> [{text, x, y, h, angle}] in inches (the drawing's $INSUNITS)"""
    from ..io import dxf as D
    sec = D._read_sections(path)
    w = []
    _, k = D._unit_info(sec.get("HEADER", []), w)
    out = []
    for kind, data in D._records(sec.get("ENTITIES", [])):
        try:
            if kind == "TEXT":
                txt = str(D._get(data, 1, "")).strip()
                h = D._float(data, 40, 1.0)
                rot = D._float(data, 50, 0.0)
                p = D._point(data)
                al = [D._float(data, 11, p[0]), D._float(data, 21, p[1])]
                if (D._int(data, 72, 0) or D._int(data, 73, 0)) and not (al == [0.0, 0.0] and p != [0.0, 0.0]):
                    cx, cy = al                               # justified: the alignment point (LibreDWG may write it as 0, 0)
                else:                                         # left baseline -> the middle of the text
                    L = 0.6 * h * len(txt)
                    a = math.radians(rot)
                    cx = p[0] + math.cos(a) * L / 2 - math.sin(a) * h / 2
                    cy = p[1] + math.sin(a) * L / 2 + math.cos(a) * h / 2
            elif kind == "MTEXT":
                txt = _mtext("".join(v for c, v in data if c == 3) + str(D._get(data, 1, "")))
                h = D._float(data, 40, 1.0)
                p = D._point(data)
                rot = D._float(data, 50, 0.0)
                if D._get(data, 11) is not None:
                    rot = math.degrees(math.atan2(D._float(data, 21, 0.0), D._float(data, 11, 1.0)))
                att = D._int(data, 71, 1)                     # 1 top-left .. 9 bottom-right
                L = 0.6 * h * len(txt)
                col, row = (att - 1) % 3, (att - 1) // 3
                dx, dy = (0.5 - col * 0.5) * L, (row * 0.5 - 0.5) * h
                a = math.radians(rot)
                cx = p[0] + math.cos(a) * dx - math.sin(a) * dy
                cy = p[1] + math.sin(a) * dx + math.cos(a) * dy
            else:
                continue
        except (ValueError, TypeError):
            continue
        if txt:
            out.append(dict(text=txt, x=cx * k, y=cy * k, h=h * k, angle=rot))
    return out


def from_dxf(path):
    from ..io.dxf import read_dxf
    v = read_dxf(path, tol=0.01, join_tol=0.005)
    texts = dxf_texts(path)
    warn = [w for w in v["warnings"] if not re.match(r"skipped \d+ (TEXT|MTEXT|DIMENSION|ATTRIB|ATTDEF|POINT|HATCH)", w)]
    return dict(source=os.fspath(path), format="dxf", units="in", paths=v["paths"], texts=texts, bbox=_bbox(v["paths"], texts),
                warnings=warn)


# --------------------------------------------------------------------------------------------- DWG
CONVERTERS = [
    r"C:\Program Files\ODA\ODAFileConverter\ODAFileConverter.exe",
    os.path.expanduser(r"~\Tools\libredwg\dwg2dxf.exe"),
]


def dwg_converter():
    """the DWG -> DXF program on this machine, or None. ODA File Converter (freeware) or LibreDWG dwg2dxf (GPL: run as its own program,
    never linked into Bois D'Arc Design)"""
    import glob
    for p in CONVERTERS + glob.glob(r"C:\Program Files\ODA\ODAFileConverter*\ODAFileConverter.exe"):
        if os.path.isfile(p):
            return p
    w = shutil.which("dwg2dxf")
    return w


def from_dwg(path):
    exe = dwg_converter()
    if not exe:
        raise ValueError("a DWG needs a converter: install the free ODA File Converter (opendesign.com) or LibreDWG's dwg2dxf into "
                         r"/path/to/workspace\Tools\libredwg - or ask the contractor for a PDF or DXF")
    tmp = tempfile.mkdtemp(prefix="cozy_dwg_")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if os.path.basename(exe).lower().startswith("odafileconverter"):
        src = tempfile.mkdtemp(prefix="cozy_dwg_in_")
        shutil.copy2(path, src)
        subprocess.run([exe, src, tmp, "ACAD2018", "DXF", "0", "1", "*.DWG"], check=False, timeout=300, creationflags=flags,
                       capture_output=True)
    else:
        out = os.path.join(tmp, os.path.splitext(os.path.basename(path))[0] + ".dxf")
        subprocess.run([exe, "-y", "-o", out, os.fspath(path)], check=False, timeout=300, creationflags=flags, capture_output=True)
    dx = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.lower().endswith(".dxf")]
    if not dx:
        raise ValueError(f"{os.path.basename(exe)} made no DXF from {os.path.basename(path)} - ask the contractor for a PDF or DXF")
    s = from_dxf(dx[0])
    s.update(source=os.fspath(path), format="dwg")
    s["warnings"].insert(0, f"DWG converted to DXF by {os.path.basename(exe)} (a separate program)")
    return s


# --------------------------------------------------------------------------------------------- scans
_OCR = None


def ocr(gray):
    """local OCR of a grey picture (uint8) -> [(text, (x, y) centre px, h px, angle deg)]; None when rapidocr is missing"""
    global _OCR
    try:
        if _OCR is None:
            from rapidocr_onnxruntime import RapidOCR
            _OCR = RapidOCR()
    except ImportError:
        return None
    res, _ = _OCR(gray)
    out = []
    for box, text, conf in res or []:
        if float(conf) < 0.5:
            continue
        b = np.asarray(box, float)
        c = b.mean(axis=0)
        e = b[1] - b[0]
        h = float(np.linalg.norm(b[3] - b[0]))
        out.append((text, (float(c[0]), float(c[1])), h, math.degrees(math.atan2(-e[1], e[0]))))
    return out


def strokes(binary, min_px):
    """long straight strokes of a binary drawing (ink = 1): horizontal and vertical runs kept by an opening with a long kernel, each
    connected run -> its centre segment. Returns [(x0, y0, x1, y1)] px"""
    import cv2
    out = []
    for horiz in (True, False):
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (min_px, 1) if horiz else (1, min_px))
        m = cv2.morphologyEx(binary, cv2.MORPH_OPEN, k)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        for i in range(1, n):
            x, y, w, h, _a = st[i]
            if horiz:
                if h > 0.25 * w:
                    continue
                if h <= 8:
                    out.append((x, y + h / 2.0, x + w - 1, y + h / 2.0))
                else:                                       # a solid (pochéd) wall: its two faces
                    out.append((x, float(y), x + w - 1, float(y)))
                    out.append((x, float(y + h - 1), x + w - 1, float(y + h - 1)))
            else:
                if w > 0.25 * h:
                    continue
                if w <= 8:
                    out.append((x + w / 2.0, y, x + w / 2.0, y + h - 1))
                else:
                    out.append((float(x), y, float(x), y + h - 1))
                    out.append((float(x + w - 1), y, float(x + w - 1), y + h - 1))
    return out


def from_raster(path, page=0, dpi=200):
    """a scan: a PDF page rendered at dpi, or a picture file (its own dpi, else 200)"""
    import cv2
    from PIL import Image
    warnings = []
    if str(path).lower().endswith(".pdf"):
        from ..io.pdfvec import optional_pymupdf
        pymupdf = optional_pymupdf("Scanned PDF reading")
        with pymupdf.open(path) as doc:
            pix = doc[page].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
            gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()
    else:
        im = Image.open(path)
        d = im.info.get("dpi")
        if d and d[0] > 30:
            dpi = float(d[0])
        else:
            warnings.append("the picture has no dpi: 200 assumed (the scale still comes from its dimensions)")
        gray = np.asarray(im.convert("L"))
    H, W = gray.shape
    _, binary = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    segs = strokes(binary, max(12, int(dpi * 0.12)))

    def P(x, y):
        return [x / dpi, (H - y) / dpi]

    paths = [dict(layer="scan", closed=False, pts=[P(a, b), P(c, d)]) for a, b, c, d in segs]
    texts = []
    found = ocr(gray)
    if found is None:
        warnings.append("OCR (rapidocr) is not installed on this machine: no room names or dimensions read from the scan")
    else:
        for text, (cx, cy), h, ang in found:
            x, y = P(cx, cy)
            texts.append(dict(text=text, x=x, y=y, h=h / dpi, angle=ang, ocr=True))
    return dict(source=os.fspath(path), format="scan", units="paper_in", paths=paths, texts=texts, bbox=[0, 0, W / dpi, H / dpi],
                warnings=warnings, raster=dict(binary=binary, ink=(gray < 225).astype(np.uint8), dpi=dpi, height=H))


def read(path, page=0):
    """any plan file -> a sheet (IFC is read straight into the building model by cozy/plans/ifc.py, not here)"""
    ext = os.path.splitext(str(path))[1].lower()
    if not os.path.isfile(path):
        raise ValueError(f"no such file: {path}")
    if ext == ".pdf":
        return from_pdf(path, page)
    if ext == ".dxf":
        return from_dxf(path)
    if ext == ".dwg":
        return from_dwg(path)
    if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"):
        return from_raster(path)
    if ext in (".rvt", ".rfa"):
        raise ValueError("a Revit model is read into a building by the BIM workspace's Revit reader (Plans to Trim / plans_read do "
                         "that), not as a drawing sheet")
    if ext in (".skp",):
        raise ValueError("a SketchUp model: ask for IFC, DXF or a PDF of the floor plan")
    raise ValueError(f"{ext or 'this file'}: plans come as PDF, DXF, DWG, IFC or a scan (PNG / JPG / TIF)")
