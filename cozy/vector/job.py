"""The VECTOR JOB document (M3): a sign, a plaque, a nested sheet ... anything cut from vectors on the flat bed.

recipe.json of a vector job (kind "vector_job"):
  name, material, units "in"
  stock     {w, h, t, x, y}   the blank; x, y = its front-left corner in G54 (G54 X0 Y0 = the front-left FENCE corner, Z0 = blank top).
                              The default x = y = 2: the blank goes 2 in off both fences with the machined 2x3x4 block (shop setup).
  holddown  {kind: "screws" | "clamps" | "vacudogs", points: [[x, y], ...] (blank coords), r}   -> CozyCheck keep-outs
  objects   [{id, type: text | single_line | rect | circle | vectors | import, ...}]   in BLANK coordinates (0, 0 = blank corner)
  ops       [{id, type: profile | pocket | drill | vcarve | engrave, objects: [ids], label, + the op's own fields}]
  cam       {date, overrides: {op_id: {field: value}}}      Joe's choices (they win, are remembered, turn the op yellow)

Objects are kept PARAMETRIC (a text object stores its words + font + size), so changing the words re-makes the vectors and the lights
go yellow. Imported files are copied into the document's assets folder and referenced by path + sha256."""
import copy
import math
import hashlib
import json
import os
import shutil

import numpy as np

from ..units import parse as _size
from . import geom as G
from . import text as TX

OP_TYPES = ("profile", "pocket", "drill", "vcarve", "engrave", "chamfer", "fluting", "prism", "texture", "moulding", "inlay", "relief", "dado",
            "clear", "halftone", "turned", "dovetail_bit", "rotary3d", "twist", "sliding_dovetail")
OBJ_TYPES = ("text", "single_line", "rect", "circle", "vectors", "import")
D_TYPES = ("zlevel", "pocket3d", "adaptive3d", "parallel", "contour", "horizontal", "flat", "scallop", "pencil", "spiral", "radial",
           "morphed_spiral", "steep_shallow", "corner", "project", "adaptive", "face", "bore", "photo_vcarve", "custom")   # checklist D 10-20
D_TYPES = D_TYPES + ("ramp", "morph", "blend", "profile3d")                                                     # full coverage, batch 2
D_TYPES = D_TYPES + ("slot",)                                                                                    # full coverage, batch 3
D_TYPES = D_TYPES + ("indexed", "four_turn")                                                                     # batch 4 + 4-Sided Turn Method
OP_TYPES = OP_TYPES + D_TYPES
D_NO_OBJECTS = D_TYPES[:14] + ("face", "photo_vcarve", "custom", "ramp", "morph", "blend", "profile3d")   # 3D on the whole model, the face, a picture, NC
D_NO_OBJECTS = D_NO_OBJECTS + ("indexed", "four_turn")                       # (indexed at X/A; four_turn builds 4 indexed 90-deg setups)


def new_recipe(name, w, h, t, material="pine", x=2.0, y=2.0):
    w, h, t = float(w), float(h), float(t)
    if not (0 < w <= 47.5 - x and 0 < h <= 47.5 - y):
        raise ValueError(f"a {w} x {h} blank at ({x}, {y}) does not fit the 47.5 x 47.5 bed - tile it (tile_plan)")
    if not 0.0625 <= t <= 10.0:
        raise ValueError(f"stock thickness {t} in is outside 1/16 .. 10 in")
    return dict(kind="vector_job", name=str(name), units="in", material=material, stock=dict(w=w, h=h, t=t, x=float(x), y=float(y)),
                holddown=dict(kind="screws", points=[], r=0.25), objects=[], ops=[], cam=dict(overrides={}))


def new_rotary_recipe(name, dia, length, material="pine"):
    """a ROTARY job: the drawing is the blank's development - X 0 .. length along the axis, Y 0 .. pi x diameter around it"""
    dia, length = float(dia), float(length)
    if not (0.5 <= dia <= 14.0):
        raise ValueError(f"diameter {dia} in: the Revolution swings 14 in")
    if not (1.0 <= length <= 37.25):
        raise ValueError(f"length {length} in: the Revolution takes 37-1/4 in")
    # (the flat recipe caps a board at 4 in thick; the radius here is not a board - 10-22 L13b: an 11 in blank was refused as "5.625 thick")
    r = new_recipe(name, min(length, 45.0), min(math.pi * dia, 45.0), min(dia / 2.0, 4.0), material, 0.0, 0.0)
    r["stock"].update(w=length, h=math.pi * dia, t=dia / 2.0)
    r["rotary"] = dict(dia=dia, length=length)
    return r


def is_vector_job(recipe):
    return recipe.get("kind") == "vector_job"


