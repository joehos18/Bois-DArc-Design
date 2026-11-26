"""Which licences let Joe SELL a carving made from the art, and the credit line each one needs.

  CC0 / public domain          OK to sell, no credit needed (we still keep where it came from)
  CC-BY (any version)          OK to sell WITH the credit: stored on the item, printed on the job's READ FIRST
  CC-BY-SA                     not OK by default: share-alike reaches what is made from it - kept out unless Joe says otherwise
  anything NC or ND            NEVER: not listed, not downloaded
  unknown / missing            not OK (we never guess a licence)

A public-domain DRAWING of a logo, an official seal, an insignia or a team mark can still be someone's trademark or protected by
law (a state seal), so those words in a title turn "OK to sell" off with the reason. SOURCES is what each site's own pages said
when read (url + date) - the table on the proof page comes from it."""
import re

CHECKED = "2026-10-20"

# what each source's own licence / terms page said (verified on the site; see the proof folder's licence table)
SOURCES = {
    "openclipart": dict(name="Openclipart", kind="vector", licence="CC0-1.0", licence_url="https://openclipart.org/share",
                        site="https://openclipart.org", quote="you may use all clipart from Openclipart even for unlimited commercial use",
                        terms="CC0 / 100% public domain; crediting the artist is welcome, not required. The old open JSON search is gone "
                              "(the v2 API needs an account), so we read the public search and clip pages - robots.txt allows all; "
                              "each clip page's schema.org record names its licence and is read per clip; clips tagged pd_issue are skipped.",
                        status="search + download"),
    "wikimedia": dict(name="Wikimedia Commons", kind="vector", licence="per file - public domain / CC0 only",
                      licence_url="https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia", site="https://commons.wikimedia.org",
                      quote="per-file licence (Commons:Reusing content outside Wikimedia)",
                      terms="Each file has its own licence (API extmetadata). We keep an SVG only when License is cc0 / pd*, Copyrighted is "
                            "False, AttributionRequired is false and Restrictions is empty (a public-domain crown can be marked "
                            "'insignia'). API etiquette: descriptive User-Agent, one request at a time, maxlag.",
                      status="search + download"),
    "pdvectors": dict(name="Public Domain Vectors", kind="vector", licence="CC0 (site statement)",
                      licence_url="https://publicdomainvectors.org/en/public-domain", site="https://publicdomainvectors.org",
                      quote="Every image on our platform is released under the Public Domain (CC0) license",
                      terms="CC0, but no API and the search pages sit behind a Cloudflare bot check - we never get round a bot check: "
                            "browse it in a browser, save the SVG and Import it.", status="browse only (bot check)"),
    "freesvg": dict(name="FreeSVG", kind="vector", licence="CC0 (except trademarks, logos, brands, recognisable people)",
                    licence_url="https://freesvg.org/pages/terms-and-conditions", site="https://freesvg.org",
                    quote="even for commercial purposes, all without asking permission",
                    terms="CC0, but its API needs a registered login and robots.txt disallows /download/ - browse it in a browser, save "
                          "the SVG and Import it.", status="browse only (robots.txt + login API)"),
    "smithsonian": dict(name="Smithsonian Open Access 3D", kind="relief", licence="CC0-1.0 per media file (checked per model)",
                        licence_url="https://www.si.edu/openaccess/faq", site="https://3d.si.edu",
                        quote="you may use Smithsonian Open Access assets designated as CC0 for commercial purposes",
                        terms="Only media marked CC0 are free for commercial use; never use Smithsonian names or logos. The key-free 3D "
                              "file search has no licence field, so every model is checked against its Open Access record "
                              "(online_media type 3d_voyager, usage.access == CC0) before it is called OK to sell (api.data.gov "
                              "DEMO_KEY, a few models per call).", status="search + download"),
    "polyhaven": dict(name="Poly Haven", kind="relief texture", licence="CC0-1.0", licence_url="https://polyhaven.com/license",
                      site="https://polyhaven.com", quote="Our assets are all licensed as CC0.",
                      terms="CC0 - even in a product you sell, no credit needed. The public API's terms ask for a unique User-Agent and "
                            "that results shown live say where they came from: the window shows 'Powered by Poly Haven'. No scraping - "
                            "API only.", status="search + download"),
    "ambientcg": dict(name="ambientCG", kind="texture", licence="CC0-1.0", licence_url="https://docs.ambientcg.com/license/",
                      site="https://ambientcg.com",
                      quote="All ambientCG assets are provided under the Creative Commons CC0 1.0 Universal License.",
                      terms="CC0, no credit needed; key-free API; the displacement map is inside each download zip.",
                      status="search + download"),
    "sketchfab": dict(name="Sketchfab", kind="relief", licence="per model - we take CC0 and CC-BY only",
                      licence_url="https://sketchfab.com/developers/download-api/guidelines", site="https://sketchfab.com",
                      quote="Downloading models requires users to be authenticated with a Sketchfab account.",
                      terms="Search is open (no token). Downloads need Joe's own Sketchfab sign-in (his API token, pasted by him). "
                            "CC-BY needs the author + Sketchfab credited; the app shows each model's licence, author and link.",
                      status="search; download: Joe to sign in"),
    "thingiverse": dict(name="Thingiverse", kind="relief", licence="per thing", licence_url="https://www.thingiverse.com/legal/api",
                        site="https://www.thingiverse.com",
                        quote="Use robots, spiders, scraping, or other technology to access or use Content",
                        terms="NOT USED: its API terms (rev. Feb 19 2026) prohibit scraping and storing content and its app rules "
                              "forbid redistributing it - a library like this would break them.", status="not used (API terms)"),
    "printables": dict(name="Printables", kind="relief", licence="per model (unverified)", licence_url="https://www.printables.com",
                       site="https://www.printables.com", quote="not found",
                       terms="NOT USED: its terms page is behind a bot check and there is no official API - unverified, so treated "
                             "as no until Joe reads the terms in a browser.", status="not used (unverified)"),
    "usgs": dict(name="USGS 3DEP elevation", kind="terrain", licence="Public domain (U.S. Government work)",
                 licence_url="https://www.usgs.gov/faqs/what-are-terms-uselicensing-map-services-and-data-national-map",
                 site="https://www.usgs.gov/3d-elevation-program", quote="considered to be in the U.S. Public Domain.",
                 terms="No restrictions; a credit is requested (not required) and the USGS logo is never used. Key-free "
                       "3DEPElevation ImageServer exportImage (about 1 m, up to 8000 px).", status="any lat / long box",
                 credit="Map services and data available from U.S. Geological Survey, National Geospatial Program."),
}

