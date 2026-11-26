"""The trim's CNC programs through MANUFACTURE (Plans -> Trim, Joe 10-20): one vector job per moulding the takeoff uses, the shop's
moulding op (a 1/4 ball follows the profile, cozy/vector/extras.py) - generated, audited and CozyChecked like every job, published to a
TEST folder only (never River's run folders, the REMOVABLE_USB_DRIVE or the Masso).

How a moulding run works (G54 X0 Y0 = the front-left corner of the travel - the molding rule, 10-11):
  * the boards are planed and ripped to the moulding's width, laid face up side by side (1 in apart) along Y, butted to the left fence
    2-1/2 in in, held by VacuDogs under each board (outside the bit's reach from above);
  * the program shapes RUN = 44 in of every board (11 dog pitches); slide the boards 44 in along the fence (a stop on the dog grid),
    run it again - the 1/2 in overlap blends; long boards ride a roller stand off the bed;
  * a rosette job carves bullseye rosettes in a row on a 5/4 board and cuts them out (tabs)."""
import math

from . import profiles as PF

RUN = 44.0
OVERLAP = 0.5
GAP = 1.0
MARGIN = 0.5
BED_W = 44.0                 # usable across X from 2 in off the fence
MAX_ACROSS = 4               # boards per run (a longer program is no faster per foot; 4 keeps one run under the CozyCheck limits)
STEP = 0.05                  # 1/4 ball passes 0.05 apart: 0.0025 scallop on a flat - paint grade, sands out
DEPTH_STEP = 1.0             # one level per pass: the passes walk in from the board's edge 0.05 at a time, so a pass never takes more
                             # than 0.05 sideways (a finishing cut); Joe's 1/8-per-pass rule (10-14) is for full-width channels


def _label(prof):
    """the job's name part: what it is, no sizes or slashes - the job "Cozy Cottage Ogee Base" writes "10-20-2026 Cozy Cottage Ogee
    Base Moulding.nc" (program = date + job + op label)"""
    import re
    words = re.sub(r"\s+\d[\d\-/ ]*(?:\(.*\))?$", "", _short(prof["name"])).strip()
    return words


def _short(name):
    return name.replace("Cozy ", "").split(" (")[0]


