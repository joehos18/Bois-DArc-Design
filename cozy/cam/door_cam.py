"""M1: CAM for ONE frame-and-panel door, read from the FreeCAD model, one piece at a time (plan 3c "CAM one piece at a time").

Setups (the same faces up / the same zeros as the Pine Welsh Dresser door programs, so the two can be compared):
  VERTICAL LEAF  rail tenons (T1), from the rail body's tenons
  FLAT (2x3x4 block 2 in off the front + left fences, zero = the fence corner)
    stile LEFT  (the mirrored LEFT instance)  INNER edge up, bottom end left, BACK face toward you    - mortises + stopped rabbet (T2)
    stile RIGHT                               INNER edge up, bottom end left, FRONT face toward you
    rail BOTTOM  TOP edge up,  FRONT face toward you  - panel rabbet between the shoulders (T2)
    rail TOP     BOTTOM edge up, BACK face toward you
  FLAT carving: the panel on its own blank (3/4 margin), zero = blank front-left corner, Z0 = blank top:
    Rough (T2) / Finish (T7) / Detail (T8) / Fine Detail (T9) / Cutout (T5)
Every program: its own audit, then CozyCheck. Nothing is published without both PASS."""
import json
import os
import time

import numpy as np

from ..model.design import frac
from ..plugins import loader
from . import from_model as fm
from .joinery import OFF, PARE

RELIEF_ENV = dict(RELIEF_MAX_HOP="60", RELIEF_E_STEP="0.015", RELIEF_E_MIN="1.0", RELIEF_ROUGH_PAD="0.45")    # door_panels_cam 10-17
RELIEF_NAMES = {"R": "Rough", "F": "Finish", "D": "Detail", "E": "Fine Detail", "C": "Cutout"}
MARGIN = 0.75


def plan(cozy, doc, door="door", date="10-17-2026", piece="Dresser Door", job_title="COZY CAD DOOR TEST - PINE WELSH DRESSER DOOR",
         relief_map=None, work=None):
    """Read the model and prepare every plugin input. Returns (joinery inputs, relief inputs, meta)."""
    from ..core.api import FC_LOCK
    with FC_LOCK:
        des = cozy.engine.design(doc)
        nm = lambda w: f"{date} {piece} {w}.nc"
        progs, j = joinery(cozy, des, door, nm)
        t0, S, DT, stile_len, rail_len, R_w, R_d, md = (j[k] for k in ("tenon", "S", "DT", "stile_len", "rail_len", "R_w", "R_d", "md"))
        jin = dict(job=job_title, programs=progs)
        # ---- panel relief
        hf = fm.heightfield(des, f"{door}/panel", 0.01, relief_map)
    os.makedirs(work, exist_ok=True)
    hf_path = os.path.join(work, "panel_heightfield.npz")
    np.savez_compressed(hf_path, z=hf["z"].astype(np.float64), res=hf["res"])     # float64: float32 rounding flips rest-area cells (Detail differed)
    PW, PH, T = hf["w"], hf["l"], hf["T"]
    BW, BL = PW + 2 * MARGIN, PH + 2 * MARGIN
    feeds = {}
    for tno, op in ((2, "relief_rough"), (7, "relief_finish"), (8, "relief_detail"), (9, "relief_fine_detail"), (5, "cutout")):
        f = cozy.shop.feed(tno, "pine", op)
        feeds[str(tno)] = [f["feed"], f["plunge"]]
    rin = dict(hf=hf_path, name="door panel", w=PW, l=PH, T=T, prefix="P-", job=job_title, runs="1 door panel",
               setup_note="read from the Bois D'Arc Design model", carve_floor=-hf["relief"]["depth"] - 0.001, detail=True, cut_out=True,
               margin=MARGIN, rough_tool=2, feeds=feeds, env=RELIEF_ENV,
               names={k: nm(f"Panel {v}") for k, v in RELIEF_NAMES.items()},
               why={"R": "T2 1/4 upcut rough: the carving's valleys are too narrow for the 1/2; zig-zag both ways (Joe 10-11), leaves 0.03",
                    "F": "T7 1/4 ball finish at 0.05 stepover, Joe's 300 IPM relief feed",
                    "D": "T8 1/8 tapered ball only where the 1/4 ball left more than 0.008 (rest areas)",
                    "E": "T9 1/16 tapered ball only where the 1/8 tip still left wood (the GATE asked for an R1/32 rest pass)",
                    "C": "T5 1/4 compression cut-out: clean top AND bottom edge; 4 tabs by arc length hold the panel"},
               header=dict(DATUM=f"X0 Y0 = BLANK front-left corner (blank against the FRONT + LEFT fences), Z0 = blank top (planed to {T:.4f})",
                           SETUP=f"ONE pine glue-up blank {BW:.2f} x {BL:.2f} x {T:.4f}, GRAIN FRONT-TO-BACK (along Y), show face UP, against the front + left fences; "
                                 f"screws/clamps only in the outer 3/4 margin"))
    meta = dict(panel=[PW, PH, T], blank=[round(BW, 4), round(BL, 4), T], tenon=t0, relief=hf["relief"], stile_len=stile_len, rail_len=rail_len,
                S=S, DT=DT, rabbet=[R_w, R_d], mortise_depth=md)
    return jin, rin, meta


