"""READ FIRST + cut list for a door CAM run (the M1 door): grouped by machine setup, bit, zero and setup for every program,
Masso minutes from CozyCheck, the checks it passed, and the blanks to make."""
import os

from ..model.design import frac
from ..quote import fmt_hm, fmt_shop_days
from ..units import IDC_CHECKLIST_LINE, frac_in

BITS = {1: "T1 SpeTool W02012 1/2 compression (SHOP-010)", 2: "T2 EANOSIC E218 1/4 upcut (SHOP-026)", 5: "T5 EANOSIC E104 1/4 compression (SHOP-044)",
        7: "T7 EANOSIC E231 1/4 ball (SHOP-027)", 8: "T8 SpeTool W01014 1/8 tapered ball (SHOP-016)", 9: "T9 SpeTool W01015 1/16 tapered ball (SHOP-014)"}


def r_w(m):
    return frac_in(m["panel"][0])


def _cc(summary):
    out = {}
    for j in summary["cozycheck"]["jobs"]:
        for p in j["programs"]:
            out[p["program"]] = p
    return out


def write(summary, cut_list, out_dir, compare=None, doc_title="Pine Welsh Dresser door"):
    cc = _cc(summary)
    m = summary["meta"]
    D = f"{summary['date']} {summary.get('piece', 'Dresser Door')} "
    S, DT = m["S"], m["DT"]
    BW, BL, T = m["blank"]
    t = m["tenon"]
    groups = [
        ("1. VERTICAL LEAF - tenons first (T1 1/2 compression)", "Zero: X0 = rail EDGE, Y0 = rail FACE (the tenon is centred both ways - either edge, either face), Z0 = the END face. "
         "G54 at least 2 in inside the travel.",
         [("Rail Tenons", 4, f"rail {frac(m['rail_len'])} x {frac(S)} x {frac(DT)} END-UP on the leaf, end at least 2 in above the leaf clamps. "
                             f"Run it on BOTH ends of BOTH rails (4 runs). Tenon {frac(t['tw'])} x {frac(t['tt'])} x {frac(t['tl'])} long, centred.")]),
        ("2. FLAT JOINERY on the Do-It-All bed (T2 1/4 upcut)", "Zero: X0 Y0 = the front-left FENCE corner; the part sits 2 in off both fences (2x3x4 block, 2 in face, "
         "then take the block away); Z0 = the part's UP face.",
         [("Stile Left", 1, f"stile {frac(m['stile_len'])} x {frac(S)} x {frac(DT)} ON EDGE, INNER edge up, BOTTOM end toward the left fence, BACK face toward you (front fence)"),
          ("Stile Right", 1, f"same stile size ON EDGE, INNER edge up, BOTTOM end toward the left fence, FRONT face toward you"),
          ("Rail Bottom", 1, f"rail {frac(m['rail_len'])} x {frac(S)} x {frac(DT)} ON EDGE (after its tenons), TOP edge up, LEFT end toward the left fence, FRONT face toward you"),
          ("Rail Top", 1, "same rail size ON EDGE (after its tenons), BOTTOM edge up, LEFT end toward the left fence, BACK face toward you")]),
        ("3. FLAT CARVING - the panel on its own blank", "Zero: X0 Y0 = the BLANK's front-left corner (blank against the front + left fences), Z0 = the blank top.",
         [("Panel Rough", 1, f"ONE pine glue-up {frac_in(BW)} x {frac_in(BL)} x {frac_in(T)}, GRAIN FRONT-TO-BACK (along Y), show face UP, "
                             "screws/clamps only in the outer 3/4 in margin"),
          ("Panel Finish", 1, "same setup - change the bit"), ("Panel Detail", 1, "same setup - change the bit"),
          ("Panel Fine Detail", 1, "same setup - change the bit"), ("Panel Cutout", 1, "same setup - change the bit (4 tabs hold the panel)")]),
    ]
    # The door's own size: a rail's length includes both tenons; the stiles run the full height.
    width, height = m["rail_len"] - 2 * t["tl"] + 2 * S, m["stile_len"]
    if compare:
        what = ["**What this is:** the FIRST door made end to end in Bois D'Arc Design, our own CAD/CAM app (FreeCAD model -> our CAM -> CozyCheck). "
                "It is the dresser's door 1: same size, same joinery, same carving (door try 1).", ""]
        checks = " and a check against the dresser's own door programs (below)"
        mixing = ["**Do not mix these with the dresser's files** (River \\ Fusion 360 Post \\ Pine Welsh Dresser): the names here say Stile / Rail / Panel "
                  "(one door); the dresser's say Stiles / Rails / Panels (4 doors).", ""]
    else:
        # A door made in the window (COZY > New Door, any size) has no dresser to compare with (10-22: the second door's READ FIRST
        # still called itself the dresser's door 1).
        what = [f"**What this is:** one frame-and-panel door, **{frac(width)} wide x {frac(height)} tall x {frac(DT)} thick**, made end to end in "
                "Bois D'Arc Design, our own CAD/CAM app (the design -> our CAM -> CozyCheck).", ""]
        checks = ""
        mixing = []
    ra = (summary.get("relief") or {}).get("audit") or {}
    if ra.get("pass") is False:
        rwhy = (ra.get("why") or "").strip()
        if not rwhy:
            raise RuntimeError("relief audit did not pass (no reason recorded) - will not write READ FIRST")
        verdict = f"**NOT cut free - do not cut:** the relief audit did not pass - {rwhy}."
    else:
        verdict = ("**Every program passed:** its own audit (0 gouge, 0 uncut), CozyCheck (Masso words, travel, rapids into wood, bit load, plunges, jig floor)"
                   f"{checks}.")
    L = [f"# Bois D'Arc Design door - READ FIRST ({doc_title}, one door, pine)", "", *what,
         "**First run of every program: AIR PASS, then pine.** Pine proves fit and geometry only.", "",
         verdict, "", *mixing,
         "**Inside corners keep the bit radius (r 1/8):** pare the 4 mortise corners square or round the tenon edges; round the panel corners r 1/8.", ""]
    total = 0.0
    for title, zero, items in groups:
        L += [f"## {title}", "", zero, "", "| Program | Bit | Runs | Masso min (each run) | Setup |", "|---|---|---|---|---|"]
        for nm, runs, setup in items:
            f = D + nm + ".nc"
            p = cc.get(f)
            if p is None or not p["pass_"]:
                raise RuntimeError(f"{f}: no CozyCheck PASS - will not list it")
            total += p["masso_est_min"] * runs
            L.append(f"| {f} | {BITS[p['tool']]} | {runs} | {p['masso_est_min']:.0f} | {setup} |")
        L.append("")
    L += [f"**Total machine time (Masso estimate, all runs): {total / 60:.1f} h** (cutting only; add loading, zeroing and bit changes).", ""]
    tm = summary.get("time")
    if tm:
        shop_extra = tm["shop_min"] - tm["machine_min"] - tm["air_min"]
        total_min = float(tm["shop_min"]) + float(tm["hand_min"])
        L += ["## Job time (Bois D'Arc Design estimate)", "",
              f"- Cutting {fmt_hm(tm['machine_min'])} + air passes {fmt_hm(tm['air_min'])} (first run of every program) + "
              f"bit changes and setups {fmt_hm(shop_extra)} + hand work {fmt_hm(tm['hand_min'])} (pare, glue-up, sand, fit) "
              f"= **{fmt_hm(total_min)} ({fmt_shop_days(total_min)})** - done by {tm['done_by']} if started tomorrow.",
              f"- Run order as listed (leaf, then flat, then the carving blank): {tm['best_bit_changes']} bit changes.",
              "- Setup and hand-work minutes are my starting guesses until you tell me real times; tell me how long any program or setup "
              "really took and the estimate learns it." if tm["defaults_used"] else "- Calibrated from your real times: " + ", ".join(tm["calibrated"]) + ".", ""]
    L += ["## Assembly (Joe) - no program", "",
          "- Dry-fit the frame: each tenon into its mortise (pare corners first). Glue the 4 M&T joints; the panel FLOATS - no glue on the panel.",
          "- The panel drops in from the BACK into the rabbets and is held by turn-buttons; the lip is in front.",
          "- Hinges and knob as the dresser (2 black surface hinges, turned knob)." if compare
          else "- Hinges and knob: your choice (the dresser's doors use 2 black surface hinges and a turned knob).", ""]
    if compare:
        L += ["## Checked against the dresser door programs", "",
              "| Bois D'Arc Design program | Dresser program | Same moves |", "|---|---|---|"]
        for k, v in compare.items():
            if isinstance(v, dict) and "identical_body" in v:
                L.append(f"| {D}{k}.nc | {v['against']} | {'YES - line for line' if v['identical_body'] else 'no - see compare.md'} |")
        w = compare.get("panel_wood_after_carving")
        if w:
            L += ["", f"Carved panel (CozyCheck simulated wood after all carving passes): largest difference **{w['max_diff_in']} in** over {w['cells']:,} points."]
        L.append("")
    with open(os.path.join(out_dir, "READ FIRST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    C = [IDC_CHECKLIST_LINE, "", f"# Bois D'Arc Design door - Cut List ({doc_title})", "", "Finished sizes in inches (fractions): **T x W x L, grain along L**. Solid pine.", "",
         "| Part | Qty | T | W | L | Uses | Notes |", "|---|---|---|---|---|---|---|"]
    notes = {"Door stile": "left one is the mirror of the right (own program each)", "Door rail": "tenons included in L; top one is the mirror of the bottom",
             "Door panel": f"finished {r_w(m)} wide; cut from the carving blank {frac_in(BW)} x {frac_in(BL)} x {frac_in(T)} (glue-up, grain front-to-back on the bed)"}
    for r in cut_list:
        C.append(f"| {r['part']} | {r['qty']} | {frac_in(r['T'])} | {frac_in(r['W'])} | {frac_in(r['L'])} | {', '.join(u.split('/')[-1] for u in r['uses'])} | {notes.get(r['part'], '')} |")
    C += ["", "## Blanks to make", "",
          f"- 2 stiles {frac_in(m['stile_len'])} x {frac_in(S)} x {frac_in(DT)} - EXACT length (the mortises and rabbet are placed from the BOTTOM end at the block).",
          f"- 2 rails {frac_in(m['rail_len'])} x {frac_in(S)} x {frac_in(DT)} - EXACT length (the tenon shoulders are cut from the ends on the leaf).",
          f"- 1 panel glue-up {frac_in(BW)} x {frac_in(BL)}, planed to {frac_in(T)}.", ""]
    with open(os.path.join(out_dir, "CUT LIST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(C) + "\n")
    return total
