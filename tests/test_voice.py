"""Esme voice hook: sentences -> intents; reads answer, writes wait for a yes, unknown is never guessed into a write."""
import copy
import unittest

from common import DOOR, cleanup, temp_engine
from cozy import voice
from cozy.core.api import Cozy


class Voice(unittest.TestCase):
    def test_intents(self):
        self.assertEqual(voice.intent("show me the door from the front")["gui"], "ViewFront")
        self.assertEqual(voice.intent("run the checks")["command"], "checks")
        self.assertEqual(voice.intent("how long will it take")["command"], "time")
        self.assertEqual(voice.intent("regenerate the CAM")["kind"], "write")
        self.assertEqual(voice.intent("make me a sandwich")["kind"], "unknown")

    def test_reads_and_confirm(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.create("Door", copy.deepcopy(DOOR))
            r = c.voice("run the checks", doc="Door")
            self.assertIn("design checks all pass", r["say"])
            self.assertIn("Door stile", c.voice("read me the cut list", doc="Door")["say"])
            w = c.voice("regenerate the CAM", doc="Door")
            self.assertTrue(w["needs_confirm"])
            self.assertNotIn("job", w)
            self.assertIn("didn't catch", c.voice("paint it blue", doc="Door")["say"])
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
