r"""The FREE LIBRARY in Bois D'Arc Design (Joe 10-20: "we also need to see if there is a free repository out there that can add to our clipart
and reliefs"). Free art whose licence lets Joe SELL what he carves from it - CC0 / public domain first, CC-BY with its credit on
the READ FIRST, never NC / ND (cozy/freelib/licences.py has what each source's own terms say, read 10-20).

  freelib_sources   every source: what it gives, its licence (as its own page states it), status (works / browse only / Joe to sign in)
  freelib_search    search the library and the sources at once (OK-to-sell only unless asked): local items + online results + links
  freelib_download  one search result -> downloaded + converted to open formats in Cozy Clipart\Free Library (+ its record)
  freelib_item      one item's record (licence, credit, files, size)
  freelib_use       put an item into a Manufacture job (vectors + a V-carve / engrave op; a relief / texture / terrain + the relief
                    op) or a design's relief slot - its credit goes into the job's notes (printed on the READ FIRST)
  freelib_terrain   USGS 3DEP elevation for a lat / long box -> a topo relief sized to a board (lakes dropped)
  freelib_credits   the credit lines of the free-library art a job uses
  freelib_recheck   Smithsonian models whose CC0 could not be confirmed yet: ask their records again
  freelib_sheet     a contact sheet + licence table of the library (or one kind) into a folder"""
import os

import numpy as np

from .core.api import COMMANDS, UI, Cozy

PANEL = ("Free Library", None)


