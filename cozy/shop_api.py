"""Shop utilities, add-ins group C (10-20, "Cozy CAD - Fusion Add-ins Map 10-20-2026"): our own code for what those add-ins do - Joe 10-20:
"I don't want their code I want their capability with our code specific to our capability". They attach to the one Cozy API like every
command (reads change nothing; nothing reaches the Masso or the REMOVABLE_USB_DRIVE). The window's buttons are COZY > SHOP / ORGANIZE.

  tool_use            where each bit is used: a job's programs (or a folder of .nc files) grouped by bit, with minutes and bit changes
  tool_compare        two jobs' bits side by side: only in A, only in B, both; the bit changes saved by running them back to back
  feed_sections       a program's sections (each bit, each op the program names) with their cutting and plunge feeds
  feed_tune           a NEW program with its feeds scaled by section (the original is never touched), checked again by CozyCheck
                      (cozycheck.py imported read-only: its Masso rules, travel and time) - light and Masso minutes before / after
  design_clock_add    the window's Design Clock reports active design minutes (idle left out) for a design
  design_clock        a design's design time (the quote adds it: cozy/quote.py)"""
from . import safefile as SF  # T3d: the one safe save for every shared file
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import json
import os
import re
import shutil
import tempfile

from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("Shop", None)              # the window's COZY > SHOP / ORGANIZE buttons (cozycad-sc: engine/src/cmd/cozy_shop.rs)
COZYCHECK = os.environ.get("COZYCHECK_DIR", r"/path/to/workspace\Claude\cozycheck")


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _today():
    return _RD.job_date()


def _never_the_stick(path, what):
    """the REMOVABLE_USB_DRIVE (D:) and any removable drive are never read or written here (Send to Masso is the only way to the stick)"""
    p = os.path.abspath(str(path))
    drive = os.path.splitdrive(p)[0].upper()
    if drive == "D:":
        raise PermissionError(f"{what}: {p} is on the REMOVABLE_USB_DRIVE (D:) - copy the program off the stick first; Bois D'Arc Design never touches the stick here")
    if os.name == "nt" and len(drive) == 2:
        try:
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 2:          # DRIVE_REMOVABLE
                raise PermissionError(f"{what}: {p} is on a removable drive - copy the program to the PC first")
        except (AttributeError, OSError):
            pass
    return p


# ================================================================================ programs and their bits
_T = re.compile(r"\bT(\d+)\s*M0?6\b")


def _cozycheck():
    import sys
    if COZYCHECK not in sys.path:
        sys.path.insert(0, COZYCHECK)
    import cozycheck
    return cozycheck


def _bit_label(n):
    from .vector import bits as B
    try:
        return B.bit(n)["label"]
    except Exception:                                                     # noqa: BLE001 - a bit vector CAM has not measured: still a bit
        return f"T{n}"


def _file_tools(path):
    """the bits a program calls, in order (T# M6)"""
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            code = re.sub(r"\([^)]*\)", "", line).upper()
            m = _T.search(code)
            if m:
                out.append(int(m.group(1)))
    return out


def _masso_min(path):
    try:
        cc = _cozycheck()
        P = cc.parse(path)
        return round(float(cc.times(P["moves"])[1]), 1)
    except Exception:                                                     # noqa: BLE001 - a program CozyCheck cannot read: no time
        return None


def _job_programs(cozy, doc):
    """(programs in run order [{file, label, tool, minutes, light, setup}], kind) of a job document"""
    r = cozy.store.recipe(doc)
    kind = r.get("kind", "design")
    out = []
    if kind in ("vector_job", "nest_job"):
        from .vector import workspace as W
        st = W.load_state(cozy, doc)
        t = cozy.vector_tree(doc)
        for s in t["setups"]:
            for q in s["programs"]:
                rec = st.get(q["id"]) or {}
                out.append(dict(file=q["file"], path=rec.get("file") if rec.get("file") and os.path.exists(rec.get("file")) else None,
                                label=q["label"], tool=int(q["tool"]), minutes=q.get("masso_min"), light=q["light"], setup=s["id"]))
    else:
        t = cozy.cam_tree(doc)
        for s in t["setups"]:
            for op in s.get("ops", []):
                if op.get("tool") is None:
                    continue
                out.append(dict(file=op.get("file"), path=None, label=op.get("label") or op.get("id"), tool=int(op["tool"]),
                                minutes=op.get("masso_min"), light=op.get("light"), setup=s.get("id") or s.get("type")))
    return out, kind


