"""The BODY ROUTE (10-22): SolidCraft parts the named importer does not read (sketch-spline extrudes, fillets, Combine cuts by other
bodies, splits, mirrors, reliefs) go to CAM as their exact bodies; the Send report says which part went which way; CAM is ordinary
vector jobs that pass their own audit and CozyCheck. (L10 Lady's Chair, build ladder row #102.)"""
import json
import os
import shutil
import tempfile
import unittest

from common import cleanup, temp_engine

try:
    from cozy.sc import body_route as BR
    HAS_BODY_CLI = BR.cli_has_body()
except Exception:
    HAS_BODY_CLI = False
needs_body_cli = unittest.skipUnless(HAS_BODY_CLI, "needs a solidcraft-cli with the body route (eval --then, cozy.mfg.native_body)")


def _box(fid, name, body, op="new_body", parts=None):
    f = {"id": fid, "name": name, "type": "box", "operation": op, "corner": ["0 in", "0 in", "0 in"], "length": "1 in", "width": "1 in",
         "height": "1 in"}
    if op == "new_body":
        f["body_names"] = [body]
    else:
        f["participants"] = parts or [body]
    return f


def design(features, comps, shop):
    """a design file as the window writes it (only what the classification and the preflight read)"""
    return {"format": "solidcraft/27", "units": "in", "params": [], "features": features
            + [{"id": 900 + i, "name": f"BodyTransfer{i}", "type": "body_transfer", "bodies": [c], "to": 100 + i} for i, c in enumerate(comps)],
            "components": [{"id": 100 + i, "name": c} for i, c in enumerate(comps)],
            "occurrences": [{"name": f"{c}:1", "component": 100 + i, "transform": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]}
                            for i, c in enumerate(comps)],
            "metadata": {"com.ourcozyshop.cozy": {"schema": 1, "order": list(shop), "components": shop}}}


class Classify(unittest.TestCase):
    def test_routes_follow_each_bodys_history(self):
        from cozy.sc import body_route as br
        d = design([
            _box(1, "Box1", "rail"),
            _box(2, "rail:mortise_a", "rail", op="cut"),                      # the named grammar: rail stays named
            {"id": 3, "name": "Extrude1", "type": "extrude", "operation": "new_body", "body_names": ["leg"]},
            _box(4, "Box2", "domino"),
            {"id": 5, "name": "Combine1", "type": "combine", "operation": "cut", "target": "leg", "tools": ["domino"], "keep_tools": True},
            _box(6, "Box3", "seat"),
            {"id": 7, "name": "Fillet1", "type": "fillet", "body": "seat", "radius": "1/2 in"},
            {"id": 8, "name": "Split1", "type": "split", "body": "seat", "body_names": ["seat_back"]},
            {"id": 9, "name": "Mirror1", "type": "mirror", "bodies": ["leg", "domino"], "body_names": ["leg_L", "domino_L"]},
            {"id": 10, "name": "Plane", "type": "construction_plane"},
        ], ["rail", "leg", "domino", "seat", "seat_back", "leg_L", "domino_L"], {})
        touched = {}
        hist, tools = br.history(d, touched)
        r = br.classify(d)
        self.assertEqual(r["rail"], {"route": "named", "why": []})
        self.assertEqual(r["leg"]["route"], "body")
        self.assertEqual(r["leg"]["why"], ["Extrude1 (extrude)", "Combine1 (combine)"])
        self.assertEqual(r["seat"]["why"], ["Fillet1 (fillet)", "Split1 (split)"])
        self.assertIn("Fillet1 (fillet)", r["seat_back"]["why"])                    # a split piece keeps its source's history
        self.assertEqual(r["leg_L"]["why"][-1], "Mirror1 (mirror)")                  # a mirrored copy too
        self.assertEqual(r["domino"]["route"], "named")
        self.assertEqual(tools, {"domino", "domino_L"})                             # a mirrored copy of a Combine tool is a tool body
        self.assertEqual(touched[5], {"leg"})
        self.assertNotIn(10, touched)

    def test_a_cut_through_any_body_shapes_its_target(self):
        """10-23 #136: the arched panel's arch cuts were extrude cuts with participants ["*"] and targets ["panel"]; they went to a
        body named "*", the panel stayed named, and Send refused its rebuild ("differs from SolidCraft's")"""
        from cozy.sc import body_route as br
        d = design([
            _box(1, "panel:tongue", "panel"),
            {"id": 2, "name": "panel:arch_top", "type": "extrude", "operation": "cut", "participants": ["*"], "targets": ["panel"]},
            _box(3, "rail", "rail"),
            {"id": 4, "name": "Extrude9", "type": "extrude", "operation": "cut", "participants": ["*"]},     # no targets: every body
        ], ["panel", "rail"], {})
        r = br.classify(d)
        self.assertEqual(r["panel"]["route"], "body")
        self.assertIn("panel:arch_top (extrude)", r["panel"]["why"])
        self.assertNotIn("*", r)                                                     # never a body called "*"
        self.assertEqual(r["rail"]["route"], "body")                                # a bare "*" cut reaches every body

    def test_a_part_no_feature_names_goes_the_body_route(self):
        """10-23 (Esme Lesson 3): a board drawn in a sketch, extruded and cut with SolidCraft's default names - the export's extrudes
        carry no body_names or targets - died on KeyError 'Body1' in the named importer"""
        from cozy.sc import body_route as br
        d = design([
            {"id": 1, "name": "Sketch1", "type": "sketch"},
            {"id": 2, "name": "Extrude1", "type": "extrude", "operation": "new_body"},
            {"id": 3, "name": "Sketch2", "type": "sketch"},
            {"id": 4, "name": "Extrude2", "type": "extrude", "operation": "cut"},
        ], ["Body1"], {"Body1": {"role": "shelf_side", "grain": "x", "setup": "flat"}})
        r = br.classify(d)
        self.assertEqual(r["Body1"]["route"], "body")
        self.assertIn("no feature names it", r["Body1"]["why"][0])

    def test_preflight_sends_unread_features_to_the_body_route_not_to_the_problems(self):
        from cozy.sc import importer
        shop = {"leg": {"role": "leg", "grain": "y", "setup": "flat"}, "rail": {"role": "rail", "grain": "x", "setup": "flat"}}
        d = design([
            {"id": 1, "name": "Extrude1", "type": "extrude", "operation": "new_body", "body_names": ["leg"]},
            _box(2, "Box1", "rail"),
            {"id": 3, "name": "Combine1", "type": "combine", "operation": "cut", "target": "rail", "tools": ["leg"], "keep_tools": True},
            _box(4, "Box2", "domino"),
            {"id": 5, "name": "Combine2", "type": "combine", "operation": "cut", "target": "rail", "tools": ["domino"], "keep_tools": True},
            _box(6, "Mortise glue room", "leg", op="cut", parts=["leg"]),           # unnamed, but on a body-route part: its body carries it
        ], ["leg", "rail", "domino"], shop)
        self.assertEqual(importer.preflight(d), [])
        # a component with no shop data that is NOT only a tool is still a problem
        d2 = design([_box(1, "Box1", "rail"), _box(2, "Box2", "shelf")], ["rail", "shelf"], {"rail": shop["rail"]})
        self.assertTrue(any("parts without shop data" in p for p in importer.preflight(d2)))
        # an unnamed cut on a NAMED part still asks for its name (the named route's grammar is unchanged)
        d3 = design([_box(1, "Box1", "rail"), _box(2, "Box9", "rail", op="cut")], ["rail"], {"rail": shop["rail"]})
        self.assertTrue(any("<component>:<cut>" in p for p in importer.preflight(d3)))


