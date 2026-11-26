"""R2-0: the door designed in SolidCraft (our fork's CLI) -> file.export json -> cozy.sc importer -> our model and CAM.

The importer must give EXACTLY what our own part type gives (same definitions, bit for bit), prove every body against SolidCraft's
kernel, and refuse what it cannot prove. The joinery programs from the imported door equal River's line for line (the whole
10-program run: scripts/r2_door_proof.py, and the COZY_SLOW test below)."""
import copy
import json
import os
import shutil
import tempfile
import unittest

from common import MAP, cleanup, needs_g, temp_engine
from cozy.parts import frame_panel_door as fpd

try:
    from cozy.sc import cli
    cli.find()
    HAS_SC = True
except FileNotFoundError:
    HAS_SC = False
needs_sc = unittest.skipUnless(HAS_SC, "needs solidcraft-cli (the fork's build or the portable 0.15.0)")
RIVER = r"/path/to/shop-drive\River\Fusion 360 Post\Cozy CAD Door Test\NC"


def make_door(d, params=None):
    from cozy.sc import door_script
    door_script.write(os.path.join(d, "door_script.json"), params, export="door_sc.json")
    cli.run_script(os.path.join(d, "door_script.json"), save=os.path.join(d, "door.solidcraft"), results=os.path.join(d, "results.json"))
    cli.evaluate(os.path.join(d, "door_sc.json"), os.path.join(d, "door_sc.eval.json"))
    return os.path.join(d, "door_sc.json")


class Expr(unittest.TestCase):
    def test_units_and_strictness(self):
        from cozy.sc import expr
        P = expr.Params([dict(name="W", expr="10.375 in", unit="mm"), dict(name="S", expr="50.8 mm", unit="mm"),
                         dict(name="K", expr="0.011", unit=""), dict(name="G", expr="(W - 2 * S) * K / 2 + 0.01 in", unit="mm")])
        self.assertEqual(P.get("S").v, 2.0)
        self.assertAlmostEqual(P.get("G").v, 6.375 * 0.011 / 2 + 0.01, 15)
        self.assertAlmostEqual(expr.evaluate("atan(1)", P.get).v, 0.7853981633974483, 15)
        for bad in ("W + 5", "2 * K", "W * W"):                     # SolidCraft would guess a unit; we refuse
            with self.assertRaises(expr.ExprError):
                expr.length(bad, P.get)
        with self.assertRaises(expr.ExprError):
            expr.Params([dict(name="A", expr="2", unit="mm")]).get("A")
        # mixed numbers, read exactly as the fork reads them (SolidCraft's 2 1/8" + the fork's dash form 17-7/8)
        for s, v in (("17-7/8 in", 17.875), ('17-7/8"', 17.875), ("17 7/8 in", 17.875), ('-1-1/4"', -1.25), ('2 1/8"', 2.125)):
            self.assertAlmostEqual(expr.length(s, P.get), v, 12, s)
        self.assertAlmostEqual(expr.length("W - 7 in / 8", P.get), 10.375 - 0.875, 12)    # an expression stays an expression
        # a unit after a fraction takes the whole fraction, as SolidCraft reads it (10-23: Send refused a 3/4 in extrude as a 1/length)
        for s, v in (("3/4 in", 0.75), ("-1/4 in", -0.25), ("(3/4) in", 0.75), ("2 * 3/4 in", 1.5), ("19.05 mm", 0.75), ("3/8 in + 1/16 in", 0.4375)):
            self.assertAlmostEqual(expr.length(s, P.get), v, 12, s)
        for s in ("17-7/8 + 1", "W-1/2", "2 3/2"):
            self.assertIsNone(expr.mixed_number(s), s)
        with self.assertRaises(expr.ExprError):
            expr.length("17-7/8", P.get)                                                  # no unit: refused, never guessed
        with self.assertRaises(expr.ExprError):
            expr.Params([dict(name="A", expr="B + 1 in", unit="mm"), dict(name="B", expr="A", unit="mm")]).get("A")



