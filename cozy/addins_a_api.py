"""Add-ins A (10-20, map "Cozy CAD - Fusion Add-ins Map 10-20-2026" section A): woodworking joints and furniture - Bois D'Arc Design's own
versions of Fusion add-in CAPABILITIES (Joe 10-20: "I don't want their code I want their capability with our code"). The joints
themselves (Finger, Mortise and Tenon, Dowel, Cut / Join by Part, Size to Cut List) live in the window's kernel
(cozycad-sc crates/engine/src/cmd/cozy_addins.rs); the engine side is what needs CAM, nesting or a part type:

  routed_doors     an order list -> one-piece SOLID doors routed from one board (groove profile, edge, hinge cups) nested on boards
                   -> one vector job per board (setups, Why lines, lights)
  cabinet_make     a solid-wood cabinet (base / wall / tall, face frame, back boards, shelves) as a parametric DESIGN (part type
                   cozy_cabinet) -> cut list + (layout=True) Flat Layout's jobs: every part nested on solid blanks with its CAM
  cabinet_script   the same cabinet as SolidCraft commands: the window builds it as real bodies (Send proves them back)
  leaf_holes       a design's END holes (dowels into a board's end) -> VERTICAL jobs on the folding leaf, one per pattern

Same rules as every command: reads change nothing, writes are logged, nothing reaches the Masso or the REMOVABLE_USB_DRIVE."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime

from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("Gadgets", None)


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _today():
    return _RD.job_date()


def _rect_vec(x0, y0, x1, y1):
    return dict(closed=True, pts=[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]])


# ================================================================================ routed one-piece doors
def routed_doors(self, name, orders, t=0.75, material="pine", profile="shaker", frame=2.25, depth=0.125, edge="chamfer", hinges="left",
                 boards="43.5 x 24", date=None, x=2.0, y=2.0, generate=False):
    """ROUTED ONE-PIECE DOOR: an order list (one door per line: qty x width x height name; '|' or ';' between doors) -> solid one-board
    doors with a groove profile a frame-width in from the edges (shaker | v_groove | cove | double), an optional chamfer round the front
    edge, 35 mm cup-hinge holes in the back (left | right | none), nested on the boards ('43.5 x 24', grain along X; the first repeats
    as stock) -> one vector job per board '<name> Board k' (generate=True starts each job's CAM)"""
    from .addins import routed_door as RD
    from .units import parse
    t, frame, depth = parse(t), parse(frame), parse(depth)
    if edge not in RD.EDGES or hinges not in RD.HINGES:
        raise ValueError(f"edge: {RD.EDGES}; hinges: {RD.HINGES}")
    if not (0.03 <= depth <= min(0.25, t / 3)):
        raise ValueError("groove depth 1/32 .. 1/4 and no more than a third of the board")
    if hinges != "none" and t < CUP_MIN_T:
        raise ValueError(f"35 mm cup hinges need a door at least {CUP_MIN_T} thick (the cup is 1/2 deep)")
    doors = RD.parse_orders(orders)
    bad, notes, move = RD.check(doors, t, frame, profile, self.shop, material)
    if bad:
        raise ValueError("; ".join(bad))
    bds = RD.boards_of(boards)
    sheets, unplaced = RD.nest(doors, bds)
    if unplaced:
        raise ValueError(f"these doors fit no board: {', '.join(unplaced)} (a door plus 1/2 margin each side; boards {boards})")
    date = date or _today()
    jobs, placed, gen = [], [], []
    for k, s in enumerate(sheets):
        bd = s["board"]
        doc = f"{name} Board {k + 1}"
        self.vector_new(doc, bd["l"], bd["w"], t, material, x, y, date)
        outs, frames, cups = [], [], []
        for i, it in enumerate(s["doors"]):
            oid = f"d{i + 1}"
            self.vector_add_shape(doc, "rect", id=oid, x0=it["x0"], y0=it["y0"], x1=it["x1"], y1=it["y1"])
            outs.append(oid)
            fx0, fy0, fx1, fy1 = it["x0"] + frame, it["y0"] + frame, it["x1"] - frame, it["y1"] - frame
            if profile == "shaker":
                self.vector_add_shape(doc, "rect", id=f"{oid}_field", x0=fx0, y0=fy0, x1=fx1, y1=fy1, r=0.125)
                frames.append(f"{oid}_field")
            else:
                self.vector_add_shape(doc, "vectors", id=f"{oid}_groove", vectors=[_rect_vec(fx0, fy0, fx1, fy1)])
                frames.append(f"{oid}_groove")
                if profile == "double":
                    g = 0.375
                    self.vector_add_shape(doc, "vectors", id=f"{oid}_groove2", vectors=[_rect_vec(fx0 + g, fy0 + g, fx1 - g, fy1 - g)])
                    frames.append(f"{oid}_groove2")
            for j, (cx, cy) in enumerate(RD.hinge_cups(it, hinges)):
                self.vector_add_shape(doc, "circle", id=f"{oid}_cup{j + 1}", x=cx, y=cy, d=RD.CUP_D)
                cups.append(f"{oid}_cup{j + 1}")
            placed.append(dict(door=f"{it['name']} #{it['copy']}", board=doc, w=it["w"], h=it["h"], at=[it["x0"], it["y0"]], turned=it["angle"]))
        if profile == "shaker":
            self.vector_add_op(doc, "pocket", frames, label="Shaker Fields", depth=depth, strategy="raster")
        elif profile == "cove":
            self.vector_add_op(doc, "engrave", frames, label="Cove Grooves", tool=7, depth=depth)
        else:
            self.vector_add_op(doc, "engrave", frames, label="V Grooves", tool=25, depth=min(depth, 0.125))
        if edge == "chamfer":
            self.vector_add_op(doc, "chamfer", outs, label="Edge Chamfer", width=0.125)
        self.vector_add_op(doc, "profile", outs, label="Cutout")
        if cups:
            # the cups go in FIRST, while the board is whole, as their own job drawn BACK face up: the board turned end over end
            # (front edge still at the front fence) puts a front-view x at L - x. (A bottom-face op after the top's through cut-out
            # audits red in the vector workspace - side B does not see side A's kerf - so a separate job is also the safe CAM.)
            bdoc = f"{doc} Back"
            self.vector_new(bdoc, bd["l"], bd["w"], t, material, x, y, date)
            r0 = self.store.recipe(doc)
            for o in r0["objects"]:
                if o["id"] in cups:
                    self.vector_add_shape(bdoc, "circle", id=o["id"], x=round(bd["l"] - o["x"], 4), y=o["y"], d=o["d"])
            self.vector_add_op(bdoc, "pocket", cups, label="Hinge Cups", depth=RD.CUP_DEPTH, strategy="offset")
            rb = self.store.recipe(bdoc)
            rb["routed_doors"] = dict(name=name, side="back", front_job=doc,
                                      read_first=f"Cut this FIRST: the board BACK face up, front edge at the front fence. Then turn it end over "
                                                 f"end (front edge still at the front fence) and run '{doc}'.")
            self.store.save_recipe(bdoc, rb)
            jobs.append(bdoc)
        r = self.store.recipe(doc)
        r["routed_doors"] = dict(name=name, profile=profile, frame=frame, depth=depth, edge=edge, hinges=hinges, t=t, material=material,
                                 doors=[p for p in placed if p["board"] == doc], movement_each_side=move, notes=notes,
                                 **({"back_job": f"{doc} Back"} if cups else {}))
        self.store.save_recipe(doc, r)
        jobs.append(doc)
        if generate:
            gen += [self.vector_generate(j) for j in jobs[-2 if cups else -1:]]
    self._shoplog("routed_doors", dict(name=name, doors=len(placed), boards=len(jobs), profile=profile))
    why = dict(grain="the door's grain runs up the door: its height lies along X, the board's grain (nester locks it to 0 / 180 deg)",
               profile={"shaker": f"the field recessed {depth:g} inside a {frame:g} frame line (flat bit, raster) - the shaker look in one board",
                        "v_groove": f"a 90 deg V line {frame:g} in from the edges, {min(depth, 0.125):g} deep (T25)",
                        "cove": f"a 1/4 ball line {frame:g} in from the edges, {depth:g} deep (T7)",
                        "double": f"two V lines {frame:g} and {frame + 0.375:g} in from the edges"}[profile],
               movement="solid wood moves across the door's width: " + ", ".join(f"{k} {v:.3f}" for k, v in move.items())
                        + " each side - hang it with a 1/8 reveal",
               hinges=(f"35 mm cups {RD.CUP_DEPTH} deep in the BACK face, {RD.CUP_IN * 25.4:.1f} mm from the {hinges} edge, {RD.CUP_END:g} in "
                       "from the top and bottom - their own '... Back' job, cut FIRST while the board is whole" if hinges != "none"
                       else "no hinge cups"))
    return dict(jobs=jobs, doors=placed, boards=[dict(job=f"{name} Board {k + 1}", board=s["board"]["name"], l=s["board"]["l"],
                                                      w=s["board"]["w"], doors=len(s["doors"])) for k, s in enumerate(sheets)],
                why=why, notes=notes, generate=gen)


CUP_MIN_T = 0.625
_attach(routed_doors, "shop")


# ================================================================================ cabinet maker
CAB_KINDS = {"base": 0, "wall": 1, "tall": 2}
CAB_DEFAULT_H = {"base": 34.5, "wall": 30.0, "tall": 84.0}
CAB_DEFAULT_D = {"base": 24.0, "wall": 12.75, "tall": 24.0}


def _cab_params(w, h, d, kind, t, back_t, fixed_shelves, adjustable_shelves, face_frame, frame_joint, stile_w, rail_w, toe_h, toe_d):
    from .units import parse
    if kind not in CAB_KINDS:
        raise ValueError(f"kind: {sorted(CAB_KINDS)}")
    if frame_joint not in ("tenon", "half_lap"):
        raise ValueError("frame_joint: tenon (integral tenons, Joe's rule) or half_lap")
    ff = face_frame if isinstance(face_frame, bool) else str(face_frame).lower() in ("1", "true", "yes", "on")
    return dict(CabWidth=parse(w), CabHeight=parse(h if h not in (None, "") else CAB_DEFAULT_H[kind]),
                CabDepth=parse(d if d not in (None, "") else CAB_DEFAULT_D[kind]), CabKind=CAB_KINDS[kind], BoardThick=parse(t),
                BackThick=parse(back_t), FixedShelves=int(fixed_shelves), AdjustableShelves=int(adjustable_shelves), FaceFrame=int(ff),
                FrameJoint=0 if frame_joint == "tenon" else 1, StileWidth=parse(stile_w), RailWidth=parse(rail_w), ToeHeight=parse(toe_h),
                ToeDepth=parse(toe_d))


def _solid_only(self, material):
    from .vector import boxmaker as BX
    BX.movement(1.0, material, self.shop)                     # refuses ply / MDF / anything not a solid wood in the shop's materials


def cabinet_make(self, doc, w, h=None, d=None, kind="base", t=0.75, back_t=0.5, fixed_shelves=0, adjustable_shelves=1, face_frame=True,
                 frame_joint="tenon", stile_w=1.5, rail_w=1.5, toe_h=4.0, toe_d=3.0, material="pine", layout=True, name=None, date=None):
    """CABINET MAKER: a solid-wood cabinet (kind base | wall | tall) from w x h x d (h, d: the kind's usual when empty) with its joinery
    (bottom in dados, top / stretchers in rabbets, fixed shelves in dados, loose shelves on 5 mm pins), back BOARDS floating in rabbets,
    a face frame (rails with integral tenons into the stiles, or half laps) and a toe kick -> a parametric DESIGN `doc` (part type
    cozy_cabinet) + its cut list; layout=True also lays every part flat on solid blanks (Flat Layout: nested, with every cut) -> jobs"""
    from .parts import cozy_cabinet as CC
    _solid_only(self, material)
    params = _cab_params(w, h, d, kind, t, back_t, fixed_shelves, adjustable_shelves, face_frame, frame_joint, stile_w, rail_w, toe_h, toe_d)
    built = CC.build(params)
    shop = {f"cab/{k}": {"species": material} for k in built["definitions"]} if material != CC.SPECIES else {}
    r = self.create(doc, {"name": doc, "units": "in", "params": params, "components": {"cab": {"type": "cozy_cabinet"}}, "root": "cab",
                          **({"shop": shop} if shop else {})})
    rows = [dict(row, species=material) for row in CC.cut_list(built)]
    out = dict(r, kind=kind, size=built["size"], cut_list=rows, joints=built["joints"],
               why=dict(wood="solid " + material + " only: the back is boards floating in rabbets, every case piece moves front-to-back together",
                        joinery="bottom in dados, " + ("stretchers" if kind == "base" else "top") + " in rabbets, fixed shelves in dados, "
                                "loose shelves on 5 mm pins",
                        face_frame=("rails with integral tenons into the stiles (the stiles' mortises are folding-leaf work)" if
                                    params["FrameJoint"] == 0 else "half laps - every cut flat") if params["FaceFrame"] else "frameless"))
    if layout:
        out["layout"] = self.flat_layout(doc, name=name or doc, date=date)
    self._shoplog("cabinet_make", dict(doc=doc, kind=kind, w=w, h=h, d=d))
    return out


_attach(cabinet_make, "shop")


@read
def cabinet_script(self, name="Cabinet", w=30, h=None, d=None, kind="base", t=0.75, back_t=0.5, fixed_shelves=0, adjustable_shelves=1,
                   face_frame=True, frame_joint="tenon", stile_w=1.5, rail_w=1.5, toe_h=4.0, toe_d=3.0, material="pine"):
    """the Cabinet Maker's cabinet as SolidCraft commands: every part a body, every cut named, the shop data set - the window builds it
    (COZY > FURNITURE > Cabinet Maker) and Send proves it back; also its cut list"""
    from .parts import cozy_cabinet as CC
    from .sc import part_script
    _solid_only(self, material)
    params = _cab_params(w, h, d, kind, t, back_t, fixed_shelves, adjustable_shelves, face_frame, frame_joint, stile_w, rail_w, toe_h, toe_d)
    built = CC.build(params)
    cmds = part_script.commands(built, name, species=material, part_type="cozy_cabinet",
                                description=f"Bois D'Arc Design cabinet ({kind}, {params['CabWidth']:g} x {params['CabHeight']:g} x {params['CabDepth']:g})")
    return dict(name=name, kind=kind, size=built["size"], commands=cmds, parts=len(built["occurrences"]),
                cut_list=[dict(row, species=material) for row in CC.cut_list(built)])


_attach(cabinet_script)


# ================================================================================ leaf holes (dowel ends -> the folding leaf)
def _end_holes(des):
    """every part's round holes that go INTO AN END (along its grain axis): {part key: (part, [(end, u, v, r, depth)])} with (u, v) on
    the end face: u across the width, v through the thickness from the face that lies UP in Flat Layout"""
    from .addins import flat as FL
    out = {}
    q = des.qty()
    for key, dd in des.defs.items():
        if dd["kind"] != "part" or not q.get(key):
            continue
        d = dd["data"]
        g, c, t = FL._frame(d)
        L = d["stock"][g]
        holes = []
        for k in d.get("cuts", []):
            if not k.get("cyl") and k["name"].startswith("slot_domino"):          # a Domino slot's straight middle (its round ends are cylinders)
                x, y_, z, dx, dy, dz = k["box"]
                lo, hi = [x, y_, z], [x + dx, y_ + dy, z + dz]
                end = "low" if lo[g] <= 1e-6 and hi[g] < L - 1e-6 else "high" if hi[g] >= L - 1e-6 and lo[g] > 1e-6 else None
                if end:
                    holes.append(dict(end=end, rect=[round(lo[c], 4), round(lo[t], 4), round(hi[c], 4), round(hi[t], 4)],
                                      depth=round(hi[g] - lo[g], 4), name=k["name"]))
                continue
            if not k.get("cyl"):
                continue
            cx, cy, cz, r, h, ax, ay, az = k["cyl"]
            axis = [ax, ay, az]
            if abs(abs(axis[g]) - 1) > 1e-6:
                continue
            cen = [cx, cy, cz]
            end = "low" if (cen[g] <= 1e-6 and axis[g] > 0) else "high" if (cen[g] >= L - 1e-6 and axis[g] < 0) else None
            if end is None:
                continue
            holes.append(dict(end=end, u=round(cen[c], 4), v=round(cen[t], 4), d=round(2 * r, 4), depth=round(h, 4), name=k["name"]))
        if holes:
            out[key] = dict(part=dd["shop"]["cutname"], qty=int(q[key]), W=d["stock"][c], T=d["stock"][t], species=dd["shop"]["species"],
                            holes=holes)
    return out


def leaf_holes(self, doc, name=None, date=None):
    """DOWEL ENDS ON THE FOLDING LEAF: every hole that goes into a part's END (a Dowel Joint's end holes) -> one VERTICAL job per part
    end, the board END UP in the leaf (X across its width, Y through its thickness), each hole drilled or pocketed to its depth.
    Face holes are Flat Layout's (they are flat work)."""
    import copy as _c
    from .core.api import _part_design
    from .model.design import Design
    from .vector import bits as Bt
    r = self.store.recipe(doc)
    _part_design(doc, r)
    des = Design(_c.deepcopy(r), base_dir=self.store.dir(doc))
    found = _end_holes(des)
    if not found:
        return dict(jobs=[], note="no holes go into a part's end - nothing for the folding leaf")
    name = name or doc
    date = date or _today()
    jobs = []
    for key, p in sorted(found.items()):
        for end in ("low", "high"):
            hs = [h for h in p["holes"] if h["end"] == end]
            if not hs:
                continue
            jd = f"{name} {p['part']} {'End A' if end == 'low' else 'End B'}"[:80]
            reach = max(1.0, round(max(h["depth"] for h in hs) + 0.5, 3))
            self.vector_new_vertical(jd, p["W"], p["T"], reach, p["species"], f"{p['qty']} run(s): one per {p['part']}",
                                     "its UP face (Flat Layout's top) toward the front", date)
            by = {}
            for i, h in enumerate(hs):
                oid = f"h{i + 1}"
                if "rect" in h:                                                  # a Domino slot's middle: the bit that fits its width
                    u0, v0, u1, v1 = h["rect"]
                    self.vector_add_shape(jd, "rect", id=oid, x0=u0, y0=v0, x1=u1, y1=v1)
                    by.setdefault(("slot", round(min(u1 - u0, v1 - v0), 4), h["depth"]), []).append(oid)
                    continue
                self.vector_add_shape(jd, "circle", id=oid, x=h["u"], y=h["v"], d=h["d"])
                by.setdefault((("slot_end" if h["name"].startswith("slot_domino") else "hole"), h["d"], h["depth"]), []).append(oid)
            for (what, dia, dep), oids in sorted(by.items()):
                tool = next((n for n in (2, 1, 4) if abs(Bt.bit(n)["dia"] - dia) <= 0.005), None) if what == "hole" else None
                lbl = f"{'Domino Slots' if what != 'hole' else 'Dowel Holes'} {dia:g} x {dep:g}"
                if tool:
                    self.vector_add_op(jd, "drill", oids, label=lbl, tool=tool, depth=dep)
                else:
                    self.vector_add_op(jd, "pocket", oids, label=lbl, depth=dep, strategy="offset",
                                      **({"tool": 4 if dep <= 0.45 else 6} if dia < 0.3 else {}))
            rl = self.store.recipe(jd)
            rl["leaf_from"] = dict(design=doc, part=p["part"], end=end)
            self.store.save_recipe(jd, rl)
            jobs.append(jd)
    self._shoplog("leaf_holes", dict(doc=doc, jobs=jobs))
    return dict(jobs=jobs, parts={k: dict(part=v["part"], holes=len(v["holes"])) for k, v in found.items()})


_attach(leaf_holes, "shop")


# ================================================================================ loose tenons (Domino Joint's supply side)
def _design_of(self, doc):
    """the design a job came from (Flat Layout, Leaf Holes record it), else the doc itself"""
    try:
        r = self.store.recipe(doc)
    except Exception:
        return doc
    for k in ("flat_from", "leaf_from"):
        if isinstance(r.get(k), dict) and r[k].get("design"):
            return r[k]["design"]
    return doc


@read
def loose_tenon_sizes(self):
    """the loose tenons a Domino Joint may use: the standard DF500 / DF700 sizes (mm) with what is on the shelf, and the shop-made Cozy
    Dominos CD-12 (0.495) / CD-16 (0.620)"""
    from .addins import loose_tenons as LT
    std = [dict(size=f"{t}x{w}x{l}", t_mm=t, w_mm=w, l_mm=l, on_shelf=LT.in_stock(f"{t}x{w}x{l}"), part_no=LT.PART_NO.get(f"{t}x{w}x{l}"))
           for t, (w, ls) in LT.STANDARD.items() for l in ls]
    return dict(standard=std, cozy=[dict(kind=k, t_in=t, widths_in=ws) for k, (t, ws) in LT.COZY.items()])


_attach(loose_tenon_sizes)


@read
def loose_tenon_stock(self):
    """the loose-tenon shelf (qty, price - blank = Joe to confirm), every design's planned / published use, and Joseph's List"""
    from .addins import loose_tenons as LT
    return dict(stock=LT.stock(), shop_shopping_list=LT.buy_list(), folder=LT.folder())


_attach(loose_tenon_stock)


def cozy_domino_job(self, name, size="CD-12", length=3.0, qty=12, material="maple", date=None, x=2.0, y=2.0):
    """COZY DOMINOS: shop-made loose tenons from QUARTERSAWN stock planed to the tenon's thickness (CD-12 0.495 / CD-16 0.620): strips W
    wide along the grain, a 1/4 ball sweeps the full bullnose on every long edge - job '<name> Top', then the board turned end over end,
    job '<name> Bottom' (bridges every 8 in hold the strips) - then the miter saw cuts them to length. -> jobs, tenons, board feet"""
    import math
    from .addins import loose_tenons as LT
    from .units import parse
    sz = LT.parse_size(size)
    if not sz["shop_made"]:
        raise ValueError("Cozy Dominos are CD-12 or CD-16 (any width the shop rips, any length)")
    _solid_only(self, material)
    t, w, length = sz["t"], sz["w"], parse(length)
    lay = LT.strip_layout(t, w, length, int(qty))
    bl, bw = lay["blank"]
    date = date or _today()
    prof = LT.bullnose_profile(t, 0.3)
    jobs = []
    for side in ("Top", "Bottom"):
        jd = f"{name} {side}"
        self.vector_new(jd, bl, bw, t, material, x, y, date)
        ids = []
        for k, (y0, y1) in enumerate(lay["strips"]):
            x0, x1 = 1.5, bl - 1.5
            spans = [(x0, x1)]
            if side == "Bottom":                                  # bridges: 0.75 in uncut every 8 in hold the strips
                n = max(1, math.ceil((x1 - x0) / 8.0))
                step = (x1 - x0) / n
                spans = [(x0 + j * step + (0.375 if j else 0.0), x0 + (j + 1) * step - (0.375 if j < n - 1 else 0.0)) for j in range(n)]
            for j, (a, b) in enumerate(spans):
                for edge, pts in (("lo", [[a, y0 - 0.3], [b, y0 - 0.3]]), ("hi", [[b, y1 + 0.3], [a, y1 + 0.3]])):
                    oid = f"s{k + 1}_{edge}_{j + 1}"
                    self.vector_add_shape(jd, "vectors", id=oid, vectors=[dict(closed=False, pts=pts)])
                    ids.append(oid)
        self.vector_add_op(jd, "moulding", ids, label=f"Bullnose {side}", profile=prof, tool=7)
        r = self.store.recipe(jd)
        r["cozy_dominos"] = dict(size=sz["name"], t=t, w=w, length=length, qty=int(qty), side=side, strips=lay["strips"], per_strip=lay["per_strip"],
                                 read_first=("Plane QUARTERSAWN / rift " + material + f" to {t:.3f} (test-fit a scrap in a CNC test mortise first). "
                                             + ("Run this side FIRST, face up." if side == "Top" else
                                                f"Turn the board END OVER END (front edge at the front fence) after '{name} Top'. Then saw the bridges, "
                                                f"crosscut to {length:g} on the Makita LS1219L with a stop block, ease the ends 1/32.")))
        self.store.save_recipe(jd, r)
        jobs.append(jd)
    minutes = None
    try:
        minutes = round(sum(self.quote(j)["machine_min"] for j in jobs), 1)
    except Exception:
        pass
    self._shoplog("cozy_domino_job", dict(name=name, size=sz["name"], qty=qty))
    return dict(jobs=jobs, tenons=lay["tenons"], strips=len(lay["strips"]), per_strip=lay["per_strip"], board_feet=lay["board_feet"],
                machine_min=minutes, blank=[bl, bw], rough=f"{lay['rough']:g} in rough {material}, quartersawn",
                why=dict(stock=f"quartersawn {material}: the tenon's width runs in the low-movement direction (shop recipe)",
                         bullnose=f"a 1/4 ball sweeps a full {t / 2:.3f} radius on both faces of every long edge - it fills the mortise's round ends",
                         length=f"{lay['per_strip']} tenons of {length:g} per strip, cut on the miter saw with a stop block"))


_attach(cozy_domino_job, "shop")


def loose_tenon_supply(self, design, joint, size, qty, supply="stock", length=None, material="maple", date=None):
    """a Domino Joint's tenons for a design: supply = stock (from the shelf; says what is short), order (a line on Joseph's List - never
    buys, price Joe's) or make (the Cozy Domino job) -> what is on the shelf, what is short, the line or the job, the cost for the quote"""
    from .addins import loose_tenons as LT
    sz = LT.parse_size(size)
    qty = int(qty)
    if qty < 1:
        raise ValueError("qty: 1 or more")
    out = dict(size=sz["name"], qty=qty, supply=supply, on_shelf=LT.in_stock(sz["name"]))
    if supply == "make":
        if not sz["shop_made"]:
            raise ValueError(f"{sz['name']} is a bought tenon: make our own = CD-12 / CD-16 (choose that size in the joint)")
        from .units import parse
        L = sz["l"] or (parse(length) if length else None)
        if not L:
            raise ValueError("make: the tenon length (the joint's two depths)")
        made = self.cozy_domino_job(f"{design} Cozy Dominos", size=size, length=L, qty=qty, material=material, date=date)
        out["make"] = made
        res = LT.plan_use(design, joint, sz["name"], qty, "make", made_job=made["jobs"], made_cost=None)
        out["cost_note"] = (f"{made['board_feet']} bf of quartersawn {material} (price per board foot: Joe to confirm) + "
                            f"{made['machine_min'] if made['machine_min'] is not None else '?'} min on the CNC")
    elif supply == "order":
        if sz["shop_made"]:
            raise ValueError("Cozy Dominos are made, not ordered: supply = make")
        res = LT.plan_use(design, joint, sz["name"], qty, "order")
        out["shop_shopping_list"] = LT.order(design, sz["name"], qty)
    elif supply == "stock":
        if sz["shop_made"]:
            raise ValueError("Cozy Dominos are made in the shop: supply = make")
        res = LT.plan_use(design, joint, sz["name"], qty, "stock")
        if res["short"]:
            out["choice"] = (f"{res['short']} short of {sz['name']} (on the shelf {res['on_shelf']}, free {res['free']}): ORDER them (Joseph's "
                             f"List) or MAKE OUR OWN (Cozy Dominos CD-12 / CD-16)")
    else:
        raise ValueError("supply: stock, order or make")
    out.update(use=res["use"], short=res["short"], free=res["free"])
    price = res["use"].get("unit_price")
    out["cost"] = res["use"].get("cost")
    out["price_note"] = (f"{price:g} each" if price is not None else "price not set - Joe to confirm (the quote shows the line, no cost)")
    self._shoplog("loose_tenon_supply", dict(design=design, joint=joint, size=sz["name"], qty=qty, supply=supply))
    return out


_attach(loose_tenon_supply, "shop")


def loose_tenons_published(self, doc):
    """a job was published: its design's planned loose tenons come off the shelf (once) - vector_publish calls it"""
    from .addins import loose_tenons as LT
    return LT.published(_design_of(self, doc))
