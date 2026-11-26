"""Import PDF vector drawings, including PDF-compatible Illustrator files."""

from __future__ import annotations

from collections import Counter
import importlib
import math


def optional_pymupdf(feature="PDF vector/plan support"):
    """Load the optional pymupdf backend (AGPL-3.0, never a mandatory core dependency).
    Raises ImportError with an explicit optional-license notice when not installed."""
    try:
        return importlib.import_module("pymupdf")
    except ImportError:
        raise ImportError(
            f"{feature} requires the optional 'pymupdf' package (AGPL-3.0, not bundled). "
            "Install it separately only if your license allows AGPL-3.0."
        ) from None


def _try_pymupdf():
    try:
        return optional_pymupdf()
    except ImportError:
        return None


pymupdf = _try_pymupdf()

from ._vec import (
    _distance,
    _tolerances,
    finish,
    flatten_cubic,
    join_chains,
)


def _point(value):
    if hasattr(value, "x"):
        result = [float(value.x), float(value.y)]
    else:
        result = [float(value[0]), float(value[1])]
    if not all(math.isfinite(number) for number in result):
        raise ValueError("non-finite PDF coordinate")
    return result


def read_pdf(path, page=0, tol=0.002, join_tol=0.001):
    pdf_mod = pymupdf or _try_pymupdf()
    if pdf_mod is None:
        raise ValueError(
            "PDF import requires the optional 'pymupdf' package (AGPL-3.0, not bundled). "
            "Install it separately only if your license allows AGPL-3.0."
        )
    warnings = []
    tol, join_tol = _tolerances(tol, join_tol, warnings)

    try:
        with pdf_mod.open(path) as document:
            selected = document[page]
            height = float(selected.rect.height)
            drawings = selected.get_drawings()
    except Exception as exc:
        raise ValueError(f"unreadable PDF or page {page}: {exc}") from exc

    paths = []
    skipped = Counter()

    def inches(point):
        return [point[0] / 72.0, (height - point[1]) / 72.0]

    for drawing in drawings:
        layer = drawing.get("layer") or "pdf"            # pymupdf gives "" for drawings outside an optional-content layer
        layer = "pdf" if layer is None else str(layer)
        close_path = bool(drawing.get("closePath", False))
        current = []

        def flush(closed=None):
            nonlocal current
            if current:
                paths.append({
                    "layer": layer,
                    "closed": close_path if closed is None else closed,
                    "pts": [inches(point) for point in current],
                })
            current = []

        def append_piece(piece):
            nonlocal current
            if current and _distance(current[-1], piece[0]) > 1e-9:
                flush()
            if current:
                current.extend(piece[1:])
            else:
                current = list(piece)

        for item in drawing.get("items", []):
            kind = item[0] if item else "empty item"
            try:
                if kind == "l":
                    append_piece([_point(item[1]), _point(item[2])])
                elif kind == "c":
                    controls = [_point(value) for value in item[1:5]]
                    if len(controls) != 4:
                        raise ValueError("cubic requires four points")
                    append_piece(flatten_cubic(*controls, tol * 72.0))
                elif kind == "re":
                    flush()
                    rect = item[1]
                    current = [
                        [float(rect.x0), float(rect.y0)],
                        [float(rect.x1), float(rect.y0)],
                        [float(rect.x1), float(rect.y1)],
                        [float(rect.x0), float(rect.y1)],
                    ]
                    if len(item) > 2 and item[2] == -1:
                        current.reverse()
                    flush(True)
                elif kind == "qu":
                    flush()
                    quad = item[1]
                    current = [
                        _point(quad.ul), _point(quad.ur),
                        _point(quad.lr), _point(quad.ll),
                    ]
                    flush(True)
                else:
                    # An unsupported item may interrupt a subpath.
                    flush()
                    skipped[str(kind)] += 1
            except (ValueError, TypeError, IndexError, AttributeError, OverflowError) as exc:
                flush(False)
                warnings.append(f"skipped malformed PDF {kind}: {exc}")
        flush()

    warnings.extend(
        f"skipped {count} PDF {kind}" for kind, count in sorted(skipped.items())
    )
    return finish(
        join_chains(paths, join_tol), path, "pdf", warnings, "pt"
    )
