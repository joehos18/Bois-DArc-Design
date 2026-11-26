"""Door, window, room and material schedules of a Bois D'Arc Design building (10-20) -> row dicts, CSV and one PDF.

  doors(b)      mark D1.., name, level, wall, unit W x H, rough opening, swing, head height, notes
  windows(b)    mark WN1.., unit, rough opening, sill + head heights, glass area, the IRC R310 egress check (INFO ONLY: it assumes a
                casement, whose clear opening is about the glass size - a double-hung clears about half of that)
  rooms(b)      area (inside the drywall), perimeter, ceiling height, finish
  materials(b)  per material: the area of one face of every layer it is in (walls, gable infill, floors, roofs), the order count -
                OSB / plywood / drywall 4x8 sheets (area / 32 x 1.10 waste, rounded up), siding and roofing squares (100 sq ft
                x 1.10), concrete cubic yards; ceilings (the rooms' areas) are added to the drywall. Framing lumber is NOT counted here
                (framing.py / lumber.py do that); framed=True adds a member count row per lumber size pointing at the lumber list.
File names put the date first: "10-20-2026 BIM Proof House Door Schedule.csv"."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import csv
import datetime
import math
import os
import re
import textwrap

from . import model as M
from . import geometry as G

from .views import FI      # model.feet_inches with 3'-0 1/2" (not 3'-1/2")
WASTE = 1.10
SHEET_FT2 = 32.0


def _today(date=None):
    return date or _RD.job_date()


def _wh(w, h):
    return f"{FI(w)} x {FI(h)}"


def marks(b):
    """{opening id: mark}: doors D1, D2 .., windows WN1, WN2 .. in the order they were drawn (the plans and elevations use the same)"""
    out, nd, nw = {}, 0, 0
    for o in b["openings"]:
        if o["kind"] == "door":
            nd += 1
            out[o["id"]] = f"D{nd}"
        else:
            nw += 1
            out[o["id"]] = f"WN{nw}"
    return out


def _wall_level(b, o):
    w = M.find(b, "walls", o["wall"])
    return w, M.level(b, w["level"])


# ------------------------------------------------------------------------------------------------ doors / windows / rooms


def doors(b):
    mk = marks(b)
    rows = []
    for o in [o for o in b["openings"] if o["kind"] == "door"]:
        w, L = _wall_level(b, o)
        s0, s1, z0, z1 = M.opening_rough(b, o)
        aw, ah = M.ROUGH["door"]
        notes = [o["unit"]] if o.get("unit") else []
        notes.append(f"pre-hung; rough opening = unit + {_fr(aw)} W, + {_fr(ah)} H")
        rows.append(dict(mark=mk[o["id"]], id=o["id"], name=o.get("name", ""), level=L["name"], wall=w["id"], unit=_wh(o["width"], o["height"]),
                         rough_opening=_wh(s1 - s0, z1 - z0), swing=o.get("swing", ""), head_height=FI(M.head_height(o)),
                         notes="; ".join(notes)))
    return rows


def _fr(v):
    from ..units import frac
    return frac(v, 16).replace("-", " ") + '"'


FRAME = 2.0          # the window frame each side (geometry.py's glass = unit - 2 all round)


def egress(o):
    """IRC R310 emergency escape check of a window, as a casement (clear opening = the glass size): info only"""
    cw, ch = o["width"] - 2 * FRAME, o["height"] - 2 * FRAME
    area = cw * ch / 144.0
    sill = o["sill"] + FRAME
    checks = [("net clear 5.7 sq ft", area >= 5.7 - 1e-9), ("width 20 in", cw >= 20 - 1e-9), ("height 24 in", ch >= 24 - 1e-9),
              ("sill 44 in max", sill <= 44 + 1e-9)]
    fails = [n for n, ok in checks if not ok]
    return dict(clear_w=cw, clear_h=ch, area_ft2=round(area, 2), sill=sill, ok=not fails,
                text=("PASS" if not fails else "FAIL: " + ", ".join(fails)))


def windows(b):
    mk = marks(b)
    rows = []
    for o in [o for o in b["openings"] if o["kind"] == "window"]:
        w, L = _wall_level(b, o)
        s0, s1, z0, z1 = M.opening_rough(b, o)
        gw, gh = o["width"] - 2 * FRAME, o["height"] - 2 * FRAME
        eg = egress(o)
        rows.append(dict(mark=mk[o["id"]], id=o["id"], name=o.get("name", ""), level=L["name"], wall=w["id"],
                         unit=_wh(o["width"], o["height"]), rough_opening=_wh(s1 - s0, z1 - z0), sill_height=FI(o["sill"]),
                         head_height=FI(M.head_height(o)), glass_ft2=round(gw * gh / 144.0, 2),
                         egress_clear=f"{_fr(eg['clear_w'])} x {_fr(eg['clear_h'])} = {eg['area_ft2']:.2f} sq ft, sill {_fr(eg['sill'])}",
                         egress=eg["text"],
                         notes="egress = IRC R310 info only, as a casement (a double-hung clears about half)" +
                               (f"; {o['unit']}" if o.get("unit") else "")))
    return rows


def rooms(b):
    rows = []
    for r in b["rooms"]:
        L = M.level(b, r["level"])
        try:
            ri = M.room_info(b, r)
        except ValueError as e:
            rows.append(dict(id=r["id"], name=r["name"], level=L["name"], area_ft2="", perimeter_ft="", ceiling="", finish=r.get("finish", ""),
                             notes=str(e)))
            continue
        rows.append(dict(id=r["id"], name=r["name"], level=L["name"], area_ft2=round(ri["area_in2"] / 144.0, 1),
                         perimeter_ft=round(ri["perimeter_in"] / 12.0, 1), ceiling=ri["ceiling"], finish=ri["finish"], notes=""))
    return rows


# ------------------------------------------------------------------------------------------------ materials


def _face_area(el):
    """sq in of one face of a layer element (its prism outline less holes); roofs = volume / the slab's square thickness"""
    if len(el["solids"]) == 1:
        P = el["solids"][0]["prism"]
        return G.volume(P) / P["depth"] if P["depth"] > 1e-9 else 0.0
    return None


