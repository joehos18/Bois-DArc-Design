"""SolidCraft JSON export -> our component model (the same structure a part type's build() returns), PROVED.

What it reads (file.export json = the whole parametric design):
  params      evaluated in inches by cozy.sc.expr (strict units) and checked against SolidCraft's own values (solidcraft-cli eval)
  features    per body: ONE base box ("new body"), optional LOFT joins between two parallel rectangles (a raised field, planar
              bevels), and named BOX cuts. Feature names are "<component>:<cut>"; the cut name says what it is:
                mortise*  -> mortise        rabbet*   -> rabbet         shoulder* / tenon_shoulder* -> tenon_shoulder
                *seat     -> relief_seat    pocket* dado* groove* slot* -> pocket (kinds M3 will cut)
              Round CUTS (solid.cylinder, operation cut, axis X / Y / Z) named the same way: dowel* -> dowel, pin* / hole* -> hole
              (Dowel Joint, Cabinet Maker's shelf pins); finger* / socket* / notch* / lap* / housing* (Finger Joint, Cut by Part).
              A plain one-click mortise and tenon (one centred tenon, shoulders both sides, no haunch) is that same
              tenon joined on the rail and that same mortise cut in the stile. A haunch, twin tenons, one shoulder or a
              bare face is not turned into those boxes.
              Anything else (a fillet, a sketch extrude, a rotated occurrence) is REFUSED by name - never approximated.
  metadata    com.ourcozyshop.cozy: role, cut-list name, grain, setup, mirror_of (+ axis, side), the relief slot, joints
  components  one wood body each; occurrences must be plain translations (rotations: later, refused for now)

The proof: our own FreeCAD rebuild of every SolidCraft body (base + joins - cuts, in world coordinates) must have SolidCraft's
bbox (1e-6 in) and volume (1e-6 relative). A mirrored part must be the exact mirror of its definition, cut by cut, by name.
Our CAM then gets NAMED tool bodies + the parameters, as it does from our own part types - never a bare STEP.

BODY ROUTE (10-22, body_route.py): a part whose history holds a feature outside that grammar (a sketch extrude, a fillet, a Combine
cut by another body, a split, a mirror, a relief) is no longer refused: it goes as its EXACT SolidCraft body - SolidCraft's own
tessellation, analysed per side in crates/cam (cozy.mfg.native_body), proved against SolidCraft's box + volume - and CAM works from
that analysis (cozy/cam/body_jobs.py). Parts the grammar reads keep the named route. The Send report (proof[part].route + why) says
which parts went which way; Combine tool bodies with no shop data (Domino loose tenons) are listed as tool_bodies, not cut."""
import hashlib
import json
import math
import os

from . import META_KEY, expr

MM = 25.4
KINDS = (("mortise", "mortise"), ("rabbet", "rabbet"), ("tenon_shoulder", "tenon_shoulder"), ("shoulder", "tenon_shoulder"),
         ("pocket", "pocket"), ("dado", "pocket"), ("groove", "pocket"), ("slot", "pocket"),
         # Add-ins A (10-20): Finger Joint, Dowel Joint, Cut by Part, Cabinet Maker
         ("finger", "finger"), ("socket", "socket"), ("dowel", "dowel"), ("pin", "hole"), ("hole", "hole"), ("notch", "notch"),
         ("lap", "housing"), ("housing", "housing"))
AX = {"x": 0, "y": 1, "z": 2}


class ImportRefused(RuntimeError):
    pass


def cut_kind(name):
    if name.endswith("seat"):
        return "relief_seat"
    for pre, k in KINDS:
        if name.startswith(pre):
            return k
    raise ImportRefused(f"cut {name!r}: its name does not say what it is (mortise_*, rabbet*, shoulder_*, *seat, pocket_* ...)")


def _why(kind, name, size):
    s = " x ".join(f"{v:g}" for v in size)
    return {"mortise": f"mortise {s}", "rabbet": f"rabbet {s}", "tenon_shoulder": "tenon shoulder (vertical leaf)",
            "relief_seat": "carving pocket (field relief)", "pocket": f"pocket {s}", "finger": f"finger socket {s}",
            "socket": f"socket {s}", "dowel": f"dowel hole {s}", "hole": f"hole {s}", "notch": f"notch {s}",
            "housing": f"housing {s}"}.get(kind, name)


def _r(v):
    return round(v, 6)


def _snap(v):
    return round(v, 9)


def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not str(d.get("format", "")).startswith("solidcraft/"):
        raise ImportRefused(f"{path}: not a SolidCraft design export (format {d.get('format')!r})")
    return d


def _sketch_rect(feat):
    """an axis-aligned rectangle on a plane parallel to XZ -> (y, x0, z0, x1, z1) in inches"""
    pl = feat["plane"]
    # sketch.create {plane: XZ, offset, flip: "x"} is saved as flipped(offset(XZ)): sketch x = world X, sketch y = world Z (up),
    # offset along +Y. Any other plane is refused; the proof against SolidCraft's bbox + volume checks this reading.
    off = pl.get("base", {}) if pl.get("type") == "flipped" and set(pl) <= {"type", "base"} else {}
    if off.get("type") != "offset" or off.get("base", {}).get("name") != "XZ":
        raise ImportRefused(f"sketch {feat['name']}: only sketches on an offset XZ plane flipped about x are read so far ({pl})")
    sk = feat["sketch"]
    pts = [p for p in sk["points"] if p["id"] != "origin"]
    lines = [c for c in sk["curves"] if c["type"] == "line" and not c.get("construction")]
    if len(pts) != 4 or len(lines) != 4 or len(sk["curves"]) != 4:
        raise ImportRefused(f"sketch {feat['name']}: a loft section must be ONE rectangle")
    xs = sorted({_snap(p["pos"][0] / MM) for p in pts})
    ys = sorted({_snap(p["pos"][1] / MM) for p in pts})
    if len(xs) != 2 or len(ys) != 2:
        raise ImportRefused(f"sketch {feat['name']}: the rectangle is not axis-aligned")
    return dict(offset=off["distance"], x0=xs[0], x1=xs[1], z0=ys[0], z1=ys[1])


def _sketches_in_use(d):
    """ids of the sketches an active (not suppressed) feature reads: any "sketch" id anywhere in
    its definition (a profile, a loft section, a sweep path)"""
    out = set()

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k == "sketch" and isinstance(x, int):
                    out.add(x)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for f in d.get("features", []):
        if f.get("suppressed") or f.get("type") == "sketch":
            continue
        walk(f)
    return out


