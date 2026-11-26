"""Any box-and-hole part type (cozy_cabinet, cozy_case ...) as a SolidCraft command script for the Bois D'Arc Design window (Add-ins A 10-20).

door_script.py writes the frame-and-panel door by hand with every size a formula; this one is GENERIC: it takes what a part type's
build() returns (definitions = stock box + named box / round cuts in the part's own frame, occurrences = where each use sits, mirrored
or not) and writes each use as its own body - the stock as a new-body box named "<use>:stock", every cut as a named box or cylinder
CUT "<use>:<cut>" - in world inches. The shop data rides in the design's metadata (com.ourcozyshop.cozy): role, cut-list name, grain,
setup, which use MIRRORS which, the joints. Send (cozy.sc.importer) then reads and PROVES the same parts back.

The sizes live in the part type (change them in the dialog and build again); the window holds the geometry."""
import numpy as np

from . import META_KEY

MIR = {"x": (-1, 1, 1), "y": (1, -1, 1), "z": (1, 1, -1), None: (1, 1, 1)}


def _in(v):
    return f"{v:.6f} in"


def _world_box(at, m, box):
    x, y, z, dx, dy, dz = box
    a = np.array(at, float) + np.array(m, float) * np.array([x, y, z], float)
    b = np.array(at, float) + np.array(m, float) * np.array([x + dx, y + dy, z + dz], float)
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    return lo.tolist(), (hi - lo).tolist()


def commands(built, name, species="pine", part_type=None, description=None):
    defs, occs = built["definitions"], built["occurrences"]
    C = [{"command": "document.units", "params": {"units": "in"}}]
    order, comps, groups = [], {}, {}
    first = {}
    for o in occs:
        if o["component"] not in first and not o.get("mirror"):
            first[o["component"]] = o["name"]
    for o in occs:
        d = defs[o["component"]]
        if any(a.get("kind") == "loft" for a in d.get("adds", [])) or d.get("tongue"):
            raise ValueError(f"{o['component']}: a raised field is written by door_script, not here")
        n = o["name"]
        m = MIR[o.get("mirror")]
        at = o.get("at", [0, 0, 0])
        lo, sz = _world_box(at, m, [0, 0, 0, *d["stock"]])
        C.append({"command": "solid.box", "params": {"corner": [_in(v) for v in lo], "length": _in(sz[0]), "width": _in(sz[1]),
                                                     "height": _in(sz[2]), "body_name": n, "name": f"{n}:stock"}})
        groups[n] = [f"{n}:stock"]
        for c in d.get("cuts", []):
            fname = f"{n}:{c['name']}"
            if c.get("cyl"):
                cx, cy, cz, r, h, ax, ay, az = c["cyl"]
                base = (np.array(at, float) + np.array(m, float) * np.array([cx, cy, cz], float)).tolist()
                axis = (np.array(m, float) * np.array([ax, ay, az], float)).tolist()
                C.append({"command": "solid.cylinder", "params": {"diameter": _in(2 * r), "height": _in(h), "base": [_in(v) for v in base],
                                                                  "axis": axis, "operation": "cut", "targets": [n], "name": fname}})
            else:
                lo, sz = _world_box(at, m, c["box"])
                C.append({"command": "solid.box", "params": {"corner": [_in(v) for v in lo], "length": _in(sz[0]), "width": _in(sz[1]),
                                                             "height": _in(sz[2]), "operation": "cut", "targets": [n], "name": fname}})
            groups[n].append(fname)
        order.append(n)
        meta = dict(role=o["component"], cutlist=d.get("cutlist", o["component"]), grain=d.get("grain", ""), setup=d.get("setup", "flat"))
        if d.get("note"):
            meta["note"] = d["note"]
        if d.get("structural"):
            meta["structural"] = True
        if o.get("mirror"):
            src = first.get(o["component"])
            if src is None:
                raise ValueError(f"{n} is a mirrored use of {o['component']} with no plain use to mirror")
            meta = dict(role=o["component"], mirror_of=src, mirror=o["mirror"], **({"side": o["side"]} if o.get("side") else {}))
        comps[n] = meta
    C.append({"command": "component.from_bodies", "params": {"bodies": order}})
    for n in order:
        C.append({"command": "timeline.group", "params": {"name": n, "features": groups[n]}})
    meta = {"schema": 1, "made_by": "cozy.sc.part_script", "part_type": part_type, "assembly": name, "species": species, "order": order,
            "components": comps, "joints": built.get("joints", [])}
    C.append({"command": "document.metadata.set", "params": {"values": {META_KEY: meta, "project": name,
                                                                         "description": description or f"Bois D'Arc Design {part_type}"}}})
    return C
