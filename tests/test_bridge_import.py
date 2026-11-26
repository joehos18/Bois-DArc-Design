"""End-to-end tests for Fusion 360 & VCarve Pro -> Bois D'Arc Design bridge importer."""

import json
from pathlib import Path

import pytest

from cozy.core.api import Cozy, Engine


SIMPLE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="12in" height="8in" viewBox="0 0 12 8">
  <g id="Cutout">
    <rect x="1" y="1" width="6" height="4" fill="none" stroke="black"/>
  </g>
  <g id="Pocket">
    <rect x="2" y="2" width="3" height="2" fill="none" stroke="black"/>
  </g>
</svg>
"""


def test_fusion_bundle_import_geometry_and_cam(tmp_path):
    store_root = tmp_path / "projects"
    bundle = tmp_path / "fusion_bundle"
    bundle.mkdir()
    (bundle / "vectors.svg").write_text(SIMPLE_SVG, encoding="utf-8")
    (bundle / "model.step").write_text("ISO-10303-21;\nEND-ISO-10303-21;\n", encoding="utf-8")

    manifest = {
        "schema": "bois_darc_bridge_v1",
        "source": "fusion360",
        "source_file": "ShopSign.f3d",
        "doc_name": "ShopSign Fusion",
        "units": "in",
        "machine": "Cash",
        "stock": {"w": 12.0, "h": 8.0, "t": 0.75, "material": "walnut"},
        "geometry": {"step": "model.step", "svg": "vectors.svg"},
        "setups": [
            {
                "name": "Setup1",
                "operations": [
                    {
                        "name": "Outer Profile",
                        "source_type": "2d_contour",
                        "side": "outside",
                        "depth_in": 0.75,
                        "tool": {"number": 1, "diameter_in": 0.25, "type": "end_mill", "feed_ipm": 80, "plunge_ipm": 25},
                    },
                    {
                        "name": "Center Pocket",
                        "source_type": "2d_pocket",
                        "depth_in": 0.25,
                        "tool": {"number": 1, "diameter_in": 0.25, "type": "end_mill", "feed_ipm": 75, "plunge_ipm": 20},
                    },
                    {
                        "name": "Surface Top",
                        "source_type": "face",
                        "depth_in": 0.0625,
                        "tool": {"diameter_in": 1.0, "type": "end_mill"},
                    },
                ],
            }
        ],
    }
    mpath = bundle / "manifest.json"
    mpath.write_text(json.dumps(manifest), encoding="utf-8")

    c = Cozy("pytest", engine=Engine(projects=str(store_root)))
    res = c.import_bridge_bundle(str(mpath))

    assert res["doc"] == "ShopSign Fusion"
    assert res["source"] == "fusion360"
    assert res["machine"] == "Cash"
    assert res["stock"]["w"] == pytest.approx(12.0)
    assert res["stock"]["h"] == pytest.approx(8.0)
    assert res["stock"]["t"] == pytest.approx(0.75)
    assert len(res["objects_imported"]) >= 1
    assert len(res["ops_imported"]) == 3
    op_types = [o["type"] for o in res["ops_imported"]]
    assert op_types == ["profile", "pocket", "face"]

    # Assets copied into project folder for self-containment
    assert Path(res["assets"]["step"]).exists()
    assert Path(res["assets"]["svg"]).exists()

    rec = c.store.recipe("ShopSign Fusion")
    assert rec["imported_from"]["source"] == "fusion360"
    assert rec["imported_from"]["ops_imported"] == 3


def test_vcarve_bundle_import_mm_and_tango(tmp_path):
    store_root = tmp_path / "projects"
    bundle = tmp_path / "vcarve_bundle"
    bundle.mkdir()
    (bundle / "job_vectors.svg").write_text(SIMPLE_SVG, encoding="utf-8")

    manifest = {
        "schema": "bois_darc_bridge_v1",
        "source": "vcarve_pro",
        "source_file": "Plaque.crv",
        "doc_name": "Plaque VCarve",
        "units": "mm",
        "stock": {"w": 304.8, "h": 203.2, "t": 19.05, "material": "maple"},
        "geometry": {"svg": "job_vectors.svg"},
        "setups": [
            {
                "name": "VCarve Job",
                "operations": [
                    {
                        "name": "V-Carve Letters",
                        "source_type": "vcarve",
                        "depth_in": 0.125,
                        "tool": {"type": "vbit", "angle_deg": 60, "diameter_in": 0.5, "feed_ipm": 60},
                    },
                    {
                        "name": "Cutout Profile",
                        "source_type": "profile",
                        "side": "outside",
                        "depth_in": 0.75,
                        "tool": {"type": "end_mill", "diameter_in": 0.25, "feed_ipm": 90},
                    },
                ],
            }
        ],
    }
    mpath = bundle / "job_manifest.json"
    mpath.write_text(json.dumps(manifest), encoding="utf-8")

    c = Cozy("pytest", engine=Engine(projects=str(store_root)))
    res = c.import_bridge_bundle(str(mpath), machine="Tango")

    assert res["doc"] == "Plaque VCarve"
    assert res["source"] == "vcarve_pro"
    assert res["machine"] == "Tango"
    assert res["stock"]["w"] == pytest.approx(12.0, abs=1e-3)
    assert res["stock"]["h"] == pytest.approx(8.0, abs=1e-3)
    assert res["stock"]["t"] == pytest.approx(0.75, abs=1e-3)
    assert [o["type"] for o in res["ops_imported"]] == ["vcarve", "profile"]
