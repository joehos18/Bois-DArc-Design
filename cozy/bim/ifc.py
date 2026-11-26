"""IFC4 save + open (Bois D'Arc Design BIM, 10-20) - how the house goes to an architect, an engineer or a builder's software, and comes back.

  save(b, path)            the building -> an IFC4 file in INCHES (areas in square feet): project -> site -> building -> one storey
                           per level; walls with their layers (siding, sheathing, studs, drywall), door + window openings cut through
                           them, floors, roofs (one slab per slope), stairs, rooms, built-ins, and the framing members if framed=True
  open(path)               an IFC file -> the building. A file WE wrote carries every element's recipe ("CozyCAD_Recipe"), so it comes
                           back exactly; a file from somebody else's program is read from the plain IFC (walls, doors, windows, rooms,
                           floors, roofs, stairs) as near as it can be, and b["ifc_import_notes"] says what could not be read
  round_trip(b, folder)    save -> open -> compare, twice: once with our recipes, once reading only the plain IFC (an architect's file)
  freecad_check(path)      a second, independent reader opens the file (FreeCAD 1.1's own IFC importer; IfcOpenShell's geometry
                           engine as the fallback) and counts what it finds

Our own code on IfcOpenShell (LGPL). Geometry comes straight from geometry.py's prisms: each prism is one IfcExtrudedAreaSolid (a hip
facet is its slab intersected with the facet's plan outline). GlobalIds are made from the building name + the element id, so the same
house saved twice keeps the same ids (another program can then tell what changed)."""
import collections
import copy
import json
import math
import os
import re
import subprocess
import uuid

import numpy as np

from . import geometry as G
from . import model as M

COZY_PSET = "CozyCAD_Recipe"
COLLS = ("walls", "openings", "floors", "roofs", "stairs", "rooms", "builtins")
NS = uuid.UUID("6f1b1f2e-8c55-4c1a-9a7e-0c02f7c0ad10")          # Bois D'Arc Design's GlobalId namespace (never change it)
SIXTEENTH = 1.0 / 16.0
INCH_M = 0.0254
NO_WINDOW = 0x08000000                                           # CREATE_NO_WINDOW: no console pops up on Joe's screen

ROOF_KIND = {"gable": "GABLE_ROOF", "hip": "HIP_ROOF", "shed": "SHED_ROOF"}
SWING = {"in-left": "SINGLE_SWING_LEFT", "in-right": "SINGLE_SWING_RIGHT", "out-left": "SINGLE_SWING_LEFT", "out-right": "SINGLE_SWING_RIGHT"}
MEMBER_TYPES = {"BRACE", "CHORD", "COLLAR", "MEMBER", "MULLION", "PLATE", "POST", "PURLIN", "RAFTER", "STRINGER", "STRUT", "STUD"}
# framing.py's roles -> IfcMemberTypeEnum (the rest go USERDEFINED; ObjectType always carries our role)
MEMBER_ROLE = {"stud": "STUD", "gable_stud": "STUD", "king": "STUD", "jack": "STUD", "cripple": "STUD", "plate_bottom": "PLATE",
               "plate_top": "PLATE", "plate_cap": "PLATE", "sill": "PLATE", "rafter": "RAFTER", "brace": "BRACE", "post": "POST",
               "collar": "COLLAR", "purlin": "PURLIN"}


def _ifc():
    import ifcopenshell
    import ifcopenshell.api
    import ifcopenshell.api.context
    import ifcopenshell.api.project
    import ifcopenshell.api.root
    import ifcopenshell.api.unit
    import ifcopenshell.guid
    import ifcopenshell.util.element
    import ifcopenshell.util.placement
    import ifcopenshell.util.unit
    return ifcopenshell


def guid(name, key):
    """the element's GlobalId: the same building name + key always gives the same id"""
    return _ifc().guid.compress(uuid.uuid5(NS, f"{name}|{key}").hex)


# ------------------------------------------------------------------------------------------------ little matrix helpers


def _unit(v):
    v = np.asarray(v, dtype=float)
    n = np.linalg.norm(v)
    if n < 1e-12:
        raise ValueError("a zero direction")
    return v / n


def _frame(origin, x, z=(0.0, 0.0, 1.0)):
    """a 4x4 placement: origin, local X along x, local Z along z (Y = Z x X)"""
    z = _unit(z)
    x = np.asarray(x, dtype=float)
    x = _unit(x - z * float(np.dot(x, z)))
    y = np.cross(z, x)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, y, z, np.asarray(origin, dtype=float)
    return m


def _clean(v, nd=12):
    out = []
    for c in v:
        c = round(float(c), nd)
        out.append(0.0 if c == 0 else c)
    return out


# ------------------------------------------------------------------------------------------------ writing


