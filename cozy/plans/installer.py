"""The INSTALLER SHEET (Plans -> Trim, Joe 10-20): the plan marked with every piece's number where it goes, then a page per room - the
room drawn big with its pieces numbered along their walls and the list beside it (what, moulding, length, how each end is cut).
Print rules: 10 pt and up, labels black (Joe's standing rules); tabloid landscape (17 x 11).

Also the PLAN READ picture: what the reader understood (walls, doors with swing, windows, cased openings, rooms with names) over the
original plan's lines, so Joe sees at a glance what to fix."""
import math
import os

import numpy as np

from ..io.pdfvec import optional_pymupdf as _pymupdf
from . import model as M
from . import scale as SC

PAGE = (17 * 72, 11 * 72)
BLACK = (0, 0, 0)
GREY = (0.55, 0.55, 0.55)
LIGHT = (0.86, 0.86, 0.86)
KIND_COLOR = {"base": (0.10, 0.35, 0.80), "crown": (0.70, 0.15, 0.15), "chair_rail": (0.10, 0.55, 0.25), "frame": (0.55, 0.35, 0.05),
              "casing": (0.45, 0.20, 0.60), "head": (0.45, 0.20, 0.60), "stool": (0.30, 0.30, 0.30), "apron": (0.30, 0.30, 0.30),
              "plinth": (0.45, 0.20, 0.60), "rosette": (0.45, 0.20, 0.60)}
KIND_WORD = {"base": "Base", "crown": "Crown", "chair_rail": "Chair rail", "frame": "Wall frame", "casing": "Casing leg", "head": "Casing head",
             "stool": "Stool", "apron": "Apron", "plinth": "Plinth block", "rosette": "Rosette"}


class _Map:
    """real inches -> page points inside a box (y up -> y down)"""

    def __init__(self, bounds, box):
        x0, y0, x1, y1 = bounds
        bx0, by0, bx1, by1 = box
        self.s = min((bx1 - bx0) / max(x1 - x0, 1e-6), (by1 - by0) / max(y1 - y0, 1e-6))
        self.ox = bx0 + ((bx1 - bx0) - (x1 - x0) * self.s) / 2 - x0 * self.s
        self.oy = by1 - ((by1 - by0) - (y1 - y0) * self.s) / 2 + y0 * self.s

    def __call__(self, p):
        pymupdf = _pymupdf("Installer sheet PDF")
        return pymupdf.Point(self.ox + p[0] * self.s, self.oy - p[1] * self.s)


def _walls(lv):
    from shapely.geometry import Polygon
    out = []
    for w in lv["walls"]:
        a, b = np.asarray(w["a"]), np.asarray(w["b"])
        u = (b - a) / max(np.linalg.norm(b - a), 1e-9)
        n = np.array([-u[1], u[0]]) * w["thickness"] / 2
        out.append((w, [a - n, b - n, b + n, a + n]))
    return out


