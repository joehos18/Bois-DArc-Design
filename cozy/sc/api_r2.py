"""R2 engine commands for the Bois D'Arc Design window (our SolidCraft fork), attached to the one Cozy API so the HTTP service, cozy-mcp,
the FreeCAD workbench and the COZY tab all see them in /api. Same rules as every command."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import os

from ..core.api import COMMANDS, FC_LOCK, Cozy, read  # (no UI entries: these live on the COZY tab of the window, not the FreeCAD backup)



@read
def relief_display(self, doc, slot, cell_in=0.05):
    """the carving as a light mesh at real size, placed on its part (STL, mm, the design's own coordinates) for the window to show
    with file.insert_mesh - CAM always reads the full heightmap, never this mesh"""
    from ..relief.assets import resolve
    from . import relief_display as rd
    r = self.store.recipe(doc)
    src = r.get("reliefs", {}).get(slot)
    if not src:
        raise KeyError(f"{doc} has no relief in slot {slot!r}; slots: {sorted(r.get('reliefs', {}))}")
    path = resolve(self.store, doc, src)
    out = self.store.p(doc, "assets", f"{slot}_display_{os.path.splitext(os.path.basename(src))[0]}.stl")
    with FC_LOCK:
        des = self.engine.design(doc)
        return rd.display_mesh(des, slot, path, out, cell_in=float(cell_in))


Cozy.relief_display = relief_display


@read
def sc_part_script(self, part_type="frame_panel_door", name="Door", params=None, carving=True):
    """a parametric part for the Bois D'Arc Design window, as SolidCraft commands: every size a formula on the parameters, every cut named,
    the shop data set - the window runs them (COZY > New Door), then sizes change in SolidCraft's own Parameters dialog. The carving
    starts as the Welsh dresser door's (shop data relief.file; Send passes it; relief_place swaps it for one from the library)"""
    from . import door_script
    if part_type != "frame_panel_door":
        raise KeyError(f"{part_type!r}: the window can make frame_panel_door so far")
    relief = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tests", "data", "WD_door_hm16.png")
    # carving=False: a plain raised-panel door (10-22 L11 #111)
    cmds = [c for c in door_script.commands(params, name=name, relief_file=relief if os.path.exists(relief) else None, carving=bool(carving))
            if c["command"] not in ("file.export", "inspect.interference")]
    return dict(part_type=part_type, name=name, commands=cmds)


Cozy.sc_part_script = sc_part_script


@read
def import_prepare(self, path):
    """plan 7h, before the window inserts a file: its units, so it lands at TRUE size (SolidCraft reads DXF / SVG / meshes as mm).
    -> {kind, units, path (what to insert), scale (for DXF / SVG), size_in}. An inch mesh gets a millimetre copy (binary STL)."""
    import hashlib
    det = self.import_detect(path)
    kind = det.get("kind")
    info = self.import_file(path) if kind in ("vector", "mesh") else {}
    units = info.get("source_units") or {"inches": "in", "millimeters": "mm", "millimetres": "mm"}.get(info.get("units_guess"), info.get("units_guess"))
    out = dict(kind=kind, format=det.get("format"), units=units or "mm", path=path, scale=1.0,
               size_in=info.get("size_in") or info.get("size"))
    if kind == "vector" and units == "in":
        out["scale"] = 25.4
    if kind == "mesh" and units == "in":
        import numpy as np
        import trimesh
        m = trimesh.load(path, force="mesh")
        tag = hashlib.sha256(open(path, "rb").read()).hexdigest()[:12]
        dest = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "CozyCAD", "imports",
                            f"{os.path.splitext(os.path.basename(path))[0]}_mm_{tag}.stl")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        m.vertices = np.asarray(m.vertices) * 25.4
        m.export(dest)
        out["path"] = dest
    return out


Cozy.import_prepare = import_prepare