class _Writer:
    def __init__(self, b, framed, members):
        ios = _ifc()
        self.b = b
        self.name = b["name"]
        self.f = f = ios.api.project.create_file(version="IFC4")
        self.project = ios.api.root.create_entity(f, ifc_class="IfcProject", name=b["name"])
        self.project.GlobalId = self.guid("IfcProject")
        inch = ios.api.unit.add_conversion_based_unit(f, name="inch")
        sqft = ios.api.unit.add_conversion_based_unit(f, name="square foot")
        cuft = ios.api.unit.add_conversion_based_unit(f, name="cubic foot")
        rad = f.create_entity("IfcSIUnit", UnitType="PLANEANGLEUNIT", Name="RADIAN")
        ios.api.unit.assign_unit(f, units=[inch, sqft, cuft, rad])
        model = ios.api.context.add_context(f, context_type="Model")
        self.body_ctx = ios.api.context.add_context(f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model)
        self.axis_ctx = ios.api.context.add_context(f, context_type="Model", context_identifier="Axis", target_view="GRAPH_VIEW", parent=model)
        self.framed = framed
        self.members = members
        self._dirs = {}
        self._materials = {}
        self._layer_sets = {}
        self.contained = collections.defaultdict(list)          # storey -> products
        self.storeys = {}
        self.storey_m = {}

    def guid(self, key):
        return guid(self.name, key)

    # -- geometry pieces
    def pt(self, p):
        return self.f.create_entity("IfcCartesianPoint", Coordinates=_clean(p, 9))

    def dir(self, d):
        key = tuple(_clean(d))
        if key not in self._dirs:
            self._dirs[key] = self.f.create_entity("IfcDirection", DirectionRatios=list(key))
        return self._dirs[key]

    def a2p(self, m):
        return self.f.create_entity("IfcAxis2Placement3D", Location=self.pt(m[:3, 3]), Axis=self.dir(m[:3, 2]), RefDirection=self.dir(m[:3, 0]))

    def place(self, rel_lp, rel_m, world_m):
        """an IfcLocalPlacement at world_m, written relative to the parent placement (rel_lp at rel_m)"""
        local = np.linalg.inv(rel_m) @ world_m if rel_m is not None else world_m
        return self.f.create_entity("IfcLocalPlacement", PlacementRelTo=rel_lp, RelativePlacement=self.a2p(local))

    def polyline(self, pts2):
        pts = [self.pt(p) for p in pts2]
        return self.f.create_entity("IfcPolyline", Points=pts + [pts[0]])

    def extrusion(self, P, inv):
        """one prism -> an IfcExtrudedAreaSolid in the product's own coordinates (inv = world -> product)"""
        o = (inv @ np.array([*P["origin"], 1.0]))[:3]
        u = inv[:3, :3] @ np.array(P["u"], dtype=float)
        n = inv[:3, :3] @ np.array(P["n"], dtype=float)
        pos = self.f.create_entity("IfcAxis2Placement3D", Location=self.pt(o), Axis=self.dir(n), RefDirection=self.dir(u))
        outer = self.polyline(P["outer"])
        if P["holes"]:
            prof = self.f.create_entity("IfcArbitraryProfileDefWithVoids", ProfileType="AREA", OuterCurve=outer,
                                        InnerCurves=[self.polyline(h) for h in P["holes"]])
        else:
            prof = self.f.create_entity("IfcArbitraryClosedProfileDef", ProfileType="AREA", OuterCurve=outer)
        return self.f.create_entity("IfcExtrudedAreaSolid", SweptArea=prof, Position=pos, ExtrudedDirection=self.dir((0, 0, 1)),
                                    Depth=float(P["depth"]))

    def item(self, el, inv):
        """an element's solids -> one representation item (new / intersect / cut / join applied in order)"""
        it = None
        csg = False
        for s in el["solids"]:
            x = self.extrusion(s["prism"], inv)
            if it is None or s["op"] == "new":
                it = x
                continue
            op = {"intersect": "INTERSECTION", "cut": "DIFFERENCE"}.get(s["op"], "UNION")
            it = self.f.create_entity("IfcBooleanResult", Operator=op, FirstOperand=it, SecondOperand=x)
            csg = True
        return it, csg

    def body(self, els, inv, extra=None):
        items, csg = [], False
        for el in els:
            it, c = self.item(el, inv)
            items.append(it)
            csg = csg or c
        reps = [self.f.create_entity("IfcShapeRepresentation", ContextOfItems=self.body_ctx, RepresentationIdentifier="Body",
                                     RepresentationType="CSG" if csg else "SweptSolid", Items=items)] if items else []
        if extra:
            reps = extra + reps
        return self.f.create_entity("IfcProductDefinitionShape", Representations=reps) if reps else None

    # -- relationships
    def rel_contain(self):
        for sid, prods in self.contained.items():
            if prods:
                self.f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=self.guid(f"contains:{sid}"), RelatedElements=prods,
                                     RelatingStructure=self.storeys[sid])

    def aggregate(self, key, whole, parts):
        self.f.create_entity("IfcRelAggregates", GlobalId=self.guid(f"aggregates:{key}"), RelatingObject=whole, RelatedObjects=parts)

    def pset(self, obj, key, props):
        """our recipe as text on the element (props: name -> text)"""
        vals = [self.f.create_entity("IfcPropertySingleValue", Name=k, NominalValue=self.f.create_entity("IfcText", v)) for k, v in props.items()]
        ps = self.f.create_entity("IfcPropertySet", GlobalId=self.guid(f"pset:{key}"), Name=COZY_PSET, HasProperties=vals)
        self.f.create_entity("IfcRelDefinesByProperties", GlobalId=self.guid(f"defines:{key}"), RelatedObjects=[obj], RelatingPropertyDefinition=ps)

    def recipe(self, obj, coll, rec):
        self.pset(obj, f"{coll}:{rec['id']}", {"CozyCollection": coll, "CozyRecipe": json.dumps(rec)})

    def material(self, name):
        if name not in self._materials:
            self._materials[name] = self.f.create_entity("IfcMaterial", Name=name)
        return self._materials[name]

    def layer_set(self, key, name, layers):
        if key not in self._layer_sets:
            ls = [self.f.create_entity("IfcMaterialLayer", Material=self.material(l["material"]), LayerThickness=float(l["thickness"]),
                                       Name=l["name"], Category=l.get("kind")) for l in layers]
            self._layer_sets[key] = self.f.create_entity("IfcMaterialLayerSet", MaterialLayers=ls, LayerSetName=name)
        return self._layer_sets[key]

    def associate(self, key, objs, mat):
        self.f.create_entity("IfcRelAssociatesMaterial", GlobalId=self.guid(f"material:{key}"), RelatedObjects=objs, RelatingMaterial=mat)

    # -- the building
    def write(self):
        f, b = self.f, self.b
        I = np.eye(4)
        site_lp = self.place(None, None, I)
        site = f.create_entity("IfcSite", GlobalId=self.guid("IfcSite"), Name="Site", ObjectPlacement=site_lp, CompositionType="ELEMENT")
        bld_lp = self.place(site_lp, I, I)
        self.building = bld = f.create_entity("IfcBuilding", GlobalId=self.guid("IfcBuilding"), Name=b["name"], ObjectPlacement=bld_lp,
                                              CompositionType="ELEMENT")
        self.aggregate("project", self.project, [site])
        self.aggregate("site", site, [bld])
        rest = {k: v for k, v in b.items() if k not in COLLS}
        order = {c: [it.get("id") for it in b.get(c, [])] for c in COLLS}
        self.pset(bld, "building", {"CozyBuilding": json.dumps(rest), "CozyOrder": json.dumps(order)})
        storeys = []
        for L in b["levels"]:
            m = _frame((0, 0, L["elevation"]), (1, 0, 0))
            lp = self.place(bld_lp, I, m)
            st = f.create_entity("IfcBuildingStorey", GlobalId=self.guid(f"IfcBuildingStorey:{L['id']}"), Name=L["name"], ObjectPlacement=lp,
                                 CompositionType="ELEMENT", Elevation=float(L["elevation"]), Description=L["id"])
            self.storeys[L["id"]] = st
            self.storey_m[L["id"]] = (lp, m)
            storeys.append(st)
        self.aggregate("building", bld, storeys)
        self.wall_ifc = {}
        self.wall_m = {}
        for w in b["walls"]:
            self.write_wall(w)
        for o in b["openings"]:
            self.write_opening(o)
        for fl in b["floors"]:
            self.write_floor(fl)
        for r in b["roofs"]:
            self.write_roof(r)
        for s in b["stairs"]:
            self.write_stair(s)
        spaces = collections.defaultdict(list)
        for r in b["rooms"]:
            sp = self.write_room(r)
            spaces[r["level"]].append(sp)
        for lid, sps in spaces.items():
            self.aggregate(f"storey-spaces:{lid}", self.storeys[lid], sps)
        if b.get("builtins"):
            self.write_builtins()
        if self.framed:
            self.write_members()
        self.rel_contain()
        return f

    def write_wall(self, w):
        b, f = self.b, self.f
        fr = M.frame(b, w)
        lp_st, m_st = self.storey_m[w["level"]]
        L = M.level(b, w["level"])
        m = _frame((fr["o"][0], fr["o"][1], L["elevation"]), (fr["u"][0], fr["u"][1], 0.0))
        lp = self.place(lp_st, m_st, m)
        inv = np.linalg.inv(m)
        els = G.wall_elements(b, w, framed=self.framed) + G.gable_infill(b, w)
        axis = f.create_entity("IfcShapeRepresentation", ContextOfItems=self.axis_ctx, RepresentationIdentifier="Axis",
                               RepresentationType="Curve2D",
                               Items=[f.create_entity("IfcPolyline", Points=[self.pt((0.0, 0.0)), self.pt((fr["L"], 0.0))])])
        wt = b["wall_types"][w["type"]]
        wall = f.create_entity("IfcWall", GlobalId=self.guid(f"IfcWall:{w['id']}"), Name=w["id"], Description=wt["name"], ObjectType=w["type"],
                               ObjectPlacement=lp, Representation=self.body(els, inv, extra=[axis]), Tag=w["id"], PredefinedType="STANDARD")
        ls = self.layer_set(f"wall:{w['type']}", wt["name"], wt["layers"])
        d0 = M._depths(b, w)[0][0]                       # the outside face, from the reference line (+ = toward the inside, local +Y)
        usage = f.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=ls, LayerSetDirection="AXIS2", DirectionSense="POSITIVE",
                                OffsetFromReferenceLine=float(d0))
        self.associate(f"wall:{w['id']}", [wall], usage)
        self.recipe(wall, "walls", w)
        self.contained[w["level"]].append(wall)
        self.wall_ifc[w["id"]] = wall
        self.wall_m[w["id"]] = (lp, m)

    def write_opening(self, o):
        b, f = self.b, self.f
        w = M.find(b, "walls", o["wall"])
        fr = M.frame(b, w)
        L = M.level(b, w["level"])
        u = (fr["u"][0], fr["u"][1], 0.0)
        spans = M.layer_spans(b, w)
        d_out, d_in = spans[0][2], spans[-1][3]
        s0, s1, z0, z1 = M.opening_rough(b, o)
        lp_w, m_w = self.wall_m[w["id"]]
        # the rough opening: a box through every layer (a little proud of both faces so every program cuts it clean)
        cx, cy = M.to_world(fr, o["at"], 0.0)
        m_open = _frame((cx, cy, L["elevation"] + z0), u)
        x, y = M.to_world(fr, 0.0, d_in + 1.0)
        box = G.prism((x, y, L["elevation"]), u, G.UP, G.rect(s0, s1, z0, z1), (d_in + 1.0) - (d_out - 1.0))
        op = f.create_entity("IfcOpeningElement", GlobalId=self.guid(f"IfcOpeningElement:{o['id']}"), Name=f"{o['id']} rough opening",
                             ObjectPlacement=self.place(lp_w, m_w, m_open), PredefinedType="OPENING",
                             Representation=self.body([dict(solids=[dict(op="new", prism=box)])], np.linalg.inv(m_open)))
        f.create_entity("IfcRelVoidsElement", GlobalId=self.guid(f"voids:{o['id']}"), RelatingBuildingElement=self.wall_ifc[w["id"]],
                        RelatedOpeningElement=op)
        lp_st, m_st = self.storey_m[w["level"]]
        m_unit = _frame((cx, cy, L["elevation"] + o["sill"]), u)
        rep = self.body(G.opening_elements(b, o), np.linalg.inv(m_unit))
        common = dict(Name=o.get("name") or o["id"], ObjectPlacement=self.place(lp_st, m_st, m_unit), Representation=rep, Tag=o["id"],
                      OverallHeight=float(o["height"]), OverallWidth=float(o["width"]))
        if o["kind"] == "door":
            unit = f.create_entity("IfcDoor", GlobalId=self.guid(f"IfcDoor:{o['id']}"), PredefinedType="DOOR",
                                   OperationType=SWING.get(o.get("swing", "in-left"), "SINGLE_SWING_LEFT"), **common)
        else:
            unit = f.create_entity("IfcWindow", GlobalId=self.guid(f"IfcWindow:{o['id']}"), PredefinedType="WINDOW",
                                   PartitioningType="SINGLE_PANEL", **common)
        f.create_entity("IfcRelFillsElement", GlobalId=self.guid(f"fills:{o['id']}"), RelatingOpeningElement=op, RelatedBuildingElement=unit)
        self.recipe(unit, "openings", o)
        self.contained[w["level"]].append(unit)

    def write_floor(self, fl):
        b, f = self.b, self.f
        L = M.level(b, fl["level"])
        lp_st, m_st = self.storey_m[fl["level"]]
        m = _frame((0, 0, L["elevation"]), (1, 0, 0))
        ft = b["floor_types"][fl["type"]]
        slab = f.create_entity("IfcSlab", GlobalId=self.guid(f"IfcSlab:{fl['id']}"), Name=fl["id"], Description=ft["name"], ObjectType=fl["type"],
                               ObjectPlacement=self.place(lp_st, m_st, m), Representation=self.body(G.floor_elements(b, fl), np.linalg.inv(m)),
                               Tag=fl["id"], PredefinedType="FLOOR" if ft.get("kind", "framed") == "framed" else "BASESLAB")
        ls = self.layer_set(f"floor:{fl['type']}", ft["name"], ft["layers"])
        usage = f.create_entity("IfcMaterialLayerSetUsage", ForLayerSet=ls, LayerSetDirection="AXIS3", DirectionSense="NEGATIVE",
                                OffsetFromReferenceLine=0.0)
        self.associate(f"floor:{fl['id']}", [slab], usage)
        self.recipe(slab, "floors", fl)
        self.contained[fl["level"]].append(slab)

    def write_roof(self, r):
        b, f = self.b, self.f
        L = M.level(b, r["level"])
        lp_st, m_st = self.storey_m[r["level"]]
        m = _frame((0, 0, L["elevation"]), (1, 0, 0))
        lp = self.place(lp_st, m_st, m)
        inv = np.linalg.inv(m)
        rt = b["roof_types"][r["type"]]
        roof = f.create_entity("IfcRoof", GlobalId=self.guid(f"IfcRoof:{r['id']}"), Name=r["id"], Description=rt["name"], ObjectType=r["type"],
                               ObjectPlacement=lp, Tag=r["id"], PredefinedType=ROOF_KIND[r["kind"]])
        slabs = []
        for el in G.roof_elements(b, r):
            slabs.append(f.create_entity("IfcSlab", GlobalId=self.guid(f"IfcSlab:{el['id']}"), Name=el["name"], ObjectType=el.get("slope"),
                                         ObjectPlacement=self.place(lp, m, m), Representation=self.body([el], inv), Tag=el["id"],
                                         PredefinedType="ROOF"))
        if slabs:
            self.aggregate(f"roof:{r['id']}", roof, slabs)
            self.associate(f"roof:{r['id']}", slabs, self.layer_set(f"roof:{r['type']}", rt["name"], rt["layers"]))
        self.recipe(roof, "roofs", r)
        self.contained[r["level"]].append(roof)

    def write_stair(self, s):
        b, f = self.b, self.f
        L = M.level(b, s["level"])
        lp_st, m_st = self.storey_m[s["level"]]
        m = _frame((s["start"][0], s["start"][1], L["elevation"]), (s["dir"][0], s["dir"][1], 0.0))
        lp = self.place(lp_st, m_st, m)
        stair = f.create_entity("IfcStair", GlobalId=self.guid(f"IfcStair:{s['id']}"), Name=s.get("name") or s["id"], ObjectPlacement=lp,
                                Tag=s["id"], PredefinedType="STRAIGHT_RUN_STAIR")
        flight = f.create_entity("IfcStairFlight", GlobalId=self.guid(f"IfcStairFlight:{s['id']}"), Name=f"{s['id']} flight",
                                 ObjectPlacement=self.place(lp, m, m), Representation=self.body(G.stair_elements(b, s), np.linalg.inv(m)),
                                 NumberOfRisers=int(s["risers"]), NumberOfTreads=int(s["treads"]), RiserHeight=float(s["riser"]),
                                 TreadLength=float(s["tread"]), PredefinedType="STRAIGHT")
        self.aggregate(f"stair:{s['id']}", stair, [flight])
        self.recipe(stair, "stairs", s)
        self.contained[s["level"]].append(stair)

    def write_room(self, r):
        b, f = self.b, self.f
        L = M.level(b, r["level"])
        lp_st, m_st = self.storey_m[r["level"]]
        m = _frame((0, 0, L["elevation"]), (1, 0, 0))
        rep = None
        info = None
        try:
            info = M.room_info(b, r)
            P = G.prism((0.0, 0.0, L["elevation"]), (1, 0, 0), (0, 1, 0), info["polygon"], info["ceiling_in"])
            rep = self.body([dict(solids=[dict(op="new", prism=P)])], np.linalg.inv(m))
        except ValueError:
            pass                                          # a room not closed in by walls yet: no shape, the recipe still goes
        sp = f.create_entity("IfcSpace", GlobalId=self.guid(f"IfcSpace:{r['id']}"), Name=r["id"], LongName=r["name"],
                             ObjectPlacement=self.place(lp_st, m_st, m), Representation=rep, CompositionType="ELEMENT", PredefinedType="SPACE")
        if info:
            qs = [f.create_entity("IfcQuantityArea", Name="NetFloorArea", AreaValue=float(info["area_in2"] / 144.0)),
                  f.create_entity("IfcQuantityLength", Name="NetPerimeter", LengthValue=float(info["perimeter_in"])),
                  f.create_entity("IfcQuantityLength", Name="Height", LengthValue=float(info["ceiling_in"]))]
            q = f.create_entity("IfcElementQuantity", GlobalId=self.guid(f"qto:{r['id']}"), Name="Qto_SpaceBaseQuantities", Quantities=qs)
            f.create_entity("IfcRelDefinesByProperties", GlobalId=self.guid(f"qto-defines:{r['id']}"), RelatedObjects=[sp],
                            RelatingPropertyDefinition=q)
        self.recipe(sp, "rooms", r)
        return sp

    def _own_frame(self, el):
        """a product placed at its first prism's corner, turned to the prism (so its shape is a plain push up local Z)"""
        P = el["solids"][0]["prism"]
        return _frame(P["origin"], P["u"], P["n"])

    def write_builtins(self):
        from . import builtins as BI
        b, f = self.b, self.f
        groups = collections.OrderedDict()
        ids = {it["id"] for it in b["builtins"]}
        for el in BI.elements(b):
            key = el.get("of") if el.get("of") in ids else str(el["id"]).split("/")[0]
            groups.setdefault(key, []).append(el)
        for bi in b["builtins"]:
            els = groups.get(bi["id"], [])
            lev = bi.get("level") or (M.find(b, "walls", bi["wall"])["level"] if bi.get("wall") else b["levels"][0]["id"])
            lp_st, m_st = self.storey_m[lev]
            m = self._own_frame(els[0]) if els else self.storey_m[lev][1]
            cls = "IfcSanitaryTerminal" if any(e.get("ifc") == "IfcFlowTerminal" for e in els) else "IfcFurniture"     # a toilet is plumbing
            fu = f.create_entity(cls, GlobalId=self.guid(f"{cls}:{bi['id']}"), Name=bi.get("name") or bi["id"],
                                 ObjectType=bi.get("kind"), ObjectPlacement=self.place(lp_st, m_st, m),
                                 Representation=self.body(els, np.linalg.inv(m)), Tag=bi["id"])
            self.recipe(fu, "builtins", bi)
            self.contained[lev].append(fu)

    def write_members(self):
        b, f = self.b, self.f
        members = self.members
        if members is None:
            from . import framing as FR
            members = FR.frame_building(b)["members"]
        hosts = {it["id"]: it for c in ("walls", "floors", "roofs") for it in b[c]}
        by_mat = collections.defaultdict(list)
        for mb in members:
            lev = hosts[mb["wall"]]["level"] if mb.get("wall") in hosts else b["levels"][0]["id"]
            lp_st, m_st = self.storey_m[lev]
            el = dict(solids=[dict(op="new", prism=mb["prism"])])
            m = self._own_frame(el)
            role = str(mb.get("role", "member"))
            pt = MEMBER_ROLE.get(role) or (role.upper() if role.upper() in MEMBER_TYPES else "USERDEFINED")
            ent = f.create_entity("IfcMember", GlobalId=self.guid(f"IfcMember:{mb['id']}"), Name=mb.get("name") or mb["id"], ObjectType=role,
                                  Description=mb.get("lumber"), ObjectPlacement=self.place(lp_st, m_st, m),
                                  Representation=self.body([el], np.linalg.inv(m)), Tag=mb["id"], PredefinedType=pt)
            self.contained[lev].append(ent)
            by_mat[mb.get("material") or "Framing lumber"].append(ent)
        for k, (mat, ents) in enumerate(by_mat.items()):
            self.associate(f"members:{k}:{mat}", ents, self.material(mat))


