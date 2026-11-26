"""Plans -> Trim, end to end (Joe 10-20: "if we are going to do trim for a contractor and he sends the plans we need to read them and
build the trim for that room or building"):

  read the plan (PDF / DXF / DWG / scan -> our reader; IFC -> the BIM session's IFC reader) -> the BIM building document
  -> Joe's fixes -> trim takeoff per room -> cut list on the stock lengths -> CNC moulding jobs (MANUFACTURE) -> quote -> installer sheet

Everything lands in the building's own document folder (store: <building>/trim/) unless out_dir says otherwise; programs are published
ONLY to a TEST folder."""
import csv
import datetime
import json
import os

from shapely.geometry import Polygon

from .. import rundate as _RD
from . import bim_link as BL
from . import cnc as CN
from . import cutlist as C
from . import fixes as FX
from . import installer as I
from . import model as M
from . import profiles as PF
from . import recognize as R
from . import scale as SC
from . import sheet as SH
from . import takeoff as T

TEST_FOLDER = "Published programs (TEST - not on the stick)"


def _stem(path):
    return os.path.splitext(os.path.basename(str(path)))[0]


def read_plan(path, name=None, page=1, scale=None, fixes=None):
    """a plan file -> (BIM building, read info, sheet or None, plan-reader building or None)"""
    ext = os.path.splitext(str(path))[1].lower()
    name = name or _stem(path)
    if ext in (".rvt", ".rfa"):
        b, notes = rvt_open(path)
        b["name"] = name
        info = dict(source=os.fspath(path), format="rvt", how="Revit read by the BIM workspace's Revit reader (rvt-rs -> IFC4)",
                    notes=notes, revit_import=b.get("revit_import"))
        b["plan"] = info
        return b, info, None, None
    if ext == ".ifc":
        from ..bim import ifc as IFC
        b = IFC.open(path)
        b["name"] = name
        info = dict(source=os.fspath(path), format="ifc", how="IFC read by the BIM workspace's reader (IfcOpenShell)",
                    notes=b.get("ifc_import_notes", []))
        b["plan"] = info
        return b, info, None, None
    sheet = SH.read(path, max(0, int(page or 1) - 1))
    st = scale or FX.scale_of(fixes)
    given = SC.parse_scale(st) if st else None
    segs = R.raw_segments(sheet["paths"])
    if sheet["units"] == "in":                                 # DXF / DWG: drawn full size (the printed dimensions may prove otherwise)
        sc = SC.find_scale(sheet["texts"], segs, given)
        if not given:
            if sc["dims_factor"] and sc["dims_agree"] >= 2 and abs(sc["dims_factor"] - 1) > 0.03:
                sc.update(factor=sc["dims_factor"], how=f"drawing units scaled by {sc['dims_factor']:.4g} ({sc['dims_agree']} dimensions agree)")
            else:
                sc.update(factor=1.0, how="drawn full size" + (f" ({sc['dims_agree']} of {sc['dims_total']} printed dimensions agree)"
                                                                if sc["dims_total"] else ""), warning=None)
    else:
        sc = SC.find_scale(sheet["texts"], segs, given)
    if not sc.get("factor"):
        raise ValueError(f"{os.path.basename(path)}: no scale in the title block and no printed dimension to prove one - type it in Fixes "
                         "(scale 1/4)")
    plan, rep = R.read_building(sheet, sc["factor"], name)
    lv = M.level(plan)
    if not lv["rooms"]:
        raise ValueError(f"{os.path.basename(path)}: walls found ({rep['walls']}) but no closed rooms - check the scale (Fixes: scale 1/4) or "
                         "send a cleaner PDF / the DXF")
    b, _ = BL.to_bim(name, plan, Polygon(plan["shell"]))
    info = dict(source=os.fspath(path), format=sheet["format"], page=int(page or 1), scale=dict(factor=sc["factor"], how=sc["how"],
                warning=sc.get("warning"), title=sc.get("title")), map=plan["map"], report=rep, warnings=sheet.get("warnings", []))
    b["plan"] = info
    return b, info, sheet, plan


ASK_FOR_IFC = ("ask the contractor to export IFC from Revit (File > Export > IFC) or to print the floor plan to PDF - Bois D'Arc Design reads "
               "both")


