"""Fusion add-in map, GROUP B (10-20, map "Cozy CAD - Fusion Add-ins Map 10-20-2026"): text, labels, sketch tools and surface patterns as
Bois D'Arc Design's OWN commands (Joe 10-20: "I don't want their code I want their capability with our code"). Same rules as every command: reads
change nothing, writes need the document locked by the caller and are logged, the CAM runs through the vector workspace (Why lines,
Joe's choices win, lights = own audit + CozyCheck, one piece at a time), nothing reaches the Masso or the REMOVABLE_USB_DRIVE.

  vector_sign_text     a straight line of text in the job: an outline font, or a centre-line engraving font, with its cut
  vector_text_arc      text bent round an arc (top line reading clockwise, or hanging inside reading counter-clockwise)
  vector_number_run    consecutive numbers along a line (prefix, suffix, zero padding), each turned to the line
  vector_text_fields / vector_text_refresh / text_fields   a text with {w} {h} {t} {material} {date} {doc} {version} filled from the job,
                       kept LIVE: refresh re-fills it after the job changes
  shop_code / vector_shop_code    a QR code or Code 128 barcode: the module grid (the window draws it into a sketch), or cut geometry
  vector_length        total length of picked objects' lines (cut length, inlay banding, a V-carve's travel)
  vector_scatter       random scatter of a shape inside a region
  vector_face_pattern  13 engraved line patterns on a region (the face of the board)
  vector_wave / vector_basket     wave texture and basket weave as relief heightmaps -> the relief op (ball finish)
  vector_knurl         a diamond knurl: crossing V grooves -> pyramids
  vector_maze          a maze grown inside a region: corridors (a channel) or walls (engraved lines)
  drawer_bins          Gridfinity-style organiser in WOOD: baseplate + bins (feet side, then cavity side) -> vector jobs
  lid_make             a plug lid for a bin or a box -> a vector job
  bit_labels           printable bit-holder labels from our tool library (PDF, 10 pt and up)"""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import os

from .core.api import COMMANDS, UI, Cozy, read, write

PANEL = ("Gadgets", None)


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _today():
    return _RD.job_date()


def _p(v):
    from .units import parse
    return parse(v) if isinstance(v, str) else float(v)


def _put(self, doc, oid, vectors, made_by):
    """a NEW vectors object (blank coordinates) with what made it"""
    from .vector import job as J
    if not vectors:
        raise ValueError("it made no vectors - check the sizes")
    r = self.store.recipe(doc)
    oid = oid or f"{made_by['tool']}{len(r['objects']) + 1}"
    r = J.add_object(r, dict(type="vectors", id=oid, vectors=[dict(closed=bool(v["closed"]), pts=v["pts"]) for v in vectors], made_by=made_by),
                     self.store, doc)
    v, _, _ = self.store.save_recipe(doc, r)
    return oid, v


def _op(self, doc, how, oid, label, **kw):
    if how in (None, "", "none"):
        return None
    return self.vector_add_op(doc, how, [oid], label=label, **{k: v for k, v in kw.items() if v is not None})["op"]


def _region(self, doc, region=None, margin=1.25):
    """the area a pattern fills: a closed object of the job (its outline, holes kept), else the blank less `margin` all round (the
    hold-down screws sit 1/2 in in from the corners)"""
    from shapely.geometry import box
    from .vector import geom as G
    from .vector import job as J
    r = self.store.recipe(doc)
    if region:
        vecs, _ = J.vectors_of(r, [region], self.store, doc, shift=False)
        reg = G.regions(vecs)
        if reg.is_empty:
            raise ValueError(f"{region} has no closed outline to fill")
        return reg
    s = r["stock"]
    m = _p(margin)
    if s["w"] - 2 * m <= 0.25 or s["h"] - 2 * m <= 0.25:
        raise ValueError(f"a {m} in margin leaves nothing of the {s['w']} x {s['h']} blank")
    return box(m, m, s["w"] - m, s["h"] - m)


