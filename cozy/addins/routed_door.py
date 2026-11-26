"""ROUTED ONE-PIECE DOOR (Add-ins A 10-20): a cabinet door routed from ONE solid board - a groove profile cut a frame-width in from
its edges gives the frame-and-panel look without a frame. Our own version of what the KerfDoors add-in does (an order list in, doors
nested onto boards, CAM out), written fresh on Joe's rules:

  * SOLID WOOD ONLY (pine by default; the shop's materials say what is wood) - KerfDoors is an MDF tool, ours never is;
  * the door's grain runs UP the door (along its height): on the board the height lies along X, the board's grain;
  * WOOD MOVEMENT ALWAYS: a one-piece door moves across its width - the answer gives the movement each side and the reveal to
    leave; a door wider than WIDE_WARN gets a "battens on the back" note, wider than WIDEST is refused (cups);
  * profiles: shaker (the field recessed 1/8 inside the frame line, flat bit), v_groove (one 90 deg V line), cove (a 1/4 ball line),
    double (two V lines 3/8 apart); an optional chamfer round the front edge; 35 mm cup-hinge holes in the BACK face (flip setup);
  * every door is nested on the boards with the true-shape nester (grain locked, 0 / 180 deg only), each board one vector job with
    its ops: frame profile, edge, hinge cups, cut-out - Why lines, lights, own audit + CozyCheck as every vector job.

Doors: [{name, qty, w, h}] in inches. Order list text: one door per line "qty x width x height name" ("2 x 15 x 30 Upper"), commas
work too ("2, 15, 30, Upper"); sizes take fractions (15-1/2)."""
import math
import re

PROFILES = ("shaker", "v_groove", "cove", "double")
EDGES = ("chamfer", "none")
HINGES = ("left", "right", "none")
WIDE_WARN = 18.0
WIDEST = 24.0
MAX_LEN = 43.5            # a blank 2 in off both fences on the 47.5 bed
CUP_D = 35.0 / 25.4       # 35 mm European cup
CUP_DEPTH = 0.5
CUP_IN = 22.5 / 25.4      # cup centre from the hinge edge (35 mm cup, 5 mm boring distance)
CUP_END = 3.0             # cup centres from the door's top and bottom


def parse_orders(orders):
    """the order list (text, or a list of dicts / [qty, w, h, name]) -> [{name, qty, w, h}]"""
    from ..units import parse
    rows = []
    if isinstance(orders, str):
        for n, line in enumerate(orders.replace(";", "\n").replace("|", "\n").splitlines()):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.fullmatch(r"(\d+)\s*[xX*,]\s*([\d./-]+)\s*[xX,]\s*([\d./-]+)\s*,?\s*(.*)", line)
            if not m:
                raise ValueError(f"order line {n + 1} {line!r}: qty x width x height [name] (2 x 15 x 30 Upper)")
            rows.append(dict(qty=m.group(1), w=m.group(2), h=m.group(3), name=m.group(4).strip() or f"Door {len(rows) + 1}"))
    else:
        for r in orders or []:
            rows.append(dict(zip(("qty", "w", "h", "name"), r)) if isinstance(r, (list, tuple)) else dict(r))
    out = []
    for r in rows:
        try:
            q = int(float(r.get("qty", 1)))
        except (TypeError, ValueError):
            raise ValueError(f"{r.get('name')}: qty {r.get('qty')!r} is not a whole number")
        w, h = parse(r["w"]), parse(r["h"])
        if q < 1 or q > 50:
            raise ValueError(f"{r.get('name')}: qty 1 .. 50")
        out.append(dict(name=str(r.get("name") or f"Door {len(out) + 1}")[:40], qty=q, w=round(w, 4), h=round(h, 4)))
    if not out:
        raise ValueError("the order list is empty: one door per line, qty x width x height name")
    return out


