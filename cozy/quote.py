"""Quotes from the model (plan 3l-12 + M3): cutting + setups + bit changes + air passes + hand work, in hours and minutes and
fractional 18-hour shop days, with a done-by date and material summary - for ANY woodworking job (vector job, nested job, door,
body-routed design, or general shelves / benches / cabinets / multi-part design).

Cutting minutes per program: CozyCheck's Masso estimate when the program is generated (green); otherwise the same Masso time model
(acceleration 19.685 in/s^2, slowing at corners, 600/300 rapids - cozycheck.times, imported read-only) run on the toolpath we would
write, marked "estimated (not generated yet)", or cut-list perimeter/pass estimation for general designs not yet sent to CAM.
The shop-time rules and the calibration from Joe's real times are cozy/cam/timing.py."""
import math
import os
import sys
import tempfile

from .cam import timing
from .units import shop_frac

COZYCHECK = os.environ.get("COZYCHECK_DIR", r"/path/to/workspace\Claude\cozycheck")


def fmt_hm(minutes):
    """Format minutes as clean hours & minutes (never ugly decimals like '0.0 h' or '0.1 h')."""
    mins = float(minutes or 0.0)
    if mins <= 0.0:
        return "0 min"
    m = int(round(mins))
    if m == 0:
        return "< 1 min"
    h, rem = divmod(m, 60)
    if h == 0:
        return f"{rem} min"
    if rem == 0:
        return f"{h} h"
    return f"{h} h {rem} min"


def fmt_shop_days(total_min, day_h=18.0):
    """Format total minutes as a clean shop fraction of Joe's 18-hour shop days (never '0.03 of your 18-hour shop days')."""
    days = float(total_min or 0.0) / 60.0 / float(day_h)
    if days <= 0.0:
        return "0 of your 18-hour shop days"
    if days < 1.0 / 16.0:
        return "under 1/16 of your 18-hour shop days"
    den = 8 if days < 1.0 else 4
    n = max(1, int(round(days * den)))
    whole, rem = divmod(n, den)
    if rem == 0:
        fstr = str(whole)
    else:
        g = math.gcd(rem, den)
        f = f"{rem // g}/{den // g}"
        fstr = f"{whole} {f}" if whole else f
    return f"{fstr} of your 18-hour shop days"


def masso_minutes(nc_path):
    """(programmed, Masso estimate) minutes of a program file - CozyCheck's own time model"""
    from .cam import cozycheck_m4 as cozycheck
    P = cozycheck.parse(nc_path)
    return cozycheck.times(P["moves"])


def _vector_programs(cozy, doc, planner=None):
    from .vector import program as PG, workspace as W
    t = W.tree(cozy, doc, planner)
    pl = (planner or W.plan)(cozy, doc)
    progs, notes = [], []
    pmap = {p["id"]: (s, p) for s in pl["setups"] for p in s["programs"]}
    for s in t["setups"]:
        for q in s["programs"]:
            m = q["masso_min"] if q["light"] == "green" else None
            src = "CozyCheck (generated, green)"
            if m is None:
                ss, p = pmap[q["id"]]
                segs, _ = W.build(p, ss)
                with tempfile.TemporaryDirectory() as d:
                    f = os.path.join(d, "q.nc")
                    PG.write(f, segs, "QUOTE", p["label"], p["label"], p["tool"], "-", ss["zero"], ss["setup"], "1 run", cozy.shop.machine())
                    m = masso_minutes(f)[1]
                src = "estimated (not generated yet)"
            progs.append(dict(file=q["file"], setup="flat", setup_id=s["id"], bit=q["tool"], runs=1, masso_min=float(m), source=src))
    return progs, notes