def joinery(cozy, des, door, nm, body=None):
    """the door's joinery programs, read from the model: the rails' tenons on the leaf, then each stile and rail on edge.
    body (10-23 #142, mixed_door.py): {part: its tenons, checked on its EXACT body} for the parts that went the body route - such a part
    gets no flat program here (its body jobs cut it), and its tenons go on the one leaf program only when they are the others' exactly.
    -> (programs, dict(tenon, S, DT, stile_len, rail_len, R_w, R_d, md))"""
    body = body or {}
    ten = {r: body[r] if r in body else fm.tenons(des, f"{door}/{r}") for r in ("rail_bot", "rail_top")}
    if "rail_top" not in body and not ten["rail_top"]:
        raise RuntimeError(f"the door CAM reads {door}/rail_top's tenons from the model and found none - "
                           f"its tenon ends are not in the model (a body-route rail must be supplied as its "
                           f"exact body), so the stile mortise that receives them cannot be matched")
    if not ten["rail_bot"]:                         # 10-23 #142: an IndexError here let Generate say "done" and make nothing
        raise RuntimeError(f"the door CAM reads the New Door model's rail tenons, and {door}/rail_bot has none - this door is not "
                           f"built the New Door way, so the door CAM cannot cut it")
    t0 = ten["rail_bot"][0]
    if any((t["tw"], t["tt"], t["tl"], t["W"], t["t"]) != (t0["tw"], t0["tt"], t0["tl"], t0["W"], t0["t"]) for t in ten["rail_bot"] + ten["rail_top"]):
        raise RuntimeError("the 4 tenons differ - one leaf program cannot cut them all")
    if not all(t["centred"] for t in ten["rail_bot"] + (ten["rail_top"] if "rail_top" in body else [])):
        raise RuntimeError("tenon is not centred - the leaf program assumes a centred tenon")
    if "stile_R" in body:
        raise NotImplementedError(f"{door}/stile_R is an exact body - the door joinery reads its mortises from the right stile's model")
    st_cuts = {c["name"]: c for c in fm.placed_cuts(des, f"{door}/stile_R")}
    md = st_cuts["mortise_bot"]["box"][3]
    rab = st_cuts["rabbet"]["box"]
    R_w, R_d = rab[3], rab[4]
    # W14 the fit rule, stated: the mortise must CLEAR its rail tenon on both faces and be DEEPER than it is long
    for _k in ("tw", "tt", "tl"):
        if not isinstance(t0.get(_k), (int, float)) or not 0 < t0[_k]:
            raise RuntimeError(f"{door}/rail_bot: the rail tenon's {_k} is not stated ({t0.get(_k)!r}) - the door CAM cannot check a stile "
                               f"mortise against a tenon it cannot size")
    for _m in ("mortise_bot", "mortise_top"):
        _b = st_cuts[_m]["box"]
        _gy, _gz = (_b[4] - t0["tt"]) / 2, (_b[5] - t0["tw"]) / 2
        if _gy <= 0 or _gz <= 0:
            raise RuntimeError(f"{door}/{_m}: the mortise {_b[4]:.4f} x {_b[5]:.4f} does not clear its rail tenon {t0['tt']:g} x {t0['tw']:g} "
                               f"(smallest side gap {min(_gy, _gz):+.4f} in) - an interference fit; the mortise must be the tenon + 2 x Fit")
        if _b[3] <= t0["tl"]:
            raise RuntimeError(f"{door}/{_m}: the mortise is {_b[3]:.4f} deep and its rail tenon {t0['tl']:g} long - the tenon bottoms out "
                               f"({_b[3] - t0['tl']:+.4f} in); the mortise must be the tenon + MortiseExtra")
    stile_len = fm.part_box(des, f"{door}/stile_L")[5]
    S, DT = t0["W"], t0["t"]
    mb = st_cuts["mortise_bot"]["box"]                                  # W23: the stile's own mortise (width,length,depth), not the rail's tenon
    mort = f"2 rail mortises {frac(mb[4])} x {frac(mb[5])} x {frac(md)} + stopped panel rabbet {frac(R_w)} x {frac(R_d)}, INNER edge"
    progs = []
    for side, up, uv, face in (("L", "+x", ["z", "y", False, True], "BACK"), ("R", "-x", ["z", "y", False, False], "FRONT")):
        path = f"{door}/stile_{side}"
        if f"stile_{side}" in body:
            continue
        word = "Left" if side == "L" else "Right"
        progs.append(dict(kind="flat", fname=nm(f"Stile {word}"), title=f"DOOR STILE {word.upper()}: {mort}", name=path,
                          box=fm.part_box(des, path), cuts=fm.placed_cuts(des, path), up=up, uv=uv, tool=2,
                          datum=f"stile ON EDGE, INNER edge up, BOTTOM end toward the left fence, {face} face toward the front fence",
                          setup=f"stile {frac(stile_len)} x {frac(S)} x {frac(DT)}; {PARE}; round the panel corners r 1/8",
                          runs=f"1 = stile_{side}" + (" (the LEFT stile - mirror of the right one)" if side == "L" else "")))
    rail_len = fm.part_box(des, f"{door}/rail_bot")[3]
    for which, up, uv, edge, face in (("Bottom", "+z", ["x", "y", False, False], "TOP", "FRONT"), ("Top", "-z", ["x", "y", False, True], "BOTTOM", "BACK")):
        path = f"{door}/rail_{'bot' if which == 'Bottom' else 'top'}"
        if path.split("/")[-1] in body:
            continue
        progs.append(dict(kind="flat", fname=nm(f"Rail {which}"), title=f"DOOR {which.upper()} RAIL: panel rabbet {frac(R_w)} x {frac(R_d)} in the {edge} (inner) edge, between the shoulders",
                          name=path, box=fm.part_box(des, path), cuts=fm.placed_cuts(des, path), up=up, uv=uv, tool=2,
                          datum=f"rail ON EDGE, {edge} edge up, LEFT end toward the left fence, {face} face toward the front fence",
                          setup=f"rail {frac(rail_len)} x {frac(S)} x {frac(DT)} on edge (tenons cut first on the leaf)", runs=f"1 = rail_{'bot' if which == 'Bottom' else 'top'}"))
    f_ten = [cozy.shop.feed(1, "pine", "tenon"), cozy.shop.feed(1, "pine", "tenon"), cozy.shop.feed(1, "pine", "tenon_finish")]
    progs.insert(0, dict(kind="leaf_tenon", fname=nm("Rail Tenons"),
                         title=f"DOOR RAILS ({S} x {DT}): {t0['tw']} x {t0['tt']} tenon, {t0['tl']} long, centred",
                         W=S, t=DT, tw=t0["tw"], tt=t0["tt"], tl=t0["tl"], tool=1, step=f_ten[0]["depth_per_pass"],
                         feeds=[[f["feed"], f["plunge"]] for f in f_ten],
                         runs=f"4 ends = rail_top + rail_bot, BOTH ends each (rails {frac(rail_len)} long)"))
    pk = cozy.shop.feed(2, "pine", "mortise")
    for p in progs:
        if p["kind"] == "flat":
            p.update(step=pk["depth_per_pass"], feed=pk["feed"], plunge=pk["plunge"])
            p["why"] = dict(
                tool="T2 1/4 upcut: narrower than the 5/16 mortise, clears its chips, and its 1 in flute reaches the 15/16 mortise",
                feeds=f"Joe 10-14: channels {pk['depth_per_pass']} per pass at {pk['feed']:.0f} IPM ({pk['source']})",
                setup="ON EDGE with the INNER edge up: every mortise and the rabbet open onto that one face - one program, one setup",
                zero="2x3x4 block 2 in off both fences: run-outs never reach a fence; zero = the fence corner",
                hand=("the LEFT stile is the mirrored instance: its own program, and the frame is checked right-handed (no mirror image)"
                      if p["name"].endswith("stile_L") else "the frame is checked right-handed (no mirror image)"))
        else:
            p["why"] = dict(tool="T1 1/2 compression: the leaf tenon method (wardrobe V01-V05) - 3 loops outside in, the last is the tenon face",
                            feeds=f"Joe's tenon feeds {f_ten[0]['feed']:.0f}/{f_ten[2]['feed']:.0f} IPM, {f_ten[0]['depth_per_pass']} per pass",
                            setup="rail END-UP on the vertical leaf: the tenon is centred both ways, so either edge and either face can be the zero",
                            order="tenons FIRST: the rails then go on edge for their rabbets, between the finished shoulders")
    return progs, dict(tenon=t0, S=S, DT=DT, stile_len=stile_len, rail_len=rail_len, R_w=R_w, R_d=R_d, md=md)


