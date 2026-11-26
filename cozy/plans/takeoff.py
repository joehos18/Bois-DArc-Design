"""TRIM TAKEOFF per room (Plans -> Trim, Joe 10-20): every piece of base, casing, stool + apron, crown, chair rail and wall frame a room
needs, with its length to the long point, how each end is cut, where it goes on the plan and its number.

The trim carpenter's rules we follow:
  * BASE runs each wall side; it stops square against door / cased-opening casing (or its plinth block); it runs on under windows.
    Inside corners: the first piece runs square into the corner, the next is COPED over it. Outside corners: both MITRED (half the corner
    angle), long point = the wall length + the base's thickness. A run longer than the longest stock is split with a SCARF.
  * CASING both faces of an inside door / cased opening, the room face only of an outside one: two legs + a head with a reveal on the
    jamb; mitred head, butt head (craftsman, 1/2 in ears) or plinth blocks + rosettes. Windows: stool + apron + legs + head, or a
    picture frame (4 mitres).
  * CROWN every side at the ceiling (cope inside, compound mitre outside: upside down and backwards on the Makita at the spring angle).
  * CHAIR RAIL every side at its height, stopping at casings it meets. WALL FRAMES (wainscot) between base and chair rail, frames no wider
    than the max, equal widths, 4 in margins, mitred sticks.
Rooms named garage / porch / deck / patio / attic / mech / elevator / stair / shaft / machine room get none unless asked; closets get base only."""
import math
import re

from . import model as M
from . import profiles as PF
from . import scale as SC

DEFAULTS = dict(wood="", base="base_ogee", casing="casing_colonial", crown="crown_cove", chair_rail="", frames="", rosette="rosette_bullseye",
                plinth="plinth_block", stool="stool_flat", casing_style="mitred", window_style="stool_apron", reveal=0.1875,
                chair_height=36.0, frame_max=48.0, frame_margin=4.0, frame_gap=4.0, stock_ft=(8, 10, 12, 16), allowance=1.0, kerf=0.125,
                horn=0.75)
NO_TRIM = re.compile(r"garage|porch|deck|patio|attic|mech|crawl|exterior|balcony|elevator|lift|stair|shaft|riser|machine room|electrical|plenum", re.I)
CLOSET = re.compile(r"closet|\bcl\b|\bclos\b|wic|pantry|linen", re.I)
LETTER = dict(base="B", casing="C", head="C", stool="S", apron="A", plinth="P", rosette="X", crown="K", chair_rail="H", frame="F")


def options(**kw):
    o = dict(DEFAULTS)
    for k, v in kw.items():
        if v is not None:
            o[k] = v
    if isinstance(o["stock_ft"], str):
        o["stock_ft"] = [float(x) for x in re.split(r"[,\s/]+", o["stock_ft"].replace("ft", "").replace("'", "")) if x.strip()]
    o["stock_ft"] = sorted({float(x) for x in o["stock_ft"]})
    if not o["stock_ft"]:
        raise ValueError("stock lengths: at least one (8, 10, 12, 16 ft)")
    for k in ("reveal", "chair_height", "frame_max", "frame_margin", "frame_gap", "allowance", "kerf", "horn"):
        o[k] = float(SC.feet_inches(o[k]) if isinstance(o[k], str) and SC.feet_inches(o[k]) is not None else _num(o[k]))
    if o["casing_style"] not in ("mitred", "butt_head", "plinth_rosette"):
        raise ValueError("casing style: mitred | butt_head | plinth_rosette")
    if o["window_style"] not in ("stool_apron", "picture_frame"):
        raise ValueError("window style: stool_apron | picture_frame")
    return o


def _num(v):
    from ..units import parse
    return float(parse(v))


def _pt(p, e, s, off=0.0):
    """a point s along a side from p, moved off into the room (left of the side)"""
    return [round(p[0] + e[0] * s - e[1] * off, 3), round(p[1] + e[1] * s + e[0] * off, 3)]


class _Room:
    def __init__(self, room, lv, opts, lib):
        self.r, self.lv, self.o, self.lib = room, lv, opts, lib
        self.pieces = []
        self.count = {}

    def add(self, kind, prof, length, ends, side, plan, opening=None, note=None, qty=1):
        L = LETTER[kind]
        self.count[L] = self.count.get(L, 0) + 1
        pid = f"{self.r['id']}-{L}{self.count[L]}"
        self.pieces.append(dict(id=pid, room=self.r["id"], room_name=self.r["name"], kind=kind, profile=prof["id"] if prof else None,
                                profile_name=prof["name"] if prof else None, length=round(length, 4), show=SC.show(length),
                                ends=list(ends), side=side, plan=plan, opening=opening, note=note, qty=qty))


