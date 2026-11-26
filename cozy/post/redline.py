"""Post "Redline RTS-2 (Our Cozy Shop)" for TANGO - the OneFinity Elite Foreman Gen 2 on the RealTime CNC RTS-2 + Redline HMI (TASK_006).

Same program shape as Cash's Masso post (masso.py), with Tango's own controller rules (skill tango-redline-cnc, Joe 11-17-2026):

  (JOB - name) (title) (MACHINE: Tango ...) (WORK AREA) (DATUM) (SETUP) (RUN) (TOOL T#: ...) (FIRST RUN ON TANGO ...)
  G90 G94 G17 / G20 / G53 G0 Z0. / T# M6 / S#### M3 / G4 P2. / G54 / G0 Z<safe>
  ... body ...
  G0 Z<safe> / M5 / G53 G0 Z0. / M30

  * G54 ALWAYS, before the first move (VCarve's Realtime post writes none and the program then runs on whatever offset the HMI was
    left on). Only G54-G59 and G59.1-G59.3 - Tango has no G54.1.
  * NO G81-G89 / G73 / G76 canned cycles (drills go out as G0 / G1 pecks - body() already writes them so) and NO G43 / H words
    (the Eazy-Z measures the bit at M6).
  * G4 P is SECONDS on the Redline: a Masso "G4 P2000" (2 s there) would sit 33 minutes here - refused.
  * The A axis has a 720 deg soft limit unless it is raised in the Redline config: a program that turns A past +/-720 is refused,
    with the reason, rather than stopping on a limit half way through a cut.
  * The end parks Z at the machine top (G53 G0 Z0), never X / Y: the gantry stays where it finished.
  * Files are "Tango - MM-DD-YYYY What it is.ngc" (masso.program_name(..., machine="Tango")).

The G93 inverse-time A step is the same words the Masso runs; it is in Fusion's RTSX_V2 rotary post vocabulary but not yet proven on
Tango in wood - FIRST RUN ON TANGO is an air pass. The post writes FILES only: it has no way to reach the controller."""
import re

from .masso import comment

SAFE = 0.75
A_LIMIT = 720.0
DWELL_S = 2.0
TANGO_ID = "onefinity_elite_foreman_gen2_redline"

