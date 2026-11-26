"""FreeCAD document objects for Bois D'Arc Design (Part::FeaturePython proxies). Saved in the .FCStd by module path, so the workbench (or
cozy.fc) must make `cozy` importable before a document is opened.

CozyTool   - a named TOOL BODY (cutter): hidden, never in the cut list or CAM as wood. Its shape comes from the part type.
CozyBody   - the ONE wood body of a component = base (stock, or tongue + adds) minus its tool bodies. Every execute PROVES itself
             (Fusion lesson 3c-1): each tool body must remove wood, the result must be ONE valid solid, and the volume must equal
             base - removed. A failure raises (FreeCAD marks the object invalid) instead of silently keeping a wrong shape.
CozyRelief - a carved relief: a 16-bit heightmap + size + depth; shows a light mesh-like surface, CAM always reads the full map."""
import json

from . import partlib, sheet as sheetmod


def _add(obj, typ, name, group, doc, default=None, hidden=False):
    if name not in obj.PropertiesList:
        obj.addProperty(typ, name, group, doc)
        if default is not None:
            setattr(obj, name, default)
    if hidden:
        obj.setEditorMode(name, 1)


class _Base:
    def __init__(self, obj):
        obj.Proxy = self

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def onDocumentRestored(self, obj):
        obj.Proxy = self


def definition(obj):
    params = sheetmod.read(obj.Sheet)
    return partlib.get(obj.PartType).build(params)["definitions"][obj.Role]


class CozyTool(_Base):
    def __init__(self, obj, part_type, role, feature, sheet):
        super().__init__(obj)
        _add(obj, "App::PropertyString", "PartType", "Cozy", "part type generator", part_type)
        _add(obj, "App::PropertyString", "Role", "Cozy", "component definition in the part type", role)
        _add(obj, "App::PropertyString", "Feature", "Cozy", "stable feature name", feature)
        _add(obj, "App::PropertyString", "Kind", "Cozy", "mortise | rabbet | tenon_shoulder | relief_seat ...", "")
        _add(obj, "App::PropertyString", "Why", "Cozy", "what the cut is for", "")
        _add(obj, "App::PropertyBool", "CozyTool", "Cozy", "tool body: never wood, never in the cut list", True)
        _add(obj, "App::PropertyLink", "Sheet", "Cozy", "parameter sheet", sheet)

    def execute(self, obj):
        import FreeCAD
        import Part
        d = definition(obj)
        c = next((c for c in d["cuts"] if c["name"] == obj.Feature), None)
        if c is None:
            raise RuntimeError(f"{obj.Label}: feature {obj.Feature} is gone from part type {obj.PartType}/{obj.Role}")
        x, y, z, dx, dy, dz = c["box"]
        obj.Kind, obj.Why = c["kind"], c["why"]
        if c.get("cyl"):                                  # a round hole (shelf pin, hardware, dogbone): centre, radius, depth, axis
            cx, cy, cz, r, h, ax, ay, az = c["cyl"]
            obj.Shape = Part.makeCylinder(r, h, FreeCAD.Vector(cx, cy, cz), FreeCAD.Vector(ax, ay, az))
        else:
            obj.Shape = Part.makeBox(dx, dy, dz, FreeCAD.Vector(x, y, z))