def _sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def add_object(recipe, obj, store=None, doc=None):
    r = copy.deepcopy(recipe)
    obj = dict(obj)
    t = obj.get("type")
    if t not in OBJ_TYPES:
        raise ValueError(f"object type {t!r}: one of {OBJ_TYPES}")
    oid = str(obj.get("id") or f"{t}{len(r['objects']) + 1}")
    if any(o["id"] == oid for o in r["objects"]):
        raise ValueError(f"there is already an object {oid!r}")
    obj["id"] = oid
    if t == "import":
        src = obj.pop("path")
        if not os.path.exists(src):
            raise FileNotFoundError(src)
        sha = _sha_file(src)
        rel = f"assets/{oid}_{sha[:8]}{os.path.splitext(src)[1].lower()}"
        if store is not None:
            dst = store.p(doc, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        obj.update(file=rel, sha256=sha, source=src)
    expand(r, obj, store, doc)                                  # proves the object makes vectors before it is saved
    r["objects"].append(obj)
    return r


def expand(recipe, obj, store=None, doc=None):
    """an object -> vectors in BLANK coordinates (+ provenance)"""
    t = obj["type"]
    if t == "text":
        o = TX.outline(obj["text"], obj.get("font", "arial bold"), float(obj.get("height", 1.0)), float(obj.get("x", 0)), float(obj.get("y", 0)),
                       obj.get("align", "left"), float(obj.get("spacing", 1.0)), layer=obj["id"])
        return o["vectors"], dict(font_sha=o["font_sha"])
    if t == "single_line":
        o = TX.single_line(obj["text"], float(obj.get("height", 1.0)), float(obj.get("x", 0)), float(obj.get("y", 0)), obj.get("align", "left"),
                           layer=obj["id"])
        return o["vectors"], dict(font_sha=o["font_sha"])
    if t == "rect":
        return [G.rect(float(obj["x0"]), float(obj["y0"]), float(obj["x1"]), float(obj["y1"]), obj["id"], float(obj.get("r", 0.0)))], {}
    if t == "circle":
        c = G.Point(float(obj["x"]), float(obj["y"])).buffer(float(obj["d"]) / 2.0, quad_segs=64)
        return [dict(layer=obj["id"], closed=True, pts=np.round(np.asarray(c.exterior.coords)[:-1], 6).tolist())], {}
    if t == "vectors":
        return [dict(v, layer=obj["id"]) for v in obj["vectors"]], {}
    if t == "import":
        from ..io import vectors as IV
        path = store.p(doc, *obj["file"].split("/")) if store is not None else obj.get("source")
        d = IV.read(path)
        vs = [v for v in d["paths"] if not obj.get("layers") or v["layer"] in obj["layers"]]
        vs = G.transform(vs, dx=float(obj.get("dx", 0)), dy=float(obj.get("dy", 0)), scale=float(obj.get("scale", 1.0)),
                         rotate_deg=float(obj.get("rotate", 0.0)))
        return [dict(v, layer=f"{obj['id']}:{v['layer']}") for v in vs], dict(sha256=obj["sha256"], warnings=d.get("warnings", []))
    raise ValueError(t)


def vectors_of(recipe, ids, store=None, doc=None, shift=True):
    """the vectors of the named objects; shift=True moves them into G54 (blank corner at stock x, y)"""
    objs = {o["id"]: o for o in recipe["objects"]}
    out, prov = [], {}
    for i in ids:
        if i not in objs:
            raise KeyError(f"no object {i!r} (have {sorted(objs)})")
        vs, p = expand(recipe, objs[i], store, doc)
        out += vs
        prov[i] = p
    if shift:
        st = recipe["stock"]
        out = G.transform(out, dx=st["x"], dy=st["y"])
    return out, prov


def add_op(recipe, op):
    r = copy.deepcopy(recipe)
    op = dict(op)
    if op.get("type") not in OP_TYPES:
        raise ValueError(f"op type {op.get('type')!r}: one of {OP_TYPES}")
    if not op.get("objects") and op.get("type") not in ("relief", "halftone", "turned", "rotary3d", "twist", "dovetail_bit") + D_NO_OBJECTS:
        raise ValueError("an op needs the objects it works on")
    op["objects"] = list(op.get("objects") or [])
    known = {o["id"] for o in r["objects"]}
    miss = [o for o in op["objects"] if o not in known]
    if miss:
        raise KeyError(f"no objects {miss}")
    op["id"] = str(op.get("id") or f"op{len(r['ops']) + 1}")
    if any(o["id"] == op["id"] for o in r["ops"]):
        raise ValueError(f"there is already an op {op['id']!r}")
    op.setdefault("label", op["type"].capitalize())
    r["ops"].append(op)
    return r


def summary(recipe, store=None, doc=None):
    objs = []
    for o in recipe["objects"]:
        vs, _ = expand(recipe, o, store, doc)
        objs.append(dict(id=o["id"], type=o["type"], vectors=len(vs), closed=sum(1 for v in vs if v.get("closed")), bbox=G.bbox(vs) if vs else None,
                         **{k: o[k] for k in ("text", "font", "height", "file") if k in o}))
    return dict(name=recipe["name"], stock=recipe["stock"], material=recipe.get("material"), holddown=recipe.get("holddown"), objects=objs,
                ops=recipe["ops"])


def canon(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------ vector editing (7b)
EDITS = ("offset", "weld", "trim", "fillet", "outline", "dogbone", "dogbone_out", "resize_circles", "box_around", "radius")


def edit_vectors(recipe, op, ids, new_id, distance=0.125, store=None, doc=None, params=None):
    """a NEW vectors object from existing ones (the originals stay): offset (+ out / - in) | weld (union) | trim (the first object minus
    the rest) | fillet (round every corner by `distance`) | outline (the region's boundary as plain vectors) | resize_circles (dia,
    new_dia, tol) | box_around (off_x, off_y, r) | radius (inside, outside - each corner kind its own radius). The last three are Cozy
    CAD's own versions of the VCarve gadgets Circle Resize, Square Around and Radius All Corners (cozy/vector/gadgets.py)."""
    from shapely.ops import unary_union
    from . import gadgets as GD
    if op not in EDITS:
        raise ValueError(f"edit: one of {EDITS}")
    q = dict(params or {})
    objs = {o["id"]: o for o in recipe["objects"]}
    regs, allv = [], []
    for i in ids:
        if i not in objs:
            raise KeyError(i)
        vs, _ = expand(recipe, objs[i], store, doc)
        allv += vs
        regs.append(G.regions(vs))
    d = _size(distance)
    if op in ("resize_circles", "box_around"):
        if op == "resize_circles":
            dia, new_dia, tol = _size(q["dia"]), _size(q["new_dia"]), _size(q.get("tol", 0.005))
            vecs, n = GD.resize_circles(allv, dia, new_dia, tol)
            if not n:
                raise ValueError(f"no circle {q['dia']} in (+/- {q.get('tol', 0.005)}) in {list(ids)}")
            made = dict(edit=op, of=list(ids), dia=dia, new_dia=new_dia, resized=n)
        else:
            off_x = _size(q.get("off_x", d))
            off_y = _size(q.get("off_y", off_x))
            rad = _size(q.get("r", 0.0))
            vecs = GD.box_around(allv, off_x, off_y, rad)
            made = dict(edit=op, of=list(ids), off_x=off_x, off_y=off_y)
        vecs = [dict(closed=bool(v.get("closed")), pts=[list(map(float, p)) for p in v["pts"]]) for v in vecs]
        return add_object(recipe, dict(type="vectors", id=new_id, vectors=vecs, made_by=made), store, doc)
    if op == "radius":
        g = GD.radius_corners(unary_union(regs), _size(q.get("inside", 0.0)), _size(q.get("outside", 0.0)))
    elif op == "offset":
        g = G.offset(unary_union(regs), d)
    elif op == "weld":
        g = unary_union(regs)
    elif op == "trim":
        g = regs[0].difference(unary_union(regs[1:])) if len(regs) > 1 else regs[0]
    elif op == "fillet":
        g = unary_union(regs).buffer(-d, join_style="round", quad_segs=G.QUAD).buffer(d, join_style="round", quad_segs=G.QUAD)
        g = g.buffer(d, join_style="round", quad_segs=G.QUAD).buffer(-d, join_style="round", quad_segs=G.QUAD)
    elif op in ("dogbone", "dogbone_out"):
        from .extras import dogbones
        g = dogbones(unary_union(regs), d, "inside" if op == "dogbone" else "outside")
    else:
        g = unary_union(regs)
    if g.is_empty:
        raise ValueError(f"{op} left nothing")
    vecs = [dict(closed=True, pts=v["pts"]) for v in G.from_polygon(g)]
    return add_object(recipe, dict(type="vectors", id=new_id, vectors=vecs, made_by=dict(edit=op, of=list(ids), distance=d)), store, doc)


# ------------------------------------------------------------------------------------------------ toolpath templates (7b)
def template_from(recipe, name):
    """the job's ops without their objects (each op remembers the TYPE of object it ran on) + Joe's choices"""
    kinds = {o["id"]: o["type"] for o in recipe["objects"]}
    ops = []
    for op in recipe["ops"]:
        o = {k: v for k, v in op.items() if k not in ("objects", "id")}
        o["on"] = [kinds[i] for i in op["objects"]]
        o["choices"] = recipe.get("cam", {}).get("overrides", {}).get(op["id"], {})
        ops.append(o)
    return dict(name=name, ops=ops, from_job=recipe["name"])


def template_apply(recipe, tpl, mapping):
    """mapping: template op index (as text) -> the object ids it runs on in THIS job"""
    r = copy.deepcopy(recipe)
    for k, o in enumerate(tpl["ops"]):
        ids = mapping.get(str(k)) or mapping.get(k)
        if not ids:
            continue
        op = {key: v for key, v in o.items() if key not in ("on", "choices")}
        op["objects"] = list(ids)
        r = add_op(r, op)
        if o.get("choices"):
            r.setdefault("cam", {}).setdefault("overrides", {})[r["ops"][-1]["id"]] = dict(o["choices"])
    return r
