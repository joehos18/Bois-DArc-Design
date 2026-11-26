"""The STARTER SET for a woodshop (Joe 10-20): about 200 vectors, 50 reliefs, 30 textures and 3 terrains, chosen by theme -
ornaments, animals, florals, borders, Texas / western, nautical - OK-to-sell art only. Vectors must read as closed shapes
(V-carve / inlay ready, not a thousand-path photo trace); a theme stops at its share. Re-running adds only what is missing."""
import json
import os
import time

from . import core, store

VECTOR_THEMES = {
    "ornaments": ["ornament", "flourish", "scroll ornament", "acanthus", "filigree", "fleur de lis", "celtic knot", "damask", "swirl"],
    "animals": ["horse", "deer", "eagle", "bear", "rooster", "owl", "bison", "cow", "elk", "wolf", "duck", "dog silhouette", "cat silhouette"],
    "florals": ["rose", "flower", "leaf", "vine", "sunflower", "tulip", "lily", "oak leaf", "wreath", "daisy"],
    "borders": ["border", "frame", "corner ornament", "divider", "ornamental border", "rope border", "frame ornament"],
    "Texas / western": ["texas", "lone star", "cowboy", "cowboy boot", "horseshoe", "cactus", "saddle", "windmill", "cowboy hat",
                        "longhorn", "lasso", "sheriff star", "barbed wire", "spur"],
    "nautical": ["anchor", "ship", "ship wheel", "compass rose", "lighthouse", "sailboat", "rope knot", "whale", "seashell", "fish"],
}
VECTOR_SOURCES = ("openclipart", "wikimedia")

RELIEF_PLAN = [   # (source, query, how many) - Poly Haven models are decorative pieces; Smithsonian has medals, masks, carvings
    ("polyhaven", "lion head", 1), ("polyhaven", "horse", 2), ("polyhaven", "bull", 1), ("polyhaven", "elephant", 1),
    ("polyhaven", "carved", 3), ("polyhaven", "statue", 6), ("polyhaven", "bust", 1), ("polyhaven", "ornate", 2), ("polyhaven", "skull", 2),
    ("polyhaven", "shell", 1), ("polyhaven", "vase", 2),
    ("smithsonian", "medal", 6), ("smithsonian", "relief", 5), ("smithsonian", "mask", 4), ("smithsonian", "carving", 4),
    ("smithsonian", "shell", 3), ("smithsonian", "flower", 2), ("smithsonian", "bird", 2), ("smithsonian", "fish", 4),
    ("smithsonian", "eagle", 1), ("smithsonian", "plaque", 2), ("smithsonian", "horse", 1), ("smithsonian", "bison", 1),
]
REJECT = {"Dartboard", "Camera 01", "Tea Set 01", "Potted Plant 01", "Potted Plant 02", "Command Module, Apollo 11",
          "Palaeocrex fax Wetmore: Tarsometatarsus", "Prototype of a digital heart rhythm monitor developed by Dr. L. Julian Haywood"}                                         # not woodshop art (found by looking)
TOP_VIEW = {"Carved Wooden Plate", "Wooden Bowl 01", "Wooden Bowl 02", "Sungka Board 02"}       # flat pieces: their carving faces up
MORE_RELIEFS = [("polyhaven", "chess", 1), ("polyhaven", "wooden", 2), ("smithsonian", "panel", 2), ("smithsonian", "medallion", 2),
                ("smithsonian", "carved", 2)]
TEXTURE_PLAN = [("ambientcg", q, n) for q, n in (("wicker", 3), ("bark", 3), ("rock", 3), ("bricks", 2), ("planks", 3), ("tiles", 2),
                                                 ("paving stones", 2), ("fabric", 2), ("leather", 1), ("roofing", 1), ("wood siding", 1),
                                                 ("ground", 1))] + \
               [("polyhaven", q, n) for q, n in (("bark", 1), ("rock", 2), ("brick", 1), ("wood", 1))]
