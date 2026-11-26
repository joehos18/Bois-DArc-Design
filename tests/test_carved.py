"""Carved part = exact solid + carved skin (cozy/sc/carved.py) - Sawyer's L14 #160, 10-23-2026.

A small stand-in for a carved chair part: a "carving" (a rounded bar mesh) lying at an angle in the design, with a Domino slot cut in
its end. The solid is planned (outlines in the part's own frame, the end face, the slot), built in SolidCraft by the headless CLI,
written out and proved against the skin: the skin inside the solid, the slot walls where the skin's are."""
import json
import os
import subprocess

import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from cozy.sc import carved  # noqa: E402
from cozy.sc.carved import MM, Solid  # noqa: E402


def _frame():
    """a board frame turned about two axes (the R4 rear legs lean): rows = the board's x, y, z in the design"""
    a, b = np.radians(20), np.radians(7)
    Rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    return (Rz @ Rx).T, np.array([3.0, -2.0, 1.0])


def _part():
    """the skin (design inches), its Solid plan, and the slot: a 2 x 1.5 x 10 bar with rounded edges, its end at flat y = 10"""
    R, t = _frame()
    bar = trimesh.creation.capsule(height=8.5, radius=0.75, count=[24, 24])     # along flat z: make it run along flat y
    bar.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    bar.apply_scale([1.3, 1.0, 1.0])
    bar.apply_translation([1.5, 5.0, 1.0] - bar.bounds.mean(axis=0))
    cut = trimesh.creation.box(bounds=[[-5, 9.6, -5], [5, 20, 5]])              # the end face at flat y = 9.6
    flat = trimesh.boolean.difference([bar, cut], engine="manifold")
    lo, hi = flat.bounds
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = R.T, -R.T @ t                                          # flat -> design
    end_p, end_n = T[:3, :3] @ np.array([0, 9.6, 0]) + T[:3, 3], R[1]
    centre = T[:3, :3] @ np.array([1.5, 9.6, 1.0]) + T[:3, 3]
    slot = trimesh.creation.cylinder(radius=0.25, height=1.25)                 # a CD12-1-like slot, 1.02 x 0.5 x 1.25 deep
    sl = trimesh.boolean.union([trimesh.creation.box(extents=[0.52, 0.5, 1.25]),
                                *[trimesh.creation.cylinder(radius=0.25, height=1.25, transform=trimesh.transformations.translation_matrix([s * 0.26, 0, 0])) for s in (-1, 1)]],
                               engine="manifold")
    sl.apply_scale([1, 1, 1.26 / 1.25])
    sl.apply_translation([0, 0, -1.25 + 1.26 / 2])                            # z from -1.25 to +0.01 (into the part from the face at 0)
    M = np.eye(4)
    d = R[0]
    M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = d, np.cross(end_n, d), end_n, centre
    sl.apply_transform(M)
    flat.apply_transform(T)
    skin = trimesh.boolean.difference([flat, sl], engine="manifold")
    s = Solid("bar", R, t, lo, hi, carved.outlines(trimesh.Trimesh(*_to_flat(skin, R, t))))
    s.add_face(end_p, end_n)
    s.add_slot("slot_leg_1", centre, end_n, d, 1.02, 0.5, -1.25, 0.01)
    s.joinery[-1]["open_end"] = 0.0
    return skin, s


def _to_flat(m, R, t):
    return (R @ m.vertices.T).T + t, m.faces


def test_outlines_hold_the_carving_and_the_planned_solid_proves():
    skin, s = _part()
    for v in s.views:
        assert len(v["pts"]) >= 4
    planned = carved.to_trimesh(s.manifold_faces(s.manifold_outline()) - carved.joinery_manifold(s.joinery[0]))
    pr = carved.prove(planned, skin, s.joinery, s.faces)
    assert pr["outside_cu_in"] < 0.005, pr                                     # slivers where faceted round slot ends differ
    assert pr["outside_max_in"] < 0.003, pr
    assert pr["joinery_max_in"] < 0.003, pr
    assert 1.0 < pr["ratio"] < 1.3, pr