def preflight(d):
    """Everything the import can refuse that the design file alone shows, ALL of it in one list, before the minutes-long
    evaluation (10-22 L10 #102/#103: shop data, then loose sketches, then an unread extrude came out one 5-8 min Send at a
    time). [] when nothing is in the way; sketch constraints are checked after this, on the evaluation.
    A feature the named grammar does not read is no longer a problem (10-22 body route): the parts it shaped go as their exact
    bodies (body_route.py). Components with no shop data that are only Combine tools (Domino loose tenons) are tool bodies."""
    out = []
    if d.get("units") != "in":
        out.append("the design's units must be inches (Document Settings: inches)")
    meta = (d.get("metadata") or {}).get(META_KEY)
    if not meta:
        out.append(f"no shop data yet (no {META_KEY} metadata): COZY > Set Shop Data on every wood part (role, cut-list name, grain, setup; mirrors as mirror_of)")
    display = {f.get("component") for f in d.get("features", []) if f.get("type") == "mesh_import"
               and str(f.get("name", "")).startswith("relief ")}
    from . import body_route
    touched = {}
    _, tools = body_route.history(d, touched)
    routes = body_route.classify(d)
    by_body = {b for b, r in routes.items() if r["route"] == "body"}
    shop_names = set(((meta or {}).get("components") or {}))
    from . import carved
    carved_parts = {carved.solid_name(n, c) for n, c in carved.in_design(d).items()} | carved.skin_names(d)   # Sawyer's L14 #160
    skip = by_body | carved_parts | {b for b in tools if b not in shop_names}       # body-route parts + tool bodies (Domino loose tenons)
    unread = []
    for f in d.get("features", []):
        if f.get("suppressed"):
            continue
        t, name = f.get("type"), f.get("name", "?")
        if t in ("sketch", "body_transfer") or (t == "mesh_import" and f.get("component") in display):
            continue
        if t not in body_route.NAMED_TYPES:
            continue                       # the body route reads it: the parts it shaped go to CAM as their exact bodies
        fb = touched.get(f.get("id"), set())
        if fb and fb <= skip:
            continue                       # a box / cut of a body-route part (its exact body carries it) or a tool body
        comp, _, rest = str(name).partition(":")
        parts = f.get("participants") or []
        if t == "box":
            op = f.get("operation")
            if op == "new_body":
                continue
            if op == "cut":
                if not rest:
                    out.append(f"cut {name!r}: name it '<component>:<cut>' (e.g. stile_R:mortise_bot)")
                elif parts != [comp]:
                    out.append(f"cut {name!r} cuts {parts}: each named cut belongs to its one part")
                else:
                    try:
                        cut_kind(rest)
                    except ImportRefused as e:
                        out.append(str(e))
            elif op == "join":
                if not rest.startswith("tenon") or parts != [comp]:
                    out.append(f"{name!r}: a box joined to a part must be its tenon, named '<part>:tenon_<other>'")
            else:
                unread.append(f"{name} (box {op})")
        elif t == "cylinder":
            if f.get("operation") != "cut" or not rest or parts != [comp]:
                out.append(f"{name!r}: a cylinder must be a named cut of its one part ('<part>:dowel_<other>_1')")
        elif t == "loft":
            if f.get("operation") != "join" or (parts or [comp]) != [comp]:
                out.append(f"{name!r}: a loft must join onto its own part")
        else:
            unread.append(f"{name} ({t})")
    if unread:
        out.append(f"{len(unread)} feature(s) the Cozy importer doesn't read yet - it reads boxes, named box / round cuts, "
                   f"tenons and raised-field lofts: " + ", ".join(unread[:12]) + (" ..." if len(unread) > 12 else ""))
    comps = {c["id"]: c for c in d.get("components", []) if c["id"] not in display}
    named = {}
    for f in d.get("features", []):
        if f.get("type") == "body_transfer" and not f.get("suppressed"):
            c = comps.get(f.get("to"))
            if c is not None:
                named[c["name"]] = f.get("bodies", [])
    if not comps:
        out.append("no components: each wood part must be its own component (Components from Bodies)")
    for n in carved.in_design(d):                  # a carved part's component holds its solid and its skin (no body transfer)
        if n not in {c["name"] for c in comps.values()}:
            out.append(f"carved part {n}: no component of that name (its solid and skin live in it)")
        named.pop(n, None)
    bad = sorted(n for n, b in named.items() if len(b) != 1 or b[0] != n)
    if bad:
        out.append(f"one body per component, named like it: {bad}")
    if meta:
        order = meta.get("order") or list(meta.get("components", {}))
        no_data = sorted(n for n in set(named) - set(order) if not (named[n] and all(b in tools for b in named[n])))
        no_part = sorted(set(order) - set(named) - set(carved.in_design(d)))
        if no_data:
            out.append(f"parts without shop data: {no_data}")
        if no_part:
            out.append(f"shop data for parts that aren't components: {no_part}")
    rotated = []
    cname = {c["id"]: c["name"] for c in d.get("components", [])}
    for o in d.get("occurrences", []):
        if o.get("component") in display:
            continue
        if named.get(cname.get(o.get("component"))) and all(b in by_body or b in tools for b in named[cname[o["component"]]]):
            continue                       # a body-route part (or a tool body) is read where it stands, turned or not
        if cname.get(o.get("component")) in carved.in_design(d):
            continue                       # a carved part stands where it was carved: its own CAM frame rides in its shop data
        T = o.get("transform") or []
        try:
            if any(abs(T[i][j] - (1.0 if i == j else 0.0)) > 1e-12 for i in range(3) for j in range(3)):
                rotated.append(o.get("name", "?"))
        except (IndexError, TypeError):
            rotated.append(o.get("name", "?"))
    if rotated:
        out.append(f"turned parts aren't read yet (moved ones are): {rotated}")
    return out


def _opt_length(raw, lookup):
    """a joint size: None when it is automatic, inches when the design states it"""
    if raw is None or raw == "auto":
        return None
    if isinstance(raw, dict) and "explicit" in raw:
        raw = raw["explicit"]
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        return expr.length(raw, lookup)
    raise ImportRefused(f"joint size {raw!r} is not a length")


