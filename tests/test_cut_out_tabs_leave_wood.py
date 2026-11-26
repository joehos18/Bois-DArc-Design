"""T3 (11-17-2026), on top of T1b: the body route (cozy/cam/body_jobs.py) and the Drawer Bins add-in (cozy/addins_b_api.py) can give
their cut-outs a tab that leaves wood for the bit they chose. OPT-IN ONLY.

The body route picks T1, the 1/2 in bit, for a part thicker than the 1/4 in bit reaches, and the Drawer Bins cut their bins with
T1; both keep the default tab, 3/8 in of PATH, which leaves no wood under a 1/2 in bit (T1 fails those cut-outs: the Stool and
Winfit engine tests are red under T1, and stay red with nothing set).
THE RULE: the shop's CAM default cut_out_tabs_leave_wood (cam_defaults.json in the shop's data, read strictly: true / false / nothing;
anything else is refused before anything is made).
  * nothing set, or false: every op and every program is exactly as before - no cut-out op carries tab_width_is_wood;
  * true: every cut-out these two write carries tab_width_is_wood ON (T2), so each tab leaves its width typed (3/8 in) of wood
    across the cut, whatever bit was chosen. The Stool, Winfit and Drawer Bins jobs then go green through Generate (own audit +
    CozyCheck) and publish.
Whether it becomes the default is Joe's decision. Wood is measured from the written programs by tests/test_tabs_hold.py's reader
and grid and tests/test_tabs_hold_parts.py's joins."""
import json
import os
import shutil
import tempfile
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.libs.shop import Shop
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import workspace as W
from test_body_route import needs_body_cli
from test_tabs_hold import m_lifts
from test_tabs_hold_parts import m_joined

KEY = "cut_out_tabs_leave_wood"
SWITCH = "tab_width_is_wood"
UNSET = object()


def engine(value=UNSET):
    """a throwaway engine with its OWN copy of the shop data; value: what Joe set for cut_out_tabs_leave_wood (UNSET: nothing)"""
    eng, d = temp_engine()
    root = os.path.join(d, "_shopdata")
    shutil.copytree(eng.shop.root, root, ignore=shutil.ignore_patterns("freelib", "pictures"))
    if os.path.exists(os.path.join(root, "cam_defaults.json")):
        os.remove(os.path.join(root, "cam_defaults.json"))
    if value is not UNSET:
        with open(os.path.join(root, "cam_defaults.json"), "w", encoding="utf-8") as f:
            json.dump({KEY: value}, f)
    eng.shop = Shop(root)
    return eng, d


def cut_out_ops(c, doc):
    return [o for o in c.store.recipe(doc)["ops"] if o["type"] == "profile" and o.get("side", "outside") == "outside"
            and o.get("label") == "Cutout"]


def written(c, doc, kind="profile", label="Cutout"):
    """[(file, spec, program, setup)] for the job's programs of that kind, written as workspace._generate writes them"""
    from cozy.m3_api import _planner
    out, d = [], tempfile.mkdtemp(prefix="t3_")
    for s in _planner(c, doc)(c, doc)["setups"]:
        for p in s["programs"]:
            if p["kind"] == kind and (label is None or p["label"] == label):
                segs, spec = W.build(p, s)
                f = os.path.join(d, p["file"])
                PG.write(f, segs, "TEST", "t3", "t3", p["tool"], "a", "d", "s", "1")
                out.append((f, spec, p, s))
    return out


def sha(f):
    import hashlib
    return hashlib.sha256(open(f, "rb").read()).hexdigest()


