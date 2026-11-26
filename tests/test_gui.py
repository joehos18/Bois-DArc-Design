"""The workbench screens (Qt) - run under FreeCAD's own Python (it has PySide6), offscreen, from the main suite."""
import os
import subprocess
import unittest

from common import ROOT

FCPY = r"C:\Program Files\FreeCAD 1.1\bin\python.exe"


class Screens(unittest.TestCase):
    def test_panels_offscreen(self):
        wb = os.path.join(ROOT, "freecad_mod", "OurCozyShop")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=ROOT)
        r = subprocess.run([FCPY, "-m", "unittest", "discover", "-s", os.path.join(wb, "tests_gui"), "-t", wb], capture_output=True, text=True,
                           env=env, timeout=600, creationflags=0x08000000)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        self.assertIn("OK", r.stderr)


if __name__ == "__main__":
    unittest.main()
