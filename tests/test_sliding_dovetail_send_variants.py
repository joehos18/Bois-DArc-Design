"""Actual window export -> body route -> recipes -> posted NC -> both audits."""
import json
from pathlib import Path

import pytest

from common import temp_engine
import sliding_dovetail_design as D
from cozy.cam import workspace as W
from cozy.core.api import Cozy
from cozy.vector import sliding_dovetail as SD
from cozy.vector import workspace as VW
from cozy.cam import body_jobs as BJ


@pytest.mark.parametrize("stopped,tapered,front", [
    (True, False, "low"), (False, True, "low"),
    (True, True, "low"), (True, True, "high")])
def test_window_variants_send_and_generate(stopped, tapered, front, tmp_path):
    # This test explicitly requires the new sliding-dt-2 window CLI. An override
    # may be supplied with COZY_SOLIDCRAFT_CLI when the installed CLI is older.
    export = D.build(str(tmp_path), joint=dict(stopped=stopped,tapered=tapered,front=front))
    joints = SD.from_export(json.loads(Path(export).read_text(encoding="utf-8")))
    assert joints and all(j.get("variant") and not j.get("error") for v in joints.values() for j in v), joints
    eng, directory = temp_engine()
    try:
        c = Cozy("Rowan", eng)
        result = c.import_solidcraft("Variant", export, name="Variant")
        assert "blocked" in result["body_jobs"], result["body_jobs"]
        assert result["body_jobs"]["blocked"] == [], result["body_jobs"]
        assert result["body_jobs"]["hand_work"] == [], result["body_jobs"]
        out = W.generate_all(c, "Variant", lambda *args: None)
        assert c.cam_tree("Variant")["all_green"], out
        checks = [rec["audit"] for job in BJ.index(c,"Variant")["jobs"]
                  for rec in VW.load_state(c,job["doc"]).values()
                  if rec.get("audit",{}).get("section")]
        assert len(checks) == 4
        for audit in checks:
            assert audit["gouge_in"] == 0
            assert audit["section"]["over_in"] <= .0005
            assert audit["section"]["under_in"] <= .0005
            assert audit["insertion"]["pass_"]
            assert audit["insertion"]["max_interference_in"] < 1e-12
    finally:
        from common import cleanup
        cleanup(directory)
