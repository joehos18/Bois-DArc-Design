"""Bois D'Arc Design's side of the expansive library: SEARCH the index on Google Drive (one SQLite file per source, copied to this machine's
cache when Drive brings a newer one - searched locally, so it is instant and never holds Drive's file open), and FETCH a full item
only when it is used:
  1. the master library itself, when this machine is Area51 (I:\\Cozy Library),
  2. else a copy over SSH from Area51 (the key Rowan already uses for the nightly backup),
  3. else the item's own source again (its record keeps the URL) - so a missing master never stops a job.
The fetched item is put into the Free Library working set (Drive) like any downloaded item, with its record."""
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import time

from . import CACHE, licences as L

AREA51 = "jhos1@198.51.100.10"
MASTER_REMOTE = "I:/Cozy Library"
_checked = {}


def index_dir():
    from . import bulk
    return bulk.INDEX


def local_copies():
    """the Drive index files copied to this machine when newer (checked at most once a minute)"""
    out = []
    os.makedirs(os.path.join(CACHE, "index"), exist_ok=True)
    for p in sorted(glob.glob(os.path.join(index_dir(), "*.sqlite"))):
        dst = os.path.join(CACHE, "index", os.path.basename(p))
        now = time.time()
        if now - _checked.get(p, 0) > 60:
            _checked[p] = now
            try:
                st = os.stat(p)
                if not os.path.exists(dst) or os.path.getmtime(dst) < st.st_mtime or os.path.getsize(dst) != st.st_size:
                    from .. import safefile as SF
                    SF.copy_file(p, dst)                           # (T3d: the one safe save)
                    os.utime(dst, (st.st_mtime, st.st_mtime))
            except OSError:
                pass                                              # Drive busy: the last copy answers
        if os.path.exists(dst):
            out.append(dst)
    return out


def _rec(row, meta=None):
    r = dict(row)
    r["master_host"], r["master_root"] = (meta or {}).get("host"), (meta or {}).get("master")
    r.pop("thumb", None)
    extra = json.loads(r.pop("extra") or "{}")
    r = dict(extra, **r)
    r["tags"] = json.loads(r.get("tags") or "[]")
    r["files"] = json.loads(r.get("files") or "{}")
    r["ok_to_sell"], r["needs_credit"] = bool(r["ok_to_sell"]), bool(r["needs_credit"])
    if r.get("w_in") and r.get("h_in"):
        r["size_in"] = [r["w_in"], r["h_in"]]
    r.update(in_master=True, downloaded=False, listed=True, remote_id=r["id"].split(":", 1)[1])
    return r


def _thumb(rid, blob):
    if not blob:
        return None
    p = os.path.join(CACHE, "thumbs", "ix_" + rid.replace(":", "_").replace("/", "_")[:120] + ".png")
    if not os.path.exists(p):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(blob)
    return p


def _fts(query):
    words = [w for w in "".join(ch if ch.isalnum() else " " for ch in query.lower()).split() if w]
    return " AND ".join(f'"{w}"*' for w in words)


def search(query="", kind="", source="", ok_only=True, limit=60, offset=0, vcarve_ready=False):
    """the index's matches (OK to sell first when asked), each with its thumbnail as a local PNG"""
    out, counts = [], {}
    q = _fts(query)
    for p in local_copies():
        src = os.path.splitext(os.path.basename(p))[0]
        if source and src != source:
            continue
        try:
            c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            c.row_factory = sqlite3.Row
            meta = dict(c.execute("select k, v from meta").fetchall())
            where, args = ["1=1"], []
            if kind:
                where.append("i.kind=?")
                args.append(kind)
            if ok_only:
                where.append("i.ok_to_sell=1")
            if vcarve_ready:
                where.append("i.cnc='ready'")
            if q:
                sql = (f"select i.* from words w join items i on i.rowid=w.rowid where words match ? and {' and '.join(where)} "
                       f"order by bm25(words) limit ? offset ?")
                a = [q, *args, int(limit), int(offset)]
                csql = f"select count(*) from words w join items i on i.rowid=w.rowid where words match ? and {' and '.join(where)}"
                ca = [q, *args]
            else:
                sql = f"select i.* from items i where {' and '.join(where)} order by i.title limit ? offset ?"
                a = [*args, int(limit), int(offset)]
                csql, ca = f"select count(*) from items i where {' and '.join(where)}", args
            for row in c.execute(sql, a):
                r = _rec(row, meta)
                r["thumb"] = _thumb(r["id"], row["thumb"])
                out.append(r)
            counts[src] = c.execute(csql, ca).fetchone()[0]
            c.close()
        except sqlite3.Error as e:
            counts[src] = f"index unreadable: {e}"
    out.sort(key=lambda r: (not r["ok_to_sell"],))
    return dict(items=out[: int(limit)], counts=counts)


