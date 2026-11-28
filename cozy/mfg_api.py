"""Bois D'Arc Design MANUFACTURE workspace (10-19): the engine side of the window's own CAM screens - setup dialog, operation dialogs,
toolpaths drawn in 3D, the simulated wood with a scrub slider, Generate, Publish. Nothing new is decided here: the setups, the
decision helper and its Why lines, the lights, generation (own audit + CozyCheck) and publishing are the M3 vector workspace
(cozy/vector/workspace.py) - these commands only give the window what it needs to SHOW and EDIT them:

  mfg_state      one read for the window: the job (blank, placement, hold-down, objects, ops, Joe's overrides) + its setups / programs
                 with lights + the Do-It-All bed (dog grid, mag-lock pockets)
  mfg_setup      create or change a job's blank, placement on the bed and hold-down (screws, clamps, VacuDogs, mag locks) - or a rotary blank
  mfg_geometry   put the vectors picked in the design (sketch profiles, faces, edges) into the job under an id (replacing keeps its ops)
  mfg_op         add an operation, or change one's own inputs (geometry, face, label ...), keeping Joe's overrides
  mfg_set        Joe's value for one field (it wins, the op goes yellow until generated) - or None to give the field back to the helper
  mfg_toolpaths  every generated program's moves (rapids / cuts) in G54 inches, for the 3D view
  mfg_wood       the simulated wood after a program (CozyCheck's own heightfield, carried through the setup), downsampled

Same rules as every command: reads change nothing; writes need the document locked by the caller and are logged; never the REMOVABLE_USB_DRIVE
or the Masso (publishing stays vector_publish -> cozy.publish, which refuses removable drives)."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import glob
import math
import os

from .core.api import COMMANDS, UI, Cozy, read, write

PANEL = ("Manufacture", None)        # the window's MANUFACTURE workspace; no FreeCAD workbench panel
HOLDDOWNS = ("screws", "clamps", "vacudogs", "maglocks")


def _attach(fn):
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _recipe_or_none(self, doc):
    return self.store.recipe(doc) if self.store.exists(doc) else None


# ------------------------------------------------------------------------------------------------ hold-down -> keep-outs
def _or_in(v, default):
    """a shop length, or the default when none was typed. 0 still means 'use the default' (a missing head)."""
    if v in (None, "") or v == 0:
        return default
    from .units import parse
    return parse(v)


def _pts(points):
    from .units import parse
    return [[parse(a), parse(b)] for a, b in points]


def holddown_keepouts(kind, stock, bed, points=None, r=None):
    """(points in blank coordinates, CozyCheck keep-outs in G54) for a hold-down on a blank placed on the bed.
    screws / clamps sit ON the blank (nothing may cut there at all: floor 0); VacuDogs and mag locks sit UNDER it (only a cut
    through the blank into them is refused: floor = the blank's bottom)."""
    w, h, t, x, y = (float(stock[k]) for k in ("w", "h", "t", "x", "y"))
    keep, pts = [], []
    if kind == "screws":
        pts = _pts(points) if points else [[0.5, 0.5], [w - 0.5, 0.5], [0.5, h - 0.5], [w - 0.5, h - 0.5]]
        rr = _or_in(r, 0.25)
        keep = [dict(type="circle", name=f"screw {i + 1}", x=x + a, y=y + b, r=rr, floor=0.0) for i, (a, b) in enumerate(pts)]
    elif kind == "clamps":                                       # toe clamps on the back edge and the right end (the fences take the rest)
        pts = _pts(points) if points else [[w / 4.0, h], [3 * w / 4.0, h], [w, h / 2.0]]
        rr = _or_in(r, 0.75)
        keep = [dict(type="circle", name=f"clamp {i + 1}", x=x + a, y=y + b, r=rr, floor=0.0) for i, (a, b) in enumerate(pts)]
    elif kind == "vacudogs":                                     # a VacuDog on every dog hole whose 2.5 in seal sits wholly under the blank
        s = float(bed.get("vacudog_seal_in", 2.5)) / 2.0
        # TASK_012: points (blank coordinates) = ONLY those dog holes get a VacuDog - a tiled job drills its 20 mm registration holes
        # THROUGH the board over two dog holes, which must stay empty for the bit and then for the pins. Every point must be a dog hole
        # under the blank (refused, not moved, otherwise). No points: every dog hole under the blank, as before.
        want = _pts(points) if points else None
        if want is not None:
            fits = [(round(dx - x, 4), round(dy - y, 4)) for dx, dy in bed.get("dog_holes", [])
                    if x + s <= dx <= x + w - s and y + s <= dy <= y + h - s]
            bad = [p for p in want if not any(abs(p[0] - a) < 0.01 and abs(p[1] - b) < 0.01 for a, b in fits)]
            if bad:
                raise ValueError(f"VacuDog point(s) {bad} are not dog holes under this blank (each needs its 2.5 in seal wholly under the "
                                 f"wood); the ones that are: {[list(f) for f in fits]}")
        for i, (dx, dy) in enumerate(bed.get("dog_holes", [])):
            if want is not None and not any(abs(dx - x - a) < 0.01 and abs(dy - y - b) < 0.01 for a, b in want):
                continue
            if x + s <= dx <= x + w - s and y + s <= dy <= y + h - s:
                pts.append([round(dx - x, 4), round(dy - y, 4)])
                keep.append(dict(type="rect", name=f"VacuDog {len(pts)}", rect=[dx - s, dy - s, dx + s, dy + s], floor=-t))
        if not pts:
            raise ValueError("no VacuDog fits under this blank (each needs its 2.5 in seal wholly under the wood) - move or grow the blank")
    elif kind == "maglocks":                                     # the flush mag locks in their pockets under the blank
        for i, (a0, b0, a1, b1) in enumerate(bed.get("mag_pockets", [])):
            if a1 > x and a0 < x + w and b1 > y and b0 < y + h:
                pts.append([round((a0 + a1) / 2 - x, 4), round((b0 + b1) / 2 - y, 4)])
                keep.append(dict(type="rect", name=f"mag lock {len(pts)}", rect=[a0, b0, a1, b1], floor=-t))
        if not pts:
            raise ValueError("the blank covers none of the 4 mag locks - place it over one (the bed picture shows them)")
    else:
        raise ValueError(f"hold-down: one of {HOLDDOWNS}")
    return pts, keep


def mfg_setup(self, doc, w=None, h=None, t=None, material="pine", x=2.0, y=2.0, holddown="screws", points=None, r=None, rotary=None,
              date=None, part=None, machine=None):
    """create or change the MANUFACTURE setup of a job: the blank w x h x t (inches or fractions), its front-left corner x, y off the
    fences (G54 = the front-left FENCE corner, Z0 = the blank top), the hold-down (screws | clamps | vacudogs | maglocks; points in
    blank coordinates, default the shop's places) - or rotary={dia, length} for a round blank on the Revolution. An existing job keeps
    its objects and ops (their programs go yellow: the stock changed).
    part = the body the window set it up from ({label, size [w, h, t], res, tops}, its top view): a flat board is its own blank (w, h,
    t left out = its box, screws in its corners, as before); a carved / freeform part gets a blank of its box + 2 in all round and
    1/16 above and below (or the w, h, t typed), sits in its middle, and no screw or clamp goes in or near it - one too near is moved
    into the waste, and with no safe spot the setup is refused (Sawyer's L14 #168, 10-23). Answers part.at: where the part's box
    sits in the blank (its front-left bottom corner, inches)."""
    from .nest import bed as BED
    from .units import parse
    from .vector import holddown_safety as HS
    from .vector import job as J

    rec = _recipe_or_none(self, doc)
    if rec is not None and not J.is_vector_job(rec):
        raise ValueError(f"{doc} is a {rec.get('kind', 'design')} document, not a vector job - Manufacture uses its own CAM tree for it")
    before = self._hashes(doc) if rec is not None else None
    P = part_rec = None
    if rotary:
        dia_in, square = rotary["dia"], None
        if isinstance(dia_in, str) and dia_in.strip().lower().startswith("sq"):   # SQUARE stock (checklist D 10-20): turned round from its corners
            square = float(parse(dia_in.strip()[2:].strip()))
            from .vector import rotary as _RW
            dia_in = _RW.square_dia(square)                                             # the swing of its corners (the diagonal), up to 1/64
        nr = J.new_rotary_recipe(doc, parse(dia_in) if isinstance(dia_in, str) else float(dia_in), parse(rotary["length"]), material)
        if square:
            nr["rotary"]["square"] = square
    else:
        if part is not None:                                     # Sawyer's L14 #168 (10-23): set up from a body - a board, or a carved part
            P = HS.read_part(part)
            typed = not (w is None and h is None and t is None)
            if typed and (w is None or h is None or t is None):
                raise ValueError("type the whole blank round the part: w, h and t (or none of them for the part + 2 in all round)")
            if not typed and HS.is_board(P, _or_in(r, HS.ON_TOP.get(holddown, 0.25))):
                w, h, t = P["size"]                              # a flat board is its own blank: the setup as it always was
                P = None
            else:
                if not typed:
                    w, h, t = HS.frame_blank(P)
                W, H, T = parse(w), parse(h), parse(t)
                pw, ph, pt = P["size"]
                if W < pw - 1e-6 or H < ph - 1e-6 or T < pt - 1e-6:
                    fw, fh, ft = HS.frame_blank(P)
                    raise ValueError(f"Setup refused - the blank {HS.frac(W)} x {HS.frac(H)} x {HS.frac(T)} is smaller than {P['label']} "
                                     f"({pw:.3f} x {ph:.3f} x {pt:.3f} in): grow it (the part + 2 in all round is {fw:g} x {fh:g} x {ft:g})")
                part_rec = HS.stored(P, ((W - pw) / 2.0, (H - ph) / 2.0, (T - pt) / 2.0), HS.band_for(HS.biggest_bit()))
        if w is None or h is None or t is None:
            raise ValueError("give the blank: w, h, t (inches; fractions ok)")
        nr = J.new_recipe(doc, parse(w), parse(h), parse(t), material, parse(x), parse(y))
    self.store.lock(doc, self.caller, "Manufacture setup")      # a new job, or one nobody else holds (someone else's: refused, says who)
    if rec is None:
        rec = nr
        rec.setdefault("cam", {})["date"] = date or _RD.job_date()
    else:
        rec["stock"], rec["material"] = nr["stock"], nr["material"]
        if rotary:
            rec["rotary"] = nr["rotary"]
        else:
            rec.pop("rotary", None)
        if date:
            rec.setdefault("cam", {})["date"] = date
    moved = []
    if rotary:
        rec["holddown"] = dict(kind="rotary chuck", points=[], r=0.0)
        rec.pop("part", None)
    else:
        bed = BED.describe(holddown)
        pts, keep = holddown_keepouts(holddown, rec["stock"], bed, points, r)
        head = _or_in(r, 0.75 if holddown == "clamps" else 0.25)
        cells = HS.part_cells(dict(part=part_rec)) if part_rec is not None else HS.model_cells(self, doc, rec)
        if cells is not None and holddown in HS.ON_TOP:
            st = rec["stock"]
            pts, moved, probs = HS.place(holddown, st["w"], st["h"], pts, head, cells)
            if probs:
                advice = ". Grow the blank or pick another hold-down"
                if P is not None:
                    fw, fh, ft = HS.frame_blank(P)
                    advice = f". Grow the blank (the part + 2 in all round is {fw:g} x {fh:g} x {ft:g}) or pick another hold-down"
                raise ValueError("Setup refused - " + HS.say(probs) + advice)
            pts, keep = holddown_keepouts(holddown, st, bed, pts, r)
        rec["holddown"] = dict(kind=holddown, points=pts, r=head, keepouts=keep)
        if part_rec is not None:
            rec["part"] = part_rec
        else:
            rec.pop("part", None)
    if machine is not None and str(machine).strip():
        from .post import redline as _RL
        try:
            rec["machine"] = _RL.machine_id(machine)
        except ValueError:
            from .post import hobby as _HB
            if _HB.get_preset(str(machine).strip()) is None:
                raise
            rec["machine"] = str(machine).strip()
    v, hh, _ = self.store.save_recipe(doc, rec)
    self.store.log(doc, self.caller, "mfg_setup", dict(w=w, h=h, t=t, x=x, y=y, holddown=holddown, rotary=rotary,
                                                       machine=rec.get("machine"), part=(part_rec or {}).get("label")), before, self._hashes(doc))
    out = dict(doc=doc, version=v, stock=rec["stock"], holddown=rec["holddown"], rotary=rec.get("rotary"))
    if rec.get("machine"):
        out["machine"] = rec["machine"]
    if rec.get("part"):
        out["part"] = {k: v for k, v in rec["part"].items() if k != "rows"}
    if moved:
        out["moved"] = moved
    return out


mfg_setup.cozy_kind = "write"
COMMANDS["mfg_setup"] = mfg_setup


@write
def mfg_geometry(self, doc, id, vectors, label=None):
    """the design's picked geometry as a vectors object (closed loops + open curves, blank coordinates in inches). An existing object
    with this id is REPLACED in place, so its ops keep it (and go yellow: their vectors changed)."""
    from .vector import job as J
    if not vectors:
        raise ValueError("no vectors - pick sketch profiles, faces or edges in the design")
    vs = []
    for v in vectors:
        pts = _pts(v["pts"])
        if len(pts) < 2 or not all(math.isfinite(c) for p in pts for c in p):
            raise ValueError("a vector needs 2+ finite points")
        vs.append(dict(closed=bool(v.get("closed")), pts=pts))
    rec = self.store.recipe(doc)
    if not J.is_vector_job(rec):
        raise ValueError(f"{doc} is not a vector job")
    obj = dict(type="vectors", id=str(id), vectors=vs)
    if label:
        obj["label"] = str(label)
    idx = next((i for i, o in enumerate(rec["objects"]) if o["id"] == str(id)), None)
    if idx is None:
        rec = J.add_object(rec, obj, self.store, doc)
    else:
        rec["objects"][idx] = obj
    st = rec["stock"]
    xs = [p[0] for v in vs for p in v["pts"]]
    ys = [p[1] for v in vs for p in v["pts"]]
    outside = min(xs) < -0.001 or min(ys) < -0.001 or max(xs) > st["w"] + 0.001 or max(ys) > st["h"] + 0.001
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, object=str(id), vectors=len(vs), replaced=idx is not None,
                bbox=[round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)],
                warning="part of it lies outside the blank" if outside else None)


