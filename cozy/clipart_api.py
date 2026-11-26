r"""Joe's purchased Vectric clipart in Bois D'Arc Design (10-20: "We need to figure out how to add these to our CC because I have already paid
for them"). The .v3m models become Cozy reliefs in OPEN formats (16-bit heightmap PNG + STL in mm + a size note) in
/path/to/shop-drive\1 Joes Folder\Cozy Clipart, one of the relief library's roots - so they show up in Reliefs / SCULPT / relief_place like every other relief. The .vclipp files are previews of clips
still in Vectric's online library: VCarve downloads those under Joe's account the first time he uses one; convert again after.

  clipart_catalog   every clip Joe owns, by category: ready (a 3D model is here) or preview only
  clipart_convert   the 3D models -> Cozy reliefs (only new or changed ones unless force)"""
from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("Reliefs", None)


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def clipart_catalog(self, query="", category=""):
    """Joe's Vectric clipart (/path/to/shop-drive\\1 Joes Folder\\Vetric Clipart, read in place): name, category, ready / preview only.
    query filters names, category filters the folder"""
    from .relief import vectric_clipart as vc
    q = [w for w in query.lower().split() if w]
    items = [e for e in vc.catalog() if all(w in e["name"].lower() for w in q) and category.lower() in e["category"].lower()]
    cats = {}
    for e in items:
        c = cats.setdefault(e["category"], dict(ready=0, vectors_2d=0, preview_only=0))
        c["ready" if e["state"] == "ready" else ("vectors_2d" if e["state"].startswith("2D") else "preview_only")] += 1
    return dict(count=len(items), ready=sum(c["ready"] for c in cats.values()), categories=cats, items=items)


def clipart_convert(self, force=False):
    """the clipart's 3D models -> Cozy reliefs in open formats in Cozy Clipart (Joe's files only read; the relief library sees them next)"""
    from .relief import vectric_clipart as vc, library
    r = vc.convert_all(force=bool(force))
    library._INDEX.clear()                                        # the library reads its roots again
    r["items"] = [dict(name=i["name"], category=i["category"], w_in=round(i["width_mm"] / 25.4, 3),
                       h_in=round(i["height_mm"] / 25.4, 3), depth_in=round(i["depth_mm"] / 25.4, 4), stl=i.get("stl")) for i in r["items"]]
    return r


_attach(clipart_catalog, "read")
_attach(clipart_convert, "shop")
