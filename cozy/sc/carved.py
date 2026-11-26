"""Carved part = EXACT SOLID + CARVED SKIN (Bois D'Arc Design, Sawyer's L14 #160, 10-23-2026).

A carved part born as a sculpture (a Hi3D chair split into parts) is one mesh of 100k+ triangles. Made into a solid face for face
it is no use; the joinery is known exactly anyway (the joints spec). So each carved part is TWO bodies in its component:

  the SOLID  - "<part> solid": the part's outline from three sides (the carving's silhouette seen along each of its board axes, 1/64 out),
               cut at every joint face, given way where a neighbour's solid stands, then the joinery cut EXACTLY: mortises, Domino
               slots, the integral tenon, dowel holes and slots, screw slots. Planes, cylinders and sketch outlines only: it measures,
               combines, checks for interference and lists in the cut list like any solid.
  the SKIN   - the carved surface, the mesh as it came (on L14 Sawyer's mesh body, its name unchanged). Carving toolpaths take it.

The link rides in the shop data (component values.carved: solid, skin, blank_in, stock_in, grain, chair_to_flat) - the window's cozy_carved.rs reads
it: Interference and the cut list leave the skin out and size the part by its BLANK (the board the CAM cuts it from).

Here: the outlines (`outlines`), the SolidCraft commands that build a solid (`Solid.commands`), the same solid in manifold3d for
planning and checking (`Solid.manifold`), and the proof of a built solid against its skin (`prove`).
Lengths are INCHES in the design's frame unless named _mm."""
import math

import numpy as np

from . import META_KEY

MM = 25.4
OUTLINE_OUT = 1 / 64          # the outline stands this far outside the carving's silhouette
OUTLINE_SIMPLIFY = 1 / 128    # and is simplified to this (it stays outside by at least 1/128)
OVER = 0.1                    # how far an outline extrusion runs past the blank: the outline, not the extrusion end, makes the solid's end (a 0.01 sliver left a joint-face cut a silent no-op, 10-23)
CUT_SIZE = 60.0               # the square that cuts a part at a joint face (in): bigger than any part
# sketch axes (x, y) of the outline seen along each board axis; their cross product is that axis (+), so every extrude runs +
VIEW = {2: (0, 1), 0: (1, 2), 1: (2, 0)}


# ------------------------------------------------------------------------------------------- the design file (Send, preflight)
def in_design(d):
    """the carved parts a design's shop data names: {part: values.carved} (d = the .solidcraft document as JSON)"""
    meta = (d.get("metadata") or {}).get(META_KEY) or {}
    return {n: c["carved"] for n, c in (meta.get("components") or {}).items() if isinstance(c, dict) and isinstance(c.get("carved"), dict)}


def solid_name(part, c):
    """the body that is a carved part's solid (shop data `solid`, else the part's own name)"""
    return c.get("solid") if isinstance(c.get("solid"), str) and c["solid"].strip() else part


def skin_names(d):
    """the carved skins: mesh bodies that are a part's carving, never a part themselves"""
    return {c["skin"] for c in in_design(d).values() if isinstance(c.get("skin"), str) and c["skin"].strip()}


WHY = "carved part: its solid is the blank and the joinery (interference, cut list, joinery), its skin the carving (3D carving toolpaths)"


def unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def across(n, d):
    """the normal and the long way of a slot, the long way made square to the normal (the record keeps 4 decimals)"""
    n = unit(n)
    d = np.asarray(d, float)
    return n, unit(d - n * (d @ n))


def plane_frame(n):
    """(u, w, n) for a joint face with normal n - the frame designs/grain/joinery2.py lays its slots out in (w = n x u)"""
    n = unit(n)
    a = np.array([0, 0, 1.0]) if abs(n[2]) < 0.9 else np.array([1.0, 0, 0])
    u = np.cross(a, n)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u), n


def silhouette(tm, axis):
    """the outline of a mesh seen along one axis of its own coordinates: the union of its triangles' shadows (shapely)"""
    import shapely
    a, b = VIEW[axis]
    tri = tm.triangles[:, :, [a, b]]
    d1, d2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    tri = tri[np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) > 2e-10]
    return shapely.union_all(shapely.polygons(np.concatenate([tri, tri[:, :1]], axis=1)), grid_size=1e-5)