def test_a_solid_is_planes_and_slots_in_solidcraft_commands():
    _, s = _part()
    C = s.outline_commands() + s.face_commands() + s.joinery_commands()
    ids = [c["command"] for c in C]
    assert ids.count("solid.extrude") == 3 + 1 + 1
    ext = [c["params"] for c in C if c["command"] == "solid.extrude"]
    assert ext[0]["operation"] == "new" and ext[0]["body_name"] == "bar"
    assert [e["operation"] for e in ext[1:]] == ["new", "new", "cut", "cut"]
    meets = [c["params"] for c in C if c["command"] == "solid.combine"]
    assert [(m["target"], m["operation"], m["keep_largest"]) for m in meets] == [("bar", "intersect", True)] * 2
    assert all(e["distance"].endswith(" mm") for e in ext)                     # bare numbers would be the design's inches
    # every sketch is held fully (Send refuses a loose sketch a feature uses)
    sketches = [i for i, c in enumerate(C) if c["command"] == "sketch.create"]
    assert all(C[i + 2]["command"] == "sketch.constraint.fix" for i in sketches)


def _cli():
    from cozy.sc import cli
    try:
        return cli.find()
    except FileNotFoundError:
        return None


@pytest.mark.skipif(_cli() is None, reason="no solidcraft-cli")
def test_solidcraft_builds_the_solid_and_it_proves_against_its_skin(tmp_path):
    skin, s = _part()
    stl = str(tmp_path / "solid.stl").replace("\\", "/")
    script = {"commands": [{"command": "document.units", "params": {"units": "in"}}] + s.outline_commands() + s.face_commands()
              + s.joinery_commands() + [{"command": "file.save_mesh", "params": {"path": stl, "bodies": ["bar"]}}]}
    sp = tmp_path / "build.json"
    sp.write_text(json.dumps(script))
    ev = tmp_path / "eval.json"
    r = subprocess.run([_cli(), "run", str(sp), "--quiet", "--save", str(tmp_path / "bar.solidcraft")], capture_output=True, text=True,
                       timeout=600, creationflags=0x08000000 if os.name == "nt" else 0)
    assert r.returncode == 0, r.stderr[-2000:]
    r = subprocess.run([_cli(), "eval", str(tmp_path / "bar.solidcraft"), "--json-out", str(ev)], capture_output=True, text=True, timeout=600,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    assert r.returncode == 0, r.stderr[-2000:]
    e = json.loads(ev.read_text())
    assert all(sk.get("dof", 0) == 0 for sk in e.get("sketches", [])), e.get("sketches")   # fully held
    assert not [t for t in e.get("timeline", []) if t.get("error")]
    built = trimesh.load(stl, process=True)
    built.apply_scale(1 / MM)
    pr = carved.prove(built, skin, s.joinery, s.faces)
    assert pr["outside_max_in"] < 0.003, pr
    assert pr["joinery_max_in"] < 0.003, pr
    assert 1.0 < pr["ratio"] < 1.3, pr


def _carved_design():
    """a design as Sawyer's L14 (solids) holds a carved part: his mesh (imported, removed, scaled) and the solid beside it"""
    from cozy.sc import META_KEY
    feats = [dict(id=3, type="mesh_import", name="leg", component=1, body_names=["leg"], file="leg.stl"),
             dict(id=4, type="remove", name="Remove1", bodies=["leg"]),
             dict(id=5, type="mesh_import", name="Scale Mesh", component=1, body_names=["leg"], file="Scale Mesh"),
             dict(id=6, type="sketch", name="leg solid: outline z"),
             dict(id=7, type="extrude", name="leg solid:outline_z", operation="new_body", body_names=["leg solid"]),
             dict(id=8, type="extrude", name="leg solid:slot_rail_1", operation="cut", targets=["leg solid"])]
    meta = {"schema": 1, "order": ["leg"], "components": {"leg": {"role": "leg", "cutlist": "leg", "grain": "z", "setup": "carving",
                                                                   "carved": {"solid": "leg solid", "skin": "leg", "blank_in": [3, 3.8, 14]}}}}
    return dict(units="in", features=feats, components=[dict(id=1, name="leg", parent=0)],
                occurrences=[dict(id=2, component=1, name="leg:1", transform=[[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])],
                metadata={META_KEY: meta})


def test_send_reads_a_carved_part_as_its_solid_and_never_the_skin_as_a_part():
    from cozy.sc import body_route, importer
    d = _carved_design()
    assert carved.in_design(d)["leg"]["blank_in"] == [3, 3.8, 14]
    assert carved.skin_names(d) == {"leg"}
    routes = body_route.classify(d)
    assert routes["leg solid"]["route"] == "carved", routes
    assert "leg" not in routes                                                  # the skin is no part
    problems = importer.preflight(d)
    assert not [p for p in problems if "leg" in p], problems
