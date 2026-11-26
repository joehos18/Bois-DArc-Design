"""A SolidCraft design as a part type: Design, CozyBody/CozyTool, from_model and door_cam use it exactly as they use our own types.

Recipe component:  {"type": "solidcraft", "source": "assets/<name>_sc_v1.json"}   (the export, copied into the project = the truth)
Part type name:    "sc:<absolute path of the export>"  (what the FreeCAD objects carry; partlib.get resolves it here)

The PARAMETERS LIVE IN SOLIDCRAFT. build(p) gives the imported (and proved) geometry for exactly the exported values; any other
value is refused with the way to change it (SolidCraft parameters.set, then export again). Re-exporting makes a new source file,
a new recipe hash, and so a fresh, re-proved model."""
import os

from ..parts.frame_panel_door import loft_field  # noqa: F401  (the raised-field solid: generic planar ruled bevels)
from . import importer

_CACHE = {}


class ScPartType:
    def __init__(self, path):
        self.path = path
        self.data = importer.read_design(path, os.path.splitext(path)[0] + ".eval.json")
        self.PARAMS = {k: (v, self.data["notes"].get(k, "")) for k, v in self.data["params"].items()}
        self.DEFAULTS = dict(self.data["params"])
        self.SPECIES = self.data["species"]
        self.loft_field = loft_field

    def build(self, p=None):
        for k, v in (p or {}).items():
            if k in self.DEFAULTS and abs(float(v) - self.DEFAULTS[k]) > 1e-12:
                raise ValueError(f"{k} = {v}: this design's parameters live in SolidCraft (now {self.DEFAULTS[k]}) - change it there "
                                 f"(parameters.set) and export again")
        d = self.data
        return dict(params=dict(self.DEFAULTS), definitions=d["definitions"], occurrences=d["occurrences"], joints=d["joints"],
                    size=d["size"])

    def relief_slots(self, p=None):
        out = {}
        for dd in self.data["definitions"].values():
            r = dd.get("relief")
            if r:
                out[r["key"]] = (r["size"][0], r["size"][1], r["depth"])
        return out


def get(path):
    st = os.stat(path)
    key = (os.path.normcase(os.path.abspath(path)), st.st_mtime_ns, st.st_size)
    if key not in _CACHE:
        _CACHE[key] = ScPartType(path)
    return _CACHE[key]
