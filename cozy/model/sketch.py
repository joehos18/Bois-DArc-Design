"""Sketches with Fusion's constraint set (plan 3i) on FreeCAD's Sketcher solver.

  sk = Sketch(doc, "door_outline", sheet)          # sheet = the parameter Spreadsheet (aliases = parameter names)
  r = sk.rect(0, 0, 10, 17)                          # like Fusion's rectangle: 4 lines + coincident/horizontal/vertical added for you
  sk.constrain("fix", r.corner(0))                   # or tie it to the origin: sk.constrain("coincident", r.corner(0), sk.origin)
  sk.dim(r.bottom, "=DoorWidth")                     # a dimension is a number OR a formula on named parameters
  sk.dim(r.left, "=DoorHeight - 2 * FrameWidth", ref=True)   # ref=True: a driven (reference) dimension - shows, never locks
  sk.dof(), sk.conflicts(), sk.fully_constrained()

Conflicts are never silent: conflicts() names the constraints that disagree, and solve() raises instead of keeping a wrong shape.
Production rule: preflight() lists every sketch that is not fully constrained (a loose sketch moves when a parameter changes)."""
import re

from .. import fc

KINDS = ("horizontal", "vertical", "coincident", "tangent", "smooth", "equal", "parallel", "perpendicular", "concentric",
         "collinear", "midpoint", "symmetric", "fix")
POS = {"start": 1, "end": 2, "center": 3}


class Pt:
    """a point of a geometry: (geo index, 1 start | 2 end | 3 centre); the origin is geo -1, pos 1"""

    def __init__(self, geo, pos):
        self.geo, self.pos = geo, pos

    def __repr__(self):
        return f"Pt({self.geo},{self.pos})"


class Geo:
    def __init__(self, idx):
        self.i = idx
        self.start, self.end, self.center = Pt(idx, 1), Pt(idx, 2), Pt(idx, 3)


class Rect:
    def __init__(self, lines):
        self.bottom, self.right, self.top, self.left = lines

    def corner(self, k):
        return [self.bottom.start, self.right.start, self.top.start, self.left.start][k]


class SketchConflict(RuntimeError):
    pass


