"""Search every free source at once, download + convert one item, make a terrain relief - the free library's verbs (the API and
the seed both call these)."""
import os
import shutil
import time

from . import CACHE, KINDS, ROOT, licences as L, net, sources as S, store
from . import convert as CV

RELIEF_W, RELIEF_D = 8.0, 0.375          # a downloaded model becomes an 8 in wide relief, 3/8 deep (resize when it is placed)
TEXTURE_D = 0.0625                       # textures carve 1/16 deep unless asked


def search(query="", kind="vector", source="", ok_only=True, online=True, page=0, limit=30, thumbs=True, root=None):
    """-> dict(local=[items already in the library], online=[found on the sources, not downloaded], browse=[links to sources we may
    not fetch], errors={source: why}, notes=[...]). OK to sell first unless ok_only is off (then NC / ND are still never shown)."""
    if kind and kind not in KINDS:
        raise ValueError(f"kind: one of {KINDS}")
    local = store.search(query, kind, source, ok_only, 500, root)
    have = {r["id"] for r in store.items(root)}
    out, errors, browse, notes = [], {}, [], []
    library, counts = [], {}
    if kind != "terrain":                                          # the expansive library's index (Drive): instant, offline-safe
        try:
            from . import index
            ix = index.search(query, kind, source, ok_only, limit, int(page) * int(limit))
            library = [r for r in ix["items"] if r["id"] not in have]
            counts = ix["counts"]
            have |= {r["id"] for r in library}
        except Exception as e:                                     # an index that cannot be read never stops the live search
            errors["index"] = f"{type(e).__name__}: {e}"[:300]
    if online and kind != "terrain":
        keys = [source] if source else S.BY_KIND.get(kind or "vector", [])
        for k in keys:
            p = S.PROVIDERS.get(k)
            if p is None:
                continue
            if isinstance(p, S.BrowseOnly):
                if query:
                    browse.append(dict(source=k, name=L.SOURCES[k]["name"], url=p.link(query), why=L.SOURCES[k]["status"]))
                continue
            try:
                hits = p.search(query, int(page), int(limit), kind=kind)
            except Exception as e:
                errors[k] = f"{type(e).__name__}: {e}"[:300]
                continue
            for r in hits:
                if r["id"] in {x["id"] for x in library}:
                    continue                                       # already in the master library: its index row is shown
                r["downloaded"] = r["id"] in have
                if ok_only and not r["ok_to_sell"]:            # (a Smithsonian model's CC0 is confirmed again at download)
                    continue
                out.append(r)
            if k == "polyhaven" and hits:
                notes.append("Poly Haven results: powered by Poly Haven (polyhaven.com) - CC0")
            if k == "sketchfab" and hits and not S.tokens().get("sketchfab"):
                notes.append("Sketchfab: search works; downloading needs Joe to sign in (his own API token in shopdata\\freelib_tokens.json)")
        store.remember(out)
        if thumbs:
            for r in out:
                r["thumb"] = net.thumb(r.get("thumb_url"))
    for r in local:
        r["thumb"] = r.get("picture")
    return dict(query=query, kind=kind, ok_only=bool(ok_only), local=local, library=library, library_counts=counts, online=out,
                browse=browse, errors=errors, notes=notes, count=len(local) + len(library) + len(out))


def download(rid, rec=None, width_in=None, depth_in=None, view="front", theme=None, root=None, force=False, check=True):
    """fetch one item from its source, convert it to open formats in the library, write its record -> the record. A Smithsonian
    model's CC0 is confirmed against its Open Access record (check=False: later, many in one call - recheck())"""
    have = store.get(rid, root)
    if have and not force and have.get("downloaded"):
        return have
    if not force and not rec:
        from . import index
        ix = index.get(rid)
        if ix:                                                     # in the master library: fetch it from there (or its source)
            return index.materialize(ix, root)
    rec = dict(rec or store.seen(rid) or {})
    if not rec:
        raise KeyError(f"{rid}: not found - search for it first (the id comes from a search)")
    if not rec.get("listed", True):
        raise PermissionError(f"{rid}: {rec.get('ok_why')} - never downloaded")
    p = S.PROVIDERS.get(rec["source"])
    if p is None:
        raise ValueError(f"{rec['source']}: not a source we fetch from")
    folder, name = store.folder_for(rec, root)
    os.makedirs(folder, exist_ok=True)
    rec.update(folder=folder, name=name, theme=theme or rec.get("theme"))
    try:
        src = os.path.join(CACHE, "src", rec["source"], store.slug(rec["remote_id"], 80))   # big source files stay out of Drive
        got = p.fetch(rec, folder, name, src)
        if rec["source"] == "smithsonian":
            if check:
                S.PROVIDERS["smithsonian"].check_many([rec])
            elif not rec.get("licence_checked"):
                rec.update(licence="unverified", licence_note="CC0 not confirmed yet (checked in a batch: freelib_recheck)")
        L.stamp(rec)
        if not rec.get("listed", True):
            raise PermissionError(f"{rid}: {rec['ok_why']}")
        base = os.path.join(folder, name)
        meta = dict(name=rec["title"], source=f"Free Library - {L.SOURCES[rec['source']]['name']}", library_source=f"Free Library - "
                    f"{L.SOURCES[rec['source']]['name']}", licence=rec["licence"], ok_to_sell=rec["ok_to_sell"], credit=rec["attribution"],
                    url=rec.get("url"), engine="Free Library")
        if rec["kind"] == "vector":
            info = CV.vector_item(got["svg"], base + "_picture.png")
            rec.update(files=dict(svg=got["svg"], picture=info.pop("picture")), picture=base + "_picture.png", **info)
        elif rec["kind"] == "relief":
            rr = CV.mesh_relief(got["mesh"], base, meta, float(width_in or RELIEF_W), float(depth_in or RELIEF_D), view)
            rec.update(files=dict(heightmap=rr["heightmap"], stl=rr["stl"], relief=base + "_relief.json", picture=rr["picture"]),
                       source_file=got["mesh"], picture=rr["picture"], size_in=[float(rr["w_in"]), float(rr["h_in"])],
                       depth_in=float(rr["depth_in"]), view=view)
        elif rec["kind"] == "texture":
            rr = CV.texture_map(got["height"], base, meta, rec.get("dims_mm"), float(depth_in or TEXTURE_D))
            rec.update(files=dict(heightmap=rr["heightmap"], relief=base + "_relief.json", picture=rr["picture"]), source_file=got["height"],
                       picture=rr["picture"], size_in=[float(rr["w_in"]), float(rr["h_in"])], depth_in=float(rr["depth_in"]))
        rec.update(downloaded=True, downloaded_at=time.strftime("%Y-%m-%d %H:%M:%S"), thumb=rec.get("picture"))
        if rec.get("needs_credit"):
            with open(os.path.join(folder, "CREDIT.txt"), "w", encoding="utf-8") as f:
                f.write(rec["attribution"] + "\n\nThis credit goes with anything made from it (Bois D'Arc Design prints it on the job's READ FIRST).\n")
        return store.save(rec, root)
    except Exception:
        if not os.listdir(folder) or not any(f.endswith("_item.json") for f in os.listdir(folder)):
            shutil.rmtree(folder, ignore_errors=True)               # a failed download leaves nothing half-made behind
        raise


