r"""CozyCheck M4 - a COPY of /path/to/workspace\Claude\cozycheck\cozycheck.py (sha256 c0d7f71d5120bd0d, 10-18-2026; the original is
never edited) with two additions for plan R2 M4:
  * TWO-SIDED: a stock may start from an earlier side's wood (stock["initial"] = {z, x0, y0, res} - see flip_initial(): side B starts
    with side A's through-cuts as air, mirrored about the blank's centre line);
  * ROTARY: run_rotary(job) - the Revolution 4th axis (A about X, chuck LEFT, Z0 = the rotation centreline): the wood is a radius per
    (X, angle); A words parsed; G93 inverse-time moves timed as 1/F minutes; rapids into wood, the core floor and the design surface
    checked; an unwrapped picture.
Everything below the first docstring line is the original's text except where marked "M4".

CozyCheck - Our Cozy Shop G-code checker for the OneFinity Elite Foreman + Masso G3 (Rowan 10-11-26).
Joe: "can you build something that's better than CAMotics". CAMotics only parses + shows a generic sim. CozyCheck knows OUR machine,
OUR bits and OUR jigs, and runs a whole job (several programs in order, wood carried from one program to the next):
  1. MASSO RULES   header (G20 G90, T# M6, S.. M3, G4 dwell, a work offset G54-G59), feed set before the first cut, no nested comments,
                   only words the Masso knows, ends with M30.
  2. TRAVEL        every XY inside the 47.5 x 47.5 travel (G54 X0 Y0 = front-left of the travel).
  3. RAPID CRASH   every G0 checked against the wood that is STILL THERE at that moment (the sim is flushed before each low rapid),
                   with the real tool shape (flat / ball / tapered ball from the shop catalog).
  4. FIXTURE       nothing cuts below the jig top (floor) or inside a keep-out (dowel pins, dog seals) below its floor.
  5. TIME          programmed time AND a Masso estimate (acceleration + slowing at corners; calibrate ACCEL from a real run).
  6. PICTURE       hill-shaded picture of the wood after each side + a report (md + json).
usage: python cozycheck.py job.json        (job format: see the crown jobs in jobs/)
       python cozycheck.py file.nc ...     (rules + travel + time only, no wood)"""
import json, math, os, re, sys, time
import numpy as np
from scipy.ndimage import grey_dilation, grey_erosion
from . import relief_nc as rn, ncgen
from cozy.post.redline import g53_kind as _g53_kind                 # TASK_011: the one G53 rule every checker shares

TRAVEL = (0.0, 0.0, 47.5, 47.5)
_LIM_LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "masso_limits.json")
LIM = json.load(open(_LIM_LOCAL, encoding="utf-8"))
RAPID_IPM = LIM["rapid_ipm"]["x"]                                # 600 XY (Z 300) from Joe's Masso settings
ACCEL = float(os.environ.get("COZY_ACCEL", LIM["accel_in_s2"]["x"]))   # 19.685 in/s^2 = 500 mm/s^2; calibrate from real run times
WORDS_G = {float(g[1:]) for g in LIM["supported_g"]}; WORDS_M = {float(m[1:]) for m in LIM["supported_m"]}
PECK_MAX = {1: 0.30, 2: 0.25, 5: 0.20, 7: 0.20, 8: 0.15, 9: 0.10}        # deepest single straight plunge (in) per tool
LOAD_LIMIT = {2: 0.0625, 7: 0.0625, 8: 0.02, 9: 0.012, 5: 0.0625, 1: 0.12, 10: 0.1}   # max cross-section a bit takes (in^2): 1/4 bits = a 1xD slot in pine (0.25 x 0.25); 1/2 flat 0.5 x 0.24
# T10 MATCHFIT dovetail (10-12): only runs AFTER the 1/4 relief; the heightfield sees its undercut 1/2 head as a full column -> 0.5 x 0.375 - 0.25 x 0.375 = 0.094 (real dovetail wedges 0.059)

def tool_shape(t):
    """(profile f(rho), rmax) for tool number t - relief_nc shapes for 1/7/8/9, flat end mills from the ncgen catalog for the rest"""
    if t in (1, 7, 8, 9): return rn.prof(t)
    if t in ncgen.TOOLS:
        r = ncgen.TOOLS[t][3] / 2; return (lambda rho, r=r: np.where(rho <= r, 0.0, np.inf)), r
    # M4 (10-22 L13): every bit cozy.vector.bits has PROVEN geometry for (the long 1/2 ball T29, tapered balls, V-bits) with its own
    # load / plunge limits - the rotary check had no way to be told them, so a turned finish on T29 failed "not in the catalog"
    try:
        from ..vector import bits as VB
        shape = VB.profile_fn(t)
    except (ImportError, ValueError):
        raise ValueError(f"tool T{t} not in the catalog") from None
    if VB.LOAD_LIMIT.get(t) is not None: LOAD_LIMIT.setdefault(t, VB.LOAD_LIMIT[t])
    if VB.PECK_MAX.get(t) is not None: PECK_MAX.setdefault(t, VB.PECK_MAX[t])
    return shape

def footprint(t, res):
    f, rmax = tool_shape(t); n = int(math.ceil(rmax / res)); yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    p = f(np.hypot(xx, yy)); fp = np.isfinite(p); return fp, np.where(fp, p, 0.0), n

# ------------------------------------------------------------------ parse + Masso rules
def parse(path, zshift=0.0):
    issues = []; warns = []; moves = []; tool = None; spindle = False; feed = None; mode = None; offs = None; units = None; absmode = None
    arc_notes = 0                                                                        # W27: arc notices are informational, not failures
    pos = [None, None, None]; lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    amov = []; apos = 0.0; inv = False                                                       # M4
    if not lines or lines[-1].strip() != "M30": issues.append("does not end with M30")
    for n, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s: continue
        if s.count("(") != s.count(")") or re.search(r"\([^)]*\(", s): issues.append(f"line {n}: nested / unbalanced comment"); continue
        code = re.sub(r"\([^)]*\)", "", s).strip().upper()
        if not code: continue
        if any(ord(ch) > 126 or (ord(ch) < 32 and ch != "	") for ch in raw): issues.append(f"line {n}: hidden / non-ASCII character - Masso skips the line")
        for g in re.findall(r"G(\d+(?:\.\d+)?)", code):
            if float(g) not in WORDS_G: issues.append(f"line {n}: G{g} NOT SUPPORTED by the Masso - it silently skips the whole line")
        for m in re.findall(r"M(\d+(?:\.\d+)?)", code):
            if float(m) not in WORDS_M: issues.append(f"line {n}: M{m} NOT SUPPORTED by the Masso - it silently skips the whole line")
        if re.search(r"H\d", code): issues.append(f"line {n}: H word (tool length) - Masso does not use it")
        k53 = _g53_kind(code)                                                        # TASK_011: Tango's machine-top retract G53 G0 Z0.
        if k53 == "other": issues.append(f"line {n}: {code} - G53 machine-coordinate move, not checkable"); continue   # any other G53
        if k53 == "retract" and path.lower().endswith(".ngc"): continue              # (above every work Z: not a G0 to the blank top)
        dw = re.search(r"G0?4\s+P([\d.]+)", code)
        if path.lower().endswith(".ngc"): dw = None                                  # TASK_011: Redline G4 P is SECONDS (redline.check judges it)
        if dw and float(dw.group(1)) < 100: warns.append(f"line {n}: G4 P{dw.group(1)} = {dw.group(1)} MILLISECONDS on the Masso (meant seconds?)")
        if re.search(r"\bG20\b", code): units = "in"
        if re.search(r"\bG21\b", code): units = "mm"; issues.append(f"line {n}: G21 metric - our programs are inch")
        if re.search(r"\bG90\b", code): absmode = True
        if re.search(r"\bG91\b", code) and "G28" not in code: absmode = False
        mo = re.search(r"\bG5([4-9])\b", code)
        if mo: offs = "G5" + mo.group(1)
        mt = re.search(r"T(\d+)\s*M0?6\b", code)
        if mt: tool = int(mt.group(1)); spindle = False; continue
        if re.search(r"M0?3\b", code) and re.search(r"S\d+", code): spindle = True
        if re.search(r"M0?5\b", code): spindle = False
        if code.startswith("G28") or code.startswith("G4"): continue
        gm = re.findall(r"\bG0?([0-3])\b", code)
        if gm: mode = int(gm[-1])
        fm = re.search(r"F([\d.]+)", code)
        if fm: feed = float(fm.group(1))
        if re.search(r"\bG93\b", code): inv = True                                   # M4: inverse time
        if re.search(r"\bG94\b", code): inv = False
        c = dict(re.findall(r"([XYZIJA])(-?\d*\.?\d+)", code))
        if "A" in c: apos = float(c["A"])
        if not any(k in c for k in "XYZA"): continue
        if mode is None: issues.append(f"line {n}: motion with no G0/G1 mode"); continue
        if mode in (2, 3): issues.append(f"line {n}: arc G{mode} - checked as a straight line only"); arc_notes += 1
        if mode >= 1:
            if tool is None: issues.append(f"line {n}: cutting move before any T# M6")
            if not spindle: issues.append(f"line {n}: cutting move with the spindle OFF")
            if feed is None or feed <= 0: issues.append(f"line {n}: cutting move with no feed")
            if offs is None: issues.append(f"line {n}: cutting move before a work offset G54-G59")
        new = [float(c[k]) if k in c else pos[i] for i, k in enumerate("XYZ")]
        if "Z" in c: new[2] += zshift
        moves.append((0 if mode == 0 else 1, new[0], new[1], new[2], feed or 0.0, n)); pos = new
        amov.append((apos, bool(inv)))                                                       # M4: A + G93 per move
        if len(issues) - arc_notes > 200: issues.append("... more than 200 issues, stopped"); break   # W27: an arc-heavy program must not lose its tail
    if units != "in": issues.append("no G20 (inch) in the header")
    if absmode is not True: issues.append("no G90 (absolute) in the header")
    return dict(tool=tool, offset=offs, moves=moves, amoves=amov, issues=sorted(set(issues), key=issues.index), warns=sorted(set(warns), key=warns.index))