def outlines(skin_flat, views=(2, 0, 1), faces=30000):
    """the carving's outlines in its flat (board) frame: [dict(axis, pts)] - each the silhouette 1/64 out, simplified, holes filled.
    The silhouettes are taken off a lighter copy of the mesh (`faces`); the proof checks the full mesh lies inside the solid."""
    import shapely
    d = skin_flat if len(skin_flat.faces) <= faces else skin_flat.simplify_quadric_decimation(face_count=faces)
    out = []
    for ax in views:
        P = silhouette(d, ax).buffer(OUTLINE_OUT, join_style=2).simplify(OUTLINE_SIMPLIFY)
        if P.geom_type != "Polygon":
            P = max(P.geoms, key=lambda g: g.area)
        P = shapely.geometry.polygon.orient(shapely.Polygon(P.exterior), 1.0)
        out.append(dict(axis=ax, pts=[[round(x, 6), round(y, 6)] for x, y in list(P.exterior.coords)[:-1]]))
    return out


def _mm(v):
    return f"{v * MM:.6f} mm"


def _pt(p):
    return [round(float(x) * MM, 6) for x in p]


def _dir(v):
    return [round(float(x), 12) for x in unit(v)]


class Solid:
    """one carved part's exact solid: its flat frame (rows of R = the board's x, y, z in the design; flat = R @ design + t), the
    blank box in the flat frame, the outlines, the joint faces it stops at, the solids it gives way to, and its joinery."""

    def __init__(self, name, R, t, lo, hi, views):
        self.name, self.R, self.t = name, np.asarray(R, float), np.asarray(t, float)
        self.lo, self.hi, self.views = np.asarray(lo, float), np.asarray(hi, float), views
        self.faces = []      # (p, n): the part is kept on the side n . (x - p) <= 0
        self.gives_way = []  # names of the solids it is cut back to
        self.joinery = []    # dicts, see the add_* methods

    # ---------------------------------------------------------------- frame
    def to_design(self, p_flat):
        return self.R.T @ (np.asarray(p_flat, float) - self.t)

    # ---------------------------------------------------------------- joinery records (all in design inches)
    def add_face(self, p, n):
        self.faces.append((np.asarray(p, float), unit(n)))

    def add_slot(self, name, centre, normal, slot_dir, length, width, z0, z1, op="cut"):
        """a stadium (round-ended slot) on the plane through centre, normal n, long way slot_dir, from z0 to z1 along n"""
        n, d = across(normal, slot_dir)
        self.joinery.append(dict(kind="slot", name=name, c=np.asarray(centre, float), n=n, d=d, L=length, W=width, z0=z0, z1=z1, op=op))

    def add_rrect(self, name, centre, normal, slot_dir, length, width, radius, z0, z1, op="cut"):
        """a rounded rectangle (length along slot_dir, width across, corner radius) from z0 to z1 along n"""
        n, d = across(normal, slot_dir)
        self.joinery.append(dict(kind="rrect", name=name, c=np.asarray(centre, float), n=n, d=d, L=length, W=width, r=radius, z0=z0, z1=z1,
                                 op=op))

    def add_hole(self, name, centre, normal, dia, z0, z1):
        self.joinery.append(dict(kind="hole", name=name, c=np.asarray(centre, float), n=unit(normal), dia=dia, z0=z0, z1=z1, op="cut"))

    # ---------------------------------------------------------------- SolidCraft
    def _sketch(self, sk, origin, xd, yd):
        return {"command": "sketch.create", "params": {"plane": {"origin": _pt(origin), "x_dir": _dir(xd), "y_dir": _dir(yd)}, "name": sk}}

    def _extrude(self, sk, fname, z0, z1, op, body=None):
        """extrude the sketch from z0 to z1 (inches along its normal, z0 < z1)"""
        p = {"sketch": sk, "name": fname, "operation": op, "distance": _mm(z1 - z0), "direction": "positive"}
        if abs(z0) > 1e-12:
            p["start_offset"] = _mm(z0)
        if body:
            p["body_name"] = body
        else:
            p["targets"] = [self.name]
        return {"command": "solid.extrude", "params": p}

    def outline_commands(self):
        n, C = self.name, []
        for k, v in enumerate(self.views):
            ax = v["axis"]
            a, b = VIEW[ax]
            o = np.zeros(3)
            o[ax] = self.lo[ax] - OVER
            sk = f"{n}: outline {'xyz'[ax]}"
            pts = [[round(x * MM, 6), round(y * MM, 6)] for x, y in v["pts"]]
            C += [self._sketch(sk, self.to_design(o), self.R[a], self.R[b]),
                  {"command": "sketch.line", "params": {"points": pts, "closed": True}},
                  {"command": "sketch.constraint.fix", "params": {"entities": [f"l{i + 1}" for i in range(len(pts))]}},
                  {"command": "sketch.finish", "params": {}},
                  self._extrude(sk, f"{n}:outline_{'xyz'[ax]}", 0.0, self.hi[ax] - self.lo[ax] + 2 * OVER, "new",
                                body=n if k == 0 else f"{n} outline {'xyz'[ax]}")]
            if k:
                # intersected by Combine, keeping the solid whole: three outlines can meet in wedge crumbs away from the part (the
                # seat's outlines left six of 1/1000 cu in, and a crumb, not the seat, kept the seat's name - L14 10-23)
                C.append({"command": "solid.combine", "params": {"target": n, "tools": [f"{n} outline {'xyz'[ax]}"], "operation": "intersect",
                                                                 "keep_largest": True, "name": f"{n}:outline_{'xyz'[ax]}_meet"}})
        return C

    def face_commands(self):
        C = []
        for i, (p, nrm) in enumerate(self.faces):
            u, w, _ = plane_frame(nrm)
            sk = f"{self.name}: joint face {i + 1}"
            h = CUT_SIZE / 2 * MM
            C += [self._sketch(sk, p, u, w),
                  {"command": "sketch.line", "params": {"points": [[-h, -h], [h, -h], [h, h], [-h, h]], "closed": True}},
                  {"command": "sketch.constraint.fix", "params": {"entities": ["l1", "l2", "l3", "l4"]}},
                  {"command": "sketch.finish", "params": {}},
                  self._extrude(sk, f"{self.name}:joint_face_{i + 1}", 0.0, CUT_SIZE / 2, "cut")]
        return C

    def give_way_commands(self):
        return [{"command": "solid.combine", "params": {"target": self.name, "tools": [o], "operation": "cut", "keep_tools": True,
                                                        "name": f"{self.name}:clear_{o}"}} for o in self.gives_way]

    def joinery_commands(self):
        C = []
        for j in self.joinery:
            sk = f"{self.name}: {j['name']}"
            if j["kind"] == "hole":
                u, w, _ = plane_frame(j["n"])
                C += [self._sketch(sk, j["c"], u, w),
                      {"command": "sketch.circle.center", "params": {"center": [0, 0], "diameter": round(j["dia"] * MM, 6)}},
                      {"command": "sketch.constraint.fix", "params": {"entities": ["c1"]}}]
            else:
                d = j["d"]
                C.append(self._sketch(sk, j["c"], d, np.cross(j["n"], d)))
                if j["kind"] == "slot":
                    h = (j["L"] - j["W"]) / 2 * MM
                    C += [{"command": "sketch.slot.center_to_center", "params": {"p0": [-h, 0], "p1": [h, 0], "width": round(j["W"] * MM, 6)}},
                          {"command": "sketch.constraint.fix", "params": {"entities": ["l1", "a1", "l2", "a2"]}}]
                else:
                    a, b = j["L"] / 2 * MM, j["W"] / 2 * MM
                    C += [{"command": "sketch.rectangle.rounded", "params": {"p0": [-a, -b], "p1": [a, b], "radius": _mm(j["r"])}},
                          {"command": "sketch.constraint.fix", "params": {"entities": ["l1", "l2", "l3", "l4", "a1", "a2", "a3", "a4"]}}]
            C += [{"command": "sketch.finish", "params": {}}, self._extrude(sk, f"{self.name}:{j['name']}", j["z0"], j["z1"], j["op"])]
        return C

    # ---------------------------------------------------------------- the same solid in manifold3d (planning, checks)
    def manifold_outline(self):
        import manifold3d as m3
        import shapely
        import trimesh
        hull = None
        for v in self.views:
            ax = v["axis"]
            e = trimesh.creation.extrude_polygon(shapely.Polygon(v["pts"]), self.hi[ax] - self.lo[ax] + 2 * OVER)
            e.apply_translation((0, 0, self.lo[ax] - OVER))
            a, b = VIEW[ax]
            P = np.zeros((4, 4))
            P[3, 3] = 1
            P[a, 0], P[b, 1], P[ax, 2] = 1, 1, 1
            e.apply_transform(P)
            if e.volume < 0:
                e.invert()
            m = to_manifold(e)
            hull = m if hull is None else hull ^ m
        T = np.eye(4)
        T[:3, :3] = self.R.T
        T[:3, 3] = -self.R.T @ self.t
        return hull.transform(T[:3, :])

    def manifold_faces(self, m):
        for p, nrm in self.faces:
            m = m ^ half_space(p, nrm)
        return m


