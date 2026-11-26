"""Found by the full UI walk's HTTP smoke (10-19): unclear errors for unknown ids, and a cancel that did not stop a CAM job."""
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cozy.core.jobs import JobManager  # noqa: E402


def test_cancel_stops_a_job_at_its_next_log_line():
    jm = JobManager()
    started, lines = threading.Event(), []

    def cam(ctx):  # like the CAM jobs: handed ctx.log only, never ctx.check
        for i in range(200):
            ctx.log(f"program {i}")
            lines.append(i)
            started.set()
            time.sleep(0.02)
        return "every program written"

    jid = jm.submit(cam, kind="cam")
    assert started.wait(5)
    st = jm.cancel(jid)
    assert st["status"] == "cancelled", st
    assert len(lines) < 200, "the job ran to its end after the cancel"
    assert jm.status(jid)["result"] is None


@pytest.mark.parametrize("call", ["status", "cancel"])
def test_an_unknown_job_says_so(call):
    jm = JobManager()
    with pytest.raises(KeyError, match="no job 'job-nope'"):
        getattr(jm, call)("job-nope")


def test_a_failed_job_keeps_its_traceback():
    jm = JobManager()

    def bad(ctx):
        raise ValueError("bad input")

    jid = jm.submit(bad)
    jm.wait(jid, 10)
    st = jm.status(jid, with_log=True)
    assert st["status"] == "failed" and "ValueError: bad input" in st["error"]
    assert any("Traceback" in line[1] for line in st["log"])


def test_a_part_command_on_a_vector_job_says_what_the_document_is(tmp_path, monkeypatch):
    from cozy.core.api import _part_design
    with pytest.raises(ValueError, match="Sign is a vector job .* not a part design"):
        _part_design("Sign", {"name": "Sign", "kind": "vector_job", "objects": [], "ops": []})
    _part_design("Door", {"name": "Door", "components": {"door": {"type": "frame_panel_door"}}})


def test_a_relief_op_without_its_heightmap_says_so(tmp_path):
    from cozy.core.api import Cozy, Engine
    c = Cozy("Rowan", Engine(projects=str(tmp_path / "projects")))
    c.vector_new("Walk Relief Op", 6, 4, 0.75, date="10-19-2026")
    with pytest.raises(ValueError, match="relief op needs its heightmap"):
        c.vector_add_op("Walk Relief Op", "relief", [], depth=0.25)
    with pytest.raises(FileNotFoundError, match="no relief heightmap"):
        c.vector_add_op("Walk Relief Op", "relief", [], file=str(tmp_path / "nope.npy"), depth=0.25)


def test_missing_op_inputs_and_unsent_designs_say_so(tmp_path):
    from cozy.core.api import Cozy, Engine
    from cozy.vector import workspace as W
    for op, word in ((dict(id="op1", type="dado"), "dado needs its depth"), (dict(id="op2", type="moulding"), "moulding needs its profile")):
        with pytest.raises(ValueError, match=word):
            W._need(op, "depth" if op["type"] == "dado" else "profile", word)
    c = Cozy("Rowan", Engine(projects=str(tmp_path / "projects")))
    with pytest.raises(FileNotFoundError, match="no Cozy CAM document 'Never Sent' yet - Send the design"):
        c.engine.store.recipe("Never Sent")


def test_flat_parts_of_a_sign_job_says_what_the_document_is(tmp_path):
    from cozy.core.api import Cozy, Engine
    c = Cozy("Rowan", Engine(projects=str(tmp_path / "projects")))
    c.vector_new("Walk Sign", 6, 4, 0.75, date="10-19-2026")
    with pytest.raises(ValueError, match="Walk Sign is a vector job"):
        c.flat_parts("Walk Sign")