@read
def shop_rules(self, doc):
    """Joe's standing shop rules as lights before CAM (plan 7i.2): solid wood only, pine by default indoors, wood movement on every
    panel, structure first (the strength light), every glued joint touching, the CNC makes every part, bits from the real catalog,
    program names = date + what. green = kept, yellow = a choice worth a look, red = broken, grey = not this kind of piece."""
    import datetime
    import json as _json
    import re
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    mats = _json.load(open(os.path.join(root, "shopdata", "materials.json")))["materials"]
    rules = []

    def rule(name, light, why):
        rules.append(dict(rule=name, light=light, why=why))
    with FC_LOCK:
        des = self.engine.design(doc)
        parts = {k: d for k, d in des.defs.items() if d["kind"] == "part"}
        species = sorted({d["shop"].get("species") or "?" for d in parts.values()})
        params = dict(des.params)
        for d in des.defs.values():
            if d["kind"] == "assembly" and d.get("part_type"):
                from ..model import partlib
                params = {**partlib.get(d["part_type"]).DEFAULTS, **params}
    bad = [s for s in species if s not in mats]
    rule("solid wood only", "red" if bad else "green",
         f"not a solid wood we stock: {bad} (no MDF or plywood - Joe's rule)" if bad else f"solid {', '.join(species)}")
    rule("pine by default indoors", "green" if species == ["pine"] else "yellow",
         "pine" if species == ["pine"] else f"{', '.join(species)} - a choice, not the pine default (fine when Joe picked it)")
    panels = [k for k, d in parts.items() if "panel" in (d.get("role") or k)]
    if not panels:
        rule("wood movement on panels", "grey", "no panel in this piece")
    elif "PanelGap" in params or "MoveCoef" in params:
        sp = mats.get(species[0] if species else "pine", mats["pine"])
        k, d = panels[0], parts[panels[0]]
        w = d["data"]["stock"][0]
        need = w * sp["movement_tangential"] * sp["design_mc_swing"] / 2
        opening = params.get("DoorWidth", 0) - 2 * params.get("FrameWidth", 0) + 2 * params.get("Rabbet", 0)
        gap = (opening - w) / 2
        ok = gap >= need - 1e-6
        rule("wood movement on panels", "green" if ok else "red",
             f"panel {w:.3f} wide floats with {gap:.3f} each side; {sp['name']} moves {need:.3f} each side over a "
             f"{sp['design_mc_swing']} % moisture swing")
    else:
        rule("wood movement on panels", "yellow", f"{len(panels)} panel(s): their float is not computed for this kind of piece yet - check the gap")
    st = [p for p in parts.values() if p["data"].get("structural")]
    rule("structure first (225 lbf)", "yellow" if st else "grey",
         f"{len(st)} structural part(s): run Strength" if st else "nothing marked structural (a door or a box) - Strength checks chairs, tables, shelves")
    pf = self.preflight(doc)
    j = next((c for c in pf.get("checks", []) if "joint" in c["name"]), None)
    rule("every glued joint touches", "green" if j and j["pass_"] else "red" if j else "grey", j["detail"] if j else "no joints")
    setups = {d["shop"].get("setup") for d in parts.values()}
    rule("the CNC makes every part", "green" if setups <= {"flat", "leaf", "carving", "rotary"} else "red",
         f"setups: {', '.join(sorted(s or '?' for s in setups))}")
    try:
        tree = self.cam_tree(doc)
        ops = [o for s in tree["setups"] for o in s["ops"]]
        nums = {t.get("number") for t in self.library("tools")}
        missing = sorted({o["tool"] for o in ops if o.get("tool") is not None and o["tool"] not in nums})
        rule("bits from Joe's catalog", "red" if missing else "green",
             f"not in the tool library: {missing}" if missing else f"{len({o.get('tool') for o in ops})} bit(s), all in the library")
        badn = [o["file"] for o in ops if o.get("file") and not re.match(r"^\d{2}-\d{2}-\d{4} .+\.nc$", o["file"])]
        rule("program names = date + what", "red" if badn else "green",
             f"{len(badn)} name(s) without the date first: {badn[:3]}" if badn else f"e.g. {ops[0]['file']}" if ops else "no programs yet")
    except Exception as e:
        rule("bits from Joe's catalog", "grey", f"CAM setups not available: {e}")
    order = {"red": 0, "yellow": 1, "green": 2, "grey": 3}
    worst = min((r["light"] for r in rules if r["light"] != "grey"), key=order.get, default="grey")
    return dict(doc=doc, light=worst, date=_RD.job_date(), rules=rules)


Cozy.shop_rules = shop_rules


