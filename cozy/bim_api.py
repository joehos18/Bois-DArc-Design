"""Bois D'Arc Design BIM commands (10-20, Joe: "You might want to go get a BIM tool and incorporate that into CC" - for his OWN house).
They attach to the one Cozy API like every command; the window's BIM workspace calls them (cozycad-sc: engine/src/cmd/cozy_bim.rs).

A building is an engine document whose recipe is the BIM model (cozy/bim/model.py, kind "bim"). Writes make a new version of it
(the store keeps them all); reads change nothing. Nothing here reaches the Masso or the REMOVABLE_USB_DRIVE.

  bim_new / bim_proof               a building (empty, a box of walls, or the 12' x 14' proof house)
  bim_level / bim_wall / bim_box / bim_opening / bim_floor / bim_roof / bim_stairs / bim_room / bim_builtin / bim_remove / bim_set
  bim_state                         the recipe, rooms with areas, built-in checks, the problems list
  bim_frame / bim_lumber_list       the wall framing (members, layout marks, notes) + what to buy, priced (bim_quote)
  bim_clearance                     the built-ins' clearance checks
  bim_schedules                     door / window / room / material schedules -> CSV + PDF
  bim_views                         plan / elevations / section -> SVG / PDF / PNG / line JSON
  bim_ifc_save / bim_ifc_open / bim_ifc_round_trip     IFC4 exchange with architects and builders
  bim_script                        SolidCraft commands: the window builds the house from them
  bim_builtin_jobs                  a built-in -> its Cabinet Maker design + routed-door jobs in the shop"""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import copy
import datetime
import os

from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("BIM", None)


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _today():
    return _RD.job_date()


def _load(self, doc):
    if not self.store.exists(doc):
        raise ValueError(f"no building {doc!r} yet - make one (BIM > New Building, bim_new / bim_proof) or open an IFC (bim_ifc_open)")
    r = self.store.recipe(doc)
    if r.get("kind") != "bim":
        raise ValueError(f"{doc} is not a building (BIM) document - make one with bim_new or bim_proof")
    return r


def _save(self, doc, b, why):
    from .bim import model as M
    v, h, new = self.store.save_recipe(doc, b)
    self._shoplog(why, dict(doc=doc))
    return dict(doc=doc, version=v, changed=new, summary=M.summary(b))


def _out(self, doc, out_dir, what):
    d = out_dir or self.store.p(doc, "bim", what)
    os.makedirs(d, exist_ok=True)
    return d


def _pt(v, what):
    if isinstance(v, str):
        parts = [p for p in v.replace(";", ",").split(",")]
        if len(parts) != 2:
            raise ValueError(f"{what}: x, y (feet-inches ok: 14', 6'-6\")")
        return [parts[0].strip(), parts[1].strip()]
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ValueError(f"{what}: [x, y]")
    return list(v)


# ================================================================================ make + edit

def bim_new(self, name, width=None, depth=None, wall_type="ext_2x6", wall_height=None, floor="framed_2x10", replace=False):
    """a NEW building `name`; with width x depth (feet-inches ok: 14', 12') also its four outside walls (to the outside of the studs)
    and a floor"""
    from .bim import model as M
    if self.store.exists(name) and not replace:
        raise ValueError(f"{name} already exists - pick another name or replace=true")
    b = M.new_building(name, wall_height=M.length(wall_height) if wall_height not in (None, "") else M.STD_WALL_HEIGHT)
    if width not in (None, "") and depth not in (None, ""):
        M.add_rect_walls(b, 0, 0, width, depth, wall_type)
        if floor and floor != "none":
            M.add_floor(b, ftype=floor)
    return _save(self, name, b, "bim_new")


_attach(bim_new, "shop")


def bim_proof(self, name="BIM Proof House", builtins=True, replace=True):
    """the proof house: one room 12' x 14', a 3'-0" x 6'-8" door, a 2'-6" x 3'-0" window, a 6/12 gable roof, 2x6 walls, the vanity"""
    from .bim import proof
    if self.store.exists(name) and not replace:
        raise ValueError(f"{name} already exists")
    b = proof.proof_house(name, builtins=builtins)
    return _save(self, name, b, "bim_proof")


_attach(bim_proof, "shop")