@write
def mfg_op(self, doc, type=None, objects=None, id=None, label=None, face="top", params=None):
    """add an operation (type + objects + its own inputs in params: pocket depth, inlay half, moulding profile, relief file/x/y/depth
    ...), or with the id of an existing op CHANGE its inputs (objects, face, label, params) - Joe's overrides stay. Every setting left
    out is the helper's (with a Why line)."""
    from .vector import job as J
    from .vector import workspace as W
    params = dict(params or {})
    rec = self.store.recipe(doc)
    if face not in ("top", "bottom"):
        raise ValueError("face: top or bottom")
    old = next((o for o in rec["ops"] if o["id"] == id), None) if id else None
    if old is None:
        return self.vector_add_op(doc, type, objects, label=label, id=id, face=face, **params)
    op = dict(old)
    if op.get("locked"):                                      # (MODIFY > Lock, cam_full_api)
        raise ValueError(f"{id} is locked - unlock it first (MODIFY > Lock)")
    if type and type != op["type"]:
        raise ValueError(f"{id} is a {op['type']} - add a new op for a {type}")
    if objects is not None:
        known = {o["id"] for o in rec["objects"]}
        miss = [o for o in objects if o not in known]
        if miss:
            raise KeyError(f"no objects {miss}")
        op["objects"] = list(objects)
    if label is not None:
        op["label"] = label
    op["face"] = face
    for k, v in params.items():
        if v is None:
            op.pop(k, None)
        else:
            op[k] = v
    rec["ops"] = [op if o["id"] == id else o for o in rec["ops"]]
    W.helper_op(self, rec, op, J.vectors_of(rec, op["objects"], self.store, doc)[0])      # refuse a bad op now
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, op=id, changed=True)


