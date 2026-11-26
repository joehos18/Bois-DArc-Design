"""READ FIRST + CUT LIST for a vector job (sign, plaque ...): one setup, one zero, the programs in run order with the bit, the Masso
minutes, the checks each passed and the Why line of every choice; the job time in Joe's 18-hour shop days; the blank to make."""
import glob
import json
import os
import shutil

from ..post import redline as _RL
from ..units import IDC_CHECKLIST_LINE, frac, frac_in
from . import bits as B


def machine_line(recipe):
    """TASK_013: the READ FIRST names the machine the programs were posted for, first thing - Cash (Gen 1, Masso G3, .nc) or Tango
    (Gen 2, Redline RTS-2, .ngc). A job that names no machine is Cash (workspace.job_machine)."""
    if _RL.machine_id((recipe or {}).get("machine")) == _RL.TANGO_ID:
        return ("**Machine: TANGO** (Gen 2 Onefinity Foreman, RealTime CNC RTS-2 + Redline HMI, fixed table) - every program is a "
                "`Tango - ... .ngc` file. Do NOT load these on Cash.")
    return ("**Machine: CASH** (Gen 1 Onefinity Foreman, Masso G3, lift table) - every program is a `.nc` file. "
            "Do NOT load these on Tango.")


def two_sided_line(pass_, stock_left_max, parting_left_max):
    """CALL 30 (Rowan, 11-17): on every TWO-SIDED page, print the wood-left numbers BESIDE the pass and say the
    pass does not judge them - the two-sided check's pass looks only at gouges, the moat and the parting line
    (cozy/vector/two_sided.py:789-790), never at wood left. Read-only text for the page."""
    verdict = "PASS" if pass_ else "FAIL"
    return (f"**Two-sided check: {verdict}** - wood left (the pass does NOT judge these): stock left max "
            f"{stock_left_max:g} in, at the parting line {parting_left_max:g} in.")


def two_sided_check_for(cozy, doc):
    """The doc's newest two-sided check numbers (mfg_two_sided_check writes cam/vector/two-sided-*/two_sided_check.json),
    or None when the job has no two-sided check. Newest run wins (the page shows the latest laid job)."""
    base = cozy.store.p(doc, "cam", "vector")
    for d in sorted(glob.glob(os.path.join(base, "two-sided-*")), reverse=True):
        f = os.path.join(d, "two_sided_check.json")
        if os.path.exists(f):
            with open(f, encoding="utf-8") as fh:
                return json.load(fh)
    return None


def two_sided_page_lines(cozy, doc):
    """The two-sided page's wood-left line for a laid job, taken from the job's OWN check; [] when there is no check
    (a plain job's page is byte-unchanged). The numbers (stock_left max, parting line max) do not judge the pass - the
    pass looks only at gouges, the moat and the parting line - so the line says so."""
    chk = two_sided_check_for(cozy, doc)
    if not chk:
        return []
    sl = (chk.get("stock_left") or {}).get("max")
    pl = (chk.get("parting_line") or {}).get("max_left")
    return [two_sided_line(chk.get("pass_"), sl, pl), ""]