def check(doors, t, frame, profile, shop, material):
    """-> (refusals, notes, movement each side per door name)"""
    from ..vector import boxmaker as BX
    bad, notes, move = [], [], {}
    if profile not in PROFILES:
        bad.append(f"profile: one of {PROFILES}")
    if not (0.5 <= t <= 1.25):
        bad.append("doors 1/2 .. 1-1/4 thick (one board)")
    for d in doors:
        w, h = d["w"], d["h"]
        if w < 2 * frame + 2 or h < 2 * frame + 2:
            bad.append(f"{d['name']}: {w:g} x {h:g} leaves no panel inside a {frame:g} frame")
        if h > MAX_LEN or w > MAX_LEN:
            bad.append(f"{d['name']}: {h:g} long - one setup takes 43-1/2 at most (two doors, or the saw and a frame-and-panel door)")
        if w > WIDEST:
            bad.append(f"{d['name']}: {w:g} wide - a one-piece solid door wider than {WIDEST:g} cups; make it frame-and-panel (New Door)")
        try:
            m, _ = BX.movement(w, material, shop)
        except ValueError as e:
            bad.append(str(e))
            break
        move[d["name"]] = round(m, 4)
        if w > WIDE_WARN:
            notes.append(f"{d['name']}: {w:g} wide - screw two battens across the back in slotted holes (Joe to confirm)")
    return bad, notes, move


def door_poly(d):
    """the door as a nester part: X = its height (the grain), Y = its width"""
    from shapely.geometry import box
    return box(0, 0, d["h"], d["w"])


def boards_of(text):
    """'43.5 x 24' or '43.5 x 24, 36 x 12' (L along the grain x W) -> [{name, l, w, repeat}] (the first repeats as stock)"""
    from ..units import parse
    out = []
    for k, s in enumerate(str(text).replace(";", ",").split(",")):
        s = s.strip()
        if not s:
            continue
        m = re.fullmatch(r"([0-9./ -]+?)\s*x\s*([0-9./ -]+)", s)
        if not m:
            raise ValueError(f"board {s!r}: length x width (43.5 x 24)")
        l, w = parse(m.group(1)), parse(m.group(2))
        if l > MAX_LEN + 1e-9 or w > MAX_LEN + 1e-9:
            raise ValueError(f"board {s}: 43-1/2 x 43-1/2 at most on the bed")
        out.append(dict(name=f"Board {k + 1}", l=l, w=w, repeat=(k == 0)))
    if not out:
        raise ValueError("boards: length x width (43.5 x 24)")
    return out


def nest(doors, boards, gap=0.75, margin=0.5):
    """every door copy on the boards -> (sheets [{board, doors [{name, copy, x0, y0, x1, y1, angle}]}], unplaced)"""
    from ..nest import nester
    parts = []
    for d in doors:
        for c in range(d["qty"]):
            parts.append(dict(id=f"{d['name']}#{c + 1}", poly=door_poly(d), grain=True, door=d, copy=c + 1))
    by_id = {p["id"]: p for p in parts}
    r = nester.nest_best(parts, boards, gap=gap, margin=margin, dia=0.25)
    sheets = []
    for s in r["sheets"]:
        items = []
        for pl in s["placements"]:
            p = by_id[pl["id"]]
            x0, y0, x1, y1 = pl["poly"].bounds
            items.append(dict(name=p["door"]["name"], copy=p["copy"], w=p["door"]["w"], h=p["door"]["h"], x0=round(x0, 4), y0=round(y0, 4),
                              x1=round(x1, 4), y1=round(y1, 4), angle=pl["angle"]))
        sheets.append(dict(board=dict(s["board"]), doors=items))
    return sheets, r["unplaced"]


def hinge_cups(item, side):
    """cup centres (board coordinates) on the hinge edge of one placed door: at angle 0 the door's top is +X and its LEFT edge (seen
    from the front, face up) is +Y; at 180 both turn"""
    if side == "none":
        return []
    n = 2 if item["h"] <= 40 else 3 if item["h"] <= 60 else 4
    xs = [item["x0"] + CUP_END + k * (item["h"] - 2 * CUP_END) / (n - 1) for k in range(n)]
    left_high = item["angle"] % 360 == 0
    on_high = (side == "left") == left_high
    y = item["y1"] - CUP_IN if on_high else item["y0"] + CUP_IN
    return [(round(x, 4), round(y, 4)) for x in xs]