class DrawerBins(unittest.TestCase):
    ARGS = dict(cols=2, rows=2, bins="1x1:2, 2x1:1", date="11-17-2026")

    def make(self, value=UNSET, name="Shop Bins REVIEW ONLY NOT FOR MACHINE"):
        eng, d = engine(value)
        self.addCleanup(cleanup, d)
        c = Cozy("Rowan", eng)
        jobs = c.drawer_bins(name, **self.ARGS)["jobs"]
        return c, jobs

    def test_nothing_set_is_read_as_off_and_writes_what_it_wrote_before(self):
        eng, d = engine()
        self.addCleanup(cleanup, d)
        self.assertIsNone(eng.shop.cam_default(KEY))
        c, jobs = self.make()
        self.assertEqual(len(jobs), 3)
        for j in jobs:
            for o in c.store.recipe(j)["ops"]:
                self.assertNotIn(SWITCH, o, j)
        top = [j for j in jobs if j.endswith("Bins")][0]
        (f, spec, p, s), = written(c, top)
        self.assertEqual(p["tool"], 1)
        self.assertNotIn(SWITCH, p["eff"])
        self.assertEqual({round(L["length"], 3) for L in m_lifts(f, s["stock"][4])} - {0.375}, set())     # today's 3/8 lifts
        a = sim.audit(f, spec)
        self.assertFalse(a["pass_"])                          # as under T1 / T1b: the 1/2 in bit leaves no wood
        self.assertEqual(a["tabs"]["hold"], 0)

    def test_false_is_the_same_as_nothing_set_byte_for_byte(self):
        c0, jobs0 = self.make()
        c1, jobs1 = self.make(False)
        c2, jobs2 = self.make("false")
        for j0, j1, j2 in zip(jobs0, jobs1, jobs2):
            for (f0, *_), (f1, *_), (f2, *_) in zip(written(c0, j0, label=None), written(c1, j1, label=None), written(c2, j2, label=None)):
                self.assertEqual(sha(f0), sha(f1), j0)
                self.assertEqual(sha(f0), sha(f2), j0)
            self.assertEqual(c0.store.recipe(j0)["ops"], c1.store.recipe(j1)["ops"])

    def test_a_value_it_does_not_know_is_refused_before_anything_is_made(self):
        for bad in ("maybe", "wood", 2, "3/8", [True]):
            with self.subTest(value=bad):
                eng, d = engine(bad)
                self.addCleanup(cleanup, d)
                c = Cozy("Rowan", eng)
                with self.assertRaisesRegex(ValueError, "cut_out_tabs_leave_wood must be true or false"):
                    c.drawer_bins("Refused REVIEW ONLY NOT FOR MACHINE", **self.ARGS)
                self.assertFalse(c.store.exists("Refused REVIEW ONLY NOT FOR MACHINE Bins"))
                self.assertFalse(c.store.exists("Refused REVIEW ONLY NOT FOR MACHINE Baseplate"))

    def test_on_every_cut_out_carries_the_switch_and_every_bin_is_held(self):
        for on in (True, "true", "yes"):
            with self.subTest(value=on):
                c, jobs = self.make(on)
                outs = [o for j in jobs for o in cut_out_ops(c, j)]
                self.assertEqual(len(outs), 2)                # the baseplate's and the bins'
                self.assertTrue(all(o.get(SWITCH) is True for o in outs))
                top = [j for j in jobs if j.endswith("Bins")][0]
                (f, spec, p, s), = written(c, top)
                T = float(s["stock"][4])
                self.assertIs(p["eff"].get(SWITCH), True)
                lifts = m_lifts(f, T)
                self.assertTrue(lifts)
                self.assertTrue(all(abs(L["length"] - 0.875) < 0.002 for L in lifts), [L["length"] for L in lifts])   # 3/8 + 1/2
                bins = W.G.polys(spec["region"])
                self.assertEqual(m_joined(f, 0.5, T, bins, s["stock"][:4]), [True] * len(bins))
                a = sim.audit(f, spec)
                self.assertTrue(a["pass_"], a["fails"])
                self.assertEqual(a["tabs"]["loose_parts"], 0)

    def test_on_the_drawer_bins_go_green_and_publish(self):
        c, jobs = self.make(True)
        for j in jobs:
            r = c.wait(c.vector_generate(j), 3600)
            self.assertEqual(r["status"], "done", r.get("error"))
            t = c.vector_tree(j)
            self.assertTrue(t["all_green"], [(q["label"], q["status"]) for s in t["setups"] for q in s["programs"] if q["light"] != "green"])
            out = os.path.join(tempfile.mkdtemp(prefix="t3pub_"), "NC")
            self.addCleanup(shutil.rmtree, os.path.dirname(out), True)
            self.assertTrue(c.vector_publish(j, out)["programs"])


class TheSwitchReader(unittest.TestCase):
    def test_read_strictly(self):
        from cozy.cam.body_jobs import tabs_leave_wood
        for v, want in ((None, False), (False, False), ("false", False), ("off", False), (0, False),
                        (True, True), ("true", True), ("YES", True), (1, True)):
            with self.subTest(value=v):
                eng, d = engine(UNSET if v is None else v)
                self.addCleanup(cleanup, d)
                self.assertIs(tabs_leave_wood(eng.shop), want)
        for v in ("maybe", 2, "wood"):
            with self.subTest(refused=v):
                eng, d = engine(v)
                self.addCleanup(cleanup, d)
                with self.assertRaisesRegex(ValueError, "cut_out_tabs_leave_wood must be true or false"):
                    tabs_leave_wood(eng.shop)

    def test_set_and_taken_away(self):
        eng, d = engine()
        self.addCleanup(cleanup, d)
        eng.shop.set_cam_default(KEY, True)
        self.assertIs(eng.shop.cam_default(KEY), True)
        eng.shop.set_cam_default(KEY, None)
        self.assertIsNone(eng.shop.cam_default(KEY))