def _counts(f):
    c = collections.Counter(e.is_a() for e in f.by_type("IfcProduct"))
    for cls in ("IfcRelVoidsElement", "IfcRelFillsElement", "IfcRelAggregates", "IfcRelContainedInSpatialStructure", "IfcPropertySet",
                "IfcMaterialLayerSetUsage", "IfcBooleanResult", "IfcExtrudedAreaSolid"):
        n = len(f.by_type(cls))
        if n:
            c[cls] = n
    return dict(sorted(c.items()))


def save(b, path, framed=False, members=None):
    """the building -> an IFC4 file (inches). framed=True swaps each wall's stud layer for the framing members (IfcMember: studs,
    plates, headers ... - `members` from framing.frame_building, made here when not given). Returns a short summary."""
    w = _Writer(b, framed, members)
    f = w.write()
    try:
        f.header.file_name.name = os.path.basename(path)
        f.header.file_name.organization = ("Our Cozy Shop",)
        f.header.file_name.originating_system = "Bois D'Arc Design BIM"
        f.header.file_description.description = ("ViewDefinition [DesignTransferView]",)
    except Exception:                                    # the header is a nicety; never stop a save over it
        pass
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    f.write(path)
    return dict(path=os.path.abspath(path), schema=f.schema, units="inch (areas square feet)", counts=_counts(f), size=os.path.getsize(path),
                framed=bool(framed), project_guid=w.project.GlobalId)