def moulding_job(cozy, doc, prof, boards_needed, longest, material=None, date=None):
    """one moulding job: as many boards across as fit (and are needed) -> dict(doc, boards_across, runs_per_board, slides, ...)"""
    W = float(prof["face"])
    n = max(1, min(int(boards_needed), int((BED_W - 2 * MARGIN + GAP) // (W + GAP)), MAX_ACROSS))
    pr, pad = PF.padded(prof)
    bw = 2 * MARGIN + n * W + (n - 1) * GAP
    bl = RUN + OVERLAP
    mat = material or prof.get("species", "poplar")
    cozy.vector_new(doc, round(bw, 4), bl, prof["thick"], mat, 2.0, 2.0, date)
    ids = []
    for i in range(n):
        xr = MARGIN + i * (W + GAP) + W
        oid = f"board_{i + 1}"
        cozy.vector_add_shape(doc, "vectors", id=oid, vectors=[dict(closed=False, pts=[[xr + pad, 0.0], [xr + pad, bl]])])
        ids.append(oid)
    cozy.vector_add_op(doc, "moulding", ids, label="Moulding", profile=pr, tool=7, step_across=STEP, depth_per_pass=DEPTH_STEP)
    # VacuDogs UNDER the boards: declared without keep-out points - CozyCheck keeps every cut away from a declared point, and the
    # moulding cuts the whole face (never through), so the dogs are never in reach; the READ FIRST says where they go
    cozy.vector_holddown(doc, "vacudogs", points=[])
    r = cozy.store.recipe(doc)
    slides = max(1, math.ceil((longest - OVERLAP) / RUN))
    r["trim_moulding"] = dict(profile=prof["id"], name=prof["name"], boards_across=n, board_width=W, thick=prof["thick"], run=RUN,
                              slides_per_board=slides,
                              read_first=(f"MOULDING RUN: plane {mat} to {prof['thick']:g} and rip to {W:g} wide. Lay {n} board(s) face up along Y, "
                                          f"1 in apart, the first {2.0 + MARGIN:g} in off the left fence, front ends on the front stop; VacuDogs under "
                                          f"each board. Run, then slide every board {RUN:g} in back (11 dog pitches) and run again - {slides} run(s) for "
                                          f"the longest board ({longest / 12:.1f} ft); a roller stand carries the overhang. Two VacuDogs under each board, on the "
                                          f"dog holes nearest each end of the run. "
                                          + (prof.get("note") or "")))
    cozy.store.save_recipe(doc, r)
    return dict(doc=doc, profile=prof["id"], boards_across=n, slides_per_board=slides)


def rosette_job(cozy, doc, prof, count, date=None):
    """bullseye rosettes in a row: the rings swept round a circle, then each square cut out with tabs"""
    S = float(prof["face"])
    gap = 0.75
    per_row = max(1, min(int(count), int((RUN + gap) // (S + gap))))
    bl = per_row * S + (per_row - 1) * gap + 2 * MARGIN
    bw = S + 2 * MARGIN
    mat = prof.get("species", "poplar")
    cozy.vector_new(doc, round(bw, 4), round(bl, 4), prof["thick"], mat, 2.0, 2.0, date)
    rings = prof.get("rings") or [[0.0, -0.25], [1.45, -0.3]]
    R = S / 2 - 0.25
    rails, outs = [], []
    for i in range(per_row):
        cx, cy = MARGIN + S / 2, MARGIN + S / 2 + i * (S + gap)
        pts = [[round(cx + R * math.cos(2 * math.pi * k / 96), 4), round(cy + R * math.sin(2 * math.pi * k / 96), 4)] for k in range(96)]
        cozy.vector_add_shape(doc, "vectors", id=f"ring_{i + 1}", vectors=[dict(closed=True, pts=pts)])
        cozy.vector_add_shape(doc, "rect", id=f"block_{i + 1}", x0=cx - S / 2, y0=cy - S / 2, x1=cx + S / 2, y1=cy + S / 2)
        rails.append(f"ring_{i + 1}")
        outs.append(f"block_{i + 1}")
    cozy.vector_add_op(doc, "moulding", rails, label="Rings", profile=rings, tool=7, step_across=STEP, depth_per_pass=DEPTH_STEP)
    cozy.vector_add_op(doc, "profile", outs, label="Cutout")
    cozy.vector_holddown(doc, "screws", points=[])                # screws in the board's end waste (the READ FIRST says so)
    runs = math.ceil(count / per_row)
    r = cozy.store.recipe(doc)
    r["trim_moulding"] = dict(profile=prof["id"], name=prof["name"], per_run=per_row, runs=runs,
                              read_first=f"ROSETTES: {per_row} per run on a {prof['thick']:g} x {bw:g} {mat} board; {runs} run(s) for {count}.")
    cozy.store.save_recipe(doc, r)
    return dict(doc=doc, profile=prof["id"], per_run=per_row, runs=runs)


def make_jobs(cozy, name, cl, take, date=None, only=None, lib=None):
    """a job per CNC moulding in the cut list -> [job info]; House Trim mouldings point at their own proven programs"""
    lib = lib or PF.library()
    jobs = []
    for g in cl["mouldings"]:
        p = lib["profiles"][g["profile"]]
        if only and g["profile"] not in only:
            continue
        doc = f"{name} {_label(p)}"
        if cozy.store.exists(doc):
            _drop(cozy, doc)
        if p["make"] == "cnc_moulding":
            longest = max(b["stock"] for b in g["boards"])
            info = moulding_job(cozy, doc, p, len(g["boards"]), longest, date=date)
            groups = math.ceil(len(g["boards"]) / info["boards_across"])
            # runs: every group of boards slides along its longest board
            runs = 0
            bs = sorted((b["stock"] for b in g["boards"]), reverse=True)
            for k in range(groups):
                L = bs[k * info["boards_across"]]
                runs += max(1, math.ceil((L - OVERLAP) / RUN))
            info.update(runs=runs, groups=groups)
            jobs.append(info)
        elif p["make"] == "cnc_rosette":
            count = sum(q["qty"] for q in take["pieces"] if q["profile"] == g["profile"])
            jobs.append(rosette_job(cozy, doc, p, count, date=date))
        elif p["make"] == "house_trim":
            jobs.append(dict(doc=None, profile=p["id"], existing=p.get("programs"), sections=len(g["boards"]),
                             note=f"{p['name']}: the House Trim family's proven programs ({p.get('programs')}); {len(g['boards'])} sections of "
                                  f"{p.get('fixed_stock', 46):g} in"))
    return jobs


def _drop(cozy, doc):
    """a re-run replaces its own earlier moulding job (only one this module made)"""
    import shutil
    r = cozy.store.recipe(doc)
    if "trim_moulding" not in r:
        raise ValueError(f"{doc} already exists and is not a trim moulding job - rename the building")
    shutil.rmtree(cozy.store.dir(doc), ignore_errors=True)


# House Trim panel times (Masso estimates, 10-12 Do-It-All bed redo): minutes per panel, pieces per panel
HOUSE_TRIM = {"crown_r2": (30.4 * 60, 6), "chair_r1": (23.5 * 60, 9)}


def programs_for_quote(cozy, jobs):
    """the jobs' programs as cam/timing.py wants them (runs = slides x board groups)"""
    progs = []
    for j in jobs:
        if j.get("doc"):
            t = cozy.vector_tree(j["doc"])
            for s in t["setups"]:
                for q in s["programs"]:
                    progs.append(dict(file=q["file"], setup="flat", setup_id=f"{j['doc']}:{s['id']}", bit=q["tool"], runs=j.get("runs", 1),
                                      masso_min=float(q.get("masso_min") or 0.0), source="CozyCheck" if q.get("light") == "green" else "estimated"))
        elif j.get("profile") in HOUSE_TRIM:
            mins, per = HOUSE_TRIM[j["profile"]]
            panels = math.ceil(j["sections"] / per)
            progs.append(dict(file=f"{j['existing']} (House Trim, {per} per panel)", setup="carving", setup_id=j["profile"], bit=1, runs=panels,
                              masso_min=mins, source="House Trim Masso estimate per panel"))
    return progs
