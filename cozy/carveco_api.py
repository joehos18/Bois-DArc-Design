r"""Joe's Carveco relief library in Bois D'Arc Design (10-20: "CarveCo also has a bunch of Clipart and reliefs we need to also incorporate").
605 .rlf reliefs in /path/to/workspace\OneDrive\Documents\Carveco\Reliefs (read in place). Their heights are encrypted in the file, so
the heights come from Carveco's OWN 16-bit TIFF export (run in Carveco's normal UI); cozy/relief/carveco_rlf.py reads the plain
parts (size, depth, outline, preview) and writes our open copies (16-bit heightmap PNG + STL in mm + a size note + a picture) in
/path/to/shop-drive\1 Joes Folder\Cozy Clipart\Carveco, one of the relief library's roots - so they show up in Reliefs / SCULPT /
relief_place like every other relief.

  carveco_catalog   every Carveco relief Joe has, by category: size, depth, exported yet or not
  carveco_convert   Carveco's exports -> Cozy reliefs (only new or changed ones unless force)"""
from .core.api import COMMANDS, UI, Cozy

PANEL = ("Reliefs", None)


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def carveco_catalog(self, query="", category=""):
    """Joe's Carveco reliefs (read in place): name, category, size and depth in inches, exported / needs Carveco export.
    query filters names, category filters the folder"""
    from .relief import carveco_rlf as cr
    q = [w for w in query.lower().split() if w]
    items = [e for e in cr.catalog() if all(w in e["name"].lower() for w in q) and category.lower() in e["category"].lower()]
    cats = {}
    for e in items:
        c = cats.setdefault(e["category"], dict(exported=0, needs_export=0))
        c["exported" if e["state"] == "exported" else "needs_export"] += 1
    return dict(count=len(items), exported=sum(c["exported"] for c in cats.values()), categories=cats, items=items)


def carveco_convert(self, force=False):
    """Carveco's TIFF exports -> Cozy reliefs in open formats in Cozy Clipart\\Carveco (Joe's files only read; the relief
    library sees them next)"""
    from .relief import carveco_rlf as cr, library
    r = cr.convert_all(force=bool(force))
    library._INDEX.clear()                                        # the library reads its roots again
    r["items"] = [dict(name=i["name"], category=i["category"], w_in=round(i["width_mm"] / 25.4, 3), h_in=round(i["height_mm"] / 25.4, 3),
                       depth_in=round(i["depth_mm"] / 25.4, 4), stl=i.get("stl")) for i in r["items"]]
    return r


_attach(carveco_catalog, "read")
_attach(carveco_convert, "shop")
