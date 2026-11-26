"""Esme teach mode (M3b): the runner's safety rules, its voice track and its markers, without a window."""
import json
import os
import tempfile
import unittest
import wave

import numpy as np

from cozy.teach import runner


def _wav(path, secs, rate=24000, level=1000):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.ones(int(secs * rate)) * level).astype("<i2").tobytes())


class Safety(unittest.TestCase):
    def test_never_river_or_the_REMOVABLE_USB_DRIVE(self):
        for bad in (r"/path/to/shop-drive\River\Fusion 360 Post\Esme", r"D:\\", r"C:\x\REMOVABLE_USB_DRIVE\y", "/path/to/shop-drive/river/a"):
            with self.assertRaises(SystemExit, msg=bad):
                runner._safe_folder(bad)
        ok = tempfile.mkdtemp()
        self.assertEqual(runner._safe_folder(ok), os.path.abspath(ok))

    def test_lesson_steps_use_known_actions(self):
        here = os.path.dirname(runner.__file__)
        known = {"click", "double", "key", "view", "hold", "wait", "publish_here", "why_prefetch", "name_copy", "set", "choose", "pick", "type", "check", "speed", "replay", "published", "rename"}
        for name in sorted(os.listdir(os.path.join(here, "lessons"))):
            with open(os.path.join(here, "lessons", name), encoding="utf-8") as f:
                for st in json.load(f)["steps"]:
                    self.assertTrue(st["title"] and st.get("say"), (name, st))
                    for a in st.get("do", []) + st.get("after", []):
                        self.assertTrue(set(a) <= known, (name, a))
        with open(os.path.join(here, "lessons", "dresser_door.json"), encoding="utf-8") as f:
            lesson = json.load(f)
        # Publish is only ever clicked after the copy is pointed at the lesson folder
        pub = next(st for st in lesson["steps"] if any(a.get("click") == "cozy.cam.publish" for a in st["do"]))
        self.assertEqual(pub["do"][0], {"publish_here": True})


class FakeWindow:
    """The window's control channel as the runner uses it: records every request."""

    def __init__(self, size_mm=(304.8, 152.4, 19.05), com_in=(6.034574, 3.0, 0.369681), volume_in3=52.875):
        self.calls, self.size, self.com, self.vol = [], size_mm, com_in, volume_in3

    def call(self, method, params=None):
        self.calls.append((method, params or {}))
        if method == "ui.handles":
            return [{"name": params["prefix"], "x": 10, "y": 20}]
        if method == "ui.at":
            return [100, 200]
        if method == "engine.execute":
            return {"bodies": [{"name": "Body1", "bbox": {"min": [0, 0, 0], "max": list(self.size)}, "volume_mm3": self.vol * 25.4 ** 3,
                                "center_of_mass": [v * 25.4 for v in self.com]}]}
        return None

    def handle(self, name):
        return (10, 20)


class HowToActions(unittest.TestCase):
    """10-23: lessons that teach Cozy CAD itself - fill a dialog, pick on the model, and prove what was made."""

    def lesson(self, w):
        L = runner.Lesson({"steps": []}, tempfile.mkdtemp(), dry=True, log=lambda *a: None)
        L.c = w
        return L

    def test_set_clicks_the_field_by_its_label_then_types(self):
        w = FakeWindow()
        self.lesson(w).act({"set": {"Distance": "3/4 in"}})
        self.assertEqual(w.calls, [("ui.click", {"x": 10, "y": 20, "glide": True}),       # the field's handle, by the drawn pointer
                                   ("ui.text", {"text": "3/4 in"})])

    def test_pick_turns_lesson_inches_into_the_windows_mm(self):
        w = FakeWindow()
        self.lesson(w).act({"pick": {"sketch_in": [12, 6]}})
        self.assertEqual(w.calls[0][0], "ui.at")
        for got, want in zip(w.calls[0][1]["sketch"], (304.8, 152.4)):
            self.assertAlmostEqual(got, want, places=9)
        self.assertEqual(w.calls[1][1], {"x": 100, "y": 200, "glide": True})

    def test_check_passes_the_right_board_and_stops_the_take_on_a_wrong_one(self):
        self.lesson(FakeWindow()).act({"check": {"body": "Body1", "size_in": [12, 6, 0.75]}})
        with self.assertRaises(RuntimeError):
            self.lesson(FakeWindow((304.8, 152.4, 12.7))).act({"check": {"body": "Body1", "size_in": [12, 6, 0.75]}})
        with self.assertRaises(RuntimeError):
            self.lesson(FakeWindow()).act({"check": {"body": "Body2", "size_in": [12, 6, 0.75]}})

    def test_a_dado_in_the_wrong_place_fails_though_its_volume_is_right(self):
        want = {"body": "Body1", "size_in": [12, 6, 0.75], "volume_in3": 52.875, "center_in": [6.034574, 3.0, 0.369681]}
        self.lesson(FakeWindow()).act({"check": want})
        with self.assertRaises(RuntimeError):                                 # 1/16 in further along: same volume, centre moves
            self.lesson(FakeWindow(com_in=(6.033510, 3.0, 0.369681))).act({"check": want})
        with self.assertRaises(RuntimeError):                                 # 1/8 deep instead of 1/4
            self.lesson(FakeWindow(volume_in3=53.4375)).act({"check": want})