TERRAINS = [   # Texas first (Joe's state): water, a canyon, mountains - on a 12 x 9 board, 1/2 deep
    dict(name="Lake Travis, Texas", lat0=30.47, lon0=-98.02, lat1=30.36, lon1=-97.86),
    dict(name="Palo Duro Canyon, Texas", lat0=34.99, lon0=-101.73, lat1=34.90, lon1=-101.60),
    dict(name="Guadalupe Peak, Texas", lat0=31.93, lon0=-104.92, lat1=31.86, lon1=-104.82),
]


def _log(log, msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    try:
        print(line, flush=True)
    except (UnicodeEncodeError, OSError, ValueError):          # a console that cannot show the title: the log file has it
        pass
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def vectors(target=200, root=None, log=None, per_query=6):
    have = [r for r in store.items(root) if r["kind"] == "vector"]
    titles = {r["title"].lower() for r in have}
    share = max(1, target // len(VECTOR_THEMES))
    done = dict(added=0, skipped=[])
    for theme, queries in VECTOR_THEMES.items():
        n = sum(1 for r in have if r.get("theme") == theme)
        for q in queries:
            for src in VECTOR_SOURCES:
                if n >= share:
                    break
                try:
                    hits = core.search(q, "vector", src, True, True, 0, per_query * 2, thumbs=False, root=root)["online"]
                except Exception as e:
                    _log(log, f"  search {src} {q!r}: {e}")
                    continue
                took = 0
                for h in hits:
                    if n >= share or took >= per_query:
                        break
                    if h["downloaded"] or h["title"].lower() in titles:
                        continue
                    try:
                        r = core.download(h["id"], h, theme=theme, root=root)
                    except Exception as e:
                        done["skipped"].append(f"{h['id']}: {type(e).__name__}: {e}"[:200])
                        continue
                    if not str(r.get("cnc", "")).startswith("ready") or not r.get("ok_to_sell"):
                        _drop(r, root)                              # not V-carve ready (open lines, a busy trace) or not OK to sell
                        done["skipped"].append(f"{h['id']}: {r.get('cnc')} / ok {r.get('ok_to_sell')}")
                        continue
                    titles.add(r["title"].lower())
                    n += 1
                    took += 1
                    done["added"] += 1
                    _log(log, f"  vector [{theme}] {r['title']} ({src}, {r['licence']}) {r['paths']} paths")
    return done


def _drop(rec, root):
    import shutil
    shutil.rmtree(rec["folder"], ignore_errors=True)
    store.forget(rec["id"], root)


def plan_items(plan, kind, target, root=None, log=None, width=None):
    have = {r["id"] for r in store.items(root)}
    n = sum(1 for r in store.items(root) if r["kind"] == kind)
    done = dict(added=0, skipped=[])
    for src, q, k in plan:
        if n >= target:
            break
        try:
            hits = core.search(q, kind, src, False, True, 0, 30, thumbs=False, root=root)["online"]
        except Exception as e:
            _log(log, f"  search {src} {q!r}: {e}")
            continue
        took = 0
        for h in hits:
            if took >= k or n >= target:
                break
            if h["id"] in have or not h.get("listed", True) or h["title"] in REJECT:
                continue
            try:
                r = core.download(h["id"], h, width_in=width, theme=q, root=root, check=False,
                                  view="top" if h["title"] in TOP_VIEW else "front")
            except Exception as e:
                done["skipped"].append(f"{h['id']}: {type(e).__name__}: {e}"[:200])
                _log(log, f"  skip {h['id']}: {type(e).__name__}: {e}"[:200])
                continue
            have.add(r["id"])
            took += 1
            n += 1
            done["added"] += 1
            _log(log, f"  {kind} [{q}] {r['title']} ({src}, {r['licence']}) {r.get('size_in')}")
    return done


def restamp(root=None, log=None):
    """every record judged again by today's rules (a rule fixed later reaches what is already in the library); what may no longer
    be listed (doubtful provenance, NC / ND) goes"""
    from . import licences as L
    out = dict(changed=0, dropped=[])
    for r in store.items(root):
        before = (r.get("ok_to_sell"), r.get("listed"), r.get("ok_why"))
        L.stamp(r)
        if not r.get("listed", True):
            _drop(r, root)
            out["dropped"].append(f"{r['title']}: {r['ok_why']}")
        elif (r.get("ok_to_sell"), r.get("listed"), r.get("ok_why")) != before:
            store.save(r, root)
            core._sync_sidecar(r)
            out["changed"] += 1
    _log(log, f"  restamped: {out['changed']} changed, dropped {out['dropped']}")
    return out


def curate(root=None, log=None, n_reliefs=50):
    """after looking at the pictures: drop what is not woodshop art, turn flat carved pieces face up, top the reliefs back up"""
    out = dict(dropped=[], turned=[], restamp=restamp(root, log))
    for r in store.items(root):
        if r["kind"] == "relief" and r["title"] in REJECT:
            _drop(r, root)
            out["dropped"].append(r["title"])
    for r in store.items(root):
        if r["kind"] == "relief" and r["title"] in TOP_VIEW and r.get("view") != "top":
            core.download(r["id"], r, theme=r.get("theme"), root=root, force=True, check=False, view="top")
            out["turned"].append(r["title"])
    out["added"] = plan_items(MORE_RELIEFS, "relief", n_reliefs, root, log)
    out["recheck"] = core.recheck(root)
    _log(log, f"  curated: dropped {out['dropped']}, face up {out['turned']}, CC0 check {out['recheck']}")
    return out


def terrains(root=None, log=None):
    have = {r["title"] for r in store.items(root) if r["kind"] == "terrain"}
    out = []
    for t in TERRAINS:
        if t["name"] in have:
            continue
        try:
            r = core.terrain(t["lat0"], t["lon0"], t["lat1"], t["lon1"], 12.0, 9.0, 0.5, name=t["name"], root=root)
            out.append(r["id"])
            _log(log, f"  terrain {t['name']} {r['elevation_m']} m, exaggeration x{r['vertical_exaggeration']}")
        except Exception as e:
            _log(log, f"  terrain {t['name']}: {type(e).__name__}: {e}")
    return out


def run(root=None, log=None, n_vectors=200, n_reliefs=50, n_textures=30, parts=("terrain", "texture", "relief", "vector")):
    t0 = time.time()
    rep = {}
    if "terrain" in parts:
        _log(log, "TERRAIN")
        rep["terrain"] = terrains(root, log)
    if "texture" in parts:
        _log(log, "TEXTURES")
        rep["texture"] = plan_items(TEXTURE_PLAN, "texture", n_textures, root, log)
    if "relief" in parts:
        _log(log, "RELIEFS")
        rep["relief"] = plan_items(RELIEF_PLAN, "relief", n_reliefs, root, log)
    if "relief" in parts or "curate" in parts:
        _log(log, "CURATE (rejects out, flat pieces face up, Smithsonian CC0 confirmed)")
        rep["curate"] = curate(root, log, n_reliefs)
    if "vector" in parts:
        _log(log, "VECTORS")
        rep["vector"] = vectors(n_vectors, root, log)
    rep["minutes"] = round((time.time() - t0) / 60, 1)
    counts = {}
    for r in store.items(root):
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    rep["counts"] = counts
    _log(log, f"DONE {json.dumps(counts)} in {rep['minutes']} min")
    return rep


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None)
    ap.add_argument("--log", default=None)
    ap.add_argument("--parts", default="terrain,texture,relief,vector")
    a = ap.parse_args()
    rep = run(a.root, a.log, parts=tuple(a.parts.split(",")))
    print(json.dumps({k: v for k, v in rep.items() if k != "vector"}, indent=1, default=str)[:4000])
    os._exit(0)
