"""Joe's quick edits to a plan read (one per line, in the Plans to Trim dialog's Fixes box) - applied to the BIM building itself, so
the fix stays with the house:

  scale 1/4                     the plan's scale (1/4 = 1/4" = 1'-0"; 1/8, 3/16, 48, 1:50) - read the sheet again with it
  rename R2 Kitchen             a room's name (also: R2 = Kitchen)
  R3 ceiling 9'                 a room's ceiling height
  skip R4  /  trim R4           no trim in that room / trim it even though it reads as a garage, porch or closet
  D3 width 36                   an opening's width (also height, sill)
  CO1 kind door                 what an opening is: door | window | cased
  delete D3                     remove an opening, room or wall (also: remove)
  add door W5 at 10' width 32   a door / window / cased opening the reader missed (at = its centre along the wall from the wall's
                                start; height / sill optional)
Sizes in feet-inches or the shop's fractions."""
import re

_SIZE = r"([0-9][0-9'\"\-/ .]*)"


def _len(v):
    from ..bim import model as BM
    return BM.length(v.strip())


def scale_of(text):
    """the 'scale ...' line, if any -> its text"""
    for ln in (text or "").splitlines():
        m = re.match(r"\s*scale\s*:?\s*(.+)$", ln, re.I)
        if m:
            return m.group(1).strip()
    return None


def lines(text):
    if isinstance(text, (list, tuple)):
        out = [str(x) for x in text]
    else:
        out = re.split(r"[\n|;]+", str(text or ""))
    return [x.strip() for x in out if x.strip() and not x.strip().startswith("#")]


def apply(b, text):
    """-> [(line, 'done: ...' | 'NOT done: why')]"""
    from ..bim import model as BM
    res = []
    for ln in lines(text):
        try:
            res.append((ln, "done: " + _one(b, ln, BM)))
        except (ValueError, KeyError) as e:
            res.append((ln, f"NOT done: {e}"))
    return res


def _find_any(b, oid):
    for coll in ("rooms", "openings", "walls"):
        for x in b[coll]:
            if x["id"].lower() == oid.lower():
                return coll, x
    raise KeyError(f"no room, opening or wall {oid!r}")


def _one(b, ln, BM):
    s = ln.strip()
    if re.match(r"scale\b", s, re.I):
        return "the scale is used when the plan is read"
    m = re.match(r"(?:rename\s+(\S+)\s+(.+)|(\S+)\s*(?:=|\bname\b)\s*(.+))$", s, re.I)
    if m and (m.group(1) or (m.group(3) and _is_room(b, m.group(3)))):
        rid, name = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        coll, r = _find_any(b, rid)
        if coll != "rooms":
            raise ValueError(f"{rid} is not a room")
        old, r["name"] = r["name"], name.strip()
        return f"{r['id']} {old} -> {r['name']}"
    m = re.match(r"(skip|trim)\s+(\S+)$", s, re.I)
    if m:
        coll, r = _find_any(b, m.group(2))
        if coll != "rooms":
            raise ValueError(f"{m.group(2)} is not a room")
        r["skip"] = m.group(1).lower() == "skip"
        r["trim"] = m.group(1).lower() == "trim"
        return f"{r['id']} {r['name']}: " + ("no trim" if r["skip"] else "trimmed")
    m = re.match(r"(?:delete|remove)\s+(\S+)$", s, re.I)
    if m:
        coll, x = _find_any(b, m.group(1))
        if coll == "walls":
            used = [o["id"] for o in b["openings"] if o["wall"] == x["id"]]
            b["openings"] = [o for o in b["openings"] if o["wall"] != x["id"]]
            if used:
                s_used = f" (and its openings {', '.join(used)})"
            else:
                s_used = ""
        else:
            s_used = ""
        b[coll] = [y for y in b[coll] if y is not x]
        return f"{x['id']} removed{s_used}"
    m = re.match(r"add\s+(door|window|cased(?:\s+opening)?)\s+(\S+)\s+at\s+" + _SIZE + r"\s+width\s+" + _SIZE +
                 r"(?:\s+height\s+" + _SIZE + r")?(?:\s+sill\s+" + _SIZE + r")?$", s, re.I)
    if m:
        kind = m.group(1).lower()
        w = BM.find(b, "walls", m.group(2).upper())
        k = "window" if kind == "window" else "door"
        h = _len(m.group(5)) if m.group(5) else (80.0 if k == "door" else 48.0)
        sill = _len(m.group(6)) if m.group(6) else (32.0 if k == "window" else None)
        pre = {"door": "D", "window": "WN"}[k] if not kind.startswith("cased") else "CO"
        oid = BM._next(b["openings"], pre)
        BM.add_opening(b, w["id"], k, _len(m.group(3)), _len(m.group(4)), h, sill=sill, oid=oid,
                       name="cased opening" if kind.startswith("cased") else None, unit="cased opening" if kind.startswith("cased") else None)
        if kind.startswith("cased"):
            BM.find(b, "openings", oid)["cased"] = True
        return f"{oid} added in {w['id']}"
    m = re.match(r"(\S+)\s+(width|height|sill|ceiling|kind|at)\s+(.+)$", s, re.I)
    if m:
        coll, x = _find_any(b, m.group(1))
        f, v = m.group(2).lower(), m.group(3).strip()
        if f == "ceiling":
            if coll != "rooms":
                raise ValueError(f"{x['id']} is not a room")
            x["ceiling"] = _len(v)
            return f"{x['id']} ceiling {v}"
        if coll != "openings":
            raise ValueError(f"{x['id']} is not a door / window / opening")
        if f == "kind":
            v = v.lower()
            if v.startswith("cased"):
                x["kind"], x["cased"], x["unit"] = "door", True, "cased opening"
                x.setdefault("swing", "in-left")
            elif v in ("door", "window"):
                x["kind"] = v
                x.pop("cased", None)
                if x.get("unit") == "cased opening":
                    x.pop("unit")
                if v == "window":
                    x["sill"] = x.get("sill") or 32.0
                    x.pop("swing", None)
                else:
                    x["sill"] = 0.0
                    x.setdefault("swing", "in-left")
            else:
                raise ValueError("kind: door, window or cased")
            return f"{x['id']} is a {v}"
        x[f] = _len(v)
        return f"{x['id']} {f} {v}"
    raise ValueError("not understood - e.g. 'rename R2 Kitchen', 'D3 width 36', 'skip R4', 'delete WN2', 'add door W5 at 10' width 32', "
                     "'scale 1/4'")


def _is_room(b, rid):
    return any(r["id"].lower() == rid.lower() for r in b["rooms"])