def _unit_for(material, kind, where):
    m = material.lower()
    if kind == "framing":
        return None
    if "concrete" in m:
        return "cu yd"
    if any(s in m for s in ("osb", "plywood", "gypsum", "drywall")):
        return "4x8 sheets"
    if "siding" in m:
        return "squares"
    if where == "roof" and kind == "finish" or "shingle" in m:
        return "squares"
    return "sq ft"


def materials(b, framed=False, ceilings=True):
    """one row per material: area (one face) across every element it is in, and the order count"""
    els = G.elements(dict(b, builtins=[]), framed=False)
    acc = {}

    def add(material, kind, where, area_in2, vol_in3=0.0, src=""):
        r = acc.setdefault(material, dict(material=material, kind=kind, where=where, area=0.0, vol=0.0, used={}))
        r["area"] += area_in2
        r["vol"] += vol_in3
        r["used"][src] = r["used"].get(src, 0.0) + area_in2

    for el in els:
        k = el["kind"]
        if k in ("wall_layer", "gable_infill"):
            a = _face_area(el)
            src = f"{el.get('layer', '')}{' (gable infill)' if k == 'gable_infill' else ''}"
            add(el["material"], el.get("layer_kind", ""), "wall", a, src=f"walls: {src}")
        elif k == "floor_layer":
            a = _face_area(el)
            add(el["material"], el.get("layer_kind", ""), "floor", a, G.element_volume(el), src=f"floor {el['of']}: {el.get('layer', '')}")
        elif k == "roof_slab":
            r = M.find(b, "roofs", el["of"])
            rt = b["roof_types"][r["type"]]
            T = sum(l["thickness"] for l in rt["layers"])
            a = G.element_volume(el) / T
            for lay in rt["layers"]:
                add(lay["material"], lay["kind"], "roof", a, src=f"roof {r['id']}: {lay['name']}")
    if ceilings:
        dry = next((l["material"] for wt in b["wall_types"].values() for l in wt["layers"] if "gypsum" in l["material"].lower()),
                   "Gypsum board 1/2")
        for rm in rooms(b):
            if rm["area_ft2"] != "":
                add(dry, "finish", "ceiling", rm["area_ft2"] * 144.0, src=f"ceiling {rm['id']} {rm['name']}")
    rows = []
    for mat, r in acc.items():
        unit = _unit_for(mat, r["kind"], r["where"])
        ft2 = r["area"] / 144.0
        used = "; ".join(f"{s} {v / 144.0:.1f}" for s, v in r["used"].items())
        if unit is None:
            continue                                     # framing: the framing lumber list counts it
        if unit == "4x8 sheets":
            qty, waste, note = math.ceil(ft2 / SHEET_FT2 * WASTE - 1e-9), "10%", f"{ft2 / SHEET_FT2:.2f} sheets net"
        elif unit == "squares":
            sq = ft2 * WASTE / 100.0
            qty, waste = math.ceil(sq * 10 - 1e-9) / 10.0, "10%"
            note = f"{ft2 / 100:.2f} squares net" + (f"; {math.ceil(sq * 3 - 1e-9)} bundles (3 per square)" if "shingle" in mat.lower() else "")
        elif unit == "cu yd":
            yd = r["vol"] / 46656.0
            qty, waste, note = math.ceil(yd * 4 - 1e-9) / 4.0, "0%", f"{yd:.2f} cu yd net; order 5-10% over at the plant"
        else:
            qty, waste, note = round(ft2, 1), "0%", ""
        rows.append(dict(material=mat, used_in=used, area_ft2=round(ft2, 1), unit=unit, qty=qty, waste=waste, notes=note))
    if framed:
        try:
            members = [e for e in G.elements(b, framed=True) if e["kind"] == "member"]
        except ImportError:
            members = []
        by = {}
        for m in members:
            d = by.setdefault(m.get("lumber", "?"), [0, 0.0])
            d[0] += 1
            d[1] += float(m.get("length", 0.0) or 0.0)
        for lum, (n, ln) in sorted(by.items()):
            rows.append(dict(material=f"Framing lumber {lum}", used_in="framing members", area_ft2="", unit="pieces", qty=n, waste="",
                             notes=f"{ln / 12.0:.1f} lineal ft as cut - see the framing lumber list (lumber.py) for stock lengths"))
    rows.sort(key=lambda r: (r["unit"] == "pieces", r["material"]))
    return rows


