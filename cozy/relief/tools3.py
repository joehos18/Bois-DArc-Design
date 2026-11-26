"""Pure heightmap construction and editing tools.

Coordinates and heights are in inches. Rows increase along world Y.
Every result owns its array and origin list; inputs are never modified.

Generated grids include their boundary samples. Samples beyond a returned
grid are implicitly zero.

Offset uses a hemisphere normalized to zero at its apex, so a constant
surface keeps its height. Combine operations start with a zero surface;
subtract may therefore produce negative heights.
"""

from collections.abc import Mapping
import math

import numpy as np
from scipy import ndimage
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.prepared import prep


__all__ = [
    "spin",
    "extrude",
    "sweep2",
    "weave",
    "smooth",
    "fade",
    "tilt",
    "offset",
    "scale_height",
    "zero_below",
    "multiply",
    "combine_layers",
]


def _number(value, name):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def _positive(value, name):
    value = _number(value, name)
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _pair(value, name):
    result = np.asarray(value, dtype=float)
    if result.shape != (2,) or not np.all(np.isfinite(result)):
        raise ValueError(f"{name} must contain two finite numbers")
    return result


def _heightmap(value):
    z = np.asarray(value, dtype=float)
    if z.ndim != 2 or z.size == 0 or not np.all(np.isfinite(z)):
        raise ValueError("z must be a nonempty, finite 2D array")
    return z


def _relief(r):
    if not isinstance(r, Mapping):
        raise ValueError("a relief must be a mapping")
    return (
        _heightmap(r["z"]),
        _positive(r["res"], "res"),
        _pair(r["origin"], "origin"),
    )


def _result(z, res, origin):
    return {
        "z": np.array(z, dtype=float, copy=True),
        "res": float(res),
        "origin": [float(origin[0]), float(origin[1])],
    }


def _inches(value):
    from ..units import parse
    return parse(value)


def _profile(profile):
    points = np.asarray([[_inches(a), _inches(b)] for a, b in profile], dtype=float)
    if (
        points.ndim != 2
        or points.shape[1] != 2
        or len(points) < 2
        or not np.all(np.isfinite(points))
    ):
        raise ValueError("profile must contain at least two finite [u, h] points")
    if points[0, 0] != 0 or np.any(np.diff(points[:, 0]) <= 0):
        raise ValueError("profile u must start at zero and strictly increase")
    return points


def _evaluate(profile, u):
    return np.interp(u, profile[:, 0], profile[:, 1], left=0.0, right=0.0)


def _grid(bounds, res, pad=0.0):
    xmin, ymin, xmax, ymax = bounds
    xmin, ymin = xmin - pad, ymin - pad
    xmax, ymax = xmax + pad, ymax + pad

    def count(low, high):
        intervals = (high - low) / res
        nearest = round(intervals)
        # Avoid an extra cell caused solely by floating-point roundoff.
        tolerance = 32 * np.finfo(float).eps * max(1.0, abs(intervals))
        if abs(intervals - nearest) <= tolerance:
            intervals = nearest
        return int(math.ceil(intervals)) + 1

    xs = xmin + np.arange(count(xmin, xmax), dtype=float) * res
    ys = ymin + np.arange(count(ymin, ymax), dtype=float) * res
    x, y = np.meshgrid(xs, ys)
    return x, y, [xmin, ymin]


def _rail(rail, closed=None):
    points = np.asarray([[_inches(a), _inches(b)] for a, b in rail], dtype=float)
    if (
        points.ndim != 2
        or points.shape[1] != 2
        or len(points) < 2
        or not np.all(np.isfinite(points))
    ):
        raise ValueError("rail must contain at least two finite [x, y] points")

    # Consecutive duplicates do not define a travel direction.
    keep = np.r_[True, np.any(np.diff(points, axis=0) != 0, axis=1)]
    points = points[keep]
    if len(points) < 2:
        raise ValueError("rail must have positive length")

    if closed is not None and not isinstance(closed, (bool, np.bool_)):
        raise ValueError("closed must be True, False, or None")
    if closed and not np.array_equal(points[0], points[-1]):
        points = np.vstack((points, points[0]))
    return LineString(points)


