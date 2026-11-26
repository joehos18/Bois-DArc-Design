"""R6 (11-18, Rowan for Joe): THE ROTARY FINISH MUST NOT CUT A FULL-WIDTH SLOT OVER ITS BIT'S LIMIT.

Found on the Queen Anne leg: its Detail Finish (T7, the 1/4 in ball, after the 1/2 in ball of the Deep Finish) follows the design down
into the narrow mortise the 1/2 ball could not reach and cuts it in ONE pass - full width, about 3/4 in deep, 1-1/16 in long, 0.1785 sq in
of wood where T7's limit is 0.0625 (line 85088; measured with the card writer's own replay, tools/leg_slot.py). The rotary check (R2 /
R2b) refuses that program, so the job could never go green.

What this does - only to a rotary 3D FINISH program (the Deep Finish and the Detail Finish: rotary3d.finish), never to a rough:
  1. the program is written and checked as before (workspace._generate_rotary). If its own audit finds no pass over the bit's limit, it
     is kept as it is: byte for byte what the engine wrote before R6.
  2. if a pass IS over, every pass is measured the way the rotary check measures it - cozycheck_m4's RotarySection (the exact wood) and
     RotaryLoad's pass and window rules, from the same wood the own audit starts from - and for each pass over the limit:
       the PASS ITSELF stays as it was (the same lines, the same bytes), and before it go copies of it raised straight out along the bit's
       axis, D (N-1)/N ... D/N over it, where D is how high the wood stood over the tip anywhere along that pass and N the fewest steps
       of at most STEP_OF_LIMIT x limit / bit diameter: a step takes a layer at most that thick, so at most that x the bit's width of
       wood in any section - within the limit however full the slot is. A raised copy takes only wood the pass itself would take (its
       cutting shape is the pass's, lifted along its own axis), so the wood after the copies and the pass is the wood after the pass
       alone: every pass after it meets the same wood as before, and is the same.
     Then the program is written again and checked again from the start - the check decides, as always. The first try's program is
     renamed "... .refused" so nothing over the limit is left as an .nc file.
  3. the stepping is said in plain words: in the program's SETUP note, in the record ("stepped") and the tree's status, and in the
     READ FIRST's rotary sentence.
Why steps and not "leave the slot for a flat bit": the job has no flat after the finish to cut it, so the mortise would stay full of wood
on a part the program calls finished; stepping keeps the design surface the engine already made (the last step IS the original pass)
and every step stays within the bit's limit, measured.
A finish program goes STALE once through VERSION (workspace._inputs_hash / _stale_why) - with words that say the finish changed."""
import math
import os

import numpy as np

from . import bits as B

VERSION = "rotary-finish-r6"
FINISH_PARTS = ("deep", "main")          # rotary3d.finish: the Deep Finish (the 1/2 ball) and the Detail Finish / Finish
STEP_OF_LIMIT = 0.9                      # a step's layer at most this part of (limit / bit diameter): margin over the measure's allowance


def applies(setup, p):
    """a rotary 3D finish program (the only programs R6 may change)"""
    return bool((setup or {}).get("rotary")) and p.get("kind") == "rotary3d" and p.get("part") in FINISH_PARTS


def wood_before(s, p, st):
    """the wood the own audit starts this program from - as workspace._generate_rotary finds it: the earlier passing programs' files,
    or the wood the program before left (its own audit's rotary_wood.npz)"""
    earlier = []
    for q in s["programs"]:
        if q["id"] == p["id"]:
            break
        rec = st.get(q["id"]) or {}
        if rec.get("pass") and rec.get("file") and os.path.exists(rec["file"]):
            earlier.append(rec["file"])
    init = None
    if earlier:
        npz = os.path.join(os.path.dirname(os.path.dirname(earlier[-1])), "own_rotary", "rotary_wood.npz")
        if os.path.exists(npz):
            init, earlier = npz, []
    return earlier, init