def _draw_plan(page, lv, mp, focus=None):
    """walls (grey fill), openings (white gap + swing / glass), room names"""
    pymupdf = _pymupdf("Installer sheet PDF")
    sh = page.new_shape()
    for w, P in _walls(lv):
        sh.draw_polyline([mp(p) for p in P] + [mp(P[0])])
    sh.finish(color=GREY, fill=LIGHT, width=0.6)
    W = {w["id"]: w for w in lv["walls"]}
    for o in lv["openings"]:
        w = W.get(o["wall"])
        if not w:
            continue
        R = M.opening_rect(o, w)
        sh.draw_polyline([mp(p) for p in R] + [mp(R[0])])
        sh.finish(color=(1, 1, 1), fill=(1, 1, 1), width=0)
        a, b = np.asarray(w["a"]), np.asarray(w["b"])
        u = (b - a) / np.linalg.norm(b - a)
        nrm = np.array([-u[1], u[0]])
        j0 = a + u * o["offset"]
        j1 = a + u * (o["offset"] + o["width"])
        if o["kind"] == "window":
            for k in (-0.4, 0.0, 0.4):
                sh.draw_line(mp(j0 + nrm * w["thickness"] * k), mp(j1 + nrm * w["thickness"] * k))
            sh.finish(color=BLACK, width=0.5)
        elif o["kind"] == "door" and o.get("swing_side"):            # the reader saw the swing: draw it where it was
            side = o["swing_side"]
            if o.get("hinge") == "b":
                j0, j1, u = j1, j0, -u
            hinge = j0 + nrm * w["thickness"] / 2 * side
            leaf = hinge + nrm * o["width"] * side
            sh.draw_line(mp(hinge), mp(leaf))
            pts = [hinge + o["width"] * (math.cos(t) * u + math.sin(t) * nrm * side) for t in np.linspace(0, math.pi / 2, 16)]
            sh.draw_polyline([mp(p) for p in pts])
            sh.finish(color=BLACK, width=0.5)
        elif o["kind"] == "door":                                      # a door whose swing side is not known: its leaf closed
            sh.draw_line(mp(j0), mp(j1))
            sh.finish(color=BLACK, width=1.2)
        else:
            sh.draw_line(mp(j0 - nrm * w["thickness"] / 2), mp(j0 + nrm * w["thickness"] / 2))
            sh.draw_line(mp(j1 - nrm * w["thickness"] / 2), mp(j1 + nrm * w["thickness"] / 2))
            sh.finish(color=BLACK, width=0.8, dashes="[3 2] 0")
    sh.commit()
    for r in lv["rooms"]:
        P = np.asarray(r["boundary"])
        c = r.get("label") or P.mean(axis=0).tolist()
        from shapely.geometry import Polygon
        poly = Polygon(P)
        if not poly.contains(__import__("shapely").geometry.Point(*c)):
            c = list(poly.representative_point().coords)[0]
        fs = 14 if (focus is None or r["id"] == focus) else 11
        txt = f"{r['id']} {r['name']}"
        q = mp(c)
        w = pymupdf.get_text_length(txt, "hebo", fs)
        page.insert_text(pymupdf.Point(q.x - w / 2, q.y - 14), txt, fontsize=fs, fontname="hebo", color=BLACK)
    return


def _piece_lines(page, pieces, mp, labels=True, short=True, placed=None):
    """each piece as a coloured line where it goes + its number in black"""
    pymupdf = _pymupdf("Installer sheet PDF")
    placed = placed if placed is not None else []
    sh = page.new_shape()
    for q in pieces:
        a, b = q["plan"]
        sh.draw_line(mp(a), mp(b))
        sh.finish(color=KIND_COLOR.get(q["kind"], BLACK), width=2.2 if q["kind"] in ("base", "crown") else 1.6)
    sh.commit()
    if not labels:
        return placed
    fs = 10
    for q in pieces:
        a, b = (np.asarray(p, float) for p in q["plan"])
        txt = q["id"].split("-", 1)[1] if short else q["id"]
        w = pymupdf.get_text_length(txt, "hebo", fs) + 3
        d = b - a
        L = np.linalg.norm(d)
        u = d / L if L > 1e-9 else np.array([1.0, 0.0])
        nrm = np.array([-u[1], u[0]])
        done = False
        for off in (6.0, 14.0, 22.0, 30.0, -8.0, 38.0, 46.0):
            for f in (0.5, 0.3, 0.7, 0.15, 0.85, 0.05, 0.95):
                p = mp(a + d * f + nrm * off / max(mp.s, 1e-6) * 0.6)
                rect = pymupdf.Rect(p.x - w / 2, p.y - fs * 0.8, p.x + w / 2, p.y + fs * 0.35)
                if not any(rect.intersects(r) for r in placed):
                    placed.append(rect)
                    page.draw_rect(rect, color=None, fill=(1, 1, 1), fill_opacity=0.85)
                    page.insert_text(pymupdf.Point(rect.x0 + 1.5, p.y), txt, fontsize=fs, fontname="hebo", color=BLACK)
                    done = True
                    break
            if done:
                break
        if not done:
            p = mp(a + d * 0.5)
            page.insert_text(pymupdf.Point(p.x, p.y), txt, fontsize=fs, fontname="hebo", color=BLACK)
    return placed