def _attach(fn, kind):
    fn.cozy_kind = kind
    COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _b(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on") if not isinstance(v, bool) else v


def _num(v, default=None):
    if v in (None, ""):
        return default
    from .units import parse
    return float(parse(v))


def freelib_sources(self):
    """every free source: kind, licence as its own terms page states it, the page, status (search + download / browse only / Joe to sign in / not used)"""
    from .freelib import licences as L, sources as S
    toks = S.tokens()
    out = []
    for k, s in L.SOURCES.items():
        st = s["status"]
        if k == "sketchfab" and toks.get("sketchfab"):
            st = "search + download (Joe's token)"
        out.append(dict(key=k, name=s["name"], kind=s["kind"], licence=s["licence"], licence_url=s["licence_url"], site=s["site"],
                        status=st, terms=s["terms"], quote=s.get("quote"), checked=L.CHECKED))
    return dict(sources=out, rule="Joe sells what he carves: CC0 / public domain = OK to sell; CC-BY = OK with the credit (READ FIRST); "
                                   "BY-SA = not called OK; NC / ND = never", root=_root())


def freelib_search(self, query="", kind="vector", source="", ok_to_sell_only=True, online=True, page=0, limit=30):
    """search the free library (already downloaded) and the free sources (online) at once: query words, kind (vector / relief /
    texture / terrain), one source or all; OK-to-sell only unless ok_to_sell_only is off (NC / ND are never shown)"""
    from .freelib import core
    return core.search(str(query or ""), str(kind or ""), str(source or ""), _b(ok_to_sell_only), _b(online), int(page or 0),
                       max(1, min(60, int(limit or 30))), root=_root())


def freelib_download(self, id, width=None, depth=None, view="front"):
    """download one search result (its id) and convert it to open formats in Cozy Clipart\\Free Library: vectors -> SVG; models ->
    a relief `width` wide (default 8 in) `depth` deep (default 3/8) seen from `view` (front / back / left / right / top);
    textures -> a heightmap tile. Already downloaded = the record as it is"""
    from .freelib import core
    from .relief import library
    r = core.download(str(id), width_in=_num(width), depth_in=_num(depth), view=str(view or "front"), root=_root())
    library._INDEX.clear()                                        # the relief library reads its roots again
    return r


def freelib_item(self, id):
    """one free-library item's record: source, URL, licence, author, credit, OK to sell (and why), files, size"""
    from .freelib import store
    r = store.get(str(id), _root()) or store.seen(str(id))
    if not r:
        raise KeyError(f"{id}: not in the free library (search, then download)")
    return r


def freelib_terrain(self, lat0, lon0, lat1, lon1, board_w=12.0, board_h=9.0, depth=0.5, name=None, lakes=True):
    """a carved TOPO relief of a lat / long box (two corners, any order; west longitudes are negative) from USGS 3DEP elevation
    (public domain), grown to the board's shape (board_w x board_h in), the highest ground `depth` above the lowest, flat water
    dropped 1/32 so lakes read as water -> a terrain item in the library (PNG + STL + JSON)"""
    from .freelib import core
    from .relief import library
    r = core.terrain(lat0, lon0, lat1, lon1, _num(board_w, 12.0), _num(board_h, 9.0), _num(depth, 0.5), name=name or None, lakes=_b(lakes),
                     root=_root())
    library._INDEX.clear()
    return r


def freelib_library_status(self):
    """the expansive library: per source, items listed / downloaded / waiting / failed, OK to sell, master size (GB, Area51 I:) and
    index size (MB, Google Drive) - read from the index files Drive brings to this machine"""
    from .freelib import bulk, index
    import sqlite3
    out = {}
    for p in index.local_copies():
        src = os.path.splitext(os.path.basename(p))[0]
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        n, ok, b = c.execute("select count(*), coalesce(sum(ok_to_sell),0), coalesce(sum(bytes),0) from items").fetchone()
        kinds = dict(c.execute("select kind, count(*) from items group by kind").fetchall())
        exported = (c.execute("select v from meta where k='exported'").fetchone() or [None])[0]
        c.close()
        out[src] = dict(items=n, ok_to_sell=ok, kinds=kinds, master_gb=round(b / 1e9, 2), index_mb=round(os.path.getsize(p) / 1e6, 1),
                        exported=exported)
    work = bulk.status() if os.path.isdir(bulk.MASTER) else None   # on Area51 the work lists too (waiting / failed)
    return dict(index=out, work=work, master=bulk.MASTER, index_folder=bulk.INDEX,
                total_items=sum(v["items"] for v in out.values()))


def freelib_recheck(self):
    """Smithsonian models whose CC0 could not be confirmed yet (the public key allows a few calls an hour): ask their records again"""
    from .freelib import core
    return core.recheck(_root())


def freelib_credits(self, doc):
    """the credit lines of the free-library art this job or design uses (CC-BY ones must go with the piece)"""
    r = self.store.recipe(doc)
    cr = r.get("credits", [])
    return dict(doc=doc, credits=cr, must=[c for c in cr if c.get("needs_credit")],
                read_first=[n for n in r.get("notes", []) if n.startswith(("CREDIT", "Free Library"))])


def _root():
    from .freelib import ROOT
    return os.environ.get("COZY_FREELIB") or ROOT


def _credit_note(self, doc, rec, oid):
    """the item's credit into the job's notes (READ FIRST prints them) + a structured credits list"""
    r = self.store.recipe(doc)
    if not rec.get("ok_to_sell"):
        line = f"NOT FOR SALE (personal piece only): {rec['title']} - {rec['licence']}: {rec.get('ok_why')} ({rec.get('url') or ''})"
    elif rec.get("needs_credit"):
        line = f"CREDIT (CC-BY - goes with the piece and its listing): {rec['attribution']}"
    else:
        line = f"Free Library: {rec['title']} - {rec['licence']} from {rec['source']}, OK to sell ({rec.get('url') or ''})"
    notes = r.setdefault("notes", [])
    if line not in notes:
        notes.append(line)
    cr = r.setdefault("credits", [])
    if not any(c.get("id") == rec["id"] for c in cr):
        cr.append(dict(id=rec["id"], object=oid, title=rec["title"], licence=rec["licence"], author=rec.get("author"), url=rec.get("url"),
                       attribution=rec["attribution"], needs_credit=bool(rec.get("needs_credit")), ok_to_sell=bool(rec.get("ok_to_sell"))))
    v, _, _ = self.store.save_recipe(doc, r)
    return line, v


def _heights(rec):
    """an item's heightmap -> (z inches with row 0 = FRONT (Y up), width, height, x cell, y cell)"""
    from .model.relief import load_map
    h = np.asarray(load_map(rec["files"]["heightmap"]), float)    # 0..1, row 0 = top of the picture
    w, hh = (float(v) for v in rec["size_in"])
    return h[::-1] * float(rec["depth_in"]), w, hh, w / max(h.shape[1] - 1, 1), hh / max(h.shape[0] - 1, 1)


def _even(z, rx, ry):
    """a heightmap with cells rx x ry -> square cells of min(rx, ry) (the relief op reads one cell size)"""
    if abs(rx - ry) <= 1e-9 * max(rx, ry):
        return z, rx
    from scipy import ndimage
    c = min(rx, ry)
    return ndimage.zoom(z, (ry / c, rx / c), order=1), c


def freelib_use(self, doc, id, x=None, y=None, width=None, depth=None, op="auto", slot=None, margin=1.25, region_w=None, region_h=None,
                tool=None, personal=False):
    """put a free-library item into a job (or a design's relief slot): VECTORS imported `width` wide (default: as drawn, shrunk to fit
    the blank less `margin`) at x, y (front-left; default centred) + a V-carve op (op: auto / vcarve / engrave / pocket / none);
    a RELIEF / TERRAIN as the relief op at its size (or `width`), `depth` deep; a TEXTURE tiled over region_w x region_h at x, y (default
    the blank less `margin`) as the relief op. slot = put a relief into that design slot instead (relief_place). The item's credit goes
    into the job's notes (READ FIRST) - CC-BY art must carry it."""
    from .freelib import core, store
    from .relief import library
    rec = store.get(str(id), _root())
    if rec is None or not rec.get("downloaded"):
        rec = core.download(str(id), root=_root())
        library._INDEX.clear()
    if rec["kind"] == "picture":
        raise ValueError(f"{rec['title']} is a picture (an engraving / plate): trace it first (the picture-trace), then use the vectors - "
                         f"{(rec.get('files') or {}).get('picture')}")
    if not rec.get("ok_to_sell") and not _b(personal):
        raise PermissionError(f"{rec['title']}: NOT OK to sell ({rec.get('ok_why')}) - give personal=true for a piece that is not for "
                              "sale (the READ FIRST then says NOT FOR SALE)")
    if slot:
        if rec["kind"] == "vector":
            raise ValueError("a vector goes into a job, not a relief slot")
        rid = library._id(rec["files"]["heightmap"])
        library._INDEX.clear()
        out = self.relief_place(doc, rid, str(slot))
        line, v = _credit_note(self, doc, rec, str(slot))
        return dict(out, credit=line, item=rec["id"], licence=rec["licence"], ok_to_sell=rec["ok_to_sell"])
    r = self.store.recipe(doc)
    if r.get("kind") != "vector_job":
        raise ValueError(f"{doc} is not a vector job: make its Setup first (MANUFACTURE > SETUP), or give slot= for a design")
    st = r["stock"]
    m = float(_num(margin, 1.25))
    oid = f"fl{len(r['objects']) + 1}"
    while any(o["id"] == oid for o in r["objects"]):
        oid += "b"
    if rec["kind"] == "vector":
        from .io import vectors as IV
        d = IV.read(rec["files"]["svg"])
        x0, y0, x1, y1 = d["bbox"]
        sw, sh = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        want = _num(width)
        if want is None:
            want = min(sw, st["w"] - 2 * m, (st["h"] - 2 * m) * sw / sh)
        if want <= 0:
            raise ValueError(f"no room: the {st['w']:g} x {st['h']:g} blank less {m:g} margins - give a width or a smaller margin")
        s = float(want) / sw
        px = _num(x, (st["w"] - sw * s) / 2)
        py = _num(y, (st["h"] - sh * s) / 2)
        out = self.vector_import(doc, rec["files"]["svg"], id=oid, dx=px - x0 * s, dy=py - y0 * s, scale=s)
        closed = rec.get("closed", 1)
        how = (op or "auto").lower()
        if how == "auto":
            how = "vcarve" if closed else "engrave"
        opid = None
        if how != "none":
            kw = {"tool": int(tool)} if tool else {}
            if how == "engrave":
                kw.setdefault("depth", _num(depth, 0.04))
            opid = self.vector_add_op(doc, how, [oid], label=f"{rec['title'][:40]} ({how})", **kw)["op"]
        line, v = _credit_note(self, doc, rec, oid)
        return dict(object=oid, op=opid, version=v, size_in=[round(sw * s, 4), round(sh * s, 4)], at=[round(px, 4), round(py, 4)],
                    credit=line, item=rec["id"], licence=rec["licence"], ok_to_sell=rec["ok_to_sell"])
    from .relief import shapes
    z, w, h, rx, ry = _heights(rec)
    if rec["kind"] == "texture":
        rw = _num(region_w, st["w"] - 2 * m)
        rh = _num(region_h, st["h"] - 2 * m)
        if rw <= 0 or rh <= 0:
            raise ValueError(f"the texture's area is {rw:g} x {rh:g} in - give region_w / region_h or a smaller margin")
        cell = 0.01 if rw * rh / 1e-4 < 8e6 else 0.02
        nx, ny = int(round(rw / cell)) + 1, int(round(rh / cell)) + 1
        ix = (np.round((np.arange(nx) * cell % w) / rx).astype(int)) % z.shape[1]
        iy = (np.round((np.arange(ny) * cell % h) / ry).astype(int)) % z.shape[0]
        dz = _num(depth)
        z = z[np.ix_(iy, ix)] * ((dz / max(float(rec["depth_in"]), 1e-9)) if dz else 1.0)
        w, h, res = rw, rh, cell
    else:
        z, res = _even(z, rx, ry)
        want = _num(width)
        if want is not None and want <= 0:
            raise ValueError("width: more than 0")
        if want:
            k = float(want) / w
            w, h, res = w * k, h * k, res * k
        dz = _num(depth)
        if dz:
            z = z * (dz / max(float(z.max()), 1e-9))
    px = _num(x, (st["w"] - w) / 2)
    py = _num(y, (st["h"] - h) / 2)
    if w > st["w"] + 1e-6 or h > st["h"] + 1e-6:
        raise ValueError(f"{rec['title']} is {w:.2f} x {h:.2f} in - bigger than the {st['w']:g} x {st['h']:g} blank (give a smaller width)")
    bound = f"{oid}_area"
    self.vector_add_shape(doc, "rect", id=bound, x0=px, y0=py, x1=px + w, y1=py + h)
    path = self.store.p(doc, "assets", f"{oid}_map.npy")
    shapes._save(z - z.min(), float(res), path, dict(tool="free_library", item=rec["id"], licence=rec["licence"]))
    deep = round(float(z.max() - z.min()), 4)
    opid = self.vector_add_op(doc, "relief", [bound], label=f"{rec['title'][:40]}", file=path, x=round(px, 6), y=round(py, 6), depth=deep)["op"]
    line, v = _credit_note(self, doc, rec, bound)
    return dict(object=bound, op=opid, map=path, depth=deep, size_in=[round(w, 4), round(h, 4)], at=[round(px, 4), round(py, 4)], version=v,
                credit=line, item=rec["id"], licence=rec["licence"], ok_to_sell=rec["ok_to_sell"])


def freelib_sheet(self, out, kind="", query="", ok_to_sell_only=False, title="Bois D'Arc Design Free Library"):
    """a contact sheet (pictures with title, source, licence, OK to sell) + the licence table (Markdown + CSV) of the library, or one kind"""
    from .freelib import sheet
    return sheet.write(str(out), str(kind or ""), str(query or ""), _b(ok_to_sell_only), str(title), _root())


for _f, _k in ((freelib_sources, "read"), (freelib_search, "read"), (freelib_item, "read"), (freelib_credits, "read"),
               (freelib_library_status, "read"), (freelib_download, "shop"), (freelib_terrain, "shop"), (freelib_recheck, "shop"),
               (freelib_sheet, "shop")):
    _attach(_f, _k)

from .core.api import write as _write  # noqa: E402

freelib_use = _write(freelib_use)
UI["freelib_use"] = PANEL
setattr(Cozy, "freelib_use", freelib_use)