# ------------------------------------------------------------------ time (programmed + Masso estimate)
def times(moves):
    P = [(m[1], m[2], m[3]) for m in moves if None not in m[1:4]]
    if len(P) < 2: return 0.0, 0.0
    A = np.array(P); kinds = np.array([m[0] for m in moves if None not in m[1:4]]); F = np.array([m[4] for m in moves if None not in m[1:4]])
    d = np.diff(A, axis=0); L = np.linalg.norm(d, axis=1); k = kinds[1:]
    zonly = (np.abs(d[:, 0]) + np.abs(d[:, 1])) < 1e-9
    f = np.where(k == 0, np.where(zonly, LIM["rapid_ipm"]["z"], RAPID_IPM), np.minimum(np.maximum(F[1:], 1.0), np.where(zonly, LIM["max_feed_ipm"]["z"], 1e9))) / 60.0
    prog = float(np.sum(L / f)) / 60.0
    u = d / np.maximum(L, 1e-9)[:, None]; cosang = np.r_[np.sum(u[1:] * u[:-1], axis=1), -1.0]
    vj = np.where(cosang > 0.99, f, f * np.clip((1 + cosang) / 2, 0, 1) * 0.5)          # slow at corners, near-stop at reversals
    vj = np.minimum(vj, np.r_[f[1:], f[-1]]); vin = np.r_[0.0, vj[:-1]]; vout = vj; a = ACCEL
    vp = np.minimum(f, np.sqrt(np.maximum((2 * a * L + vin ** 2 + vout ** 2) / 2, 0)))
    vin = np.minimum(vin, vp); vout = np.minimum(vout, vp)
    da = (vp ** 2 - vin ** 2) / (2 * a); dd = (vp ** 2 - vout ** 2) / (2 * a); cruise = np.maximum(L - da - dd, 0)
    t = (vp - vin) / a + (vp - vout) / a + cruise / np.maximum(vp, 1e-6)
    return prog, float(np.sum(np.where(L > 1e-9, t, 0))) / 60.0

# ------------------------------------------------------------------ wood simulation
class Wood:
    def __init__(self, stock, res, dom):
        self.res = res; self.x0, self.y0 = dom[0], dom[1]
        nx, ny = int(round((dom[2] - dom[0]) / res)) + 1, int(round((dom[3] - dom[1]) / res)) + 1
        xs = dom[0] + np.arange(nx) * res; ys = dom[1] + np.arange(ny) * res; X, Y = np.meshgrid(xs, ys)
        x0, y0, x1, y1 = stock["rect"]; inside = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
        self.S = np.where(inside, stock["top"], stock["bottom"]).astype(np.float32); self.xs, self.ys = xs, ys
        for st in stock.get("steps", []):             # 10-13: regions of the stock at a different top (e.g. an unsurfaced strip)
            a0, b0, a1, b1 = st["rect"]; self.S = np.where((X >= a0) & (X <= a1) & (Y >= b0) & (Y <= b1), np.float32(st["top"]), self.S)
        ini = stock.get("initial")
        if ini is None and stock.get("initial_from") is not None:
            ini = load_initial(stock["initial_from"])
        if ini is not None:                                      # M4: start from an earlier pass's wood (same-side or flipped two-sided)
            from scipy.ndimage import map_coordinates
            zi = np.asarray(ini["z"], np.float32)
            ry = (Y - ini["y0"]) / ini["res"]
            rx = (X - ini["x0"]) / ini["res"]
            ry = np.where((ry < 0.0) & (ry > -1e-4), 0.0, ry)
            rx = np.where((rx < 0.0) & (rx > -1e-4), 0.0, rx)
            vals = map_coordinates(zi, [ry, rx], order=0, mode="constant", cval=np.nan)
            self.S = np.where(inside & np.isfinite(vals), vals, self.S).astype(np.float32)
        self.top = float(stock["top"]); self.pend = []; self.tool = None
    def ij(self, x, y):
        return np.round((np.asarray(y) - self.y0) / self.res).astype(int), np.round((np.asarray(x) - self.x0) / self.res).astype(int)
    def add(self, pts, axial=False):
        if len(pts): self.pend.append((pts, axial))
    def flush(self):
        if not self.pend: return
        P = np.vstack([p_ for p_, _ in self.pend]); AX = np.concatenate([np.full(len(p_), a_) for p_, a_ in self.pend]); self.pend = []
        fp, pr, n = footprint(self.tool, self.res); i, j = self.ij(P[:, 0], P[:, 1])
        ok = (i >= 0) & (j >= 0) & (i < self.S.shape[0]) & (j < self.S.shape[1]); i, j, z, AX = i[ok], j[ok], P[ok, 2], AX[ok]
        if not len(i): return
        i0, i1 = max(i.min() - n, 0), min(i.max() + n + 1, self.S.shape[0]); j0, j1 = max(j.min() - n, 0), min(j.max() + n + 1, self.S.shape[1])
        i0, i1 = max(i.min() - n, 0), min(i.max() + n + 1, self.S.shape[0]); j0, j1 = max(j.min() - n, 0), min(j.max() + n + 1, self.S.shape[1])
        tip = np.full((i1 - i0, j1 - j0), 1e3, np.float32); np.minimum.at(tip, (i - i0, j - j0), z.astype(np.float32))
        cut = grey_erosion(tip, footprint=fp, structure=-pr.astype(np.float32), mode="constant", cval=1e3)
        before = self.S[i0:i1, j0:j1].copy()
        np.minimum(self.S[i0:i1, j0:j1], cut, out=self.S[i0:i1, j0:j1])
        # LOAD = cross-section of wood the bit takes (in^2) = wood removed under the bit's width / its width. Slotting 1/2 in deep with a
        # 1/4 ball = 0.125; a normal 0.05 finish sliver on a 45 deg slope = ~0.015. Plunges/pecks count too (that's why T1 is generous).
        R = np.maximum(before - self.S[i0:i1, j0:j1], 0)
        from scipy.ndimage import uniform_filter
        load = uniform_filter(R, size=2 * n + 1, mode="constant") * (2 * n + 1) ** 2 * self.res ** 2 / (2 * n * self.res + 1e-9)
        L_ = np.where(AX, 0.0, load[i - i0, j - j0]); k = int(np.argmax(L_)); self.max_load = max(getattr(self, "max_load", 0.0), float(L_[k]))   # pecks judged by plunge depth
        lim = getattr(self, "own_limits", {}).get(self.tool, LOAD_LIMIT.get(self.tool))     # R2c-1: the job's own table, then the shared one
        if lim is not None:
            over = L_ > lim
            if over.any():
                self.overloads = getattr(self, "overloads", 0) + int(over.sum())
                if getattr(self, "first_over", None) is None:
                    q = int(np.argmax(over)); self.first_over = (round(float(self.xs[j[q]]), 3), round(float(self.ys[i[q]]), 3), round(float(L_[q]), 4))
    def top_under(self, x, y):
        """lowest tip height at x, y that touches no wood (tool SHAPE counted: a taper's cone is far above the tip), grid-tolerant"""
        fp, pr, n = footprint(self.tool, self.res); f_, rmax = tool_shape(self.tool)
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * self.res; pg = f_(np.hypot(xx, yy) + 0.7072 * self.res)
        fp = fp & np.isfinite(pg) & (np.hypot(xx, yy) <= rmax - 1.5 * self.res); pg = np.where(fp, pg, 0.0)
        i, j = self.ij(x, y); i0, j0 = max(i - n, 0), max(j - n, 0); W_ = self.S[i0:i + n + 1, j0:j + n + 1]
        sl = (slice(i0 - (i - n), i0 - (i - n) + W_.shape[0]), slice(j0 - (j - n), j0 - (j - n) + W_.shape[1])); m = fp[sl]
        return float((W_ - pg[sl])[m].max()) if m.any() else -1e3
    def rapid_hits(self, a, b):
        """max interference (wood above the tool) along a rapid from a to b, with the current tool shape shrunk by 1.5 grid cells
        (grid snapping makes the rim of a cut ragged by about one cell - same rule as the relief_nc audit)"""
        fp, pr, n = footprint(self.tool, self.res)
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * self.res; f_, rmax = tool_shape(self.tool)
        pg = f_(np.hypot(xx, yy) + 0.7072 * self.res); fp = fp & np.isfinite(pg) & (np.hypot(xx, yy) <= rmax - 1.5 * self.res)
        pr = np.where(fp, pg, 0.0)
        L = math.hypot(b[0] - a[0], b[1] - a[1]); m = max(2, int(L / self.res) + 1); tt = np.linspace(0, 1, m)
        px = a[0] + (b[0] - a[0]) * tt; py = a[1] + (b[1] - a[1]) * tt; pz = a[2] + (b[2] - a[2]) * tt
        i, j = self.ij(px, py); ok = (i >= -n) & (j >= -n) & (i < self.S.shape[0] + n) & (j < self.S.shape[1] + n)
        if not ok.any(): return 0.0, None
        i0, i1 = max(i[ok].min() - n, 0), min(i[ok].max() + n + 1, self.S.shape[0]); j0, j1 = max(j[ok].min() - n, 0), min(j[ok].max() + n + 1, self.S.shape[1])
        if i0 >= i1 or j0 >= j1: return 0.0, None
        D = grey_dilation(self.S[i0:i1, j0:j1], footprint=fp, structure=-pr.astype(np.float32), mode="constant", cval=-1e3)
        ii = np.clip(i - i0, 0, D.shape[0] - 1); jj = np.clip(j - j0, 0, D.shape[1] - 1); inb = (i >= i0) & (i < i1) & (j >= j0) & (j < j1)
        over = np.where(inb, D[ii, jj] - pz, -1.0); k = int(np.argmax(over))
        return float(over[k]), (round(float(px[k]), 3), round(float(py[k]), 3), round(float(pz[k]), 3))

