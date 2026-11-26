"""One provider per free source: search (-> item records, nothing downloaded) and fetch (-> the raw file(s) in a folder).

Not used (their own terms, read 10-20): Thingiverse (API terms forbid storing content), Printables (terms behind a bot check).

A record: id ('source:remote id'), source, remote_id, kind (vector / relief / texture), title, url (the item's page), thumb_url,
licence (as the site gives it), author, author_url, tags, and what fetch needs. licences.stamp() adds OK to sell + the credit.
Only listed licences come back (licences.judge: NC / ND / unknown never do). Every call goes through net (polite, cached, robots)."""
import html
import json
import os
import re
import zipfile

from . import TOKENS, licences as L, net

SVG_MIME = "image/svg+xml"


def _strip(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", str(s or ""))).strip()


def _clean(s):
    return re.sub(r"\s+", " ", _strip(s)).strip()


def tokens():
    """Joe's own tokens (he pastes them in shopdata/freelib_tokens.json; we never sign in or make accounts)"""
    try:
        with open(TOKENS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _rec(source, rid, kind, title, **kw):
    r = dict(id=f"{source}:{rid}", source=source, remote_id=str(rid), kind=kind, title=_clean(title) or str(rid), url=None, thumb_url=None,
             licence=None, author=None, author_url=None, tags=[], downloaded=False)
    r.update(kw)
    return L.stamp(r)


# ================================================================================ VECTORS
class Openclipart:
    key, kinds = "openclipart", ("vector",)
    BASE = "https://openclipart.org"

    def search(self, query, page=0, limit=30, kind=None):
        s = net.get(net.q(self.BASE + "/search/", p=page + 1 if page else None, query=query)).decode("utf-8", "replace")
        out, seen = [], set()
        for rid, slug in re.findall(r'href="/detail/(\d+)/([^"/]+)"', s):
            if rid in seen:
                continue
            seen.add(rid)
            out.append(_rec(self.key, rid, "vector", slug.replace("-", " ").title(), url=f"{self.BASE}/detail/{rid}/{slug}",
                            thumb_url=f"{self.BASE}/image/200px/{rid}", licence="CC0-1.0", tags=[query.lower()] if query else []))
            if len(out) >= limit:
                break
        return out

    def detail(self, rec):
        """the clip's page: its schema.org record names the licence, the SVG and the artist (the licence is read per clip)"""
        d = net.get(rec["url"], None).decode("utf-8", "replace")
        for blk in re.findall(r'<script type="application/ld\+json">(.*?)</script>', d, re.S):
            try:
                j = json.loads(blk)
            except Exception:
                continue
            img = j.get("image") or {}
            if isinstance(img, dict) and img.get("url"):
                art = j.get("artist") or img.get("author") or {}
                kw = j.get("keywords") or []
                rec.update(title=_clean(j.get("name")) or rec["title"], file_url=img["url"], licence=img.get("license") or rec["licence"],
                           author=(art.get("name") if isinstance(art, dict) else str(art)) or rec.get("author"),
                           tags=sorted(set(rec.get("tags", []) + ([t.strip().lower() for t in kw.split(",")] if isinstance(kw, str) else [str(t).lower() for t in kw]))),
                           description=_clean(j.get("description"))[:300])
                if rec.get("author"):
                    rec["author_url"] = f"{self.BASE}/artist/{rec['author']}"
                if "pd_issue" in rec["tags"] or "pd_issue" in d:
                    rec.update(licence="pd_issue (doubtful provenance)", licence_note="Openclipart tags it pd_issue - skipped")
                return L.stamp(rec)
        raise ValueError(f"{rec['url']}: no clip record on the page")

    def fetch(self, rec, folder, name, src=None):
        self.detail(rec)
        if not rec["listed"]:
            raise PermissionError(f"{rec['id']}: {rec['ok_why']}")
        return dict(svg=net.fetch(rec["file_url"], os.path.join(folder, name + ".svg")))


class Wikimedia:
    key, kinds = "wikimedia", ("vector",)
    API = "https://commons.wikimedia.org/w/api.php"

    def search(self, query, page=0, limit=30, kind=None):
        j = net.get_json(net.q(self.API, action="query", format="json", generator="search", gsrnamespace=6,
                               gsrsearch=f"{query} filemime:{SVG_MIME}", gsrlimit=min(50, limit * 2), gsroffset=page * limit or None,
                               prop="imageinfo", iiprop="url|mime|size|extmetadata", iiurlwidth=256, maxlag=5,
                               iiextmetadatafilter="LicenseShortName|License|Artist|Credit|ImageDescription|ObjectName|Categories|"
                                                   "Copyrighted|AttributionRequired|Restrictions"))
        pages = sorted((j.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
        out = []
        for p in pages:
            ii = (p.get("imageinfo") or [{}])[0]
            if ii.get("mime") != SVG_MIME:
                continue
            md = {k: (v or {}).get("value") for k, v in (ii.get("extmetadata") or {}).items()}
            lic = md.get("License") or md.get("LicenseShortName")
            title = md.get("ObjectName") or re.sub(r"^File:|\.svg$", "", p["title"], flags=re.I)
            tags = [c.strip().lower() for c in str(md.get("Categories") or "").split("|") if c.strip()][:12]
            r = _rec(self.key, p["pageid"], "vector", title, url=ii.get("descriptionurl"), thumb_url=ii.get("thumburl"), file_url=ii.get("url"),
                     licence=lic, licence_name=md.get("LicenseShortName"), author=_clean(md.get("Artist"))[:120] or None,
                     tags=tags, size_bytes=ii.get("size"), description=_clean(md.get("ImageDescription"))[:300])
            restricted = str(md.get("Restrictions") or "").strip() or str(md.get("Copyrighted") or "").lower() == "true"                 or str(md.get("AttributionRequired") or "").lower() == "true"
            if r["listed"] and r["licence_class"] == "free" and not restricted:   # public domain / CC0 with no strings (insignia ...)
                out.append(r)
            if len(out) >= limit:
                break
        return out

    def fetch(self, rec, folder, name, src=None):
        if not rec.get("file_url"):
            raise ValueError(f"{rec['id']}: no file URL (search again)")
        return dict(svg=net.fetch(rec["file_url"], os.path.join(folder, name + ".svg")))


class BrowseOnly:
    """a free source we may not fetch automatically (robots.txt / a bot check): a link to open in a browser, never a download"""
    kinds = ("vector",)

    def __init__(self, key, url):
        self.key, self.url = key, url

    def search(self, query, page=0, limit=30, kind=None):
        return []

    def link(self, query):
        return self.url.format(q=re.sub(r"\s+", "+" if "freesvg" in self.url else "-", query.strip()))

    def fetch(self, rec, folder, name, src=None):
        raise PermissionError(f"{L.SOURCES[self.key]['name']}: {L.SOURCES[self.key]['status']} - open {self.link(rec.get('title', ''))} in a "
                              "browser, save the SVG and use Import")


# ================================================================================ 3D MODELS -> RELIEFS
class Smithsonian:
    key, kinds = "smithsonian", ("relief",)
    API = "https://3d-api.si.edu/api/v1.0/content/file/search"
    EDAN = "https://api.si.edu/openaccess/api/v1.0/search"

    def search(self, query, page=0, limit=30, kind=None):
        j = net.get_json(net.q(self.API, q=query, rows=1000))
        models = {}
        for r in j.get("rows", []):
            c = r.get("content") or {}
            m = models.setdefault(c.get("model_url"), dict(title=r.get("title"), files=[], thumb=None))
            if c.get("usage") == "Image2D" and c.get("quality") in ("Thumb", "Low"):
                m["thumb"] = m["thumb"] if m["thumb"] and "thumb" in m["thumb"] else c["uri"]
            if c.get("usage") == "Download3D":
                m["files"].append(c)
        out = []
        for mu, m in models.items():
            f = self.pick(m["files"])
            if not mu or not f:
                continue
            uid = mu.split(":", 1)[-1]
            out.append(_rec(self.key, uid, "relief", _clean(m["title"]) or uid, url=f"https://3d-api.si.edu/voyager/{mu}", thumb_url=m["thumb"],
                            file_url=f["uri"], file_type=f.get("file_type"), licence="unverified", licence_checked=False,
                            licence_note="not checked yet", author="Smithsonian Institution", tags=[query.lower()]))
        page_ = out[page * limit:(page + 1) * limit]
        return self.check_many(page_, use_key=False)               # OK to sell only once its own record says CC0 (no key: cached)

    @staticmethod
    def pick(files):
        """the model file to carve from: a plain (not Draco) GLB at web resolution first, then the OBJ zip"""
        def rank(c):
            u, ft = c["uri"].lower(), str(c.get("file_type") or "").lower()
            if "draco" in u or "draco" in ft:
                return None
            if ft == "glb" or u.endswith(".glb"):
                return 0 if "150k" in u or "low" in str(c.get("quality", "")).lower() else 1
            if u.endswith(".zip") and "obj" in u and "full" not in u:
                return 2
            return None
        ok = [(rank(c), c) for c in files if rank(c) is not None]
        return min(ok, key=lambda t: t[0])[1] if ok else None

    def check_licence(self, rec):
        """this model's Open Access record: CC0 or not"""
        return self.check_many([rec])[0]

    BUCKET = "https://smithsonian-open-access.s3-us-west-2.amazonaws.com/metadata/edan"

    def record_of(self, rec):
        """the model's Open Access record WITHOUT a key: its scene (document.json) names the record (edanRecordId + unit); the
        Smithsonian's open-data bucket on AWS keeps every record in <unit>/<first 2 hex of sha1(record id)>.txt, one JSON a line"""
        import hashlib
        doc = net.get_json(f"https://3d-api.si.edu/content/document/3d_package:{rec['remote_id']}/document.json", None)
        col = next((m["collection"] for m in doc.get("metas") or [] if (m.get("collection") or {}).get("edanRecordId")), {})
        rid = col.get("edanRecordId")
        if not rid:
            return None
        try:
            unit = json.loads(col.get("edanEntry") or "{}").get("unitCode")
        except Exception:
            unit = None
        prefix = rid.split(":", 1)[-1].split("_", 1)[0].lower()
        like = [f for f in self.unit_folders() if prefix in f or (len(f) >= 4 and prefix.startswith(f))]   # nmnhinvertebratezoology -> nmnhinv
        units = [u for u in ([unit.lower()] if unit else []) + sorted(like, key=len, reverse=True) if u]
        shard = hashlib.sha1(rid.encode()).hexdigest()[:2]
        key = f'"{rid}"'.encode()
        for u in dict.fromkeys(units):                             # the record's unit, else every folder named like its prefix
            try:                                                   # (the Digitization Program Office's 3D records: ocio_dpo3d)
                body = net.get(f"{self.BUCKET}/{u}/{shard}.txt", 7 * 24 * 3600, 120)
            except Exception:
                continue
            for line in body.splitlines():
                if key in line:
                    row = json.loads(line)
                    if row.get("url") == rid or row.get("id") == rid.replace(":", "-"):
                        return row
        return None

    _folders = None

    def unit_folders(self):
        """the open-data bucket's unit folders (listed once a week)"""
        if Smithsonian._folders is None:
            x = net.get("https://smithsonian-open-access.s3-us-west-2.amazonaws.com/?list-type=2&delimiter=/&prefix=metadata/edan/&max-keys=1000",
                        7 * 24 * 3600).decode("utf-8", "replace")
            Smithsonian._folders = re.findall(r"<Prefix>metadata/edan/([^<]*)/</Prefix>", x)
        return Smithsonian._folders

    def _apply(self, r, row):
        dn = (row.get("content") or {}).get("descriptiveNonRepeating") or {}
        for m in (dn.get("online_media") or {}).get("media", []):
            if m.get("type") == "3d_voyager" and r["remote_id"] in str(m.get("content")):
                acc = (m.get("usage") or {}).get("access")
                r.update(licence="CC0-1.0" if acc == "CC0" else (acc or "unverified"), licence_checked=True,
                         author=dn.get("data_source") or "Smithsonian Institution", record_url=dn.get("record_link"),
                         title=_clean(row.get("title")) or r["title"], licence_note=f"Open Access record {row.get('url')}: {acc}")
                return True
        return False

    def check_many(self, recs, per_call=20, use_key=True):
        """each model's Open Access record: CC0 only when its 3d_voyager media says usage.access == CC0. First the open-data bucket
        (no key), then api.data.gov's public DEMO_KEY (a few calls an hour; several models a call). Answers cached."""
        todo = [r for r in recs if not r.get("licence_checked")]
        for r in todo:
            try:
                row = self.record_of(r)
            except Exception:
                row = None
            if row and self._apply(r, row):
                L.stamp(r)
        todo = [r for r in todo if not r.get("licence_checked")] if use_key else []
        for r in recs:
            if not r.get("licence_checked"):
                r.update(licence="unverified")
                L.stamp(r)
        for k in range(0, len(todo), per_call):
            chunk = todo[k:k + per_call]
            qq = " OR ".join(f'"3d_package:{r["remote_id"]}"' for r in chunk)
            try:
                j = net.get_json(net.q(self.EDAN, q=qq, api_key="DEMO_KEY", rows=100), None)
            except Exception as e:
                for r in chunk:
                    r.update(licence="unverified", licence_note=f"Smithsonian record not reached ({type(e).__name__}: {e})"[:200])
                    L.stamp(r)
                continue
            found = {}
            for row in (j.get("response") or {}).get("rows", []):
                dn = (row.get("content") or {}).get("descriptiveNonRepeating") or {}
                for m in (dn.get("online_media") or {}).get("media", []):
                    if m.get("type") == "3d_voyager":
                        uid = str(m.get("content") or "").rsplit("3d_package:", 1)[-1]
                        found[uid] = (m, dn, row)
            for r in chunk:
                hit = found.get(r["remote_id"])
                if not hit:
                    r.update(licence="unverified", licence_note="no Open Access record names this model")
                else:
                    m, dn, row = hit
                    acc = (m.get("usage") or {}).get("access")
                    r.update(licence="CC0-1.0" if acc == "CC0" else (acc or "unverified"), licence_checked=True,
                             author=dn.get("data_source") or "Smithsonian Institution", record_url=dn.get("record_link"),
                             title=_clean(row.get("title")) or r["title"])
                L.stamp(r)
        return recs

    def fetch(self, rec, folder, name, src=None):
        url = rec["file_url"]
        ext = ".glb" if url.lower().endswith(".glb") else ".zip"
        p = net.fetch(url, os.path.join(src or os.path.join(folder, "source"), name + ext))
        if ext == ".zip":
            p = _unzip_mesh(p)
        return dict(mesh=p)


MAX_MEMBER = 400 * 1024 * 1024                                     # no unzipped file past 400 MB (a zip bomb stops here)


def inside(root, rel):
    """root/rel when it stays inside root (absolute paths, other drives and .. that climb out are refused), else None"""
    if not rel or os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel):
        return None
    base = os.path.realpath(root)
    dst = os.path.realpath(os.path.join(base, rel))
    try:
        return dst if os.path.commonpath([base, dst]) == base else None
    except ValueError:
        return None


def _extract(f, info, dst):
    if info.file_size > MAX_MEMBER:
        raise ValueError(f"{info.filename}: {info.file_size / 1e6:.0f} MB unzipped - past the {MAX_MEMBER / 1e6:.0f} MB limit")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    n = 0
    with f.open(info) as src, open(dst, "wb") as d:
        while True:
            b = src.read(1 << 20)
            if not b:
                break
            n += len(b)
            if n > MAX_MEMBER:
                raise ValueError(f"{info.filename}: past the {MAX_MEMBER / 1e6:.0f} MB limit unzipped")
            d.write(b)


def _unzip_mesh(z):
    out = os.path.splitext(z)[0]
    with zipfile.ZipFile(z) as f:
        for info in f.infolist():
            if not info.filename.lower().endswith((".obj", ".stl", ".glb", ".gltf", ".bin", ".ply")):
                continue
            dst = inside(out, info.filename)                      # a zip entry never writes outside its folder
            if dst:
                _extract(f, info, dst)
    for ext in (".obj", ".glb", ".gltf", ".stl", ".ply"):
        for d, _s, fs in os.walk(out):
            for fn in fs:
                if fn.lower().endswith(ext):
                    return os.path.join(d, fn)
    raise ValueError(f"{z}: no mesh inside")


class PolyHaven:
    key, kinds = "polyhaven", ("relief", "texture")
    API = "https://api.polyhaven.com"

    def _all(self, t):
        return net.get_json(f"{self.API}/assets?t={t}", 24 * 3600)

    def search(self, query, page=0, limit=30, kind="texture"):
        t = "models" if kind == "relief" else "textures"
        words = [w for w in query.lower().split() if w]
        hits = []
        for aid, a in self._all(t).items():
            hay = " ".join([aid, a.get("name", "")] + a.get("tags", []) + a.get("categories", [])).lower()
            if all(re.search(r"\b" + re.escape(w), hay) for w in words):
                hits.append((-(a.get("download_count") or 0), aid, a))
        hits.sort()
        out = []
        for _n, aid, a in hits[page * limit:(page + 1) * limit]:
            out.append(_rec(self.key, aid, "relief" if t == "models" else "texture", a.get("name") or aid, url=f"https://polyhaven.com/a/{aid}",
                            thumb_url=f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?width=256&height=256", licence="CC0-1.0",
                            author=", ".join(a.get("authors", {}).keys()) or None, tags=a.get("tags", []) + a.get("categories", []),
                            dims_mm=a.get("dimensions")))
        return out

    def fetch(self, rec, folder, name, src=None):
        f = net.get_json(f"{self.API}/files/{rec['remote_id']}", None)
        if rec["kind"] == "texture":
            d = f.get("Displacement") or f.get("disp") or {}
            for res in ("2k", "1k", "4k"):
                for fmt in ("png", "exr", "jpg"):
                    u = ((d.get(res) or {}).get(fmt) or {}).get("url")
                    if u:
                        return dict(height=net.fetch(u, os.path.join(src or os.path.join(folder, "source"), f"{name}_disp_{res}.{fmt}")))
            raise ValueError(f"{rec['title']}: Poly Haven has no displacement map for it")
        g = ((f.get("gltf") or {}).get("1k") or {}).get("gltf") or {}
        if not g.get("url"):
            raise ValueError(f"{rec['title']}: no glTF download")
        src = src or os.path.join(folder, "source")
        gl = net.fetch(g["url"], os.path.join(src, os.path.basename(g["url"])))
        for rel, inc in (g.get("include") or {}).items():
            dst = inside(src, rel)
            if rel.lower().endswith(".bin") and dst:               # the geometry (inside its folder); textures are not needed
                net.fetch(inc["url"], dst)
        return dict(mesh=gl)


class AmbientCG:
    key, kinds = "ambientcg", ("texture",)
    API = "https://ambientcg.com/api/v2/full_json"

    def search(self, query, page=0, limit=30, kind=None):
        j = net.get_json(net.q(self.API, type="Material", q=query or None, limit=limit, offset=page * limit or None, sort="Popular",
                               include="downloadData,previewData,tagData,dimensionsData,displayData,mapData"))
        out = []
        for a in j.get("foundAssets", []):
            maps = [str(m).lower() for m in a.get("maps") or []]
            if maps and not any("displacement" in m for m in maps):
                continue                                           # no height map: nothing to carve
            zips = {d["attribute"]: d for d in (((a.get("downloadFolders") or {}).get("default") or {}).get("downloadFiletypeCategories") or {})
                    .get("zip", {}).get("downloads", [])}
            dl = zips.get("1K-JPG") or zips.get("1K-PNG") or zips.get("2K-JPG")   # 8 bits = 1/4000 in steps on a 1/16 deep texture
            if not dl:
                continue
            out.append(_rec(self.key, a["assetId"], "texture", a.get("displayName") or a["assetId"], url=a.get("shortLink"),
                            thumb_url=(a.get("previewImage") or {}).get("256-PNG"), licence="CC0-1.0", author="ambientCG (Lennart Demes)",
                            tags=[str(t).lower() for t in a.get("tags") or []] + [str(a.get("displayCategory") or "").lower()],
                            file_url=dl["downloadLink"], file_size=dl.get("size"),
                            dims_mm=[(a.get("dimensionX") or 0) * 10, (a.get("dimensionY") or 0) * 10]))
        return out

    def fetch(self, rec, folder, name, src=None):
        z = net.fetch(rec["file_url"], os.path.join(src or os.path.join(folder, "source"), name + ".zip"))
        with zipfile.ZipFile(z) as f:
            disp = [n for n in f.namelist() if re.search(r"_(displacement|height)\.(png|jpg|tif|exr)$", n, re.I)]
            if not disp:
                raise ValueError(f"{rec['title']}: the download has no displacement map")
            dst = os.path.join(src or os.path.join(folder, "source"), os.path.basename(disp[0]))
            _extract(f, f.getinfo(disp[0]), dst)
        os.remove(z)                                               # the rest of the zip (colour, normal ...) is not needed
        return dict(height=dst)


class Sketchfab:
    """search is open; the download needs JOE'S own API token (shopdata/freelib_tokens.json "sketchfab") - built to work without it"""
    key, kinds = "sketchfab", ("relief",)
    API = "https://api.sketchfab.com/v3"

    def search(self, query, page=0, limit=24, kind=None):
        out = []
        for lic in ("cc0", "by"):
            j = net.get_json(net.q(f"{self.API}/search", type="models", downloadable="true", license=lic, q=query, count=limit,
                                   cursor=page * limit or None))
            for m in j.get("results", []):
                ml = m.get("license") or {}
                lab = ml.get("label") or ""
                slug = (ml.get("slug") or ml.get("url") or "").strip()     # the model's own licence decides, never the filter asked
                th = sorted((m.get("thumbnails") or {}).get("images", []), key=lambda i: abs((i.get("width") or 0) - 256))
                u = m.get("user") or {}
                out.append(_rec(self.key, m["uid"], "relief", m.get("name"), url=m.get("viewerUrl"), thumb_url=th[0]["url"] if th else None,
                                licence={"cc0": "CC0-1.0", "by": "CC-BY-4.0"}.get(slug, slug or None), licence_name=lab,
                                author=u.get("displayName") or u.get("username"), author_url=u.get("profileUrl"),
                                tags=[t.get("name") for t in m.get("tags", []) if t.get("name")], needs_token=True))
        return [r for r in out if r["listed"]][: limit]

    def fetch(self, rec, folder, name, src=None):
        tok = tokens().get("sketchfab")
        if not tok:
            raise PermissionError("Joe to sign in: Sketchfab's download API needs your own API token (sketchfab.com > Settings > Password & API). "
                                  "Paste it as {\"sketchfab\": \"...\"} in shopdata\\freelib_tokens.json - it never leaves this machine.")
        j = net.get_json(f"{self.API}/models/{rec['remote_id']}/download", 0, headers={"Authorization": f"Token {tok}"})
        g = j.get("glb") or j.get("gltf") or {}
        if not g.get("url"):
            raise ValueError(f"{rec['title']}: no download offered")
        ext = ".glb" if "glb" in j else ".zip"
        p = net.fetch(g["url"], os.path.join(src or os.path.join(folder, "source"), name + ext))
        return dict(mesh=_unzip_mesh(p) if ext == ".zip" else p)


PROVIDERS = {p.key: p for p in (Openclipart(), Wikimedia(), Smithsonian(), PolyHaven(), AmbientCG(), Sketchfab(),
                                BrowseOnly("freesvg", "https://freesvg.org/search?search={q}"),
                                BrowseOnly("pdvectors", "https://publicdomainvectors.org/en/search/{q}"))}
BY_KIND = dict(vector=["openclipart", "wikimedia", "freesvg", "pdvectors"], relief=["smithsonian", "polyhaven", "sketchfab"],
               texture=["polyhaven", "ambientcg"], terrain=["usgs"])
