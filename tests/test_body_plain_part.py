"""Rowan 10-29 0037: a PLAIN part (no features: Box Bottom) sent by the named route in a design with body-route parts still gets its
profile cut-out job, like any other part. 98e568df skipped every named-route part in body_jobs.sync, so a plain one had no job."""
import os
import tempfile
import unittest
from unittest import mock

from cozy.cam import body_jobs as BJ


class _Store:
    def __init__(self, d):
        self.d = d

    def p(self, doc, *parts):
        return os.path.join(self.d, doc, *parts)


class _Cozy:
    def __init__(self, d):
        self.store = _Store(d)


def _data(seat_defn):
    return {"meta": {"components": {}}, "species": "pine",
            "occurrences": [{"name": "leg", "component": "leg"}, {"name": "Box Bottom", "component": "Box Bottom"}],
            "routes": {"leg": {"route": "body", "why": ["Fillet1 (fillet)"]}, "Box Bottom": {"route": "named", "why": []}},
            "definitions": {"leg": {"cutlist": "leg"}, "Box Bottom": seat_defn}}


class PlainPart(unittest.TestCase):
    def sync(self, defn):
        made = []

        def specs(design, part, a, art, species, title=None, joints=(), cut_elsewhere=None, notes=None):
            made.append(part)
            return [dict(doc=f"{design} {title}", kind="flat", view="top")], [], []

        an = {"export_sha256": "x", "parts": {"leg": {"body": "leg"}, "Box Bottom": {"body": "Box Bottom"}}}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(BJ, "_source", return_value=("e.json", mock.Mock(data=_data(defn)))), \
                mock.patch("cozy.sc.body_route.load_analysis", return_value=an), \
                mock.patch("cozy.sc.body_route.art_dir", return_value=d), \
                mock.patch("cozy.vector.sliding_dovetail.from_export", return_value={}), \
                mock.patch("builtins.open", mock.mock_open(read_data="{}")) as _o, \
                mock.patch.object(BJ, "part_specs", side_effect=specs), \
                mock.patch.object(BJ, "_materialize", return_value=("made", [])), \
                mock.patch("os.replace"), mock.patch("os.makedirs"):
            idx = BJ.sync(_Cozy(d), "Box", log=lambda *_: None)
        return idx, made

    def test_a_plain_named_part_gets_its_profile_job(self):
        idx, made = self.sync({"cutlist": "Box Bottom", "stock": [12, 10, 0.5], "cuts": [], "adds": []})
        self.assertEqual(made, ["leg", "Box Bottom"])
        self.assertEqual(idx["parts"]["Box Bottom"], {"route": "named", "jobs": ["Box Bottom"]})   # "Box" + "Box Bottom": the job is "Box Bottom"
        self.assertTrue(any(j["part"] == "Box Bottom" for j in idx["jobs"]))

    def test_a_named_part_with_its_own_cuts_keeps_its_own_cam(self):
        cut = {"name": "dado", "kind": "dado", "box": [0, 0, 0.25, 12, 0.5, 0.25]}
        idx, made = self.sync({"cutlist": "Box Bottom", "stock": [12, 10, 0.5], "cuts": [cut], "adds": []})
        self.assertEqual(made, ["leg"])
        self.assertNotIn("Box Bottom", idx["parts"])

    def test_a_named_part_with_an_unknown_key_keeps_its_own_cam(self):
        # Rowan S2: plain_part fails closed - a key off the allowlist (an unknown future feature) is not plain: today's route
        idx, made = self.sync({"cutlist": "Box Bottom", "stock": [12, 10, 0.5], "cuts": [], "adds": [], "inlay": {"kind": "future"}})
        self.assertEqual(made, ["leg"])
        self.assertNotIn("Box Bottom", idx["parts"])

    def test_the_real_bottom_with_the_importer_keys_is_still_plain(self):
        idx, made = self.sync({"cutlist": "Box Bottom", "stock": [12, 10, 0.5], "cuts": [], "adds": [], "grain": "", "setup": "flat",
                               "note": "", "source": "SolidCraft component Box Bottom"})
        self.assertEqual(made, ["leg", "Box Bottom"])

    def test_note_and_source_alone_stay_plain_and_any_other_key_does_not(self):
        # Rowan S2 (10-29 0258) + Esme 10-31: note and source are approved non-feature keys; anything else off the allowlist is not plain
        idx, made = self.sync({"cutlist": "Box Bottom", "stock": [12, 10, 0.5], "note": "glue last", "source": "SolidCraft component Box Bottom"})
        self.assertEqual(made, ["leg", "Box Bottom"])
        idx, made = self.sync({"cutlist": "Box Bottom", "stock": [12, 10, 0.5], "note": "", "source": "SolidCraft component Box Bottom",
                               "holes": [{"d": 0.25}]})
        self.assertEqual(made, ["leg"])
        self.assertNotIn("Box Bottom", idx["parts"])

if __name__ == "__main__":
    unittest.main()
