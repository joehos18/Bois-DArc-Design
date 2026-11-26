"""WALL FRAMING (Bois D'Arc Design BIM, 10-20) - the wood part of the house: every stick, where it goes and how long it is cut.

For each wall, on its framing layer (the studs' band of the wall type):
  plates        one bottom plate (cut out at doors after the walls stand) + a DOUBLE top plate; the cap plate LAPS the corners
                (the butting wall's cap runs over the through wall's top plate) and tees; plates longer than 16 ft are spliced on a
                stud, the cap's splices 4 ft from the top plate's (IRC R602.3.2 asks 24 in)
  studs         at 16 or 24 in on centre measured from the wall's start (the outside corner), so 4 ft sheathing edges land on studs;
                an end stud at each end; length = wall height - 3 plates (92-5/8 precut for the standard 97-1/8 wall)
  corners       the through wall gets its end stud + a BACKER stud just inside the butting wall (drywall nailing at the inside corner)
  tees          the host gets two studs flanking the partition (drywall backing both sides)
  openings      a king stud full height each side, jack studs (1 up to 4 ft, 2 past it) under the header; the header sized by the span
                (IRC Table R602.7(1), 2-ply, a bearing wall under roof + ceiling, 20 ft building, 30 psf ground snow, #2 lumber - Joe to
                confirm with his inspector), filled up to the plates when a deeper header fits (no cripples - how most crews frame an
                8 ft wall); windows get a flat rough sill and cripples under it on the layout; non-bearing walls (the gable ends) get a
                flat header of the stud size with cripples above
  gable studs   gable end walls above the plates up to the roof's underside, on the layout, the long point given
  blocking      rows asked for by the built-ins (the vanity's top-rail screws, the hutch's cleats) between the studs, and optional
                rows at a height; fireblocking every 10 ft of height (R602.8) when a wall is taller than that
  floor         2x joists across the short span on the layout, rim joists all round (platform framing)
  roof          gable / shed rafters at the roof spacing, a ridge board one size deeper (gable), barge rafters at the rakes;
                a hip roof's hips and jacks are not generated yet (listed as a note)

Members are boxes in the wall's own frame: s along the wall from its start, d across (0 = the reference line, + inside), z above the
level. Each member carries its world prism (geometry.py) for the window, the views and IFC."""
import math

from . import geometry as G
from . import model as M

ACTUAL = {"2x4": 3.5, "2x6": 5.5, "2x8": 7.25, "2x10": 9.25, "2x12": 11.25}
NOMINAL_W = {"2x4": 4, "2x6": 6, "2x8": 8, "2x10": 10, "2x12": 12}
T = 1.5                                    # every 2x is 1-1/2 thick
DEEPER = {"2x4": "2x6", "2x6": "2x8", "2x8": "2x10", "2x10": "2x12", "2x12": "2x12"}

# IRC Table R602.7(1) (2018/2021), headers in EXTERIOR BEARING walls supporting roof + ceiling, building width 20 ft, ground snow
# 30 psf, #2 grade: (header, max span in inches). Simplified to the 2-ply rows; Joe to confirm with his local code / inspector.
HEADER_SPANS = [("2x4", 37.0), ("2x6", 54.0), ("2x8", 69.0), ("2x10", 84.0), ("2x12", 97.0)]
MAX_PLATE = 192.0                          # 16 ft: plates past it are spliced


def header_for(span, bearing=True):
    """(lumber, plies, jacks each side, why)"""
    if not bearing:
        return None, 1, 1, f"non-bearing wall: a flat 2x header, cripples above (span {M.feet_inches(span)})"
    for lum, mx in HEADER_SPANS:
        if span <= mx + 1e-6:
            jacks = 1 if span <= 48.0 + 1e-6 else 2
            return lum, 2, jacks, f"span {M.feet_inches(span)} <= {M.feet_inches(mx)} for 2-{lum} (IRC R602.7(1), Joe to confirm)"
    raise ValueError(f"an opening {M.feet_inches(span)} wide needs an engineered header (LVL / glulam) - past IRC R602.7(1)'s 2x12")