def _material_from_parts(rows, waste=0.15):
    """Summarize lumber board-feet and sheet count from a list of {T, W, L, qty, species} rows."""
    net_bf = 0.0
    area_in2 = 0.0
    parts_count = 0
    species = set()
    for row in rows:
        qty = int(row.get("qty", 1))
        T = float(row.get("T", 0.75))
        W = float(row.get("W", 0.0))
        L = float(row.get("L", 0.0))
        net_bf += (T * W * L / 144.0) * qty
        area_in2 += (W * L) * qty
        parts_count += qty
        if row.get("species"):
            species.add(str(row["species"]))
    waste_bf = net_bf * waste
    total_bf = net_bf + waste_bf
    sheets_4x8 = math.ceil(area_in2 / (48.0 * 96.0 * 0.85)) if area_in2 > 0 else 0
    sheets_bed = math.ceil(area_in2 / (45.0 * 45.0 * 0.80)) if area_in2 > 0 else 0
    return dict(
        parts_count=parts_count,
        species=sorted(species) or ["pine"],
        net_board_feet=round(net_bf, 2),
        waste_board_feet=round(waste_bf, 2),
        total_board_feet=round(total_bf, 2),
        sheets_4x8=sheets_4x8,
        sheets_bed=sheets_bed,
    )


def _general_design_programs(cozy, doc):
    """Estimate programs + material summary for any general woodworking design (shelves, benches, cabinets, doors,
    multi-part assemblies) from its cut list when CAM programs are not yet generated."""
    rows = []
    try:
        rows = cozy.cut_list(doc)
    except Exception:
        r = cozy.store.recipe(doc)
        for p in r.get("parts") or []:
            rows.append(dict(
                part=p.get("name") or p.get("part") or "Part",
                qty=int(p.get("qty", 1)),
                T=float(p.get("T", p.get("t", r.get("thickness", 0.75)))),
                W=float(p.get("W", p.get("w", 6.0))),
                L=float(p.get("L", p.get("l", 12.0))),
                species=p.get("species", r.get("material", "pine")),
                setup=p.get("setup", "flat"),
            ))
    if not rows:
        return [], [], None
    feed_ipm = 100.0
    try:
        feed_ipm = float(cozy.shop.feed(2, "pine", "pocket").get("feed") or 100.0)
    except Exception:
        pass
    progs, notes = [], []
    valid_setups = {"flat", "leaf", "carving", "rotary"}
    tool_for = {"flat": 5, "leaf": 1, "carving": 7, "rotary": 2}
    for idx, row in enumerate(rows, 1):
        name = str(row.get("part") or row.get("name") or f"Part {idx}")
        qty = max(1, int(row.get("qty", 1)))
        T = max(0.125, float(row.get("T", 0.75)))
        W = max(0.5, float(row.get("W", 4.0)))
        L = max(0.5, float(row.get("L", 12.0)))
        setup = str(row.get("setup") or "flat").lower()
        if setup not in valid_setups:
            setup = "flat"
        perim = 2.0 * (W + L)
        passes = max(1, math.ceil((T + 0.035) / 0.125))
        # Perimeter cut + allowance for joinery/pockets, plunges, and rapids
        cut_min = max(0.5, round((perim * passes) / max(20.0, feed_ipm) + 0.5, 2))
        if setup == "carving":
            cut_min = max(cut_min, round((W * L) / 14.0, 2))
        progs.append(dict(
            file=f"{name} (estimated)",
            setup=setup,
            setup_id=f"est-{setup}-{idx}",
            bit=tool_for[setup],
            runs=qty,
            masso_min=float(cut_min),
            source="estimated from cut list (not generated yet)",
        ))
    notes.append("Estimated from cut-list geometry using shop feeds (generate CAM programs for exact CozyCheck Masso times)")
    return progs, notes, _material_from_parts(rows)


