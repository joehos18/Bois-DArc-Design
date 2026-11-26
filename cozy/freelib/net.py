"""Polite HTTP for the free library: our own descriptive User-Agent (Wikimedia's policy forbids generic ones like Python-urllib), one request at a time per
site with a gap between them, robots.txt obeyed, answers cached on disk (searches a week, files for good), a size cap on every
download. Nothing here signs in or makes an account."""
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

from . import CACHE

UA = "CozyCAD-FreeLibrary/1.0 (Our Cozy Shop woodshop CAD, one shop, low volume: free-licence art for CNC carving)"
GAP = {"commons.wikimedia.org": 1.0, "upload.wikimedia.org": 0.5, "openclipart.org": 1.5, "publicdomainvectors.org": 2.0,
       "api.si.edu": 2.0, "3d-api.si.edu": 0.5, "api.sketchfab.com": 1.0, "elevation.nationalmap.gov": 1.0}
DEFAULT_GAP = 0.5
QUOTA_HOSTS = {"api.si.edu"}                                       # api.data.gov's DEMO_KEY: a few calls an hour
MAX_BYTES = 200 * 1024 * 1024                                     # no single download past 200 MB
SEARCH_TTL = 7 * 24 * 3600
OFFLINE = os.environ.get("COZY_FREELIB_OFFLINE") == "1"           # tests: cache only, never the network
# robots.txt is for crawlers; these are APIs their owners publish FOR programs, with their own etiquette (followed here):
# Wikimedia's robots.txt disallows /w/ to crawlers while API:Etiquette invites tools to use /w/api.php
# Poly Haven's public API (its ToS allows downloads through it) hands out file links on dl.polyhaven.org, a file host whose
# robots.txt answers a Cloudflare 521 (RFC 9309 would read that as "disallow everything")
DOCUMENTED_APIS = ("https://commons.wikimedia.org/w/api.php", "https://dl.polyhaven.org/file/ph-assets/")

_last, _robots, _lock = {}, {}, threading.Lock()


class Refused(RuntimeError):
    """the site's own rules say no (robots.txt) - never worked round"""


def _wait(host):
    with _lock:
        gap = GAP.get(host, DEFAULT_GAP)
        t = _last.get(host, 0) + gap - time.time()
        if t > 0:
            time.sleep(t)
        _last[host] = time.time()


def allowed(url):
    """robots.txt says our agent may fetch this URL (read once per site; an unreadable robots.txt allows, as the standard says)"""
    p = urllib.parse.urlsplit(url)
    if p.netloc not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            body = _get_raw(f"{p.scheme}://{p.netloc}/robots.txt", 20, robots=False).decode("utf-8", "replace")
            rp.parse(body.splitlines())
        except urllib.error.HTTPError as e:
            if e.code >= 500 or e.code == 429:                     # RFC 9309: unreachable rules = disallowed, asked again next time
                return False
            rp.parse([])                                           # 4xx: no rules = allowed
        except Exception:
            return False                                           # the site did not answer: not now
        _robots[p.netloc] = rp
    return _robots[p.netloc].can_fetch(UA, url)


def _get_raw(url, timeout, robots=True, headers=None):
    if OFFLINE:
        raise ConnectionError(f"offline (COZY_FREELIB_OFFLINE): {url}")
    if robots and not url.startswith(DOCUMENTED_APIS) and not allowed(url):
        raise Refused(f"{urllib.parse.urlsplit(url).netloc}'s robots.txt does not allow automated fetching of {url}")
    host = urllib.parse.urlsplit(url).netloc
    last = None
    for attempt in range(3):
        _wait(host)
        req = urllib.request.Request(url, headers=dict({"User-Agent": UA, "Accept-Encoding": "identity"}, **(headers or {})))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                final = r.geturl()
                if robots and final != url and not final.startswith(DOCUMENTED_APIS) and not allowed(final):
                    raise Refused(f"{url} redirected to {final}, which that site's robots.txt does not allow")
                n = int(r.headers.get("Content-Length") or 0)
                if n > MAX_BYTES:
                    raise ValueError(f"{url}: {n / 1e6:.0f} MB - past the {MAX_BYTES / 1e6:.0f} MB limit")
                b = r.read(MAX_BYTES + 1)
                if len(b) > MAX_BYTES:
                    raise ValueError(f"{url}: past the {MAX_BYTES / 1e6:.0f} MB limit")
                return b
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429 and host in QUOTA_HOSTS:             # an hourly quota: a retry only spends more of it
                raise
            if e.code == 429 or e.code >= 500:                     # busy: back off (as long as it asks, up to 2 min) and try again
                ra = str(e.headers.get("Retry-After") or "").strip() if e.headers else ""
                time.sleep(min(120.0, float(ra)) if ra.isdigit() else 3 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def _cpath(url, ext=""):
    return os.path.join(CACHE, "http", hashlib.sha1(url.encode()).hexdigest()[:20] + ext)


def get(url, ttl=SEARCH_TTL, timeout=60, headers=None):
    """bytes of a URL: from the cache while younger than ttl (None = forever), else the site (then cached)"""
    c = _cpath(url)
    if os.path.exists(c) and (ttl is None or time.time() - os.path.getmtime(c) < ttl or OFFLINE):
        with open(c, "rb") as f:
            return f.read()
    b = _get_raw(url, timeout, headers=headers)
    from .. import safefile as SF
    try:
        SF.save_bytes(c, b)                                        # (T3d: the one safe save)
    except SF.FileBusy:                                            # another worker kept the same answer open: theirs is as good
        pass
    return b


def get_json(url, ttl=SEARCH_TTL, timeout=60, headers=None):
    return json.loads(get(url, ttl, timeout, headers).decode("utf-8"))


def fetch(url, dest, timeout=300, headers=None):
    """a file straight to `dest` (not into the search cache: models and maps are big); kept, so a second call is free"""
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return dest
    b = _get_raw(url, timeout, headers=headers)
    from .. import safefile as SF
    SF.save_bytes(dest, b)                                         # (T3d: the one safe save)
    return dest


def thumb(url):
    """a source's own preview picture -> a local PNG (what the window shows in the results grid), or None"""
    if not url:
        return None
    out = _cpath(url, ".png").replace(os.sep + "http" + os.sep, os.sep + "thumbs" + os.sep)
    if os.path.exists(out):
        return out
    try:
        import io
        from PIL import Image
        b = get(url, None, 30)
        im = Image.open(io.BytesIO(b))
        im.thumbnail((256, 256))
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        im.save(out)
        return out
    except Exception:
        return None


def q(base, **params):
    return base + ("&" if "?" in base else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