# ------------------------------------------------------------------------------------------------ CSV / PDF


def write_csv(rows, path):
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.DictWriter(f, fieldnames=keys or ["empty"])
        wr.writeheader()
        for r in rows:
            wr.writerow(r)
    return path


HEAD = {"area_ft2": "Area sq ft", "perimeter_ft": "Perimeter ft", "glass_ft2": "Glass sq ft", "qty": "Qty", "id": "ID",
        "used_in": "Used in (sq ft)", "egress": "Egress R310 (info)", "egress_clear": "Egress clear opening"}


def _head(k):
    return HEAD.get(k, k.replace("_", " ").capitalize())


def write_pdf(tables, path, title="Schedules", date=None):
    """tables {title: rows} -> one PDF of table pages, landscape letter, 10 pt text"""
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    W, H = 11.0, 8.5
    with PdfPages(path) as pdf:
        for tname, rows in tables.items():
            keys = []
            for r in rows:
                for k in r:
                    if k not in keys:
                        keys.append(k)
            if not keys:
                keys = ["(none)"]
            # wrap every cell to a width that suits its column
            # a column is never narrower than its longest header word (bold) and no cell word is split; the page holds about
            # 105 characters of 10 pt text across, so the widest columns give way first
            word = {k: max([len(w) + 1 for w in _head(k).split()] + [len(w) for r in rows for w in str(r.get(k, "")).split()] + [3])
                    for k in keys}
            maxw = {k: max([len(_head(k))] + [len(str(r.get(k, ""))) for r in rows]) for k in keys}
            budget = 105
            colw = dict(maxw)
            while sum(colw.values()) > budget:
                k = max(colw, key=lambda c: colw[c] - word[c])
                if colw[k] <= word[k]:
                    break
                colw[k] -= 1
            wrapped = [[textwrap.wrap(str(r.get(k, "")), colw[k], break_long_words=False) or [""] for k in keys] for r in rows]
            heads = [textwrap.wrap(_head(k), colw[k], break_long_words=False) or [""] for k in keys]
            colw = {k: colw[k] + 2 for k in keys}           # cell padding
            pages, cur, used = [], [], 0
            cap = 30                                        # text lines per page
            for row in wrapped:
                n = max(len(c) for c in row)
                if cur and used + n > cap:
                    pages.append(cur)
                    cur, used = [], 0
                cur.append(row)
                used += n
            pages.append(cur)
            for pi, page in enumerate(pages):
                fig = Figure(figsize=(W, H))
                fig.patch.set_facecolor("white")
                fig.text(0.04, 0.95, f"{title} - {tname}" + (" (continued)" if pi else ""), fontsize=16, weight="bold", color="black", va="top")
                fig.text(0.04, 0.905, f"{_today(date)}  -  Bois D'Arc Design BIM", fontsize=10, color="black", va="top")
                ax = fig.add_axes([0.04, 0.05, 0.92, 0.82])
                ax.axis("off")
                ax.set_xlim(0, 1)
                ax.set_ylim(0, 1)
                totc = sum(colw.values())
                xs = [0.0]
                for k in keys:
                    xs.append(xs[-1] + colw[k] / totc)
                lh = 1.0 / (cap + 4)
                y = 1.0
                rows_draw = [(heads, True)] + [(r, False) for r in page]
                for cells, is_head in rows_draw:
                    n = max(len(c) for c in cells)
                    hgt = (n + 0.6) * lh
                    if is_head:
                        ax.add_patch(Rectangle((0, y - hgt), 1, hgt, fc="0.88", ec="none"))
                    for i, c in enumerate(cells):
                        ax.text(xs[i] + 0.004, y - 0.3 * lh, "\n".join(c), fontsize=10, color="black", va="top", ha="left",
                                weight="bold" if is_head else "normal", linespacing=1.2)
                    ax.plot([0, 1], [y - hgt] * 2, color="black", lw=0.8 if is_head else 0.4)
                    y -= hgt
                ax.plot([0, 1], [1.0, 1.0], color="black", lw=0.8)
                for x in xs:
                    ax.plot([x, x], [y, 1.0], color="black", lw=0.4)
                if not rows:
                    ax.text(0.01, y - lh, "none in the model", fontsize=10, color="black", va="top")
                pdf.savefig(fig, facecolor="white")
    return path


def all_schedules(b, out_dir, date=None, framed=False):
    """doors / windows / rooms / materials -> 4 CSVs + one Schedules PDF; returns {name: {csv, rows}, pdf}"""
    date = _today(date)
    os.makedirs(out_dir, exist_ok=True)
    nm = re.sub(r'[\\/:*?"<>|]+', "-", b["name"])
    tabs = {"Door Schedule": doors(b), "Window Schedule": windows(b), "Room Schedule": rooms(b),
            "Material Schedule": materials(b, framed=framed)}
    out = {}
    for key, (t, rows) in zip(("doors", "windows", "rooms", "materials"), tabs.items()):
        out[key] = dict(csv=write_csv(rows, os.path.join(out_dir, f"{date} {nm} {t}.csv")), rows=rows)
    out["pdf"] = write_pdf(tabs, os.path.join(out_dir, f"{date} {nm} Schedules.pdf"), title=b["name"], date=date)
    return out
