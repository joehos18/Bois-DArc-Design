"""The parameter sheet: a FreeCAD Spreadsheet with one named (aliased) cell per parameter - column A name, B value, C note.
Aliases are the parameter names, so FreeCAD expressions can use them too (Params.DoorWidth)."""


def create(doc, params, notes=None, name="Params"):
    s = doc.addObject("Spreadsheet::Sheet", name)
    s.Label = "Parameters"
    s.set("A1", "Parameter"); s.set("B1", "Value (in)"); s.set("C1", "Note")
    for i, (k, v) in enumerate(params.items(), start=2):
        s.set(f"A{i}", k); s.set(f"B{i}", repr(float(v))); s.setAlias(f"B{i}", k)
        if notes and k in notes:
            s.set(f"C{i}", "'" + notes[k])
    return s


def read(s):
    """{alias: float} for every aliased cell."""
    out, i = {}, 2
    while True:
        name = s.getContents(f"A{i}")
        if not name:
            return out
        alias = s.getAlias(f"B{i}")
        if alias:
            v = s.get(alias)
            out[alias] = float(getattr(v, "Value", v))
        i += 1


def set_value(s, name, value):
    i = 2
    while True:
        a = s.getContents(f"A{i}")
        if not a:
            raise KeyError(f"no parameter {name!r} on the sheet")
        if s.getAlias(f"B{i}") == name:
            s.set(f"B{i}", repr(float(value)))
            return
        i += 1
