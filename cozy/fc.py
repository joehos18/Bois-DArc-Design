"""FreeCAD as a library: import FreeCAD 1.1 (headless) into our own Python 3.11, so the engine has FreeCAD geometry AND our
numpy / scipy / shapely CAM in one process. Inside the FreeCAD GUI this is a no-op (FreeCAD is already imported)."""
import os
import sys

FREECAD_DIR = os.environ.get("COZY_FREECAD", r"C:\Program Files\FreeCAD 1.1")
_loaded = None


def load():
    """Import FreeCAD + Part once; returns the FreeCAD module."""
    global _loaded
    if _loaded is not None:
        return _loaded
    if "FreeCAD" not in sys.modules:
        b = os.path.join(FREECAD_DIR, "bin")
        if not os.path.isdir(b):
            raise RuntimeError(f"FreeCAD not found at {FREECAD_DIR} (set COZY_FREECAD)")
        os.add_dll_directory(b)
        for p in (b, os.path.join(FREECAD_DIR, "lib")):
            if p not in sys.path:
                sys.path.append(p)
    import FreeCAD  # noqa: F401
    import Part  # noqa: F401
    _loaded = FreeCAD
    return FreeCAD