def _pic(fname):
    """CozyCheck draws the simulated wood after the program (the CAM tab's simulation picture, plan 3j)"""
    return dict(picture="simulated_wood.png", picture_title=f"{fname[:-3]} - simulated wood after the program (top view)")


def _door_keepouts(holddown, w, h, t, x=0.0, y=0.0):
    """The door panel blank's hold-down keep-outs, from the one place that computes them
    (mfg_api.holddown_keepouts), so a CozyCheck job is checked against the clamps/screws.
    For the door panel blank (3/4 in outer waste margin, cut out with T5 1/4 in bit whose outer edge reaches 1/2 in),
    corner screws sit at 1/4 in from the blank corners (r = 3/16 in) so they stay inside the outer margin and
    clear of both the carving roughing and the T5 cutout pass."""
    from .. import mfg_api
    from ..nest import bed as BED
    pts = None
    rad = None
    if holddown == "screws":
        inset = min(0.25, w / 4.0, h / 4.0)
        pts = [[inset, inset], [w - inset, inset], [inset, h - inset], [w - inset, h - inset]]
        rad = 0.1875
    _, keep = mfg_api.holddown_keepouts(holddown, dict(w=w, h=h, t=t, x=x, y=y), BED.describe(holddown), points=pts, r=rad)
    return keep


