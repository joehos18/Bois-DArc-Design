"""Mesh import/export and heightmap solids. Coordinates are in inches."""

import math
import os
from pathlib import Path
import re
import struct
import zipfile
from xml.etree import ElementTree as ET

import numpy as np
import trimesh


CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"


def _mesh_arrays(vertices, faces):
    vertices = np.asarray(vertices, dtype=np.float64)
    raw_faces = np.asarray(faces)

    if vertices.ndim != 2 or vertices.shape[1] != 3 or not len(vertices):
        raise ValueError("vertices must be a nonempty (N, 3) array")
    if not np.isfinite(vertices).all():
        raise ValueError("vertices must be finite")
    if raw_faces.ndim != 2 or raw_faces.shape[1] != 3 or not len(raw_faces):
        raise ValueError("faces must be a nonempty (M, 3) array")

    try:
        numeric_faces = raw_faces.astype(np.float64)
    except (ValueError, TypeError) as exc:
        raise ValueError("face indices must be integers") from exc

    if (
        not np.isfinite(numeric_faces).all()
        or not np.equal(numeric_faces, np.floor(numeric_faces)).all()
        or numeric_faces.min() < 0
        or numeric_faces.max() >= len(vertices)
    ):
        raise ValueError("face indices must be integers within the vertex array")

    return vertices, numeric_faces.astype(np.int64)


def _bbox(vertices):
    return np.concatenate((vertices.min(axis=0), vertices.max(axis=0))).tolist()


def _result(path, vertices, faces):
    return {
        "path": os.fspath(path),
        "triangles": len(faces),
        "bytes": Path(path).stat().st_size,
        "bbox": _bbox(vertices),
    }


def _normals(vertices, faces):
    triangles = vertices[faces]
    normals = np.cross(
        triangles[:, 1] - triangles[:, 0],
        triangles[:, 2] - triangles[:, 0],
    )
    lengths = np.linalg.norm(normals, axis=1)
    nonzero = lengths > 0
    normals[nonzero] /= lengths[nonzero, None]
    return normals


def write_stl(path, vertices, faces, binary=True, name="cozy"):
    """Write STL; degenerate triangles receive a zero normal."""
    vertices, faces = _mesh_arrays(vertices, faces)
    normals = _normals(vertices, faces)
    safe_name = " ".join(str(name).split())

    if binary:
        if len(faces) > 0xFFFFFFFF:
            raise ValueError("binary STL supports at most 2**32 - 1 triangles")
        if np.abs(vertices).max() > np.finfo(np.float32).max:
            raise ValueError("vertices exceed binary STL float32 range")

        header = ("Bois D'Arc Design: " + safe_name).encode("ascii", "replace")[:80]
        record = struct.Struct("<12fH")
        with open(path, "wb") as stream:
            stream.write(header.ljust(80, b"\0"))
            stream.write(struct.pack("<I", len(faces)))
            for normal, face in zip(normals, faces):
                values = np.concatenate((normal, vertices[face].ravel()))
                stream.write(record.pack(*values, 0))
    else:
        with open(path, "w", encoding="ascii", errors="replace", newline="\n") as stream:
            stream.write(f"solid {safe_name}\n")
            for normal, face in zip(normals, faces):
                stream.write(
                    "  facet normal " + " ".join(f"{v:.17g}" for v in normal) + "\n"
                )
                stream.write("    outer loop\n")
                for vertex in vertices[face]:
                    stream.write(
                        "      vertex "
                        + " ".join(f"{v:.17g}" for v in vertex)
                        + "\n"
                    )
                stream.write("    endloop\n  endfacet\n")
            stream.write(f"endsolid {safe_name}\n")

    return _result(path, vertices, faces)


def _decimal(value):
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _xml(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_3mf(path, vertices, faces, unit="inch", name="cozy", color=None):
    """Write a standalone 3MF OPC package using the standard library."""
    vertices, faces = _mesh_arrays(vertices, faces)
    valid_units = {
        "micron", "millimeter", "centimeter", "inch", "foot", "meter"
    }
    if unit not in valid_units:
        raise ValueError(f"unsupported 3MF unit: {unit!r}")
    if color is not None and (
        not isinstance(color, str)
        or re.fullmatch(r"#[0-9a-fA-F]{6}", color) is None
    ):
        raise ValueError("color must be '#RRGGBB' or None")

    model = ET.Element("model", {"xmlns": CORE_NS, "unit": unit})
    resources = ET.SubElement(model, "resources")

    if color is not None:
        materials = ET.SubElement(resources, "basematerials", {"id": "2"})
        ET.SubElement(
            materials,
            "base",
            {"name": str(name), "displaycolor": color.upper() + "FF"},
        )

    attributes = {"id": "1", "type": "model", "name": str(name)}
    if color is not None:
        attributes.update(pid="2", pindex="0")
    obj = ET.SubElement(resources, "object", attributes)
    mesh = ET.SubElement(obj, "mesh")
    vertex_elements = ET.SubElement(mesh, "vertices")
    for x, y, z in vertices:
        ET.SubElement(
            vertex_elements,
            "vertex",
            {"x": _decimal(x), "y": _decimal(y), "z": _decimal(z)},
        )
    triangle_elements = ET.SubElement(mesh, "triangles")
    for a, b, c in faces:
        ET.SubElement(
            triangle_elements,
            "triangle",
            {"v1": str(a), "v2": str(b), "v3": str(c)},
        )
    build = ET.SubElement(model, "build")
    ET.SubElement(build, "item", {"objectid": "1"})

    content_types = ET.Element(
        "Types",
        {"xmlns": "http://schemas.openxmlformats.org/package/2006/content-types"},
    )
    ET.SubElement(
        content_types,
        "Default",
        {
            "Extension": "rels",
            "ContentType": "application/vnd.openxmlformats-package.relationships+xml",
        },
    )
    ET.SubElement(
        content_types,
        "Default",
        {
            "Extension": "model",
            "ContentType": "application/vnd.ms-package.3dmanufacturing-3dmodel+xml",
        },
    )
    relationships = ET.Element(
        "Relationships",
        {"xmlns": "http://schemas.openxmlformats.org/package/2006/relationships"},
    )
    ET.SubElement(
        relationships,
        "Relationship",
        {
            "Id": "rel0",
            "Type": (
                "http://schemas.microsoft.com/3dmanufacturing/"
                "2013/01/3dmodel"
            ),
            "Target": "/3D/3dmodel.model",
        },
    )

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _xml(content_types))
        archive.writestr("_rels/.rels", _xml(relationships))
        archive.writestr("3D/3dmodel.model", _xml(model))

    return _result(path, vertices, faces)


