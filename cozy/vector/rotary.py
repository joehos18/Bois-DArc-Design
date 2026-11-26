"""Rotary WRAP (M4): a vector / relief job drawn flat on the blank's development (X along the axis, Y around it: 0 .. pi x diameter) is
cut on the Revolution 4th axis.
  X = x,  A = y / radius (degrees),  Z = radius + z   (Z0 = the rotation centreline, chuck LEFT, X0 = the blank end at the chuck)
Shop rule (T1B legs, 10-17): every cutting pass runs ALONG X at a fixed A; A turns only between passes, in G93 inverse time (then G94),
so the programs have no mixed X+A feed moves. Relief passes are rows along X (angle 0), so they wrap exactly; anything else is refused.
Checked by CozyCheck M4's rotary simulation (cozy/cam/cozycheck_m4.run_rotary) against the wrapped design."""
import math

import numpy as np

from ..post.masso import MassoPost, comment
from ..units import frac
from . import bits as B

BIG_TURN_DEG = 90.0     # TASK_014: on a SQUARE blank an A turn this big (a 4-Sided Turn's quarter turn, a wrap-round) goes to the FULL
                        # safe height - SAFE_ABOVE over the corners' swing S x sqrt(2) / 2 - never a pass's lower "clear" height
SAFE_ABOVE = 0.75       # the safe height (every A turn's and every rapid's) stands this far above the blank's SWING radius


def square_dia(side):
    """TASK_007: a SQUARE blank `side` across its flats swings its diagonal, S x sqrt(2), on the rotary - posted as a round diameter
    rounded UP to the next 1/64 (a 2-1/2 square -> 3-35/64, a 4 square -> 5-43/64, a 6 square -> 8-1/2), so every wood model that reads
    the job's diameter holds the square's corners inside it"""
    return math.ceil(float(side) * math.sqrt(2.0) * 64 - 1e-6) / 64.0


def corner_radius(section):
    """the farthest a block's corner stands from the turning line (its swing radius): a square / rect section with its axis [u, v]
    measured from one corner (CozyCheck M4's RotaryWood reads it the same way); 0 for no section"""
    if not section or not ("square" in section or "rect" in section):
        return 0.0
    from ..units import parse as _size
    sw, sh = (_size(section["square"]),) * 2 if "square" in section else (_size(v) for v in section["rect"])
    au, av = (_size(v) for v in section["axis"])
    return max(math.hypot(u, v) for u in (au, sw - au) for v in (av, sh - av))


def swing_radius(ro):
    """TASK_007 (Joe turns SQUARE stock only): the radius the blank sweeps as A turns - the largest of the job's round radius, a
    square blank's half-diagonal R_diag = S x sqrt(2) / 2 and a block section's farthest corner. Every safe height is measured from it"""
    r = float(ro.get("dia") or 0.0) / 2.0
    if ro.get("square"):
        r = max(r, float(ro["square"]) * math.sqrt(2.0) / 2.0)
    return max(r, corner_radius(ro.get("section")))


def is_square(ro):
    """the blank has corners (a square from the Setup's "sq" diameter, or a square / rect block section): not a round blank"""
    return bool(ro and (ro.get("square") or ro.get("section")))


def check_swing(ro, what="the rotary job"):
    """refuse a block whose corners swing past the diameter the job was made for: every wood model a pass reads for the UNCUT blank
    (its come-down and retract heights, the turned rough's levels) stands at that radius, so a corner outside it would be hit"""
    sw, r = swing_radius(ro), float(ro["dia"]) / 2.0
    if sw > r + 1e-6:
        raise ValueError(f"{what}: the blank's corners swing {2 * sw:.3f} in ({frac(2 * sw)}) across - more than the {2 * r:.3f} in "
                         f"({frac(2 * r)}) rotary diameter every height was made for. Set the rotary blank diameter to at least "
                         f"{frac(math.ceil(2 * sw * 64 - 1e-6) / 64.0)} (a square: type its side as \"sq <side>\")")
    return sw


def blank_words(ro):
    """TASK_015: a round or SQUARE rotary blank in shop fractions for the sheets and the setup line (never a decimal - Joe's rule;
    the program header keeps its decimals): "4 in square (5-43/64 in swing) x 18 in" or "3 in dia x 6 in"."""
    L = float(ro["length"])
    if ro.get("square"):
        return f"{frac(float(ro['square']))} in square ({frac(float(ro['dia']))} in swing) x {frac(L)} in"
    return f"{frac(float(ro['dia']))} in dia x {frac(L)} in"