def _casing_w(o, lib):
    c = PF.find(lib, o["casing"], "casing")
    return (c["face"] if c else 0.0), c


def _cut_opening(o, lib, kind):
    """how far past each jamb the trim stops: reveal + casing (+ the plinth's 1/8 shoulder)"""
    cw, _ = _casing_w(o, lib)
    if not cw:
        return 0.0
    extra = 0.125 if (o["casing_style"] == "plinth_rosette" and kind != "window") else 0.0
    return o["reveal"] + cw + extra


def _runs(side, stops, L):
    """a side minus the stops [(s0, s1, id)] -> pieces [(a, b, start_term, end_term)]"""
    out, cur, term = [], 0.0, None
    for s0, s1, oid in sorted(stops):
        s0, s1 = max(0.0, s0), min(L, s1)
        if s0 - cur > 0.5:
            out.append((cur, s0, term, oid))
        cur, term = max(cur, s1), oid
    if L - cur > 0.5:
        out.append((cur, L, term, None))
    return out


def _end_cut(corner, turn, stop, proj):
    """one end of a run -> (cut words, extra length to the long point). corner = the side's corner at that end ('inside' / 'outside' /
    'straight', None = the run ends at a stop), stop = the opening it stops at"""
    if corner is None:
        return f"square to {stop} casing", 0.0
    if corner == "outside":
        return f"mitre {round(turn / 2.0, 1):g} outside (long pt)", proj
    return "square", 0.0


def _split(L, max_len, thick):
    """a run longer than the longest stock -> equal pieces joined by scarfs"""
    n = max(1, math.ceil(L / max(max_len - 2 * thick, 12.0)))
    return [(L * i / n, L * (i + 1) / n) for i in range(n)]


def room(room, lv, opts, lib):
    """one room's pieces"""
    R = _Room(room, lv, opts, lib)
    o = opts
    name = room["name"] or ""
    if NO_TRIM.search(name) and not room.get("trim"):
        return R.pieces, f"{room['id']} {name}: no trim (an outside / service space) - 'trim {room['id']}' in Fixes to add it"
    closet = bool(CLOSET.search(name)) and not room.get("trim")
    edges = M.room_edges(lv, room)
    OP = {x["id"]: x for x in lv["openings"]}
    base = PF.find(lib, o["base"], "base")
    crown = None if closet else PF.find(lib, o["crown"], "crown")
    rail = None if closet else PF.find(lib, o["chair_rail"], "chair_rail")
    frame = None if closet else PF.find(lib, o["frames"], "frame")
    cw, casing = _casing_w(o, lib)
    max_stock = max(o["stock_ft"]) * 12.0 - o["allowance"]
    n = len(edges)
    for k, e in enumerate(edges):
        side = k + 1
        p, d, L = e["a"], e["dir"], e["length"]
        stops_base, stops_rail = [], []
        for op in e["openings"]:
            x = OP.get(op["id"])
            if not x:
                continue
            ext = _cut_opening(o, lib, x["kind"])
            span = (op["s0"] - ext, op["s1"] + ext, op["id"])
            if x["kind"] in ("door", "cased_opening") or (x["kind"] == "window" and x.get("sill", 36) < (base["face"] if base else 0) + 1):
                stops_base.append(span)
                stops_rail.append(span)
            elif x["kind"] == "window":
                apron = 3.25 if o["window_style"] == "stool_apron" else 0.0
                low = x.get("sill", 32.0) - o["reveal"] - (cw if o["window_style"] == "picture_frame" else apron + 1.0)
                high = x.get("sill", 32.0) + x.get("height", 48.0) + o["reveal"] + cw
                if rail and low < o["chair_height"] + rail["face"] / 2 and high > o["chair_height"] - rail["face"] / 2:
                    stops_rail.append(span)
            # casing on this face
            if casing and x["kind"] in ("door", "cased_opening", "window"):
                _casing(R, x, op, e, side, o, lib, casing, cw)
        # base, chair rail, crown, frames along this side
        for prof, stops, joint, off, kind in ((base, stops_base, "cope", 1.5, "base"), (rail, stops_rail, "cope", 4.0, "chair_rail"),
                                              (crown, [], "cope", 7.0, "crown")):
            if not prof:
                continue
            proj = prof.get("projection") or prof["thick"]
            for a, b, t0, t1 in _runs(e, stops, L):
                at_start, at_end = a < 0.5, b > L - 0.5
                c0, x0 = _end_cut(e.get("start", "straight") if at_start else None, e.get("start_turn", 90), t0, proj)
                c1, x1 = _end_cut(e.get("end", "straight") if at_end else None, e.get("end_turn", 90), t1, proj)
                if at_start and e.get("start") == "inside":
                    c0 = "cope"
                if at_end and e.get("end") == "inside":
                    c1 = "square into corner"
                fixed = prof.get("fixed_stock")
                joint_w = "dowel end joint" if fixed else "scarf 45 (long pt)"
                lap = 0.0 if fixed else prof["thick"] / 2
                parts = _split(b - a + x0 + x1, (fixed - o["allowance"]) if fixed else max_stock, 0.0 if fixed else prof["thick"])
                for i, (s0, s1) in enumerate(parts):
                    ends = [c0 if i == 0 else joint_w, c1 if i == len(parts) - 1 else joint_w]
                    extra = (lap if i > 0 else 0) + (lap if i < len(parts) - 1 else 0)
                    pa, pb = a - x0 + s0, a - x0 + s1
                    note = f"spring {prof.get('spring', 45)} deg: cut upside down and backwards" if kind == "crown" else None
                    R.add(kind, prof, s1 - s0 + extra, ends, side, [_pt(p, d, max(pa, 0), off), _pt(p, d, min(pb, L), off)], note=note)
        if frame and L > 24:
            _frames(R, e, side, stops_rail, o, frame, base, rail)
    note = f"{room['id']} {name}: closet - base only" if closet else None
    return R.pieces, note


