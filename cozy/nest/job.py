"""The NESTED JOB document (3m): parts from a cut list / design / vectors -> sheets or real boards on the Do-It-All bed -> one cut-out
program per sheet (and per bit), through the same vector CAM workspace (Why lines, Joe's choices, lights, own audit + CozyCheck).

recipe (kind "nest_job"):
  name, material, thickness
  parts     [{id, name, qty, w, l, grain ("L" = locked: 0/180 only, "free"), shape (vectors in part coords, X = grain) or None, source}]
  boards    {"sheet": {w, l}} (as many as needed) or {"boards": [{name, w, l, defects: [[x0, y0, x1, y1], ...]}]} (each board once)
  place     {x, y}  where a board's front-left corner sits in G54 (default 2, 2 = the 2x3x4 block off both fences)
  rules     {gap, margin, dog_holes: "keepout" | "only_used", holddown: "vacudogs" | "clamps"}
  layout    the nesting result (written by nest_run): sheets -> placements {part, copy, angle, dx, dy}
  ops       [{"id": "cut", "type": "profile", ...}]  the cut-out op every sheet runs (Joe's choices on it apply to every sheet)
  cam       {date, overrides}"""
import copy
import math
import os

import numpy as np
from shapely import affinity
from shapely.geometry import Polygon, box

from ..libs.shop import Shop
from ..post import redline as _RL
from ..units import IDC_CHECKLIST_LINE, frac as _frac, parse as _size
from ..vector import geom as G
from . import bed as BED
from . import nester as N

BIT_DIA = 0.25


_BRAND_ESTIMATE = "Bois D'Arc Design estimate"   # app name lives in a constant: its apostrophe cannot sit inside the f-string's single-quoted expression (3.11)


def bed_envelope(recipe=None, shop=None):
    """Real cutting-area envelope (max_x, max_y, label) for the recipe's machine profile (Cash 47-1/2 x 47-1/2,
    Tango 49 x 49-3/8, or any selected machine in shopdata/machines)."""
    sh = shop or Shop()
    raw = (recipe or {}).get("machine")
    m = None
    if raw:
        try:
            mid = _RL.machine_id(raw)
        except ValueError:
            mid = str(raw)
        m = sh.machine(mid)
    if m is None:
        m = sh.machine() or {}
    ca = m.get("cutting_area") or {}
    mx = float(ca.get("x", 47.5))
    my = float(ca.get("y", 47.5))
    label = m.get("short") or ("Tango" if _RL.machine_id(raw) == _RL.TANGO_ID else "Cash")
    return mx, my, label


def _fit_place(recipe, max_l, max_w, max_x, max_y):
    """Keep the 2x3x4 block (2 in off both fences) whenever the sheet/board fits with it; pull toward 0 (against the
    fence) when the sheet/board uses more of the machine's bed envelope up to (max_x, max_y)."""
    pl = dict(recipe.get("place") or dict(x=2.0, y=2.0))
    bx = float(pl.get("x", 2.0))
    by = float(pl.get("y", 2.0))
    if max_l <= max_x - 2.0 + 1e-6:
        bx = max(bx, 2.0) if bx == 0.0 else bx
    if bx + max_l > max_x + 1e-6:
        bx = 0.0 if max_x - max_l < 0.25 else round(max(0.0, max_x - max_l), 4)
    if max_w <= max_y - 2.0 + 1e-6:
        by = max(by, 2.0) if by == 0.0 else by
    if by + max_w > max_y + 1e-6:
        by = 0.0 if max_y - max_w < 0.25 else round(max(0.0, max_y - max_w), 4)
    return dict(x=bx, y=by)

def new_recipe(name, material="pine", thickness=0.75):
    t = _size(thickness)
    if not 0.0625 <= t <= 2.0:
        raise ValueError(f"sheet thickness {t} in is outside 1/16 .. 2 in")
    return dict(kind="nest_job", name=str(name), material=material, thickness=t, parts=[], boards=dict(sheet=dict(w=45.0, l=45.0)),
                place=dict(x=2.0, y=2.0), rules=dict(gap=0.375, margin=0.25, dog_holes="keepout", holddown="clamps"),
                layout=None, ops=[dict(id="cut", type="profile", objects=[], label="Cutout")], cam=dict(overrides={}))