def blank(ro, material="pine"):
    """R1 (11-17, the Queen Anne leg: the headers said "rotary blank 6.250 dia" and the sheets a flat board with screws, while every
    check and every come-down height was made for a block): the blank a rotary job's checks were made for, in the operator's words -
    ONE place, read by the program header (write), the tree's setup line (workspace.plan) and the two sheets (readfirst.write).
    A block (ro["section"], read the way CozyCheck M4's RotaryWood reads it) is named by its section, its length, how far the turning
    line is from each face and the table angle at which that face is up: with the table at A the stock direction -A is straight up
    (design_radius, RotaryWood.cut), so the face that looks along n deg in the section's u / v frame is up at A = up_deg - n."""
    from ..units import parse as _size
    L = float(ro["length"])
    sec = ro.get("section")
    if not sec and ro.get("square"):                          # TASK_015: a SQUARE blank (TASK_007) is named square, in fractions
        S, w = float(ro["square"]), blank_words(ro)
        return dict(kind="square",
                    sheet=[f"- **Blank:** a SQUARE blank of {material} for the rotary: {w} long.",
                           "- **A0:** mark a line along one face and turn it UP for A0."],
                    cut=(frac(S), frac(S), frac(L), f"{material}, a SQUARE blank for the rotary: {w} long"))
    if not sec:
        d = float(ro["dia"])
        return dict(kind="round",
                    sheet=[f"- **Blank:** a ROUND blank of {material} for the rotary: {frac(d)} in diameter x {frac(L)} in long.",
                           "- **A0:** mark the seam line along the blank and turn it UP for A0."],
                    cut=(f"{frac(d)} dia", "round", frac(L),
                         f"{material}, a ROUND blank for the rotary: {frac(d)} in diameter x {frac(L)} in long"))
    sw, sh = (_size(sec["square"]),) * 2 if "square" in sec else (_size(v) for v in sec["rect"])
    au, av = (_size(v) for v in sec["axis"])
    up = float(sec.get("up_deg", 45.0))                       # (RotaryWood's own default)
    faces = sorted((round((up - n) % 360.0, 4), dist, wide) for n, dist, wide in
                   ((0.0, sw - au, sh), (90.0, sh - av, sw), (180.0, au, sh), (270.0, av, sw)))
    hd = lambda v: f"{v:.3f} in = {frac(v)}"                   # in a program comment (a comment cannot hold brackets)
    sd = lambda v: f"{v:.3f} in ({frac(v)})"                   # on a sheet
    top = next(((dist, wide) for a, dist, wide in faces if a == 0.0), None)
    a0 = lambda f: (f"the {frac(top[1])} wide face that is {f(top[0])} from the turning line UP" if top else
                    f"the table's zero - no face is level there: the {frac(faces[0][2])} wide face that is {f(faces[0][1])} from the "
                    f"turning line is up at A{faces[0][0]:g}")
    warn = ("A ROUND blank, or this block CENTRED on the turning line, or TURNED round to another face, was NOT checked: rapid moves "
            "can go INTO THE WOOD")
    return dict(
        kind="block",
        held="rotary: the BLOCK, chuck LEFT, tailstock right. HOW it is held is NOT in the data",   # R1 follow-up / R2d: <= 100 a line
        area=f"rotary BLOCK {sw:.3f} x {sh:.3f} x {L:.3f} in = {frac(sw)} x {frac(sh)} x {frac(L)} - NOT a round blank (Revolution, chuck LEFT)",
        datum=f"X0 = the blank end at the CHUCK, Z0 = the rotation CENTRELINE = the turning line, A0 = {a0(hd)}",
        header=[f"BLANK: a rectangular BLOCK, section {sw:.3f} x {sh:.3f} in = {frac(sw)} x {frac(sh)}, {hd(L)} long. Every check and every "
                "come-down height in this program was made for this block mounted this way",
                "TURNING LINE = the rotary centreline. It is NOT the middle of the block. Measured square from it to each face:"]
        + [f"  {hd(dist)} to the {frac(wide)} wide face that is UP at A{a:g}" for a, dist, wide in faces]
        + [f"NOT SAFE WITH ANY OTHER BLANK. {warn}. Do not run this program on it"],
        zero=f"X0 = the blank end at the CHUCK, Z0 = the rotation centreline = the turning line, A0 = {a0(sd)}",
        setup=(f"BLOCK {frac(sw)} x {frac(sh)} x {frac(L)} long on the rotary (chuck LEFT, tailstock right) - not a round one, and the "
               "turning line is not its middle: it is " + ", ".join(f"{sd(dist)} from the face up at A{a:g}" for a, dist, wide in faces)),
        sheet=[f"- **Blank:** a rectangular BLOCK of {material} for the rotary: section {sw:.3f} x {sh:.3f} in ({frac(sw)} x {frac(sh)}), "
               f"{sd(L)} long. NOT a round blank.",
               "- **Turning line:** the rotary's centreline. It is NOT the middle of the block. Measured square from it to each face:"]
        + [f"  - {sd(dist)} to the {frac(wide)} wide face that is UP at A{a:g}" for a, dist, wide in faces]
        + ["- **NOT SAFE WITH ANY OTHER BLANK:** every check and every come-down height in these programs was made for this block "
           f"mounted this way. {warn}. Do not run the programs on it."],
        cut=(frac(min(sw, sh)), frac(max(sw, sh)), frac(L),
             f"{material}, a rectangular BLOCK for the rotary: {min(sw, sh):.3f} x {max(sw, sh):.3f} x {L:.3f} in - NOT a round blank"))