class UnitlessNamesFeature(unittest.TestCase):
    """L20 (Rowan review, S2): a unit-less geometry number is refused naming the feature it is in, so Joe knows which one to fix."""

    def test_unitless_box_size_names_the_feature(self):
        from cozy.sc import expr, importer
        d = {"format": "solidcraft/x", "units": "in", "params": [], "metadata": {importer.META_KEY: {"components": {"rail": {}}}},
             "components": [{"id": "rail", "name": "rail"}],
             "features": [{"id": "f1", "type": "box", "name": "rail", "operation": "new_body", "body_names": ["rail"],
                           "corner": ["0 in", "0 in", "0 in"], "length": "5", "width": "2 in", "height": "0.75 in"},
                          {"id": "f2", "type": "body_transfer", "to": "rail", "bodies": ["rail"]}]}
        tmp = tempfile.mkdtemp(prefix="cozy_l20_")
        try:
            ex, ev = os.path.join(tmp, "d.json"), os.path.join(tmp, "d.eval.json")
            with open(ex, "w", encoding="utf-8") as f:
                json.dump(d, f)
            with open(ev, "w", encoding="utf-8") as f:
                json.dump({"timeline": [], "params": [], "sketches": []}, f)
            with self.assertRaises(expr.ExprError) as cm:
                importer.read_design(ex, ev)
            self.assertEqual(str(cm.exception), "rail: '5' is a unit-less number, a length was expected - give it its unit")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@needs_sc
class SameFilledInName(unittest.TestCase):
    """#236 (Sawyer, S3): two untitled Sends whose doc name the window fills in alike reach the engine as ONE doc. The second
    caller is refused with the lock's own message (store.require_lock, unchanged), BEFORE SolidCraft evaluates the design: no
    .eval.json is written for a Send that was never going to land. Red/green pending: Windows gate (shapely)."""

    def test_second_send_to_a_locked_filled_in_name_is_refused_before_the_eval(self):
        from cozy.core.api import Cozy
        from cozy.core.store import Locked
        d = tempfile.mkdtemp(prefix="cozy_236_")
        eng, pd = temp_engine()
        try:
            first = make_door(d)
            Cozy("Rowan", eng).import_solidcraft("Door", first)              # the first untitled Send: Door, locked to Rowan
            other = os.path.join(d, "second", "Door.json")
            os.makedirs(os.path.dirname(other))
            shutil.copy2(first, other)                                       # a fresh export: no .eval.json beside it yet
            ev = os.path.splitext(other)[0] + ".eval.json"
            self.assertFalse(os.path.exists(ev))
            with self.assertRaises(Locked) as cm:
                Cozy("GPT", eng).import_solidcraft("Door", other)
            since = eng.store.lock_info("Door")["since_hm"]
            self.assertEqual(str(cm.exception), f"Door is locked by Rowan since {since}")
            self.assertFalse(os.path.exists(ev), "a refused Send never runs SolidCraft's evaluation")
        finally:
            cleanup(pd)
            shutil.rmtree(d, ignore_errors=True)