def opening_problems(b, w):
    """what keeps a wall's openings from being framed: each opening's king + jack studs (1 or 2 jacks by its span) must clear the
    wall's end studs, corner backers, tee backers and the next opening's studs; its header must fit under the double top plate"""
    out = []
    try:
        fi, _ = M.framing_layer(b, w)
    except ValueError as e:
        return [str(e)]
    fs0, fs1, _, _ = M.layer_spans(b, w)[fi]
    h = w["height"]
    top0 = h - 2 * T
    fixed = [(fs0, fs0 + T, "the end stud"), (fs1 - T, fs1, "the end stud")]
    E = M.ends(b, w)
    for key in ("start", "end"):
        e = E[key]
        if e["kind"] == "through":
            od1 = M.framing_depth(b, M.find(b, "walls", e["other"]))[1]
            a = fs0 + od1 if key == "start" else fs1 - od1 - T
            fixed.append((a, a + T, f"the corner backer for {e['other']}"))
    for o in b["walls"]:
        if o is w or o["level"] != w["level"]:
            continue
        for key in ("start", "end"):
            e = M.ends(b, o)[key]
            if e["kind"] == "tee" and e["host"] == w["id"]:
                pw = M.framing_depth(b, o)
                half = (pw[1] - pw[0]) / 2
                fixed.append((e["at"] - half - T, e["at"] + half + T, f"the backer studs for {o['id']}"))
    spans = []
    bearing = _bearing(b, w)
    for o in b["openings"]:
        if o["wall"] != w["id"]:
            continue
        s0, s1, z0, z1 = M.opening_rough(b, o)
        try:
            lum, plies, nj, why = header_for(s1 - s0, bearing)
        except ValueError as e:
            out.append(f"{o['id']}: {e}")
            continue
        need = ACTUAL[lum] if lum else T
        if z1 + need > top0 + 1e-6:
            out.append(f"{o['id']}: its header ({'2-' + lum if lum else 'a flat 2x'}, {M.feet_inches(need)} deep) does not fit between the rough "
                       f"opening's top {M.feet_inches(z1)} and the plates at {M.feet_inches(top0)} - lower the opening or make the wall taller")
        a0, a1 = s0 - (nj + 1) * T, s1 + (nj + 1) * T
        if a0 < fs0 - 1e-6 or a1 > fs1 + 1e-6:
            out.append(f"{o['id']}: its king + jack studs ({M.feet_inches(a0)}..{M.feet_inches(a1)} along {w['id']}) run past the wall's framing "
                       f"({M.feet_inches(fs0)}..{M.feet_inches(fs1)})")
        for f0, f1, what in fixed:
            if a0 < f1 - 1e-6 and a1 > f0 + 1e-6:
                out.append(f"{o['id']}: its king + jack studs ({M.feet_inches(a0)}..{M.feet_inches(a1)} along {w['id']}) land on {what} "
                           f"({M.feet_inches(f0)}..{M.feet_inches(f1)}) - move it along the wall")
        spans.append((a0, a1, o["id"]))
    spans.sort()
    for (a0, a1, i), (b0, b1, j) in zip(spans, spans[1:]):
        if b0 < a1 - 1e-6:
            out.append(f"{i} and {j}: their king + jack studs overlap on {w['id']} ({M.feet_inches(b0)} < {M.feet_inches(a1)}) - move one, or frame "
                       f"them as one wider opening")
    return out


def _bearing(b, w):
    """walls under the roof's eaves carry it; gable ends and partitions do not"""
    if "bearing" in w:
        return bool(w["bearing"])
    if w.get("line", "exterior") != "exterior":
        return False
    fr = M.frame(b, w)
    along_x = abs(fr["u"][0]) > abs(fr["u"][1])
    for r in b["roofs"]:
        if r["level"] != w["level"]:
            continue
        if r["kind"] == "hip":
            return True
        return along_x == (r["ridge"] == "x")
    return True