def run_job(job):
    t_start = time.time(); res = job.get("res", 0.02); out = job["out"]; os.makedirs(out, exist_ok=True)
    own_limits = {int(k): v for k, v in job.get("load_limit", {}).items()}      # 10-13: per-job override (e.g. T1 1/4 deep along the grain, Joe)
    # R2c-1 (11-17): THIS job's - it was written into the shared LOAD_LIMIT and stayed there for every later job in the process
    stock = job.get("stock"); dom = job.get("domain", [TRAVEL[0] - 1, TRAVEL[1] - 1, TRAVEL[2] + 1, TRAVEL[3] + 1])
    wood = Wood(stock, res, dom) if stock else None
    if wood is not None: wood.own_limits = own_limits                                # R2c-1
    floor = job.get("floor"); keep = job.get("keepouts", []); allow = job.get("allow", [])
    rep = dict(job=job["name"], accel_in_s2=ACCEL, res=res, programs=[], pass_all=True)
    for pj in job["programs"]:
        path = pj["file"]; name = os.path.basename(path); P = parse(path, pj.get("zshift", 0.0)); r = dict(program=name, tool=P["tool"], offset=P["offset"])
        fails = list(P["issues"]); warn = [x for x in fails if "arc" in x] + P["warns"]; fails = [x for x in fails if "arc" not in x]
        mv = P["moves"]; XY = np.array([(m[1], m[2]) for m in mv if m[1] is not None and m[2] is not None]) if mv else np.zeros((0, 2))
        if len(XY):
            gx, gy = job.get("g54_at", (0.0, 0.0))            # 10-17: where G54 X0 Y0 physically sits in the travel (leaf work: the rail corner)
            TR = (TRAVEL[0] - gx, TRAVEL[1] - gy, TRAVEL[2] - gx, TRAVEL[3] - gy)
            if XY[:, 0].min() < TR[0] - 1e-6 or XY[:, 1].min() < TR[1] - 1e-6 or XY[:, 0].max() > TR[2] + 1e-6 or XY[:, 1].max() > TR[3] + 1e-6:
                fails.append(f"outside the 47.5 x 47.5 travel: X {XY[:, 0].min():.3f}..{XY[:, 0].max():.3f}  Y {XY[:, 1].min():.3f}..{XY[:, 1].max():.3f}")
        if pj.get("expect_offset") and P["offset"] != pj["expect_offset"]: fails.append(f"work offset {P['offset']} - the job says {pj['expect_offset']}")
        tp, tm = times(mv); r.update(programmed_min=round(tp, 1), masso_est_min=round(tm, 1))
        crashes = []; floor_hits = 0; keep_hits = {}; zlow = 9.0
        if wood is not None and P["tool"] is not None:
            wood.tool = P["tool"]; f_, rmax = tool_shape(P["tool"]); prev = None; lastdir = None; turn = 0.0; peck_bad = []; wood.max_load = 0.0; wood.overloads = 0; wood.first_over = None
            for (k, x, y, z, f, ln) in mv:
                if None in (x, y, z): prev = (x, y, z) if None not in (x, y, z) else prev; continue
                if prev is not None and None not in prev:
                    if k == 1:
                        L = math.hypot(x - prev[0], y - prev[1]); m = max(1, int(L / (res / 2)))
                        tt = np.linspace(0, 1, m + 1)[1:]; seg = np.c_[prev[0] + (x - prev[0]) * tt, prev[1] + (y - prev[1]) * tt, prev[2] + (z - prev[2]) * tt]
                        axial = L < 1e-9
                        if not axial:                                        # 10-12: a pass that REVERSES is a new pass - judge it on its own
                            d_ = ((x - prev[0]) / L, (y - prev[1]) / L)          # (back-and-forth ramps in a short pocket were summed into one load)
                            if lastdir is not None:
                                dot = max(-1.0, min(1.0, d_[0] * lastdir[0] + d_[1] * lastdir[1])); turn += math.degrees(math.acos(dot))
                                if dot < -0.5 or turn >= 150.0: wood.flush(); turn = 0.0   # 10-12: a helix/arc that has turned 150 deg is a new pass too
                            lastdir = d_
                        if axial and z < prev[2] - 1e-9:                       # a straight plunge: how deep into REAL wood (air above doesn't count)
                            wood.flush(); dep = wood.top_under(x, y) - z
                            if dep > PECK_MAX.get(P["tool"], 0.3) + 0.005: peck_bad.append((ln, round(dep, 3)))
                        wood.add(seg, axial); zlow = min(zlow, float(seg[:, 2].min()))
                        if floor is not None:
                            bad = seg[:, 2] < floor - 0.005
                            if bad.any() and allow:
                                for a_ in allow: bad &= np.hypot(seg[:, 0] - a_["x"], seg[:, 1] - a_["y"]) > a_["r"]
                            floor_hits += int(bad.sum())
                        for kk in keep:
                            if kk["type"] == "circle": inside = np.hypot(seg[:, 0] - kk["x"], seg[:, 1] - kk["y"]) < kk["r"] + rmax
                            else: inside = (seg[:, 0] > kk["rect"][0] - rmax) & (seg[:, 0] < kk["rect"][2] + rmax) & (seg[:, 1] > kk["rect"][1] - rmax) & (seg[:, 1] < kk["rect"][3] + rmax)
                            hit = int((inside & (seg[:, 2] < kk["floor"])).sum())
                            if hit: keep_hits[kk["name"]] = keep_hits.get(kk["name"], 0) + hit
                    elif min(prev[2], z) < wood.top + 0.001 and not (abs(x - prev[0]) + abs(y - prev[1]) < 1e-9 and z >= prev[2]):   # LOW rapid (a straight-up retract can't hit wood)
                        wood.flush(); over, at = wood.rapid_hits(prev, (x, y, z))
                        if over > max(0.003, 0.4 * res): crashes.append(dict(line=ln, into_wood_in=round(over, 4), at=at))
                prev = (x, y, z)
            wood.flush()
            r["lowest_cut_z"] = round(zlow, 4) if zlow < 9 else None; r["max_load_in2"] = round(wood.max_load, 4)
            if wood.overloads: fails.append(f"T{P['tool']} OVERLOADED: takes up to {round(wood.max_load, 4)} sq in of wood (limit {own_limits.get(P['tool'], LOAD_LIMIT.get(P['tool']))}) at {wood.overloads} points, first at {wood.first_over}")
        if wood is not None and P["tool"] is not None and peck_bad: fails.append(f"{len(peck_bad)} plunge(s) deeper than {PECK_MAX.get(P['tool'], 0.3)} in one go - first at line {peck_bad[0][0]} ({peck_bad[0][1]} in)")
        if crashes: fails.append(f"{len(crashes)} RAPID(S) INTO WOOD - first at line {crashes[0]['line']}, {crashes[0]['into_wood_in']} in deep at {crashes[0]['at']}")
        if floor_hits: fails.append(f"cuts below the jig top (floor {floor}) at {floor_hits} points")
        for kn, kv in keep_hits.items(): fails.append(f"cuts into keep-out '{kn}' at {kv} points")
        r.update(pass_=not fails, fails=fails[:25], warnings=warn[:5], rapid_crashes=crashes[:10]); rep["programs"].append(r)
        rep["pass_all"] &= not fails
        if pj.get("picture") and wood is not None: picture(wood, job, os.path.join(out, pj["picture"]), pj.get("picture_title", name))
        print(f"{'PASS' if not fails else 'FAIL'}  {name:14s} T{P['tool']}  prog {tp:7.1f} min  Masso est {tm:7.1f} min  " + ("; ".join(fails[:2]) if fails else ""), flush=True)
    rep["programmed_h"] = round(sum(p["programmed_min"] for p in rep["programs"]) / 60, 2)
    rep["masso_est_h"] = round(sum(p["masso_est_min"] for p in rep["programs"]) / 60, 2); rep["seconds"] = round(time.time() - t_start, 1)
    json.dump(rep, open(os.path.join(out, "cozycheck_report.json"), "w"), indent=1)
    md = [f"# CozyCheck - {job['name']}", "", f"**{'ALL PASS' if rep['pass_all'] else 'FAIL'}**  -  programmed {rep['programmed_h']} h, Masso estimate {rep['masso_est_h']} h (accel {ACCEL} in/s^2, calibrate from a real run)", "",
          "| Program | Tool | Result | Programmed | Masso est. | Notes |", "|---|---|---|---|---|---|"]
    for p in rep["programs"]:
        md.append(f"| {p['program']} | T{p['tool']} | {'PASS' if p['pass_'] else 'FAIL'} | {p['programmed_min']} min | {p['masso_est_min']} min | {'; '.join(p['fails'][:3]) or 'rules, travel, rapids, jig: clean'} |")
    open(os.path.join(out, "CozyCheck report.md"), "w").write("\n".join(md) + "\n")
    return rep

def picture(wood, job, path, title):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    x0, y0, x1, y1 = job["stock"]["rect"]; i0, j0 = wood.ij(x0, y0); i1, j1 = wood.ij(x1, y1)
    i0, j0 = max(i0, 0), max(j0, 0); S = wood.S[i0:i1 + 1, j0:j1 + 1].astype(float)
    gy, gx = np.gradient(S, wood.res); az, el = math.radians(315), math.radians(40)
    sl = np.arctan(np.hypot(gx, gy)); asp = np.arctan2(-gx, gy)
    shade = np.sin(el) * np.cos(sl) + np.cos(el) * np.sin(sl) * np.cos(az - asp)
    rng = max(float(S.max() - S.min()), 1e-6); tint = (S - S.min()) / rng
    rgb = np.clip(np.stack([0.80 + 0.15 * tint, 0.66 + 0.12 * tint, 0.42 + 0.08 * tint], -1) * (0.45 + 0.65 * shade[..., None]), 0, 1)
    fig, ax = plt.subplots(figsize=(11, 11)); ax.imshow(rgb, origin="lower", extent=(wood.xs[j0], wood.xs[min(j1, len(wood.xs) - 1)], wood.ys[i0], wood.ys[min(i1, len(wood.ys) - 1)]))
    ax.set_title(title, color="black", fontsize=13); ax.tick_params(colors="black"); ax.set_xlabel("X (in, G54)", color="black"); ax.set_ylabel("Y (in, G54)", color="black")
    fig.tight_layout(); fig.savefig(path, dpi=120, facecolor="white"); plt.close(fig)
    np.savez_compressed(path[:-4] + "_wood.npz", z=S.astype(np.float32), x0=float(wood.xs[j0]), y0=float(wood.ys[i0]), res=wood.res)   # for the 3D viewer

if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 1 and args[0].endswith(".json"):
        rep = run_job(json.load(open(args[0]))); sys.exit(0 if rep["pass_all"] else 1)
    files = []
    for a in args: files += [os.path.join(a, f) for f in sorted(os.listdir(a)) if f.endswith(".nc")] if os.path.isdir(a) else [a]
    out = os.path.join(os.path.dirname(os.path.abspath(files[0])), "_cozycheck")
    rep = run_job(dict(name="files", out=out, programs=[dict(file=f) for f in files])); sys.exit(0 if rep["pass_all"] else 1)