def _set_labels(page, sets, mp, placed):
    """one label per door / window face: its casing set, e.g. 'R4 D4: C1-3 P1-2 X1'"""
    pymupdf = _pymupdf("Installer sheet PDF")
    groups = {}
    for q in sets:
        groups.setdefault((q["room"], q["opening"]), []).append(q)
    fs = 10
    for (room, oid), qs in groups.items():
        by = {}
        for q in qs:
            L, n = q["id"].split("-", 1)[1][0], int(q["id"].split("-", 1)[1][1:])
            by.setdefault(L, []).append(n)
        txt = f"{room} {oid}: " + " ".join(f"{L}{min(v)}" + (f"-{max(v)}" if max(v) != min(v) else "") for L, v in by.items())
        a = np.mean([np.asarray(q["plan"][0], float) for q in qs], axis=0)
        w = pymupdf.get_text_length(txt, "hebo", fs) + 3
        for dx, dy in ((0, -16), (0, 16), (0, -30), (0, 30), (-40, 0), (40, 0), (0, -44), (0, 44)):
            p = mp(a)
            rect = pymupdf.Rect(p.x + dx - w / 2, p.y + dy - fs * 0.8, p.x + dx + w / 2, p.y + dy + fs * 0.35)
            if not any(rect.intersects(r) for r in placed):
                break
        placed.append(rect)
        page.draw_rect(rect, color=None, fill=(1, 1, 1), fill_opacity=0.85)
        page.insert_text(pymupdf.Point(rect.x0 + 1.5, rect.y1 - fs * 0.35), txt, fontsize=fs, fontname="hebo", color=BLACK)


def _legend(page, x, y):
    pymupdf = _pymupdf("Installer sheet PDF")
    for i, (k, word) in enumerate([("base", "Base"), ("casing", "Casing / stool / apron"), ("crown", "Crown"), ("chair_rail", "Chair rail"),
                                    ("frame", "Wall frames")]):
        yy = y + i * 15
        page.draw_line(pymupdf.Point(x, yy - 3), pymupdf.Point(x + 26, yy - 3), color=KIND_COLOR[k], width=2.4)
        page.insert_text(pymupdf.Point(x + 32, yy), word, fontsize=10, color=BLACK)


def _table(page, rows, x0, y0, x1, y1, fs=10):
    """rows = [[cells]] (first = header) -> how many fitted"""
    pymupdf = _pymupdf("Installer sheet PDF")
    cols = [0.10, 0.20, 0.25, 0.11, 0.17, 0.17]
    W = x1 - x0
    lh = fs + 4.5
    y = y0
    n = 0
    for i, r in enumerate(rows):
        if y + lh > y1:
            break
        x = x0
        for j, c in enumerate(r):
            cw = cols[j] * W
            t = str(c)
            while t and pymupdf.get_text_length(t, "hebo" if i == 0 else "helv", fs) > cw - 4:
                t = t[:-2] + "…" if len(t) > 2 else ""
            page.insert_text(pymupdf.Point(x + 2, y + fs), t, fontsize=fs, fontname="hebo" if i == 0 else "helv", color=BLACK)
            x += cw
        if i == 0:
            page.draw_line(pymupdf.Point(x0, y + lh), pymupdf.Point(x1, y + lh), color=BLACK, width=0.8)
        y += lh
        n += 1
    return n


def _rows(pieces):
    head = ["No.", "What", "Moulding", "Length", "End 1", "End 2"]
    out = [head]
    for q in pieces:
        what = KIND_WORD.get(q["kind"], q["kind"])
        if q.get("opening"):
            what += f" {q['opening']}"
        if q["qty"] > 1:
            what += f" x{q['qty']}"
        out.append([q["id"], f"{what} (side {q['side']})", q["profile_name"] or "", q["show"], q["ends"][0], q["ends"][1]])
    return out