class Sketch:
    def __init__(self, doc, name, sheet=None):
        fc.load()
        self.doc, self.sheet = doc, sheet
        self.obj = doc.addObject("Sketcher::SketchObject", name)
        self.origin = Pt(-1, 1)
        self.names = {}

    # ---------------------------------------------------------------- geometry
    def line(self, p0, p1):
        import FreeCAD
        import Part
        V = FreeCAD.Vector
        return Geo(self.obj.addGeometry(Part.LineSegment(V(p0[0], p0[1], 0), V(p1[0], p1[1], 0))))

    def circle(self, c, r):
        import FreeCAD
        import Part
        return Geo(self.obj.addGeometry(Part.Circle(FreeCAD.Vector(c[0], c[1], 0), FreeCAD.Vector(0, 0, 1), r)))

    def arc(self, c, r, a0, a1):
        import FreeCAD
        import Part
        circ = Part.Circle(FreeCAD.Vector(c[0], c[1], 0), FreeCAD.Vector(0, 0, 1), r)
        return Geo(self.obj.addGeometry(Part.ArcOfCircle(circ, a0, a1)))

    def rect(self, x, y, w, h):
        """Fusion's 2-point rectangle: 4 lines, corners joined, horizontal/vertical added (auto constraints)"""
        P = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        L = [self.line(P[k], P[(k + 1) % 4]) for k in range(4)]
        for k in range(4):
            self._add("Coincident", L[k].i, 2, L[(k + 1) % 4].i, 1)
        self._add("Horizontal", L[0].i); self._add("Horizontal", L[2].i)
        self._add("Vertical", L[1].i); self._add("Vertical", L[3].i)
        return Rect(L)

    # ---------------------------------------------------------------- constraints
    def _add(self, *args):
        import Sketcher
        return self.obj.addConstraint(Sketcher.Constraint(*args))

    def constrain(self, kind, a, b=None, c=None, name=None):
        """the Fusion set: horizontal vertical coincident tangent smooth equal parallel perpendicular concentric collinear midpoint
        symmetric fix. a/b are Geo (lines, arcs, circles) or Pt (points)."""
        k = kind.lower()
        if k not in KINDS:
            raise ValueError(f"{kind}: not a constraint (have {KINDS})")
        if k in ("horizontal", "vertical"):
            i = self._add(kind.capitalize(), a.i) if b is None else self._add(kind.capitalize(), a.geo, a.pos, b.geo, b.pos)
        elif k == "coincident":
            i = self._add("Coincident", a.geo, a.pos, b.geo, b.pos)
        elif k in ("tangent", "smooth"):                 # smooth = tangent end to end (G1 - FreeCAD's solver has no G2 for lines/arcs)
            i = self._add("Tangent", a.i, b.i) if isinstance(a, Geo) else self._add("Tangent", a.geo, a.pos, b.geo, b.pos)
        elif k == "equal":
            i = self._add("Equal", a.i, b.i)
        elif k == "parallel":
            i = self._add("Parallel", a.i, b.i)
        elif k == "perpendicular":
            i = self._add("Perpendicular", a.i, b.i)
        elif k == "concentric":
            i = self._add("Coincident", a.i, 3, b.i, 3)
        elif k == "collinear":
            self._add("Parallel", a.i, b.i)
            i = self._add("PointOnObject", b.i, 1, a.i)
        elif k == "midpoint":                            # point a sits at the middle of line b
            i = self._add("Symmetric", b.i, 1, b.i, 2, a.geo, a.pos)
        elif k == "symmetric":                           # points a, b symmetric about line c
            i = self._add("Symmetric", a.geo, a.pos, b.geo, b.pos, c.i)
        elif k == "fix":
            i = self._add("Block", a.i) if isinstance(a, Geo) else self._fix_point(a)
        if name:
            self.obj.renameConstraint(i, name); self.names[name] = i
        return i

    def _fix_point(self, p):
        x, y = self._point_xy(p)
        self._add("DistanceX", p.geo, p.pos, x)
        return self._add("DistanceY", p.geo, p.pos, y)

    def _point_xy(self, p):
        v = self.obj.getPoint(p.geo, p.pos)
        return v.x, v.y

    def dim(self, target, value, kind=None, ref=False, name=None):
        """number or '=formula' on parameter names. target: a line (length), a circle/arc (radius), or (Pt, Pt) with kind 'x'/'y'/'distance'"""
        formula = isinstance(value, str) and value.strip().startswith("=")
        v0 = 1.0 if formula else float(value)
        if isinstance(target, tuple):
            a, b = target
            ty = {"x": "DistanceX", "y": "DistanceY", None: "Distance", "distance": "Distance"}[kind]
            i = self._add(ty, a.geo, a.pos, b.geo, b.pos, v0)
        elif kind in ("radius", "diameter") or (kind is None and self._is_round(target)):
            i = self._add("Diameter" if kind == "diameter" else "Radius", target.i, v0)
        else:
            i = self._add("Distance", target.i, v0)
        if name:
            self.obj.renameConstraint(i, name); self.names[name] = i
        if formula:
            self.obj.setExpression(f"Constraints[{i}]", self._expr(value.strip()[1:]))
        if ref:
            self.obj.setDriving(i, False)
        self.solve()
        return i

    def _is_round(self, g):
        return type(self.obj.Geometry[g.i]).__name__ in ("Circle", "ArcOfCircle")

    def _expr(self, f):
        """'RailWidth - 2 * Bead' -> 'Params.RailWidth - 2 * Params.Bead' (names that are parameters on the sheet)"""
        if self.sheet is None:
            raise ValueError("a formula dimension needs the parameter sheet")
        from . import sheet as sh
        names = set(sh.read(self.sheet))
        def rep(m):
            w = m.group(0)
            if w in names:
                return f"{self.sheet.Name}.{w}"
            raise KeyError(f"no parameter {w!r} on the sheet")
        return re.sub(r"\b[A-Za-z_][A-Za-z0-9_]*\b", rep, f)

    # ---------------------------------------------------------------- state
    def solve(self):
        self.doc.recompute()
        r = self.obj.solve()
        if self.obj.ConflictingConstraints or r == -3:
            raise SketchConflict(self.explain())
        return r

    def dof(self):
        self.obj.solve()
        return int(self.obj.DoF)

    def fully_constrained(self):
        self.obj.solve()
        return bool(self.obj.FullyConstrained)

    def conflicts(self):
        """[(index, type, name)] of the constraints that disagree (FreeCAD reports 1-based)"""
        self.obj.solve()
        out = []
        for k in self.obj.ConflictingConstraints:
            c = self.obj.Constraints[k - 1]
            out.append((k - 1, c.Type, c.Name))
        return out

    def explain(self):
        cs = self.conflicts()
        return "sketch {}: these constraints disagree: {}".format(self.obj.Label, ", ".join(f"#{i} {t}{' ' + n if n else ''}" for i, t, n in cs))

    def remove(self, index):
        self.obj.delConstraint(index)
        self.doc.recompute()

    def length(self, g):
        return float(self.obj.Geometry[g.i].length())


def preflight(doc):
    """every production sketch must be fully constrained before CAM: returns [(label, dof)] that are not"""
    bad = []
    for o in doc.Objects:
        if o.TypeId == "Sketcher::SketchObject":
            o.solve()
            if not o.FullyConstrained or o.ConflictingConstraints:
                bad.append((o.Label, int(o.DoF)))
    return bad
