"""The importer's PROVEN read_design output, saved at Send beside the project's copy of the export (Rowan 10-29 08:43, option 2).

The Rust planner cannot re-run the FreeCAD proof, so it reads this file - and ONLY when its key matches exactly: the export's
sha256, the version of the code that proved it (importer_version) and the FreeCAD that rebuilt the named parts. A mismatch, a
missing file or a file that does not parse is refused: "this design was not proven by the importer; Send it again".
Python owns this file: nothing else writes or edits it."""
import hashlib
import json
import os

from .importer import ImportRefused

SCHEMA = 1
REFUSED = "this design was not proven by the importer; Send it again"
# the code whose behaviour the proof stands for (paths under cozy/)
PROVING_FILES = ("sc/importer.py", "sc/body_route.py", "sc/carved.py", "sc/expr.py", "fc.py")
_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def importer_version():
    """16 hex: sha256 over the proving files' bytes (line endings normalised, so a checkout on either OS agrees)"""
    h = hashlib.sha256()
    for rel in PROVING_FILES:
        with open(os.path.join(_HERE, *rel.split("/")), "rb") as f:
            h.update(rel.encode() + b"\0" + f.read().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:16]


def freecad_version():
    """the FreeCAD this engine proves with ("1.1.0"), or None when it cannot be loaded"""
    try:
        from .. import fc
        v = fc.load().Version()
        return ".".join(str(x) for x in v[:3])
    except Exception:
        return None


def path(export_path):
    return os.path.splitext(export_path)[0] + ".proof.json"


def key(export_path, freecad_version):
    return {"export_sha256": sha256_file(export_path), "importer_version": importer_version(), "freecad_version": freecad_version}


def write(export_path, data, freecad_version):
    """after read_design PROVED `data` from these export bytes"""
    out = {"schema": SCHEMA, "key": key(export_path, freecad_version), "data": data}
    p = path(export_path)
    from .. import safefile as SF
    SF.save_json(p, out)                                              # (T3d: the one safe save)
    return p


def read(export_path, freecad_version):
    """the proven data, or ImportRefused - never a guess"""
    try:
        with open(path(export_path), encoding="utf-8") as f:
            j = json.load(f)
        ok = isinstance(j, dict) and j.get("schema") == SCHEMA and j.get("key") == key(export_path, freecad_version) and "data" in j
    except (OSError, ValueError):
        ok = False
    if not ok:
        raise ImportRefused(REFUSED)
    return j["data"]