class CliFind(unittest.TestCase):
    def test_the_installed_cli_wins_over_whatever_the_fork_last_built(self):
        """10-23: the fork's build is what a session last compiled - once an older one (no body route), once an untested branch's -
        so the installed CLI (the full suite passed it) is used; the fork's only when nothing is installed or it is named"""
        from cozy.sc import cli
        d = tempfile.mkdtemp(prefix="cozy_cli_")
        try:
            fork, inst = os.path.join(d, "fork.exe"), os.path.join(d, "installed.exe")
            for p, t in ((fork, 3_000_000), (inst, 2_000_000)):           # the fork's build is the NEWER one
                with open(p, "w") as f:
                    f.write("x")
                os.utime(p, (t, t))
            old = (cli.FORK, cli.INSTALLED, os.environ.pop("COZY_SOLIDCRAFT_CLI", None))
            cli.FORK, cli.INSTALLED = fork, inst
            try:
                self.assertEqual(cli.find(), inst)
                os.environ["COZY_SOLIDCRAFT_CLI"] = fork                       # named: used
                self.assertEqual(cli.find(), fork)
                del os.environ["COZY_SOLIDCRAFT_CLI"]
                os.remove(inst)                                                # nothing installed: the fork's
                self.assertEqual(cli.find(), fork)
            finally:
                cli.FORK, cli.INSTALLED = old[0], old[1]
                if old[2] is not None:
                    os.environ["COZY_SOLIDCRAFT_CLI"] = old[2]
        finally:
            shutil.rmtree(d, ignore_errors=True)