def _part_poly(p):
    if p.get("shape"):
        reg = G.regions(p["shape"])
        if reg.is_empty:
            raise ValueError(f"part {p['name']}: its shape has no closed outline")
        x0, y0, _, _ = reg.bounds
        return affinity.translate(reg, -x0, -y0)
    return box(0, 0, float(p["l"]), float(p["w"]))


def add_parts(cozy, recipe, source, qty=1, grain=None, shape=None, name=None, w=None, l=None):
    r = copy.deepcopy(recipe)
    T = r["thickness"]
    rows = []
    if source == "rect":
        rows.append(dict(name=name or f"part{len(r['parts']) + 1}", qty=int(qty), w=_size(w), l=_size(l), grain=grain or "L", shape=None, source="rect"))
    elif source == "shape":
        reg = G.regions(shape)
        x0, y0, x1, y1 = reg.bounds
        rows.append(dict(name=name or f"shape{len(r['parts']) + 1}", qty=int(qty), w=round(y1 - y0, 4), l=round(x1 - x0, 4), grain=grain or "L",
                         shape=shape, source="shape"))
    elif os.path.exists(source):
        from ..io import recipes
        d = recipes.read_parts(source)
        for p in d["parts"]:
            if abs(p["T"] - T) > 0.02 or p["species"] != r["material"]:
                continue
            rows.append(dict(name=p["name"], qty=p["qty"] * int(qty), w=p["W"], l=p["L"], grain=grain or p["grain"], shape=None,
                             source=os.path.basename(source)))
    elif cozy.store.exists(source):
        for p in cozy.cut_list(source):
            if abs(float(p["T"]) - T) > 0.02:
                continue
            rows.append(dict(name=p["part"], qty=int(p["qty"]) * int(qty), w=float(p["W"]), l=float(p["L"]), grain=grain or "L", shape=None,
                             source=f"cut list of {source}"))
    else:
        raise FileNotFoundError(f"{source}: not a file, not a Cozy document, not 'rect' / 'shape'")
    if not rows:
        raise ValueError(f"nothing in {source} is {T} in {r['material']}")
    max_x, max_y, mach_label = bed_envelope(r, getattr(cozy, "shop", None))
    margin = float(r["rules"]["margin"])
    fit_x, fit_y = max_x - 2 * margin, max_y - 2 * margin
    for row in [x for x in rows if (x["grain"] == "L" and (x["l"] > fit_x or x["w"] > fit_y)) or
                (x["grain"] != "L" and not ((x["l"] <= fit_x and x["w"] <= fit_y) or (x["w"] <= fit_x and x["l"] <= fit_y)))]:
        r.setdefault("set_aside", []).append(dict(name=row["name"], qty=row["qty"], w=row["w"], l=row["l"],
                                                  why=f"bigger than the {_frac(fit_x)} x {_frac(fit_y)} in that fits on {mach_label} ({_frac(max_x)} x {_frac(max_y)} in bed less margins) - tile it (tile_plan) or cut it on the saw"))
        rows.remove(row)
    for row in rows:
        if row["grain"] not in ("L", "free"):
            raise ValueError("grain: L (locked along the part's length) or free")
        row["id"] = f"p{len(r['parts']) + 1}"
        _part_poly(row)
        r["parts"].append(row)
    r["layout"] = None                                     # the old layout no longer matches the parts
    return r


USABLE = 47.5          # Cash's full cutting-area envelope (machine profiles govern per-machine limits in bed_envelope)


def _wl(d, what):
    """a board / sheet's width and length: w, and l (h and length are accepted for l - #221, a sheet {w, h} was a KeyError)"""
    extra = set(d) - {"name", "w", "l", "h", "length", "width", "defects", "repeat"}
    if extra:
        raise ValueError(f"{what}: unknown key(s) {sorted(extra)} - give w and l (inches)")
    w = d.get("w", d.get("width"))
    l_ = d.get("l", d.get("h", d.get("length")))
    if w is None or l_ is None:
        raise ValueError(f"{what}: give w and l (inches), e.g. {{\"w\": 24, \"l\": 45}}")
    return _size(w), _size(l_)


