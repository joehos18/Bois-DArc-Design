"""Shop packets (plan 3l-5) straight from the model: cover (the latest render), cut list, one drawing sheet per part (3 views with
hidden lines, overall sizes in fractions, its cuts listed), assembly order + clamp sheet from the joints, and the READ FIRST of the
latest published CAM. Letter landscape, text 10 pt or more, black on white (shop sheets rule). Never printed unless Joe asks."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import glob
import json
import os
import time

from . import fc
from .units import frac

# each view = a proper rotation that brings (view horizontal, view up, toward the viewer) onto (x, y, z); then TechDraw looks down -Z
VIEWS = (("FRONT", ((1, 0, 0), (0, 0, 1), (0, -1, 0))),          # x right, z up, the front face (y = 0) toward you
         ("TOP", ((1, 0, 0), (0, 1, 0), (0, 0, 1))),              # x right, y up (back of the part at the top of the view)
         ("RIGHT SIDE", ((0, 1, 0), (0, 0, 1), (1, 0, 0))))       # y right (front at the left), z up, the right face toward you


def _edges2d(shape, rows):
    """TechDraw hidden-line projection of the turned part -> ([visible polylines], [hidden polylines]); x right, y up, true size"""
    import TechDraw
    FreeCAD = fc.load()
    m = FreeCAD.Matrix(*rows[0], 0, *rows[1], 0, *rows[2], 0, 0, 0, 0, 1)
    r = TechDraw.projectEx(shape.transformGeometry(m), FreeCAD.Vector(0, 0, 1))
    vis, hid = [], []
    for i, comp in enumerate(r):
        if comp is None:
            continue
        for e in comp.Edges:
            pts = e.discretize(Deflection=0.005) if e.Length > 0 else []
            (vis if i < 5 else hid).append([(p.x, p.y) for p in pts])
    return vis, hid


def _stock_box(sx, sy, sz):
    import Part
    return Part.makeBox(sx, sy, sz)


def _sheet_part(pdf, des, key, d, qty, plt):
    body = des.body(key).Shape
    fig = plt.figure(figsize=(11, 8.5))
    fig.patch.set_facecolor("white")
    s = d["shop"]
    from .model.design import _txwxl
    T, W, L = _txwxl(d["data"]["stock"], s["grain"])
    fig.text(0.04, 0.95, f"{s['cutname'].upper()}  x{qty}", fontsize=18, weight="bold", color="black")
    fig.text(0.04, 0.915, f"{frac(T)} x {frac(W)} x {frac(L)} in (T x W x L, grain along L) - {s['species']} - CNC setup: {s['setup']}",
             fontsize=11, color="black")
    for k, (name, dirn) in enumerate(VIEWS):
        ax = fig.add_axes([0.04 + k * 0.315, 0.30, 0.29, 0.56])
        vis, hid = _edges2d(body, dirn)
        for pl in hid:
            ax.plot([p[0] for p in pl], [p[1] for p in pl], color="black", lw=0.5, ls=(0, (3, 2)))
        for pl in vis:
            ax.plot([p[0] for p in pl], [p[1] for p in pl], color="black", lw=1.0)
        xs = [p[0] for pl in vis for p in pl] or [0]
        ys = [p[1] for pl in vis for p in pl] or [0]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(name, fontsize=11, color="black")
        ax.annotate("", xy=(max(xs), min(ys) - 0.08 * max(w, h, 1)), xytext=(min(xs), min(ys) - 0.08 * max(w, h, 1)),
                    arrowprops=dict(arrowstyle="<->", color="black", lw=0.8))
        ax.text((min(xs) + max(xs)) / 2, min(ys) - 0.14 * max(w, h, 1), frac(w), ha="center", va="top", fontsize=10, color="black")
        ax.annotate("", xy=(max(xs) + 0.08 * max(w, h, 1), max(ys)), xytext=(max(xs) + 0.08 * max(w, h, 1), min(ys)),
                    arrowprops=dict(arrowstyle="<->", color="black", lw=0.8))
        ax.text(max(xs) + 0.11 * max(w, h, 1), (min(ys) + max(ys)) / 2, frac(h), ha="left", va="center", fontsize=10, color="black", rotation=90)
        pad = 0.2 * max(w, h, 1)
        ax.set_xlim(min(xs) - pad, max(xs) + pad)
        ax.set_ylim(min(ys) - pad, max(ys) + pad)
    lines = []
    sx, sy, sz = d["data"]["stock"]
    for t in des.tools(key):
        b = t.Shape.common(_stock_box(sx, sy, sz)).BoundBox if t.Shape.Volume > 0 else t.Shape.BoundBox
        lines.append(f"{t.Feature}: {frac(b.XLength)} x {frac(b.YLength)} x {frac(b.ZLength)} at {frac(b.XMin)}, {frac(b.YMin)}, {frac(b.ZMin)}")
    fig.text(0.04, 0.25, "Cuts (CNC programs - see READ FIRST): size x, y, z  at  x, y, z from the part's front-bottom-left corner",
             fontsize=10.5, weight="bold", color="black")
    for i, ln in enumerate(lines[:12]):
        fig.text(0.05, 0.22 - i * 0.022, ln, fontsize=10, color="black", family="monospace")
    fig.text(0.04, 0.02, f"Volume {des.proof(key)['volume']:.2f} cu in - proven on rebuild (one solid, every cut removed wood)", fontsize=10, color="black")
    pdf.savefig(fig)
    plt.close(fig)


def _text_page(pdf, title, lines, plt, size=10.5):
    per = 34
    for start in range(0, max(1, len(lines)), per):
        fig = plt.figure(figsize=(11, 8.5))
        fig.patch.set_facecolor("white")
        fig.text(0.04, 0.95, title + (f" (continued)" if start else ""), fontsize=16, weight="bold", color="black")
        for i, ln in enumerate(lines[start:start + per]):
            fig.text(0.05, 0.90 - i * 0.026, ln[:150], fontsize=size, color="black", family="monospace" if ln.startswith("|") else None)
        pdf.savefig(fig)
        plt.close(fig)


def build(cozy, doc, out_dir=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from .core.api import FC_LOCK
    out_dir = out_dir or cozy.store.p(doc, "packet")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{_RD.job_date()} {doc} Shop Packet.pdf")
    with FC_LOCK:
        des = cozy.engine.design(doc)
        cl = des.cut_list()
        qty = des.qty()
        renders = sorted(glob.glob(cozy.store.p(doc, "renders", "*.png")), key=os.path.getmtime)
        with PdfPages(path) as pdf:
            fig = plt.figure(figsize=(11, 8.5))
            fig.patch.set_facecolor("white")
            fig.text(0.04, 0.93, doc, fontsize=26, weight="bold", color="black")
            fig.text(0.04, 0.885, f"Our Cozy Shop - shop packet - {_RD.job_date()} - Bois D'Arc Design (from the model, version "
                                  f"{cozy.store.versions(doc)[-1]['version']})", fontsize=11, color="black")
            if renders:
                ax = fig.add_axes([0.04, 0.06, 0.92, 0.78])
                ax.imshow(plt.imread(renders[-1]))
                ax.axis("off")
            pdf.savefig(fig)
            plt.close(fig)
            rows = ["| Part | Qty | T | W | L | Species | Setup |"] + [
                f"| {r['part']:<14} | {r['qty']:>3} | {frac(r['T']):>6} | {frac(r['W']):>8} | {frac(r['L']):>8} | {r['species']:<6} | {r['setup']:<6} |" for r in cl]
            _text_page(pdf, "CUT LIST (finished sizes, inches; grain along L)", rows, plt)
            for key, d in des.defs.items():
                if d["kind"] == "part":
                    _sheet_part(pdf, des, key, d, qty.get(key, 0), plt)
            steps, clamps = _assembly(des)
            _text_page(pdf, "ASSEMBLY ORDER", steps, plt, 11)
            _text_page(pdf, "CLAMP SHEET", clamps, plt, 11)
            rf = _latest_read_first(cozy, doc)
            if rf:
                _text_page(pdf, "READ FIRST (CNC programs)", [ln for ln in open(rf, encoding="utf-8").read().splitlines() if ln.strip()], plt, 10)
    return dict(path=path, pages=None, render=renders[-1] if renders else None, read_first=rf)


def _assembly(des):
    glued, floats = [], []
    for o in des.occurrences():
        for j in des.defs[o.comp].get("joints", []):
            if j.get("kind") in ("revolute", "slider"):
                continue
            (floats if j.get("contact") is False else glued).append((o.path, j))
    steps = ["1. Check every part against the cut list and the drawing sheets; mark faces (front / inner edge) as the READ FIRST says.",
             "2. Dry-fit EVERY joint before glue. Pare the mortise corners square (the bit leaves r 1/8) or round the tenon edges."]
    n = 3
    for path, j in glued:
        steps.append(f"{n}. Glue {j['a']} into {j['b']} ({j['kind']}).")
        n += 1
    for path, j in floats:
        steps.append(f"{n}. {j['a']} {j['kind'].split('(')[0].strip()} - NO glue on it (wood movement).")
        n += 1
    steps.append(f"{n}. Check square (diagonals equal within 1/32), let the glue cure, then hardware.")
    clamps = ["| Glue-up | Joints | Clamps | Notes |"]
    if glued:
        clamps.append(f"| frame | {len(glued)} M&T | {max(2, len(glued) // 2)} bar clamps across the rails + cauls | panel in first, dry |")
    clamps.append("| check | - | - | measure diagonals before the glue grabs |")
    return steps, clamps


def _latest_read_first(cozy, doc):
    c = sorted(glob.glob(cozy.store.p(doc, "cam", "*", "READ FIRST.md")) + glob.glob(cozy.store.p(doc, "cam", "workspace", "publish-*", "READ FIRST.md")),
               key=os.path.getmtime)
    return c[-1] if c else None