# ------------------------------------------------------------------------------------------------ reading


def _pset_props(ent, name):
    """{property: value} of one property set on an element (or {} )"""
    out = {}
    for rel in getattr(ent, "IsDefinedBy", None) or []:
        if not rel.is_a("IfcRelDefinesByProperties"):
            continue
        pd = rel.RelatingPropertyDefinition
        if pd.is_a("IfcPropertySet") and pd.Name == name:
            for p in pd.HasProperties or []:
                if p.is_a("IfcPropertySingleValue") and p.NominalValue is not None:
                    out[p.Name] = p.NominalValue.wrappedValue
    return out


def _from_cozy(f):
    """rebuild exactly from our recipes; None when the file has none"""
    blds = f.by_type("IfcBuilding")
    props = _pset_props(blds[0], COZY_PSET) if blds else {}
    if "CozyBuilding" not in props:
        return None
    b = json.loads(props["CozyBuilding"])
    order = json.loads(props.get("CozyOrder", "{}"))
    found = collections.defaultdict(dict)
    stray = collections.Counter()
    for cls in ("IfcWall", "IfcDoor", "IfcWindow", "IfcSlab", "IfcRoof", "IfcStair", "IfcSpace", "IfcFurniture", "IfcSanitaryTerminal"):
        for e in f.by_type(cls):
            p = _pset_props(e, COZY_PSET)
            if "CozyRecipe" not in p:
                if not (cls == "IfcSlab" and e.PredefinedType == "ROOF"):
                    stray[cls] += 1
                continue
            rec = json.loads(p["CozyRecipe"])
            found[p.get("CozyCollection", "")][rec.get("id")] = rec
    for c in COLLS:
        items = found.get(c, {})
        ids = order.get(c, [])
        b[c] = [items[i] for i in ids if i in items] + [v for k, v in items.items() if k not in ids]
    notes = [f"{n} {cls} without a Cozy recipe left out (open with use_cozy_psets=False to read them from the plain IFC)"
             for cls, n in stray.items()]
    if notes:
        b["ifc_import_notes"] = notes
    return b


def _scale(f):
    """file length units -> inches"""
    import ifcopenshell.util.unit as U
    return U.calculate_unit_scale(f) / INCH_M


def _matrix(lp):
    import ifcopenshell.util.placement as P
    return np.array(P.get_local_placement(lp), dtype=float) if lp is not None else np.eye(4)


def _a2p(p):
    import ifcopenshell.util.placement as P
    return np.array(P.get_axis2placement(p), dtype=float) if p is not None else np.eye(4)


def _curve_pts(c):
    """2D/3D points of a polyline-ish curve (IfcPolyline, IfcIndexedPolyCurve, IfcCompositeCurve of those)"""
    if c is None:
        return []
    if c.is_a("IfcPolyline"):
        return [list(p.Coordinates) for p in c.Points]
    if c.is_a("IfcIndexedPolyCurve"):
        return [list(p) for p in c.Points.CoordList]
    if c.is_a("IfcCompositeCurve"):
        out = []
        for seg in c.Segments:
            out += _curve_pts(seg.ParentCurve)
        return out
    if c.is_a("IfcTrimmedCurve") and c.BasisCurve.is_a("IfcLine"):
        pts = [t for t in c.Trim1 if t.is_a("IfcCartesianPoint")] + [t for t in c.Trim2 if t.is_a("IfcCartesianPoint")]
        return [list(p.Coordinates) for p in pts]
    return []


def _profile_pts(pr):
    """the outer outline of a profile in its own 2D coordinates"""
    if pr.is_a("IfcArbitraryClosedProfileDef"):
        pts = _curve_pts(pr.OuterCurve)
        if len(pts) > 1 and np.allclose(pts[0], pts[-1]):
            pts = pts[:-1]
        return [p[:2] for p in pts]
    if pr.is_a("IfcRectangleProfileDef"):
        x, y = pr.XDim / 2, pr.YDim / 2
        pts = [(-x, -y), (x, -y), (x, y), (-x, y)]
        pos = getattr(pr, "Position", None)
        if pos is not None:
            o = pos.Location.Coordinates
            rd = pos.RefDirection.DirectionRatios if pos.RefDirection else (1.0, 0.0)
            c, s = rd[0] / math.hypot(*rd[:2]), rd[1] / math.hypot(*rd[:2])
            pts = [(o[0] + c * a - s * bb, o[1] + s * a + c * bb) for a, bb in pts]
        return [list(p) for p in pts]
    return []


def _solids(item, m):
    """every IfcExtrudedAreaSolid in a representation item -> (bottom ring world pts, extrusion world vector), file units"""
    out = []
    if item.is_a("IfcExtrudedAreaSolid"):
        pts = _profile_pts(item.SweptArea)
        if not pts:
            return out
        mm = m @ _a2p(item.Position)
        d = np.array(item.ExtrudedDirection.DirectionRatios, dtype=float)
        d = d / np.linalg.norm(d)
        ring = [(mm @ np.array([p[0], p[1], 0.0, 1.0]))[:3] for p in pts]
        out.append((ring, mm[:3, :3] @ d * float(item.Depth)))
    elif item.is_a("IfcBooleanResult"):                    # IfcBooleanClippingResult too: the first operand is the shape
        out += _solids(item.FirstOperand, m)
    elif item.is_a("IfcMappedItem"):
        src = item.MappingSource
        mm = m @ _a2p(src.MappingOrigin) if src.MappingOrigin.is_a("IfcAxis2Placement3D") else m
        for it in src.MappedRepresentation.Items:
            out += _solids(it, mm)
    return out


def _rep(ent, ident):
    if not ent.Representation:
        return []
    return [r for r in ent.Representation.Representations if r.RepresentationIdentifier == ident]


def _body_solids(ent):
    m = _matrix(ent.ObjectPlacement)
    out = []
    for r in _rep(ent, "Body"):
        for it in r.Items:
            out += _solids(it, m)
    return out


def _points(solids):
    pts = []
    for ring, d in solids:
        pts += [p for p in ring] + [p + d for p in ring]
    return np.array(pts) if pts else np.zeros((0, 3))


def _geom_points(ent):
    """the element's world vertices from IfcOpenShell's geometry engine (file units) - the fallback for shapes we cannot read"""
    import ifcopenshell.geom
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    try:
        sh = ifcopenshell.geom.create_shape(s, ent)
    except Exception:
        return np.zeros((0, 3))
    v = np.array(sh.geometry.verts, dtype=float).reshape(-1, 3)
    return v / _UNIT_M[0] if _UNIT_M[0] else v


_UNIT_M = [None]          # metres per file unit while open() runs (the geometry engine works in metres)


def _storey_of(ent):
    for rel in getattr(ent, "ContainedInStructure", None) or []:
        return rel.RelatingStructure
    for rel in getattr(ent, "Decomposes", None) or []:
        w = rel.RelatingObject
        if w.is_a("IfcBuildingStorey"):
            return w
        return _storey_of(w)
    return None


def _layers(ent):
    """(layers [(name, material, thickness, category)], usage or None) in file units"""
    import ifcopenshell.util.element as E
    mat = E.get_material(ent, should_skip_usage=False)
    usage = None
    if mat is not None and mat.is_a("IfcMaterialLayerSetUsage"):
        usage = mat
        mat = mat.ForLayerSet
    if mat is None or not mat.is_a("IfcMaterialLayerSet"):
        return [], None
    out = []
    for l in mat.MaterialLayers:
        out.append((l.Name or (l.Material.Name if l.Material else "Layer"), l.Material.Name if l.Material else "", float(l.LayerThickness),
                    getattr(l, "Category", None)))
    return out, usage