def _folder_programs(folder):
    folder = _never_the_stick(folder, "tool use")
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"no folder {folder}")
    files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".nc", ".tap", ".gcode")))
    if not files:
        raise FileNotFoundError(f"{folder}: no .nc programs in it")
    if len(files) > 300:
        raise ValueError(f"{folder}: {len(files)} programs - pick a smaller folder (300 at most)")
    out = []
    for f in files:
        p = os.path.join(folder, f)
        tools = _file_tools(p) or [None]
        mins = _masso_min(p)
        for i, t in enumerate(tools):
            out.append(dict(file=f, path=p, label=os.path.splitext(f)[0], tool=t, minutes=mins if i == 0 else None, light=None, setup=folder))
    return out


def _programs_of(cozy, doc=None, folder=None):
    if folder:
        return _folder_programs(folder), "folder", folder
    if not doc:
        raise ValueError("give a job (doc) or a folder of programs")
    if os.path.isdir(str(doc)):
        return _folder_programs(doc), "folder", doc
    progs, kind = _job_programs(cozy, doc)
    return progs, kind, doc


def _changes(tools):
    n, last = 0, object()
    for t in tools:
        if t != last:
            n += 1
            last = t
    return n


def _uses(progs):
    bits = {}
    for i, p in enumerate(progs):
        t = p["tool"]
        b = bits.setdefault(t, dict(tool=t, bit=_bit_label(t) if t is not None else "no T# M6", programs=[], minutes=0.0, first=i + 1, last=i + 1,
                                    unknown_minutes=0))
        b["programs"].append(p["label"])
        b["last"] = i + 1
        if p.get("minutes") is None:
            b["unknown_minutes"] += 1
        else:
            b["minutes"] = round(b["minutes"] + float(p["minutes"]), 1)
    return sorted(bits.values(), key=lambda b: (b["first"], str(b["tool"])))


@read
def tool_use(self, doc=None, folder=None):
    """where each bit is used: every program of a job (its run order) or of a folder of .nc files, grouped by bit - the programs, cutting
    minutes (CozyCheck's Masso estimate), first and last use; bit changes as run and grouped by bit"""
    progs, kind, src = _programs_of(self, doc, folder)
    bits = _uses(progs)
    order = [p["tool"] for p in progs]
    as_run, grouped = _changes(order), len({t for t in order})
    try:
        from .cam import timing
        per = timing.load()["defaults"].get("bit_change_min", timing.DEFAULTS["bit_change_min"])
    except Exception:                                                     # noqa: BLE001
        per = 3.0
    rows = [dict(tool=f"T{b['tool']}" if b["tool"] is not None else "-", bit=b["bit"], uses=len(b["programs"]), minutes=b["minutes"],
                 programs=", ".join(b["programs"]), first=b["first"], last=b["last"]) for b in bits]
    return dict(source=src, kind=kind, programs=[dict(order=i + 1, label=p["label"], tool=p["tool"], minutes=p.get("minutes"), light=p.get("light"),
                                                      file=p.get("file")) for i, p in enumerate(progs)],
                bits=bits, rows=rows, columns=["tool", "bit", "uses", "minutes", "first", "last", "programs"],
                bit_changes=as_run, bit_changes_grouped=grouped, saved_min=round((as_run - grouped) * per, 1),
                sentence=(f"{len(progs)} program(s), {len(bits)} bit(s): {as_run} bit change(s) as run"
                          + (f", {grouped} if grouped by bit (saves {round((as_run - grouped) * per, 1)} min)" if grouped < as_run else "")))


