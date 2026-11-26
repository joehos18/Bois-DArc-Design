"""One door for vector files: DXF / SVG / PDF / AI (PDF-compatible) -> the common vector dict (inches, Y up, layers kept)."""
import os

from . import detect


def read(path, tol=0.002, join_tol=0.001):
    d = detect.detect(path)
    route = d.get("route") or ""
    if route == "io.dxf.read_dxf":
        from . import dxf
        return dxf.read_dxf(path, tol=tol, join_tol=join_tol)
    if route == "io.svg.read_svg":
        from . import svg
        return svg.read_svg(path, tol=tol, join_tol=join_tol)
    if route == "io.pdfvec.read_pdf":
        from . import pdfvec
        return pdfvec.read_pdf(path, tol=tol, join_tol=join_tol)
    raise ValueError(f"{os.path.basename(path)}: not a vector file we read ({d.get('kind')}: {route or d.get('note')})")


def summary(path):
    """layers, counts, size - what an import dialog shows before anything is added"""
    d = read(path)
    layers = {}
    for p in d["paths"]:
        L = layers.setdefault(p["layer"], dict(closed=0, open=0))
        L["closed" if p["closed"] else "open"] += 1
    x0, y0, x1, y1 = d["bbox"]
    return dict(source=path, format=d["format"], source_units=d.get("source_units"), size_in=[round(x1 - x0, 4), round(y1 - y0, 4)],
                bbox=d["bbox"], layers=layers, paths=len(d["paths"]), warnings=d.get("warnings", []))