def _guess_kind(name, material, cat):
    t = f"{name} {material} {cat or ''}".lower()
    if any(k in t for k in ("stud", "framing", "frame", "timber", "2x", "joist", "rafter")):
        return "framing"
    if any(k in t for k in ("osb", "sheath", "plywood")):
        return "sheathing"
    if any(k in t for k in ("insul", "batt", "foam")):
        return "insulation"
    if any(k in t for k in ("concrete", "masonry", "block", "brick", "cmu")):
        return "structure"
    return "finish"


def _is_exterior_stack(layers):
    t = " ".join(f"{l['name']} {l['material']}" for l in layers).lower()
    return any(k in t for k in ("siding", "sheath", "osb", "cladding", "brick", "stucco", "exterior", "ext "))


def _id_from(ent, used, prefix):
    for c in (getattr(ent, "Tag", None), ent.Name):
        if c and re.fullmatch(r"[A-Za-z]{0,4}\d{1,4}", str(c)) and str(c) not in used:
            used.add(str(c))
            return str(c)
    n = 1
    while f"{prefix}{n}" in used:
        n += 1
    used.add(f"{prefix}{n}")
    return f"{prefix}{n}"


def _match_type(types, thick, tol=1.0 / 32):
    """the wall / floor type key whose layer thicknesses match (outside -> inside), else None"""
    for k, t in types.items():
        ls = [l["thickness"] for l in t["layers"]]
        if len(ls) == len(thick) and all(abs(a - c) <= tol for a, c in zip(ls, thick)):
            return k
    return None


def _snap_corners(b, notes, reach=12.0):
    """other programs end walls on their centre lines (or anywhere near the corner); ours meet where the reference lines cross. Two
    walls of a level whose ends are both within `reach` of where their lines cross get both ends moved there."""
    moved = 0
    walls = b["walls"]
    for i, a in enumerate(walls):
        for c in walls[i + 1:]:
            if a["level"] != c["level"]:
                continue
            p, r = np.array(a["start"]), np.array(a["end"]) - np.array(a["start"])
            q, t = np.array(c["start"]), np.array(c["end"]) - np.array(c["start"])
            den = r[0] * t[1] - r[1] * t[0]
            if abs(den) < 1e-9 * np.linalg.norm(r) * np.linalg.norm(t):
                continue                                              # parallel
            lam = ((q - p)[0] * t[1] - (q - p)[1] * t[0]) / den
            X = p + lam * r
            ka = min(("start", "end"), key=lambda kk: math.dist(a[kk], X))
            kc = min(("start", "end"), key=lambda kk: math.dist(c[kk], X))
            if math.dist(a[ka], X) <= reach and math.dist(c[kc], X) <= reach:
                for w, kk in ((a, ka), (c, kc)):
                    if math.dist(w[kk], X) > 1e-6:
                        w[kk] = [float(X[0]), float(X[1])]
                        moved += 1
    for w in walls:                                                   # no 4e-16 crumbs in the recipe
        for kk in ("start", "end"):
            w[kk] = [round(float(c), 9) + 0.0 for c in w[kk]]
    if moved:
        notes.append(f"{moved} wall ends moved to where the wall lines cross (Bois D'Arc Design walls meet at their reference lines)")