def cozycheck_jobs(nc_dir, jin, rin, meta, holddown="screws"):
    jobs = []
    for p in jin["programs"]:
        f = os.path.join(nc_dir, p["fname"]).replace("\\", "/")
        if p["kind"] == "leaf_tenon":
            # Vertical leaf: rail stands END-UP clamped at least 2 in below the end face — zero top-face screws/clamps.
            jobs.append(dict(name=p["fname"][:-3], slug="tenons", res=0.005, stock=dict(rect=[0, 0, p["W"], p["t"]], top=0.0, bottom=-6.0),
                             floor=-(p["tl"] + 0.3), keepouts=[], programs=[dict(file=f, expect_offset="G54", **_pic(p["fname"]))], g54_at=[2.0, 2.0],
                             note="leaf: G54 at the rail corner, at least 2 in inside the travel"))
        else:
            # Flat joinery ON EDGE: stile/rail stands with its narrow 7/8 in inner edge up, gripped from the sides
            # against the fences (rail vises / edge clamps) — zero top-face screws on the cut edge.
            b = p["box"]
            up = {"x": 0, "y": 1, "z": 2}[p["up"][1]]
            ui, vi = {"x": 0, "y": 1, "z": 2}[p["uv"][0]], {"x": 0, "y": 1, "z": 2}[p["uv"][1]]
            U, V, T = b[3 + ui], b[3 + vi], b[3 + up]
            jobs.append(dict(name=p["fname"][:-3], slug=p["fname"][11:-3].replace(" ", "_").lower(), res=0.01,
                             stock=dict(rect=[OFF, OFF, OFF + U, OFF + V], top=0.0, bottom=-T), floor=-(T + 0.035), keepouts=[],
                             programs=[dict(file=f, expect_offset="G54", **_pic(p["fname"]))]))
    if not rin.get("names"):                          # joinery setups only (the CAM workspace checks one setup at a time)
        return jobs
    BW, BL, T = meta["blank"]
    progs = []
    for k in ("R", "F", "D", "E", "C"):
        f = os.path.join(nc_dir, rin["names"][k]).replace("\\", "/")
        if os.path.exists(f):
            e = dict(file=f, expect_offset="G54")
            if k == "E":
                e.update(picture="panel_after_carving.png", picture_title="Door panel - simulated wood after the carving passes")
            progs.append(e)
    jobs.append(dict(name=rin["names"]["R"][11:-9].strip() + " (one blank)", slug="panel", res=0.01,
                     stock=dict(rect=[0, 0, round(BW, 3), round(BL, 3)], top=0.0, bottom=-T), floor=-(T + 0.035), keepouts=_door_keepouts(holddown, round(BW, 3), round(BL, 3), T), programs=progs))
    return jobs