_attach(tool_use)


@read
def tool_compare(self, a, b):
    """two jobs' bits (or two folders of programs): only in A, only in B, in both - and the bit changes of running them apart vs back to
    back with the shared bits run together"""
    pa, ka, sa = _programs_of(self, a)
    pb, kb, sb = _programs_of(self, b)
    ta, tb = {p["tool"] for p in pa}, {p["tool"] for p in pb}
    ua, ub = {x["tool"]: x for x in _uses(pa)}, {x["tool"]: x for x in _uses(pb)}

    def row(t, where):
        x, y = ua.get(t), ub.get(t)
        return dict(tool=f"T{t}" if t is not None else "-", bit=_bit_label(t) if t is not None else "no T# M6", where=where,
                    a_uses=len(x["programs"]) if x else 0, b_uses=len(y["programs"]) if y else 0,
                    a_minutes=x["minutes"] if x else 0.0, b_minutes=y["minutes"] if y else 0.0)
    key = lambda t: (t is None, t if t is not None else 0)                # noqa: E731
    both = sorted(ta & tb, key=key)
    only_a, only_b = sorted(ta - tb, key=key), sorted(tb - ta, key=key)
    rows = [row(t, "both") for t in both] + [row(t, "only A") for t in only_a] + [row(t, "only B") for t in only_b]
    apart = _changes([p["tool"] for p in pa]) + _changes([p["tool"] for p in pb])
    together = len(ta | tb)
    return dict(a=sa, b=sb, kinds=[ka, kb], both=[f"T{t}" for t in both], only_a=[f"T{t}" for t in only_a], only_b=[f"T{t}" for t in only_b],
                rows=rows, columns=["tool", "bit", "where", "a_uses", "b_uses", "a_minutes", "b_minutes"],
                bit_changes_apart=apart, bit_changes_together=together,
                sentence=(f"{len(both)} bit(s) in both, {len(only_a)} only in A, {len(only_b)} only in B; run apart {apart} bit change(s), "
                          f"back to back with shared bits together {together}"))


_attach(tool_compare)


# ================================================================================ feed tuner
_F = re.compile(r"F(-?\d*\.?\d+)", re.I)
_MOTION = re.compile(r"\bG0?([0-3])\b")


def _sections(lines):
    """[(start line index, title, tool)] - a new section at each tool change and at each op comment inside the program body"""
    out, tool, seen_motion = [], None, False
    for i, raw in enumerate(lines):
        s = raw.strip()
        code = re.sub(r"\([^)]*\)", "", s).strip().upper()
        m = _T.search(code)
        if m:
            tool = int(m.group(1))
            out.append((i, f"T{tool} {_bit_label(tool)}", tool))
            seen_motion = False
            continue
        if s.startswith("(") and not code and seen_motion:
            title = s.strip("()").strip()
            if title:
                out.append((i, title[:80], tool))
            continue
        if _MOTION.search(code) and re.search(r"[XYZ]", code):
            seen_motion = True
    if not out:
        out.append((0, "whole program", None))
    return out


def _parse_feeds(path):
    """per line: (motion mode, is plunge (Z only), programmed feed) for the moves; the section of each line"""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    secs = _sections(lines)
    starts = [s[0] for s in secs]
    mode, feed = None, None
    pos = [None, None, None]
    info = []
    for i, raw in enumerate(lines):
        code = re.sub(r"\([^)]*\)", "", raw).strip().upper()
        sec = max([k for k, st in enumerate(starts) if st <= i] or [0])
        if not code or code.startswith("G28") or re.match(r"G0?4\b", code) or _T.search(code):
            info.append(None)
            continue
        g = _MOTION.findall(code)
        if g:
            mode = int(g[-1])
        fm = _F.search(code)
        if fm:
            feed = float(fm.group(1))
        c = dict(re.findall(r"([XYZ])(-?\d*\.?\d+)", code))
        if not c or mode is None:
            info.append(None)
            continue
        new = [float(c[k]) if k in c else pos[j] for j, k in enumerate("XYZ")]
        zonly = ("Z" in c) and "X" not in c and "Y" not in c
        info.append(dict(mode=mode, plunge=zonly and mode == 1, feed=feed, sec=sec, down=zonly and pos[2] is not None and new[2] < pos[2]))
        pos = new
    return lines, secs, info