# ================================================================================ text
@write
def vector_sign_text(self, doc, text, x, y, height=0.75, font="arial bold", align="left", stroke="outline", spacing=1.0, id=None, op="vcarve"):
    """SIGN TEXT: one straight line in the Manufacture job. stroke outline is a closed font (an area V-carve). stroke centre is the
    single-line engraving font, a groove along the stroke. op: vcarve | engrave | pocket | none. A centre-line letter is not a pocket."""
    word = str(stroke or "outline").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    centre = word in ("centre", "center", "centreline", "centerline", "single", "singleline", "line")
    if centre and op == "pocket":
        raise ValueError("a centre-line letter is a V-carve or an engrave, not a pocket")
    made = self.vector_add_text(doc, text, height=height, x=x, y=y, font=font, align=align, single_line=centre, id=id or None, spacing=spacing)
    oid = made["object"]
    label = str(text).strip() or "Sign Text"
    if any((o.get("label") or "") == label for o in self.store.recipe(doc)["ops"]):
        label = f"{label} {oid}"
    return dict(version=made["version"], object=oid, stroke="centre" if centre else "outline", op=_op(self, doc, op, oid, label))


@write
def vector_text_arc(self, doc, text, radius, x, y, height=0.75, font="arial bold", center_deg=None, inside=False, spacing=1.0, id=None,
                    op="vcarve"):
    """TEXT ON AN ARC: `text` bent round a circle of `radius` centred at (x, y) in the blank, centred at `center_deg` (default 90 = top,
    or 270 = bottom when inside); inside=True hangs the letters inside the circle reading counter-clockwise (a badge's bottom line).
    op: vcarve | pocket | engrave | none"""
    from .addins import labels as L
    if center_deg in (None, ""):
        center_deg = 270.0 if inside else 90.0
    a = L.arc_text(text, _p(x), _p(y), _p(radius), _p(height), font, float(center_deg), bool(inside), float(spacing))
    oid, v = _put(self, doc, id, a["vectors"], dict(tool="arc_text", text=str(text), radius=_p(radius), x=_p(x), y=_p(y), height=_p(height),
                                                    font=font, center_deg=float(center_deg), inside=bool(inside), font_sha=a["font_sha"]))
    return dict(version=v, object=oid, sweep_deg=a["sweep_deg"], op=_op(self, doc, op, oid, "Arc Text"))


@write
def vector_number_run(self, doc, x0, y0, x1, y1, start=1, count=10, step=1, prefix="", suffix="", digits=0, height=0.5, font="arial bold",
                      upright=False, id=None, op="vcarve"):
    """NUMBER RUN: `count` numbers (start, start + step ...; prefix / suffix; zero-padded to `digits`) spread from (x0, y0) to (x1, y1),
    each centred on its point and turned to the line (upright keeps them level). op: vcarve | pocket | engrave | none"""
    from .addins import labels as L
    n = L.number_run(_p(x0), _p(y0), _p(x1), _p(y1), int(start), int(count), int(step), str(prefix or ""), str(suffix or ""), int(digits or 0),
                     _p(height), font, bool(upright))
    oid, v = _put(self, doc, id, n["vectors"], dict(tool="number_run", texts=[t["text"] for t in n["texts"]], height=_p(height), font=font))
    return dict(version=v, object=oid, texts=n["texts"], op=_op(self, doc, op, oid, "Number Run"))


def _fields(self, doc, r=None):
    from .addins import labels as L
    r = r or self.store.recipe(doc)
    vers = self.store.versions(doc)
    return L.job_fields(r, doc, vers[-1]["version"] if vers else 1)


@read
def text_fields(self, doc):
    """the {fields} a field text can use in this job, with what they say now"""
    return _fields(self, doc)


def _field_vectors(fields, mb):
    from .addins import labels as L
    from .vector import text as TX
    text = L.fill_fields(mb["fields"], fields)
    o = TX.outline(text, font=mb.get("font", "arial bold"), height=float(mb["height"]), x=float(mb["x"]), y=float(mb["y"]), align=mb.get("align", "left"))
    return text, [dict(closed=True, pts=v["pts"]) for v in o["vectors"]]