@needs_body_cli
class StoolSend(unittest.TestCase):
    """the stool side (tests/body_route_design.py): a sketch-spline leg, a filleted seat Combine-cut by it, a rail coped to it, a Domino
    loose tenon across the rail / leg joint"""

    @classmethod
    def setUpClass(cls):
        import body_route_design as D
        from cozy.core.api import Cozy
        cls.dir = tempfile.mkdtemp(prefix="cozy_body_")
        cls.export = D.build(cls.dir)
        cls.eng, cls.pd = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.r = cls.c.import_solidcraft("Stool", cls.export, name="Stool")

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)
        cleanup(cls.pd)

    def test_send_report_says_which_route_each_part_took(self):
        r = self.r
        self.assertEqual({n: v["route"] for n, v in r["routes"].items()}, {"seat": "body", "leg": "body", "rail": "body"})
        self.assertEqual(r["routes"]["leg"]["why"], ["Extrude1 (extrude)", "Combine4 (combine)"])
        self.assertEqual(r["routes"]["seat"]["why"], ["Fillet1 (fillet)", "Combine1 (combine)"])
        self.assertEqual(r["tool_bodies"], ["domino"])
        for n, p in r["proof"].items():                                    # SolidCraft's own body, proved
            self.assertEqual(p["route"], "body", n)
            self.assertLess(p["bbox_err_in"], 1e-3, n)
            self.assertLess(p["volume_rel_err"], 1e-3, n)
        self.assertEqual(r["body_jobs"]["jobs"], 5)
        self.assertEqual(r["body_jobs"]["blocked"], [])
        hand = " ".join(r["body_jobs"]["hand_work"])
        # the slot's mouth on the leg's leaning back edge (0.009 cu in) is cut by the back edge's own 0.7 in pocket: each gap goes to
        # the side that reaches it from nearest (window #157 follow-up). It used to go to the leg's END first, which had no floor
        # behind it, and was listed as wood no setup reaches; once visibility was exact the end saw a 6.5 in floor there instead and
        # it became a pocket no bit fits
        self.assertNotIn("leg: ", hand.replace("leg back edge", ""))
        self.assertIn("leg back edge: the 0.25 bit leaves", hand)

    def test_cam_tree_is_the_parts_body_jobs(self):
        t = self.c.cam_tree("Stool")
        self.assertTrue(t["body"])
        labels = [s["label"] for s in t["setups"]]
        self.assertEqual([s["type"] for s in t["setups"]], ["flat"] * 5 + ["leaf"])     # flat blanks, then edge work, then the leaf
        self.assertTrue(any("Seat blank - BOTTOM face" in x for x in labels), labels)
        ops = {s["label"]: [o["label"] for o in s["ops"]] for s in t["setups"]}
        seat_b = next(v for k, v in ops.items() if "Seat blank - BOTTOM" in k)
        self.assertEqual(seat_b, ["Bottom Shape Rough", "Bottom Shape", "Bottom Pocket 0.750 Deep", "Bottom Pocket 0.750 Deep Rest", "Cutout"])
        self.assertEqual(next(v for k, v in ops.items() if "Back Edge" in k), ["Pocket 0.700 Deep"])
        self.assertEqual(next(v for k, v in ops.items() if "End B" in k), ["Pocket 0.775 Deep"])
        self.assertEqual(t["tool_bodies"], ["domino"])

    def test_the_model_shows_the_exact_bodies(self):
        from cozy.core.api import FC_LOCK
        with FC_LOCK:
            des = self.eng.design("Stool")
            cl = des.cut_list()
        self.assertEqual(sorted(r["part"] for r in cl), ["leg", "rail", "seat"])
        seat = next(r for r in cl if r["part"] == "seat")
        self.assertEqual((seat["T"], seat["W"], seat["L"]), (1.0, 6.5, 8.0))
        for key in ("stool/seat", "stool/leg", "stool/rail"):
            p = des.proof(key)
            self.assertEqual(p["route"], "body")
            sc = self.r["proof"][key.split("/")[1]]["sc_volume_in3"]
            self.assertLess(abs(p["volume"] - sc) / sc, 1e-3, key)     # FreeCAD's STEP read vs SolidCraft's own measure of B-spline faces

    def test_every_program_passes_its_audit_and_cozycheck_then_publishes(self):
        from cozy.cam import workspace as W
        out = W.generate_all(self.c, "Stool", lambda *a: None)
        t = self.c.cam_tree("Stool")
        bad = [(s["label"], o["label"], o["status"]) for s in t["setups"] for o in s["ops"] if o["light"] != "green"]
        self.assertEqual(bad, [], out)
        self.assertTrue(t["all_green"])
        dest = tempfile.mkdtemp(prefix="cozy_body_pub_")
        try:
            m = W.publish(self.c, "Stool", dest)
            self.assertEqual(len(m["jobs"]), 5)
            with open(m["hand_work"], encoding="utf-8") as f:
                txt = f.read()
            self.assertIn("domino", txt)
            files = [f for _, _, fs in os.walk(dest) for f in fs if f.endswith(".nc")]
            self.assertEqual(len(files), 11)
            self.assertTrue(all(f.startswith(t["date"]) and "_" not in f for f in files), files)   # plain names (Joe 10-14)
        finally:
            shutil.rmtree(dest, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