class _Wall:
    def __init__(self, b, w, spacing):
        self.b, self.w = b, w
        self.fr = M.frame(b, w)
        self.L = M.level(b, w["level"])
        fi, fl = M.framing_layer(b, w)
        self.lumber = fl.get("lumber") or "2x4"
        self.material = fl["material"]
        self.fs0, self.fs1, self.d0, self.d1 = M.layer_spans(b, w)[fi]
        self.h = w["height"]
        self.oc = spacing
        self.members = []
        self.notes = []
        self.splices = {}
        self.bearing = _bearing(b, w)

    def add(self, role, s0, s1, z0, z1, d0=None, d1=None, lumber=None, length=None, flat=False, name=None, material=None):
        d0 = self.d0 if d0 is None else d0
        d1 = self.d1 if d1 is None else d1
        lum = lumber or self.lumber
        x, y = M.to_world(self.fr, 0.0, d1)
        P = G.prism((x, y, self.L["elevation"]), (self.fr["u"][0], self.fr["u"][1], 0.0), G.UP, G.rect(s0, s1, z0, z1), d1 - d0)
        if length is None:
            length = (z1 - z0) if role in VERTICAL else (s1 - s0)
        k = len(self.members) + 1
        self.members.append(dict(id=f"{self.w['id']}-{k:03d}", wall=self.w["id"], system="wall", role=role, lumber=lum,
                                 material=material or f"{self.material.split(' 2x')[0]} {lum}", length=round(length, 4),
                                 name=name or f"{self.w['id']} {role.replace('_', ' ')} {k}", s=round((s0 + s1) / 2, 4),
                                 box=[s0, s1, d0, d1, z0, z1], flat=flat, prism=P))


VERTICAL = {"stud", "king", "jack", "cripple", "corner", "backer", "tee", "gable_stud"}