def _passes_class():
    from ..cam import cozycheck_m4 as CC4

    class Passes(CC4.RotaryLoad):
        """RotaryLoad, recording EVERY pass: its first and last line, its load (the window average, as the check reads it), how high the
        wood stood over the tip anywhere along it, and whether it is over the limit. close_pass is RotaryLoad.close_pass's measure, the
        same calls; it keeps the record instead of the check's tallies (this class judges nothing)."""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.record = []

        def close_pass(self):
            pts, segs = self.pts, self.segs
            self.pts, self.segs, self.dir = [], [], 0.0
            if pts:
                X, A, Z = (np.array([q[i] for q in pts]) for i in (0, 1, 2))
                sect, top = self.sec.sections(list(zip(X, A, Z)), self.prof, self.rmax)
                o = np.argsort(X, kind="stable")
                cs = np.r_[0.0, np.cumsum(sect[o])]
                i0, i1 = np.searchsorted(X[o], X[o] - self.rmax, "left"), np.searchsorted(X[o], X[o] + self.rmax, "right")
                load = np.empty(len(X))
                load[o] = (cs[i1] - cs[i0]) / np.maximum(i1 - i0, 1)
                k = int(np.argmax(load))
                lines = [q[3] for q in pts]
                self.record.append(dict(first=min(lines), last=max(lines), load=float(load[k]), top=float(top.max()),
                                        at=dict(line=pts[k][3], x=round(float(pts[k][0]), 3), a=round(float(pts[k][1]), 3)),
                                        over=bool(self.lim is not None and load[k] > self.lim + CC4.LOAD_TOL_IN2)))
            self._apply(segs)

    return Passes


def measure(rot, earlier, init, path):
    """every pass of the program at `path`, measured as cozycheck_m4.run_rotary measures it (rot = its rotary dict: dia, x0, x1, res_x,
    res_a, section): ([pass records], the bit's limit)"""
    from ..cam import cozycheck_m4 as CC4
    wood = CC4.RotaryWood(rot.get("dia", 0.0), rot["x0"], rot["x1"], rot.get("res_x", 0.01), rot.get("res_a", 1.0), section=rot.get("section"))
    if init:
        wood.R = np.load(init)["R"].astype(np.float64)
    sec, LD = None, None
    files = list(earlier) + [path]
    for n, fp in enumerate(files):
        P = CC4.parse(fp)
        if P["tool"] is None:
            continue
        prof, rmax = CC4.tool_shape(P["tool"])
        if sec is None:
            sec = CC4.RotarySection(wood, dict(rot, initial=init), init)
        LD = (_passes_class() if n == len(files) - 1 else CC4.RotaryLoad)(sec, wood, P["tool"], prof, rmax)
        prev = None
        for (k, x, y, z, f, ln), (a, inv) in zip(P["moves"], P["amoves"]):
            if None in (x, z):
                prev = (x, z, a)
                continue
            if prev is not None and None not in prev:
                px, pz, pa = prev
                if k == 1:
                    LD.feed(px, pa, pz, x, a, z, ln)
                else:
                    LD.close()
            prev = (x, z, a)
        LD.close()
    return (getattr(LD, "record", []), getattr(LD, "lim", None))


def _bit_dia_in(tool):
    """the bit's cutting width in INCHES. The tool records carry inches (bits.py); a millimetre figure used inch-for-inch
    (or the reverse) is the F15 unit slip - refuse it BY NAME rather than cut with it."""
    dia = float(B.bit(tool)["dia"])
    top = max(float(b["dia"]) for b in B.BITS.values())
    if not (0.0 < dia <= top + 1e-9):
        raise RuntimeError(f"R6: T{tool}'s bit width {dia:g} is not a width in inches - the widest bit the engine posts is "
                           f"{top:g} in; a millimetre figure must be converted to inches, with its unit named, before CAM")
    return dia


def step(segs, lines, radius, safe_r, record, lim, tool, post=None, square=False):
    """segs as written into `lines` (the program file's lines) -> (the new segs, [one dict per pass stepped]). A segment is stepped only
    when a pass in it is over the limit; every other segment is the same object, unchanged."""
    from . import rotary as RW
    if lim is None or not any(r["over"] for r in record):
        return segs, []
    spans = []
    body = RW.body(segs, radius, safe_r, spans, post=post, square=square)      # (TASK_014: the writer's post and square rule)
    off = next((i for i in range(len(lines) - len(body) + 1) if lines[i] == body[0] and lines[i:i + len(body)] == body), None)
    if off is None:
        raise RuntimeError("R6: the program's lines are not the segments' - nothing stepped")
    seg_of = {}
    for n_, a_, b_ in spans:
        for j in range(a_, b_ + 1):
            seg_of[off + j + 1] = n_                            # program line (1-based) -> segment
    top, over = {}, {}
    for r in record:
        n_ = seg_of.get(r["first"])
        if n_ is None:
            continue
        top[n_] = max(top.get(n_, 0.0), r["top"])
        if r["over"]:
            over.setdefault(n_, []).append(r)
    dia = _bit_dia_in(tool)
    smax = STEP_OF_LIMIT * float(lim) / dia
    out, said = [], []
    for n_, sg in enumerate(segs):
        if n_ in over:
            D = top[n_]
            N = max(2, int(math.ceil(D / smax - 1e-9)))
            P = np.asarray(sg["pts"], float)
            for k in range(1, N):
                lift = D * (N - k) / N
                Q = P.copy()
                Q[:, 2] += lift
                c = dict(sg, pts=Q)
                if sg.get("approach") is not None:
                    c["approach"] = max(float(sg["approach"]), float(Q[0, 2]) + 0.05)
                out.append(c)
            worst = max(over[n_], key=lambda r: r["load"])
            span = next(sp for sp in spans if sp[0] == n_)
            said.append(dict(line=off + span[1] + 1, a=round(math.degrees(P[0, 1] / radius), 4), x0=round(float(P[:, 0].min()), 3),
                             x1=round(float(P[:, 0].max()), 3), load_in2=round(worst["load"], 4), wood_over_tip_in=round(D, 4), steps=N,
                             step_in=round(D / N, 4)))
        out.append(sg)
    return out, said


