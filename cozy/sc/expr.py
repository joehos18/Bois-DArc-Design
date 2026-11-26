"""SolidCraft parameter expressions (`DoorWidth - 2*FrameWidth`, `0.875 in`, `atan(FieldBevel / FieldRise)`), evaluated in INCHES.

Strict on purpose: SolidCraft quietly gives a unit-less number the unit of whatever it is added to (`width + 5` adds 5 in for an inch
parameter, 5 mm otherwise). Our CAM must never guess, so a unit-less number added to a length, or a unit-less result where a length
is expected, is REFUSED with the expression in the message. Every value we compute is also checked against SolidCraft's own numbers
(cozy.sc.importer), so a difference in grammar shows up as a refusal, never as a wrong cut.

A value is (number, length power, angle power): lengths in inches, angles in radians."""
import math
import re

# unit: (mm per unit or None, length power, angle power, factor) - metric lengths are DIVIDED by 25.4 (50.8 mm is exactly 2 in)
UNITS = {"mm": (1.0, 1, 0), "cm": (10.0, 1, 0), "m": (1000.0, 1, 0), "in": (None, 1, 0, 1.0), "inch": (None, 1, 0, 1.0),
         "ft": (None, 1, 0, 12.0), "yd": (None, 1, 0, 36.0), "mil": (None, 1, 0, 0.001),
         "deg": (None, 0, 1, math.pi / 180), "rad": (None, 0, 1, 1.0)}


def _conv(val, unit):
    u = UNITS[unit]
    return V(val * u[0] / 25.4 if u[0] is not None else val * u[3], u[1], u[2])
CONST = {"pi": math.pi, "PI": math.pi}
_TOK = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)|([A-Za-z_][A-Za-z_0-9]*)|(.))")


class ExprError(ValueError):
    pass


class V:
    __slots__ = ("v", "L", "A")

    def __init__(self, v, L=0, A=0):
        if not math.isfinite(v):
            raise ExprError("not a finite number")
        self.v, self.L, self.A = float(v), L, A

    def dim(self):
        return (self.L, self.A)


def _tokens(s):
    out, i = [], 0
    s = s.strip()
    while i < len(s):
        m = _TOK.match(s, i)
        if not m or m.end() == i:
            raise ExprError(f"cannot read {s[i:]!r}")
        num, name, op = m.groups()
        if num is not None:
            out.append(("num", float(num)))
        elif name is not None:
            out.append(("name", name))
        elif op.strip():
            out.append(("op", op))
        i = m.end()
    return out


class _P:
    def __init__(self, text, lookup):
        self.t, self.k, self.text, self.lookup = _tokens(text), 0, text, lookup

    def peek(self):
        return self.t[self.k] if self.k < len(self.t) else (None, None)

    def take(self, kind=None, val=None):
        tk = self.peek()
        if tk[0] is None or (kind and tk[0] != kind) or (val and tk[1] != val):
            raise ExprError(f"{self.text!r}: expected {val or kind}, got {tk[1]!r}")
        self.k += 1
        return tk

    def expr(self):
        a = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            b = self.term()
            if a.dim() != b.dim():
                raise ExprError(f"{self.text!r}: adds a {_dname(a)} and a {_dname(b)} - give every number its unit (SolidCraft would guess one)")
            a = V(a.v + b.v if op == "+" else a.v - b.v, a.L, a.A)
        return a

    def term(self):
        a = self.unary()
        while True:
            nk, nv = self.peek()
            # a unit after a value multiplies it, left to right with * and / - as SolidCraft reads `3/4 in` (crates/doc/src/expr.rs
            # term: juxtaposition): (3/4) in, never 3 / (4 in) (10-23: Send refused a 3/4 in extrude as "a L^-1")
            if nk == "name" and nv in UNITS:
                self.take()
                u = _conv(a.v, nv)                                      # metric DIVIDED by 25.4: 50.8 mm is exactly 2 in
                a = V(u.v, a.L + u.L, a.A + u.A)
                continue
            if (nk, nv) not in (("op", "*"), ("op", "/")):
                break
            op = self.take()[1]
            b = self.unary()
            if op == "*":
                a = V(a.v * b.v, a.L + b.L, a.A + b.A)
            else:
                if b.v == 0:
                    raise ExprError(f"{self.text!r}: divides by zero")
                a = V(a.v / b.v, a.L - b.L, a.A - b.A)
        return a

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take()
            a = self.unary()
            return V(-a.v, a.L, a.A)
        if self.peek() == ("op", "+"):
            self.take()
            return self.unary()
        return self.power()

    def power(self):
        a = self.atom()
        if self.peek() == ("op", "^"):
            self.take()
            b = self.unary()
            if b.dim() != (0, 0) or b.v != int(b.v):
                raise ExprError(f"{self.text!r}: powers must be whole unit-less numbers")
            a = V(a.v ** int(b.v), a.L * int(b.v), a.A * int(b.v))
        return a

    def atom(self):
        kind, val = self.peek()
        if kind == "num":
            self.take()
            return V(val)
        if kind == "name":
            self.take()
            if self.peek() == ("op", "("):
                self.take()
                args = [self.expr()]
                while self.peek() in (("op", ","), ("op", ";")):
                    self.take()
                    args.append(self.expr())
                self.take("op", ")")
                return _call(val, args, self.text)
            if val in CONST:
                return V(CONST[val])
            return self.lookup(val)
        if (kind, val) == ("op", "("):
            self.take()
            a = self.expr()
            self.take("op", ")")
            return a
        raise ExprError(f"{self.text!r}: unexpected {val!r}")


