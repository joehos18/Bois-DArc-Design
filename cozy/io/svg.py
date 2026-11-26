"""SVG vector importer with affine transforms and adaptive curve flattening."""

from __future__ import annotations

from collections import Counter
import math
import re
import xml.etree.ElementTree as ET

from ._vec import (
    IDENTITY,
    _apply,
    _local_tol,
    _mul,
    _tolerances,
    finish,
    flatten_cubic,
    flatten_ellipse,
    flatten_quad,
    join_chains,
)


INKSCAPE = "http://www.inkscape.org/namespaces/inkscape"
XLINK = "http://www.w3.org/1999/xlink"
NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
LENGTH = re.compile(
    r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)"
    r"\s*([a-zA-Z%]*)\s*$"
)
TRANSFORM = re.compile(r"([A-Za-z]+)\s*\(([^)]*)\)")
PX_PER_UNIT = {
    "": 1.0, "px": 1.0, "in": 96.0, "mm": 96.0 / 25.4,
    "cm": 96.0 / 2.54, "pt": 96.0 / 72.0, "pc": 16.0,
}


class _Scanner:
    def __init__(self, text):
        self.text = text
        self.index = 0

    def peek(self):
        while (
            self.index < len(self.text)
            and self.text[self.index] in " \t\r\n,"
        ):
            self.index += 1
        return self.text[self.index:self.index + 1]

    def number(self):
        self.peek()
        match = NUMBER.match(self.text, self.index)
        if match is None:
            raise ValueError("expected a number")
        self.index = match.end()
        value = float(match.group())
        if not math.isfinite(value):
            raise ValueError("non-finite number")
        return value

    def flag(self):
        # SVG arc flags can be adjacent, for example "... 0 0110 20".
        character = self.peek()
        if character not in ("0", "1"):
            raise ValueError("arc flag must be 0 or 1")
        self.index += 1
        return int(character)


def _numbers(text):
    scanner = _Scanner(text)
    result = []
    while scanner.peek():
        result.append(scanner.number())
    return result


def _length(text, reference=None):
    match = LENGTH.fullmatch(str(text))
    if match is None:
        raise ValueError(f"invalid SVG length {text!r}")
    number, unit = float(match[1]), match[2].lower()
    if not math.isfinite(number):
        raise ValueError("non-finite SVG length")
    if unit == "%":
        if reference is None:
            raise ValueError("percentage has no containing viewport")
        return number * reference / 100.0
    if unit not in PX_PER_UNIT:
        raise ValueError(f"unsupported SVG unit {unit!r}")
    return number * PX_PER_UNIT[unit]


def _transform(text):
    result = IDENTITY
    end = 0
    for match in TRANSFORM.finditer(text or ""):
        if (text[end:match.start()]).strip(" \t\r\n,"):
            raise ValueError("invalid transform syntax")
        name, arguments = match[1], _numbers(match[2])
        end = match.end()

        if name == "matrix" and len(arguments) == 6:
            operation = tuple(arguments)
        elif name == "translate" and len(arguments) in (1, 2):
            operation = (
                1, 0, 0, 1, arguments[0],
                arguments[1] if len(arguments) == 2 else 0,
            )
        elif name == "scale" and len(arguments) in (1, 2):
            operation = (
                arguments[0], 0, 0,
                arguments[1] if len(arguments) == 2 else arguments[0],
                0, 0,
            )
        elif name == "rotate" and len(arguments) in (1, 3):
            angle = math.radians(arguments[0])
            cosine, sine = math.cos(angle), math.sin(angle)
            operation = (cosine, sine, -sine, cosine, 0, 0)
            if len(arguments) == 3:
                cx, cy = arguments[1:]
                operation = _mul(
                    (1, 0, 0, 1, cx, cy),
                    _mul(operation, (1, 0, 0, 1, -cx, -cy)),
                )
        elif name in ("skewX", "skewY") and len(arguments) == 1:
            tangent = math.tan(math.radians(arguments[0]))
            operation = (
                (1, 0, tangent, 1, 0, 0)
                if name == "skewX"
                else (1, tangent, 0, 1, 0, 0)
            )
        else:
            raise ValueError(f"invalid transform {name!r}")

        result = _mul(result, operation)

    if (text or "")[end:].strip(" \t\r\n,"):
        raise ValueError("invalid transform syntax")
    return result


