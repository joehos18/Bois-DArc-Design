"""The EXPANSIVE free library (Joe 10-20: "let's build a local library that is very expansive"): every allowed source downloaded in
BULK into a MASTER library on Area51's Big Daddy drive, with a searchable INDEX (+ thumbnails) on Google Drive so Bois D'Arc Design on any
machine searches it at once and fetches a full file only when it is used.

  MASTER  I:\\Cozy Library\\<source>\\...        originals + our open conversions (SVG; reliefs as 16-bit PNG + JSON; STL on demand)
          I:\\Cozy Library\\_db\\<source>.sqlite  the work list: every item's record + state (listed / done / failed / skipped)
  INDEX   /path/to/shop-drive\\1 Joes Folder\\Cozy Clipart\\Free Library\\index\\<source>.sqlite   the DONE items (record + 96 px thumbnail),
          copied there every couple of hours and at the end (one file per source: Drive syncs a few files, not 200 000)

Each source within ITS terms (licences.SOURCES; read 10-20):
  openclipart  the site's own sitemaps (38 files: every clip's SVG link, title, caption, licence URL) then one SVG each (robots.txt
               allows); clips the site tags pd_issue are left out
  smithsonian  the key-free 3D file search, every model (q=*), a plain GLB each -> relief; CC0 confirmed per model (open-data bucket)
  polyhaven    the public API: every texture (2K displacement) and model (glTF -> relief)
  ambientcg    the public API: every material with a displacement map (2K) - only the height map is kept from each zip
  wikimedia    the API: public-domain / CC0 files in ornament, engraving, heraldry and botanical-illustration categories (SVG ->
               vectors; engravings and plates -> pictures, for the picture-trace)
  NOT bulk:    FreeSVG (robots.txt /download/ + login API), Public Domain Vectors (bot check), Thingiverse (API terms forbid storing),
               Printables (unverified), Sketchfab (download needs Joe's sign-in) - see licences.SOURCES
Resumable (the work list survives a stop), deduped (one row per source id), throttled per site (net.GAP), logged. Stop it any time:
create I:\\Cozy Library\\_db\\STOP.

  py scripts\\freelib_bulk.py list   [--source X]       enumerate (fills the work list)
  py scripts\\freelib_bulk.py run    [--source X] [--limit N] [--hours H]
  py scripts\\freelib_bulk.py status                     counts + sizes per source
  py scripts\\freelib_bulk.py export                     the index to Google Drive now"""
import io
import json
import os
import re
import shutil
import sqlite3
import time

from . import JOES, licences as L, net, sources as S

HOST = os.environ.get("COMPUTERNAME", "").upper()
# who downloads + converts each source (Joe 10-20: Golf "is doing nothing ... let it rip"): the CPU-heavy mesh / texture sources on
# GOLF_SIM in parallel workers, the download-heavy ones on Area51 (Big Daddy). Each machine keeps its own master + work list for
# its sources and writes only their index files; scripts/freelib_relay.py later copies Golf's master into Area51's.
OWNERS = {"smithsonian": "GOLF_SIM", "polyhaven": "GOLF_SIM"}
HOSTS = {"AREA_51": "jhos1@198.51.100.10", "GOLF_SIM": "jhos1@198.51.100.10"}
MASTER = os.environ.get("COZY_FREELIB_MASTER", r"C:\Cozy Library" if HOST == "GOLF_SIM" else r"I:\Cozy Library")
PAUSE = os.environ.get("COZY_FREELIB_PAUSE", "C:/AI/dispatch/JOE_SIM_SESSION" if HOST == "GOLF_SIM" else "")   # Joe is playing
INDEX = os.environ.get("COZY_FREELIB_INDEX", os.path.join(JOES, "index"))
SOURCES = ("ambientcg", "polyhaven", "smithsonian", "wikimedia", "openclipart")      # small and quick first, the 185 000 clips last
EXPORT_EVERY = 2 * 3600
THUMB = 96
WIKI_CATEGORIES = [   # (category, depth, cap): Joe 10-20 "ornament / engraving / heraldry / botanical"
    ("Ornaments", 2, 20000), ("Ornament drawings", 2, 10000), ("SVG ornaments", 2, 10000), ("Celtic knots", 2, 5000),
    ("Engravings", 1, 25000), ("Woodcuts", 1, 10000), ("Coats of arms", 1, 15000), ("Heraldic charges", 2, 15000),
    ("Botanical illustrations", 2, 25000), ("SVG flowers", 2, 5000),
]

