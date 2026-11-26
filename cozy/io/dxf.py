"""ASCII DXF vector importer using only the Python standard library."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
import math

from ._vec import (
    _apply,
    _distance,
    _flatten_homogeneous,
    _local_tol,
    _mul,
    _tolerances,
    finish,
    flatten_arc,
    flatten_bulge,
    flatten_ellipse,
    join_chains,
)


def _number(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("non-finite number")
    return result


def _get(data, code, default=None):
    return next((value for key, value in data if key == code), default)


def _float(data, code, default=0.0):
    return _number(_get(data, code, default))


def _int(data, code, default=0):
    return int(_float(data, code, default))


def _point(data, xcode=10, ycode=20):
    return [_float(data, xcode), _float(data, ycode)]


def _vertices(data, xcode=10, ycode=20):
    result = []
    current = None
    for code, value in data:
        if code == xcode:
            current = [_number(value), 0.0, 0.0]
            result.append(current)
        elif current is not None and code == ycode:
            current[1] = _number(value)
        elif current is not None and code == 42 and xcode == 10:
            current[2] = _number(value)
    return result


def _read_sections(path):
    try:
        with open(path, "rb") as stream:
            raw = stream.read()
    except OSError as exc:
        raise ValueError(f"unreadable DXF: {exc}") from exc

    if raw.startswith(b"AutoCAD Binary DXF"):
        raise ValueError("binary DXF: save as ASCII")

    lines = raw.decode("utf-8-sig", errors="replace").splitlines()
    if len(lines) % 2 and not lines[-1].strip():
        lines.pop()

    try:
        if not lines or len(lines) % 2:
            raise ValueError("incomplete group-code/value pair")
        pairs = [
            (int(lines[index].strip()), lines[index + 1].strip())
            for index in range(0, len(lines), 2)
        ]
    except ValueError as exc:
        raise ValueError(f"unreadable DXF: {exc}") from exc

    sections = {}
    index = 0
    while index < len(pairs):
        code, value = pairs[index]
        if code == 0 and value.upper() == "SECTION":
            if index + 1 >= len(pairs) or pairs[index + 1][0] != 2:
                raise ValueError("unreadable DXF: SECTION has no name")
            name = pairs[index + 1][1].upper()
            index += 2
            start = index
            while index < len(pairs) and pairs[index] != (0, "ENDSEC"):
                index += 1
            if index == len(pairs):
                raise ValueError("unreadable DXF: missing ENDSEC")
            sections.setdefault(name, []).extend(pairs[start:index])
        index += 1

    if not sections:
        raise ValueError("unreadable DXF: no sections")
    return sections


def _records(pairs):
    records = []
    for code, value in pairs:
        if code == 0:
            records.append((value.upper(), []))
        elif records:
            records[-1][1].append((code, value))
    return records


def _unit_info(header, warnings):
    units = 0
    for index, pair in enumerate(header):
        if pair == (9, "$INSUNITS"):
            for code, value in header[index + 1:]:
                if code in (0, 9):
                    break
                if code == 70:
                    try:
                        units = int(value)
                    except ValueError:
                        units = 0
                    break
            break

    known = {
        1: ("in", 1.0),
        2: ("ft", 12.0),
        4: ("mm", 1.0 / 25.4),
        5: ("cm", 1.0 / 2.54),
        6: ("m", 1000.0 / 25.4),
    }
    if units in known:
        return known[units]
    if units == 0:
        warnings.append("no $INSUNITS - assumed inches")
    else:
        warnings.append(f"unsupported $INSUNITS={units} - assumed inches")
    return "in", 1.0


def _polyline(vertices, closed, tol):
    if len(vertices) < 2:
        return []
    points = [vertices[0][:2]]
    count = len(vertices) if closed else len(vertices) - 1
    for index in range(count):
        start = vertices[index]
        end = vertices[(index + 1) % len(vertices)]
        points.extend(flatten_bulge(start[:2], end[:2], start[2], tol)[1:])
    return points


def _insert_knot(controls, knots, degree, value):
    """One homogeneous Boehm knot insertion; preserves the NURBS curve."""
    count = len(controls)
    span = bisect_right(knots, value) - 1
    multiplicity = knots.count(value)
    updated = [None] * (count + 1)

    for index in range(span - degree + 1):
        updated[index] = controls[index]
    for index in range(span - multiplicity + 1, count + 1):
        updated[index] = controls[index - 1]
    for index in range(span - degree + 1, span - multiplicity + 1):
        denominator = knots[index + degree] - knots[index]
        alpha = (value - knots[index]) / denominator
        updated[index] = tuple(
            (1.0 - alpha) * a + alpha * b
            for a, b in zip(controls[index - 1], controls[index])
        )

    if any(point is None for point in updated):
        raise ValueError("invalid knot vector")
    return updated, knots[:span + 1] + [value] + knots[span + 1:]


def _spline(data, tol, warnings):
    """Convert a NURBS to rational Bezier spans and flatten each span."""
    points = [point[:2] for point in _vertices(data)]
    if not points:
        fit = [point[:2] for point in _vertices(data, 11, 21)]
        if fit:
            warnings.append("SPLINE has only fit points - imported as a polyline")
            return [fit]
        raise ValueError("SPLINE has no control or fit points")

    degree = _int(data, 71, 3)
    knots = [_number(value) for code, value in data if code == 40]
    weights = [_number(value) for code, value in data if code == 41]
    if not weights:
        weights = [1.0] * len(points)

    if degree < 1 or degree >= len(points):
        raise ValueError("invalid SPLINE degree")
    if len(weights) != len(points):
        raise ValueError("SPLINE weight count does not match control points")
    if len(knots) != len(points) + degree + 1:
        raise ValueError("invalid SPLINE knot count")
    if any(a > b for a, b in zip(knots, knots[1:])):
        raise ValueError("SPLINE knots are not ordered")

    start, end = knots[degree], knots[len(points)]
    if start >= end:
        raise ValueError("empty SPLINE parameter domain")

    controls = [
        (point[0] * weight, point[1] * weight, weight)
        for point, weight in zip(points, weights)
    ]

    # Multiplicity p at each active knot exposes Bezier control polygons.
    # Insertion also supports unclamped active-domain endpoints.
    for value in sorted(set(knots)):
        if start <= value <= end:
            while knots.count(value) < degree:
                controls, knots = _insert_knot(
                    controls, knots, degree, value
                )

    paths = []
    for span in range(degree, len(controls)):
        if not (start <= knots[span] < knots[span + 1] <= end):
            continue
        piece = _flatten_homogeneous(
            controls[span - degree:span + 1], tol
        )
        if paths and _distance(paths[-1][-1], piece[0]) <= 1e-10:
            paths[-1].extend(piece[1:])
        else:
            paths.append(piece)
    return paths


def read_dxf(path, tol=0.002, join_tol=0.001):
    warnings = []
    tol, join_tol = _tolerances(tol, join_tol, warnings)
    sections = _read_sections(path)
    source_units, scale = _unit_info(sections.get("HEADER", []), warnings)
    skipped = Counter()
    paths = []

    blocks = {}
    records = _records(sections.get("BLOCKS", []))
    index = 0
    while index < len(records):
        kind, data = records[index]
        index += 1
        if kind != "BLOCK":
            continue
        name = str(_get(data, 2, _get(data, 3, ""))).casefold()
        contents = []
        while index < len(records) and records[index][0] != "ENDBLK":
            contents.append(records[index])
            index += 1
        try:
            blocks[name] = (_point(data), contents)
        except (ValueError, OverflowError):
            warnings.append(f"skipped malformed BLOCK {name!r}")

    def emit(points, layer, closed, matrix):
        paths.append({
            "layer": layer,
            "closed": bool(closed),
            "pts": [_apply(matrix, point) for point in points],
        })

    def walk(items, parent_matrix, inherited_layer="0", active=()):
        index = 0
        while index < len(items):
            kind, data = items[index]
            index += 1
            vertex_records = []

            if kind == "POLYLINE":
                while index < len(items) and items[index][0] == "VERTEX":
                    vertex_records.append(items[index][1])
                    index += 1
                if index < len(items) and items[index][0] == "SEQEND":
                    index += 1

            layer = str(_get(data, 8, "0"))
            if layer == "0":
                layer = inherited_layer

            try:
                if kind == "INSERT":
                    name = str(_get(data, 2, "")).casefold()
                    if _int(data, 70, 1) > 1 or _int(data, 71, 1) > 1:
                        warnings.append(
                            f"INSERT {name!r}: column/row array ignored; "
                            "imported first instance"
                        )
                    if name not in blocks:
                        warnings.append(f"skipped INSERT: missing block {name!r}")
                        continue
                    if name in active or len(active) >= 64:
                        warnings.append(f"skipped recursive INSERT {name!r}")
                        continue

                    base, contents = blocks[name]
                    angle = math.radians(_float(data, 50))
                    cosine, sine = math.cos(angle), math.sin(angle)
                    sx, sy = _float(data, 41, 1), _float(data, 42, 1)
                    insertion = (
                        cosine * sx, sine * sx,
                        -sine * sy, cosine * sy,
                        _float(data, 10), _float(data, 20),
                    )
                    insertion = _mul(
                        insertion, (1, 0, 0, 1, -base[0], -base[1])
                    )
                    walk(
                        contents,
                        _mul(parent_matrix, insertion),
                        layer,
                        active + (name,),
                    )
                    continue

                matrix = parent_matrix
                if kind in ("ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE"):
                    if _float(data, 230, 1) == -1:
                        matrix = _mul(matrix, (-1, 0, 0, 1, 0, 0))
                local_tol = _local_tol(tol, matrix)

                if kind == "LINE":
                    emit([_point(data), _point(data, 11, 21)], layer, False, matrix)

                elif kind in ("LWPOLYLINE", "POLYLINE"):
                    flags = _int(data, 70)
                    if kind == "POLYLINE" and flags & (16 | 64):
                        skipped["POLYLINE mesh"] += 1
                        continue
                    if kind == "LWPOLYLINE":
                        vertices = _vertices(data)
                    else:
                        vertices = [
                            [_float(vertex, 10), _float(vertex, 20),
                             _float(vertex, 42)]
                            for vertex in vertex_records
                        ]
                    closed = bool(flags & 1)
                    emit(
                        _polyline(vertices, closed, local_tol),
                        layer, closed, matrix,
                    )

                elif kind in ("ARC", "CIRCLE"):
                    center = _point(data)
                    radius = _float(data, 40)
                    if radius < 0:
                        raise ValueError("negative radius")
                    if kind == "CIRCLE":
                        start, end = 0.0, math.tau
                    else:
                        first, last = _float(data, 50), _float(data, 51)
                        start = math.radians(first)
                        end = start + math.radians((last - first) % 360.0)
                    emit(
                        flatten_arc(*center, radius, start, end, local_tol),
                        layer, kind == "CIRCLE", matrix,
                    )

                elif kind == "ELLIPSE":
                    center, major = _point(data), _point(data, 11, 21)
                    rx = math.hypot(*major)
                    ry = rx * _float(data, 40, 1)
                    if ry < 0:
                        raise ValueError("negative ellipse ratio")
                    start = _float(data, 41)
                    end = _float(data, 42, math.tau)
                    if end < start:
                        end += math.ceil((start - end) / math.tau) * math.tau
                    if math.isclose(end, start, abs_tol=1e-14):
                        end = start + math.tau
                    closed = math.isclose(
                        end - start, math.tau, rel_tol=0, abs_tol=1e-10
                    )
                    emit(
                        flatten_ellipse(
                            *center, rx, ry, start, end, local_tol,
                            math.atan2(major[1], major[0]),
                        ),
                        layer, closed, matrix,
                    )

                elif kind == "SPLINE":
                    pieces = _spline(data, local_tol, warnings)
                    closed = bool(_int(data, 70) & 3)
                    if closed and len(pieces) > 1:
                        warnings.append(
                            "discontinuous closed SPLINE imported as open pieces"
                        )
                    for piece in pieces:
                        emit(piece, layer, closed and len(pieces) == 1, matrix)

                else:
                    skipped[kind] += 1

            except (ValueError, TypeError, IndexError, ZeroDivisionError, OverflowError) as exc:
                warnings.append(f"skipped malformed {kind}: {exc}")

    walk(
        _records(sections.get("ENTITIES", [])),
        (scale, 0, 0, scale, 0, 0),
    )
    warnings.extend(
        f"skipped {count} {kind}" for kind, count in sorted(skipped.items())
    )
    return finish(
        join_chains(paths, join_tol), path, "dxf", warnings, source_units
    )