def _stock_box(feats, name, length):
    """the part's one new-body box, when nothing earlier has changed that body. None when the stock is not that box."""
    found = None
    quiet = ("sketch", "body_transfer", "construction_plane", "construction_axis", "construction_point")
    for f in feats:
        if f.get("suppressed") or f.get("type") in quiet:
            continue
        names = list(f.get("body_names") or [])
        if f.get("type") == "box" and f.get("operation") == "new_body" and name in names:
            if found is not None:
                return None
            corner = [length(c) for c in f["corner"]]
            size = [length(f["length"]), length(f["width"]), length(f["height"])]
            found = (corner, size)
            continue
        touched = set(names) | set(f.get("participants") or []) | set(f.get("targets") or [])
        if name in touched or name in (f.get("a"), f.get("b")):
            return None
    return found


def _plain_joint(f):
    """one centred tenon with a shoulder each side. Anything else stays out of the named boxes."""
    return (f.get("haunch", "none") in ("none", None) and f.get("shoulders", "both") in ("both", None)
            and f.get("face", "auto") in ("auto", None) and f.get("tenons", 1) in (1, None)
            and f.get("gap", "auto") in ("auto", None) and f.get("style", "blind") in ("blind", "through", None)
            and f.get("haunch_length", "auto") in ("auto", None) and f.get("haunch_depth", "auto") in ("auto", None))


def _plan_plain_joint(a_name, b_name, a_box, b_box, intent):
    """the tenon and the mortise of a plain joint, in inches. The same contact and defaults as the one-click command:
    the tenon's thickness axis is the rail's thinner side, a shoulder of 3/8 when the rail is wider than 1-1/2 (else 1/4),
    a blind tenon 7/16 of the stile (to the nearest 1/16), 0.005 fit a side, 1/16 glue room."""
    tol = 1e-4 / MM
    def fail(rule):
        raise ImportRefused(f"joint `{a_name}` / `{b_name}`: {rule}")
    if a_name == b_name:
        fail("two different parts")
    def bounds(box):
        lo = list(box[0])
        hi = [lo[i] + box[1][i] for i in range(3)]
        return lo, hi
    alo, ahi = bounds(a_box)
    blo, bhi = bounds(b_box)
    for lo, hi in ((alo, ahi), (blo, bhi)):
        if any(not math.isfinite(v) or abs(v) >= 1e9 / MM for v in lo + hi) or any(hi[i] - lo[i] <= tol for i in range(3)):
            fail("stock bounds must be finite, positive and below 1e9 mm")
    contact = None
    for k in range(3):
        others = [i for i in range(3) if i != k]
        overlap = all(blo[i] < ahi[i] - tol and bhi[i] > alo[i] + tol for i in others)
        hit = None
        if overlap and abs(bhi[k] - alo[k]) < tol:
            hit = (k, 1.0, bhi[k])
        elif overlap and abs(blo[k] - ahi[k]) < tol:
            hit = (k, -1.0, blo[k])
        if hit is not None:
            if contact is not None:
                fail("ambiguous contact: choose one axis-aligned end")
            contact = hit
    if contact is None:
        fail(f"`{b_name}` does not end against `{a_name}` (their faces must touch)")
    k, direction, face = contact
    i, j = ((1, 2), (0, 2), (0, 1))[k]
    if (bhi[i] - blo[i]) <= (bhi[j] - blo[j]):
        ta, wa = i, j
    else:
        ta, wa = j, i
    bt, bw = bhi[ta] - blo[ta], bhi[wa] - blo[wa]
    depth = ahi[k] - alo[k]
    for key in ("thick", "width", "length", "fit", "extra"):
        value = intent[key]
        if value is not None and (not math.isfinite(value) or value < 0.0 or value >= 100.0):
            fail(f"{key}: a finite nonnegative length below 100 in")
    thick = intent["thick"] if intent["thick"] is not None else max(math.floor(bt / 3.0 * 16.0 + 1e-9) / 16.0, 0.25)
    shoulder = 0.375 if bw > 1.5 else 0.25
    width = intent["width"] if intent["width"] is not None else bw - 2.0 * shoulder
    through = intent["style"] == "through"
    length = depth if through else (intent["length"] if intent["length"] is not None else math.floor(depth * 0.4375 * 16.0 + 1e-9) / 16.0)
    fit = 0.005 if intent["fit"] is None else intent["fit"]
    extra = 0.0 if through else (0.0625 if intent["extra"] is None else intent["extra"])
    if thick < 0.25 - 1e-6:
        fail("the tenon is thinner than 1/4: the 1/4 bit cannot cut its mortise")
    if thick >= bt or width > bw or width <= 0.0 or length <= 0.0 or (not through and length + extra >= depth):
        fail("the tenon does not fit: thinner than the rail, no wider than it, and the mortise shallower than the part")
    movement = width * 0.011 / 2.0 if width > 3.0 else 0.0
    ct = (blo[ta] + bhi[ta]) / 2.0
    cw = (blo[wa] + bhi[wa]) / 2.0

    def make(along, wt, ww):
        corner, size = [0.0] * 3, [0.0] * 3
        corner[k] = face if direction > 0.0 else face - along
        size[k] = along
        corner[ta] = ct - wt / 2.0
        size[ta] = wt
        corner[wa] = cw - ww / 2.0
        size[wa] = ww
        return corner, size

    mortise = make(length + extra, thick + 2.0 * fit, width + 2.0 * fit + 2.0 * movement)
    for axis in (ta, wa):
        low = mortise[0][axis]
        if low < alo[axis] - tol or low + mortise[1][axis] > ahi[axis] + tol:
            fail("the mortise does not fit inside the receiving part's side and end faces")
    return make(length, thick, width), mortise


def _box_cut(name, operation, corner, size, who, src):
    def inch(v):
        return f"{v:.12f} in"
    return dict(id=(src, operation), name=name, suppressed=False, type="box", operation=operation,
                corner=[inch(v) for v in corner], length=inch(size[0]), width=inch(size[1]), height=inch(size[2]),
                participants=list(who))