def quote(cozy, doc, hand=None, start=None):
    r = cozy.store.recipe(doc)
    kind = r.get("kind")
    if kind == "bim":                     # a building (BIM, 10-20): its framing lumber list, priced (cozy/bim/lumber.py)
        return cozy.bim_quote(doc)
    mat_info = None
    if kind == "vector_job":
        progs, notes = _vector_programs(cozy, doc)
        st = r.get("stock") or {}
        if st.get("w") and st.get("h") and st.get("t"):
            mat_info = _material_from_parts([dict(T=st["t"], W=st["h"], L=st["w"], qty=1, species=r.get("material", "pine"))])
    elif kind == "nest_job":
        from .nest import job as NJ
        progs, notes = _vector_programs(cozy, doc, NJ.planner)
        lay = r.get("layout") or {}
        sm = lay.get("summary") or {}
        mat_info = dict(
            parts_count=int(sm.get("parts_placed", sum(int(p.get("qty", 1)) for p in r.get("parts", [])))),
            species=[r.get("material", "pine")],
            net_board_feet=round(float(sm.get("part_board_feet", 0.0)), 2),
            total_board_feet=round(float(sm.get("board_feet", 0.0)), 2),
            sheets=int(sm.get("sheets", len(lay.get("sheets", [])))),
        )
    else:
        from .cam import body_jobs, workspace
        progs, notes = [], []
        try:
            t = workspace.tree(cozy, doc)
            if t.get("body"):
                idx = body_jobs.index(cozy, doc) or {}
                for j in idx.get("jobs", []):
                    jp, jn = _vector_programs(cozy, j["doc"])
                    progs += jp
                    notes += jn
            else:
                for s in t["setups"]:
                    for op in s["ops"]:
                        if op.get("masso_min") is None:
                            notes.append(f"{op['file']}: not generated yet - estimated from geometry")
                            continue
                        progs.append(dict(file=op["file"], setup=s["type"], setup_id=s["id"], bit=op["tool"], runs=1,
                                          masso_min=float(op["masso_min"]), source="CozyCheck"))
            try:
                mat_info = _material_from_parts(cozy.cut_list(doc))
            except Exception:
                mat_info = None
            if not progs:
                progs, gnotes, gmat = _general_design_programs(cozy, doc)
                notes += gnotes
                mat_info = mat_info or gmat
        except (NotImplementedError, RuntimeError):
            progs, notes, mat_info = _general_design_programs(cozy, doc)
    if not progs:
        raise ValueError(f"{doc}: nothing to quote yet")
    e = timing.estimate(progs, hand=hand, start=start)
    e["programs_in"] = progs
    e["notes"] = notes
    if mat_info is not None:
        e["material"] = mat_info
    total_min = float(e["shop_min"]) + float(e["hand_min"])
    setup_bit_min = max(0.0, float(e["shop_min"]) - float(e["machine_min"]) - float(e["air_min"]))
    e["time_display"] = fmt_hm(total_min)
    e["shop_days_display"] = fmt_shop_days(total_min)
    e["sentence"] = (
        f"{e['time_display']} ({e['shop_days_display']}; cutting {fmt_hm(e['machine_min'])}, "
        f"air passes {fmt_hm(e['air_min'])}, setups + bit changes {fmt_hm(setup_bit_min)}, "
        f"hand work {fmt_hm(e['hand_min'])}); done by {e['done_by']} if started tomorrow"
    )
    if mat_info:
        bf = mat_info.get("total_board_feet") or mat_info.get("net_board_feet") or 0.0
        sh_cnt = mat_info.get("sheets") or mat_info.get("sheets_bed") or 0
        bf_str = f"{shop_frac(bf, den=4)} bf" if bf > 0 else "0 bf"
        sh_str = f", {sh_cnt} sheet{'s' if sh_cnt != 1 else ''}" if sh_cnt else ""
        e["sentence"] += f"; material: {bf_str}{sh_str}"
    # the Design Clock (cozy/shop_api.py): active design minutes counted in the window go on the quote, beside the shop time
    from .shop_api import design_minutes
    dm = design_minutes(doc)
    e["design_min"] = round(dm, 1)
    e["design_h"] = round(dm / 60.0, 2)
    e["total_with_design_h"] = round(e["total_h"] + dm / 60.0, 2)
    if dm:
        e["sentence"] += f"; plus {fmt_hm(dm)} of design time (Design Clock) = {fmt_hm(total_min + dm)} in all"
    # hardware: the design's loose tenons (Domino Joint, Add-ins A) - bought ones at Joe's price, made ones (Cozy Dominos) by their job
    from .addins import loose_tenons as LT
    design = r.get("flat_from", {}).get("design") or r.get("leaf_from", {}).get("design") or doc
    hw = LT.design_lines(design)
    e["hardware"] = hw
    if hw:
        known = [h["cost"] for h in hw if h.get("cost") is not None]
        e["hardware_cost"] = round(sum(known), 2) if known else None
        parts = [f"{h['qty']} x {h['item']} ({h['supply']}, " + (f"${h['cost']:.2f}" if h.get("cost") is not None else "price not set - Joe to confirm")
                 + ")" for h in hw]
        e["sentence"] += "; hardware: " + "; ".join(parts) + f" (for the whole design {design})"
    return e