# ===================================================================================================================== M4 additions
def same_side_initial(npz_path):
    """starting wood from an earlier program on the SAME side (its *_wood.npz): kept as it is, never flipped upside-down."""
    with np.load(npz_path) as d:
        return dict(z=d["z"].astype(np.float32), x0=float(d["x0"]), y0=float(d["y0"]), res=float(d["res"]))


def flip_initial(npz_path, rect, T, axis="x"):
    """side B's starting wood from side A's (CozyCheck's *_wood.npz): the blank turned over left-right (end over end about the front-back
    centre line). Where side A went through (below the blank bottom) there is AIR on side B (its bottom, -T); elsewhere the uncut bottom
    face is side B's top (0)."""
    with np.load(npz_path) as d:
        z, x0, y0, res = d["z"], float(d["x0"]), float(d["y0"]), float(d["res"])
    through = z <= -T + 1e-3
    B = np.where(through, -float(T), 0.0).astype(np.float32)
    bx0, by0, bx1, by1 = rect
    xs = x0 + np.arange(z.shape[1]) * res
    xm = (bx0 + bx1) - xs                                    # mirrored x of every column
    order = np.argsort(xm)
    return dict(z=B[:, order], x0=float(xm[order][0]), y0=y0, res=res)


def load_initial(spec):
    """resolve stock['initial_from']: same-side wood as it is (large-relief chaining), or flipped for side B (two-sided)."""
    if spec.get("same_side"):
        return same_side_initial(spec["npz"])
    return flip_initial(spec["npz"], spec["rect"], spec["T"], axis=spec.get("axis", "x"))


CUT_EPS = 1e-9          # RotaryWood.cut: a cell has settled when a step moves it less than this (in)
CUT_FP_STEPS = 12       # fixed-point steps tried first (most cuts settle in one or two)
CUT_BISECT = 44         # then bisection for the cells still moving: 44 halvings of the radius = under 1e-12 in; always ends


class RotaryWood:
    """the wood on the rotary: radius R[angle, x] (angle in degrees of the STOCK, 0 = up when A = 0)"""

    def __init__(self, dia, x0, x1, res_x=0.01, res_a=1.0, x_lo=None, x_hi=None, section=None):
        """section: None = a round blank of `dia`; {"square": side, "axis": [u, v] from a corner, "up_deg": the direction (in the square's
        u/v frame) that points UP at A = 0} = a square blank turning about an axis that need not be its middle"""
        self.res_x, self.res_a = res_x, res_a
        self.xs = np.arange(x_lo if x_lo is not None else x0 - 0.5, (x_hi if x_hi is not None else x1 + 0.5) + res_x / 2, res_x)
        self.angs = np.arange(0.0, 360.0, res_a)
        inside = (self.xs >= x0) & (self.xs <= x1)
        if section and ("square" in section or "rect" in section):
            # M4 (10-22 L13b): "rect": [w, h] - a glued-up block round an off-centre axis (a cabriole leg), as the square is
            from cozy.units import parse as _size
            sw, sh = (_size(section["square"]),) * 2 if "square" in section else (_size(v) for v in section["rect"])
            au, av = (_size(v) for v in section["axis"])
            up = float(section.get("up_deg", 45.0))
            th = np.radians(up + self.angs)
            du, dv = np.cos(th), np.sin(th)
            with np.errstate(divide="ignore", invalid="ignore"):
                tu = np.where(du > 1e-12, (sw - au) / du, np.where(du < -1e-12, -au / du, np.inf))
                tv = np.where(dv > 1e-12, (sh - av) / dv, np.where(dv < -1e-12, -av / dv, np.inf))
            r0 = np.minimum(tu, tv)
        else:
            r0 = np.full(len(self.angs), dia / 2.0)
        self.R = np.where(inside[None, :], r0[:, None], 0.0).astype(np.float64)

    def cut(self, x, a, z, prof, rmax):
        """the bit (profile prof, radius rmax) with its tip at height z above the centreline, at X x, with the stock turned to A a"""
        j0, j1 = np.searchsorted(self.xs, [x - rmax, x + rmax])
        if j1 <= j0:
            return
        dx = self.xs[j0:j1] - x
        phi = np.radians(((self.angs + a + 180.0) % 360.0) - 180.0)        # where each stock angle sits now (0 = straight up)
        rows = np.nonzero(np.abs(phi) < math.radians(80))[0]
        if not len(rows):
            return
        c, sn = np.cos(phi[rows])[:, None], np.abs(np.sin(phi[rows]))[:, None]
        R = self.R[rows, j0:j1]
        # the largest radius the bit leaves standing on each ray = where the ray ENTERS the bit (the bit is convex: a ray from the axis
        # is inside it over one interval, and wood above that interval's start is cut down to the start). g(r) is the radius the bit's
        # surface allows at the point r along the ray; the point is inside the bit exactly when g(r) < r. Solved until settled:
        # fixed-point steps from the wood down (monotone, never below the answer), then bisection for the cells still moving.
        # (11-11: six steps and stop left up to 0.0044 in standing over the bit near the axis - the QA leg, read as rapids into wood.)
        DX = np.broadcast_to(dx[None, :], R.shape)
        C, SN = np.broadcast_to(c, R.shape), np.broadcast_to(sn, R.shape)

        def g(r, m=None):
            if m is None:
                h = prof(np.sqrt(DX ** 2 + (r * SN) ** 2))
                return np.maximum(np.where(np.isfinite(h), (z + h) / C, np.inf), 0.0)
            h = prof(np.sqrt(DX[m] ** 2 + (r * SN[m]) ** 2))
            return np.maximum(np.where(np.isfinite(h), (z + h) / C[m], np.inf), 0.0)

        r = R.copy()
        moving = np.zeros(R.shape, bool)
        for _ in range(CUT_FP_STEPS):
            nxt = np.minimum(R, g(r))
            moving = (r - nxt) >= CUT_EPS
            r = nxt
            if not moving.any():
                break
        if moving.any():
            lo, hi = np.zeros(int(moving.sum())), r[moving].copy()        # g(0) >= 0: radius 0 is never inside the bit's bracket test
            for _ in range(CUT_BISECT):
                mid = 0.5 * (lo + hi)
                inside = g(mid, moving) < mid
                hi = np.where(inside, mid, hi)
                lo = np.where(inside, lo, mid)
            r[moving] = lo                                                # the highest radius known not to be inside the bit
        self.R[rows, j0:j1] = np.minimum(R, r)

    def over(self, x, a, z, prof, rmax):
        """how far the wood stands above the bit at this place (a rapid that hits wood)"""
        j0, j1 = np.searchsorted(self.xs, [x - rmax, x + rmax])
        if j1 <= j0:
            return 0.0
        dx = self.xs[j0:j1] - x
        phi = np.radians(((self.angs + a + 180.0) % 360.0) - 180.0)
        rows = np.nonzero(np.abs(phi) < math.radians(80))[0]
        R = self.R[rows, j0:j1]
        c, sn = np.cos(phi[rows])[:, None], np.abs(np.sin(phi[rows]))[:, None]
        h = prof(np.sqrt(dx[None, :] ** 2 + (R * sn) ** 2))
        ok = np.isfinite(h)
        if not ok.any():
            return 0.0
        return float(np.max(np.where(ok, R * c - (z + h), -1.0)))


ROTARY_LOAD_LIMIT = {1: 0.125}    # R2: T1 on the rotary may take its full 1/2 in width 1/4 in deep - the shop's proven rotary rough level (the
# T1B cabriole 10-17: cozy/vector/gadgets_ops.ROT_PINE) and Joe's 10-13 allowance in run_job above ("T1 1/4 deep along the grain"; every rotary
# pass runs along X). The flat 0.12 (0.5 x 0.24) is the other choice: Joe's to make (R2b runs its tests at both; a job may pass its own
# "load_limit" table to run_rotary, as run_job's per-job override, without changing this one).
LOAD_TOL_IN2 = 0.0001   # R2b: the measuring allowance. A cut AT a bit's limit is a cut the limit allows; a measured load is refused when it is over
# the limit by more than this. The section below is exact polygon geometry - nothing lost on a flat bit; a curved bit drawn with ~120
# points across (closest at a ball's steep sides, even across its tip), which reads up to 0.00001 sq in LOW for the 1/4 ball, 0.00003
# for the 1/2 ball and 0.00004 for the tapered balls T8 / T9 (where the ball meets the cone). The allowance covers that twice over; it
# is 0.08 % of T1's limit, 0.16 % of a 1/4 bit's, 0.5 % of T8's and 0.8 % of T9's.
PLUNGE_STEEP_DEG = 60.0   # R2b: a feed move that drops Z steeper than this from the horizontal (X travel and the arc the table turns, at the tip)
# is judged as a plunge, not as a cut along: its bit's end, not its side, is doing the cutting. (A straight plunge is 90.)
TURN_HAIR = 20.0   # R3 follow-up: a feed move that turns the table while X and Z together move less than the bit's radius AND less than
# 1/20 of the arc the tip turns through is a TABLE TURN with a hair of travel - tested as a turn (R3) as well as cut. A twist moves X with
# A on purpose: its X travel is a real part of the arc (a helix steeper than 87 deg would be needed to look like a turn).


def is_turn(dx, dz, da, tip_r, rmax):
    """R3 + its follow-up (11-17): is this feed move a table turn? A moves, and X and Z stand still - or move a hair (see TURN_HAIR)"""
    if abs(da) < 1e-9:
        return False
    L = math.hypot(dx, dz)
    return L < 1e-9 or (L < rmax and L * TURN_HAIR < math.radians(abs(da)) * max(tip_r, 0.0))