def run(cozy, doc, out_root, relief_map, date="10-17-2026", log=print):
    """the whole M1 CAM run; returns a summary dict (also written as cam_summary.json)"""
    t0 = time.time()
    work = os.path.join(out_root, "prep")
    nc_dir = os.path.join(out_root, "NC")
    os.makedirs(nc_dir, exist_ok=True)
    jin, rin, meta = plan(cozy, doc, date=date, relief_map=relief_map, work=work)
    log(f"model read: {len(jin['programs'])} joinery programs + panel heightfield {meta['panel']}")
    j1 = loader.run(cozy, "joinery", jin, out_dir=os.path.join(out_root, "joinery_run"))
    j2 = loader.run(cozy, "relief_nc", rin, out_dir=os.path.join(out_root, "relief_run"))
    r1, r2 = cozy.wait(j1, 3600), cozy.wait(j2, 3600)
    for r in (r1, r2):
        if r["status"] != "done":
            raise RuntimeError(f"{r['kind']} {r['status']}: {r.get('error')}")
    import shutil
    files = []
    for r in (r1, r2):
        od = r["result"]["out_dir"]
        for f in sorted(os.listdir(od)):
            if f.endswith(".nc"):
                shutil.copy2(os.path.join(od, f), os.path.join(nc_dir, f))
                files.append(f)
    log(f"programs: {len(files)}")
    cj = cozycheck_jobs(nc_dir, jin, rin, meta)
    j3 = loader.run(cozy, "cozycheck", dict(jobs=cj), out_dir=os.path.join(out_root, "cozycheck_run"))
    r3 = cozy.wait(j3, 3600)
    if r3["status"] != "done":
        raise RuntimeError(f"cozycheck {r3['status']}: {r3.get('error')}")
    summary = dict(doc=doc, date=date, seconds=round(time.time() - t0, 1), nc_dir=nc_dir, files=files, meta=meta,
                   joinery=r1["result"]["result"], relief=r2["result"]["result"], cozycheck=r3["result"]["result"],
                   jobs=dict(joinery=r1["id"], relief=r2["id"], cozycheck=r3["id"]))
    summary["all_pass"] = bool(summary["joinery"]["all_pass"] and summary["relief"]["audit"]["pass"] and summary["cozycheck"]["pass_all"])
    summary["why"] = {p["fname"]: p["why"] for p in jin["programs"]}
    summary["why"].update({rin["names"][k]: dict(tool=w) for k, w in rin["why"].items()})
    summary["time"] = job_time(summary, jin, rin)
    with open(os.path.join(out_root, "cam_summary.json"), "w") as f:
        json.dump(summary, f, indent=1, default=str)
    return summary


def job_time(summary, jin, rin):
    """the job time estimate for this door (cozy.cam.timing): leaf tenons, flat joinery, then the carving blank"""
    from . import timing
    cc = {p["program"]: p for j in summary["cozycheck"]["jobs"] for p in j["programs"]}
    progs = []
    for p in jin["programs"]:
        leaf = p["kind"] == "leaf_tenon"
        progs.append(dict(file=p["fname"], setup="leaf" if leaf else "flat", setup_id="leaf" if leaf else p["fname"], bit=p.get("tool", 2),
                          runs=4 if leaf else 1, masso_min=cc[p["fname"]]["masso_est_min"]))
    for k in ("R", "F", "D", "E", "C"):
        f = rin["names"][k]
        if f in cc:
            progs.append(dict(file=f, setup="carving", setup_id="panel blank", bit=cc[f]["tool"], runs=1, masso_min=cc[f]["masso_est_min"]))
    return timing.estimate(progs, hand=dict(pare_mortise=4, glue_frame=1, sand_panel=1, fit_panel=1))