def bim_level(self, doc, name=None, elevation=None, height=None):
    """another level (storey): its subfloor elevation (default: on top of the one below + a 2x10 floor) and floor-to-floor height"""
    from .bim import model as M
    b = _load(self, doc)
    lid = M.add_level(b, name=name, elevation=elevation, height=height if height not in (None, "") else M.STD_WALL_HEIGHT)
    return dict(_save(self, doc, b, "bim_level"), id=lid)


_attach(bim_level, "shop")


def bim_wall(self, doc, start, end, type="ext_2x6", level=None, height=None, line=None, bearing=None):
    """a wall from start to end (x, y; feet-inches ok) - outside walls run counter-clockwise on the outside face of the studs;
    partitions (int_2x4 / int_2x6) on their centre line"""
    from .bim import model as M
    b = _load(self, doc)
    wid = M.add_wall(b, _pt(start, "start"), _pt(end, "end"), type, level, height, line, bearing=bearing)
    return dict(_save(self, doc, b, "bim_wall"), id=wid)


_attach(bim_wall, "shop")


def bim_box(self, doc, x0=0, y0=0, x1="14'", y1="12'", type="ext_2x6", level=None, height=None):
    """four outside walls round a rectangle (outside of the studs), counter-clockwise: front, right, back, left"""
    from .bim import model as M
    b = _load(self, doc)
    ids = M.add_rect_walls(b, x0, y0, x1, y1, type, level, height)
    return dict(_save(self, doc, b, "bim_box"), ids=ids)


_attach(bim_box, "shop")


def bim_opening(self, doc, wall, kind="door", at=None, width=None, height=None, sill=None, swing=None, name=None):
    """a door or window in a wall: `at` = its centre along the wall from the wall's start; width x height = the UNIT
    (door 3'-0" x 6'-8", window 2'-6" x 3'-0"); window sill above the floor; door swing in-left | in-right | out-left | out-right"""
    from .bim import model as M
    b = _load(self, doc)
    w = M.find(b, "walls", wall)
    if at in (None, ""):
        at = M.frame(b, w)["L"] / 2
    width = width if width not in (None, "") else (36 if kind == "door" else 30)
    height = height if height not in (None, "") else (80 if kind == "door" else 36)
    before = set(M.validate(b))
    oid = M.add_opening(b, wall, kind, at, width, height, sill=sill if sill not in (None, "") else None, swing=swing or None, name=name)
    probs = [p for p in M.validate(b) if p not in before]
    if probs:
        raise ValueError("; ".join(probs))
    return dict(_save(self, doc, b, "bim_opening"), id=oid)


_attach(bim_opening, "shop")


def bim_floor(self, doc, level=None, type="framed_2x10"):
    """a floor under a level: framed_2x10 (3/4 T&G subfloor on 2x10 joists) or slab_4"""
    from .bim import model as M
    b = _load(self, doc)
    fid = M.add_floor(b, level, type)
    return dict(_save(self, doc, b, "bim_floor"), id=fid)


_attach(bim_floor, "shop")


def bim_roof(self, doc, kind="gable", pitch=6, overhang=12, rake=None, ridge=None, type="rafter_2x6", level=None, heel=0, replace=True):
    """the roof over a level's outside walls: gable | hip | shed, pitch in 12, eave overhang, rake (gable-end) overhang, ridge
    along x | y (default: the long way); replace=true swaps the level's roof"""
    from .bim import model as M
    b = _load(self, doc)
    L = M.level(b, level)
    if replace:
        b["roofs"] = [r for r in b["roofs"] if r["level"] != L["id"]]
    rid = M.add_roof(b, kind, float(pitch), overhang, rake, ridge or None, type, L["id"], heel)
    return dict(_save(self, doc, b, "bim_roof"), id=rid, ridge_height=round(M.ridge_height(b, M.find(b, "roofs", rid)), 4))


_attach(bim_roof, "shop")


def bim_stairs(self, doc, start, direction="0, 1", width=36, level=None, to=None, rise=None, name=None):
    """stairs from `start` (the foot of the first riser, its centre) going `direction`, to a level or a total rise - the risers and
    treads worked out to IRC R311.7 (7-3/4 max riser, 10 min tread, 36 wide)"""
    from .bim import model as M
    b = _load(self, doc)
    d = _pt(direction, "direction")
    sid = M.add_stairs(b, _pt(start, "start"), (float(d[0]), float(d[1])), width, level, to or None,
                       M.length(rise) if rise not in (None, "") else None, name=name)
    return dict(_save(self, doc, b, "bim_stairs"), id=sid, stairs=M.find(b, "stairs", sid))


