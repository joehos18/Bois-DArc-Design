"""The building as SolidCraft commands for the Bois D'Arc Design window (BIM workspace, 10-20): every element a named body (W1 Studs, D1 Door,
R1 Front Slope, B1 Vanity Case ...), every rough opening a named cut, coloured by what it is, grouped on the timeline by its wall /
opening / roof / built-in. Boxes where the shape is a box (walls are square), a sketch on the element's own plane pushed out where it
is not (gable ends, roof slopes, the door's frame); a hip facet = its slope INTERSECTED with the facet's outline.

The building lives in the engine (the BIM recipe); the window holds the geometry and rebuilds it from here after every change.
Built-ins come in as the Cabinet Maker's real parts (every board a body, its cuts named) when `detail` is on."""
from . import geometry as G
from . import model as M

META_KEY = "com.ourcozyshop.bim"
COLORS = {
    "finish": "#d9d4c7", "sheathing": "#c7a46a", "framing": "#e2c48e", "structure": "#a9a9a9",
    "Siding": "#8fa3ad", "Drywall": "#f1efe8", "Drywall A": "#f1efe8", "Drywall B": "#f1efe8", "Roofing": "#56595e",
    "door_leaf": "#a86f3d", "door_frame": "#e8d2a8", "window_frame": "#f4f4f2", "window_glass": "#9fd0f0",
    "roof_slab": "#5d6166", "stair_step": "#c89a5e", "builtin": "#d8b07a", "member": "#e6c88f", "member_header": "#d6a85e",
}
MM = 25.4


def _in(v):
    return f"{v:.6f} in"


def _mm(v):
    return round(v * MM, 6)


class _Script:
    def __init__(self):
        self.cmds = [{"command": "document.units", "params": {"units": "in"}}]
        self.groups = {}
        self.colors = {}
        self.bodies = {}
        self.names = set()

    def unique(self, base):
        n, k = base, 2
        while n in self.names:
            n = f"{base} {k}"
            k += 1
        self.names.add(n)
        return n

    def feat(self, group, cmd, params):
        name = self.unique(params.get("name") or f"{group} {len(self.cmds)}")
        params["name"] = name
        self.cmds.append({"command": cmd, "params": params})
        self.groups.setdefault(group, []).append(name)
        return name

    def prism(self, group, P, op="new", body=None, body_name=None):
        bx = G.as_box(P)
        if bx is not None:
            lo, sz = bx
            prm = {"corner": [_in(v) for v in lo], "length": _in(sz[0]), "width": _in(sz[1]), "height": _in(sz[2])}
            if op == "new":
                prm["body_name"] = body_name
                prm["name"] = body_name
            else:
                prm["operation"] = op
                prm["targets"] = [body]
                prm["name"] = f"{body} {op}"
            self.feat(group, "solid.box", prm)
            return
        sk = self.feat(group, "sketch.create", {"plane": {"origin": [_mm(c) for c in P["origin"]], "x_dir": P["u"], "y_dir": P["v"]},
                                                "name": f"{body_name or body} sketch"})
        self.cmds.append({"command": "sketch.line", "params": {"points": [[_mm(a), _mm(b)] for a, b in P["outer"]], "closed": True}})
        self.cmds.append({"command": "sketch.finish", "params": {}})
        prm = {"sketch": sk, "distance": _in(P["depth"])}
        if op == "new":
            prm["body_name"] = body_name
            prm["name"] = f"{body_name} push"
        else:
            prm["operation"] = op
            prm["targets"] = [body]
            prm["name"] = f"{body} {op}"
        self.feat(group, "solid.extrude", prm)

    def element(self, el, group, color, opacity=1.0):
        body = self.unique(el["name"])
        self.names.discard(body)                                      # body names and feature names are separate lists
        first = el["solids"][0]["prism"]
        self.prism(group, dict(first, holes=[]), "new", body_name=body)
        for h in first["holes"]:                                      # every hole goes right through the push
            HP = dict(first, outer=h, holes=[])
            self.prism(group, HP, "cut", body=body)
        for s in el["solids"][1:]:
            self.prism(group, s["prism"], s["op"], body=body)
        self.bodies[body] = el["id"]
        self.colors.setdefault((color, opacity), []).append(body)
        return body


def _group(el):
    of = el.get("of") or el["id"].split("/")[0]
    return of


def _opacity(el, framed):
    """framed: the skin (siding, sheathing, drywall, roofing, subfloor) goes see-through so the studs, joists and rafters show"""
    if not framed:
        return 1.0
    if el["kind"] in ("wall_layer", "gable_infill", "floor_layer", "roof_slab"):
        return 0.15
    return 1.0


def _color(el):
    if el["kind"] in ("wall_layer", "gable_infill", "floor_layer"):
        return COLORS.get(el.get("layer"), COLORS.get(el.get("layer_kind"), "#d0c8b8"))
    if el["kind"] == "member":
        return COLORS["member_header"] if el.get("role") in ("header", "sill") else COLORS["member"]
    return COLORS.get(el["kind"], "#cccccc")