NEVER = re.compile(r"(^|[^a-z])(nc|nd|noncommercial|non-commercial|noderiv|no-deriv|noderivatives)([^a-z]|$)", re.I)
DOUBT = re.compile(r"issue|doubt|unclear|disputed|logo|trademark|insignia|unverif|provenance|fair-use|non-free", re.I)
WATCH = re.compile(r"\b(logo|trademark|insignia|coat of arms|coats of arms|coa|arms of|escudo|wappen|blason|stemma|herb|seal of|"
                   r"state seal|great seal|emblem|mascot|disney|marvel|pixar|nfl|nba|mlb|nhl|ncaa|nasa logo|olympic)\b", re.I)


def norm(code):
    s = str(code or "").strip().lower().replace("_", "-").replace(" ", "-")
    s = re.sub(r"^(https?://)?creativecommons\.org/(licenses|publicdomain)/", lambda m: "cc-" if m.group(2) == "licenses" else "", s)
    s = s.strip("/").replace("/", "-")
    return s


def judge(code, title="", tags=()):
    """-> dict(class, ok_to_sell, needs_credit, listed, why). `code` as a site gives it: 'CC0', 'cc0-1.0', 'Public domain', 'pd',
    'CC BY 4.0', 'by', 'by-sa', a creativecommons.org URL ..."""
    s = norm(code)
    if not s:
        return dict(cls="unknown", ok_to_sell=False, needs_credit=False, listed=False, why="no licence given - never guessed")
    if s == "unverified":                                          # the source's own record could not be read yet (rate limit)
        return dict(cls="unverified", ok_to_sell=False, needs_credit=False, listed=True,
                    why="its licence record could not be read yet - not OK to sell until confirmed (Free Library: Re-check)")
    if NEVER.search(s) or "-nc" in s or "-nd" in s:
        return dict(cls="never", ok_to_sell=False, needs_credit=False, listed=False, why=f"{code}: non-commercial or no-derivatives")
    if DOUBT.search(s):                                            # a source's own warning (Openclipart pd_issue, PD-textlogo ...)
        return dict(cls="doubtful", ok_to_sell=False, needs_credit=False, listed=False, why=f"{code}: the source itself doubts it")
    if s in ("cc0", "cc0-1.0", "zero-1.0", "zero", "cc-zero", "pd", "pdm", "public-domain", "publicdomain", "mark-1.0", "pdm-1.0") \
            or s.startswith(("pd-", "public-domain", "cc0", "zero-")) or "u.s.-government" in s or s.startswith("public-domain-("):
        out = dict(cls="free", ok_to_sell=True, needs_credit=False, listed=True, why=f"{code}: public domain / CC0 - no conditions")
    elif re.fullmatch(r"(cc-)?by(-\d(\.\d)?)?(-\w+)?", s) and "sa" not in s.split("-"):
        out = dict(cls="credit", ok_to_sell=True, needs_credit=True, listed=True,
                   why=f"{code}: OK to sell WITH the credit (author, source, licence) - printed on the job's READ FIRST")
    elif re.fullmatch(r"(cc-)?by-sa(-\d(\.\d)?)?(-\w+)?", s):
        out = dict(cls="share-alike", ok_to_sell=False, needs_credit=True, listed=True,
                   why=f"{code}: share-alike reaches what is made from it - not called OK to sell")
    else:
        return dict(cls="unknown", ok_to_sell=False, needs_credit=False, listed=False, why=f"{code}: a licence we do not take")
    words = " ".join([str(title)] + [str(t) for t in tags or ()])
    m = WATCH.search(words)
    if m and out["ok_to_sell"]:
        out.update(ok_to_sell=False, why=f"'{m.group(0)}' in its name: the drawing may be free but the mark or seal it shows can be "
                                         "a trademark or protected by law - check before selling")
    return out


def credit(rec):
    """the credit line for an item: '"Title" by Author (Source, CC BY 4.0) <url>' - CC-BY needs it, the rest get it as a courtesy"""
    if SOURCES.get(rec.get("source"), {}).get("credit"):
        return SOURCES[rec["source"]]["credit"]
    who = rec.get("author") or "unknown author"
    lic = rec.get("licence") or "?"
    return f"\"{rec.get('title') or rec.get('remote_id')}\" by {who} ({SOURCES.get(rec.get('source'), {}).get('name', rec.get('source'))}, " \
           f"{lic}) {rec.get('url') or ''}".strip()


def stamp(rec):
    """fill an item record's licence fields (class, OK to sell, why, credit, checked date) from its licence + title"""
    j = judge(rec.get("licence"), rec.get("title", ""), rec.get("tags", ()))
    rec.update(licence_class=j["cls"], ok_to_sell=j["ok_to_sell"], needs_credit=j["needs_credit"], listed=j["listed"], ok_why=j["why"],
               checked=rec.get("checked") or CHECKED)
    rec["attribution"] = credit(rec)
    return rec