def _svg_arc(start, end, rx, ry, rotation, large, sweep, tol):
    if start == end:
        return [list(start)]
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [list(start), list(end)]

    angle = math.radians(rotation % 360.0)
    cosine, sine = math.cos(angle), math.sin(angle)
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    xp, yp = cosine * dx + sine * dy, -sine * dx + cosine * dy

    enlargement = (xp / rx) ** 2 + (yp / ry) ** 2
    if enlargement > 1:
        factor = math.sqrt(enlargement)
        rx *= factor
        ry *= factor

    denominator = (rx * yp) ** 2 + (ry * xp) ** 2
    numerator = (rx * ry) ** 2 - denominator
    coefficient = math.sqrt(max(0.0, numerator / denominator))
    if bool(large) == bool(sweep):
        coefficient = -coefficient

    cxp = coefficient * rx * yp / ry
    cyp = -coefficient * ry * xp / rx
    cx = cosine * cxp - sine * cyp + (start[0] + end[0]) / 2
    cy = sine * cxp + cosine * cyp + (start[1] + end[1]) / 2

    ux, uy = (xp - cxp) / rx, (yp - cyp) / ry
    vx, vy = (-xp - cxp) / rx, (-yp - cyp) / ry
    first = math.atan2(uy, ux)
    delta = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    if sweep and delta < 0:
        delta += math.tau
    elif not sweep and delta > 0:
        delta -= math.tau

    result = flatten_ellipse(
        cx, cy, rx, ry, first, first + delta, tol, angle
    )
    result[0], result[-1] = list(start), list(end)
    return result


def _path_data(text, tol):
    scanner = _Scanner(text)
    output = []
    points = []
    current = (0.0, 0.0)
    start = None
    command = None
    previous = None
    cubic_control = None
    quadratic_control = None

    def read_point(relative):
        x, y = scanner.number(), scanner.number()
        if relative:
            x += current[0]
            y += current[1]
        return x, y

    def flush(closed=False):
        nonlocal points
        if points:
            output.append((points, closed))
        points = []

    while scanner.peek():
        character = scanner.peek()
        if character.isalpha():
            command = character
            scanner.index += 1
        elif command is None:
            raise ValueError("path data has no command")

        code = command.upper()
        relative = command.islower()
        if code not in "MLHVCSQTAZ":
            raise ValueError(f"unsupported path command {command!r}")

        if code == "Z":
            if start is None:
                raise ValueError("Z without a subpath")
            flush(True)
            current = start
            previous = "Z"
            cubic_control = quadratic_control = None
            command = None
            continue

        if code == "M":
            endpoint = read_point(relative)
            flush()
            current = start = endpoint
            points = [list(endpoint)]
            command = "l" if relative else "L"
            previous = "M"
            cubic_control = quadratic_control = None
            continue

        if start is None:
            raise ValueError("path must begin with M")
        if not points:
            points = [list(current)]
            start = current

        next_cubic = None
        next_quadratic = None
        if code == "L":
            endpoint = read_point(relative)
            piece = [current, endpoint]
        elif code == "H":
            x = scanner.number()
            endpoint = (x + current[0] if relative else x, current[1])
            piece = [current, endpoint]
        elif code == "V":
            y = scanner.number()
            endpoint = (current[0], y + current[1] if relative else y)
            piece = [current, endpoint]
        elif code in ("C", "S"):
            if code == "C":
                control1 = read_point(relative)
            elif previous in ("C", "S"):
                control1 = (
                    2 * current[0] - cubic_control[0],
                    2 * current[1] - cubic_control[1],
                )
            else:
                control1 = current
            control2 = read_point(relative)
            endpoint = read_point(relative)
            piece = flatten_cubic(current, control1, control2, endpoint, tol)
            next_cubic = control2
        elif code in ("Q", "T"):
            if code == "Q":
                control = read_point(relative)
            elif previous in ("Q", "T"):
                control = (
                    2 * current[0] - quadratic_control[0],
                    2 * current[1] - quadratic_control[1],
                )
            else:
                control = current
            endpoint = read_point(relative)
            piece = flatten_quad(current, control, endpoint, tol)
            next_quadratic = control
        else:
            rx, ry = scanner.number(), scanner.number()
            rotation = scanner.number()
            large, sweep = scanner.flag(), scanner.flag()
            endpoint = read_point(relative)
            piece = _svg_arc(
                current, endpoint, rx, ry, rotation, large, sweep, tol
            )

        points.extend([list(point) for point in piece[1:]])
        current = endpoint
        previous = code
        cubic_control = next_cubic
        quadratic_control = next_quadratic

    flush()
    return output


def _viewbox(element):
    text = element.get("viewBox")
    if text is None:
        return None
    values = _numbers(text)
    if len(values) != 4 or values[2] <= 0 or values[3] <= 0:
        raise ValueError("invalid viewBox")
    return values