class BodyRoute(unittest.TestCase):
    """the Stool (tests/body_route_design.py) and the Winfit (tests/body_window_fit_design.py), Sent with the shop default ON"""
    def send(self, design_module, doc, value=True):
        import importlib
        D = importlib.import_module(design_module)
        dd = tempfile.mkdtemp(prefix="t3_body_")
        self.addCleanup(cleanup, dd)
        eng, d = engine(value)
        self.addCleanup(cleanup, d)
        c = Cozy("Rowan", eng)
        c.import_solidcraft(doc, D.build(dd), name=doc)
        return c

    def cut_outs(self, c, doc):
        from cozy.cam import body_jobs as BJ
        return [(j["doc"], cut_out_ops(c, j["doc"])) for j in BJ.index(c, doc)["jobs"] if cut_out_ops(c, j["doc"])]

    def green_and_published(self, c, doc, files):
        from cozy.cam import workspace as CW
        out = CW.generate_all(c, doc, lambda *a: None)
        t = c.cam_tree(doc)
        bad = [(s["label"], o["label"], o["status"]) for s in t["setups"] for o in s["ops"] if o["light"] != "green"]
        self.assertEqual(bad, [], out)
        dest = tempfile.mkdtemp(prefix="t3_body_pub_")
        self.addCleanup(shutil.rmtree, dest, True)
        CW.publish(c, doc, dest)
        nc = [f for _, _, fs in os.walk(dest) for f in fs if f.endswith(".nc")]
        self.assertEqual(len(nc), files)

    def held(self, c, doc):
        """every cut-out program: lifts of 3/8 + the bit, and my grid joins the part to the waste"""
        for jd, ops in self.cut_outs(c, doc):
            for f, spec, p, s in written(c, jd):
                T = float(s["stock"][4])
                dia = W.B.bit(p["tool"])["dia"]
                self.assertIs(p["eff"].get(SWITCH), True, jd)
                lifts = m_lifts(f, T)
                self.assertTrue(lifts, jd)
                self.assertTrue(all(L["length"] > 0.375 + dia - 0.002 for L in lifts), (jd, [round(L["length"], 4) for L in lifts]))
                parts = W.G.polys(spec["region"])
                self.assertEqual(m_joined(f, dia, T, parts, s["stock"][:4]), [True] * len(parts), jd)

    @needs_body_cli
    def test_the_stool_with_the_shop_default_on_goes_green_and_publishes(self):
        c = self.send("body_route_design", "Stool")
        outs = self.cut_outs(c, "Stool")
        self.assertEqual(len(outs), 3)                         # the seat, the leg and the rail
        self.assertTrue(all(o.get(SWITCH) is True and o["tool"] == 1 for _, ops in outs for o in ops), outs)
        self.held(c, "Stool")
        self.green_and_published(c, "Stool", 11)

    @needs_body_cli
    def test_winfit_with_the_shop_default_on_goes_green_and_publishes(self):
        c = self.send("body_window_fit_design", "Winfit")
        outs = self.cut_outs(c, "Winfit")
        self.assertTrue(outs)
        self.assertTrue(all(o.get(SWITCH) is True for _, ops in outs for o in ops), outs)
        self.held(c, "Winfit")
        from cozy.cam import workspace as CW
        out = CW.generate_all(c, "Winfit", lambda *a: None)
        t = c.cam_tree("Winfit")
        bad = [(s["label"], o["label"], o["status"]) for s in t["setups"] for o in s["ops"] if o["light"] != "green"]
        self.assertEqual(bad, [], out)
        dest = tempfile.mkdtemp(prefix="t3_winfit_pub_")
        self.addCleanup(shutil.rmtree, dest, True)
        CW.publish(c, "Winfit", dest)
        self.assertTrue([f for _, _, fs in os.walk(dest) for f in fs if f.endswith(".nc")])

    @needs_body_cli
    def test_the_stool_with_nothing_set_has_no_switch_on_any_cut_out(self):
        c = self.send("body_route_design", "Stool", UNSET)
        outs = self.cut_outs(c, "Stool")
        self.assertEqual(len(outs), 3)
        self.assertFalse([o for _, ops in outs for o in ops if SWITCH in o])


if __name__ == "__main__":
    unittest.main()
