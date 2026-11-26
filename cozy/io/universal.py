"""File > Import, engine side (plan 7h): ONE reader that detects the type and says what is in the file - sizes always in inches.
Pictures, heightmaps, vectors, meshes, G-code, fonts, tables here; STEP / IGES / BREP / FCStd through FreeCAD (read-only).
Closed formats (.rlf .v3m .crv .crv3d .f3d) are named with their own app's export route and never opened."""
import os

from . import detect


def read_summary(path):
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    d = detect.detect(path)
    kind, route = d["kind"], d.get("route") or ""
    out = dict(path=path, bytes=os.path.getsize(path), **d)
    if kind == "vector" and route.startswith("io."):
        from . import vectors
        out.update(vectors.summary(path))
    elif kind in ("picture", "heightmap"):
        from . import raster
        p = raster.read_picture(path)
        dpi = p.get("dpi")
        out.update(width_px=p["width_px"], height_px=p["height_px"], mode=p["mode"], bits=p["bits"], dpi=dpi,
                   size_in=[round(p["width_px"] / dpi[0], 3), round(p["height_px"] / dpi[1], 3)] if dpi else None)
    elif kind == "mesh" and route.startswith("io."):
        from . import mesh_out
        m = mesh_out.read_mesh(path)
        b = m["bbox"]
        out.update(triangles=m["triangles"], watertight=m["watertight"], units_guess=m["units_guess"], warnings=m.get("warnings", []),
                   size=[round(float(b[k + 3] - b[k]), 4) for k in range(3)])
    elif kind == "gcode":
        from . import gcode
        g = gcode.read_gcode(path)
        out.update({k: g[k] for k in ("lines", "tools", "units", "bbox", "feed_range", "has_arcs", "comments")})
    elif kind == "table":
        from . import table
        rows = table.read_table(path)
        out.update(rows=len(rows), columns=list(rows[0]) if rows else [], first=rows[:3])
    elif kind == "font":
        from fontTools.ttLib import TTFont
        f = TTFont(path, lazy=True)
        name = f["name"].getDebugName(4)
        out.update(font=name, glyphs=len(f.getGlyphOrder()))
        f.close()
    elif kind == "cad" and route.startswith("freecad"):
        from ..core.api import FC_LOCK
        with FC_LOCK:
            out.update(read_cad(path))
    return out


def read_cad(path):
    """STEP / IGES / BREP (and FCStd) through FreeCAD, read-only: bodies with boxes in inches and volumes in cubic inches"""
    from .. import fc
    fc.load()
    import Part
    ext = os.path.splitext(path)[1].lower()
    if ext == ".fcstd":
        import FreeCAD
        doc = FreeCAD.openDocument(path, hidden=True)
        try:
            shapes = [(o.Label, o.Shape) for o in doc.Objects if hasattr(o, "Shape") and o.Shape.Solids and o.TypeId.startswith("Part::")]
        finally:
            FreeCAD.closeDocument(doc.Name)
    else:
        s = Part.Shape()
        s.read(path)
        shapes = [(f"solid {k + 1}", so) for k, so in enumerate(s.Solids)] or [("shape", s)]
    bodies = []
    for name, sh in shapes:
        bb = sh.BoundBox
        k = 1 / 25.4                                            # STEP/IGES/BREP carry millimetres
        bodies.append(dict(name=name, box_in=[round(bb.XMin * k, 4), round(bb.YMin * k, 4), round(bb.ZMin * k, 4),
                                              round(bb.XLength * k, 4), round(bb.YLength * k, 4), round(bb.ZLength * k, 4)],
                           volume_in3=round(sh.Volume * k ** 3, 4) if sh.Solids else None))
    return dict(bodies=bodies, count=len(bodies))