def _wall_members(b, w, spacing, blocking):
    W = _Wall(b, w, spacing)
    E = M.ends(b, w)
    h, fs0, fs1 = W.h, W.fs0, W.fs1
    stud_len = h - 3 * T
    top0 = h - 2 * T                                   # underside of the top plates
    # ---------------------------------------------------------------- plates
    doors = sorted((M.opening_rough(b, o) for o in b["openings"] if o["wall"] == w["id"] and o["kind"] == "door"))
    _plates(W, "plate_bottom", fs0, fs1, 0.0, T, doors=doors)
    _plates(W, "plate_top", fs0, fs1, top0, top0 + T)
    c0, c1 = fs0, fs1
    for key in ("start", "end"):
        e = E[key]
        if e["kind"] in ("through", "butt"):
            o = M.find(b, "walls", e["other"])
            od0, od1 = M.framing_depth(b, o)
            lap = od1 - max(od0, 0.0) if o.get("line", "exterior") == "exterior" else od1 - od0
            if e["kind"] == "through":            # the butting wall's cap runs over this one's top plate
                if key == "start":
                    c0 = fs0 + lap
                else:
                    c1 = fs1 - lap
            else:
                if key == "start":
                    c0 = fs0 - lap
                else:
                    c1 = fs1 + lap
    _plates(W, "plate_cap", c0, c1, top0 + T, h, avoid=W.splices.get("plate_top", []))
    # ---------------------------------------------------------------- what the openings take
    ops = []
    for o in b["openings"]:
        if o["wall"] != w["id"]:
            continue
        s0, s1, z0, z1 = M.opening_rough(b, o)
        lum, plies, nj, why = header_for(s1 - s0, W.bearing)
        ops.append(dict(o=o, s0=s0, s1=s1, z0=z0, z1=z1, lum=lum, plies=plies, nj=nj, why=why))
        W.notes.append(f"{o['id']}: rough opening {M.feet_inches(s1 - s0)} x {M.feet_inches(z1 - z0)}; header {why}")
    # ---------------------------------------------------------------- studs on the layout
    taken = []
    for op in ops:
        taken.append((op["s0"] - (op["nj"] + 1) * T, op["s1"] + (op["nj"] + 1) * T))
    W.add("stud", fs0, fs0 + T, T, T + stud_len, name=f"{w['id']} end stud (start)")
    W.add("stud", fs1 - T, fs1, T, T + stud_len, name=f"{w['id']} end stud (end)")
    fixed = [(fs0, fs0 + T), (fs1 - T, fs1)]
    for key in ("start", "end"):
        e = E[key]
        if e["kind"] == "through":
            o = M.find(b, "walls", e["other"])
            od1 = M.framing_depth(b, o)[1]
            if key == "start":
                a = fs0 + od1
                W.add("backer", a, a + T, T, T + stud_len, name=f"{w['id']} corner backer (start)")
                fixed.append((a, a + T))
            else:
                a = fs1 - od1 - T
                W.add("backer", a, a + T, T, T + stud_len, name=f"{w['id']} corner backer (end)")
                fixed.append((a, a + T))
    # tees: partitions ending on this wall
    for o in b["walls"]:
        if o is w or o["level"] != w["level"]:
            continue
        for key in ("start", "end"):
            e = M.ends(b, o)[key]
            if e["kind"] == "tee" and e["host"] == w["id"]:
                pw = M.framing_depth(b, o)
                half = (pw[1] - pw[0]) / 2
                for a in (e["at"] - half - T, e["at"] + half):
                    W.add("tee", a, a + T, T, T + stud_len, name=f"{w['id']} backer for {o['id']}")
                    fixed.append((a, a + T))
    layout = []
    k = 1
    while True:
        c = k * W.oc
        if c > fs1 - T / 2:
            break
        a, z = c - T / 2, c + T / 2
        k += 1
        if a < fs0 + T - 1e-6 or z > fs1 - T + 1e-6:
            continue
        if any(a < f1 - 1e-6 and z > f0 + 1e-6 for f0, f1 in fixed):
            continue
        layout.append((a, z))
    commons = [(a, z) for a, z in layout if not any(a < t1 and z > t0 for t0, t1 in taken)]
    for a, z in commons:
        W.add("stud", a, z, T, T + stud_len)
    # ---------------------------------------------------------------- the openings
    for op in ops:
        s0, s1, z0, z1, nj = op["s0"], op["s1"], op["z0"], op["z1"], op["nj"]
        o = op["o"]
        for side in (-1, 1):
            edge = s0 if side < 0 else s1
            for j in range(nj):
                a = edge - (j + 1) * T if side < 0 else edge + j * T
                W.add("jack", a, a + T, T, z1, name=f"{w['id']} {o['id']} jack")
            a = edge - (nj + 1) * T if side < 0 else edge + nj * T
            W.add("king", a, a + T, T, T + stud_len, name=f"{w['id']} {o['id']} king")
        hs0, hs1 = s0 - nj * T, s1 + nj * T
        if op["lum"] is None:                                   # flat header of the stud size
            W.add("header", hs0, hs1, z1, z1 + T, name=f"{w['id']} {o['id']} header (flat)", flat=True)
            htop = z1 + T
        else:
            lum = op["lum"]
            depth = ACTUAL[lum]
            room = top0 - z1
            fill = lum
            while DEEPER[fill] != fill and ACTUAL[DEEPER[fill]] <= room + 1e-6:
                fill = DEEPER[fill]
            if fill != lum:
                W.notes.append(f"{o['id']}: header 2-{fill} fills up to the plates (2-{lum} is the least the span needs) - no cripples")
            depth = ACTUAL[fill]
            ply_d = [(W.d0, W.d0 + T), (W.d0 + T, W.d0 + 2 * T)]
            for p, (pd0, pd1) in enumerate(ply_d):
                W.add("header", hs0, hs1, z1, z1 + depth, d0=pd0, d1=pd1, lumber=fill, name=f"{w['id']} {o['id']} header ply {p + 1}")
            if W.d1 - (W.d0 + 2 * T) > 0.6:
                W.notes.append(f"{o['id']}: 2-ply header leaves {W.d1 - W.d0 - 2 * T:.2f} in at the inside face - foam it (insulated header)"
                               if W.lumber == "2x6" else f"{o['id']}: 1/2 in spacer between the header plies")
            htop = z1 + depth
        gap = top0 - htop
        if gap >= T + 1e-6:
            for a, z in layout:
                if a > hs0 - 1e-6 and z < hs1 + 1e-6:
                    W.add("cripple", a, z, htop, top0, name=f"{w['id']} {o['id']} cripple (top)")
        elif gap > 1e-3:
            W.notes.append(f"{o['id']}: {M.feet_inches(gap)} between the header and the plates - shim it")
        if o["kind"] == "window":
            W.add("sill", s0, s1, z0 - T, z0, name=f"{w['id']} {o['id']} rough sill", flat=True)
            below = z0 - T
            if below > T + 1e-6:
                xs = [(s0, s0 + T), (s1 - T, s1)] + [(a, z) for a, z in layout if a > s0 + T - 1e-6 and z < s1 - T + 1e-6]
                for a, z in sorted(set(xs)):
                    W.add("cripple", a, z, T, below, name=f"{w['id']} {o['id']} cripple (under the sill)")
    # ---------------------------------------------------------------- blocking rows
    rows = [r for r in blocking if r.get("wall") == w["id"]]
    if h > 120 + 1e-6:
        for zc in range(120, int(h - 4.5), 120):
            rows.append(dict(wall=w["id"], z=float(zc), why="fireblocking every 10 ft (IRC R602.8)"))
    for r in rows:
        _block_row(W, r)
    # ---------------------------------------------------------------- gable studs
    for r in b["roofs"]:
        if r["level"] != w["level"] or w.get("line", "exterior") != "exterior":
            continue
        rf = M.roof_frame(b, r)
        base_z = W.L["elevation"] + h
        studs = [(fs0, fs0 + T), (fs1 - T, fs1)] + layout
        for a, z in sorted(set(studs)):
            zs = [M.roof_underside(b, r, *M.to_world(W.fr, s, W.d0), rf=rf) - base_z for s in (a, z)]
            zi = [M.roof_underside(b, r, *M.to_world(W.fr, s, W.d1), rf=rf) - base_z for s in (a, z)]
            lo = min(zs + zi)
            hi = max(zs + zi)
            if lo < T:
                continue
            W.add("gable_stud", a, z, h, h + lo, length=hi, name=f"{w['id']} gable stud")
    return W


