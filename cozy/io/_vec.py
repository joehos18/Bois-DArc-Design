"""Shared geometry, flattening, normalization, and joining helpers."""

from __future__ import annotations

import math
import os


IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
CLOSE_EPS = 1e-6
DEDUPE_EPS = 1e-12


def _distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _mul(a, b):
    """Compose affine matrices: the returned matrix applies b, then a."""
    aa, ab, ac, ad, ae, af = a
    ba, bb, bc, bd, be, bf = b
    return (
        aa * ba + ac * bb,
        ab * ba + ad * bb,
        aa * bc + ac * bd,
        ab * bc + ad * bd,
        aa * be + ac * bf + ae,
        ab * be + ad * bf + af,
    )


def _apply(matrix, point):
    a, b, c, d, e, f = matrix
    x, y = point
    return [a * x + c * y + e, b * x + d * y + f]


def _max_scale(matrix):
    """Largest singular value of an affine matrix's linear part."""
    a, b, c, d = matrix[:4]
    largest = max(abs(a), abs(b), abs(c), abs(d))
    if largest == 0:
        return 0.0
    a, b, c, d = (value / largest for value in (a, b, c, d))
    trace = a * a + b * b + c * c + d * d
    determinant = (a * d - b * c) ** 2
    discriminant = max(0.0, trace * trace - 4.0 * determinant)
    return largest * math.sqrt((trace + math.sqrt(discriminant)) / 2.0)


def _local_tol(tol, matrix):
    scale = _max_scale(matrix)
    return tol / scale if scale else tol


def _tolerances(tol, join_tol, warnings):
    def checked(value, default, name, allow_zero):
        try:
            value = float(value)
        except (TypeError, ValueError, OverflowError):
            value = float("nan")
        valid = math.isfinite(value) and (
            value >= 0 if allow_zero else value > 0
        )
        if not valid:
            warnings.append(f"invalid {name} - used {default} inches")
            return default
        return value

    return (
        checked(tol, 0.002, "tol", False),
        checked(join_tol, 0.001, "join_tol", True),
    )