def body(segs, radius, safe_r, spans=None, post=None, square=False):
    """spans (R6): when a list is given, (segment index, its first line, its last line) - indices into the lines returned - for each
    segment written (what it writes is the same either way). post (TASK_014): the machine's post - its own A step (Cash's Masso,
    Tango's Redline); None = the Masso words, as before. square (TASK_014): the blank has corners - every A turn of BIG_TURN_DEG or
    more is made at the full safe height (the corners' swing + SAFE_ABOVE), whatever lower height a pass's clear map would allow"""
    step_a = (post or MassoPost).rotary_step
    out = []
    a_cur = None
    x_cur = z_end = None
    for n_, sg in enumerate(segs):
        P = np.asarray(sg["pts"], float)
        if not len(P):
            continue
        first = len(out)
        if np.ptp(P[:, 1]) > 1e-6:
            raise ValueError("rotary wrap: a pass that is not along X (only relief rows at angle 0 wrap - A turns between passes only)")
        a = math.degrees(P[0, 1] / radius)
        # retract only above the wood that can still be there along the X the bit turns and moves over (a pass's "clear": radius per
        # X, every angle), else to the safe height; then rapid down to just above the first cut (10-22 L13b: every pass went out to
        # the safe height and fed in from the blank's outside - a deep cabriole rough spent most of its 11 h in air)
        h = safe_r
        if sg.get("clear") is not None and x_cur is not None:
            cl, cres = sg["clear"]
            i0 = max(0, int(math.floor((min(x_cur, P[0, 0]) - 0.3) / cres)))
            i1 = min(len(cl), int(math.ceil((max(x_cur, P[0, 0]) + 0.3) / cres)) + 1)
            if i1 > i0:
                h = min(safe_r, float(np.max(cl[i0:i1])))
            if h < z_end + 0.05:                                # never a "retract" down: the full safe height instead
                h = safe_r
        if square and a_cur is not None and abs(a - a_cur) >= BIG_TURN_DEG - 1e-6:
            h = safe_r                                          # a quarter turn or more of a square blank: over its corners' swing
        out.append(f"G0 Z{h:.4f}")
        if a_cur is None or abs(a - a_cur) > 1e-6:
            out += step_a(a, seconds=max(0.05, abs(a - (a_cur or 0.0)) / 360.0 * 2.0))
            a_cur = a
        out.append(f"G0 X{P[0, 0]:.4f}")
        ap = radius + min(0.15, float(sg["approach"])) if sg.get("approach") is not None else radius + 0.15
        out.append(f"G0 Z{min(ap, h):.4f}")
        out.append(f"G1 Z{radius + P[0, 2]:.4f} F{sg['plunge']:.0f}")
        f_cur = sg["plunge"]
        last = P[0]
        for q in P[1:]:
            w = []
            if abs(q[0] - last[0]) >= 5e-5:
                w.append(f"X{q[0]:.4f}")
            if abs(q[2] - last[2]) >= 5e-5:
                w.append(f"Z{radius + q[2]:.4f}")
            if not w:
                continue
            if sg["feed"] != f_cur:
                w.append(f"F{sg['feed']:.0f}")
                f_cur = sg["feed"]
            out.append("G1 " + " ".join(w))
            last = q
        x_cur, z_end = float(last[0]), radius + float(last[2])
        if spans is not None:
            spans.append((n_, first, len(out) - 1))
    out.append(f"G0 Z{safe_r:.4f}")
    return out


KEEP = ("NOT SAFE", "TURNING LINE", "turning line", "NOT in the data", "80 mm chuck", "UP at A")   # phrases never split across lines


