"""IFC4 save + open (cozy/bim/ifc.py, 10-20): the proof house goes out as IFC4 in inches and comes back exactly (our recipes), the
plain IFC alone brings back the walls, door, window and room (an architect's file would come in), hip + shed roofs, GlobalIds that do
not change between saves, wall layer sets that add up, an architect-style file (millimetres, centre-line walls drawn clockwise) read
into our walls, and FreeCAD 1.1's own IFC importer as a second, independent reader."""
import copy
import math
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402,F401  (repo root on sys.path, like the other tests)
from cozy.bim import ifc, proof  # noqa: E402
from cozy.bim import model as M  # noqa: E402

SIXTEENTH = 1.0 / 16.0
MM = 25.4
SI = 0.0254           # IfcOpenShell's shape helpers take metres; placements below are in the file's millimetres


def _has_builtins():
    try:
        from cozy.bim import builtins  # noqa: F401
        return hasattr(builtins, "add_builtin") and hasattr(builtins, "elements")
    except Exception:
        return False


def architect_file(path):
    """a small house the way another program writes it: millimetres, walls on their CENTRE lines drawn CLOCKWISE (inside on the right),
    layers listed outside -> inside with DirectionSense NEGATIVE, vertical extrusions, no Cozy recipes. Outside of the framing = 14' x 12'."""
    import ifcopenshell
    import ifcopenshell.api
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.feature
    import ifcopenshell.api.geometry
    import ifcopenshell.api.material
    import ifcopenshell.api.project
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    import ifcopenshell.api.unit
    import ifcopenshell.util.element
    import numpy as np
    api = ifcopenshell.api
    f = api.project.create_file(version="IFC4")
    prj = api.root.create_entity(f, ifc_class="IfcProject", name="Architect house")
    api.unit.assign_unit(f)                                          # millimetres
    model = api.context.add_context(f, context_type="Model")
    body = api.context.add_context(f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model)
    axis = api.context.add_context(f, context_type="Model", context_identifier="Axis", target_view="GRAPH_VIEW", parent=model)
    site = api.root.create_entity(f, ifc_class="IfcSite", name="Site")
    bld = api.root.create_entity(f, ifc_class="IfcBuilding", name="Architect house")
    api.aggregate.assign_object(f, products=[site], relating_object=prj)
    api.aggregate.assign_object(f, products=[bld], relating_object=site)
    storeys = []
    for nm, z in (("Ground", 0.0), ("Upper", 107.125)):
        st = api.root.create_entity(f, ifc_class="IfcBuildingStorey", name=nm)
        st.Elevation = z * MM
        api.geometry.edit_object_placement(f, product=st, matrix=_m((0, 0, z * MM), (1, 0, 0)), is_si=False)
        storeys.append(st)
    api.aggregate.assign_object(f, products=storeys, relating_object=bld)
    g = storeys[0]
    ls = api.material.add_material_set(f, name="Ext 2x6 wall", set_type="IfcMaterialLayerSet")
    for nm, t in (("Siding", 0.3125), ("Sheathing", 0.4375), ("Studs", 5.5), ("Gypsum", 0.5)):
        lay = api.material.add_layer(f, layer_set=ls, material=api.material.add_material(f, name=nm))
        api.material.edit_layer(f, layer=lay, attributes={"LayerThickness": t * MM})
    T = 6.75
    c0, cx, cy = 2.625, 168 - 2.625, 144 - 2.625                    # the centre-line box (2-5/8 in from the framing's outside face)
    pts = [(c0, c0), (c0, cy), (cx, cy), (cx, c0)]                   # clockwise: left, back, right, front
    names = ["A-101", "A-102", "A-103", "A-104"]
    walls = []
    H = 97.125
    for i in range(4):
        s, e = np.array(pts[i]), np.array(pts[(i + 1) % 4])
        L = float(np.linalg.norm(e - s))
        u = (e - s) / L
        w = api.root.create_entity(f, ifc_class="IfcWall", name=names[i])
        api.geometry.edit_object_placement(f, product=w, matrix=_m((s[0] * MM, s[1] * MM, 0), (u[0], u[1], 0)), is_si=False)
        rep = api.geometry.add_wall_representation(f, context=body, length=L * SI, height=H * SI, thickness=T * SI, offset=T / 2 * SI,
                                                   direction_sense="NEGATIVE")
        api.geometry.assign_representation(f, product=w, representation=rep)
        api.geometry.assign_representation(f, product=w, representation=api.geometry.add_axis_representation(
            f, context=axis, axis=((0.0, 0.0), (L * SI, 0.0))))
        api.material.assign_material(f, products=[w], type="IfcMaterialLayerSetUsage", material=ls)
        use = ifcopenshell.util.element.get_material(w, should_skip_usage=False)
        use.DirectionSense = "NEGATIVE"
        use.OffsetFromReferenceLine = T / 2 * MM
        walls.append((w, s, u))
    api.spatial.assign_container(f, products=[w for w, _, _ in walls], relating_structure=g)

    def hole(wall, s, u, centre_x, width, z0, height, cls, ow, oh, sill=None):
        x0 = (centre_x - s[0]) * u[0] - width / 2               # along a front / back wall (u = +-x)
        op = api.root.create_entity(f, ifc_class="IfcOpeningElement", name=f"{wall.Name} hole")
        o = s + u * x0
        api.geometry.edit_object_placement(f, product=op, matrix=_m((o[0] * MM, o[1] * MM, z0 * MM), (u[0], u[1], 0)), is_si=False)
        api.geometry.assign_representation(f, product=op, representation=api.geometry.add_wall_representation(
            f, context=body, length=width * SI, height=height * SI, thickness=12 * SI, offset=-6 * SI))
        api.feature.add_feature(f, feature=op, element=wall)
        unit = api.root.create_entity(f, ifc_class=cls, name=f"{cls[3:]} 1")
        unit.OverallWidth, unit.OverallHeight = ow * MM, oh * MM
        uz = (sill if sill is not None else 0.0) * MM
        api.geometry.edit_object_placement(f, product=unit, matrix=_m((o[0] * MM, o[1] * MM, uz), (u[0], u[1], 0)), is_si=False)
        api.geometry.assign_representation(f, product=unit, representation=api.geometry.add_wall_representation(
            f, context=body, length=ow * SI, height=oh * SI, thickness=2 * SI, offset=-1 * SI))
        api.feature.add_filling(f, opening=op, element=unit)
        api.spatial.assign_container(f, products=[unit], relating_structure=g)
        return unit

    front = walls[3]                                                 # runs right -> left along y = 2-5/8
    door = hole(front[0], front[1], front[2], 39.0, 38.0, 0.0, 82.5, "IfcDoor", 36.0, 80.0)
    door.OperationType = "SINGLE_SWING_RIGHT"
    back = walls[1]                                                  # runs left -> right
    hole(back[0], back[1], back[2], 84.0, 30.5, 41.75, 36.5, "IfcWindow", 30.0, 36.0, sill=42.0)
    sp = api.root.create_entity(f, ifc_class="IfcSpace", name="101")
    sp.LongName = "Bath"
    api.geometry.edit_object_placement(f, product=sp, matrix=_m((0, 0, 0), (1, 0, 0)), is_si=False)
    api.geometry.assign_representation(f, product=sp, representation=api.geometry.add_slab_representation(
        f, context=body, depth=H * SI, polyline=[(6 * SI, 6 * SI), (162 * SI, 6 * SI), (162 * SI, 138 * SI), (6 * SI, 138 * SI)]))
    api.aggregate.assign_object(f, products=[sp], relating_object=g)
    f.write(path)
    return path