@read
def nc_check(self, nc):
    """CozyCheck one program (read-only): green / red, the Masso-rule fails and warnings, Masso minutes. The window's Rust CAM
    review export calls it for every program it writes (10-21: our programs are inch, G20 - CozyCheck refuses G21)."""
    nc = _never_the_stick(nc, "CozyCheck")
    if not os.path.exists(nc):
        raise FileNotFoundError(f"no program {nc}")
    r = _check(nc)
    r["nc"] = nc
    r["sentence"] = f"{os.path.basename(nc)}: CozyCheck {'PASS' if r['pass_'] else 'FAIL'}" + ("" if r["pass_"] else f" - {'; '.join(map(str, r['fails']))[:300]}")
    return r


_attach(nc_check)                                               # (10-21: defined but never attached - the window's export got "no attribute")


@read
def feed_sections(self, nc):
    """a program's sections (each bit, each op it names in a comment) with their cutting and plunge feeds - what the Feed Tuner scales"""
    nc = _never_the_stick(nc, "feed sections")
    if not os.path.exists(nc):
        raise FileNotFoundError(f"no program {nc}")
    lines, secs, info = _parse_feeds(nc)
    rows = []
    for k, (start, title, tool) in enumerate(secs):
        moves = [x for x in info if x and x["sec"] == k and x["mode"] >= 1]
        cut = sorted({x["feed"] for x in moves if not x["plunge"] and x["feed"]})
        plunge = sorted({x["feed"] for x in moves if x["plunge"] and x["feed"]})
        rows.append(dict(section=k + 1, title=title, tool=f"T{tool}" if tool else "-", line=start + 1, moves=len(moves),
                         cut_feeds=", ".join(f"{f:g}" for f in cut) or "-", plunge_feeds=", ".join(f"{f:g}" for f in plunge) or "-"))
    return dict(nc=nc, sections=rows, columns=["section", "title", "tool", "moves", "cut_feeds", "plunge_feeds", "line"], lines=len(lines))


def _section_scales(sections, n):
    """"1:90, 3:110" -> {0: 0.9, 2: 1.1}"""
    out = {}
    if not sections:
        return out
    if isinstance(sections, dict):
        items = list(sections.items())
    else:
        items = [x.split(":") for x in re.split(r"[,;]\s*", str(sections).strip()) if x.strip()]
    for it in items:
        if len(it) != 2:
            raise ValueError(f"sections: write them like 1:90, 3:110 (section number : percent) - got {it}")
        k, v = int(str(it[0]).strip()), float(str(it[1]).strip().rstrip("%"))
        if not 1 <= k <= n:
            raise ValueError(f"sections: there is no section {k} (the program has {n})")
        out[k - 1] = v / 100.0
    return out


def _new_name(nc, out, scale, per):
    if out:
        return out
    folder, base = os.path.split(nc)
    stem = os.path.splitext(base)[0]
    stem = re.sub(r"^\d{2}-\d{2}-\d{4}\s+", "", stem)                       # the program's own date goes; today's comes in front
    what = f"feeds {round(scale * 100)}%" if not per else "feeds tuned"
    p = os.path.join(folder, f"{_today()} {stem} {what}.nc")
    k = 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{_today()} {stem} {what} {k}.nc")
        k += 1
    return p