@write
def vector_text_fields(self, doc, template, x, y, height=0.5, font="arial bold", align="left", id=None, op="vcarve"):
    """TEXT FROM PARAMETERS: a text whose {fields} come from the job ({w} {h} {t} as fractions, {w_mm} ..., {material}, {date}, {doc},
    {version}, {design}; {{ }} = a brace). It stays LIVE: vector_text_refresh fills it in again after the job changes."""
    mb = dict(tool="field_text", fields=str(template), x=_p(x), y=_p(y), height=_p(height), font=font, align=align)
    text, vecs = _field_vectors(_fields(self, doc), mb)
    mb["text"] = text
    oid, v = _put(self, doc, id, vecs, mb)
    return dict(version=v, object=oid, text=text, op=_op(self, doc, op, oid, "Field Text"))


@write
def vector_text_refresh(self, doc):
    """fill every field text in the job in again (the blank's size, the material, the date or the version changed)"""
    r = self.store.recipe(doc)
    f = _fields(self, doc, r)
    changed = []
    for o in r["objects"]:
        mb = o.get("made_by") or {}
        if mb.get("tool") != "field_text":
            continue
        text, vecs = _field_vectors(f, mb)
        if text != mb.get("text"):
            changed.append(dict(object=o["id"], was=mb.get("text"), now=text))
            o["vectors"], mb["text"] = vecs, text
    v, _, _ = self.store.save_recipe(doc, r)
    return dict(version=v, changed=changed, fields=f)


# ================================================================================ shop code
@read
def shop_code(self, data, kind="qr", ecc="M", rings=False):
    """a QR code (segno's module grid) or a Code 128 barcode (our encoder) as rows of modules (1 = dark), quiet zone included;
    rings=True adds the dark parts as merged outlines in module units (y up, quiet zone's corner at 0, 0) - the window draws those
    into a sketch; vector_shop_code cuts it"""
    from .addins import shopcode as SC
    out = SC.matrix(kind, data, ecc)
    if rings:
        out["rings"] = [v["pts"] for v in SC.vectors(kind, data, 0.0, 0.0, 1.0, ecc)["vectors"]]
    return out


@write
def vector_shop_code(self, doc, data, x, y, kind="qr", module=0.125, ecc="M", bar_height=None, op="vcarve", tool=None, id=None):
    """SHOP CODE: a QR code / Code 128 barcode for a part label as cut geometry at (x, y) (front-left of its quiet zone), `module` in
    per square / bar unit. op vcarve (T25 90 deg, sharp corners - the default) | pocket (a flat bit: modules >= 2 x its diameter) | none.
    Paint the face first: the cut modules read dark."""
    from .addins import shopcode as SC
    from .vector import bits as B
    m = _p(module)
    if op == "pocket":
        SC.check_bit(m, "pocket", B.bit(int(tool or 4))["dia"])
    elif op == "vcarve":
        b = B.bit(int(tool or 25))
        SC.check_bit(m, "vcarve", b["dia"], v_max_width=b["dia"])
    c = SC.vectors(kind, data, _p(x), _p(y), m, ecc, _p(bar_height) if bar_height else None)
    oid, v = _put(self, doc, id, c["vectors"], dict(tool="shop_code", kind=kind, data=str(data), module=m, ecc=ecc))
    kw = dict(tool=int(tool)) if tool else {}
    if op == "pocket":
        kw.setdefault("tool", 4)
    return dict(version=v, object=oid, size_in=[c["w"], c["h"]], version_qr=c.get("version"),
                op=_op(self, doc, op, oid, "Shop Code", **kw))