class RotarySection:
    """R2b (11-17, the independent check of R2: the load read one radius per ray from RotaryWood and took a thin ridge two passes left
    standing for a full column - 0.1435 sq in where the pass takes 0.126): the wood on the rotary as EXACT cross-sections, one polygon per
    X column of RotaryWood's grid, in the stock's own frame (stock angle th at radius r = (r cos th, r sin th)). Every feed move takes off
    exactly what the bit sweeps there: in the bit's frame (h up its axis, y across it; table at A: h = r cos(th + A), y = r sin(th + A)), the
    bit at X offset dx removes {|y| <= its width there, h >= tip + profile(sqrt(dx^2 + y^2))} - everything above its cutting surface, as
    RotaryWood.cut does - but here a cut can leave wood on BOTH sides of it along a ray (a ridge, an overhang), which one radius per ray
    cannot hold. Columns with the same history share one polygon, so a long pass at one level costs one polygon operation, not one per
    column. Used only to MEASURE (bit load, plunges): RotaryWood still decides everything it decided before.
    Where it starts: the raw blank (round or block) exactly; or an earlier program's sections saved in its rotary_wood.npz; or, from an
    older rotary_wood.npz with no sections, RotaryWood's one radius per ray (said in the report: start_exact False)."""

    NY = 61                                               # points across the bit for a curved cut edge (a flat at one depth is 4 points),
    ACROSS = np.sin(np.linspace(-np.pi / 2, np.pi / 2, NY))   # spaced as a ball's edge needs them: closest where its side is steep
    FINE = np.unique(np.r_[ACROSS, np.linspace(-1.0, 1.0, NY)])  # to MEASURE: also even across (a tapered ball's small tip)

    def __init__(self, wood, ro, initial=None):
        import shapely
        self.sh = shapely
        self.xs, self.res_x = wood.xs, wood.res_x
        self.hbig = float(max(wood.R.max(), ro.get("dia", 0.0) / 2.0)) + 2.0
        self.geo, self.rad, self.ids, self.memo = [], [], np.zeros(len(self.xs), np.int64), {}
        self.start_exact = True
        z0 = np.load(initial) if initial else None
        if z0 is not None and "sec_buf" in z0.files and len(z0["sec_ids"]) == len(self.xs):
            buf, off = z0["sec_buf"].tobytes(), z0["sec_off"]
            for g in shapely.from_wkb([buf[off[i]:off[i + 1]] for i in range(len(off) - 1)]):
                self._new(g)
            self.ids = z0["sec_ids"].astype(np.int64)
            return
        if z0 is not None:                                   # an older wood file: RotaryWood's one radius per ray, column by column
            self.start_exact = False
            th = np.radians(wood.angs)
            seen = {}
            for j in range(len(self.xs)):
                col = wood.R[:, j]
                k = col.tobytes()
                if k not in seen:
                    seen[k] = self._new(shapely.make_valid(shapely.Polygon(np.c_[col * np.cos(th), col * np.sin(th)])) if col.max() > 0
                                        else shapely.Polygon())
                self.ids[j] = seen[k]
            return
        sec = ro.get("section")
        if sec and ("square" in sec or "rect" in sec):
            from cozy.units import parse as _size
            sw, sh_ = (_size(sec["square"]),) * 2 if "square" in sec else (_size(v) for v in sec["rect"])
            au, av = (_size(v) for v in sec["axis"])
            up = math.radians(float(sec.get("up_deg", 45.0)))     # RotaryWood: stock angle th looks along up + th in the section's u / v frame
            uv = np.array([(-au, -av), (sw - au, -av), (sw - au, sh_ - av), (-au, sh_ - av)])
            c, s = math.cos(-up), math.sin(-up)
            blank = shapely.Polygon(np.c_[uv[:, 0] * c - uv[:, 1] * s, uv[:, 0] * s + uv[:, 1] * c])
        else:
            blank = shapely.Point(0.0, 0.0).buffer(float(ro["dia"]) / 2.0, quad_segs=512)
        b, e = self._new(blank), self._new(shapely.Polygon())
        self.ids[:] = np.where(wood.R.max(axis=0) > 0, b, e)

    def _new(self, g):
        self.geo.append(g)
        c = self.sh.get_coordinates(g)
        self.rad.append(float(np.sqrt((c * c).sum(axis=1)).max()) if len(c) else 0.0)    # the farthest wood from the turning line
        return len(self.geo) - 1

    def save(self):
        """the sections as arrays np.savez can hold without pickling: (sec_ids, sec_off, sec_buf)"""
        used = np.unique(self.ids)
        remap = {int(u): i for i, u in enumerate(used)}
        blobs = [self.sh.to_wkb(self.geo[int(u)]) for u in used]
        off = np.r_[0, np.cumsum([len(b) for b in blobs])].astype(np.int64)
        return dict(sec_ids=np.array([remap[int(i)] for i in self.ids], np.int64), sec_off=off,
                    sec_buf=np.frombuffer(b"".join(blobs), np.uint8))

    # ---------------------------------------------------------------- the bit's region, in the bit's frame, then turned into the stock's
    @staticmethod
    def _to_stock(h, y, a):
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        return h * ca + y * sa, -h * sa + y * ca

    def _region(self, y, lo, hi, a):
        """the polygon {y in the samples, lo(y) <= h <= hi(y)} (lo, hi sampled at y, in order) turned to table angle a"""
        h = np.concatenate([lo, hi[::-1]])
        yy = np.concatenate([y, y[::-1]])
        X, Y = self._to_stock(h, yy, a)
        return self.sh.Polygon(np.column_stack([X, Y]))

    def _above(self, y, lo, a):
        """TASK_012: the region {lo(y) <= h} closed ABOVE every point of its own floor. The top was the fixed hbig (the wood's farthest
        radius + 2 in), but a tapered ball's cone stands far higher at the edge of its measuring width (T8 3.58 deg: 2.26 in up at
        |y| = 0.2): its floor crossed the top, the ring crossed itself, and shapely's area of that bow-tie read a 1/32 in pass on a 3 in
        column as 0.0538 sq in (the wood really in its way: 0.0024). No wood stands above hbig, so a higher top changes nothing else."""
        return self._region(y, lo, np.full(len(y), max(self.hbig, float(np.max(lo)) + 0.01)), a)

    @staticmethod
    def _flat(prof, rmax):
        return bool(np.all(prof(np.linspace(0.0, rmax, 64)) == 0.0))

    def _floor(self, xj, segs, prof, rmax, flat):
        """per column xj (n,), the lowest the bit's surface reached across it over the segments (all at one table angle):
        returns W (n,) the half width reached, Y (n, NY) the sample points across, F (n, NY) the floor there (inf: not reached)"""
        n = len(xj)
        d = np.full(n, np.inf)
        for xa, za, xb, zb in segs:
            d = np.minimum(d, np.maximum.reduce([np.zeros(n), min(xa, xb) - xj, xj - max(xa, xb)]))
        W = np.sqrt(np.clip(rmax * rmax - d * d, 0.0, None))
        u = self.ACROSS
        Y = W[:, None] * u[None, :]
        F = np.full(Y.shape, np.inf)
        S = np.sqrt(np.clip(rmax * rmax - Y * Y, 0.0, None))
        for xa, za, xb, zb in segs:
            if xa > xb:
                xa, za, xb, zb = xb, zb, xa, za
            c0, c1 = np.searchsorted(xj, [xa - rmax, xb + rmax])       # only the columns this piece reaches
            if c1 <= c0:
                continue
            X, Yc, s = xj[c0:c1, None], Y[c0:c1], S[c0:c1]
            lo, hi = np.maximum(xa, X - s), np.minimum(xb, X + s)
            ok = lo <= hi + 1e-12
            hi = np.maximum(hi, lo)
            m = (zb - za) / (xb - xa) if xb - xa > 1e-12 else None

            def f(x):
                z_ = za + m * (x - xa) if m is not None else min(za, zb)
                return z_ + prof(np.minimum(np.sqrt((x - X) ** 2 + Yc * Yc), rmax))
            if flat:                                          # z is straight along the piece and the bit flat: the ends of the reach
                v = np.minimum(f(lo), f(hi))
            elif m is None or abs(m) < 1e-12:                 # one depth: the nearest point of the piece is the lowest
                v = f(np.clip(X, lo, hi))
            else:                                             # a curved bit on a slope: sampled, then narrowed round the best sample
                t = np.linspace(0.0, 1.0, 9)
                cand = np.concatenate([lo[..., None] + (hi - lo)[..., None] * t, np.clip(X, lo, hi)[..., None]], axis=-1)
                vals = np.stack([f(cand[..., i]) for i in range(cand.shape[-1])], axis=-1)
                k = np.argmin(vals, axis=-1)
                v = np.take_along_axis(vals, k[..., None], -1)[..., 0]
                xb_ = np.take_along_axis(cand, k[..., None], -1)[..., 0]
                step = (hi - lo) / 8.0
                a_, b_ = np.maximum(lo, xb_ - step), np.minimum(hi, xb_ + step)
                for _ in range(16):                            # golden-section: the surface is convex along x for every rotary bit
                    m1, m2 = a_ + 0.382 * (b_ - a_), a_ + 0.618 * (b_ - a_)
                    left = f(m1) < f(m2)
                    b_ = np.where(left, m2, b_)
                    a_ = np.where(left, a_, m1)
                v = np.minimum(v, f(0.5 * (a_ + b_)))
            F[c0:c1] = np.where(ok, np.minimum(F[c0:c1], v), F[c0:c1])
        return W, Y, F

    def cut(self, a, segs, prof, rmax):
        """take off what the bit sweeps along segs = [(x0, z0, x1, z1), ...] at table angle a (the moves of one pass, or one move)"""
        if not segs:
            return
        x_lo = min(min(s[0], s[2]) for s in segs) - rmax
        x_hi = max(max(s[0], s[2]) for s in segs) + rmax
        j0, j1 = np.searchsorted(self.xs, [x_lo, x_hi])
        if j1 <= j0:
            return
        js = np.arange(j0, j1)
        if min(min(sg[1], sg[3]) for sg in segs) >= max(self.rad[int(i)] for i in np.unique(self.ids[js])):
            return                                             # all in the air
        W, Y, F = self._floor(self.xs[js], segs, prof, rmax, self._flat(prof, rmax))
        fmin = np.where(np.isfinite(F), F, np.inf).min(axis=1)
        rad = np.array([self.rad[int(i)] for i in self.ids[js]])
        keep = fmin < rad - 1e-12                              # every point the bit sweeps is at least its floor from the line: none past the wood
        js, W, Y, F = js[keep], W[keep], Y[keep], F[keep]
        if not len(js):
            return
        todo, ka = {}, round(float(a) % 360.0, 6)
        for i, j in enumerate(js):
            fin = np.isfinite(F[i])
            key = (int(self.ids[j]), ka, np.round(Y[i][fin], 9).tobytes(), np.round(F[i][fin], 9).tobytes())
            todo.setdefault(key, []).append((j, i))
        keys = [k for k in todo if k not in self.memo]
        if keys:
            cuts = []
            for k in keys:
                j, i = todo[k][0]
                fin = np.isfinite(F[i])
                y, lo = Y[i][fin], F[i][fin]
                if np.ptp(lo) < 1e-12:                         # one depth across: four corners
                    y, lo = np.array([y[0], y[-1]]), np.array([lo[0], lo[0]])
                cuts.append(self._above(y, lo, a))
            res = self.sh.difference(np.array([self.geo[k[0]] for k in keys], dtype=object), np.array(cuts, dtype=object))
            for k, g in zip(keys, res):
                self.memo[k] = k[0] if abs(self.sh.area(g) - self.sh.area(self.geo[k[0]])) < 1e-12 else self._new(g)
        for k, lst in todo.items():
            for j, _ in lst:
                self.ids[j] = self.memo[k]

    def col(self, x):
        return int(np.clip(np.searchsorted(self.xs, x - self.res_x / 2.0), 0, len(self.xs) - 1))

    def sections(self, places, prof, rmax):
        """for each place (x, a, z): the cross-section (sq in) of the wood standing in the bit's way there - the wood in the plane square
        to X at that column inside {|y| <= rmax, h >= z + profile(|y|)} - and how high that wood stands over the tip"""
        y = rmax * self.FINE
        lo0 = prof(np.abs(y))
        flat = self._flat(prof, rmax)
        out, top, memo = np.zeros(len(places)), np.zeros(len(places)), {}
        todo = {}
        for k, (x, a, z) in enumerate(places):
            key = (int(self.ids[self.col(x)]), round(float(a) % 360.0, 6), round(float(z), 9))
            if z < self.rad[key[0]] - 1e-12:                    # (a tip past the farthest wood meets none)
                todo.setdefault(key, []).append(k)
        keys = list(todo)
        if not keys:
            return out, top
        G = np.array([self.geo[k[0]] for k in keys], dtype=object)
        B = np.array([self._above(np.array([-rmax, rmax]) if flat else y, np.full(2, k[2]) if flat else k[2] + lo0, k[1])
                      for k in keys], dtype=object)
        I = self.sh.intersection(G, B)
        A = self.sh.area(I)
        for k, g, ar in zip(keys, I, A):
            hmax = 0.0
            if ar > 0:
                c = self.sh.get_coordinates(g)
                ca, sa = math.cos(math.radians(k[1])), math.sin(math.radians(k[1]))
                hmax = float(np.max(c[:, 0] * ca - c[:, 1] * sa)) - k[2]
            for i in todo[k]:
                out[i], top[i] = ar, hmax
        return out, top

    def plunge(self, x, a, z_end, z_start, prof, rmax):
        """a plunge ending with the tip at (x, a, z_end), begun at z_start: (how deep the wood stands over the bit's end within 0.9 of its
        radius - the rapid check's rule, the flat check's plunge depth; the wood it meets, cu in; that as a part of what the same bit
        would take plunging that deep into solid wood)"""
        j0, j1 = np.searchsorted(self.xs, [x - rmax, x + rmax])
        dep, met, solid, bands = 0.0, 0.0, 0.0, []
        u = self.FINE
        for j in range(j0, j1):
            dx = float(self.xs[j] - x)
            w = math.sqrt(max(rmax * rmax - dx * dx, 0.0))
            if w <= 1e-9:
                continue
            g = self.geo[int(self.ids[j])]
            y = w * u
            lo = z_end + prof(np.minimum(np.sqrt(dx * dx + y * y), rmax))
            bands.append((j, dx, w, y, lo))
            met += self.sh.area(self.sh.intersection(g, self._region(y, lo, np.maximum(lo, z_start + (lo - z_end)), a))) * self.res_x
            w9 = math.sqrt(max((0.9 * rmax) ** 2 - dx * dx, 0.0))
            if w9 > 1e-9 and not self.sh.is_empty(g):
                y9 = w9 * u
                lo9 = z_end + prof(np.minimum(np.sqrt(dx * dx + y9 * y9), rmax))
                I = self.sh.intersection(g, self._above(y9, lo9, a))
                if not self.sh.is_empty(I):
                    c = self.sh.get_coordinates(self.sh.segmentize(I, 0.002))
                    if not len(c):
                        continue
                    ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
                    hh, yy = c[:, 0] * ca - c[:, 1] * sa, c[:, 0] * sa + c[:, 1] * ca
                    dep = max(dep, float(np.max(hh - z_end - prof(np.minimum(np.sqrt(dx * dx + yy * yy), rmax)))))
        for j, dx, w, y, lo in bands:
            solid += self.sh.area(self._region(y, lo, np.maximum(lo, z_end + dep), a)) * self.res_x
        return dep, met, (met / solid if solid > 1e-12 else 0.0)