def get(rid):
    src = rid.split(":", 1)[0]
    p = os.path.join(CACHE, "index", f"{src}.sqlite")
    if not os.path.exists(p):
        local_copies()
    if not os.path.exists(p):
        return None
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    row = c.execute("select * from items where id=?", (rid,)).fetchone()
    meta = dict(c.execute("select k, v from meta").fetchall())
    c.close()
    return _rec(row, meta) if row else None


def _from_area51(rel, dst_dir, host=AREA51, root=MASTER_REMOTE):
    """the item's master folder copied from the machine that holds it (Area51, or Golf while it converts; scp, batch mode)"""
    ssh_dir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "OpenSSH")
    key = os.path.expanduser(r"~\.ssh\id_ed25519")
    os.makedirs(dst_dir, exist_ok=True)
    r = subprocess.run([os.path.join(ssh_dir, "scp.exe"), "-F", "NUL", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-i", key, "-r",
                        f"{host}:/{root.replace(os.sep, '/')}/{rel.replace(os.sep, '/')}/*", dst_dir],
                       capture_output=True, text=True, timeout=600, creationflags=0x08000000)
    return r.returncode == 0 and bool(os.listdir(dst_dir))


def materialize(rec, root=None):
    """an index item -> a Free Library item on this machine (files + record) - from the master, Area51, or its source"""
    from . import bulk, store
    folder, name = store.folder_for(rec, root)
    tmp = os.path.join(CACHE, "master", rec["id"].replace(":", "_")[:100])
    shutil.rmtree(tmp, ignore_errors=True)
    host = (rec.get("master_host") or "AREA_51").upper()
    mroot = rec.get("master_root") or bulk.MASTER
    local_master = os.path.join(mroot if host == bulk.HOST else bulk.MASTER, rec["rel"]) if rec.get("rel") else None
    how = None
    if local_master and os.path.isdir(local_master):
        shutil.copytree(local_master, tmp)
        how = "master (this machine)"
    elif rec.get("rel") and _from_area51(rec["rel"], tmp, bulk.HOSTS.get(host, AREA51), mroot if host in bulk.HOSTS else MASTER_REMOTE):
        how = f"master ({host})"
    else:
        sub = os.path.join(CACHE, "remaster")
        row = {k: rec.get(k) for k in bulk.COLS}
        row.update(tags=json.dumps(rec.get("tags") or []), extra=json.dumps({k: v for k, v in rec.items() if k not in bulk.COLS}, default=str))
        up, _thumb_ = bulk.fetch_one(row, sub)
        shutil.copytree(os.path.join(sub, up["rel"]), tmp)
        rec.update(licence=up["licence"], ok_to_sell=bool(up["ok_to_sell"]))
        how = "its source (master not reachable)"
    os.makedirs(folder, exist_ok=True)
    files = {}
    for k, rel in (rec.get("files") or {}).items():
        fn = os.path.basename(rel)
        src = os.path.join(tmp, fn)
        if not os.path.exists(src):
            continue
        ext = fn.split("item", 1)[-1]                              # item.svg -> .svg, item_hm16.png -> _hm16.png
        dst = os.path.join(folder, name + ext)
        shutil.copy2(src, dst)
        files[k] = dst
    rj = files.get("relief")
    if rj:                                                         # the sidecar names its own files
        from .. import safefile as SF
        with SF.held(rj):                                          # T3d: a shared sidecar, read - change - write alone
            j = SF.load_json(rj)
            j.update(heightmap=files.get("heightmap"), picture=files.get("picture"), licence=rec.get("licence"),
                     ok_to_sell=bool(rec.get("ok_to_sell")), credit=rec.get("attribution"))
            SF.save_json(rj, j)
    if rec["kind"] == "vector" and files.get("svg") and not files.get("picture"):
        from . import convert as CV
        try:
            files["picture"] = CV.vector_item(files["svg"], os.path.join(folder, name + "_picture.png"))["picture"]
        except Exception:
            pass
    shutil.rmtree(tmp, ignore_errors=True)
    out = dict({k: v for k, v in rec.items() if k not in ("in_master",)}, folder=folder, name=name, files=files, picture=files.get("picture"),
               thumb=files.get("picture"), downloaded=True, fetched_from=how, downloaded_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    L.stamp(out)
    if out.get("needs_credit"):
        with open(os.path.join(folder, "CREDIT.txt"), "w", encoding="utf-8") as f:
            f.write(out["attribution"] + "\n")
    return store.save(out, root)
