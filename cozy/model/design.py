"""Bodies and components like Fusion (plan 3g), on FreeCAD 1.1.

A DESIGN RECIPE (JSON, the true source - any part can be rebuilt clean into a fresh document):
  {"name": "Dresser Door", "units": "in", "params": {...},
   "components": {"door": {"type": "frame_panel_door"},                                    # a part type -> sub-components
                  "doors": {"children": [{"name": "door_1", "component": "door", "at": [x, y, z]}, ...]}},   # an assembly
   "root": "door", "shop": {"door/door_panel": {"species": "pine"}}, "reliefs": {"door_field": "<16-bit png>"}}

In FreeCAD:
  component           = App::Part (shop data as properties: CozyCutName, CozySpecies, CozyGrain, CozySetup, CozyQty)
  wood body           = CozyBody (ONE per finished wood component - enforced), tool bodies = CozyTool (hidden, flagged)
  first plain use     = the component's App::Part itself, placed in its parent
  other uses          = App::Link instances to it (change the definition, every copy follows)
  mirrored use        = App::Link with a negative ScaleVector - stays LINKED - plus CozySide "LEFT" for the handedness guard + CAM
Every command names its target (no "active component" trap); tree() gives every occurrence's local AND world box."""
import json
import math
import os
import re

import numpy as np

from .. import fc
from . import partlib, sheet as sheetmod

MIRROR = {"x": (-1, 1, 1), "y": (1, -1, 1), "z": (1, 1, -1), None: (1, 1, 1)}


def _safe(name):
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


class Occ:
    def __init__(self, name, comp, at, mirror=None, side=None, parent=None):
        self.name, self.comp, self.at, self.mirror, self.side, self.parent = name, comp, list(at), mirror, side, parent
        self.children = []
        self.obj = None                         # the FreeCAD object for this use (App::Part or App::Link)

    @property
    def path(self):
        return (self.parent.path + "/" if self.parent else "") + self.name

    def matrix(self):
        """4x4 local -> world (root) matrix: parent * translate(at) * scale(mirror)"""
        m = np.eye(4)
        m[:3, :3] = np.diag(MIRROR[self.mirror])
        m[:3, 3] = self.at
        return (self.parent.matrix() @ m) if self.parent else m

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