def rvt_open(path):
    """a Revit project -> (BIM building, the reader's lines: what it approximated / left out, its notes, "check every wall" for the
    experimental years). The BIM workspace's own Revit reader (cozy/bim/revit.py: rvt-rs -> IFC4 -> the building). It refuses with a
    ValueError: when the file cannot be read its message carries the reader's own "ask for an IFC" advice; a missing file, a family /
    template or another extension say so plainly"""
    if not os.path.isfile(path):
        raise ValueError(f"no such file: {path}")
    try:
        from ..bim import revit as RV
    except ImportError:
        RV = None
    if RV is None or not hasattr(RV, "open_revit"):
        raise ValueError(f"{os.path.basename(str(path))}: this machine's Bois D'Arc Design cannot read Revit files yet - {ASK_FOR_IFC}")
    import tempfile
    ifc_path = os.path.join(tempfile.mkdtemp(prefix="cozy_revit_"), os.path.splitext(os.path.basename(str(path)))[0] + ".ifc")
    b = RV.open_revit(path, ifc_path)                            # ValueError passes through: the reader's own words
    ri = b.get("revit_import") or {}
    notes = []
    if ri.get("revit_version") or ri.get("mode"):
        notes.append(f"Revit {ri.get('revit_version', '?')}, read as {ri.get('mode', '?')}" +
                     (" - EXPERIMENTAL for this year: check every wall" if ri.get("experimental") else ""))
    notes += [str(x) for x in (ri.get("lines") or [])]
    notes += [str(x) for x in (b.get("ifc_import_notes") or [])]
    return b, notes


def _report_lines(info, lv):
    out = []
    if info.get("format") in ("ifc", "bim", "rvt"):
        out.append(f"{dict(rvt='REVIT').get(info['format'], info['format'].upper())}: {len(lv['walls'])} walls, {len(lv['openings'])} openings, {len(lv['rooms'])} rooms")
        notes = [str(n) for n in (info.get("notes") or [])]
        out += notes[:8] + ([f"... and {len(notes) - 8} more notes (in the takeoff JSON)"] if len(notes) > 8 else [])
        if lv.get("name") and "," in str(lv.get("name")):
            out.append(f"Levels with rooms: {lv['name']}")
        return out
    sc = info["scale"]
    out.append(f"Scale: 1 : {sc['factor']:g} - {sc['how']}")
    if sc.get("warning"):
        out.append("CHECK: " + sc["warning"])
    rep = info["report"]
    out.append(f"Walls {rep['walls']}, doors {rep['doors']}, windows {rep['windows']}, cased openings {rep['cased']}, rooms {rep['rooms']}")
    if rep.get("unnamed"):
        out.append(f"No name found for {', '.join(rep['unnamed'])} - rename them in Fixes")
    for r in lv["rooms"]:
        out.append(f"{r['id']} {r['name']}: {r['area_sqft']} sq ft, ceiling {SC.show(r.get('ceiling') or 96)}")
    for o in lv["openings"]:
        if "check" in str(o.get("how", "")):
            out.append(f"CHECK {o['id']}: {o['how']}")
    out += [f"Note: {w}" for w in info.get("warnings", [])[:4]]
    return out