@needs_sc
class ImportDoor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="cozy_sc_")
        cls.export = make_door(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)

    def test_identical_to_our_part_type(self):
        from cozy.sc import importer
        d = importer.read_design(self.export)
        ref = fpd.build()
        for k in ("definitions", "occurrences", "joints", "size"):
            self.assertTrue(same(d[k], ref[k]), k)
        self.assertEqual(sorted(d["proof"]), ["panel", "rail_bot", "rail_top", "stile_L", "stile_R"])
        for p in d["proof"].values():
            self.assertLess(p["volume_rel_err"], 1e-9)
            self.assertEqual(p["faces"], p["sc_faces"])

    def test_a_plain_raised_panel_door_has_no_carving(self):
        """10-22 L11 #111: New Plain Door - the same door without the carving pocket or its relief, proved part for part"""
        from cozy.sc import door_script, importer
        d = tempfile.mkdtemp(prefix="cozy_plain_")
        try:
            door_script.write(os.path.join(d, "s.json"), None, export="plain.json", carving=False)
            cli.run_script(os.path.join(d, "s.json"), save=os.path.join(d, "plain.solidcraft"), results=os.path.join(d, "r.json"))
            cli.evaluate(os.path.join(d, "plain.json"), os.path.join(d, "plain.eval.json"))
            got = importer.read_design(os.path.join(d, "plain.json"), os.path.join(d, "plain.eval.json"))
            self.assertEqual(sorted(got["proof"]), ["panel", "rail_bot", "rail_top", "stile_L", "stile_R"])
            defs = json.dumps(got["definitions"])
            self.assertNotIn("relief_seat", defs)
            self.assertNotIn("carving", defs)
        finally:
            cleanup(d)

    def test_second_size_identical(self):
        """a different door (14 x 22, 2-1/4 frame, bigger carving): SolidCraft's formulas and our part type still agree exactly"""
        from cozy.sc import importer
        P = dict(DoorWidth=14.0, DoorHeight=22.0, FrameWidth=2.25, CarvingWidth=5.0, CarvingHeight=13.0)
        d2 = tempfile.mkdtemp(prefix="cozy_sc2_")
        try:
            d = importer.read_design(make_door(d2, P))
            ref = fpd.build(P)
            for k in ("definitions", "occurrences", "size"):
                self.assertTrue(same(d[k], ref[k]), k)
        finally:
            cleanup(d2)

    def _tampered(self, fn):
        from cozy.sc import importer
        d = tempfile.mkdtemp(prefix="cozy_sct_")
        try:
            x = json.load(open(self.export))
            fn(x)
            p = os.path.join(d, "t.json")
            json.dump(x, open(p, "w"))
            shutil.copy(os.path.splitext(self.export)[0] + ".eval.json", os.path.join(d, "t.eval.json"))
            with self.assertRaises(importer.ImportRefused) as cm:
                importer.read_design(p, os.path.join(d, "t.eval.json"))
            return str(cm.exception)
        finally:
            cleanup(d)

    def test_refuses_what_it_cannot_prove(self):
        def feat(x, name):
            return next(f for f in x["features"] if f["name"] == name)
        # a cut moved in the export but not in SolidCraft's numbers -> the proof fails
        m = self._tampered(lambda x: feat(x, "stile_L:mortise_bot")["corner"].__setitem__(2, "2 in"))
        self.assertIn("differs from SolidCraft", m)
        # an unnamed cut
        self.assertIn("<component>:<cut>", self._tampered(lambda x: feat(x, "panel:carving_seat").__setitem__("name", "Box9")))
        # a cut whose name says nothing
        self.assertIn("does not say", self._tampered(lambda x: feat(x, "panel:carving_seat").__setitem__("name", "panel:thing")))
        # no shop data
        self.assertIn("metadata", self._tampered(lambda x: x["metadata"].pop("com.ourcozyshop.cozy")))
        # a 'mirror' that is not one: the left stile claims to mirror the bottom rail
        def bad_mirror(x):
            c = x["metadata"]["com.ourcozyshop.cozy"]["components"]["stile_L"]
            c["mirror_of"] = "rail_bot"
        self.assertIn("role", self._tampered(bad_mirror))

    def test_one_click_mortise_and_tenon(self):
        """7i.1: COZY > Mortise and Tenon in SolidCraft -> the engine reads the rail's integral tenon as stock + named shoulders (what
        our CAM reads) and the stile's mortise; every body proved against SolidCraft"""
        from cozy.cam import from_model as fm
        from cozy.core.api import Cozy
        from cozy.sc import importer
        d = tempfile.mkdtemp(prefix="cozy_scj_")
        eng, pd = temp_engine()
        try:
            box = lambda n, c, l, w, h: {"command": "solid.box", "params": {"corner": c, "length": l, "width": w, "height": h, "body_name": n}}
            shop = {"schema": 1, "assembly": "frame", "order": ["stile", "rail"], "components": {
                "stile": {"role": "stile", "cutlist": "Stile", "grain": "z", "setup": "flat"},
                "rail": {"role": "rail", "cutlist": "Rail", "grain": "x", "setup": "flat"}}, "joints": []}
            cmds = [{"command": "document.units", "params": {"units": "in"}},
                    box("stile", ["0 in", "0 in", "0 in"], "2 in", "0.875 in", "17.875 in"),
                    box("rail", ["2 in", "0 in", "0 in"], "6 in", "0.875 in", "2 in"),
                    {"command": "document.metadata.set", "params": {"key": "com.ourcozyshop.cozy", "value": shop}},
                    {"command": "cozy.joint", "params": {"a": "stile", "b": "rail", "thick": 0.3125}},
                    {"command": "component.from_bodies", "params": {"bodies": ["stile", "rail"]}},
                    {"command": "file.export", "params": {"path": "frame.json", "format": "json"}}]
            json.dump({"commands": cmds}, open(os.path.join(d, "s.json"), "w"))
            cli.run_script(os.path.join(d, "s.json"))
            r = importer.read_design(os.path.join(d, "frame.json"))
            self.assertEqual(sorted(r["proof"]), ["rail", "stile"])
            rail = r["definitions"]["rail"]
            self.assertEqual([round(v, 6) for v in rail["stock"]], [6.875, 0.875, 2.0])         # the tenon is in the stock
            self.assertEqual(sorted(c["kind"] for c in rail["cuts"]), ["tenon_shoulder"] * 4)
            st = r["definitions"]["stile"]["cuts"]
            self.assertEqual([c["name"] for c in st], ["mortise_rail"])
            self.assertEqual([round(v, 4) for v in st[0]["box"][3:]], [0.9375, 0.3225, 1.26])    # 7/8 + 1/16 deep, tenon + fit
            c = Cozy("Rowan", eng)
            c.import_solidcraft("Frame", os.path.join(d, "frame.json"))
            ten = fm.tenons(eng.design("Frame"), "frame/rail")
            self.assertEqual([(t["tw"], t["tt"], t["tl"], t["centred"]) for t in ten], [(1.25, 0.3125, 0.875, True)])
        finally:
            cleanup(d)
            cleanup(pd)

    def test_freecad_fallback_when_solidcraft_fails(self):
        """plan 7a: a failed SolidCraft feature on a body we can rebuild -> our FreeCAD body, a STEP for the window, a bug-log line"""
        from cozy.sc import importer
        d = tempfile.mkdtemp(prefix="cozy_scf_")
        try:
            shutil.copy(self.export, os.path.join(d, "t.json"))
            ev = json.load(open(os.path.splitext(self.export)[0] + ".eval.json"))
            for t in ev["timeline"]:
                if t["name"] == "panel:carving_seat":
                    t["error"] = "boolean failed (injected by the test)"
            json.dump(ev, open(os.path.join(d, "t.eval.json"), "w"))
            with self.assertRaises(importer.ImportRefused):
                importer.read_design(os.path.join(d, "t.json"), os.path.join(d, "t.eval.json"))
            log = os.path.join(d, "fallbacks.jsonl")
            r = importer.read_design(os.path.join(d, "t.json"), os.path.join(d, "t.eval.json"), allow_fallback=True, fallback_log=log)
            self.assertEqual(r["proof"]["panel"]["fallback"], "freecad")
            self.assertNotIn("fallback", r["proof"]["stile_R"])
            self.assertTrue(os.path.getsize(r["proof"]["panel"]["step"]) > 1000)
            line = json.loads(open(log).read().splitlines()[-1])
            self.assertEqual(line["body"], "panel")
            self.assertIn("injected", line["why"])
            self.assertTrue(same(r["definitions"], fpd.build()["definitions"]))      # CAM sees the same model
        finally:
            cleanup(d)

    def test_relief_body_sits_in_its_seat_and_is_display_only(self):
        """plan 3h: the carving as a light mesh at real size in its seat; a design that carries it still imports the same parts"""
        from cozy.cam import from_model as fm
        from cozy.core.api import Cozy
        from cozy.sc import door_script, importer
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.import_solidcraft("SC Door", self.export, reliefs={"door_field": MAP})
            self.assertEqual(c.relief_slots("SC Door")[0]["w_in"], 3.6365)
            m = c.relief_display("SC Door", "door_field")
            seat = next(t for t in fm.placed_cuts(eng.design("SC Door"), "door/panel") if t["kind"] == "relief_seat")["box"]
            lo, hi = m["bbox_mm"]
            for i, (a, b) in enumerate(((0, 3), (2, 5))):
                ax = (0, 2)[i]
                self.assertAlmostEqual(lo[ax], seat[a] * 25.4, 3)
                self.assertAlmostEqual(hi[ax], (seat[a] + seat[b]) * 25.4, 3)
            self.assertAlmostEqual(hi[1], (seat[1] + seat[4]) * 25.4, 3)                # the seat floor
            self.assertGreaterEqual(lo[1], seat[1] * 25.4 - 1e-6)                        # never proud of the field face
            cmds = door_script.commands() + [{"command": "file.insert_mesh", "params": {"path": m["path"], "name": "relief door_field"}},
                                             {"command": "file.export", "params": {"path": "with_mesh.json", "format": "json"}}]
            json.dump({"commands": cmds}, open(os.path.join(d, "s.json"), "w"))
            cli.run_script(os.path.join(d, "s.json"))
            r = importer.read_design(os.path.join(d, "with_mesh.json"))
            self.assertEqual(sorted(r["proof"]), ["panel", "rail_bot", "rail_top", "stile_L", "stile_R"])
            self.assertTrue(same(r["definitions"], fpd.build()["definitions"]))
        finally:
            cleanup(d)

    def test_engine_import_and_parameters_live_in_solidcraft(self):
        from cozy.core.api import Cozy
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.import_solidcraft("SC Door", self.export, reliefs={"door_field": MAP})
            self.assertTrue(r["created"])
            self.assertEqual(r["source"], "assets/sc_door_sc_v1.json")
            again = c.import_solidcraft("SC Door", self.export)       # same export -> same source, no new version
            self.assertEqual(again["source"], r["source"])
            t = c.tree("SC Door")
            vols = {n["name"]: n["volume"] for n in t["children"]}
            for k, p in r["proof"].items():
                self.assertAlmostEqual(vols[k], p["sc_volume_in3"], 5)
            self.assertEqual([n["side"] for n in t["children"]], [None, "LEFT", None, None, None])
            with self.assertRaises(ValueError):
                c.set_parameter("SC Door", "DoorWidth", 11)
            rules = {r["rule"]: r["light"] for r in c.shop_rules("SC Door")["rules"]}      # 7i.2: Joe's standing rules as lights
            self.assertEqual(rules["solid wood only"], "green")
            self.assertEqual(rules["wood movement on panels"], "green")
            self.assertEqual(rules["structure first (225 lbf)"], "grey")
            self.assertEqual(rules["program names = date + what"], "green")
            cam = c.cam_tree("SC Door")                               # the CAM workspace (COZY tab) reads it as a door
            self.assertEqual([s["type"] for s in cam["setups"]], ["leaf", "flat", "flat", "flat", "flat", "carving"])
        finally:
            cleanup(d)

    @needs_g
    def test_joinery_programs_identical_to_river(self):
        from cozy.cam import door_cam
        from cozy.core.api import Cozy
        from cozy.plugins import loader
        from test_m1_cam import body
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.import_solidcraft("SC Door", self.export, reliefs={"door_field": MAP})
            jin, rin, meta = door_cam.plan(c, "SC Door", relief_map=MAP, work=os.path.join(d, "prep"))
            self.assertEqual(meta["relief"]["cells"], [176, 169, 364, 1125])
            st = c.wait(loader.run(c, "joinery", jin, out_dir=os.path.join(d, "j")), 600)
            self.assertEqual(st["status"], "done", st.get("error"))
            self.assertTrue(st["result"]["result"]["all_pass"])
            for w in ("Stile Left", "Stile Right", "Rail Bottom", "Rail Top", "Rail Tenons"):
                f = f"10-17-2026 Dresser Door {w}.nc"
                ref = os.path.join(RIVER, f)
                if os.path.exists(ref):
                    self.assertEqual(body(os.path.join(d, "j", f)), body(ref), w)
        finally:
            cleanup(d)