# ================================================================================ length
@read
def vector_length(self, doc, objects=None):
    """TOTAL LENGTH of the picked objects' lines (closed outlines all the way round), each and together: inches, feet-inches, mm"""
    from .units import frac
    from .vector import geom as G
    from .vector import job as J
    r = self.store.recipe(doc)
    ids = list(objects) if objects else [o["id"] for o in r["objects"]]
    if isinstance(objects, str):
        ids = [s.strip() for s in objects.split(",") if s.strip()]
    each, total = [], 0.0
    for i in ids:
        vecs, _ = J.vectors_of(r, [i], self.store, doc, shift=False)
        L = sum(G.length(v["pts"], v.get("closed", False)) for v in vecs)
        each.append(dict(object=i, inches=round(L, 4), lines=len(vecs)))
        total += L
    s16 = round(total * 16)                                      # to the nearest 1/16 first: 47.99999 in is 4' 0", not 3' 12"
    ft = s16 // 192
    return dict(objects=each, inches=round(total, 4), feet_inches=f"{ft}' {frac((s16 - 192 * ft) / 16, 16)}\"", mm=round(total * 25.4, 1))


# ================================================================================ surface patterns
@write
def vector_scatter(self, doc, shape="star", count=40, size=0.5, size_var=0.3, gap=0.15, seed=7, rotate=True, region=None, margin=1.25, id=None,
                   op="vcarve"):
    """RANDOM SCATTER: `count` shapes (circle | star | hex | diamond | square | triangle | leaf) `size` across (+- size_var), never
    closer than `gap`, inside `region` (an object) or the blank less `margin`; seed repeats the layout"""
    from .addins import textures as T
    reg = _region(self, doc, region, margin)
    s = T.scatter(reg, shape, int(count), _p(size), float(size_var), _p(gap), int(seed), bool(rotate))
    oid, v = _put(self, doc, id, s["vectors"], dict(tool="scatter", shape=shape, count=int(count), size=_p(size), seed=int(seed), region=region))
    return dict(version=v, object=oid, placed=s["placed"], asked=s["asked"], op=_op(self, doc, op, oid, "Scatter"))


@write
def vector_face_pattern(self, doc, style="crosshatch", spacing=0.375, angle=0.0, size=None, region=None, margin=1.25, depth=0.04, tool=25, id=None,
                        op="engrave"):
    """PATTERN ON A FACE: one of 13 styles (lines, crosshatch, diamonds, herringbone, chevron, brick, hex, fish_scale, dots, concentric,
    sunburst, waves, spiral) across `region` or the blank less `margin`; engraved `depth` deep with the V-bit (closed styles - diamonds,
    dots - are V-carved)"""
    from .addins import textures as T
    reg = _region(self, doc, region, margin)
    vecs = T.face_pattern(reg, style, _p(spacing), float(angle), _p(size) if size not in (None, "") else None)
    if not vecs:
        raise ValueError(f"the {style} pattern made nothing inside the region - smaller spacing")
    oid, v = _put(self, doc, id, vecs, dict(tool="face_pattern", style=style, spacing=_p(spacing), angle=float(angle), region=region))
    closed = all(x["closed"] for x in vecs)
    how = "vcarve" if (closed and op == "engrave") else op
    kw = dict(tool=int(tool)) if how == "engrave" else {}
    if how == "engrave":
        kw["depth"] = _p(depth)
    label = f"{style.replace('_', ' ').title()} Pattern"
    return dict(version=v, object=oid, lines=len(vecs), op=_op(self, doc, how, oid, label, **kw))


def _relief(self, doc, oid, reg, z, label, region, res, made):
    """a heightmap (Z <= 0 inches) over the region's bounding box -> the relief op, clipped to the region"""
    import numpy as np
    from .relief import shapes
    x0, y0, _, _ = reg.bounds
    r = self.store.recipe(doc)
    oid = oid or f"{made['tool']}{len(r['objects']) + 1}"
    if region:
        bound = region
    else:
        bound = f"{oid}_area"
        self.vector_add_shape(doc, "vectors", id=bound, vectors=_rings(reg))
    path = self.store.p(doc, "assets", f"{oid}_map.npy")
    shapes._save(np.asarray(z) - np.min(z), float(res), path, dict(tool=made["tool"], params=made))
    depth = round(float(np.max(z) - np.min(z)), 4)
    opid = self.vector_add_op(doc, "relief", [bound], label=label, file=path, x=round(x0, 6), y=round(y0, 6), depth=depth)["op"]
    return dict(object=bound, op=opid, map=path, depth=depth)