def rotary_checks(progs, state):
    """RF (11-17, the independent check of R1 to R4: R1's fixed sentence said "NOT checked: bit load, plunge depth, table turns" while the
    check measured all three, and without R1 the flat sentence said plunges PASSED when they were only warned of): ONE sentence for what
    the rotary checks covered, built from what each program's check RECORDED it did (workspace._generate_rotary: audit["checks"]). A
    program checked by an older engine records nothing - and is then named under NOT checked."""
    ck = [(p, (state.get(p["id"]) or {}).get("audit", {}) or {}) for p in progs]
    ck = [(p, a.get("checks") or {}) for p, a in ck]
    name = lambda ps: ", ".join(p["label"] for p in ps)
    did, warned, nots = [], [], ["wood left uncut", "the collet nut and holder", "the chuck and tailstock", "machine travel"]
    lo = [(p, c) for p, c in ck if c.get("load_measured") and c.get("max_load_in2") is not None]
    if lo:
        most = {}
        for p, c in lo:
            t = c.get("tool")
            if t not in most or c["max_load_in2"] > most[t][0]:
                most[t] = (c["max_load_in2"], c.get("load_limit_in2"))
        did.append("the bit load of every cutting pass, measured (the most: " + ", ".join(
            f"T{t} {v:.4f} sq in of its {lim} limit" if lim is not None else f"T{t} {v:.4f} sq in (no limit on file: measured, not judged)"
            for t, (v, lim) in sorted(most.items(), key=lambda kv: str(kv[0]))) + ")")
    if len(lo) < len(ck):
        nots.insert(0, "bit load on " + name([p for p, c in ck if not (c.get("load_measured") and c.get("max_load_in2") is not None)]))
    pl = [(p, c) for p, c in ck if c.get("plunges_measured")]
    n_pl = sum(int(c.get("deep_plunges") or 0) for p, c in pl)
    if pl and n_pl:
        warned.append(f"{n_pl} plunge(s) deeper into wood than their bit's limit - WARNED, NOT refused: each one is in the table below "
                      f"with its line, its depth and how much of the bit meets wood (" +
                      ", ".join(f"{p['label']} {c['deep_plunges']}" for p, c in pl if c.get("deep_plunges")) + ")")
    elif pl:
        did.append("the depth of every plunge (none deeper into wood than its bit's limit)")
    if len(pl) < len(ck):
        nots.insert(0, "plunge depth on " + name([p for p, c in ck if not c.get("plunges_measured")]))
    tu = [(p, c) for p, c in ck if c.get("turns_tested")]
    if tu:
        n_t, n_low = sum(int(c.get("table_turns") or 0) for p, c in tu), sum(int(c.get("table_turns_tested_low") or 0) for p, c in tu)
        n_in = sum(int(c.get("table_turns_in_wood") or 0) for p, c in tu)
        did.append(f"every table turn ({n_t}; {n_low} made below the highest wood, each tested against the standing wood all the way round: "
                   f"{'none' if not n_in else n_in} through it)")
    if len(tu) < len(ck):
        nots.insert(0, "table turns made with the bit low on " + name([p for p, c in ck if not c.get("turns_tested")]))
    cores = {(c.get("core_r"), c.get("core_from")) for p, c in ck if c.get("core_r") is not None}      # R2d: the core, and where it came from
    core = ("core" if len(cores) != 1 else
            f"core ({frac(next(iter(cores))[0])} in from the turning line - {next(iter(cores))[1]})")
    s = ("**Every program passed:** its own audit (the program read back and cut in a simulated blank turning on the rotary, with the real "
         "bit shape: no gouge over 0.006 in below the design) and CozyCheck's rotary run (Masso words, rapid moves into wood, cuts below the "
         + core + "".join("; " + d for d in did) + ").")
    if warned:
        s += " **Warned of, not refused:** " + "; ".join(warned) + "."
    stepped = [(p, (state.get(p["id"]) or {}).get("stepped")) for p in progs]          # R6 11-18: a finish pass over its limit, in steps
    stepped = [(p, x) for p, x in stepped if x and x.get("words")]
    if stepped:
        s += " **Cut in steps:** " + " ".join(f"{p['label']}: {x['words']}." for p, x in stepped)
    return s + " **NOT checked on a rotary job:** " + ", ".join(nots) + "."