def _distances(line, x, y):
    """Use vectorized Shapely 2 operations, with a Shapely 1 fallback."""
    if hasattr(shapely, "points") and hasattr(shapely, "distance"):
        return np.asarray(shapely.distance(line, shapely.points(x, y)), dtype=float)
    values = (
        line.distance(Point(float(px), float(py)))
        for px, py in zip(x.ravel(), y.ravel())
    )
    return np.fromiter(values, dtype=float, count=x.size).reshape(x.shape)


def _covered(polygon, x, y):
    if hasattr(shapely, "points") and hasattr(shapely, "covers"):
        return np.asarray(shapely.covers(polygon, shapely.points(x, y)), dtype=bool)
    prepared = prep(polygon)
    values = (
        prepared.covers(Point(float(px), float(py)))
        for px, py in zip(x.ravel(), y.ravel())
    )
    return np.fromiter(values, dtype=bool, count=x.size).reshape(x.shape)


def _signed_distances(line, x, y):
    """Choose the side of the nearest segment.

    Equidistant segments use the first segment in travel order. Collinear
    points beyond an endpoint use the positive side.
    """
    best_squared = np.full(x.shape, np.inf)
    side = np.ones(x.shape)
    points = np.asarray(line.coords, dtype=float)

    for a, b in zip(points[:-1], points[1:]):
        vx, vy = b - a
        length_squared = vx * vx + vy * vy
        if length_squared == 0:
            continue
        px, py = x - a[0], y - a[1]
        t = np.clip((px * vx + py * vy) / length_squared, 0.0, 1.0)
        squared = (px - t * vx) ** 2 + (py - t * vy) ** 2
        nearer = squared < best_squared
        cross = vx * py - vy * px
        side[nearer] = np.where(cross[nearer] >= 0, 1.0, -1.0)
        best_squared[nearer] = squared[nearer]

    return side * _distances(line, x, y)


def _sample_rail(line, samples):
    """Densify by arc length while retaining every original corner."""
    points = np.asarray(line.coords, dtype=float)
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    stations = np.r_[0.0, np.cumsum(lengths)]
    requested = np.linspace(0.0, stations[-1], samples)
    stations_out = np.unique(np.r_[stations, requested])
    coordinates = np.column_stack(
        [
            np.interp(stations_out, stations, points[:, 0]),
            np.interp(stations_out, stations, points[:, 1]),
        ]
    )
    return LineString(coordinates)


def spin(profile, center=(0, 0), res=0.01):
    """Revolve a radial profile, with two cells of padding."""
    profile = _profile(profile)
    center = _pair([_inches(center[0]), _inches(center[1])], "center")
    res = _positive(_inches(res), "res")
    radius = profile[-1, 0]
    bounds = (
        center[0] - radius,
        center[1] - radius,
        center[0] + radius,
        center[1] + radius,
    )
    x, y, origin = _grid(bounds, res, pad=2 * res)
    distance = np.hypot(x - center[0], y - center[1])
    return _result(_evaluate(profile, distance), res, origin)


def extrude(rail, profile, res=0.01, closed=None):
    """Sweep a centered profile across a rail; left of travel is positive.

    closed=True adds a closing segment if needed. None recognizes a repeated
    endpoint. False leaves the supplied sequence unchanged, including any
    explicitly supplied closing segment.
    """
    line = _rail(rail, closed)
    profile = _profile(profile)
    res = _positive(_inches(res), "res")
    width = profile[-1, 0]
    x, y, origin = _grid(line.bounds, res, pad=width / 2 + 2 * res)
    distance = _signed_distances(line, x, y)
    return _result(_evaluate(profile, distance + width / 2), res, origin)


def sweep2(rail_a, rail_b, profile, res=0.01, samples=200):
    """Stretch a profile between rails whose corresponding ends align.

    The boundary includes both rails and straight end connectors. Invalid
    or self-intersecting strip polygons are rejected. Original rail corners
    are retained when adding the requested arc-length samples.
    """
    res = _positive(_inches(res), "res")
    profile = _profile(profile)
    sample_count = _number(samples, "samples")
    if sample_count < 2 or not sample_count.is_integer():
        raise ValueError("samples must be an integer of at least two")
    samples = int(sample_count)

    a = _sample_rail(_rail(rail_a), samples)
    b = _sample_rail(_rail(rail_b), samples)
    polygon = Polygon(list(a.coords) + list(b.coords)[::-1])
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise ValueError("rails must bound a valid strip with positive area")

    x, y, origin = _grid(polygon.bounds, res, pad=2 * res)
    inside = _covered(polygon, x, y)
    da = _distances(a, x, y)
    db = _distances(b, x, y)
    total = da + db
    # A shared endpoint has no unique transverse coordinate; use t=0.
    t = np.divide(da, total, out=np.zeros_like(da), where=total > 0)
    z = np.where(inside, _evaluate(profile, t * profile[-1, 0]), 0.0)
    return _result(z, res, origin)