COLS = ("id", "source", "kind", "title", "caption", "tags", "licence", "licence_class", "ok_to_sell", "needs_credit", "ok_why",
        "attribution", "author", "url", "file_url", "rel", "files", "w_in", "h_in", "depth_in", "paths", "cnc", "bytes", "status", "error",
        "added", "extra")
SCHEMA = """create table if not exists items (id text primary key, source text, kind text, title text, caption text, tags text,
  licence text, licence_class text, ok_to_sell integer, needs_credit integer, ok_why text, attribution text, author text, url text,
  file_url text, rel text, files text, w_in real, h_in real, depth_in real, paths integer, cnc text, bytes integer, status text,
  error text, added text, extra text, thumb blob);
create index if not exists items_status on items(status);
create table if not exists meta (k text primary key, v text);"""


def owner(source):
    return OWNERS.get(source, "AREA_51")


def mine(source):
    return owner(source) == HOST or bool(os.environ.get("COZY_FREELIB_ANYHOST"))


def db_path(source, master=None):
    return os.path.join(master or MASTER, "_db", f"{source}.sqlite")


def connect(source, master=None):
    p = db_path(source, master)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    c = sqlite3.connect(p, timeout=120)
    c.execute("pragma journal_mode=wal")                           # parallel workers write the same work list
    c.executescript(SCHEMA)
    return c