def _lay_flat(shape, grain):
    """the part turned so its grain runs along X and its thinnest side is up (Z): how the strength check spans it"""
    import FreeCAD
    bb = shape.BoundBox
    size = [bb.XLength, bb.YLength, bb.ZLength]
    g = {"x": 0, "y": 1, "z": 2}.get(grain)
    if g is None:
        g = max(range(3), key=lambda i: size[i])                       # no grain given: the longest side
    rest = sorted((i for i in range(3) if i != g), key=lambda i: size[i])
    t, w = rest[0], rest[1]
    M = [[0.0] * 4 for _ in range(4)]
    M[0][g], M[1][w], M[2][t], M[3][3] = 1.0, 1.0, 1.0, 1.0           # new x = old grain axis, y = width, z = thickness
    import numpy as np
    if np.linalg.det(np.array(M)[:3, :3]) < 0:
        M[1][w] = -1.0                                                 # keep it right-handed
    m = FreeCAD.Matrix(*[v for row in M for v in row])
    return shape.transformGeometry(m)


def _strength_run(cozy, doc, part, load_lbf, ctx):
    import json as _json

    from .. import fem
    mats = _json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "shopdata",
                                        "materials.json")))["materials"]
    with FC_LOCK:
        des = cozy.engine.design(doc)
        todo, seen = [], set()
        for occ in des.occurrences():
            d = des.defs[occ.comp]
            if d["kind"] != "part" or occ.comp in seen or (part and part not in (occ.path, occ.name, occ.comp)):
                continue
            if not part and not d["data"].get("structural"):
                continue                                               # Joe's 225 lbf rule is for load-bearing parts
            seen.add(occ.comp)
            todo.append((occ.path, occ.comp, d["shop"], _lay_flat(des.body(occ.comp).Shape.copy(), d["shop"].get("grain"))))
    if not todo:
        if part:
            raise KeyError(f"{doc}: no wood part {part!r}")
        return dict(doc=doc, light="grey", parts=[], load_lbf=load_lbf,
                    why="no part is marked structural in the shop data (Set Shop Data: structural = true on seats, rails, legs, shelves)")
    out = []
    root = cozy.store.p(doc, "strength")
    for i, (path, comp, shop, shape) in enumerate(todo):
        ctx.progress(100.0 * i / len(todo), f"strength: {path}")
        sp = mats.get(shop.get("species") or "pine") or mats["pine"]
        r = fem.beam_check(shape, "x", sp, load_lbf=float(load_lbf), work=os.path.join(root, comp.replace("/", "_")), name=path)
        r["component"] = comp
        out.append(r)
        ctx.log(f"{path}: {r['light']} ({r['why']})")
    order = {"red": 0, "yellow": 1, "green": 2}
    worst = min(out, key=lambda r: order[r["light"]])
    return dict(doc=doc, light=worst["light"], why=f"weakest: {worst['part']} - {worst['why']}", parts=out, load_lbf=load_lbf)


def strength(self, doc, part=None, load_lbf=225):
    """JOB: the strength light (FEM, gmsh + CalculiX): each STRUCTURAL wood part (shop data structural = true; or the one part named)
    laid flat along its grain, resting on its ends, 225 lbf pressed on its middle - bending stress against the species' rupture strength
    (safety factor 4 = green) and the sag (span/240 = green)"""
    return self.submit(lambda ctx: _strength_run(self, doc, part, load_lbf, ctx), kind=f"strength {doc}", time_limit=3600)


strength.cozy_kind = "job"
COMMANDS["strength"] = strength
Cozy.strength = strength


# ================================================================ v0.47.0 Hobby Presets, Maker Bit Packs, Clean Export & Interactive FEA
@read
def hobby_machines(self):
    """Ensure all built-in hobby CNC presets exist in shopdata/machines and return the full machine catalog."""
    from ..post import hobby as HB
    HB.ensure_hobby_machines(self.shop.root)
    return {m: self.shop.machine(m) for m in self.shop.machines()}


@read
def maker_bit_packs(self):
    """Starter maker bit libraries (IDC Woodcraft, Cutting It Close <= 1-1/2 in, SpeTool 3D Relief)."""
    from ..post import hobby as HB
    return HB.MAKER_BIT_PACKS


