"""READ FIRST for a door made in the window (COZY > New Door, any size) describes THAT door; only the M1 dresser run
(with its comparison) calls itself the dresser's door 1 (10-22: the 15 x 21 second door's READ FIRST said "same size as the dresser")."""
import os

from cozy.cam import read_first

NAMES = ["Rail Tenons", "Stile Left", "Stile Right", "Rail Bottom", "Rail Top",
         "Panel Rough", "Panel Finish", "Panel Detail", "Panel Fine Detail", "Panel Cutout"]


def _summary():
    progs = [{"program": f"10-22-2026 Second Door {n}.nc", "pass_": True, "masso_est_min": 3.0, "tool": 2} for n in NAMES]
    meta = {"S": 2.0, "DT": 0.875, "blank": (13.21875, 19.25, 0.6875), "tenon": {"tw": 1.25, "tt": 0.3125, "tl": 0.875},
            "rail_len": 12.75, "stile_len": 21.0, "panel": (11.724375, 17.75)}
    return {"cozycheck": {"jobs": [{"programs": progs}]}, "meta": meta, "date": "10-22-2026", "piece": "Second Door"}


def _cut_list():
    return [{"part": "Door stile", "qty": 2, "T": 0.875, "W": 2.0, "L": 21.0, "uses": ["door/door_stile"]}]


def test_window_door_read_first_describes_its_own_size(tmp_path):
    read_first.write(_summary(), _cut_list(), str(tmp_path), None, doc_title="Second Door")
    text = open(os.path.join(tmp_path, "READ FIRST.md"), encoding="utf-8").read()
    assert "15 wide x 21 tall x 7/8 thick" in text
    assert "dresser's door 1" not in text and "Do not mix these with the dresser" not in text
    assert "10-22-2026 Second Door Stile Left.nc" in text
    assert "Hinges and knob: your choice" in text


def test_dresser_comparison_keeps_its_own_wording(tmp_path):
    cmp_ = {"Stile Left": {"identical_body": True, "against": "Stiles.nc"}}
    read_first.write(_summary(), _cut_list(), str(tmp_path), cmp_, doc_title="Pine Welsh Dresser door")
    text = open(os.path.join(tmp_path, "READ FIRST.md"), encoding="utf-8").read()
    assert "dresser's door 1" in text and "Checked against the dresser door programs" in text