def installer_sheet(path, title, levels, take, cl=None, quote=None, original=None):
    """the installer PDF: an overview per level + a page (or more) per room -> path (levels = one level dict or a list)"""
    pymupdf = _pymupdf("Installer sheet PDF")
    levels = [levels] if isinstance(levels, dict) else [x for x in levels if x["rooms"]] or list(levels)[:1]
    doc = pymupdf.open()
    room_level = {r["id"]: x for x in levels for r in x["rooms"]}
    for lvx in levels:
        ids = {r["id"] for r in lvx["rooms"]}
        lp = [q for q in take["pieces"] if q["room"] in ids]
        if not lp and len(levels) > 1:
            continue
        _overview(doc, title + ("" if len(levels) == 1 else f" - {lvx.get('name', '')}"), lvx, take, lp,
                  [r for r in take["rooms"] if r["id"] in ids], cl)
    lv = levels[0]
    # a page per room
    for rinfo in take["rooms"]:
        lv = room_level.get(rinfo["id"], levels[0])
        room = next(r for r in lv["rooms"] if r["id"] == rinfo["id"])
        ps = [q for q in take["pieces"] if q["room"] == room["id"]]
        P = np.asarray(room["boundary"])
        rb = (P[:, 0].min() - 30, P[:, 1].min() - 30, P[:, 0].max() + 30, P[:, 1].max() + 30)
        rows = _rows(ps)
        first = True
        while first or len(rows) > 1:
            pg = doc.new_page(width=PAGE[0], height=PAGE[1])
            pg.insert_text(pymupdf.Point(36, 40), f"{room['id']} {room['name']}" + ("" if first else " (continued)"), fontsize=18, fontname="hebo",
                           color=BLACK)
            pg.insert_text(pymupdf.Point(36, 58), f"{title} - {room['area_sqft']} sq ft, ceiling {SC.show(room.get('ceiling') or 96)} - "
                                                  f"{rinfo['pieces']} pieces; sides numbered counter-clockwise from the first corner",
                           fontsize=10, color=BLACK)
            if first:
                mp = _Map(rb, (36, 72, PAGE[0] * 0.5, PAGE[1] - 36))
                _draw_plan(pg, lv, mp, focus=room["id"])
                _piece_lines(pg, ps, mp, labels=True, short=True)
                _sides(pg, room, lv, mp)
                for r_ in ((0, 0, 36, PAGE[1]), (PAGE[0] * 0.5, 62, PAGE[0] * 0.52 - 2, PAGE[1]), (0, 62, PAGE[0] * 0.52, 72),
                           (0, PAGE[1] - 36, PAGE[0] * 0.52, PAGE[1])):
                    pg.draw_rect(pymupdf.Rect(*r_), color=None, fill=(1, 1, 1))
                pg.draw_rect(pymupdf.Rect(36, 72, PAGE[0] * 0.5, PAGE[1] - 36), color=GREY, width=0.6)
                pg.insert_text(pymupdf.Point(36, PAGE[1] - 22), "cope = coped over the piece already in the corner;  long pt = "
                               "length to the long point;  side numbers run counter-clockwise inside the room", fontsize=10, color=BLACK)
                n = _table(pg, rows, PAGE[0] * 0.52, 72, PAGE[0] - 30, PAGE[1] - 30)
            else:
                n = _table(pg, rows, 36, 72, PAGE[0] - 36, PAGE[1] - 30)
            rows = [rows[0]] + rows[n:]
            first = False
    # the shop summary page
    if cl:
        pg = doc.new_page(width=PAGE[0], height=PAGE[1])
        pg.insert_text(pymupdf.Point(36, 40), f"{title} - CUT LIST BY BOARD", fontsize=18, fontname="hebo", color=BLACK)
        rows = [["Board", "Stock", "Moulding", "Pieces (cut to length + fit)", "", "Offcut"]]
        for g in cl["mouldings"]:
            for b in g["boards"]:
                rows.append([f"{g['profile'][:10]}-{b['n']}", b["stock_show"], g["name"], ", ".join(b["pieces"]), "", b["offcut_show"]])
        while len(rows) > 1:
            n = _table(pg, rows, 36, 60, PAGE[0] - 36, PAGE[1] - 30)
            rows = [rows[0]] + rows[n:]
            if len(rows) > 1:
                pg = doc.new_page(width=PAGE[0], height=PAGE[1])
    if quote:
        pg = doc.new_page(width=PAGE[0], height=PAGE[1])
        pg.insert_text(pymupdf.Point(36, 40), f"{title} - QUOTE", fontsize=18, fontname="hebo", color=BLACK)
        y = 70
        for line in _wrap(quote["sentence"], 150) + [""] + [f"{l['item']}: {l['board_feet']} bd ft @ ${l['price_bf']:.2f} = ${l['cost']:,.2f}"
                                                             for l in quote["lumber"]] + [""] + \
                [f"CNC {p['file']}: {p['total_min']} min" for p in quote.get("programs", [])] + [""] + \
                [f"Hand work {k}: {v} min" for k, v in quote["hand_lines"].items()] + [""] + \
                [f"Joe to confirm: {c}" for c in quote.get("to_confirm", [])]:
            for chunk in _wrap(line, 150):
                pg.insert_text(pymupdf.Point(36, y), chunk, fontsize=10, color=BLACK)
                y += 14
                if y > PAGE[1] - 30:
                    pg = doc.new_page(width=PAGE[0], height=PAGE[1])
                    y = 50
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    doc.save(path)
    pages = len(doc)
    doc.close()
    return dict(path=path, pages=pages)