def import_pasted_tools(self, text=None, pack=None):
    """Import copy-pasted maker bits (CSV, TSV, JSON, Fusion .tools) or a named starter pack into the shop tool library."""
    from ..libs import shop as SH
    from ..post import hobby as HB
    if pack:
        pack_key = str(pack).strip().lower().replace("-", "_").replace(" ", "_")
        pack_aliases = {
            "idc": "idc_essential_starter",
            "idc_woodcraft": "idc_essential_starter",
            "idc_starter": "idc_essential_starter",
            "cic": "cic_basic_shop_pack",
            "cutting_it_close": "cic_basic_shop_pack",
            "spetool": "spetool_3d_relief_pack",
            "spetool_3d": "spetool_3d_relief_pack",
        }
        pack = pack_aliases.get(pack_key, pack)
        if pack not in HB.MAKER_BIT_PACKS:
            raise KeyError(f"unknown bit pack {pack!r} (choose {', '.join(sorted(HB.MAKER_BIT_PACKS))})")
        parsed = [dict(t) for t in HB.MAKER_BIT_PACKS[pack]["tools"]]
    else:
        parsed = HB.parse_pasted_tools(text)
    with SH._held(self.shop.tools_path):
        cur = SH._load(self.shop.tools_path, None) or {"version": 1, "source": "maker-import", "tools": []}
        used_nums = {int(t["number"]) for t in cur["tools"] if t.get("number")}
        used_ids = {t.get("shop_id") for t in cur["tools"] if t.get("shop_id")}
        nxt = max([100, *used_nums]) + 1
        added = []
        for row in parsed:
            num = int(row["number"]) if row.get("number") and int(row["number"]) not in used_nums else None
            if num is None:
                while nxt in used_nums:
                    nxt += 1
                num = nxt
            used_nums.add(num)
            sid = row.get("shop_id") or f"MAKER-{num:03d}"
            while sid in used_ids:
                sid = f"MAKER-{num:03d}-{len(added) + 1}"
            used_ids.add(sid)
            rec = dict(row, number=num, shop_id=sid, cnc_ok=True, source=f"pack:{pack}" if pack else "pasted-import")
            cur["tools"].append(rec)
            added.append(rec)
        SH._save(self.shop.tools_path, cur)
    self._shoplog("import_pasted_tools", dict(pack=pack, count=len(added)))
    return dict(added=len(added), tools=added)


@read
def clean_export_check(self, path=None, max_blob_mb=25.0):
    """Audit a folder or file against the open-source privacy & blob release gates (`paris-cnc-dev`)."""
    from ..post import hobby as HB
    target = path or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return HB.audit_public_export(target, max_blob_mb=float(max_blob_mb))


@read
def fea_materials(self):
    """Materials catalog for the interactive Simulation (FEA) workspace (wood species + sheet goods + metals + polymers)."""
    from .. import fea_study as FEA
    return FEA.available_materials(self.shop.root)


def fea_run(
    self,
    step_path,
    material="walnut",
    grain="auto",
    support_preset="ends",
    constraints=None,
    load_lbf=225.0,
    load_kind="mid_patch",
    patch_in=4.0,
    loads=None,
    include_gravity=False,
    mesh_fineness="normal",
):
    """Run an interactive 3D static FEA study (Gmsh C3D10 + CalculiX) on `step_path` and return deformed surface mesh + fraction sag."""
    from .. import fea_study as FEA
    return FEA.run_study(
        step_path=step_path,
        shop_root=self.shop.root,
        material=material,
        grain=grain,
        support_preset=support_preset,
        constraints=constraints,
        load_lbf=load_lbf,
        load_kind=load_kind,
        patch_in=patch_in,
        loads=loads,
        include_gravity=include_gravity,
        mesh_fineness=mesh_fineness,
    )


for _fn, _kind in (
    (hobby_machines, "read"),
    (maker_bit_packs, "read"),
    (import_pasted_tools, "shop"),
    (clean_export_check, "read"),
    (fea_materials, "read"),
    (fea_run, "read"),
):
    _fn.cozy_kind = _kind
    COMMANDS[_fn.__name__] = _fn
    setattr(Cozy, _fn.__name__, _fn)