# what the decision helper picks when nobody has (an op's own value of one of these goes back to it when cleared)
HELPER_CHOOSES = ("tool", "rough_tool", "rest_tool", "deep_tool", "deep_rough_tool", "flat_tool", "feed", "plunge", "depth_per_pass",
                  "stepover", "allowance")


@write
def mfg_set(self, doc, op_id, field, value=None):
    """Joe's value for one field of an op (it wins and is remembered; the op is yellow until generated again). value None or "" gives
    the field back to the decision helper."""
    from .vector import workspace as W
    if value is None or (isinstance(value, str) and not value.strip()):
        rec = self.store.recipe(doc)
        if any(o["id"] == op_id and o.get("locked") for o in rec["ops"]):     # (MODIFY > Lock, cam_full_api)
            raise ValueError(f"{op_id} is locked - unlock it first (MODIFY > Lock)")
        ov = rec.setdefault("cam", {}).setdefault("overrides", {}).get(op_id, {})
        had = ov.pop(field, None)
        if not ov:
            rec["cam"]["overrides"].pop(op_id, None)
        # a value given when the op was added counts too, for what the helper chooses (10-22 L13: a tool typed into the Turned
        # Profile form stayed after "back to the helper's choice", so the op kept failing on it) - only when there was no override
        # to clear, and never a value the op needs (10-23: a pocket's own depth went with its cleared override, and the pocket broke)
        if had is None and field in HELPER_CHOOSES:
            for o in rec["ops"]:
                if o["id"] == op_id and o.get(field) is not None:
                    had = o.pop(field)
        if field == "tab_width_is_wood":                            # T1b: given back = the helper's OFF, also when the op was ADDED on
            from .vector.workspace import _switch

            def on(v):
                try:
                    return _switch(v, field)
                except ValueError:
                    return True                                     # (a value it cannot read: giving it back does clear something)
            added = next((o.pop(field) for o in rec["ops"] if o["id"] == op_id and field in o), None)
            was_on = on(had) if had is not None else on(added)      # T1c: "cleared" only when the switch WAS on (the choice wins)
            had = True if was_on else None
        v, _, _ = self.store.save_recipe(doc, rec)
        return dict(version=v, op=op_id, field=field, cleared=had is not None)
    if field in ("detail_objects", "fine_objects", "cross"):
        with W.doc_lock(doc):
            rec = self.store.recipe(doc)
            rec.setdefault("cam", {}).setdefault("overrides", {}).setdefault(op_id, {})[field] = value
    else:
        if field not in W.TEXT_FIELDS and field != "tab_width_is_wood" and isinstance(value, str):   # (a switch is not a size)
            from .units import parse
            value = parse(value)                                    # 3/4, 1-1/2, 0.75 ...
        return self.vector_set(doc, op_id, field, value)
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, op=op_id, field=field, value=value)