def set_boards(recipe, boards=None, sheet=None, shop=None):
    r = copy.deepcopy(recipe)
    max_x, max_y, mach_label = bed_envelope(r, shop)
    if boards:
        bl = []
        for k, b in enumerate(boards):
            name = b.get("name", f"board {k + 1}")
            w, l_ = _wl(b, name)
            d = dict(name=name, w=w, l=l_, defects=[[_size(v) for v in q] for q in b.get("defects", [])])
            if d["l"] > max_x + 1e-6 or d["w"] > max_y + 1e-6:
                raise ValueError(f"{d['name']} {_frac(d['l'])} x {_frac(d['w'])} in is bigger than {mach_label}'s {_frac(max_x)} x {_frac(max_y)} in "
                                 "bed envelope - cut it to length or tile")
            bl.append(d)
        r["boards"] = dict(boards=bl)
        r["place"] = _fit_place(r, max(d["l"] for d in bl), max(d["w"] for d in bl), max_x, max_y)
    else:
        w, l_ = _wl(sheet, "sheet") if sheet else (45.0, 45.0)
        if l_ > max_x + 1e-6 or w > max_y + 1e-6:
            raise ValueError(f"a sheet is at most {_frac(max_x)} x {_frac(max_y)} in ({mach_label} bed envelope)")
        r["boards"] = dict(sheet=dict(w=w, l=l_))
        r["place"] = _fit_place(r, l_, w, max_x, max_y)
    r["layout"] = None
    return r


def run(cozy, doc, recipe, gap=None, holddown="clamps"):
    """nest the parts; the layout is stored in the recipe (a new version) - the vector CAM then cuts each sheet"""
    r = copy.deepcopy(recipe)
    if not r["parts"]:
        raise ValueError("no parts yet (nest_parts_from)")
    if gap is not None:
        r["rules"]["gap"] = _size(gap)
    if holddown not in ("vacudogs", "clamps"):
        raise ValueError("holddown: vacudogs or clamps")
    r["rules"]["holddown"] = holddown
    bedd = BED.describe(holddown)
    if r["rules"].get("dog_holes", "keepout") != "keepout":
        bedd["dog_holes"] = []
    parts = []
    for p in r["parts"]:
        P = _part_poly(p)
        for c in range(int(p["qty"])):
            parts.append(dict(id=f"{p['id']}#{c + 1}", poly=P, grain=p["grain"] == "L"))
    if "boards" in r["boards"]:
        boards = [dict(b, repeat=False) for b in r["boards"]["boards"]]
    else:
        s = r["boards"]["sheet"]
        boards = [dict(name="sheet", w=s["w"], l=s["l"], defects=[], repeat=True)]
    bx, by = r["place"]["x"], r["place"]["y"]
    bl = []

    def kfn(i):
        b = boards[min(i, len(boards) - 1)] if boards[0].get("repeat") is False else boards[0]
        return N.keepouts_on_board(bedd, (bx, by), b["l"], b["w"], BIT_DIA)
    res = N.nest_best(parts, boards, gap=r["rules"]["gap"], margin=r["rules"]["margin"], dia=BIT_DIA, keepouts_fn=kfn)
    free_holes = None
    if bedd["dog_holes"]:                                   # what the strict dog-hole rule costs: the same nest with the holes free
        b2 = dict(bedd, dog_holes=[])
        alt = N.nest_best(parts, boards, gap=r["rules"]["gap"], margin=r["rules"]["margin"], dia=BIT_DIA,
                          keepouts_fn=lambda i: N.keepouts_on_board(b2, (bx, by), boards[0]["l"], boards[0]["w"], BIT_DIA))
        free_holes = dict(sheets=len(alt["sheets"]), unplaced=len(alt["unplaced"]))
    T = r["thickness"]
    sheets = []
    for k, s in enumerate(res["sheets"]):
        b = s["board"]
        area = b["l"] * b["w"]
        used = sum(p["poly"].area for p in s["placements"])
        sheets.append(dict(index=k + 1, board=dict(name=b["name"], w=b["w"], l=b["l"], defects=b.get("defects", [])),
                           placements=[dict(part=p["id"].split("#")[0], copy=int(p["id"].split("#")[1]), angle=p["angle"], dx=p["dx"], dy=p["dy"])
                                       for p in s["placements"]],
                           yield_pct=round(100 * used / area, 1), board_feet=round(area * T / 144.0, 2), part_board_feet=round(used * T / 144.0, 2),
                           offcuts=N.offcuts(s["free"])))
        bl.append(b)
    summary = dict(sheets=len(sheets), parts_placed=sum(len(s["placements"]) for s in sheets), unplaced=res["unplaced"],
                   set_aside=r.get("set_aside", []),
                   yield_pct=round(100 * sum(s["part_board_feet"] for s in sheets) / max(1e-9, sum(s["board_feet"] for s in sheets)), 1),
                   board_feet=round(sum(s["board_feet"] for s in sheets), 2), part_board_feet=round(sum(s["part_board_feet"] for s in sheets), 2),
                   variant=res.get("variant"), if_dog_holes_free=free_holes)
    r["layout"] = dict(sheets=sheets, summary=summary, bed=dict(dog_holes=r["rules"].get("dog_holes"), holddown=holddown,
                                                                assumptions=bedd["assumptions"]))
    return r