def to_manifold(tm):
    import manifold3d as m3
    return m3.Manifold(m3.Mesh(vert_properties=np.asarray(tm.vertices, np.float32), tri_verts=np.asarray(tm.faces, np.uint32)))


def to_trimesh(m):
    import trimesh
    mm = m.to_mesh()
    return trimesh.Trimesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts), process=False)


def half_space(p, n, size=200.0):
    """the half-space n . (x - p) <= 0 as a big box (manifold)"""
    import trimesh
    b = trimesh.creation.box(extents=(size, size, size))
    b.apply_translation((0, 0, -size / 2))
    b.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], unit(n)))
    b.apply_translation(np.asarray(p, float))
    return to_manifold(b)


def joinery_manifold(j):
    """one joinery record's cutter (or tenon) as a manifold, design inches"""
    import shapely
    import trimesh
    if j["kind"] == "hole":
        u, w, n = plane_frame(j["n"])
        P = shapely.Point(0, 0).buffer(j["dia"] / 2, 64)
    else:
        u, n = j["d"], j["n"]
        w = np.cross(n, u)
        if j["kind"] == "slot":
            h = (j["L"] - j["W"]) / 2
            P = shapely.LineString([(-h, 0), (h, 0)]).buffer(j["W"] / 2, 64)
        else:
            a, b, r = j["L"] / 2, j["W"] / 2, j["r"]
            P = shapely.box(-a + r, -b + r, a - r, b - r).buffer(r, 64)
    e = trimesh.creation.extrude_polygon(P, j["z1"] - j["z0"])
    e.apply_translation((0, 0, j["z0"]))
    M = np.eye(4)
    M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3] = u, w, n, j["c"]
    e.apply_transform(M)
    if e.volume < 0:
        e.invert()
    return to_manifold(e)


