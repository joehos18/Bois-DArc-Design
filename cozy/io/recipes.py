"""Our existing designs -> parts (M3 recipe import). Reads designs\\*\\layout.json (the box-part layouts the Fusion builds were made from)
or a part list (.json list / .csv with name, qty, T, W, L, species, grain) and returns one row per distinct part:
    {name, names, qty, T, W, L, species, grain, source}
Sizes: T = the smallest box side, L = the longest, W = the middle; grain runs along L (our shop default - a part that is not
grain-along-length says so in its list row). Turned parts (cyl) and carvings are listed under `skipped`, never guessed."""
import csv
import json
import os


def _row(name, dims, species, grain="L", source=""):
    T, W, L = sorted(float(d) for d in dims)
    return dict(name=name, T=round(T, 4), W=round(W, 4), L=round(L, 4), species=species or "pine", grain=grain, source=source)


def read_parts(path):
    ext = os.path.splitext(path)[1].lower()
    rows, skipped = [], []
    if ext == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                k = {key.lower().strip(): v for key, v in r.items()}
                for _ in range(int(float(k.get("qty") or 1))):
                    rows.append(_row(k.get("name") or k.get("part"), (k["t"], k["w"], k["l"]), k.get("species") or k.get("material"),
                                     (k.get("grain") or "L").strip() or "L", path))
    else:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, list):
            for r in d:
                for _ in range(int(r.get("qty", 1))):
                    rows.append(_row(r["name"], (r["T"], r["W"], r["L"]), r.get("species"), r.get("grain", "L"), path))
        else:
            for p in d.get("parts", []):
                if p.get("kind") == "box":
                    b = p["box"]
                    rows.append(_row(p["name"], b[3:6], p.get("mat"), "L", path))
                else:
                    skipped.append(dict(name=p.get("name"), why=f"part kind {p.get('kind')!r} is not a flat box"))
            for c in d.get("cyl", []):
                skipped.append(dict(name=c.get("name"), why="turned part (rotary) - not nested"))
            for k in (d.get("carvings") or {}):
                skipped.append(dict(name=k, why="carving (relief) - cut with its host part"))
    groups = {}
    for r in rows:
        key = (r["T"], r["W"], r["L"], r["species"], r["grain"])
        g = groups.setdefault(key, dict(r, names=[], qty=0))
        g["names"].append(r["name"])
        g["qty"] += 1
    out = sorted(groups.values(), key=lambda g: (g["species"], g["T"], -g["W"] * g["L"]))
    for g in out:
        if g["qty"] > 1:
            g["name"] = os.path.commonprefix(g["names"]).rstrip("_ ") or g["names"][0]
    return dict(source=path, parts=out, count=sum(g["qty"] for g in out), skipped=skipped)