def job_stamp(self, doc):
    """what a job looks like on disk, cheaply: its recipe (blank, objects, ops, Joe's values) and the generated programs' state (the
    vector workspace's and a door's CAM workspace's), each as mtime:size. It changes whenever anyone changes the job - the window, an
    agent through the API, a Generate finishing a program (10-23 L13b #133: ops changed through the API, the window kept showing the
    old 3 programs until the workspace was switched away and back)."""
    parts = []
    for p in (self.store.p(doc, "recipe.json"),                       # Store.save_recipe
              self.store.p(doc, "cam", "vector", "state.json"),       # vector/workspace.py _save_state (each program as it finishes)
              self.store.p(doc, "cam", "workspace", "state.json")):   # cam/workspace.py (a door's CAM tree)
        try:
            s = os.stat(p)
            parts.append(f"{s.st_mtime_ns}:{s.st_size}")
        except OSError:
            parts.append("-")
    return "|".join(parts)


def _nest_stock_and_objects(rec):
    """Synthesize Manufacture-compatible stock, holddown, and objects entries for a nest_job recipe
    so mfg_state / mfg_toolpaths never fail with KeyError('objects') or KeyError('stock')."""
    place = rec.get("place") or {}
    bx, by = float(place.get("x", 2.0)), float(place.get("y", 2.0))
    t = float(rec.get("thickness", 0.75))
    lay = rec.get("layout") or {}
    sheets = lay.get("sheets") or []
    if sheets:
        b0 = sheets[0].get("board") or {}
        w_, h_ = float(b0.get("l", 45.0)), float(b0.get("w", 45.0))
    elif "boards" in (rec.get("boards") or {}) and rec["boards"]["boards"]:
        b0 = rec["boards"]["boards"][0]
        w_, h_ = float(b0.get("l", 45.0)), float(b0.get("w", 45.0))
    else:
        sh = (rec.get("boards") or {}).get("sheet") or {}
        w_, h_ = float(sh.get("l", 45.0)), float(sh.get("w", 45.0))
    stock = dict(w=w_, h=h_, t=t, x=bx, y=by)
    objs = []
    for s in sheets:
        b = s.get("board") or {}
        objs.append(dict(id=f"sheet{s['index']}", type="nest_sheet",
                         label=f"Sheet {s['index']} ({b.get('name', 'sheet')}, {len(s.get('placements', []))} parts)",
                         vectors=len(s.get("placements", [])),
                         bbox=[0.0, 0.0, round(float(b.get("l", w_)), 4), round(float(b.get("w", h_)), 4)]))
    if not objs:
        for p in rec.get("parts") or []:
            objs.append(dict(id=p.get("id", p.get("name", "part")), type="nest_part",
                             label=f"{p.get('name', 'part')} x{p.get('qty', 1)}",
                             vectors=int(p.get("qty", 1)),
                             bbox=[0.0, 0.0, round(float(p.get("l", 0.0)), 4), round(float(p.get("w", 0.0)), 4)]))
    hd_kind = (rec.get("rules") or {}).get("holddown", "clamps")
    return stock, dict(kind=hd_kind, points=[], r=0.0), objs