# -------------------------------------------------------------------------------------------------------- proof
def prove(solid_tm, skin_tm, joinery=(), faces=(), full_skin_tm=None, tol=0.003, plan=None, solid_volume=None):
    """the built solid against its skin (trimesh, design inches):
      outside_cu_in / outside_max_in - how much of the skin lies outside the solid, and how far (the carving the solid does not hold)
      joinery: per joint face and joinery record, the skin's points ON it (within 0.02 in of its faces) and their largest distance
               from the built solid's surface - the solid's joinery where the mesh's joinery is
      volumes - solid, skin, and the ratio (a solid is its outline, so a little more than the carving).
    plan (manifold3d, optional): the same solid planned here. A SolidCraft STL is not always closed (faces meshed one by one), so
    the volumes inside / outside are measured on the plan, and the plan is checked against the built solid: SolidCraft's own volume
    (solid_volume, cu in, from inspect.measure) and the built mesh's points from the plan's surface (plan_off_in)."""
    import trimesh
    ref = full_skin_tm if full_skin_tm is not None else skin_tm
    out = dict(solid_cu_in=round(float(solid_volume if solid_volume is not None else solid_tm.volume), 4), skin_cu_in=round(float(ref.volume), 4))
    out["ratio"] = round(out["solid_cu_in"] / max(out["skin_cu_in"], 1e-9), 3)
    closed = to_manifold(solid_tm)
    judge = plan if plan is not None else closed
    if plan is not None:
        pt = to_trimesh(plan)
        out["plan_cu_in"] = round(plan.volume(), 4)
        if solid_volume is not None:
            out["plan_vs_built_rel"] = float(f"{abs(plan.volume() - solid_volume) / max(solid_volume, 1e-9):.2e}")
        pv = np.asarray(solid_tm.vertices)
        out["plan_off_in"] = round(float(np.abs(trimesh.proximity.ProximityQuery(pt).signed_distance(pv)).max()), 4)
        surf = pt
    else:
        surf = solid_tm
    if judge.status().name != "NoError" or judge.volume() <= 0:
        out["outside_cu_in"] = None
        out["outside_note"] = "volume not measured: the solid's mesh is not one closed surface (give a plan)"
    else:
        out["outside_cu_in"] = round(max((to_manifold(ref) - judge).volume(), 0.0), 4)
    pq = trimesh.proximity.ProximityQuery(surf)
    pts = np.asarray(ref.vertices)
    sd = np.concatenate([pq.signed_distance(pts[i:i + 20000]) for i in range(0, len(pts), 20000)])   # + inside, - outside
    out["outside_max_in"] = round(float(max(0.0, -sd.min())), 4)
    out["outside_points"] = int((sd < -tol).sum())
    if (sd < -tol).any():
        worst = pts[int(np.argmin(sd))]
        out["outside_worst_at"] = [round(float(x), 3) for x in worst]
    pq = trimesh.proximity.ProximityQuery(solid_tm)                     # the joinery against the BUILT solid
    rows = []
    sk = np.asarray(skin_tm.vertices)
    for face in faces:
        p, n = face[0], face[1]
        s = (sk - p) @ unit(n)
        on = sk[np.abs(s) < 1e-3]
        if len(face) > 2 and face[2] is not None and len(on):          # the glue face only: where the other part's skin is too
            _, dist, _ = trimesh.proximity.closest_point(face[2], on)
            on = on[dist < 0.005]
        if len(on):
            d = np.abs(pq.signed_distance(on))
            rows.append(dict(what="joint face", at=[round(float(x), 3) for x in p], points=int(len(on)), max_in=round(float(d.max()), 4)))
    for j in joinery:
        if j.get("not_in_mesh"):
            rows.append(dict(what=j["name"], points=0, max_in=None, note=j["not_in_mesh"]))
            continue
        on = _points_on(sk, j)
        if not len(on):
            rows.append(dict(what=j["name"], points=0, max_in=None, note="no skin points on it"))
            continue
        d = np.abs(pq.signed_distance(on))
        rows.append(dict(what=j["name"], points=int(len(on)), max_in=round(float(d.max()), 4), p95_in=round(float(np.percentile(d, 95)), 4)))
    out["joinery"] = rows
    vals = [r["max_in"] for r in rows if r.get("max_in") is not None]
    out["joinery_max_in"] = round(max(vals), 4) if vals else None
    return out