def _overview(doc, title, lv, take, pieces, rooms, cl):
    """one level: the plan with every piece numbered where it goes, the rooms, what to buy"""
    pymupdf = _pymupdf("Installer sheet PDF")
    pts = [np.asarray(w["a"]) for w in lv["walls"]] + [np.asarray(w["b"]) for w in lv["walls"]] + [np.asarray(r["boundary"]) for r in lv["rooms"]]
    allpts = np.vstack(pts)
    pad = 24.0
    bounds = (allpts[:, 0].min() - pad, allpts[:, 1].min() - pad, allpts[:, 0].max() + pad, allpts[:, 1].max() + pad)
    pg = doc.new_page(width=PAGE[0], height=PAGE[1])
    pg.insert_text(pymupdf.Point(36, 40), f"{title} - TRIM INSTALLER SHEET", fontsize=18, fontname="hebo", color=BLACK)
    sub = (f"{len(pieces)} pieces here ({len(take['pieces'])} in all) - number = room - kind + count "
           f"(B base, C casing, S stool, A apron, K crown, H chair rail, F wall frame, P plinth, X rosette)")
    pg.insert_text(pymupdf.Point(36, 58), sub, fontsize=10, color=BLACK)
    mp = _Map(bounds, (36, 72, PAGE[0] - 230, PAGE[1] - 30))
    _draw_plan(pg, lv, mp)
    runs = [q for q in pieces if not q.get("opening")]
    sets = [q for q in pieces if q.get("opening")]
    placed = _piece_lines(pg, runs, mp, labels=True, short=False)
    _piece_lines(pg, sets, mp, labels=False)
    _set_labels(pg, sets, mp, placed)
    _legend(pg, PAGE[0] - 210, 90)
    y = 190
    for r in rooms:
        if y > PAGE[1] - 160:
            pg.insert_text(pymupdf.Point(PAGE[0] - 210, y), f"... {len(rooms)} rooms in all (a page each)", fontsize=10, color=BLACK)
            y += 14
            break
        pg.insert_text(pymupdf.Point(PAGE[0] - 210, y), f"{r['id']} {r['name']}: {r['pieces']} pcs"[:40], fontsize=10, color=BLACK)
        y += 14
    if cl:
        y += 10
        pg.insert_text(pymupdf.Point(PAGE[0] - 210, y), "Buy (whole job):", fontsize=10, fontname="hebo", color=BLACK)
        y += 14
        for g in cl["mouldings"]:
            line = f"{g['name'][:30]}: " + ", ".join(f"{n}x{k}" for k, n in g["buy"].items())
            for chunk in _wrap(line, 40):
                if y < PAGE[1] - 20:
                    pg.insert_text(pymupdf.Point(PAGE[0] - 210, y), chunk, fontsize=10, color=BLACK)
                y += 13