_attach(bim_stairs, "shop")


def bim_room(self, doc, name, seed=None, level=None, finish=None):
    """a room: any point inside its walls (x, y); its area comes from the inside faces of the drywall"""
    from .bim import model as M
    b = _load(self, doc)
    if seed in (None, ""):
        x0, y0, x1, y1 = M.footprint(b, M.level(b, level)["id"])
        seed = [(x0 + x1) / 2, (y0 + y1) / 2]
    rid = M.add_room(b, name, seed=_pt(seed, "seed"), lev=level, finish=finish)
    info = M.room_info(b, M.find(b, "rooms", rid))
    return dict(_save(self, doc, b, "bim_room"), id=rid, area_ft2=info["area_ft2"])


_attach(bim_room, "shop")


def bim_builtin(self, doc, kind="vanity", wall=None, room=None, at=None, from_corner=None, side="start", w=None, h=None, d=None, elev=None,
                name=None, cab_kind=None, material="pine", doors="auto"):
    """a built-in against a wall's inside face: vanity | hutch | cabinet | toilet (a fixture, for the clearances); centred at `at`
    along the wall, or `from_corner` from the room corner at the wall's start | end -> placed + its clearance checks"""
    from .bim import builtins as BI
    from .bim import model as M
    b = _load(self, doc)
    if not wall:
        raise ValueError("which wall? (W1 ..)")
    if room in (None, "") and b["rooms"]:
        room = b["rooms"][0]["id"]
    bid = BI.add_builtin(b, kind, wall, room or None, at=at if at not in (None, "") else None,
                         from_corner=from_corner if from_corner not in (None, "") else None, side=side, w=w if w not in (None, "") else None,
                         h=h if h not in (None, "") else None, d=d if d not in (None, "") else None, elev=elev if elev not in (None, "") else None,
                         name=name, cab_kind=cab_kind or None, material=material, doors=doors)
    from .addins_a_api import _solid_only
    _solid_only(self, material)                       # solid wood only - never ply or MDF in the shop's built-ins
    it = M.find(b, "builtins", bid)
    return dict(_save(self, doc, b, "bim_builtin"), id=bid, builtin=BI.summary(b, it))


_attach(bim_builtin, "shop")


def bim_remove(self, doc, what, id):
    """take one thing out: what = wall | opening | floor | roof | stairs | room | builtin | level (a wall takes its openings and
    built-ins with it)"""
    from .bim import model as M
    b = _load(self, doc)
    coll = {"wall": "walls", "opening": "openings", "floor": "floors", "roof": "roofs", "stairs": "stairs", "room": "rooms",
            "builtin": "builtins", "level": "levels"}.get(what)
    if not coll:
        raise ValueError("what: wall, opening, floor, roof, stairs, room, builtin or level")
    if coll == "levels" and len(b["levels"]) == 1:
        raise ValueError("a building keeps at least one level")
    M.remove(b, coll, id)
    return dict(_save(self, doc, b, "bim_remove"), removed=id)


_attach(bim_remove, "shop")

_SETTABLE = {"walls": {"type", "height", "start", "end", "bearing", "line"}, "openings": {"at", "width", "height", "sill", "swing", "name"},
             "roofs": {"kind", "pitch", "overhang", "rake", "ridge", "type", "heel"}, "rooms": {"name", "finish", "seed"},
             "builtins": {"at", "w", "h", "d", "elev", "name", "material", "doors"}, "levels": {"name", "elevation", "height"},
             "floors": {"type"}, "stairs": {"width", "name"}, "framing": {"spacing", "roof_spacing", "double_top"}}
_LENGTHS = {"height", "at", "width", "sill", "overhang", "rake", "heel", "w", "h", "d", "elev", "elevation"}