OFFSETS = ("G54", "G55", "G56", "G57", "G58", "G59", "G59.1", "G59.2", "G59.3")
FORBIDDEN = {
    "G43": "tool length offset - Tango has none, the Eazy-Z measures at M6",
    "G43.1": "tool length offset - Tango has none",
    "G49": "tool length offset cancel - Tango has none",
    "G54.1": "Tango has 9 work offsets only (G54-G59, G59.1-G59.3)",
    "G73": "canned cycle - expand to G0 / G1",
    "G76": "canned cycle - expand to G0 / G1",
    "G81": "canned drill cycle - expand to G0 / G1",
    "G82": "canned drill cycle - expand to G0 / G1",
    "G83": "canned peck drill cycle - expand to G0 / G1",
    "G84": "canned cycle", "G85": "canned cycle", "G86": "canned cycle", "G87": "canned cycle", "G88": "canned cycle",
    "G89": "canned cycle",
}
SUPPORTED_G = ("G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G53") + OFFSETS + ("G90", "G91", "G93", "G94")
SUPPORTED_M = ("M0", "M1", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M30")


ANY_G53 = re.compile(r"G0*53(?![\d.])")                      # G53 however it is spelt (G053, G53Z..)
RETRACT = re.compile(r"G0*53\s*G0*0\s*Z0*\.?0*")             # the ONE G53 line our Tango post writes: Z to the machine top


def g53_kind(code):
    """TASK_011, for every checker: None = no G53 on the line; "retract" = exactly the Z-to-machine-top line Tango's post writes
    (G53 G0 Z0.); "other" = any other G53 - refused everywhere (no checker can place a machine-coordinate move on the blank)"""
    if not ANY_G53.search(code):
        return None
    return "retract" if RETRACT.fullmatch(code.strip()) else "other"


def _num(word):
    return round(float(word[1:]), 4)


class TangoPost:
    name = "Redline RTS-2 (Our Cozy Shop)"
    short = "Tango"
    ext = ".ngc"
    MACHINE_LINE = "MACHINE: Tango - OneFinity Gen 2, Redline RTS-2 - .ngc program, NOT for Cash"

    def __init__(self, machine=None):
        self.machine = machine or {}
        w = self.machine.get("words", {})
        self.g_ok = {_num(g) for g in (w.get("supported_g") or SUPPORTED_G)}
        self.m_ok = {_num(m) for m in (w.get("supported_m") or SUPPORTED_M)}
        self.forbidden = dict(FORBIDDEN)
        self.forbidden.update(w.get("forbidden") or {})
        self.g_ok -= {_num(g) for g in self.forbidden}               # a word on both lists is forbidden
        self.a_limit = float((self.machine.get("rotary") or {}).get("a_soft_limit_deg", A_LIMIT))

    def header(self, job, name, title, area, tool_no, tool, datum, setup, runs, safe=SAFE, offset="G54"):
        """tool = (shop id, model, desc, dia, flute, rpm). offset: the work offset this program sets (G54 unless told)."""
        if offset not in OFFSETS:
            raise ValueError(f"work offset {offset!r}: Tango has {', '.join(OFFSETS)} only")
        sid, model, desc, dia, flute, rpm = tool
        C = comment
        return [C(f"{job} - {name}"), C(title), C(self.MACHINE_LINE), C(f"WORK AREA: {area}"), C(f"DATUM: {datum}"),
                C(f"SETUP: {setup}"), C(f"RUN: {runs}"), C(f"TOOL T{tool_no}: {model} {desc} - {sid}"),
                C(f"WORK OFFSET: {offset} - set by this program. END: Z up to machine top, gantry stays put"),
                C("FIRST RUN ON TANGO - AIR PASS FIRST, THEN PINE. PINE PROVES FIT AND GEOMETRY ONLY"),
                "G90 G94 G17", "G20", "G53 G0 Z0.", f"T{tool_no} M6", f"S{rpm} M3", f"G4 P{DWELL_S:.0f}.", offset, f"G0 Z{safe:.4f}"]

    def trailer(self, safe=SAFE):
        return [f"G0 Z{safe:.4f}", "M5", "G53 G0 Z0.", "M30"]

    @staticmethod
    def rotary_step(a_deg, seconds=0.05):
        """an A-only move in inverse time (G93: F = 60 / seconds per minute), then back to G94 - the same words as Cash's"""
        return [f"G93 G1 A{a_deg:.4f} F{60.0 / seconds:.1f}", "G94"]

    def check(self, lines):
        """[] when every line is something Tango runs safely; else the problems."""
        bad = []
        wcs_set = False
        for n, s in enumerate(lines, 1):
            if s.count("(") != s.count(")") or re.search(r"\([^)]*\(", s):
                bad.append(f"line {n}: nested / unbalanced comment")
                continue
            if any(ord(ch) > 126 for ch in s):
                bad.append(f"line {n}: non-ASCII character")
            code = re.sub(r"\([^)]*\)", "", s).strip().upper()
            if ";" in code:
                bad.append(f"line {n}: ';' comment")
            gs = re.findall(r"G(\d+(?:\.\d+)?)", code)
            for g in gs:
                key = f"G{float(g):g}"
                if key in self.forbidden:
                    bad.append(f"line {n}: G{g} forbidden on Tango ({self.forbidden[key]})")
                elif round(float(g), 4) not in self.g_ok:
                    bad.append(f"line {n}: G{g} not supported on Tango")
            for m in re.findall(r"M(\d+(?:\.\d+)?)", code):
                if round(float(m), 4) not in self.m_ok:
                    bad.append(f"line {n}: M{m} not supported on Tango")
            if re.search(r"\bH\d", code):
                bad.append(f"line {n}: H word (tool length offset) - Tango has none")
            if g53_kind(code) == "other":
                bad.append(f"line {n}: G53 other than the machine-top retract 'G53 G0 Z0.' - a machine-coordinate move")
            if any(f"G{float(g):g}" in OFFSETS for g in gs):
                wcs_set = True
            moving = re.search(r"[XYZA]-?\d", code) and not re.search(r"\bG53\b", code) and not re.search(r"\bG4\b|\bG0?4\s", code)
            if moving and not wcs_set:
                bad.append(f"line {n}: a move before any work offset (G54) - it would run on whatever offset the HMI was left on")
                wcs_set = True                                   # one report, not one per line
            dw = re.search(r"\bG0?4\s+P([\d.]+)", code)
            if dw and float(dw.group(1)) >= 60:
                bad.append(f"line {n}: G4 P{dw.group(1)} is SECONDS on the Redline ({float(dw.group(1)) / 60:.0f} min) - a Masso millisecond dwell?")
            for a in re.findall(r"\bA(-?\d+(?:\.\d+)?)", code):
                if abs(float(a)) > self.a_limit + 1e-6:
                    bad.append(f"line {n}: A{a} is past Tango's {self.a_limit:g} deg A soft limit - run it on Cash, or raise the "
                               f"Redline A limit and say so")
                    break
        if not any(re.sub(r"\([^)]*\)", "", s).strip().upper() in OFFSETS for s in lines):
            bad.append("no work offset line (G54) - Tango must never inherit the HMI's offset")
        if not lines or lines[-1].strip() != "M30":
            bad.append("does not end with M30")
        return bad


def is_tango(machine):
    """a machine profile (dict), its id, or a name -> True for Tango"""
    if machine is None:
        return False
    if isinstance(machine, str):
        return machine.strip().lower() in ("tango", TANGO_ID)
    return (str(machine.get("short", "")).lower() == "tango" or machine.get("id") == TANGO_ID
            or machine.get("post") == "redline_rts2_ocs")


CASH_ID = "onefinity_elite_foreman_masso_g3"


def machine_id(machine=None):
    """TASK_011: what a job's `machine=` names -> the machine id. None / "" / "Cash" / Cash's id -> Cash (the default every job had
    before); "Tango" / Tango's id -> Tango. Anything else is refused, said - a job is never posted for a machine nobody named."""
    if machine is None or (isinstance(machine, str) and not machine.strip()):
        return CASH_ID
    if isinstance(machine, dict):
        return TANGO_ID if is_tango(machine) else CASH_ID
    k = str(machine).strip()
    if k.lower() in ("cash", CASH_ID):
        return CASH_ID
    if k.lower() in ("tango", TANGO_ID):
        return TANGO_ID
    raise ValueError(f'machine "{machine}": "Cash" (Gen 1, Masso, .nc), "Tango" (Gen 2, Redline, .ngc), {CASH_ID} or {TANGO_ID}')


def machine_short(machine=None):
    """"Cash" / "Tango" for a machine name, id or profile"""
    return "Tango" if machine_id(machine) == TANGO_ID else "Cash"


def checker_view(path, out_dir):
    """TASK_011: a copy of a Tango program that the Masso-word CozyCheck (cozycheck.py, imported read-only, never edited) reads as the
    SAME cut: the Redline's Z-only machine retract "G53 G0 Z0." (machine top, above every work Z) becomes a comment - kept, it reads as
    a G0 down to the blank top - and "G4 P<seconds>" becomes the Masso's milliseconds. Every other line is the program's, byte for byte;
    same file name (CozyCheck reports by name). Tango's own controller rules are judged by check_file, not here. A G53 move with X or
    Y is refused: no checker can place a machine-coordinate XY move on the blank."""
    import os
    os.makedirs(out_dir, exist_ok=True)
    out = []
    with open(path, encoding="ascii") as f:
        for n, raw in enumerate(f.read().splitlines(), 1):
            code = re.sub(r"\([^)]*\)", "", raw).strip().upper()
            k = g53_kind(code)
            if k == "other":
                raise ValueError(f"{os.path.basename(path)} line {n}: {code} - a G53 machine-coordinate move that is not the "
                                 f"machine-top retract (G53 G0 Z0.) - not checkable")
            if k == "retract":
                out.append(f"(TANGO MACHINE-TOP RETRACT: {code})")
                continue
            dw = re.fullmatch(r"G0?4\s*P([\d.]+)", code)
            if dw:
                out.append(f"G4 P{float(dw.group(1)) * 1000:.0f}")
                continue
            out.append(raw)
    dest = os.path.join(out_dir, os.path.basename(path))
    with open(dest, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return dest


def post_for(machine=None):
    """THE post for a machine: Tango -> TangoPost, anything else (Cash, None, the Masso profile) -> MassoPost"""
    from .masso import MassoPost
    if is_tango(machine):
        return TangoPost(machine if isinstance(machine, dict) else None)
    return MassoPost(machine if isinstance(machine, dict) else None)


def check_file(path, machine=None):
    """the pre-post audit gate on a written file: its name names the machine, its extension matches, and the post check passes"""
    import os
    post = post_for(machine)
    base = os.path.basename(path)
    bad = []
    if not base.startswith(f"{post.short} - "):
        bad.append(f"{base}: the file name must start with '{post.short} - '")
    if not base.lower().endswith(post.ext):
        bad.append(f"{base}: a {post.short} program is {post.ext}")
    with open(path, encoding="ascii", errors="replace") as f:
        lines = f.read().splitlines()
    if not any(post.MACHINE_LINE in ln for ln in lines[:40]):
        bad.append(f"{base}: the header does not name the machine ({post.short})")
    return bad + post.check(lines)