def log(source, msg, master=None):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{source}] {msg}"
    try:
        print(line, flush=True)
    except (UnicodeEncodeError, OSError, ValueError):          # a console that cannot show the title: the log file has it
        pass
    try:
        with open(os.path.join(master or MASTER, "_db", "bulk.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _row(rec, status="listed"):
    rec = L.stamp(dict(rec))
    d = {k: rec.get(k) for k in COLS}
    d.update(tags=json.dumps(rec.get("tags") or []), ok_to_sell=int(bool(rec.get("ok_to_sell"))), needs_credit=int(bool(rec.get("needs_credit"))),
             status=status, added=time.strftime("%Y-%m-%d %H:%M:%S"),
             extra=json.dumps({k: v for k, v in rec.items() if k not in COLS and k not in ("listed", "downloaded", "checked", "thumb")},
                              default=str))
    return d


def add(c, recs):
    """new work items (a source id already listed is left as it is: resumable, deduped)"""
    n = 0
    for rec in recs:
        if not rec.get("listed", True):
            continue
        d = _row(rec)
        cur = c.execute(f"insert or ignore into items ({','.join(COLS)}) values ({','.join('?' * len(COLS))})", [d[k] for k in COLS])
        n += cur.rowcount
    c.commit()
    return n


def stopped(master=None):
    return os.path.exists(os.path.join(master or MASTER, "_db", "STOP"))


# ================================================================================ enumerators (fill the work list)
def list_openclipart(c, master=None):
    """the site's own sitemaps: every clip's SVG, title, caption and licence URL; pd_issue clips left out"""
    doubt = set()
    for p in range(1, 200):
        b = net.get(f"https://openclipart.org/tag/pd_issue?p={p}" if p > 1 else "https://openclipart.org/tag/pd_issue", 7 * 86400).decode("utf-8", "replace")
        ids = set(re.findall(r'/detail/(\d+)/', b)) - doubt
        if not ids:
            break
        doubt |= ids
    log("openclipart", f"{len(doubt)} clips tagged pd_issue left out", master)
    idx = net.get("https://openclipart.org/sitemap.xml", 86400).decode("utf-8", "replace")
    total = 0
    for sm in re.findall(r"<loc>([^<]+sitemap-\d+\.xml)</loc>", idx):
        b = net.get(sm, 86400).decode("utf-8", "replace")
        recs = []
        for u in re.findall(r"<url>(.*?)</url>", b, re.S):
            m = re.search(r"<loc>https://openclipart\.org/detail/(\d+)/([^<]+)</loc>", u)
            svg = re.search(r"<image:loc>([^<]+\.svg)</image:loc>", u)
            if not m or not svg or m.group(1) in doubt:
                continue
            g = lambda tag: (re.search(rf"<image:{tag}>(.*?)</image:{tag}>", u, re.S) or [None, ""])[1]   # noqa: E731
            title = S._clean(g("title")) or m.group(2).replace("-", " ").title()
            recs.append(S._rec("openclipart", m.group(1), "vector", title, url=f"https://openclipart.org/detail/{m.group(1)}/{m.group(2)}",
                               file_url=svg.group(1), licence=g("license") or None, caption=S._clean(g("caption"))[:400],
                               author="Openclipart artist", tags=[w for w in re.split(r"[^a-z]+", title.lower()) if len(w) > 2]))
        total += add(c, recs)
        log("openclipart", f"{sm}: {len(recs)} clips ({total} new so far)", master)
        if stopped(master):
            break
    return total


def list_smithsonian(c, master=None):
    p, total, models = S.PROVIDERS["smithsonian"], 0, {}
    start = 0
    while True:
        j = net.get_json(net.q(p.API, q="*", rows=1000, start=start), 86400)
        rows = j.get("rows", [])
        for r in rows:
            cc = r.get("content") or {}
            m = models.setdefault(cc.get("model_url"), dict(title=r.get("title"), files=[], thumb=None))
            if cc.get("usage") == "Image2D" and cc.get("quality") in ("Thumb", "Low"):
                m["thumb"] = m["thumb"] or cc["uri"]
            if cc.get("usage") == "Download3D":
                m["files"].append(cc)
        start += len(rows)
        if not rows or start >= int(j.get("rowCount") or 0):
            break
    recs = []
    for mu, m in models.items():
        f = p.pick(m["files"])
        if mu and f:
            uid = mu.split(":", 1)[-1]
            recs.append(S._rec("smithsonian", uid, "relief", S._clean(m["title"]) or uid, url=f"https://3d-api.si.edu/voyager/{mu}",
                               thumb_url=m["thumb"], file_url=f["uri"], licence="unverified", licence_checked=False,
                               author="Smithsonian Institution"))
    total = add(c, recs)
    log("smithsonian", f"{len(models)} models, {len(recs)} with a plain download ({total} new)", master)
    return total


def list_polyhaven(c, master=None):
    p, total = S.PROVIDERS["polyhaven"], 0
    for t, kind in (("textures", "texture"), ("models", "relief")):
        recs = []
        for aid, a in p._all(t).items():
            recs.append(S._rec("polyhaven", aid, kind, a.get("name") or aid, url=f"https://polyhaven.com/a/{aid}",
                               thumb_url=f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?width=256&height=256", licence="CC0-1.0",
                               author=", ".join(a.get("authors", {}).keys()) or None, tags=a.get("tags", []) + a.get("categories", []),
                               dims_mm=a.get("dimensions")))
        total += add(c, recs)
        log("polyhaven", f"{len(recs)} {t}", master)
    return total


def list_ambientcg(c, master=None):
    total, off = 0, 0
    while True:
        j = net.get_json(net.q(S.AmbientCG.API, type="Material", limit=100, offset=off or None, sort="Alphabet",
                               include="downloadData,previewData,tagData,dimensionsData,displayData,mapData"), 86400)
        found = j.get("foundAssets", [])
        recs = []
        for a in found:
            maps = [str(m).lower() for m in a.get("maps") or []]
            if maps and not any("displacement" in m for m in maps):
                continue
            zips = {d["attribute"]: d for d in (((a.get("downloadFolders") or {}).get("default") or {}).get("downloadFiletypeCategories") or {})
                    .get("zip", {}).get("downloads", [])}
            dl = zips.get("2K-JPG") or zips.get("2K-PNG") or zips.get("1K-JPG")
            if dl:
                recs.append(S._rec("ambientcg", a["assetId"], "texture", a.get("displayName") or a["assetId"], url=a.get("shortLink"),
                                   thumb_url=(a.get("previewImage") or {}).get("256-PNG"), licence="CC0-1.0", author="ambientCG (Lennart Demes)",
                                   tags=[str(t).lower() for t in a.get("tags") or []] + [str(a.get("displayCategory") or "").lower()],
                                   file_url=dl["downloadLink"], dims_mm=[(a.get("dimensionX") or 0) * 10, (a.get("dimensionY") or 0) * 10]))
        total += add(c, recs)
        off += len(found)
        if not found or off >= int(j.get("numberOfResults") or 0):
            break
    log("ambientcg", f"{total} materials with a height map (new)", master)
    return total


def list_wikimedia(c, master=None, categories=None):
    """public-domain / CC0 files (no restrictions) in the chosen categories, sub-categories to a depth, a cap per category"""
    api, total = S.Wikimedia.API, 0
    for cat, depth, cap in categories or WIKI_CATEGORIES:
        seen_cats, todo, n = set(), [(f"Category:{cat}", 0)], 0
        while todo and n < cap:
            cname, d = todo.pop(0)
            if cname in seen_cats:
                continue
            seen_cats.add(cname)
            cont = {}
            while n < cap:
                j = net.get_json(net.q(api, action="query", format="json", generator="categorymembers", gcmtitle=cname, gcmtype="file|subcat",
                                       gcmlimit=200, prop="imageinfo", iiprop="url|mime|size|extmetadata", maxlag=5,
                                       iiextmetadatafilter="LicenseShortName|License|Artist|ImageDescription|ObjectName|Copyrighted|"
                                                           "AttributionRequired|Restrictions", **cont), 7 * 86400)
                recs = []
                for pg in (j.get("query") or {}).get("pages", {}).values():
                    if pg.get("ns") == 14:
                        if d + 1 <= depth:
                            todo.append((pg["title"], d + 1))
                        continue
                    ii = (pg.get("imageinfo") or [{}])[0]
                    mime = ii.get("mime") or ""
                    if mime not in ("image/svg+xml", "image/jpeg", "image/png", "image/tiff") or (ii.get("size") or 0) > 60e6:
                        continue
                    md = {k: (v or {}).get("value") for k, v in (ii.get("extmetadata") or {}).items()}
                    if str(md.get("Restrictions") or "").strip() or str(md.get("Copyrighted") or "").lower() == "true" \
                            or str(md.get("AttributionRequired") or "").lower() == "true":
                        continue
                    title = md.get("ObjectName") or re.sub(r"^File:|\.\w+$", "", pg["title"])
                    r = S._rec("wikimedia", pg["pageid"], "vector" if mime == "image/svg+xml" else "picture", title,
                               url=ii.get("descriptionurl"), file_url=ii.get("url"), licence=md.get("License") or md.get("LicenseShortName"),
                               author=S._clean(md.get("Artist"))[:120] or None, caption=S._clean(md.get("ImageDescription"))[:400],
                               tags=[cat.lower()] + [w for w in re.split(r"[^a-z]+", re.sub(r"^Category:", "", cname).lower()) if len(w) > 2],
                               mime=mime, size_bytes=ii.get("size"))
                    if r["listed"] and r["licence_class"] == "free":
                        recs.append(r)
                k = add(c, recs)
                n += len(recs)
                total += k
                if "continue" not in j or stopped(master):
                    break
                cont = {kk: vv for kk, vv in j["continue"].items()}
        log("wikimedia", f"{cat}: {n} public-domain files listed", master)
    return total


LISTERS = dict(openclipart=list_openclipart, smithsonian=list_smithsonian, polyhaven=list_polyhaven, ambientcg=list_ambientcg,
               wikimedia=list_wikimedia)


# ================================================================================ fetch one (download + convert + thumbnail)
def _thumb_png(img):
    """a PIL image -> small PNG bytes (palette: line art and shaded reliefs stay a few KB)"""
    img = img.convert("RGB")
    img.thumbnail((THUMB, THUMB))
    b = io.BytesIO()
    img.quantize(64).save(b, "PNG", optimize=True)
    return b.getvalue()


def _thumb_file(path):
    from PIL import Image
    with Image.open(path) as im:
        return _thumb_png(im)


def _folder(source, rid, master=None):
    rid = re.sub(r"[^A-Za-z0-9._-]+", "_", str(rid))[:80]
    shard = re.sub(r"[^A-Za-z0-9]", "", rid)[-3:].rjust(3, "0")
    return os.path.join(master or MASTER, source, shard, rid)


def fetch_one(row, master=None):
    """one listed item -> its files in the master library + thumbnail; returns the columns to update"""
    from . import convert as CV
    rec = dict(json.loads(row["extra"] or "{}"), **{k: row[k] for k in COLS if k not in ("extra",)})
    rec["tags"] = json.loads(row["tags"] or "[]")
    src, kind = rec["source"], rec["kind"]
    folder = _folder(src, rec["id"].split(":", 1)[1], master)
    os.makedirs(folder, exist_ok=True)
    base = os.path.join(folder, "item")
    out = {}
    if kind == "vector":
        ext = ".svg"
        p = net.fetch(rec["file_url"], base + ext)
        try:
            info = CV.vector_item(p, base + "_picture.png")
            out.update(paths=info["paths"], cnc=info["cnc"], w_in=info["size_in"][0], h_in=info["size_in"][1])
            thumb = _thumb_file(info["picture"])
            os.remove(info["picture"])                             # the thumbnail is enough; a full picture is made when used
        except Exception as e:                                     # kept (the SVG is the art) but marked: our reader could not use it
            out.update(cnc=f"unreadable: {type(e).__name__}", paths=0)
            thumb = None
        files = dict(svg=os.path.relpath(p, master or MASTER))
    elif kind == "picture":
        ext = os.path.splitext(rec["file_url"])[1].lower() or ".jpg"
        p = net.fetch(rec["file_url"], base + ext, timeout=600)
        thumb = _thumb_file(p)
        from PIL import Image
        with Image.open(p) as im:
            out.update(w_in=round(im.width / 300, 3), h_in=round(im.height / 300, 3))       # at 300 dpi, for scale only
        files = dict(picture=os.path.relpath(p, master or MASTER))
    else:
        cache = os.path.join(master or MASTER, "_src", src, re.sub(r"[^A-Za-z0-9._-]+", "_", rec["remote_id"])[:80])
        prov = S.PROVIDERS[src]
        got = prov.fetch(rec, folder, "item", cache)
        if src == "smithsonian":
            prov.check_many([rec], use_key=False)
            out.update(licence=rec["licence"], author=rec.get("author"), title=rec.get("title"))
        L.stamp(rec)
        meta = dict(name=rec["title"], library_source=f"Free Library - {L.SOURCES[src]['name']}", licence=rec["licence"],
                    ok_to_sell=rec["ok_to_sell"], credit=rec["attribution"], url=rec.get("url"), engine="Free Library")
        if kind == "relief":
            rr = CV.mesh_relief(got["mesh"], base, meta, 8.0, 0.375, "front", px=700, stl=False)   # STL on demand (Joe 10-20)
        else:
            rr = CV.texture_map(got["height"], base, meta, rec.get("dims_mm"), 0.0625, max_px=2048)
        thumb = _thumb_file(rr["picture"])
        out.update(w_in=rr["w_in"], h_in=rr["h_in"], depth_in=rr["depth_in"])
        files = dict(heightmap=os.path.relpath(rr["heightmap"], master or MASTER), relief=os.path.relpath(base + "_relief.json", master or MASTER),
                     picture=os.path.relpath(rr["picture"], master or MASTER))
        shutil.rmtree(cache, ignore_errors=True)                   # the downloaded model / zip: the conversion is what we keep
    rec.update(out)
    L.stamp(rec)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _s, fs in os.walk(folder) for f in fs)
    return dict(out, status="done", error=None, rel=os.path.relpath(folder, master or MASTER), files=json.dumps(files), bytes=size,
                licence=rec["licence"], licence_class=rec["licence_class"], ok_to_sell=int(bool(rec["ok_to_sell"])),
                needs_credit=int(bool(rec["needs_credit"])), ok_why=rec["ok_why"], attribution=rec["attribution"]), thumb


def paused():
    """Joe is using the machine (Golf: the golf sim's marker): wait until he is done, checking every minute"""
    waited = 0
    while PAUSE and os.path.exists(PAUSE):
        time.sleep(60)
        waited += 60
    return waited


def run(source, limit=None, hours=None, master=None, export_every=EXPORT_EVERY, shard=0, shards=1):
    """download + convert the waiting items (this worker's share when shards > 1: rows whose number % shards == shard)"""
    if shards > 1:                                                 # N workers keep ONE worker's request rate to each site
        for k in list(net.GAP):
            net.GAP[k] *= shards
        net.DEFAULT_GAP *= shards
    c = connect(source, master)
    c.row_factory = sqlite3.Row
    t0 = last_export = time.time()
    done = failed = 0
    while True:
        if stopped(master) or (limit and done + failed >= limit) or (hours and time.time() - t0 > hours * 3600):
            break
        if paused():
            log(source, "resumed after Joe's session", master)
        rows = c.execute("select * from items where status='listed' and rowid % ? = ? order by rowid limit 50", (shards, shard)).fetchall()
        if not rows:
            break
        for row in rows:
            if stopped(master) or (limit and done + failed >= limit) or (hours and time.time() - t0 > hours * 3600):
                break
            try:
                up, thumb = fetch_one(row, master)
                sets = ", ".join(f"{k}=?" for k in up)
                c.execute(f"update items set {sets}, thumb=? where id=?", [*up.values(), thumb, row["id"]])
                done += 1
            except Exception as e:                                 # one bad item never stops the rest (kept as failed, with why)
                c.execute("update items set status='failed', error=? where id=?", (f"{type(e).__name__}: {e}"[:500], row["id"]))
                failed += 1
            c.commit()
            if (done + failed) % 200 == 0:
                log(source, f"{done} done, {failed} failed this run", master)
            if shard == 0 and time.time() - last_export > export_every:
                export(source, master)
                last_export = time.time()
    c.close()
    if shard == 0:
        export(source, master)
    log(source, f"run ended{f' (worker {shard + 1} of {shards})' if shards > 1 else ''}: {done} done, {failed} failed in "
                f"{(time.time() - t0) / 60:.0f} min", master)
    return dict(done=done, failed=failed)


def recheck(source="smithsonian", master=None):
    """the DONE items whose licence could not be confirmed yet, checked again one at a time (the parallel workers share one cache)"""
    c = connect(source, master)
    c.row_factory = sqlite3.Row
    rows = c.execute("select * from items where status='done' and licence='unverified'").fetchall()
    ok = 0
    for row in rows:
        if stopped(master):
            break
        rec = dict(json.loads(row["extra"] or "{}"), **{k: row[k] for k in COLS if k != "extra"})
        rec.update(licence_checked=False, tags=json.loads(row["tags"] or "[]"))
        S.PROVIDERS[source].check_many([rec], use_key=False)
        if not rec.get("licence_checked"):
            continue
        L.stamp(rec)
        c.execute("update items set licence=?, licence_class=?, ok_to_sell=?, needs_credit=?, ok_why=?, attribution=?, author=?, title=? "
                  "where id=?", (rec["licence"], rec["licence_class"], int(bool(rec["ok_to_sell"])), int(bool(rec["needs_credit"])),
                                 rec["ok_why"], rec["attribution"], rec.get("author"), rec["title"], row["id"]))
        rj = os.path.join(master or MASTER, row["rel"] or "", "item_relief.json")
        if os.path.exists(rj):                                     # the sidecar beside the heightmap says the same
            from .. import safefile as SF
            with SF.held(rj):                                      # T3d
                j = SF.load_json(rj)
                j.update(licence=rec["licence"], ok_to_sell=bool(rec["ok_to_sell"]), credit=rec["attribution"])
                SF.save_json(rj, j)
        c.commit()
        ok += bool(rec["ok_to_sell"])
    c.close()
    out = dict(checked=len(rows), now_ok=ok, export=export(source, master))
    log(source, f"recheck: {out['checked']} checked, {ok} now OK to sell", master)
    return out


# ================================================================================ the index on Google Drive
def export(source, master=None, index=None):
    """the DONE items (+ thumbnails, + a word index) as one SQLite file in the Drive index folder (written beside, then swapped in)"""
    index = index or INDEX
    os.makedirs(index, exist_ok=True)
    src = connect(source, master)
    tmp = os.path.join(master or MASTER, "_db", f"{source}.export.sqlite")
    if os.path.exists(tmp):
        os.remove(tmp)
    out = sqlite3.connect(tmp)
    out.executescript(SCHEMA)
    out.execute("pragma journal_mode=delete")
    out.execute("attach database ? as w", (db_path(source, master),))
    out.execute("insert into items select * from w.items where status='done'")
    out.commit()
    upd = []                                                       # today's rules, whatever rules an item was downloaded under
    for rid, lic, title, tags in out.execute("select id, licence, title, tags from items").fetchall():
        j = L.judge(lic, title or "", json.loads(tags or "[]"))
        upd.append((int(bool(j["ok_to_sell"])), int(bool(j["needs_credit"])), j["why"], j["cls"], rid))
    out.executemany("update items set ok_to_sell=?, needs_credit=?, ok_why=?, licence_class=? where id=?", upd)
    out.execute("delete from items where licence_class in ('never', 'unknown', 'doubtful')")
    out.commit()
    out.execute("detach database w")
    out.executescript("""create virtual table if not exists words using fts5(title, caption, tags, content='items', content_rowid='rowid');
                         insert into words(words) values('rebuild');""")
    out.execute("insert or replace into meta values ('exported', ?)", (time.strftime("%Y-%m-%d %H:%M:%S"),))
    out.execute("insert or replace into meta values ('master', ?)", (master or MASTER,))
    out.execute("insert or replace into meta values ('host', ?)", (HOST,))
    out.commit()
    n = out.execute("select count(*) from items").fetchone()[0]
    out.close()
    src.close()
    dst = os.path.join(index, f"{source}.sqlite")
    from .. import safefile as SF
    SF.copy_file(tmp, dst)                                         # (T3d: the one safe save)
    os.remove(tmp)
    return dict(source=source, items=n, file=dst, bytes=os.path.getsize(dst))


def status(master=None, index=None):
    out = {}
    for s in SOURCES:
        p = db_path(s, master)
        if not os.path.exists(p):
            continue
        c = sqlite3.connect(p)
        st = dict(c.execute("select status, count(*) from items group by status").fetchall())
        b = c.execute("select coalesce(sum(bytes),0), sum(ok_to_sell) from items where status='done'").fetchone()
        kinds = dict(c.execute("select kind, count(*) from items where status='done' group by kind").fetchall())
        c.close()
        ix = os.path.join(index or INDEX, f"{s}.sqlite")
        out[s] = dict(listed=sum(st.values()), done=st.get("done", 0), waiting=st.get("listed", 0), failed=st.get("failed", 0),
                      kinds=kinds, ok_to_sell=b[1] or 0, master_gb=round(b[0] / 1e9, 2),
                      index_mb=round(os.path.getsize(ix) / 1e6, 1) if os.path.exists(ix) else 0)
    return out