def _splices(s0, s1, oc, avoid=(), gap=24.0):
    """where a plate line is spliced: on stud centres, no piece past 16 ft, every splice at least `gap` from each splice in `avoid`
    (the plate below it - IRC R602.3.2: 24 in)"""
    cuts, a = [], s0
    while s1 - a > MAX_PLATE + 1e-6:
        best = None
        k = math.floor((a + MAX_PLATE) / oc + 1e-9)
        while k * oc > a + oc - 1e-6:
            c = k * oc
            if all(abs(c - v) >= gap - 1e-6 for v in avoid):
                best = c
                break
            k -= 1
        if best is None:
            raise ValueError(f"a {M.feet_inches(s1 - s0)} plate line cannot be spliced on {oc:g} in studs with its joints {gap:g} in from the "
                             f"plate's below")
        cuts.append(best)
        a = best
    return cuts


def _plates(W, role, s0, s1, z0, z1, doors=(), avoid=()):
    """a plate line, spliced past 16 ft on a stud centre; a bottom plate's door gaps are cut out (listed at full length)"""
    cuts = _splices(s0, s1, W.oc, avoid)
    W.splices[role] = cuts
    pts = [s0] + sorted(cuts) + [s1]
    for a, z in zip(pts, pts[1:]):
        pieces = [(a, z)]
        for d0, d1, _, _ in doors:
            nxt = []
            for p0, p1 in pieces:
                if d1 <= p0 or d0 >= p1:
                    nxt.append((p0, p1))
                    continue
                if d0 > p0:
                    nxt.append((p0, d0))
                if d1 < p1:
                    nxt.append((d1, p1))
            pieces = nxt
        cut_len = z - a
        for p0, p1 in pieces:
            # a bottom plate is laid down whole and its door gap sawn out once the wall stands: the stick is the full length
            W.add(role, p0, p1, z0, z1, length=cut_len if doors else p1 - p0, flat=True)
            cut_len = 0.0 if doors else cut_len
    if doors:
        W.notes.append(f"{W.w['id']}: bottom plate laid whole, door gap(s) sawn out after the wall stands")