@write
def vector_wave(self, doc, wavelength=1.0, depth=0.125, angle=0.0, style="linear", region=None, margin=1.25, res=0.01, id=None):
    """WAVE TEXTURE: waves `wavelength` apart, `depth` from crest to trough (linear at `angle`, ripple from the centre, or cross) over
    `region` or the blank less `margin` -> a relief heightmap + the relief op (T7 ball finish, drop-cutter: it never gouges)"""
    from .addins import textures as T
    reg = _region(self, doc, region, margin)
    x0, y0, x1, y1 = reg.bounds
    cell = _p(res)
    z = T.wave_map(x1 - x0, y1 - y0, _p(wavelength), _p(depth), float(angle), style, cell)
    return _relief(self, doc, id, reg, z, "Wave Texture", region, cell, dict(tool="wave", wavelength=_p(wavelength), depth=_p(depth), style=style))


@write
def vector_basket(self, doc, strand=0.5, strands=3, depth=0.125, gap=0.04, region=None, margin=1.25, res=0.01, id=None):
    """BASKET WEAVE: blocks of `strands` strands `strand` wide, each block turned 90 deg to its neighbours, crowned strands dipping where
    they pass under (the Woven Amphora look) over `region` or the blank less `margin` -> relief heightmap + relief op"""
    from .addins import textures as T
    if _p(strand) < 0.3:
        raise ValueError("strand: at least 0.3 in - the T7 1/4 ball can't round a narrower strand")
    reg = _region(self, doc, region, margin)
    x0, y0, x1, y1 = reg.bounds
    cell = _p(res)
    z = T.basket_map(x1 - x0, y1 - y0, _p(strand), int(strands), _p(depth), _p(gap), cell)
    return _relief(self, doc, id, reg, z, "Basket Weave", region, cell, dict(tool="basket", strand=_p(strand), strands=int(strands), depth=_p(depth)))


@write
def vector_knurl(self, doc, pitch=0.2, angle=30.0, depth=None, region=None, margin=1.25, tool=25, id=None):
    """KNURL: crossing V grooves `pitch` apart at +-`angle` from across the board; a 90 deg V `pitch`/2 deep meets its neighbour at a
    sharp ridge (diamond pyramids). Shallower = flat-topped diamonds."""
    from .addins import textures as T
    from .vector import bits as B
    b = B.bit(int(tool))
    if b["shape"] != "v":
        raise ValueError(f"T{tool} is not a V-bit - a knurl needs one (T25 90 deg)")
    full = B.v_depth_for_width(int(tool), _p(pitch))
    d = _p(depth) if depth not in (None, "") else round(full, 4)
    if d > b["flute"] + 1e-9:
        raise ValueError(f"{d} in deep is past the {b['flute']} in of T{tool}'s cone we know - a finer pitch (0.25 in or less)")
    reg = _region(self, doc, region, margin)
    vecs = T.knurl_lines(reg, _p(pitch), float(angle))
    oid, v = _put(self, doc, id, vecs, dict(tool="knurl", pitch=_p(pitch), angle=float(angle), depth=d, region=region))
    return dict(version=v, object=oid, grooves=len(vecs), depth=d, op=_op(self, doc, "engrave", oid, "Knurl", tool=int(tool), depth=d))