def terrain(lat0, lon0, lat1, lon1, board_w=12.0, board_h=9.0, depth_in=0.5, name=None, lakes=True, root=None):
    """USGS 3DEP elevation for a lat / long box -> a carved topo relief sized to the board, saved in the library as a terrain item"""
    vals = [float(v) for v in (lat0, lon0, lat1, lon1)]
    if not all(-90 <= v <= 90 for v in vals[::2]) or not all(-180 <= v <= 180 for v in vals[1::2]):
        raise ValueError("latitudes -90..90, longitudes -180..180 (west is negative: Texas is about 30, -97)")
    if float(board_w) <= 0 or float(board_h) <= 0 or not 0 < float(depth_in) <= 2:
        raise ValueError("the board needs a width and height, and a depth up to 2 in")
    title = name or f"Terrain {vals[0]:.4f} {vals[1]:.4f} to {vals[2]:.4f} {vals[3]:.4f}"
    rid = f"usgs:{vals[0]:.5f},{vals[1]:.5f},{vals[2]:.5f},{vals[3]:.5f},{float(board_w):g}x{float(board_h):g}x{float(depth_in):g}"
    rec = L.stamp(dict(id=rid, source="usgs", remote_id=rid.split(":", 1)[1], kind="terrain", title=title, licence="Public domain",
                       author="U.S. Geological Survey, 3D Elevation Program", url="https://apps.nationalmap.gov/3depdem/", tags=["terrain", "topo"]))
    folder, nm = store.folder_for(rec, root)
    os.makedirs(folder, exist_ok=True)
    base = os.path.join(folder, nm)
    meta = dict(name=title, source="Free Library - USGS 3DEP", library_source="Free Library - USGS 3DEP elevation", licence="Public domain",
                ok_to_sell=True, credit=rec["attribution"], engine="Free Library")
    rr = CV.terrain(*vals, float(board_w), float(board_h), float(depth_in), base, meta, lakes=bool(lakes))
    rec.update(folder=folder, name=nm, files=dict(heightmap=rr["heightmap"], stl=rr["stl"], relief=base + "_relief.json", picture=rr["picture"],
                                                  dem=rr["dem"], water=rr.get("water_mask")),
               picture=rr["picture"], thumb=rr["picture"], size_in=[rr["w_in"], rr["h_in"]], depth_in=rr["depth_in"], downloaded=True,
               box_carved=rr["box_carved"], elevation_m=rr["elevation_m"], vertical_exaggeration=rr["vertical_exaggeration"],
               water_share=rr["water_share"], downloaded_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    return store.save(rec, root)


def recheck(root=None):
    """Smithsonian models whose CC0 could not be confirmed yet (the public key's hourly limit): try their records again"""
    todo = [r for r in store.items(root) if r["source"] == "smithsonian" and not r.get("licence_checked")]
    if not todo:
        return dict(checked=0, now_ok=0)
    S.PROVIDERS["smithsonian"].check_many(todo)
    ok = 0
    for r in todo:
        store.save(r, root)
        ok += bool(r["ok_to_sell"])
        _sync_sidecar(r)
    return dict(checked=len(todo), now_ok=ok, still_unverified=sum(1 for r in todo if not r.get("licence_checked")))


def _sync_sidecar(rec):
    """the relief sidecar the relief library reads carries the same licence fields as the record"""
    import json
    p = (rec.get("files") or {}).get("relief")
    if p and os.path.exists(p):
        from .. import safefile as SF
        with SF.held(p):                                           # T3d
            j = SF.load_json(p)
            j.update(licence=rec["licence"], ok_to_sell=rec["ok_to_sell"], credit=rec["attribution"])
            SF.save_json(p, j)


def default_root():
    return ROOT