class Design:
    def __init__(self, recipe, base_dir=None):
        self.recipe = recipe
        self.base_dir = base_dir                  # the project folder: relief copies live in <project>/assets
        self.params = dict(recipe.get("params", {}))
        self.defs = {}            # key -> dict(kind 'part'|'assembly', ...)
        self._expand()

    # ------------------------------------------------------------------ recipe -> definitions + occurrence tree
    def _expand(self):
        comps = self.recipe["components"]
        for key, c in comps.items():
            if "type" in c:
                ptype = partlib.resolve(c, self.base_dir)
                pt = partlib.get(ptype)
                p = {k: self.params.get(k, v) for k, v in pt.DEFAULTS.items()}
                b = pt.build(p)
                kids = []
                for role, d in b["definitions"].items():
                    dk = f"{key}/{role}"
                    shop = dict(species=getattr(pt, "SPECIES", "pine"), grain=d.get("grain", ""), setup=d.get("setup", "flat"),
                                cutname=d.get("cutlist", role))
                    shop.update(self.recipe.get("shop", {}).get(dk, {}))
                    self.defs[dk] = dict(kind="part", part_type=ptype, role=role, data=d, shop=shop, owner=key)
                for o in b["occurrences"]:
                    kids.append(dict(name=o["name"], component=f"{key}/{o['component']}", at=o["at"], mirror=o.get("mirror"), side=o.get("side")))
                self.defs[key] = dict(kind="assembly", part_type=ptype, children=kids, joints=b["joints"], size=b["size"])
            else:
                self.defs[key] = dict(kind="assembly", children=c["children"], joints=c.get("joints", []))
        root_key = self.recipe["root"]
        self.root = Occ(self.recipe.get("root_name", root_key), root_key, [0, 0, 0])
        self._grow(self.root)

    def _grow(self, occ, depth=0):
        if depth > 12:
            raise RuntimeError("components nested deeper than 12 - a loop?")
        d = self.defs[occ.comp]
        for ch in d.get("children", []):
            if ch["component"] not in self.defs:
                raise KeyError(f"{occ.path}: unknown component {ch['component']}")
            o = Occ(ch["name"], ch["component"], ch.get("at", [0, 0, 0]), ch.get("mirror"), ch.get("side"), occ)
            occ.children.append(o)
            self._grow(o, depth + 1)

    def occurrences(self):
        return list(self.root.walk())

    def qty(self):
        q = {}
        for o in self.occurrences():
            q[o.comp] = q.get(o.comp, 0) + 1
        return q

    # ------------------------------------------------------------------ build into a FreeCAD document
    def build(self, doc_name=None, reliefs=None):
        FreeCAD = fc.load()
        from . import fcobjects as fo
        doc = FreeCAD.newDocument(_safe(doc_name or self.recipe["name"]))
        notes = {}
        for d in self.defs.values():
            if d.get("part_type"):
                notes.update({k: n for k, (v, n) in partlib.get(d["part_type"]).PARAMS.items()})
        all_p = {}
        for d in self.defs.values():
            if d["kind"] == "assembly" and d.get("part_type"):
                pt = partlib.get(d["part_type"])
                all_p.update({k: self.params.get(k, v) for k, v in pt.DEFAULTS.items()})
        all_p.update(self.params)
        sh = sheetmod.create(doc, all_p, notes)
        qty = self.qty()
        from .relief import locate
        reliefs = dict(reliefs or self.recipe.get("reliefs", {}))
        if self.base_dir:
            reliefs = {k: (v if os.path.isabs(v) else os.path.join(self.base_dir, v)) for k, v in reliefs.items()}
        reliefs = {k: locate(v) for k, v in reliefs.items()}
        self.relief_paths = reliefs                 # slot -> the file this build used (renders and CAM read the same one)
        self.fobj = {}                              # def key -> App::Part
        for key, d in self.defs.items():
            part = doc.addObject("App::Part", "C_" + _safe(key))
            part.Label = key.split("/")[-1]
            for nm, val in (("CozyComponent", key), ("CozyKind", d["kind"])):
                part.addProperty("App::PropertyString", nm, "Cozy", "")
                setattr(part, nm, val)
            if d["kind"] == "part":
                s = d["shop"]
                for nm, val in (("CozyCutName", s["cutname"]), ("CozySpecies", s["species"]), ("CozyGrain", s["grain"]), ("CozySetup", s["setup"])):
                    part.addProperty("App::PropertyString", nm, "Cozy shop data", "")
                    setattr(part, nm, val)
                part.addProperty("App::PropertyInteger", "CozyQty", "Cozy shop data", "counted from the instances")
                part.CozyQty = qty.get(key, 0)
                tools = []
                for c in d["data"]["cuts"]:
                    t = doc.addObject("Part::FeaturePython", "T_" + _safe(key) + "_" + _safe(c["name"]))
                    fo.CozyTool(t, d["part_type"], d["role"], c["name"], sh)
                    t.Label = f"{part.Label} tool {c['name']}"
                    part.addObject(t)
                    tools.append(t)
                b = doc.addObject("Part::FeaturePython", "B_" + _safe(key))
                fo.CozyBody(b, d["part_type"], d["role"], sh, tools)
                b.Label = f"{part.Label} body"
                part.addObject(b)
                rl = d["data"].get("relief")
                if rl:
                    img = reliefs.get(rl["key"], "")
                    r = doc.addObject("Part::FeaturePython", "R_" + _safe(key) + "_" + _safe(rl["name"]))
                    fo.CozyRelief(r, img, rl["size"], rl["center"], rl["depth"], rl["face_y"], rl["seat"])
                    r.Label = f"{part.Label} relief {rl['name']}"
                    part.addObject(r)
            self.fobj[key] = part
        # a component DEFINITION holds its children once: the first plain use is the child's own App::Part, the rest are links
        placed, lib = {self.root.comp}, None
        child_obj = {}
        for key, d in self.defs.items():
            if d["kind"] != "assembly":
                continue
            for i, ch in enumerate(d["children"]):
                if ch["component"] not in placed and not ch.get("mirror"):
                    obj = self.fobj[ch["component"]]
                    placed.add(ch["component"])
                else:
                    obj = doc.addObject("App::Link", "L_" + _safe(key) + "_" + _safe(ch["name"]))
                    obj.LinkedObject = self.fobj[ch["component"]]
                    obj.ScaleVector = FreeCAD.Vector(*MIRROR[ch.get("mirror")])
                    obj.Label = ch["name"]
                obj.Placement = FreeCAD.Placement(FreeCAD.Vector(*ch.get("at", [0, 0, 0])), FreeCAD.Rotation())
                for nm, val in (("CozyUse", ch["name"]), ("CozySide", ch.get("side") or ""), ("CozyMirror", ch.get("mirror") or "")):
                    if nm not in obj.PropertiesList:
                        obj.addProperty("App::PropertyString", nm, "Cozy", "")
                    setattr(obj, nm, val)
                self.fobj[key].addObject(obj)
                child_obj[(key, i)] = obj
        self.root.obj = self.fobj[self.root.comp]
        for o in self.root.walk():
            if o is self.root:
                continue
            i = next(k for k, ch in enumerate(self.defs[o.parent.comp]["children"]) if ch["name"] == o.name)
            o.obj = child_obj[(o.parent.comp, i)]
        for key, part in self.fobj.items():
            if key not in placed:                       # only mirrored uses: keep the definition in a hidden library group
                if lib is None:
                    lib = doc.addObject("App::DocumentObjectGroup", "Library")
                    lib.Label = "Component definitions (mirrored-only)"
                lib.addObject(part)
        self.sketches = {}
        sh.recompute()                                    # the sketches' formulas read the sheet's values
        for key, d in self.defs.items():                 # part-type layout skeletons (fully constrained, driven by the sheet)
            if d["kind"] == "assembly" and d.get("part_type") and hasattr(partlib.get(d["part_type"]), "sketches"):
                grp = doc.addObject("App::DocumentObjectGroup", "Skeleton_" + _safe(key))
                grp.Label = f"{key} layout sketches"
                for nm, (sk, r) in partlib.get(d["part_type"]).sketches(doc, sh).items():
                    grp.addObject(sk.obj)
                    self.sketches[f"{key}/{nm}"] = (sk, r)
        doc.recompute()
        from .sketch import preflight
        loose = preflight(doc)
        if loose:
            raise RuntimeError(f"sketches not fully constrained: {loose}")
        bad = [o.Label for o in doc.Objects if "Invalid" in o.State or "Error" in o.State]
        if bad:
            raise RuntimeError(f"recompute failed on {bad}")
        self.doc, self.sheet = doc, sh
        return doc

    # ------------------------------------------------------------------ queries (read-only)
    def body(self, key):
        return self.doc.getObject("B_" + _safe(key))

    def tools(self, key):
        return list(self.body(key).Tools)

    def proof(self, key):
        return json.loads(self.body(key).Proof)

    def world_box(self, occ, local_box):
        x0, y0, z0, x1, y1, z1 = local_box
        M = occ.matrix()
        pts = np.array([[x, y, z, 1.0] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]) @ M.T
        return [round(float(v), 6) for v in (*pts[:, :3].min(0), *pts[:, :3].max(0))]

    def world_shape(self, occ, shape):
        """shape (component local) -> world, through the occurrence chain (mirrors included)."""
        FreeCAD = fc.load()
        M = occ.matrix()
        m = FreeCAD.Matrix(*[float(v) for v in M.flatten()])
        return shape.transformGeometry(m) if np.linalg.det(M[:3, :3]) < 0 else shape.transformed(m)

    def tree(self):
        """The whole tree as JSON: every occurrence with local + world box, volume, body counts, link/mirror state, shop data, joints."""
        def node(o, in_link=False):
            d = self.defs[o.comp]
            lk = o.obj is not None and o.obj.TypeId == "App::Link"
            n = dict(name=o.name, path=o.path, component=o.comp, kind=d["kind"], linked=lk or in_link, mirrored=o.mirror, side=o.side,
                     at=o.at)
            if d["kind"] == "part":
                b = self.body(o.comp)
                bb = b.Shape.BoundBox
                lb = [bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax]
                n.update(local_box=[round(v, 6) for v in lb], world_box=self.world_box(o, lb), volume=round(b.Shape.Volume, 6),
                         bodies=dict(wood=1, tool=len(b.Tools)), shop=d["shop"], proof=json.loads(b.Proof))
            else:
                n["children"] = [node(c, lk or in_link) for c in o.children]
                if d.get("joints"):
                    n["joints"] = d["joints"]
            return n
        return node(self.root)

    def cut_list(self):
        """one row per wood component definition, qty from its instances (LEFT and mirrored uses share a blank size).
        Keeps numeric T, W, L intact while providing clean fractional display strings (T_frac, W_frac, L_frac, size)."""
        from ..units import frac_in, shop_frac
        q = self.qty()
        rows = []
        for key, d in self.defs.items():
            if d["kind"] != "part" or not q.get(key):
                continue
            t, w, l = _txwxl(d["data"]["stock"], d["shop"]["grain"])
            uses = [o for o in self.occurrences() if o.comp == key]
            rows.append(dict(component=key, part=d["shop"]["cutname"], qty=q[key], T=t, W=w, L=l,
                             T_frac=frac_in(t), W_frac=frac_in(w), L_frac=frac_in(l),
                             size=f"{shop_frac(t)} x {shop_frac(w)} x {shop_frac(l)} in",
                             species=d["shop"]["species"],
                             grain=d["shop"]["grain"], setup=d["shop"]["setup"], uses=[o.path + (" (LEFT, mirrored)" if o.side == "LEFT" else
                                                                                          " (mirrored)" if o.mirror else "") for o in uses]))
        return rows


def _txwxl(stock, grain):
    """finished T x W x L with L along the grain axis"""
    ax = {"x": 0, "y": 1, "z": 2}.get(grain)
    dims = list(stock)
    if ax is None:
        s = sorted(dims)
        return s[0], s[1], s[2]
    L = dims[ax]
    rest = sorted(dims[i] for i in range(3) if i != ax)
    return rest[0], rest[1], L


def frac(v, den=64):
    """inches -> shop fraction (nearest 1/64) - see cozy.units"""
    from ..units import frac as f
    return f(v, den)