@write
def vector_maze(self, doc, cell=0.5, seed=7, cut="paths", depth=0.125, tool=None, region=None, margin=1.25, id=None):
    """MAZE FILL: a perfect maze grown inside `region` (or the blank less `margin`), `cell` square cells. cut=paths: the corridors as a
    round-bottom channel (T7 1/4 ball by default, or T4 1/8 flat: cell at least 2 x the bit - a marble maze, a puzzle lid); cut=walls:
    the walls engraved (T25 V)"""
    from .addins import textures as T
    from .vector import bits as B
    tl = int(tool or (7 if cut == "paths" else 25))
    if cut == "paths" and _p(cell) < 2 * B.bit(tl)["dia"] - 1e-9:
        raise ValueError(f"{_p(cell)} in cells with T{tl} ({B.bit(tl)['dia']} in) leave no wall - cells at least {2 * B.bit(tl)['dia']} in")
    reg = _region(self, doc, region, margin)
    m = T.maze(reg, _p(cell), int(seed), cut)
    oid, v = _put(self, doc, id, m["vectors"], dict(tool="maze", cell=_p(cell), seed=int(seed), cut=cut, start=m["start"], end=m["end"], region=region))
    out = dict(version=v, object=oid, cells=m["cells"], start=m["start"], end=m["end"])
    out["op"] = _op(self, doc, "engrave", oid, "Maze", tool=tl, depth=_p(depth))
    return out


# ================================================================================ drawer bins + lids
def _rings(poly):
    from .vector import geom as G
    out = []
    for p in G.polys(poly):
        out.append(dict(closed=True, pts=[[round(a, 6), round(b, 6)] for a, b in list(p.exterior.coords)[:-1]]))
        out += [dict(closed=True, pts=[[round(a, 6), round(b, 6)] for a, b in list(h.coords)[:-1]]) for h in p.interiors]
    return out


