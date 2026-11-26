"""The free library on disk: one folder per item under ROOT\\<Vectors|Reliefs|Textures|Terrain>\\<Source>\\<name>\\ holding its open
files and <name>_item.json (the record: source, URL, licence, author, attribution, OK to sell, files, size). The record is the
truth; library.json at ROOT is only an index, rebuilt from the records whenever it is missing or older than one of them.
Online search results are remembered (CACHE\\records.json) so a Download by id needs no second search."""
import json
import os
import re
import threading
import time

from . import CACHE, FOLDER, ROOT, licences as L

_lock = threading.Lock()
_seen = {}


def slug(s, n=60):
    s = re.sub(r"[^A-Za-z0-9 ._()&-]+", " ", str(s or "")).strip()
    return re.sub(r"\s+", " ", s)[:n].strip(" .") or "item"


def folder_for(rec, root=None):
    src = L.SOURCES.get(rec["source"], {}).get("name", rec["source"])
    rid = slug(rec["remote_id"], 12)
    if rec["kind"] == "terrain":                                   # boxes that share a corner never share a folder (or its DEM)
        import hashlib
        rid = hashlib.sha1(rec["id"].encode()).hexdigest()[:10]
    name = f"{slug(rec['title'], 48)} ({rid})"
    return os.path.join(root or ROOT, FOLDER[rec["kind"]], slug(src), name), slug(rec["title"], 48)


def save(rec, root=None):
    rec = dict(rec, saved=time.strftime("%Y-%m-%d %H:%M:%S"))
    with open(os.path.join(rec["folder"], rec["name"] + "_item.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    idx = _index(root)                                             # the index follows in memory (a rescan of Drive is slow)
    with _lock:
        idx[rec["id"]] = rec
        _write_index(root or ROOT, idx)
    return rec


def forget(rid, root=None):
    idx = _index(root)
    with _lock:
        idx.pop(rid, None)
        _write_index(root or ROOT, idx)


def _write_index(root, idx):
    p = os.path.join(root, "library.json")
    from .. import safefile as SF
    SF.save_json(p, dict(built=time.strftime("%Y-%m-%d %H:%M:%S"), count=len(idx), items=list(idx.values())), indent=0)
    _SEEN_AT[root] = os.path.getmtime(p)


def _records(root):
    out = []
    for kind, fold in FOLDER.items():
        top = os.path.join(root, fold)
        if not os.path.isdir(top):
            continue
        for d, _s, fs in os.walk(top):
            for f in fs:
                if f.endswith("_item.json"):
                    try:
                        with open(os.path.join(d, f), encoding="utf-8") as fh:
                            out.append(json.load(fh))
                    except Exception:
                        pass
    return out


_IDX = {}
_SEEN_AT = {}


def _index(root=None, force=False):
    root = root or ROOT
    p = os.path.join(root, "library.json")
    with _lock:
        t = os.path.getmtime(p) if os.path.exists(p) else 0
        if not force and root in _IDX and _SEEN_AT.get(root, 0) >= t:   # another process (the seed) may have added items
            return _IDX[root]
        if not force and t:
            try:
                with open(p, encoding="utf-8") as f:
                    _IDX[root] = {r["id"]: r for r in json.load(f)["items"]}
                _SEEN_AT[root] = t
                return _IDX[root]
            except Exception:
                pass
        recs = _records(root)
        _IDX[root] = {r["id"]: r for r in recs}
        if recs or os.path.isdir(root):
            from .. import safefile as SF
            SF.save_json(p, dict(built=time.strftime("%Y-%m-%d %H:%M:%S"), count=len(recs), items=recs), indent=0)
            _SEEN_AT[root] = os.path.getmtime(p)
        return _IDX[root]


def items(root=None):
    return list(_index(root).values())


def get(rid, root=None):
    r = _index(root).get(rid)
    if r is None:
        r = _index(root, force=True).get(rid)
    return r


def match(rec, words):
    hay = " ".join([rec.get("title", ""), rec.get("source", ""), rec.get("kind", ""), rec.get("description", "") or ""] +
                   [str(t) for t in rec.get("tags", [])] + [rec.get("theme", "") or ""]).lower()
    return all(re.search(r"\b" + re.escape(w), hay) for w in words)


def search(query="", kind="", source="", ok_only=True, limit=200, root=None):
    words = [w for w in str(query).lower().split() if w]
    out = [r for r in items(root) if (not kind or r["kind"] == kind) and (not source or r["source"] == source)
           and (not ok_only or r.get("ok_to_sell")) and match(r, words)]
    return sorted(out, key=lambda r: (r["kind"], r["title"].lower()))[: int(limit)]


# ------------------------------------------------------------------ online results remembered (so Download needs only the id)
def remember(recs):
    p = os.path.join(CACHE, "records.json")
    with _lock:
        if not _seen and os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    _seen.update(json.load(f))
            except Exception:
                pass
        for r in recs:
            _seen[r["id"]] = r
        from .. import safefile as SF
        SF.save_json(p, _seen, indent=None)


def seen(rid):
    if rid not in _seen:
        remember([])
    return _seen.get(rid)