def _from_ifc(f):
    """a best-effort building from the plain IFC (an architect's file): what it could not read goes in ifc_import_notes"""
    from shapely.geometry import MultiPoint, Polygon
    from shapely.ops import unary_union
    k = _scale(f)
    _UNIT_M[0] = k * INCH_M
    notes = []
    blds = f.by_type("IfcBuilding")
    name = (blds[0].Name if blds else None) or (f.by_type("IfcProject")[0].Name if f.by_type("IfcProject") else None) or "Imported building"
    b = M.new_building(name)
    b["levels"] = []
    # -- levels
    sts = []
    for st in f.by_type("IfcBuildingStorey"):
        z = st.Elevation if st.Elevation is not None else _matrix(st.ObjectPlacement)[2, 3]
        sts.append((float(z) * k, st))
    sts.sort(key=lambda t: t[0])
    if not sts:
        notes.append("no IfcBuildingStorey: everything put on one level at 0")
    lev_of = {}
    for i, (z, st) in enumerate(sts):
        lid = f"L{i + 1}"
        b["levels"].append(dict(id=lid, name=st.Name or f"Level {i + 1}", elevation=z, height=M.STD_WALL_HEIGHT))
        lev_of[st.id()] = lid
    if not b["levels"]:
        b["levels"].append(dict(id="L1", name="Level 1", elevation=0.0, height=M.STD_WALL_HEIGHT))

    def level_for(ent, z=None):
        st = _storey_of(ent)
        if st is not None and st.id() in lev_of:
            return lev_of[st.id()]
        if z is not None:
            best = b["levels"][0]["id"]
            for L in b["levels"]:
                if L["elevation"] <= z + 0.5:
                    best = L["id"]
            return best
        return b["levels"][0]["id"]

    def elev(lid):
        return M.level(b, lid)["elevation"]

    # -- walls, pass 1: the line, the layers across it, the height
    raw = []
    used = set()
    for wall in f.by_type("IfcWall"):
        m = _matrix(wall.ObjectPlacement)
        sol = _body_solids(wall)
        pts = _points(sol) * k
        if not len(pts):
            pts = _geom_points(wall) * k
        lid = level_for(wall, float(m[2, 3]) * k)
        z0 = elev(lid)
        axis = []
        for r in _rep(wall, "Axis"):
            for it in r.Items:
                axis = _curve_pts(it)
                if axis:
                    break
        if len(axis) >= 2:
            p0 = (m @ np.array([axis[0][0], axis[0][1], 0.0, 1.0]))[:3] * k
            p1 = (m @ np.array([axis[-1][0], axis[-1][1], 0.0, 1.0]))[:3] * k
            s, e = p0[:2], p1[:2]
            from_axis = True
        elif len(pts):
            rr = MultiPoint([tuple(p[:2]) for p in pts]).minimum_rotated_rectangle
            c = list(rr.exterior.coords)[:4]
            e01 = math.dist(c[0], c[1])
            e12 = math.dist(c[1], c[2])
            if e01 >= e12:
                s = np.array([(c[0][0] + c[3][0]) / 2, (c[0][1] + c[3][1]) / 2])
                e = np.array([(c[1][0] + c[2][0]) / 2, (c[1][1] + c[2][1]) / 2])
            else:
                s = np.array([(c[0][0] + c[1][0]) / 2, (c[0][1] + c[1][1]) / 2])
                e = np.array([(c[3][0] + c[2][0]) / 2, (c[3][1] + c[2][1]) / 2])
            from_axis = False
            notes.append(f"wall {wall.Name or wall.GlobalId}: no Axis line - its line taken from the shape's long centre line")
        else:
            notes.append(f"wall {wall.Name or wall.GlobalId}: no shape or axis that could be read - left out")
            continue
        Lw = float(np.hypot(*(e - s)))
        if Lw < 1.0:
            notes.append(f"wall {wall.Name or wall.GlobalId}: shorter than an inch - left out")
            continue
        u = (e - s) / Lw
        n = np.array([-u[1], u[0]])
        lays, usage = _layers(wall)
        layers = []
        if lays and usage is not None and from_axis:
            ydir = m[:2, 1] / (np.linalg.norm(m[:2, 1]) or 1.0)
            sign = 1.0 if float(np.dot(ydir, n)) >= 0 else -1.0
            sense = 1.0 if usage.DirectionSense == "POSITIVE" else -1.0
            y = float(usage.OffsetFromReferenceLine or 0.0) * k
            for nm, mat, t, cat in lays:
                t *= k
                y0, y1 = (y, y + t) if sense > 0 else (y - t, y)
                y = y1 if sense > 0 else y0
                d0, d1 = sorted((sign * y0, sign * y1))
                layers.append(dict(name=nm, material=mat, thickness=t, kind=_guess_kind(nm, mat, cat), d0=d0, d1=d1))
            layers.sort(key=lambda l: l["d0"])
        else:
            if len(pts):
                dd = (pts[:, :2] - s) @ n
                d0, d1 = float(dd.min()), float(dd.max())
            else:
                d0, d1 = -2.75, 2.75
            if lays:
                tot = sum(t for _, _, t, _ in lays) * k
                d = d0
                for nm, mat, t, cat in lays:
                    layers.append(dict(name=nm, material=mat, thickness=t * k, kind=_guess_kind(nm, mat, cat), d0=d, d1=d + t * k))
                    d += t * k
                if abs(tot - (d1 - d0)) > 0.25:
                    notes.append(f"wall {wall.Name}: its layers ({tot:.3f}) do not fill its shape ({d1 - d0:.3f}) - layers laid from one face")
            else:
                layers.append(dict(name="Wall", material="", thickness=d1 - d0, kind="framing", d0=d0, d1=d1, guessed=True))
                notes.append(f"wall {wall.Name or wall.GlobalId}: no material layers - thickness {d1 - d0:.3f} in from its shape")
        # the height: the tallest piece that starts at the floor (the gable infill above the plates does not count)
        h = None
        for ring, d in sol:
            zs = [p[2] * k for p in ring] + [(p[2] + d[2]) * k for p in ring]
            if min(zs) <= z0 + 1.0:
                h = max(h or 0.0, max(zs) - z0)
        if h is None:
            if len(pts):
                h = float(pts[:, 2].max()) - z0
                notes.append(f"wall {wall.Name}: height from its overall shape")
            else:
                h = M.STD_WALL_HEIGHT
        raw.append(dict(ent=wall, id=_id_from(wall, used, "W"), level=lid, s=np.array(s, dtype=float), e=np.array(e, dtype=float), n=n,
                        layers=layers, height=round(h, 6)))

    # -- walls, pass 2: which side is outside (away from the middle of the house), the type, our reference line
    mids = [(r["s"] + r["e"]) / 2 for r in raw]
    C = np.mean(mids, axis=0) if mids else np.zeros(2)
    wall_ids = {}
    for r in raw:
        layers = r["layers"]
        thick = [l["thickness"] for l in layers]
        key = _match_type(b["wall_types"], thick) or _match_type(b["wall_types"], thick[::-1])
        ext = key.startswith("ext") if key else (_is_exterior_stack(layers) and len(layers) > 1)
        if layers and layers[0].get("guessed"):
            T = layers[0]["thickness"]
            best = min(b["wall_types"].items(), key=lambda kv: abs(sum(l["thickness"] for l in kv[1]["layers"]) - T))
            if abs(sum(l["thickness"] for l in best[1]["layers"]) - T) <= 0.5:
                key = best[0]
                ext = key.startswith("ext")
        mid = (r["s"] + r["e"]) / 2
        if ext and float(np.dot(C - mid, r["n"])) < 0:      # the inside is on the right: turn the wall round
            r["s"], r["e"] = r["e"], r["s"]
            r["n"] = -r["n"]
            layers = [dict(l, d0=-l["d1"], d1=-l["d0"]) for l in reversed(layers)]
        d_out = layers[0]["d0"] if layers else 0.0
        if key is None:
            key = "ifc_" + re.sub(r"[^a-z0-9]+", "_", "_".join(f"{l['thickness']:.3f}" for l in layers)).strip("_")
            ls = [dict(name=l["name"], material=l["material"], thickness=l["thickness"], kind=l["kind"]) for l in layers]
            if not any(l["kind"] == "framing" for l in ls):
                max(ls, key=lambda l: l["thickness"])["kind"] = "framing"
            b["wall_types"].setdefault(key, dict(name=f"Imported {sum(thick):.3f} in wall", layers=ls))
            notes.append(f"wall {r['id']}: layers {', '.join(f'{t:.3f}' for t in thick)} match none of ours - new wall type {key}")
        wt = b["wall_types"][key]
        fi = next(i for i, l in enumerate(wt["layers"]) if l["kind"] == "framing")
        before = sum(l["thickness"] for l in wt["layers"][:fi])
        line = "exterior" if ext else "center"
        d_ref = d_out + before + (0.0 if ext else wt["layers"][fi]["thickness"] / 2)
        s = r["s"] + r["n"] * d_ref
        e = r["e"] + r["n"] * d_ref
        wid = M.add_wall(b, [float(s[0]), float(s[1])], [float(e[0]), float(e[1])], key, r["level"], r["height"], line, r["id"])
        wall_ids[r["ent"].id()] = wid
    _snap_corners(b, notes)
    for L in b["levels"]:
        hs = [w["height"] for w in b["walls"] if w["level"] == L["id"]]
        if hs:
            L["height"] = max(hs)
    for w in b["walls"]:
        if abs(w["height"] - M.level(b, w["level"])["height"]) < 1e-6:
            w["height"] = M.level(b, w["level"])["height"]

    # -- doors + windows: through the opening to the host wall
    used = set()
    for cls, kind in (("IfcDoor", "door"), ("IfcWindow", "window")):
        for ent in f.by_type(cls):
            op = None
            for rel in getattr(ent, "FillsVoids", None) or []:
                op = rel.RelatingOpeningElement
            host = None
            if op is not None:
                for rel in getattr(op, "VoidsElements", None) or []:
                    host = rel.RelatingBuildingElement
            if host is None or host.id() not in wall_ids:
                notes.append(f"{kind} {ent.Name or ent.GlobalId}: no host wall found through IfcRelFillsElement / IfcRelVoidsElement - left out")
                continue
            w = M.find(b, "walls", wall_ids[host.id()])
            fr = M.frame(b, w)
            src = op if op is not None else ent
            pts = _points(_body_solids(src)) * k
            if not len(pts):
                pts = _geom_points(src) * k
            if not len(pts):
                pts = _points(_body_solids(ent)) * k
            if not len(pts):
                notes.append(f"{kind} {ent.Name}: no shape to find where it sits - left out")
                continue
            c = (pts.min(axis=0) + pts.max(axis=0)) / 2
            at, _ = M.to_wall(fr, float(c[0]), float(c[1]))
            Wd = float(ent.OverallWidth) * k if ent.OverallWidth else None
            Ht = float(ent.OverallHeight) * k if ent.OverallHeight else None
            aw, ah = M.ROUGH[kind]
            if Wd is None or Ht is None:
                lo = [M.to_wall(fr, float(p[0]), float(p[1]))[0] for p in pts]
                Wd = Wd or (max(lo) - min(lo) - aw)
                Ht = Ht or (float(pts[:, 2].max() - pts[:, 2].min()) - ah)
                notes.append(f"{kind} {ent.Name}: no OverallWidth / OverallHeight - sized from its opening less our allowance")
            sill = None
            if kind == "window":
                z = _matrix(ent.ObjectPlacement)[2, 3] * k - elev(w["level"])
                bz = float(pts[:, 2].min()) - elev(w["level"]) + (ah / 2 if src is op else 0.0)
                sill = z if z > 0.5 else bz
            swing = None
            if kind == "door":
                swing = "in-right" if "RIGHT" in str(ent.OperationType or "") else "in-left"
            oid = _id_from(ent, used, "D" if kind == "door" else "WN")
            nm = ent.Name if ent.Name and ent.Name != oid else None
            M.add_opening(b, w["id"], kind, round(at, 6), round(Wd, 6), round(Ht, 6), sill=None if sill is None else round(sill, 6), swing=swing,
                          oid=oid, name=nm)

    # -- floors (roof slabs belong to their roof)
    used = set()
    for ent in f.by_type("IfcSlab"):
        if ent.PredefinedType == "ROOF" or any(rel.RelatingObject.is_a("IfcRoof") for rel in getattr(ent, "Decomposes", None) or []):
            continue
        lays, _ = _layers(ent)
        T = sum(t for _, _, t, _ in lays) * k
        if not T:
            sol = _body_solids(ent)
            T = max((abs(d[2]) * k for _, d in sol), default=0.0)
        lid = level_for(ent)
        ftype = min(b["floor_types"], key=lambda key: abs(sum(l["thickness"] for l in b["floor_types"][key]["layers"]) - T)) if T else "framed_2x10"
        if ent.PredefinedType == "BASESLAB" and not T:
            ftype = "slab_4"
        boundary = None
        if not M.outside_walls(b, lid):
            sol = _body_solids(ent)
            rings = [Polygon([(p[0] * k, p[1] * k) for p in ring]) for ring, d in sol if abs(d[2]) > 1e-9 and len(ring) >= 3]
            if rings:
                boundary = [list(c) for c in unary_union(rings).convex_hull.exterior.coords][:-1]
        M.add_floor(b, lid, ftype, boundary=boundary, fid=_id_from(ent, used, "F"))

    # -- roofs: the kind from PredefinedType; the pitch from a slope's section if we can see one
    used = set()
    for ent in f.by_type("IfcRoof"):
        kind = {v: kk for kk, v in ROOF_KIND.items()}.get(str(ent.PredefinedType))
        if kind is None:
            notes.append(f"roof {ent.Name or ent.GlobalId}: PredefinedType {ent.PredefinedType} - read as a gable")
            kind = "gable"
        slopes = []
        runs = collections.Counter()
        parts = [ent] + [p for rel in getattr(ent, "IsDecomposedBy", None) or [] for p in rel.RelatedObjects]
        for p in parts:
            for ring, d in _body_solids(p):
                if abs(d[2]) > 1e-6 * max(1.0, np.linalg.norm(d)):
                    continue                                      # a pushed-up outline says nothing about the pitch
                runs["x" if abs(d[0]) >= abs(d[1]) else "y"] += 1         # a slope's section is pushed along its ridge
                for i in range(len(ring)):
                    a, c = ring[i], ring[(i + 1) % len(ring)]
                    run = math.hypot(c[0] - a[0], c[1] - a[1])
                    rise = abs(c[2] - a[2])
                    if run > 1e-6 and rise > 1e-6:
                        slopes.append(round(12 * rise / run * 8) / 8)
        pitch = collections.Counter(slopes).most_common(1)[0][0] if slopes else None
        if pitch is None or not 0.5 <= pitch <= 24:
            notes.append(f"roof {ent.Name or ent.GlobalId}: pitch not readable - 6/12 used")
            pitch = 6.0
        lid = level_for(ent)
        try:
            ridge = runs.most_common(1)[0][0] if runs and kind != "hip" else None
            M.add_roof(b, kind, pitch=pitch, overhang=12.0, ridge=ridge, lev=lid, rid=_id_from(ent, used, "R"))
            notes.append(f"roof {b['roofs'][-1]['id']}: overhang / rake / rafter size are not in plain IFC - 12 in and 2x6 used")
        except ValueError as ex:
            notes.append(f"roof {ent.Name or ent.GlobalId}: {ex}")

    # -- stairs
    used = set()
    for ent in f.by_type("IfcStair"):
        flights = [p for rel in getattr(ent, "IsDecomposedBy", None) or [] for p in rel.RelatedObjects if p.is_a("IfcStairFlight")]
        rise = None
        for fl in flights:
            if fl.NumberOfRisers and fl.RiserHeight:
                rise = (rise or 0.0) + fl.NumberOfRisers * fl.RiserHeight * k
        if rise is None:
            notes.append(f"stair {ent.Name or ent.GlobalId}: no risers / riser height on its flights - left out")
            continue
        m = _matrix(ent.ObjectPlacement)
        lid = level_for(ent, m[2, 3] * k)
        M.add_stairs(b, (float(m[0, 3] * k), float(m[1, 3] * k)), (float(m[0, 0]), float(m[1, 0])), 36.0, lid, rise=round(rise, 6),
                     sid=_id_from(ent, used, "ST"), name=ent.Name)
        notes.append(f"stair {b['stairs'][-1]['id']}: width not in plain IFC - 36 in used; start = its placement")

    # -- rooms: a point inside each space's footprint
    used = set()
    for ent in f.by_type("IfcSpace"):
        sol = _body_solids(ent)
        rings = [Polygon([(p[0] * k, p[1] * k) for p in ring]) for ring, d in sol if abs(d[2]) > 1e-9 and len(ring) >= 3]
        rings = [r.buffer(0) for r in rings if r.area > 1e-6]
        if rings:
            poly = unary_union(rings)
        else:
            pts = _geom_points(ent) * k
            poly = MultiPoint([tuple(p[:2]) for p in pts]).convex_hull if len(pts) >= 3 else None
        if poly is None or poly.area < 1.0:
            notes.append(f"space {ent.Name or ent.GlobalId}: no footprint to find a point inside - left out")
            continue
        sp = poly.representative_point()
        M.add_room(b, ent.LongName or ent.Name or "Room", seed=(round(sp.x, 6), round(sp.y, 6)), lev=level_for(ent), rid=_id_from(ent, used, "RM"))
        # the space's own outline rides along: where the walls read from the file do not close round the seed (approximated
        # geometry, a Revit export), the room's area comes from it instead
        big = max(getattr(poly, "geoms", [poly]), key=lambda g: g.area)
        if big.geom_type == "Polygon":
            b["rooms"][-1]["footprint"] = [[round(x, 6), round(y, 6)] for x, y in list(big.exterior.coords)[:-1]]

    n = len(f.by_type("IfcFurniture"))
    if n:
        notes.append(f"{n} IfcFurniture not read (built-ins come back only from Bois D'Arc Design files)")
    n = len(f.by_type("IfcMember"))
    if n:
        notes.append(f"{n} IfcMember (framing) not read - Bois D'Arc Design frames the walls itself")
    b["ifc_import_notes"] = notes
    return b