def _m(origin, x):
    import numpy as np
    x = np.array(x, dtype=float)
    x /= np.linalg.norm(x)
    z = np.array([0.0, 0.0, 1.0])
    y = np.cross(z, x)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, y, z, origin
    return m


class TestBimIfc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="cozy_ifc_")
        cls.b = proof.proof_house(builtins=False)
        cls.rt = ifc.round_trip(cls.b, cls.d)
        cls.fc_proc = None
        try:                                                         # FreeCAD takes ~30-60 s to wake: start it now, read it last
            cls.fc_proc = ifc.freecad_start(cls.rt["path"])
        except Exception as ex:                                      # noqa: BLE001
            cls.fc_why = str(ex)

    @classmethod
    def tearDownClass(cls):
        if cls.fc_proc is not None and cls.fc_proc.poll() is None:
            cls.fc_proc.kill()
            cls.fc_proc.communicate()
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_round_trip_exact(self):
        r = self.rt
        self.assertTrue(r["ok"], r["differences"] + r["standard"]["differences"])
        self.assertEqual(r["schema"], "IFC4")
        c = r["counts"]
        self.assertEqual((c["IfcWall"], c["IfcDoor"], c["IfcWindow"], c["IfcSpace"], c["IfcRoof"]), (4, 1, 1, 1, 1))
        self.assertEqual(c["IfcSlab"], 3)                            # the floor + two gable slopes
        self.assertEqual((c["IfcOpeningElement"], c["IfcRelVoidsElement"], c["IfcRelFillsElement"]), (2, 2, 2))
        self.assertGreater(r["size"], 1000)

    def test_units_inches(self):
        import ifcopenshell
        import ifcopenshell.util.unit as U
        f = ifcopenshell.open(self.rt["path"])
        self.assertAlmostEqual(U.calculate_unit_scale(f), 0.0254, places=9)
        st = f.by_type("IfcBuildingStorey")[0]
        self.assertEqual(st.Elevation, 0.0)
        sp = f.by_type("IfcSpace")[0]
        q = next(r.RelatingPropertyDefinition for r in sp.IsDefinedBy if r.RelatingPropertyDefinition.is_a("IfcElementQuantity"))
        area = next(x.AreaValue for x in q.Quantities if x.Name == "NetFloorArea")
        self.assertAlmostEqual(area, M.room_info(self.b, self.b["rooms"][0])["area_in2"] / 144.0, places=6)    # square feet
        self.assertAlmostEqual(area, 156.0 * 132.0 / 144.0, delta=0.01)       # 13' x 11' inside the drywall

    def test_plain_ifc_reading(self):
        s = ifc.open(self.rt["path"], use_cozy_psets=False)
        self.assertEqual(len(s["walls"]), 4)
        doors = [o for o in s["openings"] if o["kind"] == "door"]
        wins = [o for o in s["openings"] if o["kind"] == "window"]
        self.assertEqual((len(doors), len(wins), len(s["rooms"])), (1, 1, 1))
        self.assertEqual(doors[0]["wall"], "W1")
        self.assertAlmostEqual(doors[0]["at"], 36.0, delta=SIXTEENTH)
        self.assertAlmostEqual(doors[0]["width"], 36.0, delta=SIXTEENTH)
        self.assertAlmostEqual(doors[0]["height"], 80.0, delta=SIXTEENTH)
        self.assertAlmostEqual(wins[0]["sill"], 42.0, delta=SIXTEENTH)
        for w, g in zip(self.b["walls"], s["walls"]):
            for k in ("start", "end"):
                self.assertLess(math.dist(w[k], g[k]), SIXTEENTH, (w["id"], k, w[k], g[k]))
            self.assertEqual(g["type"], "ext_2x6")
        self.assertEqual([L["elevation"] for L in s["levels"]], [0.0])
        self.assertEqual(s["roofs"][0]["kind"], "gable")
        self.assertAlmostEqual(s["roofs"][0]["pitch"], 6.0)
        self.assertEqual(M.validate(s), [])
        self.assertAlmostEqual(M.room_info(s, s["rooms"][0])["area_ft2"], M.room_info(self.b, self.b["rooms"][0])["area_ft2"], places=2)

    def test_hip_and_shed_roofs(self):
        for kind, ridge in (("hip", None), ("shed", "x"), ("shed", "y")):
            b = copy.deepcopy(self.b)
            b["name"] = f"Proof {kind} {ridge}"
            b["roofs"] = []
            M.add_roof(b, kind, pitch=4, overhang=18, ridge=ridge)
            r = ifc.round_trip(b, self.d)
            self.assertTrue(r["ok"], (kind, r["differences"], r["standard"]["differences"]))
            back = ifc.open(r["path"])
            self.assertEqual(back["roofs"], b["roofs"])
            if kind == "hip":
                self.assertEqual(r["counts"]["IfcBooleanResult"], 4)      # each facet = its slab x its plan outline
                self.assertEqual(r["counts"]["IfcSlab"], 5)
            plain = ifc.open(r["path"], use_cozy_psets=False)
            self.assertEqual(plain["roofs"][0]["kind"], kind)
            self.assertAlmostEqual(plain["roofs"][0]["pitch"], 4.0)
            if ridge:
                self.assertEqual(plain["roofs"][0]["ridge"], ridge)
            g = ifc._geom_reader(r["path"], b)
            self.assertTrue(g["ok"], g)

    def test_guids_stable(self):
        import ifcopenshell
        p1, p2 = os.path.join(self.d, "g1.ifc"), os.path.join(self.d, "g2.ifc")
        ifc.save(self.b, p1)
        ifc.save(copy.deepcopy(self.b), p2)
        g1 = sorted((e.is_a(), e.GlobalId) for e in ifcopenshell.open(p1).by_type("IfcRoot"))
        g2 = sorted((e.is_a(), e.GlobalId) for e in ifcopenshell.open(p2).by_type("IfcRoot"))
        self.assertEqual(g1, g2)
        self.assertEqual(len({g for _, g in g1}), len(g1))          # and all different
        other = proof.proof_house(name="Another house", builtins=False)
        p3 = os.path.join(self.d, "g3.ifc")
        ifc.save(other, p3)
        g3 = {e.GlobalId for e in ifcopenshell.open(p3).by_type("IfcRoot")}
        self.assertFalse(g3 & {g for _, g in g1})

    def test_wall_layer_sets(self):
        """IfcOpenShell only: every IfcWall has a layer set usage whose layers add up to its wall type's"""
        import ifcopenshell
        import ifcopenshell.util.element as E
        f = ifcopenshell.open(self.rt["path"])
        walls = {w["id"]: w for w in self.b["walls"]}
        self.assertEqual(len(f.by_type("IfcWall")), 4)
        for wall in f.by_type("IfcWall"):
            use = E.get_material(wall, should_skip_usage=False)
            self.assertTrue(use.is_a("IfcMaterialLayerSetUsage"), wall.Name)
            want = self.b["wall_types"][walls[wall.Tag]["type"]]["layers"]
            got = use.ForLayerSet.MaterialLayers
            self.assertAlmostEqual(sum(l.LayerThickness for l in got), sum(l["thickness"] for l in want), places=9)
            self.assertEqual([l.Name for l in got], [l["name"] for l in want])
            self.assertAlmostEqual(use.OffsetFromReferenceLine, -0.75, places=9)  # siding + sheathing outside the stud line
            self.assertEqual(use.LayerSetDirection, "AXIS2")
            axis = next(r for r in wall.Representation.Representations if r.RepresentationIdentifier == "Axis")
            self.assertEqual(len(axis.Items[0].Points), 2)

    def test_architect_file(self):
        """millimetres, centre lines, clockwise, no recipes -> our exterior-line walls counter-clockwise, corners meeting"""
        p = architect_file(os.path.join(self.d, "architect.ifc"))
        b = ifc.open(p)
        self.assertEqual(len(b["walls"]), 4, b["ifc_import_notes"])
        self.assertEqual({w["type"] for w in b["walls"]}, {"ext_2x6"})
        self.assertEqual({w["line"] for w in b["walls"]}, {"exterior"})
        x0, y0, x1, y1 = M.footprint(b, "L1")
        for a, e in ((x0, 0), (y0, 0), (x1, 168), (y1, 144)):
            self.assertAlmostEqual(a, e, delta=SIXTEENTH)
        for w in b["walls"]:
            self.assertAlmostEqual(w["height"], 97.125, delta=SIXTEENTH)
            E = M.ends(b, w)
            self.assertNotIn("free", (E["start"]["kind"], E["end"]["kind"]), w)      # all four corners found
        poly = M.outline(b, "L1")
        self.assertTrue(poly.exterior.is_ccw)                                      # turned to our counter-clockwise
        door = next(o for o in b["openings"] if o["kind"] == "door")
        win = next(o for o in b["openings"] if o["kind"] == "window")
        dw = M.find(b, "walls", door["wall"])
        self.assertAlmostEqual(dw["start"][1], 0.0, delta=SIXTEENTH)                  # the front wall
        self.assertAlmostEqual(M.to_world(M.frame(b, dw), door["at"], 0)[0], 39.0, delta=SIXTEENTH)
        self.assertAlmostEqual(door["width"], 36.0, delta=SIXTEENTH)
        self.assertAlmostEqual(door["height"], 80.0, delta=SIXTEENTH)
        self.assertEqual(door["swing"], "in-right")
        self.assertAlmostEqual(M.to_world(M.frame(b, M.find(b, "walls", win["wall"])), win["at"], 0)[0], 84.0, delta=SIXTEENTH)
        self.assertAlmostEqual(win["sill"], 42.0, delta=SIXTEENTH)
        self.assertEqual([round(L["elevation"], 6) for L in b["levels"]], [0.0, 107.125])
        self.assertEqual(len(b["rooms"]), 1)
        self.assertEqual(b["rooms"][0]["name"], "Bath")
        self.assertAlmostEqual(M.room_info(b, b["rooms"][0])["area_ft2"], 156 * 132 / 144, delta=0.01)
        self.assertEqual(M.validate(b), [])
        self.assertTrue(any("wall ends moved" in n for n in b["ifc_import_notes"]))

    @unittest.skipUnless(_has_builtins(), "cozy/bim/builtins.py is not there yet")
    def test_builtins_and_framing(self):
        b = proof.proof_house(name="Proof with built-ins", builtins=True)
        r = ifc.round_trip(b, self.d)
        self.assertTrue(r["ok"], r["differences"] + r["standard"]["differences"])
        self.assertEqual(r["counts"].get("IfcFurniture", 0) + r["counts"].get("IfcSanitaryTerminal", 0), len(b["builtins"]))
        try:
            from cozy.bim import framing  # noqa: F401
        except Exception:
            return
        p = os.path.join(self.d, "framed.ifc")
        s = ifc.save(b, p, framed=True)
        self.assertGreater(s["counts"]["IfcMember"], 50)
        back = ifc.open(p)
        for c in ifc.COLLS:
            self.assertEqual(back[c], b[c], c)
        g = ifc._geom_reader(p, b)
        self.assertTrue(g["ok"], g)

    def test_z_freecad_check(self):
        """last, so FreeCAD (started in setUpClass) has had its minute"""
        if self.fc_proc is None:
            self.skipTest("FreeCAD 1.1 importer unavailable: " + getattr(self, "fc_why", "no FreeCAD 1.1 bin\\python.exe"))
        r = ifc.freecad_check(self.rt["path"], self.b, started=self.fc_proc, timeout=240)
        type(self).fc_proc = None
        if not r["freecad"].get("ok") and "why" in r["freecad"]:
            self.assertTrue(r["geom"]["ok"], r["geom"])
            self.skipTest("FreeCAD importer could not run headless: " + r["freecad"]["why"] + " (IfcOpenShell geometry check passed)")
        self.assertTrue(r["ok"], r)
        c = r["freecad"]["counts"]
        self.assertEqual((c["walls"], c["doors"], c["windows"], c["spaces"], c["roofs"]), (4, 1, 1, 1, 1))
        self.assertGreaterEqual(c["slabs"], 1)
        self.assertEqual(r["freecad"]["wall_box_differences"], [])
        self.assertIn("FreeCAD", r["reader"])


if __name__ == "__main__":
    unittest.main()