class CozyBody(_Base):
    def __init__(self, obj, part_type, role, sheet, tools):
        super().__init__(obj)
        _add(obj, "App::PropertyString", "PartType", "Cozy", "part type generator", part_type)
        _add(obj, "App::PropertyString", "Role", "Cozy", "component definition in the part type", role)
        _add(obj, "App::PropertyLink", "Sheet", "Cozy", "parameter sheet", sheet)
        _add(obj, "App::PropertyLinkList", "Tools", "Cozy", "tool bodies cut from this body", tools)
        _add(obj, "App::PropertyBool", "CozyWood", "Cozy", "a finished wood body", True)
        _add(obj, "App::PropertyString", "Proof", "Cozy", "JSON: what the last rebuild proved", "", hidden=True)

    def execute(self, obj):
        import FreeCAD
        import Part
        d = definition(obj)
        if d.get("route") == "body":                      # a SolidCraft part read as its exact body (cozy.sc.body_route)
            self._exact_body(obj, d)
            return
        sx, sy, sz = d["stock"]
        if d.get("tongue"):
            t = d["tongue"]
            base = Part.makeBox(sx, t["y1"] - t["y0"], sz, FreeCAD.Vector(0, t["y0"], 0))
        else:
            base = Part.makeBox(sx, sy, sz)
        for a in d.get("adds", []):
            if a["kind"] == "loft":
                pt = partlib.get(obj.PartType)
                base = base.fuse(pt.loft_field(Part, FreeCAD.Vector, a)).removeSplitter()
        v0 = base.Volume
        shape, removed = base, {}
        for t in obj.Tools:
            before = shape.Volume
            shape = shape.cut(t.Shape)
            removed[t.Feature] = round(before - shape.Volume, 6)
            if removed[t.Feature] <= 1e-6:
                raise RuntimeError(f"{obj.Label}: tool body {t.Feature} removed NO wood (a cut that vanished)")
        shape = shape.removeSplitter()
        sol = shape.Solids
        if len(sol) != 1 or not shape.isValid():
            raise RuntimeError(f"{obj.Label}: rebuild gave {len(sol)} solids, valid={shape.isValid()} - one wood body per part")
        if abs(v0 - sum(removed.values()) - shape.Volume) > 1e-4:
            raise RuntimeError(f"{obj.Label}: volume does not add up (base {v0:.5f} - removed {sum(removed.values()):.5f} != {shape.Volume:.5f})")
        obj.Shape = sol[0]
        bb = sol[0].BoundBox
        obj.Proof = json.dumps(dict(volume=round(sol[0].Volume, 6), base=round(v0, 6), removed=removed, solids=1, faces=len(sol[0].Faces),
                                    box=[round(v, 6) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)]))


    @staticmethod
    def _exact_body(obj, d):
        """SolidCraft's own STEP of the part (mm, design frame) -> inches, moved to the definition's frame (its box min at 0)"""
        import os
        import FreeCAD
        import Part
        bd = d["body"]
        src = obj.PartType[3:] if obj.PartType.startswith("sc:") else ""
        step = os.path.join(os.path.dirname(src), bd["dir"], bd["step"])
        if not os.path.exists(step):
            raise RuntimeError(f"{obj.Label}: the exact body {step} is missing - Send the design again")
        shape = Part.Shape()
        shape.read(step)
        shape.scale(1 / 25.4, FreeCAD.Vector(0, 0, 0))
        o = bd["origin_in"]
        shape.translate(FreeCAD.Vector(-o[0], -o[1], -o[2]))
        sol = shape.Solids
        if len(sol) != 1:
            raise RuntimeError(f"{obj.Label}: the exact body has {len(sol)} solids - one wood body per part")
        obj.Shape = sol[0]
        bb = sol[0].optimalBoundingBox()
        obj.Proof = json.dumps(dict(volume=round(sol[0].Volume, 6), route="body", step=bd["step"], solids=1, faces=len(sol[0].Faces),
                                    box=[round(v, 6) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)]))


class CozyRelief(_Base):
    """Heightmap relief seated on a body face. The shape shown is a coarse ruled surface (0.1 in grid) - CAM never uses it."""

    def __init__(self, obj, image, size, center, depth, face_y, seat):
        super().__init__(obj)
        _add(obj, "App::PropertyFile", "Heightmap", "Cozy", "16-bit PNG heightmap (white = high)", image)
        _add(obj, "App::PropertyFloatList", "Size", "Cozy", "width, height (in)", list(size))
        _add(obj, "App::PropertyFloatList", "Center", "Cozy", "centre (u, v) on the face, component local x, z", list(center))
        _add(obj, "App::PropertyFloat", "Depth", "Cozy", "relief depth: map 0 = seat floor, 1 = depth above it", depth)
        _add(obj, "App::PropertyFloat", "FaceY", "Cozy", "local y of the face the relief rises to", face_y)
        _add(obj, "App::PropertyString", "Seat", "Cozy", "tool body (pocket) the relief sits in", seat)
        _add(obj, "App::PropertyBool", "CozyReliefFlag", "Cozy", "a relief (not a wood body)", True)

    def execute(self, obj):
        import FreeCAD
        import Part
        from . import relief as rl
        h = rl.load_map(obj.Heightmap)
        w, ht = obj.Size
        nx, ny = max(2, int(w / 0.1) + 1), max(2, int(ht / 0.1) + 1)
        g = rl.resample(h, nx, ny)
        cu, cv = obj.Center
        u0, v0 = cu - w / 2, cv - ht / 2
        pts = [[FreeCAD.Vector(u0 + w * i / (nx - 1), obj.FaceY + obj.Depth * (1 - float(g[j, i])), v0 + ht * j / (ny - 1))
                for i in range(nx)] for j in range(ny)]
        faces = []
        for j in range(ny - 1):
            faces.append(Part.makeRuledSurface(Part.makePolygon(pts[j]), Part.makePolygon(pts[j + 1])))
        obj.Shape = Part.makeCompound(faces)