def _arc_steps(radius_bound, sweep, tol):
    if radius_bound == 0 or sweep == 0:
        return 1

    # For a parametric ellipse, ||p''|| <= radius_bound. Linear
    # interpolation error is therefore <= radius_bound * step**2 / 8.
    # Use half the permitted error, also improving polygon area accuracy.
    step = min(math.pi / 2.0, math.sqrt(4.0 * tol / radius_bound))
    count = max(2, math.ceil(abs(sweep) / step))
    count += count % 2  # Include the midpoint of a semicircle.
    if math.isclose(abs(sweep), math.tau, rel_tol=0, abs_tol=1e-10):
        count = ((count + 3) // 4) * 4
    return count


def flatten_ellipse(cx, cy, rx, ry, a0, a1, tol, rotation=0.0):
    """Flatten an ellipse; angles and rotation are radians."""
    rx, ry = abs(rx), abs(ry)
    count = _arc_steps(max(rx, ry), a1 - a0, tol)
    cr, sr = math.cos(rotation), math.sin(rotation)
    result = []
    for index in range(count + 1):
        angle = a0 + (a1 - a0) * index / count
        x, y = rx * math.cos(angle), ry * math.sin(angle)
        result.append([cx + cr * x - sr * y, cy + sr * x + cr * y])
    return result


def flatten_arc(cx, cy, r, a0, a1, tol):
    """Flatten a circular arc; signed sweeps and radians are supported."""
    return flatten_ellipse(cx, cy, r, r, a0, a1, tol)


def flatten_bulge(p0, p1, bulge, tol):
    """Flatten a DXF bulge, where bulge = tan(signed_sweep / 4)."""
    chord = _distance(p0, p1)
    if chord == 0 or abs(bulge) < 1e-15:
        return [list(p0), list(p1)]

    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    offset = (1.0 - bulge * bulge) / (4.0 * bulge)
    cx = (p0[0] + p1[0]) / 2.0 - dy * offset
    cy = (p0[1] + p1[1]) / 2.0 + dx * offset
    radius = chord * (1.0 + bulge * bulge) / (4.0 * abs(bulge))
    start = math.atan2(p0[1] - cy, p0[0] - cx)
    result = flatten_arc(
        cx, cy, radius, start, start + 4.0 * math.atan(bulge), tol
    )
    result[0], result[-1] = list(p0), list(p1)
    return result


def _segment_distance(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    denominator = dx * dx + dy * dy
    if denominator == 0:
        return _distance(point, start)
    t = (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / denominator
    t = min(1.0, max(0.0, t))
    return math.hypot(
        point[0] - start[0] - t * dx,
        point[1] - start[1] - t * dy,
    )


def _split_bezier(controls):
    """de Casteljau subdivision, including homogeneous control points."""
    rows = [list(controls)]
    while len(rows[-1]) > 1:
        previous = rows[-1]
        rows.append([
            tuple((a + b) / 2.0 for a, b in zip(left, right))
            for left, right in zip(previous, previous[1:])
        ])
    left = [row[0] for row in rows]
    right = [row[-1] for row in reversed(rows)]
    return left, right


def _project(point):
    x, y, weight = point
    if weight == 0:
        raise ValueError("rational curve has a zero denominator")
    return [x / weight, y / weight]


def _flatten_homogeneous(controls, tol):
    """Flatten a rational Bezier using its projected convex hull.

    Mixed-sign weights are subdivided until each segment has weights of
    one sign. A denominator singularity cannot form a finite polyline.
    """
    result = [_project(controls[0])]
    stack = [(list(controls), 0)]
    while stack:
        current, depth = stack.pop()
        weights = [point[2] for point in current]
        one_sign = min(weights) > 0 or max(weights) < 0

        if one_sign:
            projected = [_project(point) for point in current]
            start, end = projected[0], projected[-1]
            error = max(
                (_segment_distance(point, start, end)
                 for point in projected[1:-1]),
                default=0.0,
            )
            if error <= tol:
                result.append(end)
                continue
        elif depth >= 60:
            raise ValueError("rational curve has a zero denominator")

        left, right = _split_bezier(current)
        stack.append((right, depth + 1))
        stack.append((left, depth + 1))
    return result


def flatten_cubic(p0, p1, p2, p3, tol):
    controls = [(point[0], point[1], 1.0) for point in (p0, p1, p2, p3)]
    return _flatten_homogeneous(controls, tol)


def flatten_quad(p0, p1, p2, tol):
    controls = [(point[0], point[1], 1.0) for point in (p0, p1, p2)]
    return _flatten_homogeneous(controls, tol)


def _clean_path(path):
    points = []
    for point in path.get("pts", []):
        current = [float(point[0]), float(point[1])]
        if not all(math.isfinite(value) for value in current):
            continue
        if not points or _distance(points[-1], current) > DEDUPE_EPS:
            points.append(current)

    closed = bool(path.get("closed", False))
    if len(points) > 1 and _distance(points[0], points[-1]) <= CLOSE_EPS:
        points.pop()
        closed = True

    if len(points) < 2:
        return None
    return {
        "layer": str(path.get("layer", "0")),
        "closed": closed,
        "pts": points,
    }


def join_chains(paths, join_tol):
    """Join nearest matching open endpoints, strictly within each layer.

    At a junction with multiple possible partners, nearest distance wins;
    input order breaks ties. Existing closed paths never consume pieces.
    """
    pending = []
    for path in paths:
        cleaned = _clean_path(path)
        if cleaned is not None:
            pending.append(cleaned)

    result = []
    while pending:
        chain = pending.pop(0)
        while not chain["closed"]:
            points = chain["pts"]
            if (
                len(points) > 2
                and _distance(points[0], points[-1]) <= join_tol
            ):
                chain["closed"] = True
                break

            best = None
            for index, candidate in enumerate(pending):
                if (
                    candidate["closed"]
                    or candidate["layer"] != chain["layer"]
                ):
                    continue
                other = candidate["pts"]
                for chain_end, chain_point in enumerate((points[0], points[-1])):
                    for other_end, other_point in enumerate((other[0], other[-1])):
                        distance = _distance(chain_point, other_point)
                        choice = (distance, index, chain_end, other_end)
                        if distance <= join_tol and (
                            best is None or choice < best
                        ):
                            best = choice

            if best is None:
                break

            _, index, chain_end, other_end = best
            other = pending.pop(index)["pts"]
            if chain_end == 0:
                points = list(reversed(points))
            if other_end == 1:
                other = list(reversed(other))

            # Retain both nearby endpoints: the connector remains explicit.
            merged = _clean_path({
                "layer": chain["layer"],
                "closed": False,
                "pts": points + other,
            })
            if merged is None:
                break
            chain = merged

        cleaned = _clean_path(chain)
        if cleaned is not None:
            result.append(cleaned)
    return result


def finish(paths, source, fmt, warnings, source_units):
    """Normalize paths and produce the common JSON-friendly result."""
    cleaned = []
    for path in paths:
        current = _clean_path(path)
        if current is not None:
            cleaned.append(current)

    points = [point for path in cleaned for point in path["pts"]]
    if points:
        bbox = [
            min(point[0] for point in points),
            min(point[1] for point in points),
            max(point[0] for point in points),
            max(point[1] for point in points),
        ]
    else:
        bbox = [0.0, 0.0, 0.0, 0.0]

    return {
        "source": os.fsdecode(os.fspath(source)),
        "format": fmt,
        "units": "in",
        "paths": cleaned,
        "bbox": bbox,
        "warnings": list(dict.fromkeys(str(item) for item in warnings)),
        "source_units": str(source_units),
    }