def _block_row(W, r):
    """horizontal blocks on edge between the vertical members at height z (centre), from s0 to s1"""
    z = float(r["z"])
    zc0, zc1 = z - T / 2 if r.get("flat") else z - ACTUAL[W.lumber] / 2, z + T / 2 if r.get("flat") else z + ACTUAL[W.lumber] / 2
    s_from = r.get("s0", W.fs0)
    s_to = r.get("s1", W.fs1)
    vert = sorted((m["box"][0], m["box"][1]) for m in W.members if m["role"] in VERTICAL and m["box"][4] <= zc0 + 1e-6 and m["box"][5] >= zc1 - 1e-6
                  and m["box"][1] > s_from - T and m["box"][0] < s_to + T)
    # depth: on edge across the stud band (the full depth) - blocks for screws go flush with the inside face
    holes = []
    for o in W.b["openings"]:
        if o["wall"] == W.w["id"]:
            r0, r1, h0, h1 = M.opening_rough(W.b, o)
            holes.append((r0 - 3 * T, r1 + 3 * T, h0 - T, h1 + ACTUAL["2x12"]))
    for (a0, a1), (b0, b1) in zip(vert, vert[1:]):
        if b0 - a1 < 3.0:                              # a gap under 3 in is a jack / king / cripple pair, not a bay
            continue
        if any(a1 < r1 and b0 > r0 and zc1 > hz0 and zc0 < hz1 for r0, r1, hz0, hz1 in holes):
            continue                                   # the opening (or its header / sill) is there, not a stud bay
        if a1 < s_from - 1e-6 and b0 < s_from:
            continue
        if a0 > s_to + 1e-6:
            break
        W.add("block", a1, b0, zc0, zc1, d0=W.d1 - T, d1=W.d1, name=f"{W.w['id']} block at {M.feet_inches(z)} ({r.get('why', 'blocking')})")


# ------------------------------------------------------------------------------------------------ floors and roofs