def _sides(pg, room, lv, mp):
    """the side numbers inside the room"""
    pymupdf = _pymupdf("Installer sheet PDF")
    for e in M.room_edges(lv, room):
        a, b = np.asarray(e["a"]), np.asarray(e["b"])
        d = (b - a) / max(np.linalg.norm(b - a), 1e-9)
        nrm = np.array([-d[1], d[0]])
        p = mp((a + b) / 2 + nrm * 16)
        t = f"side {e['i'] + 1}"
        w = pymupdf.get_text_length(t, "helv", 10)
        pg.insert_text(pymupdf.Point(p.x - w / 2, p.y + 4), t, fontsize=10, color=BLACK)


def _wrap(s, n):
    words, out, cur = str(s).split(" "), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            out.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        out.append(cur)
    return out or [""]


def plan_read_picture(path_png, title, lv, sheet=None, mapinfo=None, report=None, dpi=110):
    """what the reader understood, as a picture (PNG) + a one-page PDF beside it"""
    pymupdf = _pymupdf("Installer sheet PDF")
    doc = pymupdf.open()
    pg = doc.new_page(width=PAGE[0], height=PAGE[1])
    allpts = np.vstack([np.asarray(w["a"]) for w in lv["walls"]] + [np.asarray(w["b"]) for w in lv["walls"]])
    bounds = (allpts[:, 0].min() - 30, allpts[:, 1].min() - 30, allpts[:, 0].max() + 30, allpts[:, 1].max() + 30)
    mp = _Map(bounds, (36, 80, PAGE[0] - 260, PAGE[1] - 30))
    if sheet is not None and mapinfo:                      # the original line work, faint, under what was read
        k, dx, dy = mapinfo["k"], mapinfo["dx"], mapinfo["dy"]
        sh = pg.new_shape()
        for p in sheet["paths"]:
            pts = [[x * k - dx, y * k - dy] for x, y in p["pts"]]
            if len(pts) >= 2 and all(bounds[0] - 200 < q[0] < bounds[2] + 200 and bounds[1] - 200 < q[1] < bounds[3] + 200 for q in pts):
                sh.draw_polyline([mp(q) for q in pts])
        sh.finish(color=(0.75, 0.82, 0.95), width=0.4)
        sh.commit()
    _draw_plan(pg, lv, mp)
    W = {w["id"]: w for w in lv["walls"]}
    for o in lv["openings"]:
        w = W.get(o["wall"])
        if not w:
            continue
        R = np.asarray(M.opening_rect(o, w)).mean(axis=0)
        q = mp(R)
        pg.insert_text(pymupdf.Point(q.x + 3, q.y - 3), o["id"], fontsize=10, fontname="hebo", color=BLACK)
    for w in lv["walls"]:
        q = mp((np.asarray(w["a"]) + np.asarray(w["b"])) / 2)
        pg.insert_text(pymupdf.Point(q.x + 2, q.y + 11), w["id"], fontsize=10, color=(0.25, 0.25, 0.25))
    pg.insert_text(pymupdf.Point(36, 40), f"{title} - WHAT THE PLAN READER FOUND", fontsize=18, fontname="hebo", color=BLACK)
    y = 90
    for line in (report or []):
        for chunk in _wrap(line, 34):
            pg.insert_text(pymupdf.Point(PAGE[0] - 245, y), chunk, fontsize=10, color=BLACK)
            y += 13
        y += 3
    pdf = os.path.splitext(path_png)[0] + ".pdf"
    os.makedirs(os.path.dirname(os.path.abspath(path_png)), exist_ok=True)
    doc.save(pdf)
    pix = doc[0].get_pixmap(dpi=dpi)
    pix.save(path_png)
    doc.close()
    return dict(png=path_png, pdf=pdf)