class RotaryLoad:
    """R2 (11-17, the Queen Anne leg: the Detail Finish slotted a mortise 25/32 in deep, the full width of the 1/4 in ball, in one pass
    and no rotary check looked) and R2b (11-17, the independent check of R2): the FLAT check's bit-load and plunge rule (Wood.flush /
    run_job above) on the rotary, with the same per-bit limits (LOAD_LIMIT, PECK_MAX), measured on RotarySection's exact wood.
      LOAD   = the cross-section of wood a cutting pass takes (sq in), read at every place the tip goes: the wood AS IT STOOD BEFORE THE
               PASS in the plane square to X at that place, inside the bit's own shape swept up its axis ({|y| <= radius, h >= tip +
               profile}) - then averaged over one bit width of travel along X, as the flat check's window does. A pass = the feed moves
               along X between two rapids / table turns / plunges / reversals along X. A pass FAILS the program when its load is over
               the bit's limit by more than LOAD_TOL_IN2: a cut AT the limit is the cut the limit allows (the 1/2 in bit full width 1/4 in
               deep on a flat face is 0.125 sq in, the limit itself), and the allowance covers the measure's own error twice over.
               The limit is the flat LOAD_LIMIT, but for the bits in ROTARY_LOAD_LIMIT above, or the job's own "load_limit" table.
      PLUNGE = a feed move that goes DOWN with no travel, or steeper than PLUNGE_STEEP_DEG (X travel and the arc the table turns at the
               tip, together), and every such move after it with no travel between (a plunge written in steps, a dip while only the
               table turns) - one plunge, until a rapid, a move with travel, or a lift back to where it began. Its depth = how far the
               wood standing BEFORE it is above the bit's end where it ends, within 0.9 of the bit's radius (the rapid check's rule). Over
               PECK_MAX + 0.005 it is counted and written into the program's WARNINGS - NOT a failure: the engine's own rotary rough
               plunges at a block's corners and beside the part's uncut ends on every job, and an existing test (tests/test_rotary3d.py,
               the block and the steep wall) asserts that such a rough passes this check; failing them waits for the Rough to be made
               another way (card R5, proposed). Each warning says how much wood the plunge meets: cu in, and as a part of what the bit
               would take plunging that deep into solid wood, so a sliver does not read like a plunge into solid wood.
    Nothing here changes the wood RotaryWood keeps or how a program is generated."""

    def __init__(self, sec, wood, tool, prof, rmax, limits=None):
        self.sec, self.w, self.tool, self.prof, self.rmax = sec, wood, tool, prof, rmax
        lim = dict(limits or {})
        self.lim = lim.get(tool, ROTARY_LOAD_LIMIT.get(tool, LOAD_LIMIT.get(tool)))      # None: no limit on file - REFUSED (fails), not invented
        # R2c-1 (11-17): the plunge limit from CozyCheck's table, else the bit library's (tool_shape returns before reading it for the
        # catalog bits: T10's 0.0 - the dovetail must never go straight down into wood, it cuts with its side - was never read), else
        # NONE: no silent 0.3 - the plunges are then reported, not judged
        try:
            from ..vector import bits as VB
            lib = VB.PECK_MAX.get(tool)
        except ImportError:
            lib = None
        self.peck = PECK_MAX[tool] if tool in PECK_MAX else lib
        self.segs, self.pts, self.dir, self.chain = [], [], 0.0, None
        self.max, self.peak, self.at, self.first, self.passes, self.points, self.plunges = 0.0, 0.0, None, None, 0, 0, []

    TWIST_PIECE_DEG = 2.0                                  # a twist's cut kept in pieces of at most this much table turn (_split)

    def _split(self, px, pa, pz, x, a, z):
        """a move as pieces at one table angle each: [(a, (x0, z0, x1, z1))]. A table turn (X and Z still): 1/4 degree pieces and its
        end. A move that travels along X while the table turns (a twist): pieces of at most TWIST_PIECE_DEG, each at its middle angle
        (in 1/4 degree pieces the spiral test's 4000-line twist was still being checked after 50 minutes; so: 138 s, the first drafts 56 s)"""
        da = a - pa
        if abs(da) < 1e-9:
            return [(a, (px, pz, x, z))]
        if abs(x - px) > 1e-9:
            n = max(1, int(math.ceil(abs(da) / self.TWIST_PIECE_DEG)))
            t = np.linspace(0.0, 1.0, n + 1)
            X, Z = px + (x - px) * t, pz + (z - pz) * t
            return [(pa + da * (t[i] + t[i + 1]) / 2.0, (X[i], Z[i], X[i + 1], Z[i + 1])) for i in range(n)]
        n = max(1, int(math.ceil(abs(da) / 0.25)))
        t = np.linspace(0.0, 1.0, n + 1)
        X, Z, A = px + (x - px) * t, pz + (z - pz) * t, pa + da * t
        return [(A[i], (X[i], Z[i], X[i + 1], Z[i + 1])) for i in range(n)] + [(A[n], (X[n], Z[n], X[n], Z[n]))]

    def _apply(self, segs):
        by = {}
        for a, s in segs:
            by.setdefault(round(float(a), 6), []).append(s)
        for a, ss in by.items():
            self.sec.cut(a, ss, self.prof, self.rmax)

    def feed(self, px, pa, pz, x, a, z, ln):
        dx, dz, da = x - px, z - pz, a - pa
        arc = abs(da) * math.pi / 180.0 * max(0.5 * (pz + z), 0.0)
        horiz = math.hypot(dx, arc)
        segs = self._split(px, pa, pz, x, a, z)
        if (abs(dx) < 1e-9 and abs(dz) < 1e-9) or is_turn(dx, dz, da, min(pz, z), self.rmax):   # a table turn (R3 tests it): no pass's
            self.close()
            self._apply(segs)
            return
        if dz < -1e-9 and (horiz < 1e-9 or math.degrees(math.atan2(-dz, horiz)) > PLUNGE_STEEP_DEG):
            self.close_pass()                                  # a plunge (or the next step of one)
            if self.chain is None:
                self.chain = dict(segs=[], z0=pz, deep=(x, a, z, ln), lines=[])
            self.chain["segs"] += segs
            self.chain["lines"].append(ln)
            if z < self.chain["deep"][2]:
                self.chain["deep"] = (x, a, z, ln)
            return
        if abs(dx) < 1e-9 and abs(da) < 1e-9:                 # up (or nowhere) where it stands
            if self.chain is not None:
                if z >= self.chain["z0"] - 1e-9:               # back to where the plunge began: a peck that clears, the plunge ends
                    self.close_chain()
                    self._apply(segs)
                else:
                    self.chain["segs"] += segs
            elif self.pts or self.segs:
                self.segs += segs
            else:
                self._apply(segs)
            return
        self.close_chain()
        if abs(dx) < 1e-9:                                     # X still, the table turning with Z: in the pass, no place of its own (R2)
            self.segs += segs
            return
        if dx * self.dir < 0:                                  # a reversal starts a new pass (the flat rule)
            self.close_pass()
        self.dir = dx
        self.segs += segs
        L = math.hypot(dx, dz)
        n = max(1, int(max(L / (self.w.res_x * 0.5), abs(da) / (self.w.res_a * 0.5))))
        for s_ in np.linspace(0, 1, n + 1)[1:]:
            self.pts.append((px + dx * s_, pa + da * s_, pz + dz * s_, ln))

    def close(self):
        self.close_chain()
        self.close_pass()

    def close_chain(self):
        ch, self.chain = self.chain, None
        if ch is None:
            return
        x, a, z, ln = ch["deep"]
        dep, met, part = self.sec.plunge(x, a, z, ch["z0"], self.prof, self.rmax)
        if dep > (0.0 if self.peck is None else self.peck) + 0.005:            # (no limit on file: every plunge into wood is reported)
            self.plunges.append(dict(line=ln, deep_in=round(float(dep), 4), x=round(float(x), 3), a=round(float(a), 3),
                                     wood_in3=round(float(met), 4), of_solid_pct=round(100.0 * float(part), 1), moves=len(ch["lines"])))
        self._apply(ch["segs"])

    def close_pass(self):
        pts, segs = self.pts, self.segs
        self.pts, self.segs, self.dir = [], [], 0.0
        if pts:
            X, A, Z = (np.array([p[i] for p in pts]) for i in (0, 1, 2))
            sect, top = self.sec.sections(list(zip(X, A, Z)), self.prof, self.rmax)
            o = np.argsort(X, kind="stable")                   # averaged over one bit width of travel along X (the flat check's window)
            cs = np.r_[0.0, np.cumsum(sect[o])]
            i0, i1 = np.searchsorted(X[o], X[o] - self.rmax, "left"), np.searchsorted(X[o], X[o] + self.rmax, "right")
            load = np.empty(len(X))
            load[o] = (cs[i1] - cs[i0]) / np.maximum(i1 - i0, 1)
            k = int(np.argmax(load))
            self.peak = max(self.peak, float(sect.max()))
            if load[k] > self.max:
                x, a, z, ln = pts[k]
                self.max = float(load[k])
                self.at = dict(line=ln, x=round(float(x), 3), a=round(float(a), 3), tip_r=round(float(z), 4), wood_over_tip_in=round(float(top[k]), 4),
                               section_here_in2=round(float(sect[k]), 4))
            if self.lim is not None:
                over = load > self.lim + LOAD_TOL_IN2
                if over.any():
                    self.passes += 1
                    self.points += int(over.sum())
                    if self.first is None:
                        q = int(np.argmax(over))
                        self.first = dict(line=pts[q][3], x=round(float(pts[q][0]), 3), a=round(float(pts[q][1]), 3), load_in2=round(float(load[q]), 4))
        self._apply(segs)

    def fails(self):
        from cozy.units import frac
        out = []
        if self.lim is None:                                                     # R2c-1: no limit in any table - refused, not "measured"
            out.append(f"T{self.tool}: no bit-load limit on file for the rotary check - the load was not checked (it reads up to "
                       f"{round(self.max, 4)} sq in; no limit is made up for it)")
        if self.passes:
            m = self.at
            out.append(f"T{self.tool} OVERLOADED: {self.passes} pass(es) take a bigger cross-section of wood than this bit's limit of {self.lim} sq in "
                       f"({self.points} places over it by more than the {LOAD_TOL_IN2} sq in measuring allowance; a cut AT the limit passes) - "
                       f"the most {round(self.max, 4)} sq in at line {m['line']} (X {m['x']:.3f}, A {m['a']:.3f}, tip "
                       f"{m['tip_r']:.4f} from the centreline), where the wood stood {m['wood_over_tip_in']:.3f} in ({frac(m['wood_over_tip_in'])}) over "
                       f"the tip; first over the limit at line {self.first['line']} ({self.first['load_in2']} sq in at X {self.first['x']:.3f})")
        return out

    def warns(self):
        from cozy.units import frac
        if not self.plunges:
            return []
        p, w = self.plunges[0], max(self.plunges, key=lambda q: q["deep_in"])
        m = max(self.plunges, key=lambda q: q["of_solid_pct"])
        say = lambda q: (f"line {q['line']}: {q['deep_in']:.3f} in ({frac(q['deep_in'])}) deep at X {q['x']:.3f}, A {q['a']:.3f}, meeting "
                         f"{q['wood_in3']:.4f} cu in of wood = {q['of_solid_pct']:.0f} % of what T{self.tool} would take plunging that deep into solid wood")
        how = "(straight down, steeper than %g deg, or in steps with no travel between)" % PLUNGE_STEEP_DEG
        rest = f" - first at {say(p)}; the deepest at {say(w)}; the most wood at {say(m)}"
        if self.peck is None:                                                    # R2c-1: no limit on file - said, not judged
            return [f"WARNING, not refused: no plunge limit on file for T{self.tool}, plunge depths reported, not judged: {len(self.plunges)} "
                    f"plunge(s) into wood {how}{rest}"]
        zero = " - this bit must not go straight down into wood at all (its plunge limit on file is 0.0)" if self.peck <= 0 else ""
        return [f"WARNING, not refused: {len(self.plunges)} plunge(s) deeper into wood than T{self.tool}'s limit of {self.peck} in ({frac(self.peck)}) "
                f"{how}{zero}{rest}"]