def open(path, use_cozy_psets=True):  # noqa: A001 - the module's verb, like json.load
    """an IFC file -> the building. Our own files come back exactly from their recipes; any other file (or use_cozy_psets=False) is
    read from the plain IFC, with what could not be read listed in b["ifc_import_notes"]"""
    ios = _ifc()
    f = ios.open(path)
    if use_cozy_psets:
        b = _from_cozy(f)
        if b is not None:
            return b
    try:
        return _from_ifc(f)
    finally:
        _UNIT_M[0] = None


# ------------------------------------------------------------------------------------------------ proof


def _norm(v):
    if isinstance(v, tuple):
        return [_norm(x) for x in v]
    if isinstance(v, list):
        return [_norm(x) for x in v]
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items()}
    return v


def _diff(a, b, where, out, tol=1e-6):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a or k not in b:
                out.append(f"{where}.{k}: {'missing after' if k in a else 'extra after'} the round trip")
            else:
                _diff(a[k], b[k], f"{where}.{k}", out, tol)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{where}: {len(a)} before, {len(b)} after")
        for i, (x, y) in enumerate(zip(a, b)):
            _diff(x, y, f"{where}[{i}]", out, tol)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        if abs(a - b) > tol:
            out.append(f"{where}: {a} before, {b} after")
    elif a != b:
        out.append(f"{where}: {a!r} before, {b!r} after")


def _standard_diff(b, s, tol=SIXTEENTH):
    """what the plain-IFC reading got wrong against our recipe (walls, openings, levels, room count)"""
    out = []
    for L in b["levels"]:
        got = [x for x in s["levels"] if abs(x["elevation"] - L["elevation"]) <= tol]
        if not got:
            out.append(f"level {L['id']} at {L['elevation']}: not found ({[x['elevation'] for x in s['levels']]})")
    sw = {w["id"]: w for w in s["walls"]}
    if len(s["walls"]) != len(b["walls"]):
        out.append(f"walls: {len(b['walls'])} ours, {len(s['walls'])} read")
    for w in b["walls"]:
        g = sw.get(w["id"])
        if g is None:
            out.append(f"wall {w['id']}: not read")
            continue
        for k in ("start", "end"):
            if math.dist(w[k], g[k]) > tol:
                out.append(f"wall {w['id']} {k}: {w[k]} ours, {g[k]} read")
        if g["type"] != w["type"]:
            out.append(f"wall {w['id']} type: {w['type']} ours, {g['type']} read")
        if abs(g["height"] - w["height"]) > tol:
            out.append(f"wall {w['id']} height: {w['height']} ours, {g['height']} read")
    so = {o["id"]: o for o in s["openings"]}
    if len(s["openings"]) != len(b["openings"]):
        out.append(f"openings: {len(b['openings'])} ours, {len(s['openings'])} read")
    for o in b["openings"]:
        g = so.get(o["id"])
        if g is None:
            out.append(f"opening {o['id']}: not read")
            continue
        if g["wall"] != o["wall"]:
            out.append(f"opening {o['id']} wall: {o['wall']} ours, {g['wall']} read")
        for k in ("at", "width", "height", "sill"):
            if abs(g[k] - o[k]) > tol:
                out.append(f"opening {o['id']} {k}: {o[k]} ours, {g[k]} read")
    if len(s["rooms"]) != len(b["rooms"]):
        out.append(f"rooms: {len(b['rooms'])} ours, {len(s['rooms'])} read")
    return out


