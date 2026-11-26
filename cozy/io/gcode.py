"""A small modal G-code reader, not a controller or toolpath simulator."""

import math
from pathlib import Path
import re


WORD = re.compile(r"([A-Za-z])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))")
COMMENT = re.compile(r"\(([^)]*)\)|;([^\r\n]*)")


def read_gcode(path):
    """Summarize motion endpoints commanded while G90 is active.

    Relative moves update the tracked position but do not enter the bbox.
    Arc extrema, offsets, canned cycles and controller-specific behavior
    are not simulated. Mixed G20/G21 coordinates and feeds are reported
    in the final selected unit. With no unit declaration, numbers are raw.
    """
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    comments = []
    tools = []
    pending_tool = None
    units = None
    scale = 1.0
    absolute = True
    motion = None
    position = [0.0, 0.0, 0.0]
    endpoints = []
    feeds = []
    has_arcs = False

    def remove_comment(match):
        comment = match.group(1) if match.group(1) is not None else match.group(2)
        comment = comment.strip()
        if comment and len(comments) < 12:
            comments.append(comment)
        return " "

    for line in lines:
        code = COMMENT.sub(remove_comment, line)
        words = [(letter.upper(), float(value)) for letter, value in WORD.findall(code)]
        if any(not math.isfinite(value) for _, value in words):
            raise ValueError("G-code contains a non-finite numeric word")

        g_codes = [value for letter, value in words if letter == "G"]
        m_codes = [value for letter, value in words if letter == "M"]
        values = {letter: value for letter, value in words}

        for g in g_codes:
            if g == 20:
                units, scale = "in", 1.0
            elif g == 21:
                units, scale = "mm", 1.0 / 25.4
            elif g == 90:
                absolute = True
            elif g == 91:
                absolute = False
            elif g in (0, 1, 2, 3):
                motion = int(g)
                if motion in (2, 3):
                    has_arcs = True

        if "T" in values and values["T"] >= 0 and values["T"].is_integer():
            pending_tool = int(values["T"])
        if 6 in m_codes and pending_tool is not None and pending_tool not in tools:
            tools.append(pending_tool)
        if "F" in values:
            feeds.append(values["F"] * scale)

        axes = {axis: values[axis] for axis in "XYZ" if axis in values}
        if not axes:
            continue

        if 92 in g_codes:
            # Coordinate reset only; it is not a move.
            for index, axis in enumerate("XYZ"):
                if axis in axes:
                    position[index] = axes[axis] * scale
            continue

        explicit_motion = any(g in (0, 1, 2, 3) for g in g_codes)
        understood_modal = {0, 1, 2, 3, 17, 18, 19, 20, 21, 90, 91, 94}
        if not explicit_motion and any(g not in understood_modal for g in g_codes):
            continue
        if motion is None:
            continue

        for index, axis in enumerate("XYZ"):
            if axis in axes:
                coordinate = axes[axis] * scale
                position[index] = coordinate if absolute else position[index] + coordinate

        if motion in (2, 3):
            has_arcs = True
        if absolute:
            endpoints.append(position.copy())

    output_scale = 25.4 if units == "mm" else 1.0
    if endpoints:
        bbox = [
            min(point[axis] for point in endpoints) * output_scale
            for axis in range(3)
        ] + [
            max(point[axis] for point in endpoints) * output_scale
            for axis in range(3)
        ]
    else:
        bbox = None

    feed_range = (
        [min(feeds) * output_scale, max(feeds) * output_scale]
        if feeds else None
    )
    return {
        "lines": len(lines),
        "tools": tools,
        "units": units,
        "bbox": bbox,
        "feed_range": feed_range,
        "has_arcs": has_arcs,
        "comments": comments,
    }