def placed_polys(recipe, sheet):
    """the placed part outlines of one sheet in G54"""
    parts = {p["id"]: p for p in recipe["parts"]}
    out = []
    bx, by = recipe["place"]["x"], recipe["place"]["y"]
    for pl in sheet["placements"]:
        P = _part_poly(parts[pl["part"]])
        P = affinity.rotate(P, pl["angle"], origin=(0, 0), use_radians=False)
        P = affinity.translate(P, pl["dx"] + bx, pl["dy"] + by)
        out.append((pl, P))
    return out


# ------------------------------------------------------------------------------------------------ CAM through the vector workspace
def planner(cozy, doc):
    from ..post.masso import program_name
    from ..vector import workspace as W
    import datetime
    r = cozy.store.recipe(doc)
    if r.get("kind") != "nest_job":
        raise ValueError(f"{doc} is not a nested job")
    if not r.get("layout"):
        raise ValueError(f"{doc}: not nested yet (nest_run)")
    from .. import rundate as _RD
    date = r.get("cam", {}).get("date") or _RD.job_date()  # (DATE-1: the run's date)
    T = r["thickness"]
    bx, by = r["place"]["x"], r["place"]["y"]
    op = next(o for o in r["ops"] if o["id"] == "cut")
    setups = []
    for s in r["layout"]["sheets"]:
        polys = placed_polys(r, s)
        vecs = []
        for pl, P in polys:
            vecs += G.from_polygon(P, layer=f"{pl['part']}#{pl['copy']}")
        fake = dict(r, stock=dict(t=T), objects=[])
        eff, why, region, closed = W.helper_op(cozy, fake, dict(op, objects=["sheet"]), vecs)
        b = s["board"]
        stock = (bx, by, bx + b["l"], by + b["w"], T)
        keep = []
        bedd = BED.describe(r["layout"]["bed"]["holddown"])
        if r["layout"]["bed"].get("dog_holes") == "keepout":
            for (x, y) in bedd["dog_holes"]:
                if bx - 1 <= x <= bx + b["l"] + 1 and by - 1 <= y <= by + b["w"] + 1:
                    keep.append(dict(type="circle", name="dog hole", x=x, y=y, r=bedd["dog_keepout_dia_in"] / 2.0, floor=-T))
        hs = bedd["vacudog_seal_in"] / 2.0
        for (x, y) in bedd["vacudogs"]:
            if bx <= x <= bx + b["l"] and by <= y <= by + b["w"]:
                keep.append(dict(type="rect", name="VacuDog seal", rect=[x - hs, y - hs, x + hs, y + hs], floor=-T))
        for (x0, y0, x1, y1) in bedd.get("mag_pockets", []):
            if x1 >= bx and x0 <= bx + b["l"] and y1 >= by and y0 <= by + b["w"]:
                keep.append(dict(type="rect", name="mag lock (steel face)", rect=[x0, y0, x1, y1], floor=-T))
        label = f"Sheet {s['index']} Cutout"
        p = dict(id=f"sheet{s['index']}/cut", op="cut", kind="profile", eff=eff, why=why, geo=W._h(vecs), prov={}, vectors=vecs, label=label,
                 tool=eff["tool"], part="main", file=program_name(f"{r['name']} {label}", date, machine=W.name_machine(r)))
        place_desc = (f"front-left corner {_frac(bx)} in off the left fence and {_frac(by)} in off the front fence (2x3x4 block)"
                      if (bx > 0 and by > 0) else
                      f"front-left corner against the {'left and front fences' if (bx == 0 and by == 0) else f'fences (X {_frac(bx)} in, Y {_frac(by)} in)'}")
        setups.append(dict(id=f"S-sheet{s['index']}", label=f"{r['name']} sheet {s['index']} ({b['name']})", stock=stock, keepouts=keep,
                           programs=[p], date=date, job=r["name"],
                           zero="X0 Y0 = the front-left FENCE corner (Do-It-All bed); Z0 = the board TOP",
                           setup=(f"{b['name']} {_frac(b['l'])} x {_frac(b['w'])} x {_frac(T)} in {r['material']}, GRAIN LEFT-RIGHT (along X), {place_desc}, "
                                  f"held by {r['layout']['bed']['holddown']} - no dog in any hole under the board except the stops"),
                           sheet=s))
    return dict(doc=doc, date=date, name=r["name"], material=r["material"], setups=setups)