def write(cozy, doc, tree, state, out):
    from .. import quote as Q
    r = cozy.store.recipe(doc)
    st = r["stock"]
    s = tree["setups"][0]
    q = Q.quote(cozy, doc)
    bw = None
    if r.get("rotary"):                                        # R1 11-17: a rotary job is not a flat board on the bed (rotary.blank)
        from . import rotary as RW
        bw = RW.blank(r["rotary"], r.get("material", "pine"))
    tango = _RL.machine_id(r.get("machine")) == _RL.TANGO_ID
    L = [f"# {r['name']} - READ FIRST ({'Tango' if tango else 'Cash'}, Bois D'Arc Design vector job, {tree['date']})", "",
         machine_line(r), "",
         "**First run of every program: AIR PASS, then the wood.** Pine proves fit and geometry only.", ""]
    if bw:
        L += [rotary_checks([q for ss in tree["setups"] for q in ss["programs"]], state), "",
              "## Setup on the rotary (one zero for every program)", ""] + bw["sheet"] + \
             [f"- **Zero:** {s['zero']}.",
              ("- **Held:** on the rotary, between the chuck (LEFT) and the tailstock (right)." if bw["kind"] != "block" else
               "- **Held:** on the rotary, between the chuck (LEFT) and the tailstock (right) - HOW the block is held there is NOT in the "
               "data (it is not a round blank for the chuck's jaws): see that it is held fast before the air pass."), ""]
    else:
        L += ["**Every program passed:** its own audit (the program read back and cut in a simulated blank with the real bit shape: "
         "no gouge over 0.003 in (V-carving is measured on a 0.003 in grid), uncut area inside the limit)" +
         (", the Redline gate (Tango - name, .ngc, G54 before any move, no canned cycles or G43 / H)" if tango else "") +
         " and CozyCheck (Masso words, travel, rapids into wood, bit load, plunges, floor, keep-outs).", "",
         "## Setup (one zero for every program)", "",
         f"- **Blank:** {frac(st['w'])} x {frac(st['h'])} x {frac(st['t'])} {r.get('material', 'pine')}, show face UP.",
         f"- **Place it:** front-left corner {frac(st['x'])} in off the LEFT fence and {frac(st['y'])} in off the FRONT fence (the machined 2x3x4 block, "
         "2 in face, against each fence; take the block away).",
         f"- **Zero:** {s['zero']}.",
         f"- **Hold-down:** {r.get('holddown', {}).get('kind', 'screws')}" +
         (f" at {len(r['holddown']['points'])} points: " + ", ".join(f"({frac(x)}, {frac(y)})" for x, y in r["holddown"]["points"]) +
          " in from the blank's front-left corner - CozyCheck keeps every cut away from them" if r.get("holddown", {}).get("points") else "") + ".", ""]
    L += two_sided_page_lines(cozy, doc)
    if r.get("notes"):                                         # job notes (a two-sided part: blank to exact size, sprues ...)
        L += ["## Notes", ""] + [f"- {n}" for n in r["notes"]] + [""]
    L += ["## Programs, in this order", "", f"| # | Program | Bit | {'Est.' if tango else 'Masso'} min | Checks |", "|---|---|---|---|---|"]
    allp = [q for ss in tree["setups"] for q in ss["programs"]]
    k = 0
    for si, ss in enumerate(tree["setups"]):
        if si:
            L.append(f"| | **then: {ss['label']}** - {ss['setup']} | | | |")
        for p in ss["programs"]:
            k += 1
            rec = state[p["id"]]
            a = rec.get("audit") or {}
            tabs = (a.get("tabs") or {}).get("message")           # T1 11-17-2026: the wood the tabs really leave
            L.append(f"| {k} | {p['file']} | T{p['tool']} {B.bit(p['tool'])['label']} | {rec.get('masso_min', 0):.0f} | own audit PASS "
                     + (f"(gouge {a.get('gouge_in', 0)} in; wood left uncut is not measured on a rotary job), CozyCheck PASS"
                        + "".join(f"; **WARNING:** {w.replace('|', '/')}" for w in (a.get("warnings") or []))     # R2b 11-17: said where it is read
                        + " |" if bw else
                        f"(gouge {a.get('gouge_in', 0)} in, uncut {a.get('uncut_pct', 0)} %), CozyCheck PASS" + (f". {tabs}" if tabs else "") + " |"))
    L += ["", "## Why each choice", ""]
    for p in allp:
        L.append(f"**{p['file']}**")
        for k2, v in p["why"].items():
            L.append(f"- {k2}: {v}")
        L.append("")
    L += ["## Bits to have at the machine", ""]
    for n in sorted({p["tool"] for p in allp}):
        b = B.bit(n)
        L.append(f"- T{n} {b['label']} - {b['source']}")
    L += ["", "## Job time (Bois D'Arc Design estimate)", "", f"- {q['sentence']}.",
          "- Setup and hand-work minutes are my starting guesses until you tell me real times." if q["defaults_used"] else "", ""]
    with open(os.path.join(out, "READ FIRST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    C = [IDC_CHECKLIST_LINE, "", f"# {r['name']} - Cut List", "", "| Part | Qty | T | W | L | Notes |", "|---|---|---|---|---|---|"]
    if bw:
        C += [f"| Blank | 1 | {bw['cut'][0]} | {bw['cut'][1]} | {bw['cut'][2]} | {bw['cut'][3]}" +
              (f"; {r['blank_note']}" if r.get("blank_note") else "") + " |", "",
              "## The blank these programs were checked for", ""] + bw["sheet"] + [""]
    else:
        C += [f"| Blank | 1 | {frac_in(st['t'])} | {frac_in(st['h'])} | {frac_in(st['w'])} | {r.get('material', 'pine')}, flat and planed; "
         + (r.get("blank_note") or "the sign is cut out of it with tabs - cut the tabs and sand") + " |", ""]
    with open(os.path.join(out, "CUT LIST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(C) + "\n")
    extra = [os.path.join(out, "READ FIRST.md"), os.path.join(out, "CUT LIST.md")]
    last = state[s["programs"][-1]["id"]].get("picture")
    if last and os.path.exists(last):
        dst = os.path.join(out, f"{r['name']} - simulated wood.png")
        shutil.copy2(last, dst)
        extra.append(dst)
    return extra