def bim_set(self, doc, what, id=None, field=None, value=None):
    """change one value: what = wall | opening | roof | room | builtin | level | floor | stairs | framing (id not needed),
    e.g. opening D1 width 2'-8\", roof R1 pitch 8, framing spacing 24"""
    from .bim import model as M
    b = _load(self, doc)
    coll = {"wall": "walls", "opening": "openings", "roof": "roofs", "room": "rooms", "builtin": "builtins", "level": "levels",
            "floor": "floors", "stairs": "stairs", "framing": "framing"}.get(what)
    if not coll or field not in _SETTABLE[coll]:
        raise ValueError(f"{what}.{field}: settable are " + "; ".join(f"{k}: {', '.join(sorted(v))}" for k, v in _SETTABLE.items()))
    before = copy.deepcopy(b)
    it = b["framing"] if coll == "framing" else M.find(b, coll, id)
    if field in ("start", "end", "seed"):
        value = [M.length(v) for v in _pt(value, field)]
    elif field in _LENGTHS:
        value = M.length(value)
    elif field in ("pitch", "spacing", "roof_spacing"):
        value = float(value)
    elif field in ("bearing", "double_top"):
        value = str(value).lower() in ("1", "true", "yes", "on")
    it[field] = value
    if coll == "stairs":
        it.update(M.stair_calc(it["rise"], it["width"]))
    if coll == "framing" and field in ("spacing", "roof_spacing") and value not in (12.0, 16.0, 19.2, 24.0):
        raise ValueError(f"{field.replace('_', ' ')}: 12, 16, 19.2 or 24 in on centre")
    probs = M.validate(b)
    old = set(M.validate(before))
    new = [p for p in probs if p not in old]
    if new:
        raise ValueError("; ".join(new))
    return _save(self, doc, b, "bim_set")


_attach(bim_set, "shop")


# ================================================================================ read

@read
def bim_state(self, doc):
    """the building: its recipe, rooms with areas, the built-ins' checks, framing settings and what is wrong (problems)"""
    from .bim import builtins as BI
    from .bim import model as M
    b = _load(self, doc)
    rooms = []
    for r in b["rooms"]:
        try:
            rooms.append(M.room_info(b, r))
        except ValueError as e:
            rooms.append(dict(id=r["id"], name=r["name"], error=str(e)))
    roofs = [dict(r, ridge_height=round(M.ridge_height(b, r), 4)) for r in b["roofs"]]
    return dict(doc=doc, recipe=b, summary=M.summary(b), rooms=rooms, roofs=roofs, builtins=[BI.summary(b, it) for it in b["builtins"]],
                types=dict(walls={k: v["name"] for k, v in b["wall_types"].items()}, floors={k: v["name"] for k, v in b["floor_types"].items()},
                           roofs={k: v["name"] for k, v in b["roof_types"].items()}))


_attach(bim_state)


@read
def bim_documents(self):
    """every building (BIM document) in the store"""
    out = []
    for d in self.store.documents():
        try:
            r = self.store.recipe(d)
        except Exception:                                                     # noqa: BLE001 - an unreadable folder is not a building
            continue
        if r.get("kind") == "bim":
            out.append(dict(doc=d, name=r.get("name", d), walls=len(r.get("walls", [])), rooms=len(r.get("rooms", []))))
    return dict(buildings=out)


_attach(bim_documents)


@read
def bim_frame(self, doc, spacing=None, members=False):
    """the wall framing: per wall its lumber, bearing or not, stud count and the LAYOUT MARKS (from the wall's start); every
    member when members=true; the notes (header sizes, what Joe confirms)"""
    from .bim import framing as FR
    b = _load(self, doc)
    fr = FR.frame_building(b, spacing=float(spacing) if spacing not in (None, "") else None)
    out = dict(doc=doc, walls=fr["walls"], notes=fr["notes"], spacing=fr["spacing"], count=len(fr["members"]),
               by_role=_count(fr["members"], "role"))
    if members:
        out["members"] = FR.members_without_prisms(fr)
    return out


_attach(bim_frame)


def _count(ms, key):
    import collections
    return dict(collections.Counter(m[key] for m in ms))


@read
def bim_lumber_list(self, doc, spacing=None, out_dir=None, csv=False):
    """the framing LUMBER LIST: what to buy (2x4 / 2x6 / 2x10 by stock length, precut studs), counts, board feet, dollars from
    shopdata/framing_lumber.json (seed prices until Joe confirms), the cut list and the stick-by-stick packing; csv=true writes it"""
    from .bim import framing as FR
    from .bim import lumber as LB
    b = _load(self, doc)
    fr = FR.frame_building(b, spacing=float(spacing) if spacing not in (None, "") else None)
    ll = LB.lumber_list(fr["members"])
    out = dict(doc=doc, sentence=LB.sentence(ll), **{k: v for k, v in ll.items() if k != "sticks"}, sticks=len(ll["sticks"]))
    if csv:
        d = _out(self, doc, out_dir, "lumber")
        out["csv"] = LB.write_csv(ll, os.path.join(d, f"{_today()} {b['name']} Framing Lumber List.csv"))
    return out


