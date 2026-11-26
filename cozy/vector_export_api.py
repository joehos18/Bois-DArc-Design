"""VECTOR EXPORT (Checklist E 10-20, VCarve's File > Export > Selected Vectors to DXF / EPS / AI / PDF): a vector job's artwork - all
of it, or only the objects named - written as EPS, PDF, AI, SVG or DXF in true inches, the blank's lower-left corner at the origin.
The writers are ours (cozy/addins/vector_formats.py, cozy/addins/svg_export.py). A read: nothing in the job changes.

  export_vectors  (read)  doc, out (path without extension, or with one of the formats'), fmt eps | pdf | ai | svg | dxf, objects?"""
import os

from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("Gadgets", None)
FORMATS = ("eps", "pdf", "ai", "svg", "dxf")


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


@read
def export_vectors(self, doc, out, fmt="eps", objects=None):
    """a vector job's objects (all, or `objects` = [ids]) as EPS / PDF / AI / SVG / DXF, true inches; out = the file (its extension or
    fmt decides the format). Never to a removable drive."""
    from .addins import svg_export as SV
    from .addins import vector_formats as VF
    base, ext = os.path.splitext(out)
    fmt = (ext[1:] if ext[1:].lower() in FORMATS else fmt or "eps").lower()
    if fmt not in FORMATS:
        raise ValueError(f"fmt {fmt}: eps | pdf | ai | svg | dxf")
    if not ext[1:].lower() in FORMATS:
        base = out
    if os.path.splitdrive(os.path.abspath(base))[0].upper() == "D:":
        raise ValueError("D: is the REMOVABLE_USB_DRIVE: export to a folder on this machine or River")
    r = self.store.recipe(doc)
    if r.get("kind") != "vector_job":
        raise ValueError(f"{doc} is not a vector job")
    items, w, h = SV.vector_job_items(self, doc)
    if objects:
        want = {str(o) for o in (objects if isinstance(objects, (list, tuple)) else str(objects).split(","))}
        want = {o.strip() for o in want if o.strip()}
        missing = want - {it["name"] for it in items}
        if missing:
            raise ValueError(f"no object(s) {', '.join(sorted(missing))} in {doc}")
        items = [it for it in items if it["name"] in want]
    if not items:
        raise ValueError(f"{doc}: nothing to export")
    path = VF.write(base, items, w, h, fmt, title=f"{doc} - Bois D'Arc Design")
    return dict(file=path, format=fmt, objects=sorted({it["name"] for it in items}), shapes=len(items), size_in=[w, h])


_attach(export_vectors)