def _expand_plain_joints(d):
    """a plain joint feature becomes the tenon box joined to the rail and the mortise box cut from the stile.
    The named route already reads those two boxes. A joint this cannot say stays as it is, and that part goes as its exact body."""
    P = expr.Params(d.get("params") or [])
    length = lambda e: expr.length(e, P.get)                                     # noqa: E731
    feats = list(d.get("features") or [])
    out = []
    for i, f in enumerate(feats):
        if f.get("type") != "joint" or f.get("suppressed") or not _plain_joint(f):
            out.append(f)
            continue
        a, b = f.get("a"), f.get("b")
        a_box, b_box = _stock_box(feats[:i], a, length), _stock_box(feats[:i], b, length)
        if a_box is None or b_box is None:
            out.append(f)
            continue
        intent = {key: _opt_length(f.get(key, "auto"), P.get) for key in ("thick", "width", "length", "fit", "extra")}
        intent["style"] = f.get("style") or "blind"
        tenon, mortise = _plan_plain_joint(a, b, a_box, b_box, intent)
        out.append(_box_cut(f"{b}:tenon_{a}", "join", tenon[0], tenon[1], [b], f.get("id")))
        out.append(_box_cut(f"{a}:mortise_{b}", "cut", mortise[0], mortise[1], [a], f.get("id")))
    d["features"] = out