def commands(b, framed=False, detail=False, doc=None):
    """[{command, params}] for the window + what each body is"""
    S = _Script()
    els = G.elements(b, framed=framed)
    skip_builtins = detail and b.get("builtins")
    # one group's features in one run (the timeline's folders must be contiguous): a wall's layers, then its studs
    order, by = [], {}
    for el in els:
        g = _group(el)
        if g not in by:
            by[g] = []
            order.append(g)
        by[g].append(el)
    cabinets = {it["id"]: it for it in b.get("builtins", []) if it["kind"] != "toilet"} if skip_builtins else {}
    for g in order:
        if g in cabinets:
            _cabinet_parts(S, b, cabinets[g])
            continue
        for el in by[g]:
            S.element(el, g, _color(el), _opacity(el, framed))
    for (color, opacity), bodies in S.colors.items():
        prm = {"bodies": bodies, "color": color}
        if color == COLORS["window_glass"]:
            opacity = min(opacity, 0.4)
        if opacity < 1.0:
            prm["opacity"] = opacity
        S.cmds.append({"command": "appearance.assign", "params": prm})
    for g, feats in S.groups.items():
        if len(feats) > 1:
            S.cmds.append({"command": "timeline.group", "params": {"name": f"{g} ({_what(b, g)})", "features": feats}})
    S.cmds.append({"command": "document.metadata.set", "params": {"values": {META_KEY: {
        "schema": 1, "made_by": "cozy.bim.script", "doc": doc or b["name"], "framed": bool(framed), "detail": bool(detail),
        "bodies": S.bodies}, "project": b["name"], "description": f"Bois D'Arc Design BIM: {b['name']}"}}})
    return dict(commands=S.cmds, bodies=len(S.bodies), steps=len(S.cmds), elements=len(els))


def _what(b, g):
    for coll, word in (("walls", "wall"), ("openings", "opening"), ("floors", "floor"), ("roofs", "roof"), ("stairs", "stairs"),
                       ("builtins", "built-in")):
        for it in b.get(coll, []):
            if it["id"] == g:
                return it.get("name") or word
    return "part"


def _cabinet_parts(S, b, it):
    """the built-in as the Cabinet Maker's own parts (its boards and every named cut), turned and moved onto its wall"""
    from ..parts import cozy_cabinet as CC
    from ..addins_a_api import _cab_params
    from . import builtins as BI
    kind = it.get("cab_kind") or "base"
    H = BI.cab_height(it)
    p = it.get("params", {})
    params = _cab_params(it["w"], H, it["d"], kind, p.get("t", 0.75), p.get("back_t", 0.5), p.get("fixed_shelves", 0),
                         p.get("adjustable_shelves", 1), p.get("face_frame", True), p.get("frame_joint", "tenon"), p.get("stile_w", 1.5),
                         p.get("rail_w", 1.5), p.get("toe_h", 4.0), p.get("toe_d", 3.0))
    built = CC.build(params)
    pl = BI.placement(b, it)
    defs = built["definitions"]
    group = it["id"]
    import numpy as np
    MIR = {"x": (-1, 1, 1), "y": (1, -1, 1), "z": (1, 1, -1), None: (1, 1, 1)}
    for o in built["occurrences"]:
        d = defs[o["component"]]
        m = MIR[o.get("mirror")]
        at = o.get("at", [0, 0, 0])

        def cab_box(x, y, z, dx, dy, dz):
            a = np.array(at, float) + np.array(m, float) * np.array([x, y, z], float)
            c = np.array(at, float) + np.array(m, float) * np.array([x + dx, y + dy, z + dz], float)
            lo, hi = np.minimum(a, c), np.maximum(a, c)
            wl, wsz = BI.world_box(pl, lo[0], lo[1], lo[2], hi[0], hi[1], hi[2])
            return G.box(wl, wsz)
        body = S.unique(f"{it['id']} {o['name']}")
        S.names.discard(body)
        S.prism(group, cab_box(0, 0, 0, *d["stock"]), "new", body_name=body)
        for c in d.get("cuts", []):
            if c.get("cyl"):
                cx, cy, cz, r, h, ax, ay, az = c["cyl"]
                base = np.array(at, float) + np.array(m, float) * np.array([cx, cy, cz], float)
                axis = np.array(m, float) * np.array([ax, ay, az], float)
                wb = BI.to_world(pl, *base)
                wa = (pl["X"][0] * axis[0] + pl["Y"][0] * axis[1], pl["X"][1] * axis[0] + pl["Y"][1] * axis[1], float(axis[2]))
                S.feat(group, "solid.cylinder", {"diameter": _in(2 * r), "height": _in(h), "base": [_in(v) for v in wb], "axis": list(wa),
                                                 "operation": "cut", "targets": [body], "name": f"{body}:{c['name']}"})
            else:
                S.prism(group, cab_box(*c["box"]), "cut", body=body)
        S.bodies[body] = f"{it['id']}/{o['name']}"
        S.colors.setdefault((COLORS["builtin"], 1.0), []).append(body)
    # the vanity's solid top and the routed doors (made as their own CNC job)
    if it.get("top"):
        oh = it["top_overhang"]
        lo, sz = BI.world_box(pl, -oh, -oh, H, it["w"] + oh, it["d"], it["h"])
        body = S.unique(f"{it['id']} top")
        S.names.discard(body)
        S.prism(group, G.box(lo, sz), "new", body_name=body)
        S.bodies[body] = f"{it['id']}/top"
        S.colors.setdefault((COLORS["builtin"], 1.0), []).append(body)
    toe = 4.0 if kind in ("base", "tall") else 0.0
    for k, dr in enumerate(BI.door_layout(it)):
        lo, sz = BI.world_box(pl, dr["x"], -0.75, toe + dr["z"], dr["x"] + dr["w"], 0.0, toe + dr["z"] + dr["h"])
        body = S.unique(f"{it['id']} door {k + 1}")
        S.names.discard(body)
        S.prism(group, G.box(lo, sz), "new", body_name=body)
        S.bodies[body] = f"{it['id']}/door{k + 1}"
        S.colors.setdefault((COLORS["door_leaf"], 1.0), []).append(body)