class Progress(unittest.TestCase):
    def test_finished_programs_are_found_after_a_job_has_run(self):
        out = tempfile.mkdtemp()
        ws = os.path.join(out, "projects", "Welsh Dresser Door", "cam", "workspace")
        for d in ("S-tenons-20261018-075656", "S-stile-L-20261018-075752", "S-panel-20261018-075806", "publish-20261018-080011"):
            os.makedirs(os.path.join(ws, d, "NC"))
        for d in ("S-tenons-20261018-075656", "S-stile-L-20261018-075752", "publish-20261018-080011"):
            open(os.path.join(ws, d, "NC", "x.nc"), "w").close()
        open(os.path.join(ws, "state.json"), "w").close()
        os.makedirs(os.path.join(out, "projects", ".jobs"))                # the engine's job folder must not hide the design
        L = runner.Lesson({"steps": []}, out, dry=True)
        self.assertEqual(L.doc(), "Welsh Dresser Door")
        self.assertEqual(L.finished_setups(), {"S-tenons", "S-stile-L"})


class Spoken(unittest.TestCase):
    def test_why_lines_read_the_shop_way(self):
        from cozy.teach.speech import spoken
        self.assertEqual(spoken("T2 1/4 upcut: narrower than the 5/16 mortise, and its 1 in flute reaches it."),
                         "tool 2, the quarter inch upcut, narrower than the five sixteenths mortise, and its 1 inch flute reaches it.")
        self.assertEqual(spoken("T1 1/2 compression: the leaf method (wardrobe V01-V05) - 3 loops"),
                         "tool 1, the half inch compression, the leaf method, 3 loops")
        self.assertEqual(spoken("leaves 0.03; a 1-1/4 x 3/8 tenon, 0.3 in wide"),
                         "leaves 30 thousandths, a 1 and a quarter x three eighths tenon, 3 tenths of an inch wide")
        self.assertIn("an eighth", spoken("a 1/8 bit"))


class VoiceAndMarkers(unittest.TestCase):
    def test_voice_lines_land_at_their_moment_and_markers_shift_with_the_capture(self):
        out = tempfile.mkdtemp()
        a, b = os.path.join(out, "a.wav"), os.path.join(out, "b.wav")
        _wav(a, 1.0)
        _wav(b, 0.5, level=2000)
        L = runner.Lesson({"steps": [], "stem": "t"}, out, dry=True)
        L.clips = [(0.5, a), (3.0, b)]
        track = os.path.join(out, "v.wav")
        L.voice_track(5.0, track)
        with wave.open(track) as w:
            rate, pcm = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        self.assertEqual(rate, 24000)
        self.assertEqual(len(pcm), 7 * 24000)
        self.assertEqual(pcm[int(0.4 * rate)], 0)
        self.assertEqual(pcm[int(0.6 * rate)], 1000)
        self.assertEqual(pcm[int(3.2 * rate)], 2000)
        L.steps = [dict(n=1, title="Welcome", t=0.0, end=12.0, say="Hi", caption="x"),
                   dict(n=2, title="Generate", t=12.0, end=40.0, say="", caption="y")]
        L.lead = 0.5
        res = L.finish(40.0)
        steps = json.load(open(res["files"]["steps"], encoding="utf-8"))
        self.assertEqual([s["t"] for s in steps], [0.5, 12.5])
        self.assertIn("|M:2 Generate", open(res["files"]["edl"], encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