def round_trip(b, folder, framed=False):
    """save -> open -> compare. Two proofs: (1) our recipes come back equal (within a millionth of an inch), (2) reading ONLY the plain
    IFC - as an architect's file would come in - gets the walls, doors / windows (within 1/16), the levels and the rooms back"""
    ios = _ifc()
    os.makedirs(folder, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", b["name"]).strip("_") or "building"
    path = os.path.join(folder, f"{slug}.ifc")
    info = save(b, path, framed=framed)
    back = open(path)
    diffs = []
    a0, b0 = _norm(copy.deepcopy(b)), _norm(copy.deepcopy(back))
    for c in COLLS + ("levels", "wall_types", "floor_types", "roof_types", "framing", "name", "schema"):
        _diff(a0.get(c), b0.get(c), c, diffs)
    for kk in sorted(set(a0) - set(b0) - {"ifc_import_notes"}):
        diffs.append(f"{kk}: missing after the round trip")
    std = open(path, use_cozy_psets=False)
    sdiffs = _standard_diff(b, std)
    f = ios.open(path)
    return dict(ok=not diffs and not sdiffs, differences=diffs, counts=_counts(f), path=os.path.abspath(path), size=os.path.getsize(path),
                schema=f.schema, standard=dict(ok=not sdiffs, differences=sdiffs, notes=std.get("ifc_import_notes", []),
                                               walls=len(std["walls"]), openings=len(std["openings"]), rooms=len(std["rooms"]),
                                               levels=[L["elevation"] for L in std["levels"]]),
                guid_project=info["project_guid"])


# ------------------------------------------------------------------------------------------------ an independent reader

# FreeCAD 1.1's own Python + its own IfcOpenShell (0.8.4) + its NativeIFC importer: nothing of ours is loaded, so it is a true second
# opinion. It runs in its own process (a FreeCAD crash cannot take Bois D'Arc Design down) and prints one JSON line.
_FC_SCRIPT = r"""
import json, os, sys
B = sys.argv[1]
os.add_dll_directory(os.path.join(B, "bin"))
for p in (os.path.join(B, "bin"), os.path.join(B, "lib"), os.path.join(B, "Mod", "BIM")):
    if p not in sys.path:
        sys.path.append(p)
import FreeCAD
from nativeifc import ifc_import
doc = FreeCAD.newDocument("ifccheck")
ifc_import.insert(sys.argv[2], doc.Name, strategy=2, shapemode=0, switchwb=False, silent=True, singledoc=False)
doc.recompute()
objs = []
for o in doc.Objects:
    sh = getattr(o, "Shape", None)
    d = dict(label=o.Label, ifc=getattr(o, "IfcClass", None), tag=None)
    try:
        d["tag"] = getattr(o, "Tag", None)
    except Exception:
        pass
    if sh is not None and not sh.isNull() and sh.Volume > 0:
        bb = sh.BoundBox
        d.update(volume_in3=sh.Volume / 25.4 ** 3, closed=bool(sh.isClosed()),
                 box=[[bb.XMin / 25.4, bb.YMin / 25.4, bb.ZMin / 25.4], [bb.XMax / 25.4, bb.YMax / 25.4, bb.ZMax / 25.4]])
    objs.append(d)
print("@@" + json.dumps(dict(objects=objs, version=".".join(FreeCAD.Version()[:3]))))
"""

FC_PRODUCTS = ("IfcWall", "IfcDoor", "IfcWindow", "IfcSlab", "IfcRoof", "IfcSpace", "IfcStair", "IfcStairFlight", "IfcFurniture", "IfcMember")


def freecad_start(path):
    """start FreeCAD's importer on the file in the background (it takes FreeCAD 30 s - 1 min to wake up); hand the result to
    freecad_check(path, started=...). None when FreeCAD 1.1 is not installed."""
    from .. import fc
    exe = os.path.join(fc.FREECAD_DIR, "bin", "python.exe")
    if not os.path.exists(exe):
        return None
    env = dict(os.environ)
    env["PYTHONPYCACHEPREFIX"] = os.path.join(os.environ.get("TEMP", os.path.dirname(os.path.abspath(path))), "cozy_freecad_pycache")
    for k in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(k, None)
    return subprocess.Popen([exe, "-c", _FC_SCRIPT, fc.FREECAD_DIR, os.path.abspath(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=env, creationflags=NO_WINDOW if os.name == "nt" else 0)


def _freecad_reader(path, b=None, timeout=300, started=None):
    try:
        p = started if started is not None else freecad_start(path)
    except Exception as ex:
        return dict(ok=False, why=f"FreeCAD importer did not start: {ex}")
    if p is None:
        return dict(ok=False, why="FreeCAD 1.1 is not installed (no bin/python.exe)")
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return dict(ok=False, why=f"FreeCAD importer took over {timeout} s")
    line = next((l for l in reversed(out.splitlines()) if l.startswith("@@")), None)
    if line is None:
        tail = (err or out or "").strip().splitlines()[-6:]
        return dict(ok=False, why=f"FreeCAD importer gave no result (exit {p.returncode}): " + " | ".join(tail))
    r = json.loads(line[2:])
    t = collections.Counter(o["ifc"] for o in r["objects"] if o.get("ifc"))
    r["by_class"] = dict(sorted(t.items()))
    r["counts"] = dict(walls=t["IfcWall"] + t["IfcWallStandardCase"], doors=t["IfcDoor"], windows=t["IfcWindow"], slabs=t["IfcSlab"],
                       roofs=t["IfcRoof"], spaces=t["IfcSpace"], stairs=t["IfcStair"], furniture=t["IfcFurniture"], members=t["IfcMember"])
    r["empty"] = [o["label"] for o in r["objects"] if o.get("ifc") in FC_PRODUCTS and o["ifc"] != "IfcSpace" and "box" not in o]
    r["not_closed"] = [o["label"] for o in r["objects"] if "box" in o and not o["closed"]]
    diffs = []
    if b is not None:
        boxes = {o["label"]: o["box"] for o in r["objects"] if o.get("ifc") == "IfcWall" and "box" in o}
        for w in b["walls"]:
            lo, hi = _wall_box(b, w)
            got = boxes.get(w["id"])
            if got is None:
                diffs.append(f"wall {w['id']}: FreeCAD made no shape")
            elif np.abs(np.array(got[0]) - lo).max() > SIXTEENTH or np.abs(np.array(got[1]) - hi).max() > SIXTEENTH:
                diffs.append(f"wall {w['id']}: FreeCAD box {np.round(got, 3).tolist()} vs ours {[lo.round(3).tolist(), hi.round(3).tolist()]}")
    r["wall_box_differences"] = diffs
    del r["objects"]
    r["ok"] = r["counts"]["walls"] > 0 and not r["empty"] and not r["not_closed"] and not diffs
    return r


def _wall_box(b, w):
    els = G.wall_elements(b, w) + G.gable_infill(b, w)
    return (np.min([G.element_bounds(e)[0] for e in els], axis=0), np.max([G.element_bounds(e)[1] for e in els], axis=0))


def _closed(verts, faces):
    """a triangle mesh is closed (watertight, faces turned the same way) when every edge a -> b is matched by an edge b -> a.
    Vertices are welded first. A wall of four layer solids that touch still passes: each solid closes on its own."""
    v = np.round(np.asarray(verts, dtype=float).reshape(-1, 3), 6)
    _, inv = np.unique(v, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    tri = inv[np.asarray(faces, dtype=int).reshape(-1, 3)]
    edges = collections.Counter()
    for a, bb, c in tri:
        for x, y in ((a, bb), (bb, c), (c, a)):
            if x != y:
                edges[(x, y)] += 1
    return bool(edges) and all(edges.get((y, x), 0) == n for (x, y), n in edges.items())


def _geom_reader(path, b=None):
    """IfcOpenShell's geometry engine builds every product's shape (openings cut): each must be non-empty and closed, and every wall's
    box must match ours within 1/16"""
    ios = _ifc()
    import ifcopenshell.geom
    f = ios.open(path)
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    bad, open_, n = [], [], collections.Counter()
    boxes = {}
    for p in f.by_type("IfcProduct"):
        if not p.Representation or p.is_a("IfcOpeningElement") or not _rep(p, "Body"):
            continue
        try:
            sh = ifcopenshell.geom.create_shape(s, p)
        except Exception as ex:
            bad.append(f"{p.is_a()} {p.Name}: {ex}")
            continue
        v, fa = sh.geometry.verts, sh.geometry.faces
        if not len(v) or not len(fa):
            bad.append(f"{p.is_a()} {p.Name}: empty shape")
            continue
        n[p.is_a()] += 1
        if not _closed(v, fa):
            open_.append(f"{p.is_a()} {p.Name}")
        if p.is_a("IfcWall"):
            vv = np.asarray(v, dtype=float).reshape(-1, 3) / INCH_M          # the geometry engine works in metres
            boxes[p.Tag or p.Name] = (vv.min(axis=0), vv.max(axis=0))
    wall_diff = []
    if b is None:
        b = open(path)
    for w in b.get("walls", []):
        lo, hi = _wall_box(b, w)
        got = boxes.get(w["id"])
        if got is None:
            wall_diff.append(f"wall {w['id']}: no shape")
        elif np.abs(got[0] - lo).max() > SIXTEENTH or np.abs(got[1] - hi).max() > SIXTEENTH:
            wall_diff.append(f"wall {w['id']}: box {got[0].round(3).tolist()}..{got[1].round(3).tolist()} vs ours {lo.round(3).tolist()}..{hi.round(3).tolist()}")
    return dict(ok=not bad and not open_ and not wall_diff, counts=dict(sorted(n.items())), failed=bad, not_closed=open_,
                wall_box_differences=wall_diff, reader=f"IfcOpenShell {ios.version} geometry engine")


def freecad_check(path, b=None, use_freecad=True, started=None, timeout=300):
    """open the IFC with somebody else's reader.

    FreeCAD 1.1's own BIM importer (NativeIFC, on FreeCAD's own Python and IfcOpenShell, headless, in its own process) loads the file;
    we count walls / doors / windows / slabs / roofs / spaces, check every shape is closed and every wall's box sits where ours does
    (within 1/16). IfcOpenShell's geometry engine checks the same in this process. When FreeCAD cannot run, freecad = {"ok": False,
    "why": ...} and the IfcOpenShell check alone decides. `reader` says which one proved it; `started` = freecad_start(path) run
    earlier (FreeCAD takes 30 s - 1 min to wake up)."""
    out = dict(path=os.path.abspath(path))
    if b is None:
        b = open(path)
    fc_r = _freecad_reader(path, b, timeout=timeout, started=started) if use_freecad else dict(ok=False, why="skipped (use_freecad=False)")
    out["freecad"] = fc_r
    g = _geom_reader(path, b)
    out["geom"] = g
    if fc_r.get("ok"):
        out.update(ok=bool(g["ok"]), reader=f"FreeCAD {fc_r.get('version', '1.1')} NativeIFC importer (and {g['reader']})", counts=fc_r["counts"])
    else:
        out.update(ok=bool(g["ok"]) and "why" in fc_r, reader=f"{g['reader']} - FreeCAD did not prove it: {fc_r.get('why', 'see freecad')}",
                   counts=g["counts"], why=fc_r.get("why", "FreeCAD's check failed (see freecad)"))
    return out
