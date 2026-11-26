"""#194: non-door jobs must never fall into the door helper's components lookup."""
import pytest

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.cam import workspace


@pytest.fixture
def cozy():
    engine, folder = temp_engine()
    try:
        yield Cozy("Sawyer", engine)
    finally:
        cleanup(folder)


@pytest.mark.parametrize("rotary,setup", [(True, "S-rotary"), (False, "S-blank")])
def test_cam_tree_uses_the_jobs_workspace(cozy, rotary, setup):
    args = dict(rotary=dict(dia=2.5, length=20)) if rotary else dict(w=12, h=8, t=0.75)
    cozy.mfg_setup("Job", **args)
    if rotary:
        cozy.mfg_op("Job", "turned", [], label="Turn", params=dict(profile=[[1, 1.25], [10, 1], [19, 1.25]]))
    else:
        cozy.mfg_geometry("Job", "line", [dict(closed=False, pts=[[2, 2], [10, 2]])])
        cozy.mfg_op("Job", "engrave", ["line"], label="Line")
    tree = cozy.cam_tree("Job")
    assert tree["doc"] == "Job"
    assert [s["id"] for s in tree["setups"]] == [setup]
    assert "programs" in tree["setups"][0]
    assert all(p["light"] == "yellow" for p in tree["setups"][0]["programs"])


def test_door_helper_refuses_rotary_with_its_workspace_named(cozy):
    cozy.mfg_setup("Leg", rotary=dict(dia=2.5, length=20))
    with pytest.raises(ValueError, match="rotary.*vector_tree"):
        workspace.helper(cozy, "Leg")
