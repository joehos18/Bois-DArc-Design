"""File routing using signatures first, then filename extensions."""

import json
from pathlib import Path
import re
import struct
import zipfile

from PIL import Image


CLOSED = {"rlf", "v3m", "crv", "crv3d", "f3d"}
PICTURES = {"png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp", "heic", "heif", "gif"}
VECTORS = {"dxf", "svg", "pdf", "ai", "eps", "dwg"}
CAD = {"step", "stp", "iges", "igs", "fcstd", "3dm", "brep"}
MESHES = {"stl", "obj", "3mf", "ply", "gltf", "glb", "fbx", "off"}
GCODE = {"nc", "tap", "gcode", "ngc", "cnc"}


def _signature(path, data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data.startswith(b"BM"):
        return "bmp"
    if data.startswith((b"II*\0", b"MM\0*", b"II+\0", b"MM\0+")):
        return "tif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 16 and data[4:8] == b"ftyp":
        box_size = int.from_bytes(data[:4], "big")
        end = min(len(data), box_size) if box_size >= 16 else len(data)
        brands = {data[8:12]}
        brands.update(data[i:i + 4] for i in range(16, end - 3, 4))
        if brands & {b"heic", b"heix", b"hevc", b"hevx"}:
            return "heic"
        if brands & {b"mif1", b"msf1"} and not brands & {b"avif", b"avis"}:
            return "heif"
    if data.startswith(b"\x76\x2f\x31\x01"):
        return "exr"
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"%!PS"):
        return "eps"
    if data.startswith(b"glTF"):
        return "glb"
    if data.startswith(b"Kaydara FBX Binary"):
        return "fbx"
    if data.startswith(b"AutoCAD Binary DXF"):
        return "dxf"
    if re.match(rb"AC10\d\d", data):
        return "dwg"
    if data.startswith(b"OTTO"):
        return "otf"
    if data.startswith((b"\x00\x01\x00\x00", b"true", b"ttcf")):
        return "ttf"

    if data.startswith(b"PK"):
        try:
            with zipfile.ZipFile(path) as archive:
                names = {name.lower() for name in archive.namelist()}
            if "3d/3dmodel.model" in names:
                return "3mf"
            if "xl/workbook.xml" in names:
                return "xlsx"
            if "document.xml" in names and "guiDocument.xml".lower() in names:
                return "fcstd"
        except (OSError, zipfile.BadZipFile):
            pass

    # Exact length distinguishes binary STL even when its header says "solid".
    if len(data) >= 84:
        triangles = struct.unpack_from("<I", data, 80)[0]
        if triangles and path.stat().st_size == 84 + 50 * triangles:
            return "stl"

    text = data.decode("utf-8-sig", errors="replace").lstrip()
    if re.match(r"ply(?:\r?\n)", text):
        return "ply"
    if re.match(r"(?:OFF|COFF|NOFF)\s", text):
        return "off"
    if text.startswith("ISO-10303-21"):
        return "step"
    if re.search(r"<(?:[\w.-]+:)?svg(?:\s|>)", text, re.IGNORECASE):
        return "svg"
    if re.search(r"(?im)^\s*0\s*\r?\n\s*SECTION\s*$", text):
        return "dxf"
    if re.match(r"solid(?:\s|$)", text, re.IGNORECASE) and re.search(
        r"\bfacet\s+normal\b", text, re.IGNORECASE
    ):
        return "stl"
    if re.search(r"(?m)^v\s+[-+.\d]", text) and re.search(
        r"(?m)^f\s+\d", text
    ):
        return "obj"
    if text.startswith("{"):
        try:
            document = json.loads(text)
        except ValueError:
            document = None
        if (
            isinstance(document, dict)
            and isinstance(document.get("asset"), dict)
            and "version" in document["asset"]
        ):
            return "gltf"
    return None


def _route(fmt, path, data):
    note = ""
    if fmt in CLOSED:
        return "closed", "export from its own app", "Closed format; never decoded."
    if fmt in PICTURES or fmt == "exr":
        kind = "heightmap" if fmt == "exr" else "picture"
        if fmt in {"png", "tif", "tiff"}:
            try:
                with Image.open(path) as picture:
                    if picture.mode.startswith("I;16") or picture.mode in {"I", "F"}:
                        kind = "heightmap"
            except (OSError, ValueError):
                note = "Image signature/extension recognized; pixel mode could not be read."
        return kind, "io.raster.read_picture", note
    if fmt in VECTORS:
        routes = {
            "dxf": "io.dxf.read_dxf",
            "svg": "io.svg.read_svg",
            "pdf": "io.pdfvec.read_pdf",
            "eps": "eps: convert with Inkscape or Ghostscript (not installed)",
            "dwg": "dwg: save as DXF in its app",
            "ai": (
                "io.pdfvec.read_pdf"
                if data.startswith(b"%PDF")
                else "save as PDF-compatible AI or SVG"
            ),
        }
        return "vector", routes[fmt], note
    if fmt in CAD:
        route = (
            "3dm: export as STEP from Rhino"
            if fmt == "3dm"
            else "freecad: Part.read (STEP/IGES/BREP/FCStd)"
        )
        return "cad", route, note
    if fmt in MESHES:
        route = (
            "fbx: export as glTF/OBJ from its app"
            if fmt == "fbx"
            else "io.mesh_out.read_mesh"
        )
        return "mesh", route, note
    if fmt in GCODE:
        return "gcode", "io.gcode.read_gcode", note
    if fmt in {"ttf", "otf"}:
        return "font", "io.fonts", note
    if fmt in {"csv", "xlsx"}:
        return "table", "io.table.read_table", note
    return "unknown", None, "Unrecognized file type."


def detect(path):
    """Return kind, format, importer route and a human-readable note."""
    path = Path(path)
    extension = path.suffix.lower().lstrip(".")

    # Closed formats are an explicit terminal route, even if their container
    # happens to use a recognizable ZIP signature.
    if extension in CLOSED:
        return {
            "kind": "closed",
            "format": extension,
            "route": "export from its own app",
            "note": "Closed format; never decoded.",
        }

    with path.open("rb") as stream:
        data = stream.read(65536)
    signature = _signature(path, data)

    if extension == "ai":
        fmt = "ai"
    else:
        fmt = signature or extension or None

    kind, route, note = _route(fmt, path, data)
    if signature and extension and signature != extension and extension != "ai":
        aliases = ({"jpg", "jpeg"}, {"tif", "tiff"}, {"step", "stp"})
        if not any({signature, extension} <= group for group in aliases):
            mismatch = f"Signature identifies {signature}; extension is .{extension}."
            note = f"{mismatch} {note}".strip()

    return {"kind": kind, "format": fmt, "route": route, "note": note}