def set_choice(cozy, doc, op_id, field, value):
    from ..vector import workspace as W
    with W.doc_lock(doc):
        return W.set_choice(cozy, doc, op_id, field, value)


def result(cozy, doc):
    r = cozy.store.recipe(doc)
    if not r.get("layout"):
        raise ValueError(f"{doc}: not nested yet (nest_run)")
    out = dict(r["layout"])
    out["pictures"] = [picture(cozy, doc, r, s) for s in r["layout"]["sheets"]]
    return out


def picture(cozy, doc, r, s):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Rectangle
    bedd = BED.describe(r["layout"]["bed"]["holddown"])
    max_x, max_y, _ = bed_envelope(r, getattr(cozy, "shop", None))
    fig, ax = plt.subplots(figsize=(9, 9))
    ax.add_patch(Rectangle((0, 0), max_x, max_y, fill=False, ec="#888", lw=1))
    ax.plot([0, max_x], [0, 0], color="#333", lw=5)
    ax.plot([0, 0], [0, max_y], color="#333", lw=5)
    for (x, y) in bedd["dog_holes"]:
        ax.add_patch(Circle((x, y), 0.39, fc="#ddd", ec="#999"))
    bx, by = r["place"]["x"], r["place"]["y"]
    b = s["board"]
    ax.add_patch(Rectangle((bx, by), b["l"], b["w"], fc="#e8c99a", ec="#8a6a3a", lw=1.5))
    for d in b.get("defects", []):
        ax.add_patch(Rectangle((bx + d[0], by + d[1]), d[2] - d[0], d[3] - d[1], fc="#7a4a2a", ec="none", alpha=0.8))
    for pl, P in placed_polys(r, s):
        for poly in G.polys(P):
            xs, ys = poly.exterior.xy
            ax.fill(xs, ys, fc="#c8955a", ec="#3b2a18", lw=1)
            for h in poly.interiors:
                xs, ys = h.xy
                ax.fill(xs, ys, fc="#e8c99a", ec="#3b2a18", lw=1)
            c = poly.representative_point()
            name = next(p["name"] for p in r["parts"] if p["id"] == pl["part"])
            ax.text(c.x, c.y, f"{name}\n{pl['angle']} deg", ha="center", va="center", fontsize=7)
    for (x, y) in bedd["vacudogs"]:
        sz = bedd["vacudog_seal_in"]
        ax.add_patch(Rectangle((x - sz / 2, y - sz / 2), sz, sz, fill=False, ec="#2a6ad0", lw=1, ls="--"))
    for o in s["offcuts"]:
        ax.add_patch(Rectangle((bx + o["x0"], by + o["y0"]), o["l"], o["w"], fill=False, ec="#2a8a2a", lw=1, ls=":"))
    ax.set_xlim(-1, max_x + 1.0)
    ax.set_ylim(-1, max_y + 1.0)
    ax.set_aspect("equal")
    ax.set_title(f"{r['name']} - sheet {s['index']}: {len(s['placements'])} parts, yield {s['yield_pct']} %, grain left-right", fontsize=10)
    ax.set_xlabel("X (in, G54 = front-left fence corner)")
    path = cozy.store.p(doc, "nest", f"sheet {s['index']}.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=100, facecolor="white")
    plt.close(fig)
    return path


def readfirst(cozy, doc, tree, state, out):
    """READ FIRST for a nested job: one section per sheet (board, placement, grain, hold-down, keep-outs, the program), yield + board
    feet, offcuts to keep, the job time; CUT LIST of the parts + the boards to bring"""
    import shutil
    from .. import quote as Q
    from ..units import frac
    from ..vector import bits as B
    r = cozy.store.recipe(doc)
    lay = r["layout"]
    q = Q.quote(cozy, doc)
    from ..vector import readfirst as RF
    _tango = RF._RL.machine_id(r.get("machine")) == RF._RL.TANGO_ID
    L = [f"# {r['name']} - READ FIRST ({'Tango' if _tango else 'Cash'}, Bois D'Arc Design nested job, {tree['date']})", "",
         RF.machine_line(r), "",          # TASK_015: the same machine banner as vector_publish, first thing
         "**First run of every program: AIR PASS, then the wood.** Pine proves fit and geometry only.", "",
         "**Every program passed** its own audit (the program read back and cut in a simulated board: no part touched, every part cut free "
         "except its tabs) and CozyCheck (Masso words, travel, rapids into wood, bit load, plunges, floor, keep-outs over the dog holes)"
         + (" and the Redline gate (Tango - name, .ngc, G54 first, no canned cycles or tool-length words)." if _tango else "."), "",
         f"**{lay['summary']['sheets']} sheet(s), {lay['summary']['parts_placed']} parts, yield {lay['summary']['yield_pct']} %** "
         f"({lay['summary']['part_board_feet']} of {lay['summary']['board_feet']} board feet in parts).", ""]
    for a in lay["summary"].get("set_aside", []):
        L.append(f"- **Set aside:** {a['name']} x{a['qty']} ({frac(a['l'])} x {frac(a['w'])}) - {a['why']}.")
    if lay["summary"].get("set_aside"):
        L.append("")
    if lay["summary"]["unplaced"]:
        L += [f"**NOT PLACED (no room): {', '.join(lay['summary']['unplaced'])}**", ""]
    pics = []
    for s, ts in zip(lay["sheets"], tree["setups"]):
        b = s["board"]
        prog = ts["programs"][0]
        rec = state[prog["id"]]
        L += [f"## Sheet {s['index']} - {b['name']} {frac(b['l'])} x {frac(b['w'])} x {frac(r['thickness'])} in {r['material']}", "",
              (f"- **Place it:** grain LEFT-RIGHT, front-left corner {frac(r['place']['x'])} in off the left fence and {frac(r['place']['y'])} in off the front "
               "fence (2x3x4 block). **No dogs in the holes under the board** - the cuts keep clear of every hole anyway."
               if (r["place"]["x"] > 0 and r["place"]["y"] > 0) else
               f"- **Place it:** grain LEFT-RIGHT, front-left corner at X {frac(r['place']['x'])} in, Y {frac(r['place']['y'])} in against the fence(s). "
               "**No dogs in the holes under the board** - the cuts keep clear of every hole anyway."),
              f"- **Zero:** {ts['zero']}.",
              ("- **Hold-down:** the rail vises / mag locks grip the board's EDGES from the side - nothing on the top face: parts come within "
               f"{frac(r['rules']['margin'])} in of the edges." if lay["bed"]["holddown"] == "clamps" else
               "- **Hold-down:** VacuDogs under the board (their seals are keep-outs: no cut crosses them)."),
              f"- **Program:** {prog['file']} - T{prog['tool']} {B.bit(prog['tool'])['label']}, {rec.get('masso_min', 0):.0f} min ({_BRAND_ESTIMATE if _tango else 'Masso estimate'}); "
              f"{prog['settings'].get('tabs', 0)} tabs per part: cut them and sand.",
              f"- **Yield:** {s['yield_pct']} % ({s['part_board_feet']} of {s['board_feet']} bf).",
              "- **Offcuts to keep:** " + (", ".join(f"{frac(o['l'])} x {frac(o['w'])} in at ({frac(o['x0'])}, {frac(o['y0'])})" for o in s["offcuts"]) or "none worth keeping"),
              "", "| Part | Copy | Turned | At (board X, Y) |", "|---|---|---|---|"]
        names = {p["id"]: p["name"] for p in r["parts"]}
        for pl in s["placements"]:
            L.append(f"| {names[pl['part']]} | {pl['copy']} | {pl['angle']} deg | {frac(pl['dx'])} in, {frac(pl['dy'])} in |")
        L.append("")
        pic = picture(cozy, doc, r, s)
        dst = os.path.join(out, f"{r['name']} - sheet {s['index']} layout.png")
        shutil.copy2(pic, dst)
        pics.append(dst)
        if rec.get("picture") and os.path.exists(rec["picture"]):
            dst2 = os.path.join(out, f"{r['name']} - sheet {s['index']} simulated wood.png")
            shutil.copy2(rec["picture"], dst2)
            pics.append(dst2)
    L += ["## Why each choice (the cut-out, every sheet)", ""]
    for k, v in tree["setups"][0]["programs"][0]["why"].items():
        L.append(f"- {k}: {v}")
    L += ["", "## Job time (Bois D'Arc Design estimate)", "", f"- {q['sentence']}.", "",
          "## Assumptions to check", ""] + [f"- {a}" for a in lay["bed"]["assumptions"]] + [""]
    with open(os.path.join(out, "READ FIRST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    C = [IDC_CHECKLIST_LINE, "", f"# {r['name']} - Cut List", "", "| Part | Qty | T | W | L | Grain | From |", "|---|---|---|---|---|---|---|"]
    for p in r["parts"]:
        C.append(f"| {p['name']} | {p['qty']} | {frac(r['thickness'])} in | {frac(p['w'])} in | {frac(p['l'])} in | {'along L' if p['grain'] == 'L' else 'free'} | {p['source']} |")
    C += ["", "## Boards to bring", ""]
    for s in lay["sheets"]:
        b = s["board"]
        C.append(f"- Sheet {s['index']}: {b['name']} {frac(b['l'])} x {frac(b['w'])} x {frac(r['thickness'])} in {r['material']}, flat, planed"
                 + (f", defects marked at {b['defects']}" if b.get("defects") else ""))
    with open(os.path.join(out, "CUT LIST.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(C) + "\n")
    return [os.path.join(out, "READ FIRST.md"), os.path.join(out, "CUT LIST.md")] + pics


def sheets_from(cozy, source):
    """parts grouped by thickness + species (one sheet group each) from a Cozy document's cut list or a design layout.json"""
    if os.path.exists(source):
        from ..io import recipes
        parts = recipes.read_parts(source)["parts"]
        rows = [dict(name=p["name"], qty=p["qty"], T=p["T"], W=p["W"], L=p["L"], species=p["species"]) for p in parts]
    else:
        mat = cozy.store.recipe(source).get("material", "pine")
        rows = [dict(name=p["part"], qty=p["qty"], T=float(p["T"]), W=float(p["W"]), L=float(p["L"]), species=mat) for p in cozy.cut_list(source)]
    groups = {}
    for p in rows:
        k = (round(p["T"], 4), p["species"])
        g = groups.setdefault(k, dict(T=k[0], species=k[1], parts=[], qty=0, area_in2=0.0))
        g["parts"].append(p)
        g["qty"] += p["qty"]
        g["area_in2"] += p["qty"] * p["W"] * p["L"]
    out = sorted(groups.values(), key=lambda g: (g["species"], g["T"]))
    for g in out:
        g["board_feet_parts"] = round(g["area_in2"] * g["T"] / 144.0, 2)
        g["sheets_45_min"] = max(1, math.ceil(g["area_in2"] / (45 * 45 * 0.8)))
        too_big = [p["name"] for p in g["parts"] if max(p["L"], p["W"]) > 45.0]
        if too_big:
            g["too_big_for_the_bed"] = too_big
    return out


__all__ = ["new_recipe", "add_parts", "set_boards", "run", "planner", "readfirst", "result", "sheets_from", "Polygon", "np"]