def _root_space(root, warnings):
    dimensions = []
    source_units = "px"
    for name in ("width", "height"):
        value = root.get(name)
        if value is None:
            dimensions.append(None)
            continue
        try:
            length = _length(value) / 96.0
            if length <= 0:
                raise ValueError("non-positive dimension")
            dimensions.append(length)
            if name == "width" or root.get("width") is None:
                source_units = LENGTH.fullmatch(value)[2].lower() or "px"
        except ValueError as exc:
            warnings.append(f"ignored root {name}: {exc}")
            dimensions.append(None)

    width, height = dimensions
    try:
        box = _viewbox(root)
    except ValueError as exc:
        warnings.append(f"ignored root viewBox: {exc}")
        box = None

    if width is None and height is None:
        warnings.append("no width/height - assumed 96 user units per inch")

    if box is not None:
        x, y, vw, vh = box
        if width is not None:
            scale = width / vw
        elif height is not None:
            scale = height / vh
        else:
            scale = 1.0 / 96.0
    else:
        x = y = 0.0
        vw = width * 96.0 if width is not None else 300.0
        vh = height * 96.0 if height is not None else 150.0
        scale = 1.0 / 96.0
        if height is None:
            warnings.append("no SVG height or viewBox - assumed 150 px height")

    matrix = (scale, 0, 0, -scale, -x * scale, (y + vh) * scale)
    return matrix, (vw, vh), source_units


def _nested_space(element, viewport, override=None):
    parent_width, parent_height = viewport
    x = _length(element.get("x", "0"), parent_width)
    y = _length(element.get("y", "0"), parent_height)
    width = _length(element.get("width", "100%"), parent_width)
    height = _length(element.get("height", "100%"), parent_height)
    if override is not None:
        if override[0] is not None:
            width = override[0]
        if override[1] is not None:
            height = override[1]
    if width <= 0 or height <= 0:
        raise ValueError("non-positive nested viewport")

    box = _viewbox(element)
    if box is None:
        return (1, 0, 0, 1, x, y), (width, height)

    bx, by, bw, bh = box
    sx, sy = width / bw, height / bh
    aspect = element.get("preserveAspectRatio", "xMidYMid meet").split()
    if aspect and aspect[0] == "defer":
        aspect.pop(0)
    alignment = aspect[0] if aspect else "xMidYMid"

    if alignment == "none":
        return (sx, 0, 0, sy, x - bx * sx, y - by * sy), (bw, bh)

    scale = max(sx, sy) if "slice" in aspect else min(sx, sy)
    horizontal = 0 if "xMin" in alignment else 1 if "xMax" in alignment else 0.5
    vertical = 0 if "YMin" in alignment else 1 if "YMax" in alignment else 0.5
    dx = x + horizontal * (width - bw * scale) - bx * scale
    dy = y + vertical * (height - bh * scale) - by * scale
    return (scale, 0, 0, scale, dx, dy), (bw, bh)


def _shape(element, tag, viewport, tol):
    width, height = viewport

    def value(name, default="0", reference=None):
        return _length(element.get(name, default), reference)

    if tag == "path":
        return _path_data(element.get("d", ""), tol)
    if tag == "line":
        return [([
            [value("x1", reference=width), value("y1", reference=height)],
            [value("x2", reference=width), value("y2", reference=height)],
        ], False)]
    if tag in ("polyline", "polygon"):
        numbers = _numbers(element.get("points", ""))
        if len(numbers) % 2:
            raise ValueError("odd number of polygon coordinates")
        return [(
            [numbers[index:index + 2] for index in range(0, len(numbers), 2)],
            tag == "polygon",
        )]
    if tag in ("circle", "ellipse"):
        cx, cy = value("cx", reference=width), value("cy", reference=height)
        if tag == "circle":
            rx = ry = value("r", reference=math.hypot(width, height) / math.sqrt(2))
        else:
            rx, ry = value("rx", reference=width), value("ry", reference=height)
        if rx < 0 or ry < 0:
            raise ValueError("negative radius")
        if rx == 0 or ry == 0:
            return []
        return [(flatten_ellipse(cx, cy, rx, ry, 0, math.tau, tol), True)]

    x, y = value("x", reference=width), value("y", reference=height)
    w, h = value("width", reference=width), value("height", reference=height)
    if w < 0 or h < 0:
        raise ValueError("negative rectangle dimension")
    if w == 0 or h == 0:
        return []

    raw_rx, raw_ry = element.get("rx"), element.get("ry")
    rx = _length(raw_rx, width) if raw_rx is not None else None
    ry = _length(raw_ry, height) if raw_ry is not None else None
    if rx is None:
        rx = ry if ry is not None else 0.0
    if ry is None:
        ry = rx
    if rx < 0 or ry < 0:
        raise ValueError("negative corner radius")
    rx, ry = min(rx, w / 2), min(ry, h / 2)
    if rx == 0 or ry == 0:
        return [([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], True)]

    points = [[x + rx, y], [x + w - rx, y]]
    corners = [
        (x + w - rx, y + ry, -math.pi / 2, 0),
        (x + w - rx, y + h - ry, 0, math.pi / 2),
        (x + rx, y + h - ry, math.pi / 2, math.pi),
        (x + rx, y + ry, math.pi, 3 * math.pi / 2),
    ]
    for cx, cy, first, last in corners:
        # Including the next arc's first point adds the straight side.
        points.extend(flatten_ellipse(cx, cy, rx, ry, first, last, tol))
    return [(points, True)]