_attach(bim_lumber_list)


@read
def bim_quote(self, doc, spacing=None):
    """the house's materials priced: the framing lumber (bought sticks with the waste extra) - sheet goods are on the material
    schedule (counts; prices not set yet)"""
    from .bim import framing as FR
    from .bim import lumber as LB
    b = _load(self, doc)
    ll = LB.lumber_list(FR.frame_building(b, spacing=float(spacing) if spacing not in (None, "") else None)["members"])
    return dict(doc=doc, framing_lumber=ll["buy_cost"], framing_lumber_no_extra=ll["cost"], sticks=ll["buy_sticks"], board_feet=ll["board_feet"],
                prices_confirmed=ll["prices_confirmed"], sentence=LB.sentence(ll))


_attach(bim_quote)


@read
def bim_clearance(self, doc, id=None):
    """the built-ins' clearance checks (fits the wall, windows, door swings, room in front, toilet side room, overlaps)"""
    from .bim import builtins as BI
    from .bim import model as M
    b = _load(self, doc)
    items = [M.find(b, "builtins", id)] if id else b["builtins"]
    rows = [c for it in items for c in BI.check(b, it)]
    return dict(doc=doc, checks=rows, ok=all(c["ok"] for c in rows), problems=[f"{c['name']}: {c['check']} - {c['value']} (need {c['need']})"
                                                                               for c in rows if not c["ok"]])


_attach(bim_clearance)


@read
def bim_script(self, doc, framed=False, detail=False):
    """the building as SolidCraft commands (every element a named body, coloured, grouped) - the window's BIM workspace builds it;
    framed=true puts the framing members in place of the stud layers; detail=true brings the built-ins in as the Cabinet Maker's parts"""
    from .bim import script as SC
    b = _load(self, doc)
    out = SC.commands(b, framed=_flag(framed), detail=_flag(detail), doc=doc)
    out["doc"] = doc
    return out


_attach(bim_script)


def _flag(v):
    return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")


# ================================================================================ files: schedules, views, IFC

@read
def bim_schedules(self, doc, out_dir=None):
    """door, window, room and material schedules -> CSV each + one PDF"""
    from .bim import schedules as SCH
    b = _load(self, doc)
    return dict(doc=doc, **SCH.all_schedules(b, _out(self, doc, out_dir, "schedules")))


_attach(bim_schedules)


@read
def bim_views(self, doc, out_dir=None, which="all", level=None, framed=False, side="front", axis="x", at=None):
    """drawings of a level: plan, elevation (front | back | left | right), section (axis x | y, at) or all (plan + 4 elevations + a
    section + one PDF sheet) -> SVG / PDF / PNG + line JSON"""
    from .bim import views as V
    b = _load(self, doc)
    d = _out(self, doc, out_dir, "views")
    fr = _flag(framed)
    if which == "plan":
        return dict(doc=doc, plan=V.plan(b, level=level, out_dir=d, framed=fr))
    if which == "elevation":
        return dict(doc=doc, elevation=V.elevation(b, side, out_dir=d))
    if which == "section":
        from .bim import model as M
        return dict(doc=doc, section=V.section(b, out_dir=d, axis=axis, at=M.length(at) if at not in (None, "") else None, level=level, framed=fr))
    if which != "all":
        raise ValueError("which: plan, elevation, section or all")
    return dict(doc=doc, sheet=V.sheet(b, d))


_attach(bim_views)


@read
def bim_ifc_save(self, doc, path=None, framed=False):
    """the building as an IFC4 file for architects / builders (walls with their layers, doors, windows, slabs, roof, stairs, spaces,
    built-ins; our recipe rides along so Bois D'Arc Design opens it back exactly)"""
    from .bim import ifc as IFC
    b = _load(self, doc)
    if not path:
        path = os.path.join(_out(self, doc, None, "ifc"), f"{_today()} {b['name']}.ifc")
    if not str(path).lower().endswith(".ifc"):
        raise ValueError("an IFC file ends in .ifc")
    return dict(doc=doc, **IFC.save(b, path, framed=_flag(framed)))


_attach(bim_ifc_save)