def _check(path):
    """CozyCheck (read-only import): Masso rules + travel + time, its report in a temp folder"""
    cc = _cozycheck()
    out = tempfile.mkdtemp(prefix="cozy_feedtune_")
    try:
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            rep = cc.run_job(dict(name="feed tuner", out=out, programs=[dict(file=path)]))
        p = rep["programs"][0]
        return dict(light="green" if p.get("pass_") else "red", pass_=bool(p.get("pass_")), fails=p.get("fails", []), warnings=p.get("warnings", []),
                    masso_min=p.get("masso_est_min"), programmed_min=p.get("programmed_min"))
    finally:
        shutil.rmtree(out, ignore_errors=True)


@read
def feed_tune(self, nc, scale=100, sections=None, plunge=False, out=None, max_feed=None):
    """a NEW program with the cutting feeds scaled - every section by `scale` %, or section by section ("1:90, 3:110") - plunge feeds too
    when plunge=True; capped at the Masso's own max feed; the original is never changed. Then CozyCheck again (rules, travel, time):
    its light and Masso minutes before and after."""
    nc = _never_the_stick(nc, "feed tuner")
    if not os.path.exists(nc):
        raise FileNotFoundError(f"no program {nc}")
    scale = float(scale) / 100.0
    if not 0.1 <= scale <= 3.0:
        raise ValueError("scale: 10 .. 300 %")
    lines, secs, info = _parse_feeds(nc)
    per = _section_scales(sections, len(secs))
    for v in per.values():
        if not 0.1 <= v <= 3.0:
            raise ValueError("a section's percent: 10 .. 300 %")
    cc = _cozycheck()
    lim = cc.LIM.get("max_feed_ipm", {})
    cap_xy = float(max_feed or lim.get("x") or 600.0)
    cap_z = float(lim.get("z") or 300.0)
    dest = _new_name(nc, out, scale, bool(per))
    dest = _never_the_stick(dest, "feed tuner")
    if os.path.abspath(dest) == os.path.abspath(nc):
        raise ValueError("the tuned program would replace the original - give another name")
    new_lines, last_emit, capped, changed = [], None, 0, 0
    for raw, x in zip(lines, info):
        if x is None or x["mode"] == 0:
            if x is None:
                # a line with only a feed word and nothing else: the feed is set again below where it is used
                code = re.sub(r"\([^)]*\)", "", raw).strip().upper()
                if re.fullmatch(r"F-?\d*\.?\d+", code or "-"):
                    continue
            new_lines.append(raw)
            continue
        f0 = x["feed"]
        k = per.get(x["sec"], scale if not per else 1.0)
        if x["plunge"] and not plunge:
            k = 1.0
        want = f0 * k if f0 else f0
        if want:
            lim_here = cap_z if x["plunge"] else cap_xy
            if want > lim_here:
                want, capped = lim_here, capped + 1
            want = round(want, 1)
        body = _F.sub("", raw).rstrip()
        if want and want != last_emit:
            body = f"{body} F{want:g}"
            last_emit = want
        if want != f0:
            changed += 1
        new_lines.append(body)
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(dest, "w", encoding="ascii", errors="replace", newline="\n") as f:
        f.write("\n".join(new_lines) + "\n")
    before, after = _check(nc), _check(dest)
    pct = {str(k + 1): round(v * 100) for k, v in per.items()} if per else {"all": round(scale * 100)}
    rows = []
    for k, (_, title, tool) in enumerate(secs):
        p100 = round(per.get(k, scale if not per else 1.0) * 100)
        cut = sorted({x["feed"] for x in info if x and x["sec"] == k and x["mode"] >= 1 and not x["plunge"] and x["feed"]})
        rows.append(dict(section=k + 1, title=title, percent=p100, cut_feeds=", ".join(f"{v:g}" for v in cut) or "-",
                         new_feeds=", ".join(f"{min(v * p100 / 100.0, cap_xy):g}" for v in cut) or "-"))
    delta = None
    if before.get("masso_min") is not None and after.get("masso_min") is not None:
        delta = round(after["masso_min"] - before["masso_min"], 1)
    return dict(nc=nc, out=dest, percent=pct, plunge=bool(plunge), changed_moves=changed, capped_moves=capped, cap_ipm=dict(xy=cap_xy, z=cap_z),
                before=before, after=after, delta_min=delta, light=after["light"], rows=rows,
                columns=["section", "title", "percent", "cut_feeds", "new_feeds"],
                sentence=(f"{os.path.basename(dest)}: {changed} move(s) re-fed"
                          + (f", {capped} held at the Masso's max feed" if capped else "")
                          + f"; CozyCheck {'PASS' if after['pass_'] else 'FAIL'}, Masso {before.get('masso_min')} -> {after.get('masso_min')} min"))