def read_design(export_path, eval_path=None, allow_fallback=False, fallback_log=None):
    """-> dict(definitions, occurrences, joints, size, params, notes, proof, meta). eval_path: solidcraft-cli eval output of the
    same export (made here when missing).
    allow_fallback (plan 7a): a body whose SolidCraft feature FAILED, or whose SolidCraft shape disagrees with our rebuild, is taken
    from our FreeCAD (OpenCASCADE) rebuild of its features instead of being refused - only when every one of its features is one we
    read. Each fallback writes <export>.fallback_<body>.step (mm, for the window) and a line in fallback_log (a fork bug to fix)."""
    d = load(export_path)
    _expand_plain_joints(d)
    problems = preflight(d)
    if problems:
        raise ImportRefused(f"not ready for Cozy CAM yet - {len(problems)} thing(s) to fix:" + "".join(f"\n- {x}" for x in problems))
    if d.get("units") != "in":
        raise ImportRefused("the design's units must be inches (document.units in)")
    meta = (d.get("metadata") or {}).get(META_KEY)
    if not meta:
        raise ImportRefused(f"no {META_KEY} metadata: the shop data (roles, grain, setup, mirrors) is missing")
    from . import body_route
    touched = {}
    _, tools = body_route.history(d, touched)
    routes = body_route.classify(d)
    by_body = {b for b, r in routes.items() if r["route"] == "body"}
    from . import carved
    carved_in = carved.in_design(d)                 # Sawyer's L14 #160 (10-23): solid + skin, listed as carved parts
    skip = by_body | {carved.solid_name(n, c) for n, c in carved_in.items()} | carved.skin_names(d) | {b for b in tools if b not in meta.get("components", {})}
    an = None
    if by_body:                                     # the eval and the body analysis in ONE load of the design (body_route.evaluate)
        eval_path = eval_path or os.path.splitext(export_path)[0] + ".eval.json"
        ev, an = body_route.evaluate(export_path, eval_path)
    else:
        if eval_path is None or not os.path.exists(eval_path):
            from . import cli
            eval_path = eval_path or os.path.splitext(export_path)[0] + ".eval.json"
            cli.evaluate(export_path, eval_path)
        with open(eval_path, encoding="utf-8") as f:
            ev = json.load(f)
    failed = {t["name"]: t["error"] for t in ev.get("timeline", []) if t.get("error")}
    if failed and not allow_fallback:
        raise ImportRefused(f"SolidCraft timeline has failed features: {sorted(failed)}")
    failed_comps = {}
    fid = {g.get("name"): g.get("id") for g in d["features"]}
    body_failed = sorted(f for f in failed if not touched.get(fid.get(f), set()).isdisjoint(by_body))
    if body_failed:
        raise ImportRefused(f"SolidCraft features failed on parts that go as their exact bodies: {body_failed} - fix them in SolidCraft "
                            f"(an exact body is only as good as its timeline)")
    for fname, err in failed.items():
        comp, _, rest = fname.partition(":")
        if not rest:
            raise ImportRefused(f"SolidCraft feature {fname!r} failed and names no component - no fallback possible ({err})")
        failed_comps.setdefault(comp, []).append((fname, err))
    # only sketches a feature still uses: a sketch whose features are all suppressed (or that no
    # feature uses) moves nothing that is cut (10-22 L11 #108: the suppressed arch's sketches
    # still blocked Send)
    used = _sketches_in_use(d)
    loose = [s["name"] for s in ev.get("sketches", []) if s.get("dof", 0) != 0 and s.get("id") in used]
    if loose:
        raise ImportRefused(f"sketches not fully constrained in SolidCraft: {loose} (CAM refuses loose sketches)")
    P = expr.Params(d.get("params", []))
    vals = P.all()
    sc_vals = {p["name"]: p for p in ev.get("params", [])}
    for n, v in vals.items():
        s = sc_vals.get(n)
        if s is None or s.get("error"):
            raise ImportRefused(f"parameter {n}: SolidCraft reports {s and s.get('error')}")
        mine = v.v * MM if v.dim() == (1, 0) else v.v
        if abs(mine - s["value"]) > 1e-9 * max(1.0, abs(s["value"])):
            raise ImportRefused(f"parameter {n}: we read {mine}, SolidCraft {s['value']} - grammar differs, refused")
    feat = [None]                                   # the feature being read: a refused length names it (L20)

    def L(e):
        try:
            return expr.length(e, P.get)
        except expr.ExprError as x:
            raise expr.ExprError(f"{feat[0]}: {x}") from x
    sketches = {f["id"]: f for f in d["features"] if f["type"] == "sketch"}
    # the carving shown in the window (cozy.relief.show: a mesh named "relief <slot>" in its own component) is display only - CAM
    # reads the relief's heightmap, so the mesh and its component are left out of the model
    display = {f.get("component") for f in d["features"] if f["type"] == "mesh_import" and str(f.get("name", "")).startswith("relief ")}
    bodies = {}                                     # SC body name -> dict(base, joins, cuts)
    body_hints = {}                                 # body-route body name -> its named box cuts (hints, design coordinates)
    for f in d["features"]:
        if f.get("suppressed"):
            continue
        t = f["type"]
        feat[0] = f.get("name")
        if t == "sketch" or t == "body_transfer":
            continue
        if t == "mesh_import" and f.get("component") in display:
            continue
        if t not in body_route.NAMED_TYPES:
            continue                                # the body route's (preflight sent every part it shaped there)
        fb = touched.get(f.get("id"), set())
        if fb and fb <= skip:
            # a box / cut of a body-route part (its exact body carries it) or a tool body. A NAMED box cut of a body-route part is kept as
            # a HINT (10-23 #142: the arched top rail's tenon shoulders, the arched panel's carving seat): CAM checks each against the
            # exact body before it uses it, never instead of it
            if t == "box" and f.get("operation") == "cut" and len(fb) == 1 and fb <= by_body:
                comp, _, cut = f["name"].partition(":")
                if cut and comp in fb:
                    body_hints.setdefault(comp, []).append(dict(name=cut, kind=cut_kind(cut), corner=[L(c) for c in f["corner"]],
                                                                size=[L(f["length"]), L(f["width"]), L(f["height"])]))
            continue
        if t == "box":
            corner = [L(c) for c in f["corner"]]
            size = [L(f["length"]), L(f["width"]), L(f["height"])]
            if min(size) <= 0:
                raise ImportRefused(f"{f['name']}: box with size {size}")
            op = f.get("operation")
            if op == "new_body":
                for b in f.get("body_names", []):
                    if b in bodies:
                        raise ImportRefused(f"body {b} is made twice")
                    bodies[b] = dict(base=dict(name=f["name"], corner=corner, size=size), joins=[], cuts=[])
            elif op == "cut":
                comp, _, cut = f["name"].partition(":")
                if not cut:
                    raise ImportRefused(f"cut feature {f['name']!r}: name it '<component>:<cut>' (e.g. stile_R:mortise_bot)")
                parts = f.get("participants") or []
                if parts != [comp]:
                    raise ImportRefused(f"{f['name']}: cuts {parts}; each named cut belongs to its one component")
                bodies[comp]["cuts"].append(dict(name=cut, kind=cut_kind(cut), corner=corner, size=size))
            elif op == "join":                                       # an integral tenon (COZY > Mortise and Tenon): "<component>:tenon_*"
                comp, _, nm = f["name"].partition(":")
                parts = f.get("participants") or []
                if not nm.startswith("tenon") or parts != [comp]:
                    raise ImportRefused(f"{f['name']}: a box joined to a part must be its tenon, named '<component>:tenon_<other>'")
                bodies[comp]["joins"].append(dict(name=nm, kind="box", corner=corner, size=size))
            else:
                raise ImportRefused(f"{f['name']}: box operation {op!r} is not read yet")
        elif t == "cylinder":                                         # a round cut (Dowel Joint, shelf pins): '<component>:dowel_*'
            comp, _, cut = f["name"].partition(":")
            parts = f.get("participants") or []
            if f.get("operation") != "cut" or not cut or parts != [comp]:
                raise ImportRefused(f"{f['name']}: a cylinder must be a named CUT of its one component ('<component>:dowel_<other>_1')")
            base = [L(c) for c in f["base"]]
            r, h = L(f["radius"]), L(f["height"])
            ax = [float(v) for v in f.get("axis", [0.0, 0.0, 1.0])]
            k = next((i for i in range(3) if abs(abs(ax[i]) - 1.0) < 1e-9), None)
            if k is None or any(abs(ax[i]) > 1e-9 for i in range(3) if i != k) or r <= 0 or h <= 0:
                raise ImportRefused(f"{f['name']}: a round cut along X, Y or Z only (axis {ax})")
            sgn = 1.0 if ax[k] > 0 else -1.0
            lo = [base[i] - r for i in range(3)]
            size = [2 * r] * 3
            lo[k] = base[k] if sgn > 0 else base[k] - h
            size[k] = h
            bodies[comp]["cuts"].append(dict(name=cut, kind=cut_kind(cut), corner=lo, size=size,
                                             cyl=[base[0], base[1], base[2], r, h] + [sgn if i == k else 0.0 for i in range(3)]))
        elif t == "loft":
            comp, _, nm = f["name"].partition(":")
            if f.get("operation") != "join" or (f.get("participants") or [comp]) != [comp]:
                raise ImportRefused(f"{f['name']}: a loft must JOIN onto its own component's body")
            secs = f["sections"]
            if len(secs) != 2:
                raise ImportRefused(f"{f['name']}: two sections (base + top) only")
            a, b = (_sketch_rect(sketches[s["sketch"]]) for s in secs)
            ya, yb = L(a["offset"]), L(b["offset"])
            ins = [b["x0"] - a["x0"], b["z0"] - a["z0"], a["x1"] - b["x1"], a["z1"] - b["z1"]]
            if max(ins) - min(ins) > 1e-9 or min(ins) <= 0 or not yb < ya:
                raise ImportRefused(f"{f['name']}: a raised field needs the smaller rectangle IN FRONT (lower y) with an even inset; "
                                    f"got insets {ins}, y {ya} -> {yb}")
            bodies[comp]["joins"].append(dict(name=nm, kind="loft", base=[a["x0"], a["z0"], a["x1"], a["z1"]], y_base=ya, rise=ya - yb,
                                              inset=_snap(sum(ins) / 4)))
        else:
            raise ImportRefused(f"feature {f['name']!r} ({t}) is not read by the Cozy importer yet")
    # ---- components and occurrences
    comps = {c["id"]: c for c in d.get("components", []) if c["id"] not in display}
    comp_body = {}
    for f in d["features"]:
        if f["type"] == "body_transfer":
            c = comps.get(f["to"])
            if c is None or len(f["bodies"]) != 1 or c["name"] != f["bodies"][0]:
                raise ImportRefused(f"{f['name']}: one body per component, the component named after it")
            comp_body[c["name"]] = (c["id"], f["bodies"][0])
    cm = meta["components"]
    order = [n for n in (meta.get("order") or list(cm)) if n not in carved_in]
    tool_comps = sorted(n for n, (_, b) in comp_body.items() if n not in cm and b in tools)     # Domino loose tenons: not cut
    missing = [n for n in order if n not in comp_body]
    if missing or set(comp_body) - set(tool_comps) != set(order):
        raise ImportRefused(f"components and shop data disagree: SolidCraft {sorted(comp_body)}, metadata {order}")
    is_body = {n: comp_body[n][1] in by_body for n in order}
    cid_name = {cid: n for n, (cid, _) in comp_body.items()}
    occ_of = {}
    for o in d.get("occurrences", []):
        if o["component"] in display:
            continue
        T = o["transform"]
        name = cid_name.get(o["component"])
        if name in tool_comps or is_body.get(name):
            occ_of.setdefault(o["component"], []).append(None)      # read where it stands: the analysis has its world body
            continue
        rot = [[T[i][j] for j in range(3)] for i in range(3)]
        if any(abs(rot[i][j] - (1.0 if i == j else 0.0)) > 1e-12 for i in range(3) for j in range(3)):
            raise ImportRefused(f"occurrence {o['name']} is rotated - only moved parts are read so far")
        occ_of.setdefault(o["component"], []).append([T[0][3] / MM, T[1][3] / MM, T[2][3] / MM])
    world = {}
    for n in order:
        cid, b = comp_body[n]
        offs = occ_of.get(cid, [])
        if len(offs) != 1:
            raise ImportRefused(f"component {n}: {len(offs)} placements (one each for now; copies come as mirrored/linked uses)")
        if is_body[n]:
            continue
        world[n] = _shift(bodies[b], offs[0])
    sc_bodies = {b["name"]: b for b in ev["bodies"]}
    proof = _prove(world, sc_bodies, failed_comps, allow_fallback) if world else {}
    for n in world:
        proof[n]["route"] = "named"
    parts = (an or {}).get("parts", {})
    rel_dir = os.path.basename(body_route.art_dir(export_path))
    for n in order:
        if not is_body[n]:
            continue
        b = comp_body[n][1]
        a = parts.get(b)
        if a is None:
            raise ImportRefused(f"{n}: the body analysis gave nothing ({(an or {}).get('errors', {}).get(b, 'not run')})")
        pr = body_route.prove(n, a, sc_bodies.get(b))
        if not pr.pop("ok"):
            raise ImportRefused(pr["why_refused"] + " - refused")
        pr.update(why=routes[b]["why"], summary=body_route.summary(a))
        proof[n] = pr
    fb = {n: p for n, p in proof.items() if p.get("fallback")}
    if fb:
        _log_fallbacks(export_path, world, fb, fallback_log)
    # ---- definitions (local frame = stock min corner) + mirrored uses
    defs, occs = {}, []
    asm = meta.get("assembly", "assembly")
    boxes = {n: w["box"] for n, w in world.items()}
    for n in order:
        if is_body[n]:
            a = parts[comp_body[n][1]]
            boxes[n] = [v / MM for v in a["design_bbox_mm"]["min"] + a["design_bbox_mm"]["max"]]
    # one definition per distinct part, keyed by its role. Two parts of one role that are not mirrors of each other are two shapes
    # (10-23 #142: the arched top rail, its mirror_of cleared, overwrote the bottom rail's definition - both rails came out arched)
    key = {}
    for n in order:
        c = cm[n]
        if c.get("mirror_of"):
            continue
        key[n] = c["role"] if c["role"] not in key.values() else f"{c['role']}_{n}"
        if is_body[n]:
            defs[key[n]], o = body_route.definition(n, parts[comp_body[n][1]], c, rel_dir, routes[comp_body[n][1]]["why"],
                                                    hints=body_hints.get(comp_body[n][1]))
        else:
            defs[key[n]], o = _definition(n, world[n], c)
        occs.append(dict(name=n, component=key[n], at=o))
    for n in order:
        c = cm[n]
        if not c.get("mirror_of"):
            continue
        src = c["mirror_of"]
        if cm[src]["role"] != c["role"]:
            raise ImportRefused(f"{n} mirrors {src} but has role {c['role']} (not {cm[src]['role']})")
        if src not in key:
            raise ImportRefused(f"{n} mirrors {src}, which is itself a mirror - name the part it mirrors")
        if is_body[n] or is_body[src]:              # an exact body: the same shape, side for side (body_route.same_shape)
            if c.get("mirror") not in AX:
                raise ImportRefused(f"{n}: mirror axis {c.get('mirror')!r}")
            pa, pb = parts.get(comp_body[n][1]), parts.get(comp_body[src][1])
            ok, why = (body_route.same_shape(pa, pb, sc_bodies.get(comp_body[n][1]), sc_bodies.get(comp_body[src][1])) if pa and pb
                       else (False, "no analysis of one of them"))
            if not ok:
                raise ImportRefused(f"{n} is not the mirror of {src}: {why}")
            lo, hi = boxes[n][:3], boxes[n][3:]
            at = list(lo)
            at[AX[c["mirror"]]] = hi[AX[c["mirror"]]]                # world = at + diag(m) * local, m = -1 on the mirror axis
            at = [_snap(v) for v in at]
        else:
            at = _check_mirror(n, world[n], src, defs[key[src]], c["mirror"])
        occs.append(dict(name=n, component=key[src], at=at, mirror=c["mirror"], **({"side": c["side"]} if c.get("side") else {})))
    occs.sort(key=lambda o: order.index(o["name"]))
    carved_out = {}
    for n, c in carved_in.items():
        sn = carved.solid_name(n, c)
        sb = sc_bodies.get(sn)
        if sb is None:
            raise ImportRefused(f"carved part {n}: its solid (a body named {sn}) is not in the design")
        boxes[n] = [v / MM for v in sb["bbox"]["min"] + sb["bbox"]["max"]]
        joinery = sorted(f["name"].partition(":")[2] for f in d["features"] if not f.get("suppressed") and str(f.get("name", "")).startswith(sn + ":")
                         and f["name"].partition(":")[2].startswith(("slot_", "mortise_", "tenon_", "dowel_", "screw_")))
        carved_out[n] = dict(solid=sn, skin=c.get("skin"), blank_in=c.get("blank_in"), stock_in=c.get("stock_in"), chair_to_flat=c.get("chair_to_flat"),
                             species=c.get("species"), joinery=joinery)
        proof[n] = dict(route="carved", why=[carved.WHY], skin=c.get("skin"), solid_bbox_in=[round(v, 4) for v in boxes[n]],
                        solid_volume_in3=round(sb["volume"] / MM ** 3, 4) if sb.get("volume") else None)
    if not boxes:
        raise ImportRefused("no parts to read")
    bb = [min(w[i] for w in boxes.values()) for i in range(3)] + [max(w[i + 3] for w in boxes.values()) for i in range(3)]
    size = [_snap(bb[3] - bb[0]), _snap(bb[4] - bb[1]), _snap(bb[5] - bb[2])]
    params = {n: v.v for n, v in vals.items() if v.dim() in ((1, 0), (0, 0))}
    notes = {p["name"]: (p.get("comment") or "") + f"  [SolidCraft: {p['expr']}]" for p in d.get("params", [])}
    with open(export_path, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    return dict(definitions=defs, occurrences=occs, joints=meta.get("joints", []), size=size, params=params, notes=notes, assembly=asm,
                species=meta.get("species", "pine"), proof=proof, meta=meta, sha256=sha, design_name=d.get("name"),
                routes={**{n: dict(route="body" if is_body[n] else "named", why=routes.get(comp_body[n][1], {}).get("why", [])) for n in order},
                        **{n: dict(route="carved", why=[carved.WHY]) for n in carved_in}},
                tool_bodies=tool_comps, body_dir=rel_dir if an else None, carved=carved_out)


def _shoulders(base, j):
    """the TENON SHOULDERS around a tenon box joined to a part's end: the slab the tenon sits in (the part's end section x the tenon's
    length) less the tenon, as up to 4 boxes - 1, 2 across the thickness, 3, 4 across the width (the door's own shoulder order)"""
    lo = list(base["corner"])
    hi = [lo[i] + base["size"][i] for i in range(3)]
    tlo, thi = list(j["corner"]), [j["corner"][i] + j["size"][i] for i in range(3)]
    tol = 1e-9
    k = next((a for a in range(3) if tlo[a] >= hi[a] - tol or thi[a] <= lo[a] + tol), None)
    if k is None:
        raise ImportRefused(f"tenon {j['name']} does not stand out of its part's end")
    i, w = [a for a in range(3) if a != k]
    t, w = (i, w) if (hi[i] - lo[i]) <= (hi[w] - lo[w]) else (w, i)          # thickness axis = the part's thinner side
    if tlo[t] < lo[t] - tol or thi[t] > hi[t] + tol or tlo[w] < lo[w] - tol or thi[w] > hi[w] + tol:
        raise ImportRefused(f"tenon {j['name']} is wider or thicker than its part")
    out = []

    def piece(a0, a1, b0, b1):
        if a1 - a0 > tol and b1 - b0 > tol:
            c, z = [0.0] * 3, [0.0] * 3
            c[k], z[k] = tlo[k], thi[k] - tlo[k]
            c[t], z[t] = a0, a1 - a0
            c[w], z[w] = b0, b1 - b0
            out.append(dict(name=f"shoulder_{j['name'][len('tenon_'):] or 'end'}_{len(out) + 1}", kind="tenon_shoulder", corner=c, size=z,
                            generated=True))
    piece(lo[t], tlo[t], lo[w], hi[w])
    piece(thi[t], hi[t], lo[w], hi[w])
    piece(tlo[t], thi[t], lo[w], tlo[w])
    piece(tlo[t], thi[t], thi[w], hi[w])
    return out


def _shift(b, off):
    def sh(c):
        return [c[i] + off[i] for i in range(3)]
    base = dict(b["base"], corner=sh(b["base"]["corner"]))
    joins = []
    for j in b["joins"]:
        if j["kind"] == "box":
            joins.append(dict(j, corner=sh(j["corner"])))
        else:
            joins.append(dict(j, base=[j["base"][0] + off[0], j["base"][1] + off[2], j["base"][2] + off[0], j["base"][3] + off[2]],
                              y_base=j["y_base"] + off[1]))
    if len({j["kind"] for j in joins}) > 1:
        raise ImportRefused("a part with both a raised field and a tenon is not read yet")
    cuts = [dict(c, corner=sh(c["corner"]), **({"cyl": sh(c["cyl"][:3]) + c["cyl"][3:]} if c.get("cyl") else {})) for c in b["cuts"]]
    for j in joins:
        if j["kind"] == "box":
            cuts += _shoulders(base, j)
    lo = list(base["corner"])
    hi = [lo[i] + base["size"][i] for i in range(3)]
    for j in joins:
        if j["kind"] == "box":
            lo = [min(lo[i], j["corner"][i]) for i in range(3)]
            hi = [max(hi[i], j["corner"][i] + j["size"][i]) for i in range(3)]
            continue
        u0, w0, u1, w1 = j["base"]
        lo = [min(lo[0], u0), min(lo[1], j["y_base"] - j["rise"]), min(lo[2], w0)]
        hi = [max(hi[0], u1), max(hi[1], j["y_base"]), max(hi[2], w1)]
    return dict(base=base, joins=joins, cuts=cuts, box=lo + hi)


def _fc_world_solid(w):
    from .. import fc
    FreeCAD = fc.load()
    import Part
    from ..parts.frame_panel_door import loft_field
    c, s = w["base"]["corner"], w["base"]["size"]
    shape = Part.makeBox(s[0], s[1], s[2], FreeCAD.Vector(*c))
    for j in w["joins"]:
        if j["kind"] == "box":
            add = Part.makeBox(j["size"][0], j["size"][1], j["size"][2], FreeCAD.Vector(*j["corner"]))
        else:
            add = loft_field(Part, FreeCAD.Vector, j)
        shape = shape.fuse(add).removeSplitter()
    for k in w["cuts"]:
        if k.get("generated"):
            continue                                                  # shoulders: how the MODEL describes a tenon (stock less them)
        before = shape.Volume
        if k.get("cyl"):
            cx, cy, cz, r, h, ax, ay, az = k["cyl"]
            tool = Part.makeCylinder(r, h, FreeCAD.Vector(cx, cy, cz), FreeCAD.Vector(ax, ay, az))
        else:
            tool = Part.makeBox(k["size"][0], k["size"][1], k["size"][2], FreeCAD.Vector(*k["corner"]))
        shape = shape.cut(tool)
        if before - shape.Volume <= 1e-9:
            raise ImportRefused(f"cut {k['name']} removes no wood")
    return shape.removeSplitter()


def _prove(world, sc_bodies, failed_comps=None, allow_fallback=False):
    out = {}
    failed_comps = failed_comps or {}
    for n, w in world.items():
        s = sc_bodies.get(n)
        sol = _fc_world_solid(w)
        if len(sol.Solids) != 1:
            raise ImportRefused(f"{n}: our rebuild gives {len(sol.Solids)} solids")
        why = None
        if n in failed_comps:
            why = "SolidCraft feature failed: " + "; ".join(f"{f}: {e}" for f, e in failed_comps[n])
        elif s is None:
            why = f"SolidCraft reports no body {n}"
        else:
            bb = sol.BoundBox
            mine = [bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax]
            theirs = [v / MM for v in s["bbox"]["min"] + s["bbox"]["max"]]
            dv = abs(sol.Volume - s["volume_mm3"] / MM ** 3) / max(sol.Volume, 1e-12)
            db = max(abs(a - b) for a, b in zip(mine, theirs))
            # SolidCraft measures a curved face to about 0.05 % of its own volume: round cuts (dowels, pins) get that much, boxes none
            import math
            round_vol = sum(math.pi * k["cyl"][3] ** 2 * k["cyl"][4] for k in w["cuts"] if k.get("cyl"))
            if db > 1e-6 or dv > 1e-6 + 2e-3 * round_vol / max(sol.Volume, 1e-12):
                why = f"{n}: our rebuild differs from SolidCraft's (bbox {db:.2e} in, volume {dv:.2e})"
        if why:
            if not allow_fallback:
                raise ImportRefused(why + " - refused")
            out[n] = dict(fallback="freecad", why=why, volume_in3=round(sol.Volume, 6), faces=len(sol.Faces), solid=sol)
            continue
        out[n] = dict(volume_in3=round(sol.Volume, 6), sc_volume_in3=round(s["volume_mm3"] / MM ** 3, 6), bbox_err_in=float(f"{db:.2e}"),
                      volume_rel_err=float(f"{dv:.2e}"), faces=len(sol.Faces), sc_faces=s.get("faces"))
    return out


def _log_fallbacks(export_path, world, fb, log_path):
    """the FreeCAD rebuild as a STEP (mm) the window can insert in place of the failed body, plus one bug-log line per body"""
    import time
    from .. import fc
    FreeCAD = fc.load()
    log_path = log_path or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "projects",
                                        "sc_fallbacks.jsonl")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    for n, p in fb.items():
        sol = p.pop("solid")
        step = os.path.splitext(export_path)[0] + f".fallback_{n}.step"
        sol.scale(MM, FreeCAD.Vector(0, 0, 0))
        sol.exportStep(step)
        p["step"] = step
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), design=os.path.abspath(export_path), body=n, why=p["why"],
                                    step=step, features=[k["name"] for k in world[n]["cuts"]] + [j["name"] for j in world[n]["joins"]])) + "\n")