def words(said, tool, lim):
    from ..units import frac
    w = max(said, key=lambda d: d["load_in2"])                 # (no brackets: they cannot stand inside a program comment)
    n = len(said)
    return (f"STEPPED - R6: {n} pass{'es' if n != 1 else ''} took more wood than T{tool}'s limit of {lim} sq in - the most {w['load_in2']} sq in, "
            f"a slot {w['wood_over_tip_in']:.3f} in = {frac(w['wood_over_tip_in'])} deep at X {w['x0']:.3f} to {w['x1']:.3f}, A {w['a']:g}. "
            f"{'Each is' if n != 1 else 'It is'} now cut in steps of at most {max(d['step_in'] for d in said):.3f} in: raised copies first, then "
            f"the pass itself as it was. Every other pass is as it was")


def step_overloaded(cozy, doc, s, p, st, log, rec, run, f, segs, spec, generate_rotary):
    """workspace.generate, a rotary 3D finish: rec = the program as written and checked. Over the limit -> stepped, written and checked
    again (see the module's words). Returns the record to keep."""
    from ..cam import cozycheck_m4 as CC4
    rec["rotary_finish"] = VERSION
    ck = (rec.get("audit") or {}).get("checks") or {}
    lim, most = ck.get("load_limit_in2"), ck.get("max_load_in2")
    if lim is None or most is None or most <= lim + CC4.LOAD_TOL_IN2:
        return rec
    ro = s["rotary"]
    earlier, init = wood_before(s, p, st)
    rot = dict(dia=ro["dia"], x0=0.0, x1=ro["length"], res_x=0.02, res_a=1.0, section=ro.get("section"))
    record, lim_m = measure(rot, earlier, init, f)
    with open(f, encoding="ascii") as fh:
        lines = fh.read().splitlines()
    radius = ro["dia"] / 2.0
    from . import rotary as RW
    # TASK_007: the same safe height the writer used - SAFE_ABOVE over the blank's swing (a square's corners), not its round radius
    from ..post.redline import post_for
    from .workspace import machine_of
    new, said = step(segs, lines, radius, RW.swing_radius(ro) + RW.SAFE_ABOVE, record, lim_m, p["tool"],
                     post=post_for(machine_of(cozy, doc)), square=RW.is_square(ro))    # TASK_014: the writer's post and square rule
    if not said:
        log(f"{p['id']} (rotary): over T{p['tool']}'s limit, but no pass of it measured over - not stepped")
        return rec
    say = words(said, p["tool"], lim_m)
    log(f"{p['id']} (rotary): {say}")
    run2 = run + "-stepped"
    os.makedirs(os.path.join(run2, "NC"))
    f2 = os.path.join(run2, "NC", os.path.basename(f))
    note = spec.get("setup_note")
    rec2 = generate_rotary(cozy, doc, s, p, st, log, run2, f2, new, dict(spec, setup_note=(f"{note}. " if note else "") + say))
    try:
        import shutil as _sh
        _sh.move(f, f + ".refused")                            # the first try is over the limit: not left as a program
    except OSError:
        pass
    rec2["rotary_finish"] = VERSION
    rec2["stepped"] = dict(words=say, passes=said, first_try=dict(folder=run, max_load_in2=most, load_limit_in2=lim, file=f + ".refused"))
    return rec2