def drawer_bins(self, name, cols=4, rows=3, bins="1x1:4, 2x1:2", pitch=None, height=1.5, wall=0.25, floor=0.25, base_t=0.5, base_depth=0.1875,
                web=0.25, gap=0.02, feet=True, baseplate=True, material="pine", date=None, x=2.0, y=2.0):
    """DRAWER BINS: a Gridfinity-style organiser made in WOOD. A baseplate cols x rows cells (`pitch`, default 42 mm) with a pocket per
    cell, and the bins ("2x1:3, 1x1:4" = three 2-by-1 and four 1-by-1) hollowed from a `height` thick board: jobs '<name> Baseplate',
    '<name> Bin Feet' (cut FIRST, board face down: a channel round each foot) and '<name> Bins' (turn the board over left-to-right,
    same corner on the fence block: cavities + cut-out)"""
    from .addins import bins as BN
    P = _p(pitch) if pitch not in (None, "") else BN.PITCH_42MM
    cols, rows = int(cols), int(rows)
    if not (1 <= cols <= 24 and 1 <= rows <= 24):
        raise ValueError("cols and rows: 1 .. 24 cells")
    H, Wl, Fl, bt, bd, wb, gp = _p(height), _p(wall), _p(floor), _p(base_t), _p(base_depth), _p(web), _p(gap)
    if bd >= bt - 0.125:
        raise ValueError(f"cell pockets {bd} deep leave less than 1/8 in under them in a {bt} in plate")
    if Fl + (bd if feet else 0) >= H - 0.25:
        raise ValueError("the floor and feet leave no cavity - a taller bin")
    date = date or _today()
    sizes = BN.parse_bins(bins)
    from .cam.body_jobs import tabs_leave_wood
    wood = {"tab_width_is_wood": True} if tabs_leave_wood(self.shop) else {}    # T3: the shop's cut_out_tabs_leave_wood
    jobs, why, cut = [], [], []
    if baseplate:
        W, Hb, cells, plate = BN.baseplate(cols, rows, P, wb, 0.125)
        doc = f"{name} Baseplate"
        self.vector_new(doc, W, Hb, bt, material, x, y, date)
        self.vector_add_shape(doc, "vectors", id="cells", vectors=[v for c in cells for v in _rings(c)])
        self.vector_add_shape(doc, "vectors", id="plate", vectors=_rings(plate))
        self.vector_add_op(doc, "pocket", ["cells"], label="Cell Pockets", depth=bd, tool=2)
        self.vector_add_op(doc, "profile", ["plate"], label="Cutout", **wood)
        jobs.append(doc)
        cut.append(dict(part=f"{name} Baseplate", qty=1, T=bt, W=round(rows * P, 4), L=round(cols * P, 4), species=material))
        why.append(f"baseplate {cols} x {rows} cells of {P:.4f} in ({P * 25.4:.1f} mm): a pocket per cell {P - wb:.4f} in square, {bd} deep, "
                   f"corners R1/8 (T2); {wb} in rails between")
    parts = [BN.bin_parts(u, v, P, wb, gp, Wl) for u, v in sizes]
    place, bw, bh = BN.shelf([(p["W"], p["D"]) for p in parts])
    from shapely import affinity
    top = f"{name} Bins"
    self.vector_new(top, bw, bh, H, material, x, y, date)
    if feet:
        fdoc = f"{name} Bin Feet"
        self.vector_new(fdoc, bw, bh, H, material, x, y, date)
    foot_h = round(bd - 0.0125, 4)
    cav, outs, chans = [], [], []
    for k, px, py in place:
        p = parts[k]
        u, v = sizes[k]
        bid = f"bin{k + 1}_{u}x{v}"
        mv = lambda g: affinity.translate(g, px, py)                         # noqa: E731
        self.vector_add_shape(top, "vectors", id=f"{bid}_cavity", vectors=_rings(mv(p["cavity"])))
        self.vector_add_shape(top, "vectors", id=bid, vectors=_rings(mv(p["outline"])))
        cav.append(f"{bid}_cavity")
        outs.append(bid)
        if feet:
            from shapely.ops import unary_union
            chan = mv(p["outline"]).buffer(0.3, join_style="mitre").difference(unary_union([mv(f) for f in p["feet"]]))
            self.vector_add_shape(fdoc, "vectors", id=f"{bid}_feet", vectors=_rings(BN.mirror_x(chan, bw)))
            chans.append(f"{bid}_feet")
        cut.append(dict(part=f"{name} Bin {u}x{v}", qty=1, T=H, W=round(p["D"], 4), L=round(p["W"], 4), species=material))
    if feet:
        self.vector_add_op(fdoc, "pocket", chans, label="Foot Channels", depth=foot_h, tool=2)
        jobs.append(fdoc)
        why.append(f"FEET FIRST: board face down, a channel {foot_h} deep round every foot (feet {gp} in smaller than the cell pockets each "
                   "side); then turn the board over LEFT-TO-RIGHT (same front-left corner on the fence block) for the bins")
    self.vector_add_op(top, "pocket", cav, label="Cavities", depth=round(H - Fl, 4), tool=3, depth_per_pass=0.125)
    self.vector_add_op(top, "profile", outs, label="Cutout", tool=1, **wood)
    jobs.append(top)
    why.append(f"bins from a {H} in board: walls {Wl}, floor {Fl}, cavity corners R1/4; each bin {gp} in inside its cells all round "
               "(seasonal swell). cavities: SHOP-144 1/4 upcut, 2 in cut, 1/8 per pass; cut-out: T1 1/2 compression")
    for jd in jobs:
        r = self.store.recipe(jd)
        r["bins"] = dict(name=name, pitch=P, cols=cols, rows=rows, bins=[f"{u}x{v}" for u, v in sizes], jobs=jobs, why=why, cut_list=cut,
                         order=jobs)
        self.store.save_recipe(jd, r)
    self._shoplog("drawer_bins", dict(name=name, cols=cols, rows=rows, bins=bins))
    return dict(jobs=jobs, why=why, cut_list=cut, grid=BN.stats(cols, rows, P), board=[round(bw, 4), round(bh, 4), H])