@read
def mfg_state(self, doc, stamp=None):
    """everything the Manufacture workspace shows: kind (vector_job / rotary / nest_job / door / none), the job's blank, placement, hold-down,
    objects, ops with their own inputs, Joe's overrides, the setups -> programs with settings, Why lines and lights, and the bed - and
    the job's stamp. stamp = the one the caller already shows: when the job has not changed since, only {doc, stamp, same: true}
    (the window's watch asks every few seconds without rebuilding the tree; 10-23 L13b #133)."""
    from .nest import bed as BED
    from .vector import job as J
    now = job_stamp(self, doc)                                        # (read first: a change while reading shows at the next look)
    if stamp is not None and stamp == now:
        return dict(doc=doc, stamp=now, same=True)
    rec = _recipe_or_none(self, doc)
    out = dict(doc=doc, bed=BED.describe("vacudogs"), stamp=now)
    if rec is None:
        out.update(kind="none")
        return out
    if not J.is_vector_job(rec) and rec.get("kind") != "nest_job":
        out.update(kind=rec.get("kind", "design"), tree=self.cam_tree(doc))
        return out
    if rec.get("kind") == "nest_job":
        stock, holddown, objs = _nest_stock_and_objects(rec)
        out.update(kind="nest_job", name=rec["name"], material=rec.get("material"), stock=stock,
                   rotary=None, holddown=holddown, objects=objs, ops=rec.get("ops", []),
                   parts=rec.get("parts", []), boards=rec.get("boards"), place=rec.get("place"),
                   rules=rec.get("rules"), thickness=rec.get("thickness"), layout=rec.get("layout"),
                   machine=rec.get("machine"),
                   overrides=rec.get("cam", {}).get("overrides", {}), date=rec.get("cam", {}).get("date"))
        try:
            out["tree"] = self.vector_tree(doc, wait=False)
        except Exception as e:                                       # noqa: BLE001
            out["tree_error"] = str(e)
        return out
    objs = []
    for o in rec.get("objects", []):
        try:
            vs, _ = J.vectors_of(rec, [o["id"]], self.store, doc, shift=False)
            xs = [p[0] for v in vs for p in v["pts"]] or [0.0]
            ys = [p[1] for v in vs for p in v["pts"]] or [0.0]
            objs.append(dict(id=o["id"], type=o["type"], label=o.get("label"), vectors=len(vs),
                             bbox=[round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)]))
        except Exception as e:                                       # noqa: BLE001 - a broken object is shown with its reason
            objs.append(dict(id=o["id"], type=o["type"], error=str(e)))
    out.update(kind="rotary" if rec.get("rotary") else rec.get("kind"), name=rec["name"], material=rec.get("material"), stock=rec["stock"],
               rotary=rec.get("rotary"), holddown=rec.get("holddown"), objects=objs, ops=rec.get("ops", []),
               overrides=rec.get("cam", {}).get("overrides", {}), date=rec.get("cam", {}).get("date"))
    try:
        out["tree"] = self.vector_tree(doc, wait=False)          # (the window's panel: a look, never waits for a Generate)
    except Exception as e:                                           # noqa: BLE001 - an op the helper refuses: the reason is the answer
        out["tree_error"] = str(e)
    return out


