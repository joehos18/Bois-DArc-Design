"""Stage1 option 2 (Rowan 10-29 08:43): Python saves its PROVEN read_design output at Send; the Rust planner reads it only on an
exact key match (export sha256 + importer version + FreeCAD version) and fails closed otherwise. Python owns the file."""
import json
import os

import pytest

from cozy.sc import importer, proof_cache as pc

DATA = {"definitions": {"Front": {"stock": [8.75, 5.5, 0.75]}}, "occurrences": [{"name": "Front", "component": "Front"}],
        "proof": {"Bottom": {"route": "named"}}, "routes": {"Front": {"route": "body", "why": []}}, "sha256": "x"}


def _export(tmp_path, text='{"format": 40}'):
    p = tmp_path / "assets" / "box_sc_v1.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_write_then_read_on_the_same_key(tmp_path):
    e = _export(tmp_path)
    pc.write(e, DATA, freecad_version="1.1.0")
    assert os.path.basename(pc.path(e)) == "box_sc_v1.proof.json"
    got = json.load(open(pc.path(e), encoding="utf-8"))
    assert got["schema"] == pc.SCHEMA
    assert got["key"] == {"export_sha256": pc.sha256_file(e), "importer_version": pc.importer_version(), "freecad_version": "1.1.0"}
    assert got["data"] == DATA
    assert pc.read(e, freecad_version="1.1.0") == DATA


@pytest.mark.parametrize("how", ["export changed", "importer changed", "freecad changed", "missing", "not json", "other schema"])
def test_any_mismatch_fails_closed(tmp_path, how, monkeypatch):
    e = _export(tmp_path)
    pc.write(e, DATA, freecad_version="1.1.0")
    fc = "1.1.0"
    if how == "export changed":
        open(e, "a", encoding="utf-8").write(" ")
    elif how == "importer changed":
        monkeypatch.setattr(pc, "importer_version", lambda: "0000000000000000")
    elif how == "freecad changed":
        fc = "1.0.2"
    elif how == "missing":
        os.remove(pc.path(e))
    elif how == "not json":
        open(pc.path(e), "w", encoding="utf-8").write("{")
    elif how == "other schema":
        j = json.load(open(pc.path(e), encoding="utf-8"))
        j["schema"] = 99
        json.dump(j, open(pc.path(e), "w", encoding="utf-8"))
    with pytest.raises(importer.ImportRefused, match="this design was not proven by the importer; Send it again"):
        pc.read(e, freecad_version=fc)


def test_importer_version_names_the_proving_code():
    v = pc.importer_version()
    assert len(v) == 16 and int(v, 16) >= 0
    assert pc.PROVING_FILES == ("sc/importer.py", "sc/body_route.py", "sc/carved.py", "sc/expr.py", "fc.py")


def test_send_saves_the_proof_beside_the_projects_export():
    import inspect
    from cozy.core import api
    src = inspect.getsource(api.Cozy.import_solidcraft)
    assert "proof_cache.write(dst, data" in src