def _definition(n, w, c):
    lo = w["box"][:3]
    hi = w["box"][3:]
    o = list(lo)
    base = w["base"]
    stock = [hi[i] - lo[i] for i in range(3)]
    if not w["joins"]:
        stock = list(base["size"])
    cuts = []
    for k in w["cuts"]:
        x0, y0, z0 = k["corner"]
        b = [_r(x0), _r(y0), _r(z0), _r(k["size"][0]), _r(k["size"][1]), _r(k["size"][2])]
        cuts.append(dict(name=k["name"], kind=k["kind"], why=_why(k["kind"], k["name"], k["size"]),
                         box=[_r(b[0] - o[0]), _r(b[1] - o[1]), _r(b[2] - o[2]), *b[3:]]))
        if k.get("cyl"):
            cx, cy, cz, r, h, ax, ay, az = k["cyl"]
            cuts[-1]["cyl"] = [_r(cx - o[0]), _r(cy - o[1]), _r(cz - o[2]), _r(r), _r(h), ax, ay, az]
    names = [k["name"] for k in cuts]
    if len(set(names)) != len(names):
        raise ImportRefused(f"{n}: two cuts share a name")
    dd = dict(cutlist=c.get("cutlist", n), stock=stock, cuts=cuts, adds=[], grain=c.get("grain", ""), setup=c.get("setup", "flat"),
              note=c.get("note", ""), source=f"SolidCraft component {n}")
    if c.get("structural"):
        dd["structural"] = True                                       # the strength light checks it (Joe's 225 lbf rule)
    lofts = [j for j in w["joins"] if j["kind"] == "loft"]           # a raised field: the base is the tongue; a tenon: stock less shoulders
    if lofts:
        by = base["corner"][1]
        dd["tongue"] = dict(y0=_r(by - o[1]), y1=_r(by + base["size"][1] - o[1]))
        for j in lofts:
            u0, w0, u1, w1 = j["base"]
            dd["adds"].append(dict(name=j["name"], kind="loft", why="raised field", base=[u0 - o[0], w0 - o[2], u1 - o[0], w1 - o[2]],
                                   y_base=_r(j["y_base"] - o[1]), rise=j["rise"], inset=j["inset"]))
    rl = c.get("relief")
    if rl:
        seat = next((k for k in w["cuts"] if k["name"] == rl["seat"]), None)
        if seat is None or seat["kind"] != "relief_seat":
            raise ImportRefused(f"{n}: relief seat {rl['seat']!r} is not one of its cuts")
        sx, sy, sz = seat["corner"]
        cw, depth, ch = seat["size"]
        if abs(sy - lo[1]) > 1e-9:
            raise ImportRefused(f"{n}: the relief seat must open on the part's front face")
        dd["relief"] = dict(name=rl.get("name", "relief"), key=rl["key"], center=[sx + cw / 2 - o[0], sz + ch / 2 - o[2]], size=[cw, ch],
                            depth=depth, face_y=0.0, seat=rl["seat"], note=rl.get("note", ""))
    return dd, o