def bits_named(path):
    """R2d (11-17, the outside check of R2c-1: "M6 T4", "M06T04", or T4 and M6 on lines apart were not seen as a bit change, and a 1/8 in
    T4 cut passed judged as the 1/2 in T1): EVERY bit a program names - every T word in its code, in any order, padding, spacing, case,
    on its own line or not, comments left out - as [(line, bit)]. The ONE answer to "which bit" for the rotary check."""
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, raw in enumerate(fh.read().splitlines(), 1):
            for m in re.finditer(r"T\s*(\d+)", re.sub(r"\([^)]*\)", "", raw).upper()):
                out.append((n, int(m.group(1))))
    return out


def job_limits(table):
    """R2d: a job's own "load_limit" table, read the way a JSON file gives it (string keys as well as numbers): ({bit: limit}, refusals).
    A key that is not a bit number is refused in words; so is a figure above the engine's own for that bit - a job may only TIGHTEN a
    limit (a bit with no limit on file may be given one by the job: that is the job's figure, not a raise)."""
    own, bad = {}, []
    for k, v in (table or {}).items():
        try:
            t = int(str(k).strip().upper().lstrip("T"))
        except ValueError:
            bad.append(f"the job's own load_limit table names {k!r}, which is not a bit number - the table was not used")
            continue
        engine = ROTARY_LOAD_LIMIT.get(t, LOAD_LIMIT.get(t))
        if v is not None and engine is not None and float(v) > engine + 1e-12:
            bad.append(f"the job's own load_limit table RAISES T{t} to {v} sq in above the engine's {engine}: a job may only tighten a limit - "
                       f"refused")
            continue
        own[t] = None if v is None else float(v)
    return own, bad