def bim_ifc_open(self, path, name=None, replace=False):
    """an IFC file (ours or an architect's) -> a building document: ours come back exactly; others as walls / doors / windows /
    rooms / slabs / roof read from standard IFC (what could not be read is listed)"""
    from .bim import ifc as IFC
    from .bim import model as M
    b = IFC.open(path)
    nm = name or b.get("name") or os.path.splitext(os.path.basename(path))[0]
    if self.store.exists(nm) and not replace:
        raise ValueError(f"{nm} already exists - give a new name or replace=true")
    b["name"] = nm
    out = _save(self, nm, b, "bim_ifc_open")
    out["notes"] = b.get("ifc_import_notes", [])
    out["problems"] = M.validate(b)
    return out


_attach(bim_ifc_open, "shop")


def bim_revit_open(self, path, name=None, replace=False):
    """a Revit project (.rvt) -> a building, without Revit: rvt-rs (Apache-2.0) writes IFC4, our IFC reader builds the building;
    the answer lists what rvt-rs approximated or left out (check those against the drawings). Old / unreadable files say to ask the
    architect for an IFC export instead"""
    from collections import Counter
    from .bim import model as M
    from .bim import revit as RV
    nm = name or os.path.splitext(os.path.basename(str(path)))[0]
    nm = "".join(ch for ch in nm if ch.isalnum() or ch in " _-").strip() or "Revit Building"
    if self.store.exists(nm) and not replace:
        raise ValueError(f"{nm} already exists - give a new name or replace=true")
    folder = self.store.p(nm, "revit")
    os.makedirs(folder, exist_ok=True)
    b = RV.open_revit(str(path), os.path.join(folder, f"{_today()} {nm} from Revit.ifc"))
    b["name"] = nm
    out = _save(self, nm, b, "bim_revit_open")
    groups = Counter(n.split(": ", 1)[-1] for n in b.get("ifc_import_notes", []))
    read_notes = [f"{k} ({v}x)" if v > 1 else k for k, v in groups.most_common(12)]
    out.update(doc=nm, report=b["revit_import"], notes=b["revit_import"]["lines"] + ["IFC reader: " + n for n in read_notes],
               problems=M.validate(b)[:40], ifc=b["revit_import"]["ifc"])
    return out


_attach(bim_revit_open, "shop")


@read
def bim_ifc_round_trip(self, doc, out_dir=None, freecad=False):
    """the IFC round trip, proven: save -> open (with our data, and again reading only standard IFC) -> the same building;
    freecad=true also has FreeCAD 1.1's own BIM importer (NativeIFC, its own Python) open the file as an independent reader"""
    from .bim import ifc as IFC
    b = _load(self, doc)
    out = dict(doc=doc, **IFC.round_trip(b, _out(self, doc, out_dir, "ifc")))
    if _flag(freecad):
        chk = IFC.freecad_check(out["path"], b)
        out["second_reader"] = chk
        out["ok"] = bool(out["ok"] and chk.get("ok", False))
    return out


_attach(bim_ifc_round_trip)


# ================================================================================ built-ins -> the shop

def bim_builtin_jobs(self, doc, id, layout=False, doors=True, date=None):
    """a built-in -> the shop: its Cabinet Maker design (+ flat layout jobs when layout=true) and its routed one-piece doors' CNC job"""
    from .bim import builtins as BI
    from .bim import model as M
    b = _load(self, doc)
    it = M.find(b, "builtins", id)
    if it["kind"] == "toilet":
        raise ValueError("a toilet is a fixture - nothing to make")
    base = f"{b['name']} {it['name']}"
    name, k = base, 2
    while self.store.exists(name) or self.store.exists(f"{name} Doors Board 1"):       # made before: the next number, never over it
        name, k = f"{base} {k}", k + 1
    p = it.get("params", {})
    out = dict(doc=doc, builtin=id)
    out["cabinet"] = self.cabinet_make(name, it["w"], BI.cab_height(it), it["d"], kind=it.get("cab_kind") or "base", t=p.get("t", 0.75),
                                       material=it.get("material", "pine"), layout=bool(layout), date=date)
    order = BI.door_orders(b, it)
    if doors and order:
        out["door_order"] = order
        out["doors"] = self.routed_doors(f"{name} Doors", order, material=it.get("material", "pine"), profile=it.get("door_profile", "shaker"),
                                         date=date)
    return out


_attach(bim_builtin_jobs, "shop")