def weave(width, height, strand=0.5, gap=0.125, depth=0.1, res=0.01, angle=0.0):
    """Create an alternating weave in a rectangle starting at world (0, 0).

    Strand centerlines are multiples of strand + gap. At the origin the
    X-directed strand is on top. Rotation is about the origin.
    """
    width = _positive(_inches(width), "width")
    height = _positive(_inches(height), "height")
    strand = _positive(_inches(strand), "strand")
    gap = _number(_inches(gap), "gap")
    depth = _number(_inches(depth), "depth")
    res = _positive(_inches(res), "res")
    angle = math.radians(_number(angle, "angle"))
    if gap < 0 or depth < 0:
        raise ValueError("gap and depth must be nonnegative")

    x, y, origin = _grid((0.0, 0.0, width, height), res)
    c, s = math.cos(angle), math.sin(angle)
    u, v = c * x + s * y, -s * x + c * y
    pitch = strand + gap
    column = np.floor(u / pitch + 0.5)
    row = np.floor(v / pitch + 0.5)

    def rounded(distance):
        return np.where(
            np.abs(distance) <= strand / 2,
            np.maximum(0.0, np.cos(np.pi * distance / strand)),
            0.0,
        )

    x_height = depth * (2.0 / 3.0 + np.cos(np.pi * (u / pitch + row)) / 3.0)
    y_height = depth * (2.0 / 3.0 - np.cos(np.pi * (v / pitch + column)) / 3.0)
    x_family = x_height * rounded(v - row * pitch)
    y_family = y_height * rounded(u - column * pitch)
    z = np.clip(np.maximum(x_family, y_family), 0.0, depth)
    # A nonintegral dimension can require one extra grid sample.
    z[(x > width) | (y > height)] = 0.0
    return _result(z, res, origin)


def smooth(r, radius):
    """Gaussian smoothing with sigma=radius/res and reflecting boundaries."""
    z, res, origin = _relief(r)
    radius = _number(_inches(radius), "radius")
    if radius < 0:
        raise ValueError("radius must be nonnegative")
    result = z if radius == 0 else ndimage.gaussian_filter(
        z, sigma=radius / res, mode="reflect"
    )
    return _result(result, res, origin)


def fade(r, direction_deg, start, end):
    """Apply a descending ramp using distance projected from r's origin."""
    z, res, origin = _relief(r)
    angle = math.radians(_number(direction_deg, "direction_deg"))
    start = _number(_inches(start), "start")
    end = _number(_inches(end), "end")
    if end <= start:
        raise ValueError("end must exceed start")
    x = np.arange(z.shape[1], dtype=float)[None, :] * res
    y = np.arange(z.shape[0], dtype=float)[:, None] * res
    distance = math.cos(angle) * x + math.sin(angle) * y
    ramp = np.clip((end - distance) / (end - start), 0.0, 1.0)
    return _result(z * ramp, res, origin)


def tilt(r, angle_x_deg, angle_y_deg):
    """Add X/Y slopes and translate the resulting minimum to zero."""
    z, res, origin = _relief(r)
    ax = math.radians(_number(angle_x_deg, "angle_x_deg"))
    ay = math.radians(_number(angle_y_deg, "angle_y_deg"))
    x = np.arange(z.shape[1], dtype=float)[None, :] * res
    y = np.arange(z.shape[0], dtype=float)[:, None] * res
    result = z + math.tan(ax) * x + math.tan(ay) * y
    return _result(result - result.min(), res, origin)