for _f in (feed_sections, feed_tune):
    _attach(_f)


# ================================================================================ design clock
def _clock_path():
    from .libs.shop import SHOPDATA
    return os.path.join(SHOPDATA, "design_clock.json")


def _clock_load():
    try:
        d = SF.load_json(_clock_path())
    except (OSError, ValueError):
        d = None
    return dict({"version": 1, "designs": {}}, **(d if isinstance(d, dict) else {}))   # (a clock file of {} is an empty clock)


def design_minutes(design):
    """the design time (minutes) the Design Clock has for a design or job (a job "<design> ..." counts its design's time); 0 when none"""
    d = _clock_load()["designs"]
    if design in d:
        return float(d[design].get("total_min", 0.0))
    best = max((k for k in d if design.startswith(k + " ") or design == k), key=len, default=None)
    return float(d[best].get("total_min", 0.0)) if best else 0.0


def design_clock_add(self, design, minutes, day=None, agent=None):
    """the window's Design Clock: `minutes` of ACTIVE design time (idle left out) on a design - added to its total and to that day"""
    design = str(design).strip()
    if not design or len(design) > 200:
        raise ValueError("design: its name (1 .. 200 characters)")
    m = float(minutes)
    if not 0 < m <= 24 * 60:
        raise ValueError("minutes: more than 0, at most a day")
    day = day or _today()
    p = _clock_path()
    with SF.held(p):                                                  # T3d: another engine's minutes are not lost
        return _clock_add(self, p, design, m, day, agent)


def _clock_add(self, p, design, m, day, agent):
    d = _clock_load()
    e = d["designs"].setdefault(design, {"total_min": 0.0, "days": {}})
    e["total_min"] = round(e["total_min"] + m, 2)
    e["days"][day] = round(e["days"].get(day, 0.0) + m, 2)
    if agent or self.caller:
        e.setdefault("by", {})
        who = agent or self.caller
        e["by"][who] = round(e["by"].get(who, 0.0) + m, 2)
    SF.save_json(p, d)
    return dict(design=design, total_min=e["total_min"], total_h=round(e["total_min"] / 60.0, 2), today_min=e["days"][day])


_attach(design_clock_add, "shop")


@read
def design_clock(self, design=None):
    """a design's design time from the Design Clock (total, by day, by who), or every design's when none is named"""
    d = _clock_load()["designs"]
    if design:
        e = d.get(design) or {}
        tot = float(e.get("total_min", 0.0))
        return dict(design=design, total_min=tot, total_h=round(tot / 60.0, 2), days=e.get("days", {}), by=e.get("by", {}),
                    in_quote=f"{tot / 60.0:.2f} h of design time goes on its quote" if tot else "no design time counted yet")
    rows = sorted(({"design": k, "total_h": round(v.get("total_min", 0.0) / 60.0, 2), "days": len(v.get("days", {}))} for k, v in d.items()),
                  key=lambda r: -r["total_h"])
    return dict(designs=rows, columns=["design", "total_h", "days"])


_attach(design_clock)