def _casing(R, x, op, e, side, o, lib, casing, cw):
    """one face of one opening"""
    p, d = e["a"], e["dir"]
    w = x["width"]
    h = x.get("height", 80.0)
    rv = o["reveal"]
    th = casing["thick"]
    mid = (op["s0"] + op["s1"]) / 2
    plan_head = [_pt(p, d, op["s0"] - rv - cw, 0.75), _pt(p, d, op["s1"] + rv + cw, 0.75)]
    leg_a = [_pt(p, d, op["s0"] - rv - cw / 2, 0.75), _pt(p, d, op["s0"] - rv - cw / 2, 3.0)]
    leg_b = [_pt(p, d, op["s1"] + rv + cw / 2, 0.75), _pt(p, d, op["s1"] + rv + cw / 2, 3.0)]
    oid = x["id"]
    if x["kind"] == "window":
        stool = PF.find(lib, o["stool"], "stool")
        if o["window_style"] == "picture_frame":
            L = h + 2 * rv + 2 * cw
            Wd = w + 2 * rv + 2 * cw
            R.add("casing", casing, L, ["mitre 45", "mitre 45"], side, leg_a, oid, "window leg (picture frame)")
            R.add("casing", casing, L, ["mitre 45", "mitre 45"], side, leg_b, oid, "window leg (picture frame)")
            R.add("head", casing, Wd, ["mitre 45", "mitre 45"], side, plan_head, oid, "window head (picture frame)")
            R.add("head", casing, Wd, ["mitre 45", "mitre 45"], side, plan_head, oid, "window sill casing (picture frame)")
            return
        leg = h + rv + (cw if o["casing_style"] == "mitred" else 0.0)
        top = "mitre 45" if o["casing_style"] == "mitred" else "square"
        for pl in (leg_a, leg_b):
            R.add("casing", casing, leg, ["square on the stool", top], side, pl, oid, "window leg")
        _head(R, casing, w, rv, cw, o, side, plan_head, oid, lib)
        if stool:
            R.add("stool", stool, w + 2 * rv + 2 * cw + 2 * o["horn"], ["horn notched", "horn notched"], side, plan_head, oid,
                  f"stool: {SC.show(o['horn'])} horns past the casing")
        R.add("apron", casing, w + 2 * rv + 2 * cw, ["return or square", "return or square"], side, plan_head, oid, "apron under the stool")
        return
    # door / cased opening
    if o["casing_style"] == "plinth_rosette":
        plinth = PF.find(lib, o["plinth"], "plinth")
        ph = (plinth or {}).get("height", 7.0)
        for pl in (leg_a, leg_b):
            R.add("casing", casing, h + rv - ph, ["square on the plinth", "square under the rosette"], side, pl, oid, "leg")
            if plinth:
                R.add("plinth", plinth, ph, ["square", "square"], side, pl, oid, "plinth block")
        _head(R, casing, w, rv, cw, o, side, plan_head, oid, lib)
        return
    leg = h + rv + (cw if o["casing_style"] == "mitred" else 0.0)
    top = "mitre 45" if o["casing_style"] == "mitred" else "square"
    for pl in (leg_a, leg_b):
        R.add("casing", casing, leg, ["square on the floor", top], side, pl, oid, "leg")
    _head(R, casing, w, rv, cw, o, side, plan_head, oid, lib)