def _hidden(element):
    if element.get("display", "").strip().lower() == "none":
        return True
    for declaration in element.get("style", "").split(";"):
        name, separator, value = declaration.partition(":")
        if (
            separator and name.strip().lower() == "display"
            and value.replace("!important", "").strip().lower() == "none"
        ):
            return True
    return False


def read_svg(path, tol=0.002, join_tol=0.001):
    warnings = []
    tol, join_tol = _tolerances(tol, join_tol, warnings)
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError, ValueError) as exc:
        raise ValueError(f"unreadable SVG: {exc}") from exc
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("unreadable SVG: root element is not svg")

    root_matrix, root_viewport, source_units = _root_space(root, warnings)
    ids = {
        element.get("id"): element
        for element in root.iter()
        if element.get("id")
    }
    paths = []
    skipped = Counter()
    shapes = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}

    def visit(element, parent_matrix, layer, viewport,
              active=(), referenced=False, is_root=False, override=None):
        if _hidden(element):
            return
        tag = element.tag.rsplit("}", 1)[-1]
        if tag in ("defs", "symbol") and not referenced:
            return
        if tag == "text":
            warnings.append("text not imported - convert to paths")
            return
        if tag == "image":
            skipped["image"] += 1
            return
        if tag in ("title", "desc", "metadata"):
            return

        try:
            matrix = _mul(parent_matrix, _transform(element.get("transform", "")))
            if tag in ("svg", "symbol") and not is_root:
                placement, viewport = _nested_space(element, viewport, override)
                matrix = _mul(matrix, placement)

            if tag == "g":
                layer = (
                    element.get(f"{{{INKSCAPE}}}label")
                    or element.get("id")
                    or layer
                )

            if tag == "use":
                href = element.get("href") or element.get(f"{{{XLINK}}}href", "")
                if not href.startswith("#") or href[1:] not in ids:
                    warnings.append(f"skipped use: unresolved reference {href!r}")
                    return
                identifier = href[1:]
                if identifier in active or len(active) >= 64:
                    warnings.append(f"skipped recursive use #{identifier}")
                    return
                x = _length(element.get("x", "0"), viewport[0])
                y = _length(element.get("y", "0"), viewport[1])
                placement = _mul(matrix, (1, 0, 0, 1, x, y))
                dimensions = tuple(
                    _length(element.get(name), reference)
                    if element.get(name) is not None else None
                    for name, reference in zip(("width", "height"), viewport)
                )
                visit(
                    ids[identifier], placement, layer, viewport,
                    active + (identifier,), referenced=True, override=dimensions,
                )
                return

            if tag in shapes:
                for points, closed in _shape(
                    element, tag, viewport, _local_tol(tol, matrix)
                ):
                    paths.append({
                        "layer": layer,
                        "closed": closed,
                        "pts": [_apply(matrix, point) for point in points],
                    })
                return

            if tag not in ("svg", "g", "defs", "symbol", "a", "switch"):
                skipped[tag] += 1
            for child in element:
                visit(child, matrix, layer, viewport, active)

        except (ValueError, TypeError, IndexError, ZeroDivisionError, OverflowError) as exc:
            warnings.append(f"skipped malformed {tag}: {exc}")

    visit(root, root_matrix, "0", root_viewport, is_root=True)
    warnings.extend(
        f"skipped {count} {tag}" for tag, count in sorted(skipped.items())
    )
    return finish(
        join_chains(paths, join_tol), path, "svg", warnings, source_units
    )
