"""Job time estimate (plan 3l-12): a real number for every program, every piece and the whole job.

cutting    CozyCheck's Masso estimate (acceleration 19.685 in/s^2, slowing at corners, 600/300 rapids) x the calibration factor of
           that setup type (1.0 until Joe reports real times)
shop time  a manual bit change + auto tool zero per bit change; each setup (load, clamp, zero) by type; reloading the same setup for
           another part; the AIR PASS of every first-run program (shop law: the same moves, in air)
hand work  from the model's joints and parts (pare mortise corners, glue-up, sanding)
Totals in hours and in Joe's 18-hour shop days with a done-by date. Best run order = programs grouped by setup, then by bit.
Calibration: record_actual(...) stores what Joe timed; the factor per setup type becomes actual / estimate (all reports averaged).
Defaults are Rowan's starting guesses, marked "default" until Joe's numbers replace them."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import json
import math
import os

from ..libs.shop import SHOPDATA

PATH = os.path.join(SHOPDATA, "timing.json")
DEFAULTS = {
    "bit_change_min": 3.0,                 # stop, swap the bit by hand, Masso auto tool zero, restart
    "setup_min": {"flat": 8.0, "leaf": 6.0, "carving": 12.0, "rotary": 20.0},     # load, clamp, zero (first part)
    "reload_min": {"flat": 4.0, "leaf": 3.0, "carving": 8.0, "rotary": 12.0},     # the next part / end in the same setup
    "air_pass": True,
    "hand_min": {"pare_mortise": 2.0, "glue_frame": 20.0, "sand_panel": 15.0, "fit_panel": 5.0},
    "shop_day_h": 18.0,
}


def load(path=PATH):
    d = {"version": 1, "defaults": DEFAULTS, "calibration": {}, "actuals": []}
    if os.path.exists(path):
        with open(path) as f:
            d.update(json.load(f))
    return d


def record_actual(setup_type, est_min, actual_min, what="", path=PATH):
    """Joe timed a program (or a whole setup): the factor for that setup type = sum(actual) / sum(estimate) over every report."""
    from .. import safefile as SF
    with SF.held(path):                                               # T3d: Joe's timings, read - change - write alone
        return _record(setup_type, est_min, actual_min, what, path)


def _record(setup_type, est_min, actual_min, what, path):
    from .. import safefile as SF
    d = load(path)
    d["actuals"].append(dict(setup=setup_type, est_min=float(est_min), actual_min=float(actual_min), what=what,
                             when=datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
    rows = [a for a in d["actuals"] if a["setup"] == setup_type]
    d["calibration"][setup_type] = round(sum(a["actual_min"] for a in rows) / max(1e-9, sum(a["est_min"] for a in rows)), 4)
    SF.save_json(path, d)
    return d["calibration"][setup_type]


def estimate(programs, hand=None, start=None, path=PATH):
    """programs = [{file, setup (flat|leaf|carving|rotary), setup_id (same id = same setup), bit, runs, masso_min, first_run (bool)}]
    in the order they will be run. hand = {task: count}. Returns totals, per-program lines and the best order."""
    d = load(path)
    from ..libs.shop import Shop
    prof = (Shop().machine() or {}).get("shop_time", {})          # defaults live in the machine profile
    D = {**DEFAULTS, **{k: v for k, v in prof.items() if k != "note"}, **d.get("defaults", {})}
    cal = d.get("calibration", {})
    lines, total, last_bit, seen_setup = [], 0.0, None, set()
    for p in programs:
        f = cal.get(p["setup"], 1.0)
        cut = p["masso_min"] * p["runs"] * f
        air = p["masso_min"] * f if (D["air_pass"] and p.get("first_run", True)) else 0.0
        bit = D["bit_change_min"] if p["bit"] != last_bit else 0.0
        if p["setup_id"] in seen_setup:
            setup = D["reload_min"][p["setup"]] * max(0, p["runs"] - 1)
        else:
            setup = D["setup_min"][p["setup"]] + D["reload_min"][p["setup"]] * max(0, p["runs"] - 1)
            seen_setup.add(p["setup_id"])
        tot = cut + air + bit + setup
        lines.append(dict(file=p["file"], cutting_min=round(cut, 1), air_pass_min=round(air, 1), bit_change_min=bit, setup_min=round(setup, 1),
                          total_min=round(tot, 1), calibrated=p["setup"] in cal))
        total += tot
        last_bit = p["bit"]
    hand_min = sum(D["hand_min"][k] * n for k, n in (hand or {}).items())
    total_all = total + hand_min
    days = total_all / 60.0 / D["shop_day_h"]
    start = start or _RD.job_day() + datetime.timedelta(days=1)
    done_by = start + datetime.timedelta(days=max(0, math.ceil(days) - 1))
    naive_changes = sum(1 for a, b in zip(programs, programs[1:]) if a["bit"] != b["bit"]) + 1
    best = sorted(programs, key=lambda p: ({"leaf": 0, "flat": 1, "carving": 2, "rotary": 3}[p["setup"]], p["setup_id"], p["bit"]))
    best_changes = sum(1 for a, b in zip(best, best[1:]) if a["bit"] != b["bit"]) + 1
    return dict(programs=lines, machine_min=round(sum(l["cutting_min"] for l in lines), 1), air_min=round(sum(l["air_pass_min"] for l in lines), 1),
                shop_min=round(total, 1), hand_min=round(hand_min, 1), total_h=round(total_all / 60.0, 2), shop_days=round(days, 2),
                done_by=done_by.strftime("%m-%d-%Y"), bit_changes=naive_changes, best_order=[p["file"] for p in best],
                best_bit_changes=best_changes, saved_min=round((naive_changes - best_changes) * D["bit_change_min"], 1),
                calibrated=sorted(cal), defaults_used=not cal)