# ------------------------------------------------------------------------------------------------ what the 3D view draws
def parse_nc(path, max_points=60000):
    """a Masso program -> polylines [{rapid, pts: [x, y, z, ...]}] in G54 inches (G0 / G1 / G2 / G3, G20 / G21, G90 / G91), plus the
    move count and the tool. Long programs are thinned evenly (every move's ends are kept where they change rapid <-> cut)."""
    x = y = 0.0
    z = 1.0
    mode, absolute, scale, tool = 0, True, 1.0, None
    runs, cur, cur_rapid, moves = [], [], None, 0

    def flush():
        nonlocal cur
        if len(cur) >= 6:
            runs.append(dict(rapid=cur_rapid, pts=cur))
        cur = []

    with open(path, errors="replace") as f:
        for raw in f:
            line = raw.split(";")[0]
            while "(" in line and ")" in line:
                a, b = line.index("("), line.index(")")
                line = line[:a] + line[b + 1:]
            words = {}
            for w in line.upper().split():
                if len(w) > 1 and w[0].isalpha():
                    try:
                        words.setdefault(w[0], []).append(float(w[1:]))
                    except ValueError:
                        pass
            for g in words.get("G", []):
                if g in (0, 1, 2, 3):
                    mode = int(g)
                elif g == 20:
                    scale = 1.0
                elif g == 21:
                    scale = 1 / 25.4
                elif g == 90:
                    absolute = True
                elif g == 91:
                    absolute = False
            if "T" in words:
                tool = int(words["T"][0])
            if not any(k in words for k in "XYZ") or 28 in words.get("G", []) or 53 in words.get("G", []):
                continue
            nx, ny, nz = x, y, z
            if "X" in words:
                nx = words["X"][0] * scale + (0 if absolute else x)
            if "Y" in words:
                ny = words["Y"][0] * scale + (0 if absolute else y)
            if "Z" in words:
                nz = words["Z"][0] * scale + (0 if absolute else z)
            rapid = mode == 0
            if rapid != cur_rapid:
                last = cur[-3:] if cur else [x, y, z]
                flush()
                cur_rapid = rapid
                cur = list(last)
            if mode in (2, 3) and ("I" in words or "J" in words):
                cx, cy = x + words.get("I", [0])[0] * scale, y + words.get("J", [0])[0] * scale
                a0, a1 = math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx)
                if mode == 2 and a1 >= a0:
                    a1 -= 2 * math.pi
                if mode == 3 and a1 <= a0:
                    a1 += 2 * math.pi
                rr = math.hypot(x - cx, y - cy)
                n = max(2, int(abs(a1 - a0) * rr / 0.02))
                for k in range(1, n + 1):
                    a = a0 + (a1 - a0) * k / n
                    cur += [cx + rr * math.cos(a), cy + rr * math.sin(a), z + (nz - z) * k / n]
            else:
                cur += [nx, ny, nz]
            moves += 1
            x, y, z = nx, ny, nz
    flush()
    total = sum(len(r["pts"]) // 3 for r in runs)
    if total > max_points:                                         # thin each run evenly, keeping its ends
        k = math.ceil(total / max_points)
        for r in runs:
            p = r["pts"]
            n = len(p) // 3
            keep = sorted(set(range(0, n, k)) | {n - 1})
            r["pts"] = [p[3 * i + j] for i in keep for j in range(3)]
    for r in runs:
        r["pts"] = [round(v, 4) for v in r["pts"]]
    return dict(runs=runs, moves=moves, tool=tool, points=sum(len(r["pts"]) // 3 for r in runs))


@read
def mfg_toolpaths(self, doc, max_points=60000):
    """every program of the job in order with its light, bit (shape, diameter, angle), face and - once generated - its moves as
    polylines (rapids / cuts) in G54 inches, for the 3D view and the scrub slider"""
    from .vector import bits as B
    from .vector import workspace as W
    t = self.vector_tree(doc, wait=False)                    # (the 3D view: a look, never waits for a Generate)
    st = W.load_state(self, doc)
    out = []
    progs = [(s, q) for s in t["setups"] for q in s["programs"]]
    hidden = {o["id"] for o in self.store.recipe(doc)["ops"] if o.get("hidden")}       # (MODIFY > Visibility, cam_full_api)
    per = max(2000, int(max_points) // max(1, len(progs)))
    for s, q in progs:
        rec = st.get(q["id"]) or {}
        b = B.bit(q["tool"])
        item = dict(id=q["id"], op=q["op"], setup=s["id"], label=q["label"], file=q["file"], tool=q["tool"], light=q["light"],
                    status=q["status"], face=q["settings"].get("face", "top"), rotary=bool(s.get("rotary")),
                    bit=dict(shape=b["shape"], dia=b["dia"], angle=b.get("angle"), label=b["label"]), masso_min=q.get("masso_min"))
        f = rec.get("file")
        item["hidden"] = q["op"] in hidden
        if f and os.path.exists(f) and q["light"] != "yellow" and not item["hidden"]:
            item.update(parse_nc(f, per), path=f)
        out.append(item)
    rec = self.store.recipe(doc)
    stock = _nest_stock_and_objects(rec)[0] if rec.get("kind") == "nest_job" else rec["stock"]
    return dict(doc=doc, programs=out, stock=stock, objects=_object_lines(self, rec, doc))


def _object_lines(self, rec, doc, max_points=20000):
    """every object of the job as polylines in G54 inches (the 3D view draws them on the blank top before anything is generated)"""
    from .vector import job as J
    out = []
    objs = rec.get("objects", [])
    per = max(200, int(max_points) // max(1, len(objs)))
    for o in objs:
        try:
            vs, _ = J.vectors_of(rec, [o["id"]], self.store, doc)
        except Exception:                                            # noqa: BLE001 - a broken object is simply not drawn
            continue
        n = sum(len(v["pts"]) for v in vs)
        step = max(1, math.ceil(n / per))
        lines = []
        for v in vs:
            pts = v["pts"][::step] + ([v["pts"][-1]] if len(v["pts"]) > 1 and (len(v["pts"]) - 1) % step else [])
            if v.get("closed") and pts:
                pts = pts + [pts[0]]
            lines.append([round(c, 4) for p in pts for c in p[:2]])
        out.append(dict(id=o["id"], label=o.get("label"), lines=lines))
    return out


def _wood_file(rec):
    if not rec or not rec.get("folder"):
        return None
    hits = glob.glob(os.path.join(rec["folder"], "cozycheck_run", "**", "*_wood.npz"), recursive=True)
    return hits[0] if hits else None


@read
def mfg_wood(self, doc, program_id, max_cells=160000):
    """the simulated wood after a program - CozyCheck's own heightfield, carried through every earlier program of its setup - as a
    grid in G54 inches (x0, y0, res, nx, ny) with z in thousandths of an inch below the blank top, downsampled to max_cells"""
    import numpy as np
    from .vector import workspace as W
    st = W.load_state(self, doc)
    rec = st.get(program_id)
    f = _wood_file(rec)
    if f is None:
        raise FileNotFoundError(f"{program_id} has no simulated wood yet - generate it")
    d = np.load(f)
    z = d["z"].astype(np.float32)
    x0, y0, res = float(d["x0"]), float(d["y0"]), float(d["res"])
    step = max(1, int(math.ceil(math.sqrt(z.size / float(max_cells)))))
    zs = z[::step, ::step]
    zs = np.where(np.isfinite(zs), zs, 0.0)
    return dict(program=program_id, x0=x0, y0=y0, res=res * step, nx=int(zs.shape[1]), ny=int(zs.shape[0]),
                z=np.round(zs * 1000.0).astype(int).ravel().tolist(), source=f, lowest=round(float(zs.min()), 4))


def mfg_nest(self, doc, parts, material="pine", thickness=0.75, sheet=None, holddown="clamps", machine=None):
    """the design's flat parts nested on sheets: a NESTED JOB "<doc> Nest" (made again from these parts each time), parts =
    [{name, w, l, qty}] in inches (grain along L), sheet = {w, l} (default 45 x 45 in, up to the machine's bed envelope) -> its layout summary
    (yield, sheets, board feet) and the job's name; its setups, lights, Generate and Publish are the vector workspace's"""
    from .m3_api import _job_machine
    from .nest import job as NJ
    from .units import parse
    if not parts:
        raise ValueError("no parts to nest - the design needs flat bodies of the sheet's thickness")
    nd = f"{doc} Nest"
    if self.store.exists(nd):
        old = self.store.recipe(nd)
        if old.get("kind") != "nest_job":
            raise ValueError(f"{nd} exists and is not a nested job")
        self.store.lock(nd, self.caller, "Manufacture nest")
        r = NJ.new_recipe(nd, material, parse(thickness))
        r["cam"] = dict(old.get("cam", {}), overrides={})
    else:
        r = NJ.new_recipe(nd, material, parse(thickness))
        r["cam"]["date"] = _RD.job_date()
        self.store.lock(nd, self.caller, "Manufacture nest")
    if machine is not None:
        _job_machine(r, machine)
    self.store.save_recipe(nd, r)
    for p in parts:
        self.nest_parts_from(nd, "rect", qty=int(p.get("qty", 1)), name=str(p["name"]), w=p["w"], l=p["l"])
    self.nest_boards(nd, sheet=sheet)
    s = self.nest_run(nd, holddown=holddown)
    return dict(doc=nd, summary=s, result=self.nest_result(nd))


mfg_nest.cozy_kind = "write"
COMMANDS["mfg_nest"] = mfg_nest

for _fn in (mfg_setup, mfg_geometry, mfg_op, mfg_set, mfg_state, mfg_toolpaths, mfg_wood, mfg_nest):
    _attach(_fn)
assert all(f in COMMANDS for f in ("mfg_setup", "mfg_state", "mfg_toolpaths", "mfg_wood"))