def heightmap_to_mesh(z, res_in, base_in=0.0):
    """Triangulate grid samples, with a matching bottom grid and perimeter walls.

    Sample (row, column) is at (column * res_in, row * res_in).
    Each top cell uses the diagonal from its lower-left to upper-right sample.
    """
    z = np.asarray(z, dtype=np.float64)
    if z.ndim != 2 or min(z.shape) < 2:
        raise ValueError("z must be a 2D array with at least two rows and columns")
    if not np.isfinite(z).all():
        raise ValueError("height samples must be finite")
    res_in = float(res_in)
    base_in = float(base_in)
    if not math.isfinite(res_in) or res_in <= 0:
        raise ValueError("res_in must be finite and positive")
    if not math.isfinite(base_in) or base_in < 0:
        raise ValueError("base_in must be finite and nonnegative")

    bottom_z = min(0.0, float(z.min())) - base_in
    if not math.isfinite(bottom_z):
        raise ValueError("bottom height exceeds floating-point range")
    if float(z.max()) <= bottom_z:
        raise ValueError("heightmap has zero thickness; provide a positive base_in")

    rows, columns = z.shape
    yy, xx = np.indices(z.shape, dtype=np.float64)
    top = np.column_stack(
        (xx.ravel() * res_in, yy.ravel() * res_in, z.ravel())
    )
    bottom = top.copy()
    bottom[:, 2] = bottom_z
    vertices = np.vstack((top, bottom))
    if not np.isfinite(vertices).all():
        raise ValueError("grid coordinates exceed floating-point range")

    offset = len(top)
    faces = []
    for row in range(rows - 1):
        for column in range(columns - 1):
            a = row * columns + column
            b = a + 1
            c = a + columns
            d = c + 1
            faces.extend(((a, b, d), (a, d, c)))
            faces.extend(
                (
                    (a + offset, d + offset, b + offset),
                    (a + offset, c + offset, d + offset),
                )
            )

    # Counterclockwise perimeter viewed from above, without repeated corners.
    perimeter = list(range(columns))
    perimeter += [row * columns + columns - 1 for row in range(1, rows)]
    perimeter += [
        (rows - 1) * columns + column
        for column in range(columns - 2, -1, -1)
    ]
    perimeter += [
        row * columns for row in range(rows - 2, 0, -1)
    ]
    for index, a in enumerate(perimeter):
        b = perimeter[(index + 1) % len(perimeter)]
        faces.extend(
            ((a, a + offset, b + offset), (a, b + offset, b))
        )

    return vertices, np.asarray(faces, dtype=np.int64)


_3MF_UNITS = {"micron": 1e-3 / 25.4, "millimeter": 1 / 25.4, "centimeter": 10 / 25.4, "inch": 1.0, "foot": 12.0, "meter": 1000 / 25.4}


def _read_3mf(path):
    """our own 3MF reader (trimesh needs lxml for 3MF, which is not installed): every object's mesh, in INCHES"""
    import xml.etree.ElementTree as ET
    import zipfile
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".model"))
        root = ET.fromstring(z.read(name))
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
    k = _3MF_UNITS.get(root.get("unit", "millimeter"), 1 / 25.4)
    V, F = [], []
    for mesh in root.iter(ns + "mesh"):
        base = len(V)
        V += [[float(v.get("x")) * k, float(v.get("y")) * k, float(v.get("z")) * k] for v in mesh.iter(ns + "vertex")]
        F += [[int(t.get("v1")) + base, int(t.get("v2")) + base, int(t.get("v3")) + base] for t in mesh.iter(ns + "triangle")]
    return trimesh.Trimesh(np.asarray(V, float), np.asarray(F, int), process=False)


def read_mesh(path):
    """Load supported meshes through trimesh (3MF through our own reader, in inches); do not change other units."""
    if os.fspath(path).lower().endswith(".3mf"):
        loaded = _read_3mf(path)
    else:
        loaded = trimesh.load(os.fspath(path), force="mesh")
    if not isinstance(loaded, trimesh.Trimesh):
        raise ValueError(f"no triangle mesh found in {path}")
    vertices, faces = _mesh_arrays(loaded.vertices, loaded.faces)
    bbox = _bbox(vertices)
    largest_side = float(np.max(vertices.max(axis=0) - vertices.min(axis=0)))
    warnings = []
    units_guess = "inches"
    if largest_side > 200:
        units_guess = "mm"
        warnings.append(
            "Largest bounding-box side exceeds 200; assuming millimeters. "
            "Coordinates have not been converted."
        )
    if not loaded.is_watertight:
        warnings.append("Mesh is not watertight.")

    return {
        "vertices": vertices.copy(),
        "faces": faces.copy(),
        "bbox": bbox,
        "units_guess": units_guess,
        "watertight": bool(loaded.is_watertight),
        "triangles": len(faces),
        "warnings": warnings,
    }