def _points_on(pts, j, band=0.02):
    """the points that lie on a joinery record's walls or floor (within `band` of them, and inside its reach)"""
    if j["kind"] == "hole":
        u, w, n = plane_frame(j["n"])
    else:
        u, n = j["d"], j["n"]
        w = np.cross(n, u)
    q = pts - j["c"]
    x, y, z = q @ u, q @ w, q @ n
    inz = (z > j["z0"] - band) & (z < j["z1"] + band)
    if j["kind"] == "hole":
        r = np.hypot(x, y)
        R = j["dia"] / 2
        wall = np.abs(r - R) < band
        floor = (r < R + band) & ((np.abs(z - j["z0"]) < band) | (np.abs(z - j["z1"]) < band))
    else:
        if j["kind"] == "slot":
            h, R = (j["L"] - j["W"]) / 2, j["W"] / 2
            dist = np.hypot(np.maximum(np.abs(x) - h, 0), y) - R
        else:
            a, b, r = j["L"] / 2, j["W"] / 2, j["r"]
            dx, dy = np.maximum(np.abs(x) - (a - r), 0), np.maximum(np.abs(y) - (b - r), 0)
            dist = np.hypot(dx, dy) - r
        wall = np.abs(dist) < band
        floor = (dist < band) & ((np.abs(z - j["z0"]) < band) | (np.abs(z - j["z1"]) < band))
    # the open end of a cut lies on the joint face, which is checked as a face: walls and the far floor only
    keep = inz & (wall | floor)
    if j.get("open_end") is not None:
        keep &= np.abs(z - j["open_end"]) > band
    return pts[keep]


def fmt_in(v):
    """inches as the shop reads them, to the nearest 1/64"""
    n = int(round(v * 64))
    w, num, den = n // 64, n % 64, 64
    while num and num % 2 == 0:
        num //= 2
        den //= 2
    return f"{w}" if num == 0 else (f"{num}/{den}" if w == 0 else f"{w}-{num}/{den}")


def angle_deg(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, float(unit(a) @ unit(b))))))