def _norm(x):
    """drop the free-text fields our import words differently (why / note / source); every number is compared exactly"""
    if isinstance(x, dict):
        return {k: _norm(v) for k, v in x.items() if k not in ("why", "note", "source")}
    if isinstance(x, list):
        return [_norm(v) for v in x]
    return x


def same(a, b):
    return json.dumps(_norm(a), sort_keys=True) == json.dumps(_norm(b), sort_keys=True)


@unittest.skipUnless(os.environ.get("COZY_SLOW") and HAS_SC, "set COZY_SLOW=1 for the whole SolidCraft door run (about 4 min)")
class WholeDoorFromSolidCraft(unittest.TestCase):
    def test_ten_programs_identical_to_river(self):
        import subprocess
        import sys
        d = tempfile.mkdtemp(prefix="cozy_r2_")
        try:
            r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts",
                                                             "r2_door_proof.py"), d], capture_output=True, text=True, timeout=1800)
            self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
            rep = json.load(open(os.path.join(d, "r2_proof.json")))
            self.assertTrue(rep["identical_10_of_10"])
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()

class Preflight(unittest.TestCase):
    """10-22 L10 #102/#103: everything the design file shows is in the way comes out at once, before the evaluation."""

    def test_every_problem_in_one_message_before_evaluating(self):
        from cozy.sc import importer
        d = {"format": "solidcraft/1", "units": "in", "params": [], "metadata": {},
             "components": [], "occurrences": [],
             "features": [{"type": "sketch", "id": 1, "name": "Rear Leg Lower"},
                          {"type": "extrude", "name": "Extrude1"},
                          {"type": "fillet", "name": "Fillet1"},
                          {"type": "box", "name": "Box1", "operation": "new_body", "body_names": ["seat"]},
                          {"type": "box", "name": "seat:notch", "operation": "cut", "participants": ["seat"]}]}
        problems = importer.preflight(d)
        text = " | ".join(problems)
        self.assertIn("no shop data yet", text)
        # 10-22 body route: a feature the named grammar does not read sends its part to the body route (its exact SolidCraft body,
        # cozy/sc/body_route.py) - it is no longer a problem to fix
        self.assertNotIn("Extrude1", text)
        self.assertNotIn("Fillet1", text)
        self.assertIn("no components", text)
        self.assertNotIn("seat:notch", text, "a named cut of its own part is read")
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "d.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            with self.assertRaises(importer.ImportRefused) as e:
                importer.read_design(path, os.path.join(tmp, "never.eval.json"))
            self.assertIn("thing(s) to fix", str(e.exception))
            self.assertFalse(os.path.exists(os.path.join(tmp, "never.eval.json")), "refused before evaluating")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class SketchesInUse(unittest.TestCase):
    """10-22 L11 #108: a sketch whose features are all suppressed doesn't block Send."""

    def test_only_sketches_an_active_feature_reads(self):
        from cozy.sc import importer
        d = {"features": [
            {"type": "sketch", "id": 3, "name": "Arch"},
            {"type": "sketch", "id": 4, "name": "Panel"},
            {"type": "sketch", "id": 9, "name": "Doodle"},
            {"type": "extrude", "name": "ArchCut", "suppressed": True, "profiles": [{"type": "profile", "sketch": 3, "index": 0}]},
            {"type": "extrude", "name": "PanelCut", "profiles": [{"type": "profile", "sketch": 4, "index": 0}]},
            {"type": "loft", "name": "rail:field", "sections": [{"sketch": 4}, {"sketch": 4}]}]}
        self.assertEqual(importer._sketches_in_use(d), {4})