def lid_make(self, name, w=None, d=None, opening_w=None, opening_d=None, t=0.5, lip=0.25, clearance=0.02, opening_r=0.25, for_bin=None, pitch=None,
             wall=0.25, gap=0.02, material="pine", date=None, x=2.0, y=2.0):
    """LID MAKER: a plug lid w x d whose plug fits an opening_w x opening_d hole (`clearance` all round), cut UNDERSIDE UP in one setup:
    the waste round the plug pocketed `lip` deep, then the outline cut out. for_bin="2x1" takes the sizes from a Drawer Bins bin."""
    from .addins import bins as BN
    if for_bin:
        u, v = BN.parse_bins(for_bin)[0]
        P = _p(pitch) if pitch not in (None, "") else BN.PITCH_42MM
        p = BN.bin_parts(u, v, P, 0.25, _p(gap), _p(wall))
        w, d = p["W"], p["D"]
        opening_w, opening_d, opening_r = p["W"] - 2 * _p(wall), p["D"] - 2 * _p(wall), 0.25
    if None in (w, d, opening_w, opening_d):
        raise ValueError("give w, d, opening_w and opening_d - or for_bin (2x1)")
    T_, lp = _p(t), _p(lip)
    if lp >= T_ - 0.125:
        raise ValueError(f"a {lp} in plug on a {T_} in lid leaves less than 1/8 in on top")
    L = BN.lid(_p(w), _p(d), _p(opening_w), _p(opening_d), _p(opening_r), _p(clearance))
    doc = f"{name} Lid"
    self.vector_new(doc, L["W"], L["H"], T_, material, x, y, date or _today())
    self.vector_add_shape(doc, "vectors", id="waste", vectors=_rings(L["waste"]))
    self.vector_add_shape(doc, "vectors", id="lid", vectors=_rings(L["outline"]))
    self.vector_add_op(doc, "pocket", ["waste"], label="Plug Shoulder", depth=lp)
    self.vector_add_op(doc, "profile", ["lid"], label="Cutout")
    why = [f"UNDERSIDE UP: the plug {_p(opening_w) - 2 * _p(clearance):.4f} x {_p(opening_d) - 2 * _p(clearance):.4f} stands {lp} proud "
           f"({_p(clearance)} in clearance all round), the rest of the lid {T_ - lp:.4f} thick overhangs the walls"]
    r = self.store.recipe(doc)
    r["lid"] = dict(name=name, w=_p(w), d=_p(d), opening=[_p(opening_w), _p(opening_d)], why=why)
    self.store.save_recipe(doc, r)
    self._shoplog("lid_make", dict(name=name, w=w, d=d, for_bin=for_bin))
    return dict(jobs=[doc], why=why, cut_list=[dict(part=f"{name} Lid", qty=1, T=T_, W=round(_p(d), 4), L=round(_p(w), 4), species=material)])


_attach(drawer_bins, "shop")
_attach(lid_make, "shop")


# ================================================================================ bit labels
@read
def bit_labels(self, out, numbers=None, qr=True, label_w=2.625, label_h=1.0, font_pt=10.0):
    """BIT LABELS: one label per bit with a T number in our tool library (or only `numbers`, "1,2,25") -> a letter-size PDF at `out`
    (T number, type, diameter, shank, cut length, brand + model, SHOP id, QR of 'T<n> <SHOP id>'), 10 pt and up, black"""
    from .addins import bitlabels as BL
    from .libs.shop import SHOPDATA
    if not str(out).lower().endswith(".pdf"):
        out = str(out) + ".pdf"
    rows = BL.label_rows(BL.load_tools(SHOPDATA), numbers)
    rep = BL.make_pdf(rows, out, _p(label_w), _p(label_h), qr=bool(qr), font_pt=float(font_pt))
    rep["bits"] = [r["title"] for r in rows]
    return rep


for _f in (vector_sign_text, vector_text_arc, vector_number_run, text_fields, vector_text_fields, vector_text_refresh, shop_code, vector_shop_code, vector_length,
           vector_scatter, vector_face_pattern, vector_wave, vector_basket, vector_knurl, vector_maze, bit_labels):
    _attach(_f)