def _check_mirror(n, w, src_name, dd, axis):
    """n must be the exact mirror (about its own axis) of the definition dd: same stock, every cut mirrored by name"""
    if axis not in AX:
        raise ImportRefused(f"{n}: mirror axis {axis!r}")
    a = AX[axis]
    lo, hi = w["box"][:3], w["box"][3:]
    stock = list(w["base"]["size"]) if not w["joins"] else [hi[i] - lo[i] for i in range(3)]
    if any(abs(stock[i] - dd["stock"][i]) > 1e-9 for i in range(3)):
        raise ImportRefused(f"{n}: stock {stock} differs from {src_name}'s {dd['stock']} - not a mirror")
    at = list(lo)
    at[a] = hi[a]                                           # world = at + diag(m) * local  (m = -1 on the mirror axis)
    mine = {k["name"]: k for k in w["cuts"]}
    if set(mine) != {c["name"] for c in dd["cuts"]}:
        raise ImportRefused(f"{n}: cuts {sorted(mine)} != {src_name}'s {sorted(c['name'] for c in dd['cuts'])}")
    for c in dd["cuts"]:
        x, y, z, dx, dy, dz = c["box"]
        lo_l, sz = [x, y, z], [dx, dy, dz]
        exp = [at[i] + lo_l[i] for i in range(3)]
        exp[a] = at[a] - (lo_l[a] + sz[a])
        k = mine[c["name"]]
        if max(abs(exp[i] - k["corner"][i]) for i in range(3)) > 1e-6 or max(abs(sz[i] - k["size"][i]) for i in range(3)) > 1e-6:
            raise ImportRefused(f"{n}: cut {c['name']} is not the mirror of {src_name}'s ({k['corner']} vs {exp})")
    return [_snap(v) for v in at]
