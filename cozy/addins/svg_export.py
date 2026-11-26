"""COZY SVG + DXF EXPORT - our own version of what Shaper Utilities / "Save As SVG" do for CNC and laser people: sketches, flat parts
and vector jobs out as SVG (true inches) and DXF (layers), no code from either.

SVG cut encoding (the convention Shaper Origin documents publicly; other CAM reads plain paths fine):
  outside cut   black stroke + black fill          interior cut (a hole / window)   black stroke + white fill
  pocket        grey fill, depth in shaper:cutDepth  on-line / engrave             grey stroke, no fill
  guide         blue stroke (not cut)
Every shape also carries data-cozy-* attributes (kind, depth, face) so Bois D'Arc Design can read its own SVG back. DXF: one layer per
kind + depth (e.g. "POCKET_0.2500", "OUTSIDE", "HOLE", "BOTTOM_POCKET_0.2500")."""
import html
import math
import os

import numpy as np

STYLE = {"outside": 'fill="#000000" stroke="#000000"', "inside": 'fill="#FFFFFF" stroke="#000000"', "pocket": 'fill="#7F7F7F" stroke="none"',
         "online": 'fill="none" stroke="#7F7F7F"', "guide": 'fill="none" stroke="#0068FF"'}


def _rings(geom):
    out = []
    for p in getattr(geom, "geoms", [geom]):
        if p.is_empty or p.geom_type != "Polygon":
            continue
        out.append(np.asarray(p.exterior.coords))
        out += [np.asarray(h.coords) for h in p.interiors]
    return out


def _path(rings, H):
    d = []
    for R in rings:
        d.append("M " + " L ".join(f"{x:.4f} {H - y:.4f}" for x, y in R[:-1] if True) + " Z")
    return " ".join(d)


def write_svg(path, items, w, h, title="Bois D'Arc Design"):
    """items: [{kind: outside|inside|pocket|online|guide, geom (shapely Polygon / LineString, inches, Y up), depth, face, name}]"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    L = [f'<?xml version="1.0" encoding="UTF-8"?>',
         f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:shaper="http://www.shapertools.com/namespaces/shaper" '
         f'width="{w:.4f}in" height="{h:.4f}in" viewBox="0 0 {w:.4f} {h:.4f}">',
         f'<title>{html.escape(title)}</title>']
    order = {"outside": 0, "inside": 1, "pocket": 2, "online": 3, "guide": 4}
    for it in sorted(items, key=lambda i: order.get(i["kind"], 9)):
        g, k = it["geom"], it["kind"]
        attrs = (f'{STYLE[k]} stroke-width="0.01" data-cozy-kind="{k}" data-cozy-name="{html.escape(str(it.get("name", "")))}"'
                 + (f' shaper:cutDepth="{it["depth"]:.4f}in" data-cozy-depth="{it["depth"]:.4f}"' if it.get("depth") is not None else "")
                 + (f' data-cozy-face="{it["face"]}"' if it.get("face") else ""))
        if g.geom_type in ("LineString", "MultiLineString"):
            for ln in getattr(g, "geoms", [g]):
                P = np.asarray(ln.coords)
                L.append(f'<path d="M ' + " L ".join(f"{x:.4f} {h - y:.4f}" for x, y in P) + f'" {attrs} />')
        else:
            L.append(f'<path d="{_path(_rings(g), h)}" fill-rule="evenodd" {attrs} />')
    L.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return path


def write_dxf(path, items):
    """R12-style DXF (inches): closed LWPOLYLINEs / open polylines, a layer per kind + depth"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    L = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "1", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for it in items:
        k = it["kind"].upper()
        layer = (("BOTTOM_" if it.get("face") == "bottom" else "") + k + (f"_{it['depth']:.4f}" if it.get("depth") is not None and k == "POCKET" else ""))
        g = it["geom"]
        if g.geom_type in ("LineString", "MultiLineString"):
            parts = [(np.asarray(ln.coords), 0) for ln in getattr(g, "geoms", [g])]
        else:
            parts = [(R[:-1], 1) for R in _rings(g)]
        for P, closed in parts:
            L += ["0", "LWPOLYLINE", "8", layer, "90", str(len(P)), "70", str(closed)]
            for x, y in P:
                L += ["10", f"{x:.5f}", "20", f"{y:.5f}"]
    L += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write("\n".join(L) + "\n")
    return path


def flat_items(part, dx=0.0, dy=0.0):
    """one flattened part (cozy/addins/flat.flatten) -> SVG / DXF items"""
    from shapely import affinity
    t = lambda g: affinity.translate(g, dx, dy)
    items = [dict(kind="outside", geom=t(part["outline"]), name=part["name"])]
    for f in part["features"]:
        if f["where"] == "window":
            items.append(dict(kind="inside", geom=t(f["shape"]), name=f["name"]))
        elif f["where"] in ("high", "low"):
            items.append(dict(kind="pocket", geom=t(f["shape"].intersection(part["outline"].buffer(0.36))), depth=f["depth"], face=f["face"],
                              name=f["name"]))
        elif f["where"] == "edge":
            items.append(dict(kind="guide", geom=t(f["shape"].boundary), name=f["name"] + " (edge work - the folding leaf)"))
    return items


def vector_job_items(cozy, doc):
    """a vector job's objects -> items: an object an op cuts takes that op's kind (profile outside / inside, pocket + depth, engrave)"""
    from ..units import parse as _size
    from ..vector import geom as G
    from ..vector import job as J
    r = cozy.store.recipe(doc)
    kinds = {}
    for op in r["ops"]:
        for oid in op["objects"]:
            if op["type"] == "profile":
                kinds[oid] = ("inside" if op.get("side") == "inside" else "outside", None)
            elif op["type"] in ("pocket", "dado", "clear", "vcarve", "inlay", "prism"):
                kinds[oid] = ("pocket", _size(op.get("depth") or op.get("max_depth") or 0.125))
            elif op["type"] == "chamfer":
                from ..vector import bits as B
                width = _size(op.get("width") or 0.0625)
                bit = B.bit(int(op.get("tool") or 25))
                if bit["shape"] == "v":
                    dep = width / math.tan(math.radians(bit["angle"] / 2.0))
                else:
                    dep = width * math.tan(math.radians(float(op.get("angle", 45.0))))
                kinds[oid] = ("online", dep)
            elif op["type"] in ("engrave", "fluting"):
                kinds[oid] = ("online", _size(op.get("depth") or 0.0625))
            elif op["type"] == "drill":
                kinds[oid] = ("inside", None)
    items = []
    for o in r["objects"]:
        vs, _ = J.vectors_of(r, [o["id"]], cozy.store, doc, shift=False)     # blank coordinates
        k, dep = kinds.get(o["id"], ("guide", None))
        reg = G.regions(vs)
        if not reg.is_empty:
            items.append(dict(kind=k, geom=reg, depth=dep, name=o["id"]))
        for ln in G.lines(vs):
            items.append(dict(kind="online" if k != "guide" else "guide", geom=ln, depth=dep, name=o["id"]))
    st = r["stock"]
    return items, float(st["w"]), float(st["h"])