def _head(R, casing, w, rv, cw, o, side, plan, oid, lib):
    if o["casing_style"] == "mitred":
        R.add("head", casing, w + 2 * rv + 2 * cw, ["mitre 45", "mitre 45"], side, plan, oid, "head")
    elif o["casing_style"] == "butt_head":
        R.add("head", casing, w + 2 * rv + 2 * cw + 1.0, ["square (1/2 in ear)", "square (1/2 in ear)"], side, plan, oid, "head over the legs")
    else:
        ros = PF.find(lib, o["rosette"], "rosette")
        R.add("head", casing, w + 2 * rv - 0.25, ["square to the rosette", "square to the rosette"], side, plan, oid, "head between rosettes")
        if ros:
            R.add("rosette", ros, ros["face"], ["square", "square"], side, plan, oid, "rosette (2 per face)", qty=2)


def _frames(R, e, side, stops, o, frame, base, rail):
    """wall frames between the base and the chair rail (or 32 in) on the open stretches of one side"""
    bottom = (base["face"] if base else 0.0) + 3.0
    top = (o["chair_height"] - rail["face"] / 2 - 3.0) if rail else 32.0
    fh = top - bottom
    if fh < 8:
        return
    p, d = e["a"], e["dir"]
    for a, b, _, _ in _runs(e, stops, e["length"]):
        S = b - a - 2 * o["frame_margin"]
        if S < 10:
            continue
        nfr = max(1, math.ceil((S + o["frame_gap"]) / (o["frame_max"] + o["frame_gap"])))
        fw = (S - (nfr - 1) * o["frame_gap"]) / nfr
        if fw < 8:
            continue
        for i in range(nfr):
            s0 = a + o["frame_margin"] + i * (fw + o["frame_gap"])
            pl = [_pt(p, d, s0, 2.5), _pt(p, d, s0 + fw, 2.5)]
            note = f"frame {i + 1} of {nfr}: {SC.show(fw)} wide x {SC.show(fh)} tall, bottom {SC.show(bottom)} off the floor"
            for _ in range(2):
                R.add("frame", frame, fw, ["mitre 45", "mitre 45"], side, pl, None, note + " (rail)")
            for _ in range(2):
                R.add("frame", frame, fh, ["mitre 45", "mitre 45"], side, pl, None, note + " (stile)")


def takeoff(bld, opts=None, rooms=None, lib=None):
    """the whole building (or the rooms listed) -> dict(pieces, rooms, notes, options)"""
    lib = lib or PF.library()
    o = opts or options()
    want = None if not rooms else {str(r).strip().lower() for r in rooms}
    pieces, notes, per = [], [], []
    many = len(M.all_levels(bld)) > 1
    for lv, r in ((lv, r) for lv in M.all_levels(bld) for r in lv["rooms"]):
        if r.get("skip"):
            notes.append(f"{r['id']} {r['name']}: skipped (Fixes)")
            continue
        if want and r["id"].lower() not in want and r["name"].lower() not in want:
            continue
        ps, note = room(r, lv, o, lib)
        if many:
            for q in ps:
                q["level"] = lv.get("name")
        if note:
            notes.append(note)
        pieces += ps
        lf = {}
        for q in ps:
            lf[q["kind"]] = lf.get(q["kind"], 0.0) + q["length"] * q["qty"] / 12.0
        per.append(dict(id=r["id"], name=r["name"], level=lv.get("name"), pieces=sum(q["qty"] for q in ps),
                        lf={k: round(v, 1) for k, v in lf.items()}))
    return dict(pieces=pieces, rooms=per, notes=notes, options={k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in o.items()})