def run_rotary(job):
    """job: name, out, rotary = {dia, x0, x1, core_r (the smallest radius any cut may reach), res_x, res_a}, design = optional
    {r (n_angles x n_x radii), xs, angs} the finished part, tol; programs = [{file}]. Same report shape as run_job.
    met = optional rotary_wood.npz: the wood the OPS BEFORE this one left (TASK_004, 11-22 TT14C: a Twist after a Turned Profile). The
    design is this op's alone - a twist's is the round it is cut into - so where an earlier op already took the wood below it, that
    is not this program's gouge: the design is read no higher than the wood this op met. Every cut of its own below that is still
    a gouge, by all it took. (The earlier op's wood was judged against its own design, by its own check.)"""
    t_start = time.time(); out = job["out"]; os.makedirs(out, exist_ok=True)
    ro = job["rotary"]
    wood = RotaryWood(ro.get("dia", 0.0), ro["x0"], ro["x1"], ro.get("res_x", 0.01), ro.get("res_a", 1.0), section=ro.get("section"))
    met = None
    if job.get("met"):
        met = np.load(job["met"])["R"].astype(np.float64)
        if met.shape != wood.R.shape:                  # refused, not passed over: an unread wood would bring the false gouge back
            raise ValueError(f"the wood this op met {job['met']} is on another grid {met.shape} - not {wood.R.shape}")
    if ro.get("initial"):                              # M4 (10-22 L13b): start from the wood an earlier program left (its rotary_wood.npz) -
        z0 = np.load(ro["initial"])                    # each program re-simulated every one before it, from the raw blank, twice
        if z0["R"].shape != wood.R.shape:
            raise ValueError(f"the earlier wood {ro['initial']} is on another grid {z0['R'].shape} - not {wood.R.shape}")
        wood.R = z0["R"].astype(np.float64)
    rep = dict(job=job["name"], rotary=True, programs=[], pass_all=True)
    keep = job.get("keepouts", [])                                                    # W428: clamp / screw-head keep-outs on the rotary
    own_limits, limit_refusals = job_limits(job.get("load_limit"))                    # R2d: string keys read; raises refused
    sec = None                                         # R2b: the exact sections (made at the first program with a bit)
    for pj in job["programs"]:
        path = pj["file"]; name = os.path.basename(path); P = parse(path)
        fails = [x for x in P["issues"] if "arc" not in x and "motion with no" not in x] + limit_refusals
        named_ = bits_named(path)                                                    # R2d: every T word, every spelling
        bits_ = sorted({t for _, t in named_})
        if len(bits_) == 1 and P["tool"] != bits_[0]:                                # a spelling parse() does not read: the program's ONE bit
            P["tool"] = bits_[0]
        if len(bits_) > 1:
            fails.append(f"more than one bit in one program ({', '.join('T%d' % t for t in bits_)}): the rotary check judges ONE bit per program "
                         f"- it would judge every move with T{P['tool']}'s shape and limit, which is not true of the others: write one program per bit")
        r = dict(program=name, tool=P["tool"], offset=P["offset"])
        f_, rmax = tool_shape(P["tool"]) if P["tool"] is not None else (None, 0)
        crashes, floor_hits, keep_hits = [], 0, {}
        turns, n_turns, low_turns, low_r = [], 0, 0, None                                    # R3: table turns, tested like rapids
        prev = None; tprog = 0.0
        if P["tool"] is not None and sec is None:
            sec = RotarySection(wood, ro, ro.get("initial"))
        LD = RotaryLoad(sec, wood, P["tool"], f_, rmax, own_limits) if P["tool"] is not None else None   # R2 / R2b: bit load + plunges
        for (k, x, y, z, f, ln), (a, inv) in zip(P["moves"], P["amoves"]):
            if None in (x, z):
                prev = (x, z, a); continue
            if prev is not None and None not in prev:
                px, pz, pa = prev
                L = math.hypot(x - px, z - pz); da = abs(a - pa)
                if k == 1:
                    tprog += (1.0 / f) if (inv and f > 0) else (L + da * math.radians(1) * float(wood.R.max())) / max(f, 1.0)
                    n = max(1, int(max(L / (wood.res_x * 0.5), da / (wood.res_a * 0.5))))
                    if LD is not None: LD.feed(px, pa, pz, x, a, z, ln)                     # R2b: a pass, a plunge, a turn (RotaryLoad.feed)
                    if is_turn(x - px, z - pz, a - pa, min(pz, z), rmax):                    # (R3 follow-up: or a turn with a hair of X / Z)
                        # R3 (11-17, the Queen Anne leg): a TABLE TURN (A moves, X and Z still) is written as a feed move ("G93 G1 A..")
                        # and was only ever cut into the wood, so a turn through standing wood read as a cut. It is tested as a rapid
                        # is: the bit (0.9 of its radius along X) against the wood standing when the turn starts, every half step of
                        # the angle grid all the way round, counted over 0.003. The wood it sweeps is still taken off below.
                        n_turns += 1; low_r = min(pz, z) if low_r is None else min(low_r, pz, z)
                        if min(pz, z) < float(wood.R.max()) + 0.01:
                            low_turns += 1
                            o = max(wood.over(px + (x - px) * s_, pa + (a - pa) * s_, pz + (z - pz) * s_, f_, rmax * 0.9) for s_ in np.linspace(0, 1, n + 1))
                            if o > 0.003:
                                turns.append(dict(line=ln, into_wood_in=round(o, 4), x=round(px, 3), tip_r=round(pz, 4), a_from=round(pa, 4), a_to=round(a, 4)))
                    for s_ in np.linspace(0, 1, n + 1)[1:]:
                        xx, zz, aa = px + (x - px) * s_, pz + (z - pz) * s_, pa + (a - pa) * s_
                        wood.cut(xx, aa, zz, f_, rmax)
                        if zz < ro.get("core_r", 0.0) - 1e-6:
                            floor_hits += 1
                        for kk in keep:
                            if kk.get("type") == "circle":
                                inside_k = abs(xx - float(kk["x"])) < float(kk["r"]) + rmax
                            else:
                                inside_k = (xx > float(kk["rect"][0]) - rmax) and (xx < float(kk["rect"][2]) + rmax)
                            if inside_k and zz < float(kk["floor"]):
                                kn = kk.get("name", "keep-out")
                                keep_hits[kn] = keep_hits.get(kn, 0) + 1
                else:
                    if LD is not None: LD.close()                                            # R2: a rapid ends the pass
                    tprog += L / 600.0 + da / 3600.0
                    if min(z, pz) < float(wood.R.max()) + 0.01:
                        deepest = 0.0
                        for s_ in np.linspace(0, 1, max(2, int(L / 0.02) + 1, int(da / (wood.res_a * 0.5)) + 1)):     # R3: a rapid that turns the table is looked at all the way round
                            o = wood.over(px + (x - px) * s_, pa + (a - pa) * s_, pz + (z - pz) * s_, f_, rmax * 0.9)
                            if o > 0.003 and da < 1e-9:
                                crashes.append(dict(line=ln, into_wood_in=round(o, 4))); break
                            deepest = max(deepest, o)
                        if da >= 1e-9 and deepest > 0.003:                                    # R3 follow-up: a rapid TURN is said by its deepest place
                            crashes.append(dict(line=ln, into_wood_in=round(deepest, 4), turn=True))
            prev = (x, z, a)
        if crashes: fails.append(f"{len(crashes)} RAPID(S) INTO WOOD - first at line {crashes[0]['line']}, {crashes[0]['into_wood_in']} in deep")
        if turns:                                                                            # R3
            from cozy.units import frac
            t0, tw = turns[0], max(turns, key=lambda t: t["into_wood_in"])
            fails.append(f"{len(turns)} TABLE TURN(S) THROUGH WOOD - first at line {t0['line']}: the wood stood {t0['into_wood_in']:.3f} in "
                         f"({frac(t0['into_wood_in'])}) over the bit at X {t0['x']:.3f}, tip {t0['tip_r']:.4f} from the centreline, turning A "
                         f"{t0['a_from']:.3f} to {t0['a_to']:.3f}; the deepest at line {tw['line']}: {tw['into_wood_in']:.3f} in ({frac(tw['into_wood_in'])})")
        r.update(table_turns=n_turns, table_turns_tested_low=low_turns, lowest_turn_tip_r=None if low_r is None else round(low_r, 4),
                 table_turns_in_wood=len(turns), table_turns_in_wood_first=turns[:10])
        if floor_hits: fails.append(f"cuts below the core radius {ro.get('core_r')} at {floor_hits} points")
        for kn, kv in keep_hits.items(): fails.append(f"cuts into keep-out '{kn}' at {kv} points")
        warn = P["warns"][:5]
        if LD is not None:                                                                   # R2
            LD.close(); fails += LD.fails(); warn = warn + LD.warns()
            r.update(max_load_in2=round(LD.max, 4), max_load_at=LD.at, load_limit_in2=LD.lim, overloaded_passes=LD.passes, overloaded_places=LD.points,
                     first_overload=LD.first, plunge_limit_in=LD.peck, deep_plunges=len(LD.plunges), deepest_plunge=max(LD.plunges, key=lambda q: q["deep_in"]) if LD.plunges else None, deep_plunges_first=LD.plunges[:10],
                     largest_section_in2=round(LD.peak, 4), load_allowance_in2=LOAD_TOL_IN2, load_measured_on="exact sections" if sec.start_exact else
                     "exact sections from wood read one radius per ray (the earlier program's wood file had no sections)")
        r.update(pass_=not fails, fails=fails[:25], warnings=warn, programmed_min=round(tprog, 1), masso_est_min=round(tprog * 1.15, 1))
        rep["programs"].append(r); rep["pass_all"] &= not fails
    if job.get("design") is not None:
        d = job["design"]
        from scipy.ndimage import map_coordinates
        A_, X_ = np.meshgrid(wood.angs, wood.xs, indexing="ij")
        D_ = map_coordinates(np.asarray(d["r"]), [(A_ - d["angs"][0]) / (d["angs"][1] - d["angs"][0]), (X_ - d["xs"][0]) / (d["xs"][1] - d["xs"][0])],
                             order=1, mode="nearest")
        if met is not None:
            D_ = np.minimum(D_, met)
        inside = (X_ >= ro["x0"] + 0.05) & (X_ <= ro["x1"] - 0.05)
        e = (wood.R - D_)[inside]
        rep["design_gouge_in"] = round(float(max(0.0, -e.min())), 4)
        rep["design_mean_left_in"] = round(float(np.mean(np.maximum(e, 0))), 5)
        tol = job.get("tol", 0.003)
        if rep["design_gouge_in"] > tol:
            rep["pass_all"] = False
            rep["programs"][-1]["pass_"] = False
            rep["programs"][-1]["fails"].append(f"GOUGE {rep['design_gouge_in']} in below the design surface")
    np.savez_compressed(os.path.join(out, "rotary_wood.npz"), R=wood.R.astype(np.float32), xs=wood.xs, angs=wood.angs,
                        **(sec.save() if sec is not None else {}))   # R2b: the exact sections go on to the next program
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 5)); im = ax.imshow(wood.R, origin="lower", aspect="auto", cmap="copper",
                                                          extent=(wood.xs[0], wood.xs[-1], 0, 360))
    ax.set_xlabel("X (in)"); ax.set_ylabel("stock angle (deg)"); ax.set_title(f"{job['name']} - the wood unwrapped (radius, in)")
    fig.colorbar(im, ax=ax); fig.tight_layout(); fig.savefig(os.path.join(out, "rotary_wood.png"), dpi=100); plt.close(fig)
    rep["programmed_h"] = round(sum(p["programmed_min"] for p in rep["programs"]) / 60, 2)
    rep["masso_est_h"] = round(sum(p["masso_est_min"] for p in rep["programs"]) / 60, 2); rep["seconds"] = round(time.time() - t_start, 1)
    json.dump(rep, open(os.path.join(out, "cozycheck_report.json"), "w"), indent=1, default=str)
    return rep