def _floor_members(b, f, spacing=16.0):
    out, notes = [], []
    ft = b["floor_types"][f["type"]]
    lay = next((l for l in ft["layers"] if l["kind"] == "framing"), None)
    if not lay:
        return out, notes
    lum = lay.get("lumber", "2x10")
    L = M.level(b, f["level"])
    if f.get("boundary"):
        xs, ys = [p[0] for p in f["boundary"]], [p[1] for p in f["boundary"]]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        if len(f["boundary"]) != 4:
            notes.append(f"{f['id']}: the floor is not a rectangle - its joists are listed for the rectangle round it")
    else:
        x0, y0, x1, y1 = M.footprint(b, f["level"])
    top = L["elevation"] - sum(l["thickness"] for l in ft["layers"] if l["kind"] != "framing" and ft["layers"].index(l) < ft["layers"].index(lay))
    z0 = top - ACTUAL[lum]
    span_y = (y1 - y0) <= (x1 - x0)              # joists run across the short way
    k = 0

    def add(role, lo, size, length):
        nonlocal k
        k += 1
        out.append(dict(id=f"{f['id']}-{k:03d}", wall=f["id"], system="floor", role=role, lumber=lum, material=lay["material"],
                        length=round(length, 4), name=f"{f['id']} {role} {k}", prism=G.box(lo, size), box=None, s=None, flat=False))

    if span_y:
        add("rim", (x0, y0, z0), (x1 - x0, T, ACTUAL[lum]), x1 - x0)
        add("rim", (x0, y1 - T, z0), (x1 - x0, T, ACTUAL[lum]), x1 - x0)
        jl = (y1 - y0) - 2 * T
        xs = [x0] + [x0 + i * spacing - T / 2 for i in range(1, int((x1 - x0 - T) // spacing) + 1)] + [x1 - T]
        xs = sorted(set(round(v, 6) for v in xs if x0 - 1e-6 <= v <= x1 - T + 1e-6
                        and (v in (x0, x1 - T) or (v >= x0 + T - 1e-6 and v + T <= x1 - T + 1e-6))))
        for xa in xs:
            add("joist" if x0 + 1e-6 < xa < x1 - T - 1e-6 else "rim", (xa, y0 + T, z0), (T, jl, ACTUAL[lum]), jl)
    else:
        add("rim", (x0, y0, z0), (T, y1 - y0, ACTUAL[lum]), y1 - y0)
        add("rim", (x1 - T, y0, z0), (T, y1 - y0, ACTUAL[lum]), y1 - y0)
        jl = (x1 - x0) - 2 * T
        ys = [y0] + [y0 + i * spacing - T / 2 for i in range(1, int((y1 - y0 - T) // spacing) + 1)] + [y1 - T]
        for ya in sorted(set(round(v, 6) for v in ys if y0 - 1e-6 <= v <= y1 - T + 1e-6
                             and (v in (y0, y1 - T) or (v >= y0 + T - 1e-6 and v + T <= y1 - T + 1e-6)))):
            add("joist" if y0 + 1e-6 < ya < y1 - T - 1e-6 else "rim", (x0 + T, ya, z0), (jl, T, ACTUAL[lum]), jl)
    notes.append(f"{f['id']}: {lum} joists at {spacing:g} in o.c. across the {M.feet_inches(min(x1 - x0, y1 - y0))} span (check IRC R502.3.1 for "
                 f"the species / grade)")
    return out, notes


def _roof_members(b, r, spacing=24.0):
    out, notes = [], []
    rt = b["roof_types"][r["type"]]
    lay = next((l for l in rt["layers"] if l["kind"] == "framing"), None)
    if not lay:
        return out, notes
    lum = lay.get("lumber", "2x6")
    rf = M.roof_frame(b, r)
    x0, y0, x1, y1 = rf["x0"], rf["y0"], rf["x1"], rf["y1"]
    s, th, oh, rk = rf["slope"], rf["theta"], rf["oh"], rf["rake"]
    D = ACTUAL[lum]
    vD = D / math.cos(th)
    k = 0

    def add(role, P, length, lumber=lum):
        nonlocal k
        k += 1
        out.append(dict(id=f"{r['id']}-{k:03d}", wall=r["id"], system="roof", role=role, lumber=lumber, material=lay["material"].replace(lum, lumber),
                        length=round(length, 4), name=f"{r['id']} {role} {k}", prism=P, box=None, s=None, flat=False))

    if r["kind"] == "hip":
        notes.append(f"{r['id']}: hip roof - hip and jack rafters are not generated yet (the roof is modelled; frame the hips from the drawings)")
        return out, notes
    along_x = r["ridge"] == "x"
    a0, a1 = (x0, x1) if along_x else (y0, y1)          # along the ridge
    c0, c1 = (y0, y1) if along_x else (x0, x1)          # across (the run)
    if r["kind"] == "gable":
        run = (c1 - c0) / 2
        sides = [(c0, 1), (c1, -1)]
    else:
        run = c1 - c0
        sides = [(c0, 1)]
    ridge_lum = DEEPER[lum] if r["kind"] == "gable" else None
    rlen_h = run + oh - (0.75 if r["kind"] == "gable" else -oh)     # to the ridge board's face (gable) / past the high wall (shed)
    rafter_len = rlen_h / math.cos(th)
    pos = [a0 + 0.75] + [a0 + i * spacing for i in range(1, int((a1 - a0) // spacing) + 1)] + [a1 - 0.75]
    pos = sorted(set(round(p, 6) for p in pos if a0 + 0.75 - 1e-6 <= p <= a1 - 0.75 + 1e-6))
    base = rf["base"]
    for edge, sign in sides:
        eave = edge - sign * oh
        far = edge + sign * (run - (0.75 if r["kind"] == "gable" else -oh))

        def zu(c, edge=edge, sign=sign):
            return base + s * (c - edge) * sign
        sec = [(eave, zu(eave)), (far, zu(far)), (far, zu(far) + vD), (eave, zu(eave) + vD)]
        if sign < 0:
            sec = [sec[1], sec[0], sec[3], sec[2]]
        lo_c, hi_c = sorted((eave, far))
        sec = [(lo_c, zu(lo_c)), (hi_c, zu(hi_c)), (hi_c, zu(hi_c) + vD), (lo_c, zu(lo_c) + vD)]
        along = [c * math.cos(th) + z * math.sin(th) for c, z in sec]       # the plumb cuts' corners measured along the board
        rafter_len = max(along) - min(along)
        barges = [a0 - rk + 0.75, a1 + rk - 0.75] if rk >= T else []
        for p in pos + barges:
            role = "rafter" if a0 <= p <= a1 else "barge"
            if along_x:
                P = G.prism((p - 0.75, 0.0, 0.0), (0, 1, 0), (0, 0, 1), sec, T)
            else:
                P = G.prism((0.0, p + 0.75, 0.0), (1, 0, 0), (0, 0, 1), sec, T)
            add(role, P, rafter_len)
    if r["kind"] == "gable":
        cm = (c0 + c1) / 2
        rd = ACTUAL[ridge_lum]
        ztop = base + s * run + vD - 0.0
        if along_x:
            P = G.box((a0 - rk, cm - 0.75, ztop - rd), (a1 - a0 + 2 * rk, T, rd))
        else:
            P = G.box((cm - 0.75, a0 - rk, ztop - rd), (T, a1 - a0 + 2 * rk, rd))
        add("ridge", P, a1 - a0 + 2 * rk, lumber=ridge_lum)
        notes.append(f"{r['id']}: {lum} rafters at {spacing:g} in o.c., {r['pitch']:g}/12, ridge board 1x{ridge_lum[2:]} -> listed as {ridge_lum}; "
                     f"birdsmouth at the outside of the plates (heel {M.feet_inches(r.get('heel', 0.0))}); rafter ties / ceiling joists at "
                     f"every rafter (IRC R802.5.2) - Joe to confirm")
    else:
        notes.append(f"{r['id']}: shed rafters at {spacing:g} in o.c. - the high wall's extra height is the gable infill above its plates")
    return out, notes


# ------------------------------------------------------------------------------------------------ the whole house


def frame_building(b, spacing=None, roof_spacing=None):
    """every member of every wall (+ floor joists, rafters), the layout marks per wall and the notes"""
    fs = b.get("framing", {})
    oc = float(spacing or fs.get("spacing", 16.0))
    if oc not in (12.0, 16.0, 19.2, 24.0):
        raise ValueError(f"stud spacing {oc:g}: 12, 16, 19.2 or 24 in on centre")
    roc = float(roof_spacing or fs.get("roof_spacing", 24.0))
    if roc not in (12.0, 16.0, 19.2, 24.0):
        raise ValueError(f"roof spacing {roc:g}: 12, 16, 19.2 or 24 in on centre")
    blocking = list(fs.get("blocking", []))
    if b.get("builtins"):
        from . import builtins as BI
        blocking += BI.blocking(b)
    members, notes, walls = [], [], {}
    for w in b["walls"]:
        W = _wall_members(b, w, oc, blocking)
        members += W.members
        notes += W.notes
        walls[w["id"]] = dict(lumber=W.lumber, bearing=W.bearing, spacing=oc, studs=sum(m["role"] == "stud" for m in W.members),
                              layout=[M.feet_inches(m["s"]) for m in W.members if m["role"] in ("stud", "king", "backer", "tee")],
                              members=len(W.members))
    for f in b["floors"]:
        ms, ns = _floor_members(b, f, oc)
        members += ms
        notes += ns
    for r in b["roofs"]:
        ms, ns = _roof_members(b, r, roc)
        members += ms
        notes += ns
    return dict(members=members, notes=notes, walls=walls, spacing=oc, roof_spacing=roc)


def members_without_prisms(fr):
    return [{k: v for k, v in m.items() if k != "prism"} for m in fr["members"]]