def wrap_comment(line, width=100):
    """R2d (11-17, the outside check: a block job's T29 SETUP comment was 338 characters; whether the Masso reads that is not known):
    a comment line over `width` characters as several, each at most `width`, split between words (never inside KEEP); the lines after the
    first start "(  ". R2d-2 (11-18, Rowan's ruling): no exception - the round job's own SETUP line (116 characters) wraps like the
    rest, and the twist writer (spiral.py) uses this too."""
    if len(line) <= width or not (line.startswith("(") and line.endswith(")")):
        return [line]
    text = line[1:-1]
    for p in KEEP:
        text = text.replace(p, p.replace(" ", "\x00"))
    out, cur = [], ""
    for w in text.split(" "):
        room = width - 2 - (2 if out else 0)
        if cur and len(cur) + 1 + len(w) > room:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    out.append(cur)
    return [("(" if i == 0 else "(  ") + c.replace("\x00", " ") + ")" for i, c in enumerate(out)]


def area(radius, length, square=None):
    """the WORK AREA words for a blank that is not a block section: a round one, or a SQUARE posted at its corners' swing (TASK_007)"""
    if square:
        return (f"rotary SQUARE blank {frac(square)} x {frac(square)} x {length:.3f}, corners swing {2 * radius:.3f} dia "
                f"(Revolution, chuck LEFT)")
    return f"rotary blank {2 * radius:.3f} dia x {length:.3f} (Revolution, chuck LEFT)"


def write(path, segs, job, name, title, tool, radius, length, machine=None, setup_note=None, section=None, swing=None, square=None):
    """swing (TASK_007): the blank's swing radius (swing_radius) - the safe height is SAFE_ABOVE over the larger of it, the radius and a
    block section's corner, so no rapid or A turn at the safe height meets a square's corner. square: the side of a square blank"""
    from ..post.redline import post_for
    post = post_for(machine)                                   # TASK_006: Tango's profile -> the Redline post (720 deg A limit)
    safe_r = max(radius, float(swing or 0.0), corner_radius(section)) + SAFE_ABOVE
    bw = blank(dict(dia=2 * radius, length=length, section=section)) if section else None     # R1: a block is named as the block
    lines = post.header(job, name, title,
                        bw["area"] if bw else area(radius, length, square), int(tool), B.header_tool(tool),
                        bw["datum"] if bw else "X0 = the blank end at the CHUCK, Z0 = the rotation CENTRELINE, A0 = the seam line (y 0 of the drawing) UP",
                        bw["held"] if bw else "rotary: blank in the 80 mm chuck, tailstock on the right; zero X on the chuck-end face, Z on the centreline",
                        "1 run", safe=safe_r)
    k = next(i for i, ln in enumerate(lines) if not ln.startswith("("))
    more = (["  see that the block is held fast before the air pass; zero X on the chuck-end face, Z on the centreline"] if bw else [])
    more += [f"  {setup_note}"] if setup_note else []                # (the SETUP line's own words go on, one line each, "(  ...)")
    if more or bw:                                             # comment lines only, after the header's own and before the first code line
        s_ = next(i for i, ln in enumerate(lines) if ln.startswith("(SETUP:"))
        lines[s_ + 1:s_ + 1] = [comment(x) for x in more]
        k = next(i for i, ln in enumerate(lines) if not ln.startswith("("))
        if bw:
            lines[k:k] = [comment(x) for x in bw["header"]]
    k = next(i for i, ln in enumerate(lines) if not ln.startswith("("))
    lines[:k] = [w for ln in lines[:k] for w in wrap_comment(ln)]    # R2d: no header comment line over 100 characters
    lines += body(segs, radius, safe_r, post=post, square=bool(square or is_square(dict(section=section))))
    lines += post.trailer(safe=safe_r)
    bad = post.check(lines)
    if bad:
        raise RuntimeError(f"{name}: the post check refused it: {bad[:5]}")
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return dict(file=path, lines=len(lines))


def design_radius(Z, rx0, ry0, rres, radius, xs, angs):
    """the wrapped design: radius per (stock angle, X) from the flat target Z (0 = the blank surface)"""
    from scipy.ndimage import map_coordinates
    A_, X_ = np.meshgrid(angs, xs, indexing="ij")
    y = np.radians((-A_) % 360.0) * radius                    # cutting row y at A = y/R puts stock angle -y/R on top
    z = map_coordinates(Z, [(y - ry0) / rres, (X_ - rx0) / rres], order=1, mode="constant", cval=0.0)
    return radius + z