def offset(r, amount):
    """Dilate or erode with a sampled hemisphere of radius abs(amount).

    The hemisphere is sqrt(radius**2 - distance**2) - radius. Its apex is
    zero, preserving flat heights. Nearest-value extension is used at grid
    edges, and the output retains the input grid.
    """
    z, res, origin = _relief(r)
    amount = _number(_inches(amount), "amount")
    if amount == 0:
        return _result(z, res, origin)

    radius = abs(amount)
    cells = int(math.ceil(radius / res))
    coordinates = np.arange(-cells, cells + 1, dtype=float) * res
    x, y = np.meshgrid(coordinates, coordinates)
    distance = np.hypot(x, y)
    tolerance = 32 * np.finfo(float).eps * max(radius, res)
    footprint = distance <= radius + tolerance
    structure = np.sqrt(np.maximum(radius * radius - distance * distance, 0.0))
    structure -= radius

    operation = ndimage.grey_dilation if amount > 0 else ndimage.grey_erosion
    result = operation(
        z, footprint=footprint, structure=structure, mode="nearest"
    )
    return _result(result, res, origin)


def scale_height(r, factor):
    z, res, origin = _relief(r)
    factor = _number(factor, "factor")
    return _result(z * factor, res, origin)


def zero_below(r, h):
    z, res, origin = _relief(r)
    h = _number(_inches(h), "h")
    return _result(np.where(z < h, 0.0, z), res, origin)


def multiply(r, other):
    """Multiply by another same-shaped relief or array normalized by its max.

    Negative mask values are clipped to zero. A mask with no positive
    values produces zero. Alignment is by array index.
    """
    z, res, origin = _relief(r)
    mask = _heightmap(other["z"] if isinstance(other, Mapping) else other)
    if mask.shape != z.shape:
        raise ValueError("other must have the same shape")
    maximum = float(mask.max())
    normalized = np.maximum(mask, 0.0) / maximum if maximum > 0 else np.zeros_like(mask)
    return _result(z * normalized, res, origin)


def _resample(z, source_res, source_origin, x, y):
    rows = (y - source_origin[1]) / source_res
    columns = (x - source_origin[0]) / source_res

    # Exact boundary samples can acquire tiny negative coordinates through
    # subtraction/division. Snap only roundoff-sized errors.
    for coordinates, size in ((rows, z.shape[0]), (columns, z.shape[1])):
        tolerance = 32 * np.finfo(float).eps * max(1, size)
        coordinates[np.abs(coordinates) <= tolerance] = 0.0
        coordinates[np.abs(coordinates - (size - 1)) <= tolerance] = size - 1

    return ndimage.map_coordinates(
        z,
        np.stack((rows, columns)),
        order=1,
        mode="constant",
        cval=0.0,
        prefilter=False,
    )


def combine_layers(layers):
    """Apply weighted layers in order on the union grid at the finest res.

    The grid starts at the union's minimum X/Y sample coordinates and
    extends far enough to include all maximum sample coordinates.
    Each layer is zero outside its sample rectangle. All modes, including
    the first layer's mode, operate on an initially zero accumulator.
    """
    parsed = []
    modes = {"add", "merge_high", "merge_low", "subtract"}
    for relief, mode, weight in layers:
        if mode not in modes:
            raise ValueError(f"unknown layer mode: {mode!r}")
        z, res, origin = _relief(relief)
        parsed.append((z, res, origin, mode, _number(weight, "weight")))
    if not parsed:
        raise ValueError("layers must not be empty")

    finest = min(item[1] for item in parsed)
    xmin = min(item[2][0] for item in parsed)
    ymin = min(item[2][1] for item in parsed)
    xmax = max(origin[0] + (z.shape[1] - 1) * res for z, res, origin, _, _ in parsed)
    ymax = max(origin[1] + (z.shape[0] - 1) * res for z, res, origin, _, _ in parsed)
    x, y, origin = _grid((xmin, ymin, xmax, ymax), finest)
    result = np.zeros(x.shape, dtype=float)

    for z, res, source_origin, mode, weight in parsed:
        layer = _resample(z, res, source_origin, x, y) * weight
        if mode == "add":
            result += layer
        elif mode == "subtract":
            result -= layer
        elif mode == "merge_high":
            result = np.maximum(result, layer)
        else:
            result = np.minimum(result, layer)

    return _result(result, finest, origin)
