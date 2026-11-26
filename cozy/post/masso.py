"""Post "Masso G3 (Our Cozy Shop)" (plan 3e-6). Writes exactly the program shape our generators have run on Joe's machine since 10-10:

  (JOB - name) (title) (WORK AREA) (DATUM) (SETUP) (RUN) (TOOL T#: model desc - SHOP id) (FIRST RUN: AIR PASS ...)
  G90 G94 G17 / G20 / G28 G91 Z0. / G90 / T# M6 / S#### M3 / G4 P2000 / G54 / G0 Z<safe>
  ... body ...
  G0 Z<safe> / M5 / G28 G91 Z0. / G90 / M30

Rules: plain names "MM-DD-YYYY What it is.nc" (no codes, no tool numbers - Joe 10-14; codes in a job name are dropped); one comment sanitizer (comments cannot nest,
no ';'); G4 P is MILLISECONDS on the Masso; rotary A steps in G93 inverse time then back to G94; every word checked against Joe's
controller list - the Masso SILENTLY SKIPS a line it does not know. The post writes FILES only: it has no way to reach the Masso."""
import datetime
import re

SAFE = 0.75


def comment(text):
    """THE comment sanitizer (same as ccam_turn.nc_comment): '(' -> '- ', ')' dropped, ';' -> ','."""
    return "(" + str(text).replace("(", "- ").replace(")", "").replace(";", ",") + ")"


MACHINES = {"Cash": ".nc", "Tango": ".ngc"}       # Joe 11-17: every program file names its machine; Cash = Masso .nc, Tango = Redline .ngc


def program_name(what, date=None, machine=None):
    """'MM-DD-YYYY What it is.nc' - the date the program was generated; only characters a FAT32 stick and Joe can read.
    machine 'Cash' / 'Tango' (TASK_006): 'Cash - MM-DD-YYYY What it is.nc' / 'Tango - MM-DD-YYYY What it is.ngc' - the machine first,
    so a file can never be picked off the stick for the wrong controller. None keeps the name every Cash generator has written since 10-14."""
    if machine is not None and machine not in MACHINES:
        raise ValueError(f"machine {machine!r}: Cash or Tango")
    from .. import rundate as _RD
    d = date or _RD.job_date()                              # (DATE-1: the run's date)
    if not re.fullmatch(r"\d\d-\d\d-\d{4}", d):
        raise ValueError(f"date {d!r} is not MM-DD-YYYY")
    if re.search(r'[\\/:*?"<>|\x00-\x1f]', what):
        raise ValueError(f"{what!r}: a program name cannot contain filename characters \\ / : * ? \" < > | or control characters")
    # Joe 10-14: no setup codes, tool numbers or ladder numbers in the name (MT-A1, T2, L14) - he picks files off the stick
    # by name alone. 10-24 (#179): a job named "L14 Arm Scroll R" stopped Generate; the code is DROPPED, not refused.
    w = re.sub(r"\bT\d+\b|\b[A-Z]{1,3}-?[A-Z]?\d{1,2}\b", " ", what)
    w = re.sub(r"\s+", " ", w).strip(" -")
    if not w:
        raise ValueError(f"{what!r}: a program needs a plain name (what it is), not only codes")
    if machine is None:
        return f"{d} {w}.nc"
    return f"{machine} - {d} {w}{MACHINES[machine]}"


class MassoPost:
    name = "Masso G3 (Our Cozy Shop)"
    short = "Cash"
    ext = ".nc"
    MACHINE_LINE = "MACHINE: Cash - OneFinity Gen 1, Masso G3 - .nc program, NOT for Tango"

    def __init__(self, machine=None):
        self.machine = machine or {}
        w = self.machine.get("words", {})
        self.g_ok = {float(g[1:]) for g in w.get("supported_g", [])}
        self.m_ok = {float(m[1:]) for m in w.get("supported_m", [])}

    def header(self, job, name, title, area, tool_no, tool, datum, setup, runs, safe=SAFE):
        """tool = (shop id, model, desc, dia, flute, rpm)"""
        sid, model, desc, dia, flute, rpm = tool
        C = comment
        return [C(f"{job} - {name}"), C(title), C(self.MACHINE_LINE), C(f"WORK AREA: {area}"), C(f"DATUM: {datum}"), C(f"SETUP: {setup}"), C(f"RUN: {runs}"),
                C(f"TOOL T{tool_no}: {model} {desc} - {sid}"), C("FIRST RUN: AIR PASS, THEN PINE - shop law. PINE PROVES FIT AND GEOMETRY ONLY"),
                "G90 G94 G17", "G20", "G28 G91 Z0.", "G90", f"T{tool_no} M6", f"S{rpm} M3", "G4 P2000", "G54", f"G0 Z{safe:.4f}"]

    def trailer(self, safe=SAFE):
        return [f"G0 Z{safe:.4f}", "M5", "G28 G91 Z0.", "G90", "M30"]

    @staticmethod
    def rotary_step(a_deg, seconds=0.05):
        """an A-only move in inverse time (G93: F = 60 / seconds per minute), then back to G94 (T1B legs, 10-17)"""
        return [f"G93 G1 A{a_deg:.4f} F{60.0 / seconds:.1f}", "G94"]

    def check(self, lines):
        """[] when every line is something the Masso runs; else the problems (each one would be skipped SILENTLY)."""
        bad = []
        for n, s in enumerate(lines, 1):
            if s.count("(") != s.count(")") or re.search(r"\([^)]*\(", s):
                bad.append(f"line {n}: nested / unbalanced comment")
                continue
            code = re.sub(r"\([^)]*\)", "", s).strip().upper()
            if any(ord(ch) > 126 for ch in s):
                bad.append(f"line {n}: non-ASCII character")
            if self.g_ok:
                for g in re.findall(r"G(\d+(?:\.\d+)?)", code):
                    if float(g) not in self.g_ok:
                        bad.append(f"line {n}: G{g} not supported")
            if self.m_ok:
                for m in re.findall(r"M(\d+(?:\.\d+)?)", code):
                    if float(m) not in self.m_ok:
                        bad.append(f"line {n}: M{m} not supported")
            if re.search(r"\bH\d", code):
                bad.append(f"line {n}: H word")
            dw = re.search(r"G0?4\s+P([\d.]+)", code)
            if dw and float(dw.group(1)) < 100:
                bad.append(f"line {n}: G4 P{dw.group(1)} is MILLISECONDS on the Masso")
        if not lines or lines[-1].strip() != "M30":
            bad.append("does not end with M30")
        return bad