@_RD.run                                                     # DATE-1: one job date for the whole run
def plans_to_trim(cozy, plan=None, name=None, page=1, scale=None, rooms=None, fixes=None, cnc=True, generate=True, publish_dir=None,
                  out_dir=None, replace=True, date=None, **trim):
    """the whole run -> the answer the window's dialog shows (why lines, cut list rows, jobs) + every file it wrote"""
    opts = T.options(**{k: v for k, v in trim.items() if v not in (None, "")})
    lib = PF.with_wood(PF.library(), opts.get("wood"))
    sheet = rplan = None
    if plan:
        b, info, sheet, rplan = read_plan(plan, name, page, scale, fixes)
        name = b["name"]
        if cozy.store.exists(name):
            old = cozy.store.recipe(name)
            if old.get("kind") != "bim" or not old.get("plan"):
                raise ValueError(f"{name!r} is already a {'hand-drawn building' if old.get('kind') == 'bim' else 'design'} - give the plan "
                                 "a building name of its own")
            if not replace:
                raise ValueError(f"{name!r} was read before - replace=true reads it again")
    else:
        if not name:
            raise ValueError("a plan file (PDF, DXF, DWG, IFC or a scan) - or the name of a BIM building to trim")
        if not cozy.store.exists(name):
            raise ValueError(f"no building {name!r} yet - pick the contractor's plan file (PDF, DXF, DWG, IFC or a scan), or make the "
                             "building in BIM first")
        b = cozy.store.recipe(name)
        if b.get("kind") != "bim":
            raise ValueError(f"{name} is not a building (BIM) document")
        info = b.get("plan") or dict(source="BIM", format="bim")
    applied = FX.apply(b, fixes) if fixes else []
    b["trim"] = dict(opts, stock_ft=list(opts["stock_ft"]), rooms=rooms, fixes=fixes)
    cozy.store.save_recipe(name, b)
    out = out_dir or cozy.store.p(name, "trim")
    os.makedirs(out, exist_ok=True)
    pb = BL.as_plan(b)
    lv = M.merged(pb)
    busiest = max(M.all_levels(pb), key=lambda x: len(x["rooms"]))
    want = [x.strip() for x in str(rooms).replace(";", ",").split(",") if x.strip()] if rooms else None
    take = T.takeoff(pb, opts, want, lib)
    if not take["pieces"]:
        raise ValueError("no trim pieces - every room skipped or none matched " + str(rooms))
    cl = C.cut_list(take, opts, lib)
    date = date or _RD.job_date()                           # (DATE-1: the run's date)
    jobs, bg = [], None
    if cnc:
        jobs = CN.make_jobs(cozy, name, cl, take, date=date, lib=lib)
    progs = []
    for j in jobs:
        if j.get("doc"):
            try:
                e = cozy.quote(j["doc"])
                for p in e["programs_in"]:
                    progs.append(dict(p, runs=j.get("runs", 1), setup_id=f"{j['doc']}:{p['setup_id']}"))
            except Exception as ex:                             # the quote then says what it could not estimate
                take["notes"].append(f"{j['doc']}: no time estimate ({ex})")
    progs += [p for p in CN.programs_for_quote(cozy, [j for j in jobs if not j.get("doc")])]
    q = C.quote(take, cl, progs)
    # files
    files = {}
    title = name
    files["installer"] = I.installer_sheet(os.path.join(out, f"{date} {name} Trim Installer Sheet.pdf"), title, M.all_levels(pb), take, cl, q)["path"]
    pic = I.plan_read_picture(os.path.join(out, f"{date} {name} Plan Read.png"), title + ("" if rplan or len(pb["levels"]) == 1 else
                              f" - {busiest['name']}"), rplan["levels"][0] if rplan else busiest, sheet,
                              rplan.get("map") if rplan else None, _report_lines(info, lv))
    files["plan_read"] = pic["png"]
    files["takeoff"] = os.path.join(out, f"{date} {name} Trim Takeoff.json")
    with open(files["takeoff"], "w", encoding="utf-8") as f:
        json.dump(dict(building=name, plan=info, options=take["options"], rooms=take["rooms"], pieces=take["pieces"], cut_list=cl, quote=q,
                       fixes=applied), f, indent=1, default=str)
    files["cut_list"] = os.path.join(out, f"{date} {name} Trim Cut List.csv")
    with open(files["cut_list"], "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["piece", "room", "side", "what", "moulding", "length", "length_in", "end 1", "end 2", "board", "stock"])
        where = {}
        for g in cl["mouldings"]:
            for bd in g["boards"]:
                for pid in bd["pieces"]:
                    where[pid.split("#")[0]] = (f"{g['profile']}-{bd['n']}", bd["stock_show"])
        for p in take["pieces"]:
            bd = where.get(p["id"], ("", ""))
            w.writerow([p["id"], f"{p['room']} {p['room_name']}", p["side"], p["kind"], p["profile_name"], p["show"], p["length"], p["ends"][0],
                        p["ends"][1], bd[0], bd[1]])
    # programs: generated + published to the TEST folder in the background (one piece at a time, like every job)
    test_dir = publish_dir or os.path.join(out, TEST_FOLDER)
    gen_docs = [j["doc"] for j in jobs if j.get("doc")]
    if gen_docs and generate:
        bg = cozy.submit(lambda ctx: _generate_publish(cozy, gen_docs, test_dir, ctx), kind=f"plans to trim CNC ({len(gen_docs)} jobs)",
                         time_limit=6 * 3600)
    # the dialog's answer
    why = {}
    why["1 plan"] = (f"{os.path.basename(info.get('source', ''))}: " + "; ".join(_report_lines(info, lv)[:2])) if plan else f"BIM building {name}"
    trimmed = [r for r in take["rooms"] if r["pieces"]]
    none = len(take["rooms"]) - len(trimmed)
    why["2 rooms"] = ("; ".join(f"{r['id']} {r['name']} {r['pieces']} pcs" for r in trimmed[:12])
                      + (f"; ... and {len(trimmed) - 12} more rooms (a page each on the installer sheet)" if len(trimmed) > 12 else "")
                      + (f"; {none} rooms get no trim (elevators, stairs, shafts, garages ... or skipped in Fixes)" if none else ""))
    t = cl["total"]
    why["3 trim"] = (f"{t['pieces']} pieces, {t['lf_installed']} LF installed, {t['lf_bought']} LF bought on {t['boards']} boards "
                     f"({t['waste_pct']} % waste), {t['board_feet']} bd ft, ${t['cost']:,.2f} lumber")
    why["4 buy"] = "; ".join(f"{g['name']}: " + ", ".join(f"{n} x {k}" for k, n in g["buy"].items()) for g in cl["mouldings"])
    why["5 quote"] = q["sentence"]
    if jobs:
        why["6 CNC"] = "; ".join((f"{j['doc']}: {j.get('boards_across', j.get('per_run'))} across, {j.get('runs')} run(s)" if j.get("doc")
                                  else j.get("note", "")) for j in jobs) + (f" - generating + publishing to the TEST folder (job {bg})" if bg else "")
    why["7 files"] = f"installer sheet {os.path.basename(files['installer'])}; folder {out}"
    if applied:
        why["8 fixes"] = "; ".join(f"{a}: {r}" for a, r in applied)
    if q.get("to_confirm"):
        why["9 to confirm (Joe)"] = "; ".join(q["to_confirm"])
    notes = list(take["notes"])
    summary = [dict(part=g["name"], qty=g["pieces"], size="buy " + ", ".join(f"{n} x {k}" for k, n in g["buy"].items())
                    + f" - {g['lf_installed']} LF, {g['waste_pct']} % waste, ${g['cost']:,.2f}") for g in cl["mouldings"]]
    return dict(building=name, doc=name, why=why, notes=notes, cut_list=summary, pieces_csv=files["cut_list"], jobs=gen_docs, engine_job=bg, files=files,
                folder=out, test_folder=test_dir, rooms=take["rooms"], totals=cl["total"], quote=dict((k, q[k]) for k in (
                    "total_h", "shop_days", "done_by", "lumber_cost", "machine_cost", "hand_cost", "total_cost", "machine_min", "hand_min")),
                mouldings=[dict((k, g[k]) for k in ("profile", "name", "buy", "lf_installed", "lf_bought", "waste_pct", "board_feet", "cost"))
                           for g in cl["mouldings"]], fixes=[dict(line=a, result=r) for a, r in applied], plan=dict(
                    (k, v) for k, v in info.items() if k in ("source", "format", "page", "scale", "report", "notes")))


def _generate_publish(cozy, docs, dest, ctx):
    from ..vector import workspace as W
    os.makedirs(dest, exist_ok=True)
    done = []
    for d in docs:
        ctx.log(f"{d}: generating")
        W.generate_all(cozy, d, ctx.log, W.plan)
        sub = os.path.join(dest, d)
        if os.path.exists(sub):                                   # an earlier publish of this job: kept, moved aside (never deleted)
            import shutil
            old = os.path.join(dest, "_superseded", f"{d} {datetime.datetime.now():%Y%m%d-%H%M%S}")
            os.makedirs(os.path.dirname(old), exist_ok=True)
            shutil.move(sub, old)
            ctx.log(f"{d}: the earlier publish moved to {old}")
        cozy.vector_publish(d, os.path.join(sub, "NC"))          # the programs in NC; READ FIRST, cut list + wood picture beside it
        note = (cozy.store.recipe(d).get("trim_moulding") or {}).get("read_first")
        rf = os.path.join(sub, "READ FIRST.md")
        if note and os.path.exists(rf):                           # how the boards go through (Plans to Trim's own lines)
            with open(rf, "a", encoding="utf-8") as f:
                f.write("\n## The moulding run (Plans to Trim)\n\n" + note + "\n")
        ctx.log(f"{d}: published to {sub}")
        done.append(dict(doc=d, folder=sub))
    return dict(published=done)