def _dname(v):
    return {(0, 0): "unit-less number", (1, 0): "length", (0, 1): "angle"}.get(v.dim(), f"L^{v.L} A^{v.A}")


def _call(f, a, text):
    def one():
        if len(a) != 1:
            raise ExprError(f"{text!r}: {f}() takes one argument")
        return a[0]
    if f in ("sin", "cos", "tan"):
        x = one()
        if x.dim() not in ((0, 1),):
            raise ExprError(f"{text!r}: {f}() needs an angle with its unit (deg / rad)")
        return V(getattr(math, f)(x.v))
    if f in ("asin", "acos", "atan"):
        x = one()
        if x.dim() != (0, 0):
            raise ExprError(f"{text!r}: {f}() takes a unit-less ratio")
        return V(getattr(math, f)(x.v), 0, 1)
    if f == "atan2":
        if len(a) != 2 or a[0].dim() != a[1].dim():
            raise ExprError(f"{text!r}: atan2(y, x) needs two values of the same kind")
        return V(math.atan2(a[0].v, a[1].v), 0, 1)
    if f == "sqrt":
        x = one()
        if x.L % 2 or x.A % 2 or x.v < 0:
            raise ExprError(f"{text!r}: sqrt of {_dname(x)} {x.v}")
        return V(math.sqrt(x.v), x.L // 2, x.A // 2)
    if f == "abs":
        x = one()
        return V(abs(x.v), x.L, x.A)
    if f in ("min", "max"):
        if not a or any(x.dim() != a[0].dim() for x in a):
            raise ExprError(f"{text!r}: {f}() of mixed kinds")
        return V((min if f == "min" else max)(x.v for x in a), a[0].L, a[0].A)
    if f == "hypot":
        if len(a) != 2 or a[0].dim() != a[1].dim():
            raise ExprError(f"{text!r}: hypot(a, b) of mixed kinds")
        return V(math.hypot(a[0].v, a[1].v), a[0].L, a[0].A)
    raise ExprError(f"{text!r}: function {f}() is not supported by the Cozy importer yet")


_MIXED = re.compile(r'^\s*(-?)(\d+)[ -]+(\d+)/(\d+)\s*("|[A-Za-z]+)?\s*$')


def mixed_number(s):
    """a whole entry that is a mixed number, as SolidCraft reads it (its own `2 1/8"`, #1802) plus the fork's dash form `17-7/8`
    (crates/doc/src/expr.rs shop_fraction) -> V, else None. No unit: a plain number (refused where a length is needed)."""
    m = _MIXED.match(s)
    if not m:
        return None
    sign, w, n, d, u = m.groups()
    if int(d) == 0 or int(n) >= int(d):
        return None                                                    # not a proper fraction: read as written
    v = int(w) + int(n) / int(d)
    v = -v if sign else v
    if u is None:
        return V(v)
    u = "in" if u == '"' else u
    if u not in UNITS:
        return None
    return _conv(v, u)


def evaluate(text, lookup):
    if isinstance(text, (int, float)):
        raise ExprError(f"bare number {text}: SolidCraft reads it as mm - write it with its unit")
    mixed = mixed_number(str(text))
    if mixed is not None:
        return mixed
    p = _P(str(text), lookup)
    v = p.expr()
    if p.k != len(p.t):
        raise ExprError(f"{text!r}: unexpected {p.t[p.k][1]!r}")
    return v


def length(text, lookup):
    v = evaluate(text, lookup)
    if v.dim() != (1, 0):
        raise ExprError(f"{text!r} is a {_dname(v)}, a length was expected - give it its unit")
    return v.v


class Params:
    """the design's parameters, resolved in any order (a loop is refused); values in inches / radians / plain numbers"""

    def __init__(self, records):
        self.rec = {r["name"]: r for r in records}
        self.val, self._busy = {}, set()

    def get(self, name):
        if name in self.val:
            return self.val[name]
        if name not in self.rec:
            raise ExprError(f"unknown parameter {name!r}")
        if name in self._busy:
            raise ExprError(f"parameter {name!r} refers to itself")
        self._busy.add(name)
        r = self.rec[name]
        v = evaluate(r["expr"], self.get)
        unit = (r.get("unit") or "").strip()
        if unit in UNITS and UNITS[unit][1:3] != v.dim():
            if v.dim() == (0, 0):
                raise ExprError(f"parameter {name} = {r['expr']!r} has no unit (SolidCraft would read it as {unit}) - write the unit")
            raise ExprError(f"parameter {name} = {r['expr']!r} is a {_dname(v)}, not {unit}")
        self._busy.discard(name)
        self.val[name] = v
        return v

    def all(self):
        return {n: self.get(n) for n in self.rec}
