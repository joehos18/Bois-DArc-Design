"""Fixture FILES (M3): nothing is cut or sent anywhere - each fixture comes out as STL + 3MF (to print on the K1 Max) and a DXF of its
outline + holes (to cut it from solid pine as a vector job - Joe: jigs from pine too, never MDF or ply).

  rail_jaws     a soft jaw pair for the 40/80 rail-axis tail vises: L x H x T with a V-groove (holds round stock) and two
                mounting holes - the vise's hole spacing / screw size are parameters until Joe measures them
  vacudog_pad   a pine riser / pad that sits on a VacuDog so thin work clears the bed: W x W x T, a 0.75 hole for the dog's body
  dog_stop      a 20 mm (0.7872) bench-dog stop: a pin 0.787 x 1.15 into the bed hole with a 1.25 head
Every size is a parameter; the defaults say where they came from."""
import os

import numpy as np

DEFAULTS = {
    "rail_jaws": dict(length=6.0, height=1.5, thickness=0.75, groove_deg=90.0, groove_depth=0.25, hole_d=0.257, hole_spacing=4.0,
                      note="hole size + spacing are guesses (1/4-20 clearance, 4 in) until Joe measures the vise jaw plate"),
    "vacudog_pad": dict(width=3.0, thickness=0.75, hole_d=0.75, note="hole = the VacuDog body 0.75 OD (measured 10-13)"),
    "dog_stop": dict(pin_d=0.7872, pin_l=1.15, head_d=1.25, head_h=0.5, note="20 mm dog holes 1.150 deep (Do-It-All bed)"),
}


def _dxf(path, polylines, circles):
    L = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "1", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for pl in polylines:
        L += ["0", "LWPOLYLINE", "8", "OUTLINE", "90", str(len(pl)), "70", "1"]
        for x, y in pl:
            L += ["10", f"{x:.5f}", "20", f"{y:.5f}"]
    for (x, y, r) in circles:
        L += ["0", "CIRCLE", "8", "HOLES", "10", f"{x:.5f}", "20", f"{y:.5f}", "30", "0.0", "40", f"{r:.5f}"]
    L += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write("\n".join(L) + "\n")


def make(kind, out_dir=None, **params):
    import trimesh
    from .io import mesh_out
    if kind not in DEFAULTS:
        raise ValueError(f"kind: one of {sorted(DEFAULTS)}")
    p = dict(DEFAULTS[kind])
    from .units import parse
    for k, v in params.items():
        if k not in p:
            raise KeyError(f"{kind} has no {k} (has {sorted(p)})")
        if k == "note":
            p[k] = v
        elif k == "groove_deg":
            p[k] = float(v)
        else:
            p[k] = parse(v)
    out_dir = out_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "projects", "_fixtures")
    os.makedirs(out_dir, exist_ok=True)

    def cut(a, b):
        return trimesh.boolean.difference([a, b], engine="manifold")
    if kind == "rail_jaws":
        L, H, T = p["length"], p["height"], p["thickness"]
        m = trimesh.creation.box((L, T, H))
        m.apply_translation((L / 2, T / 2, H / 2))
        g = p["groove_depth"]
        w = 2 * g * np.tan(np.radians(p["groove_deg"] / 2))
        from shapely.geometry import Polygon as _P
        tri = _P([(T + 1.0, H / 2 - (w / 2) * (1.0 + 1.0 / max(g, 1e-6))), (T + 1.0, H / 2 + (w / 2) * (1.0 + 1.0 / max(g, 1e-6))), (T - g, H / 2)])
        prism = trimesh.creation.extrude_polygon(tri, L + 2)          # in (y, z), extruded along the third axis ...
        prism.apply_transform(np.array([[0, 0, 1, -1], [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float))   # ... which becomes X
        m = cut(m, prism)
        for sx in (L / 2 - p["hole_spacing"] / 2, L / 2 + p["hole_spacing"] / 2):
            c = trimesh.creation.cylinder(radius=p["hole_d"] / 2, height=T * 3, sections=48)
            c.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0)))
            c.apply_translation((sx, T / 2, H / 2))
            m = cut(m, c)
        outline = [[(0, 0), (L, 0), (L, H), (0, H)]]
        holes = [(L / 2 - p["hole_spacing"] / 2, H / 2, p["hole_d"] / 2), (L / 2 + p["hole_spacing"] / 2, H / 2, p["hole_d"] / 2)]
    elif kind == "vacudog_pad":
        W, T = p["width"], p["thickness"]
        m = trimesh.creation.box((W, W, T))
        m.apply_translation((W / 2, W / 2, T / 2))
        c = trimesh.creation.cylinder(radius=p["hole_d"] / 2, height=T * 3, sections=64)
        c.apply_translation((W / 2, W / 2, T / 2))
        m = cut(m, c)
        outline = [[(0, 0), (W, 0), (W, W), (0, W)]]
        holes = [(W / 2, W / 2, p["hole_d"] / 2)]
    else:
        pin = trimesh.creation.cylinder(radius=p["pin_d"] / 2, height=p["pin_l"], sections=64)
        pin.apply_translation((0, 0, p["pin_l"] / 2))
        head = trimesh.creation.cylinder(radius=p["head_d"] / 2, height=p["head_h"], sections=64)
        head.apply_translation((0, 0, p["pin_l"] + p["head_h"] / 2))
        m = trimesh.boolean.union([pin, head], engine="manifold")
        outline = []
        holes = [(0.0, 0.0, p["head_d"] / 2), (0.0, 0.0, p["pin_d"] / 2)]
    base = os.path.join(out_dir, kind)
    v, f = np.asarray(m.vertices), np.asarray(m.faces)
    stl = mesh_out.write_stl(base + ".stl", v, f)
    tmf = mesh_out.write_3mf(base + ".3mf", v, f, unit="inch", name=kind)
    _dxf(base + ".dxf", outline, holes)
    return dict(kind=kind, params=p, stl=stl["path"], threemf=tmf["path"], dxf=base + ".dxf", watertight=bool(m.is_watertight),
                volume_in3=round(float(m.volume), 4))
