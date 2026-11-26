"""Universal Fusion 360 & VCarve Pro -> Bois D'Arc Design bridge importer.

Reads a standardized `manifest.json` bundle exported by:
  - Fusion 360 (`SendToBoisDArc` script / add-in)
  - VCarve Pro 12.5 (`Send_to_Bois_DArc_Design` Lua gadget)

Imports both geometry (STEP, DXF, SVG, STL/heightmap) and CAM setups/toolpaths
into a self-contained Bois D'Arc Design document ready for Manufacture,
CozyCheck verification, and Cash / Tango G-code posting.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import vectors as VEC

SCHEMA_VERSION = "bois_darc_bridge_v1"

# Fusion 360 strategy name -> Bois D'Arc Design native Manufacture op type
FUSION_STRATEGY_MAP = {
    "contour2d": "profile",
    "2d_contour": "profile",
    "trace": "profile",
    "slot": "slot",
    "pocket2d": "pocket",
    "2d_pocket": "pocket",
    "adaptive2d": "pocket",
    "2d_adaptive": "pocket",
    "face": "face",
    "drill": "drill",
    "bore": "drill",
    "circular": "pocket",
    "engrave": "vcarve",
    "chamfer2d": "chamfer",
    "2d_chamfer": "chamfer",
    "adaptive": "adaptive3d",
    "pocket_clearing": "pocket3d",
    "parallel": "parallel",
    "contour": "contour",
    "ramp": "ramp",
    "scallop": "scallop",
    "pencil": "pencil",
    "spiral": "spiral",
    "radial": "radial",
    "morphed_spiral": "morph",
    "horizontal": "horizontal",
    "flat": "flat",
    "rotary": "rotary_finish",
    "rotary_pocket": "rotary_rough",
    "rotary_parallel": "rotary_finish",
    "rotary_contour": "rotary_finish",
}

# VCarve Pro toolpath type / name hints -> Bois D'Arc Design native Manufacture op type
VCARVE_TYPE_MAP = {
    "profile": "profile",
    "profile_outside": "profile",
    "profile_inside": "profile",
    "profile_on": "profile",
    "pocket": "pocket",
    "vcarve": "vcarve",
    "v-carve": "vcarve",
    "v_carve": "vcarve",
    "engraving": "vcarve",
    "quick_engrave": "engrave",
    "quickengrave": "engrave",
    "drill": "drill",
    "drilling": "drill",
    "fluting": "fluting",
    "prism": "prism",
    "texture": "texture",
    "moulding": "moulding",
    "inlay": "inlay",
    "chamfer": "chamfer",
    "3d_roughing": "pocket3d",
    "roughing": "pocket3d",
    "3d_finishing": "parallel",
    "finishing": "parallel",
    "relief": "relief",
}

OPS_NEEDING_NO_VECTORS = {
    "face", "zlevel", "pocket3d", "adaptive3d", "parallel", "contour",
    "horizontal", "flat", "scallop", "pencil", "spiral", "radial",
    "ramp", "morph", "blend", "profile3d", "relief", "rotary_rough", "rotary_finish",
}


def _to_inches(val, units: str) -> float | None:
    if val is None:
        return None
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    u = (units or "in").strip().lower()
    if u in ("mm", "millimeter", "millimeters"):
        return v / 25.4
    if u in ("cm", "centimeter", "centimeters"):
        return v / 2.54
    return v


def _safe_id(name: str, fallback: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]+", "_", (name or "").strip()).strip("_").lower()
    return s or fallback


def _map_op_type(source: str, raw_type: str, op_name: str = "") -> str | None:
    key = re.sub(r"[\s\-]+", "_", (raw_type or "").strip().lower())
    if source == "fusion360":
        if key in FUSION_STRATEGY_MAP:
            return FUSION_STRATEGY_MAP[key]
    else:
        if key in VCARVE_TYPE_MAP:
            return VCARVE_TYPE_MAP[key]
    # Fallback keyword matching on type or name
    combo = f"{key} {(op_name or '').lower()}"
    if "rotary" in combo and "rough" in combo:
        return "rotary_rough"
    if "rotary" in combo:
        return "rotary_finish"
    if "vcarve" in combo or "v-carve" in combo or "v carve" in combo:
        return "vcarve"
    if "inlay" in combo:
        return "inlay"
    if "pocket" in combo and "3d" in combo:
        return "pocket3d"
    if "rough" in combo and ("3d" in combo or "relief" in combo):
        return "pocket3d"
    if "finish" in combo and ("3d" in combo or "relief" in combo):
        return "parallel"
    if "pocket" in combo or "clear" in combo:
        return "pocket"
    if "drill" in combo or "bore" in combo:
        return "drill"
    if "face" in combo or "surface" in combo:
        return "face"
    if "chamfer" in combo:
        return "chamfer"
    if "flut" in combo:
        return "fluting"
    if "engrav" in combo:
        return "engrave"
    if "profile" in combo or "contour" in combo or "cutout" in combo or "cut out" in combo:
        return "profile"
    return None


def _match_shop_tool(cozy, tool_info: dict | None, units: str) -> int | None:
    """Match an imported Fusion/VCarve tool to a real tool number in BD's shop library."""
    if not tool_info or not isinstance(tool_info, dict):
        return None
    try:
        lib = cozy.tools()
    except Exception:
        lib = []
    tools_list = lib.get("tools", lib) if isinstance(lib, dict) else (lib or [])
    if not isinstance(tools_list, list):
        return None

    tnum = tool_info.get("number")
    dia_in = _to_inches(tool_info.get("diameter_in") or tool_info.get("diameter"),
                        "in" if "diameter_in" in tool_info else units)
    tkind = (tool_info.get("type") or tool_info.get("name") or "").lower()

    # 1. Exact tool number match when diameter is compatible (within 1/32 in) or unspecified
    if tnum is not None:
        try:
            tnum_i = int(tnum)
            for t in tools_list:
                num = t.get("number") if isinstance(t, dict) else None
                if num == tnum_i:
                    lib_dia = t.get("diameter_in") or t.get("dia") or t.get("diameter")
                    if dia_in is None or lib_dia is None or abs(float(lib_dia) - dia_in) <= 0.032:
                        return tnum_i
        except (TypeError, ValueError):
            pass

    # 2. Match by diameter + general tool kind (vbit / ball / flat end mill)
    if dia_in is not None and dia_in > 0:
        is_v = any(k in tkind for k in ("vbit", "v-bit", "v_bit", "v bit", "chamfer", "engrav"))
        is_ball = any(k in tkind for k in ("ball", "tapered"))
        best_num = None
        best_err = 0.02
        for t in tools_list:
            if not isinstance(t, dict) or t.get("number") is None:
                continue
            lib_dia = t.get("diameter_in") or t.get("dia") or t.get("diameter")
            if lib_dia is None:
                continue
            lib_kind = f"{t.get('type', '')} {t.get('name', '')}".lower()
            lib_is_v = any(k in lib_kind for k in ("vbit", "v-bit", "v_bit", "v bit", "chamfer", "engrav"))
            lib_is_ball = "ball" in lib_kind
            if is_v != lib_is_v:
                continue
            if not is_v and is_ball != lib_is_ball:
                continue
            err = abs(float(lib_dia) - dia_in)
            if err < best_err:
                best_err = err
                best_num = int(t["number"])
        if best_num is not None:
            return best_num
    return None


def _resolve_asset(manifest_dir: Path, rel_or_abs: str | None) -> Path | None:
    if not rel_or_abs:
        return None
    p = Path(rel_or_abs)
    if not p.is_absolute():
        p = manifest_dir / p
    return p if p.exists() else None


def import_bridge_bundle(cozy, manifest_path: str, doc: str | None = None, machine: str | None = None) -> dict:
    """Import a Fusion 360 or VCarve Pro bridge bundle (`manifest.json`) into Bois D'Arc Design."""
    mpath = Path(manifest_path).resolve()
    if not mpath.exists():
        raise FileNotFoundError(f"Bridge manifest not found: {mpath}")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    mdir = mpath.parent

    source = (manifest.get("source") or "unknown").strip().lower()
    units = (manifest.get("units") or "in").strip().lower()
    raw_name = doc or manifest.get("doc_name") or mdir.name
    doc_name = re.sub(r'[<>:"/\\|?*]+', "_", str(raw_name)).strip() or "Imported Design"

    stock = manifest.get("stock") or {}
    w_in = _to_inches(stock.get("w"), units) or 12.0
    h_in = _to_inches(stock.get("h"), units) or 12.0
    t_in = _to_inches(stock.get("t"), units) or 0.75
    material = (stock.get("material") or "pine").strip() or "pine"
    rotary = stock.get("rotary")

    # 1. Create / update BD Manufacture setup
    setup_res = cozy.mfg_setup(
        doc_name,
        w=round(w_in, 4),
        h=round(h_in, 4),
        t=round(t_in, 4),
        material=material,
        rotary=rotary if isinstance(rotary, dict) and rotary.get("dia") and rotary.get("length") else None,
    )

    # 2. Copy all bundle files into the project's assets/bridge folder so it is self-contained
    proj_dir = Path(cozy.store.root) / doc_name
    bridge_assets = proj_dir / "assets" / "bridge"
    bridge_assets.mkdir(parents=True, exist_ok=True)
    shutil.copy2(mpath, bridge_assets / "manifest.json")

    geom = manifest.get("geometry") or {}
    copied_assets = {}
    for key in ("step", "dxf", "svg", "stl", "relief"):
        src_p = _resolve_asset(mdir, geom.get(key))
        if src_p is not None:
            dst_p = bridge_assets / src_p.name
            shutil.copy2(src_p, dst_p)
            copied_assets[key] = str(dst_p)

    # 3. Import vectors (DXF preferred, then SVG) grouped by layer into mfg_geometry
    objects_imported = []
    layer_to_obj = {}
    vec_path = copied_assets.get("dxf") or copied_assets.get("svg")
    warnings = []
    if vec_path:
        try:
            vd = VEC.read(vec_path)
            by_layer: dict[str, list[dict]] = {}
            for p in vd.get("paths", []):
                lname = str(p.get("layer") or "0")
                pts = p.get("pts") or []
                if len(pts) >= 2:
                    by_layer.setdefault(lname, []).append(
                        {"closed": bool(p.get("closed")), "pts": [[float(x), float(y)] for x, y in pts]}
                    )
            for idx, (lname, vecs) in enumerate(by_layer.items(), 1):
                oid = _safe_id(lname, f"layer_{idx}")
                cozy.mfg_geometry(doc_name, oid, vecs, label=lname)
                objects_imported.append(oid)
                layer_to_obj[lname.lower()] = oid
        except Exception as exc:
            warnings.append(f"Vector import warning ({os.path.basename(vec_path)}): {exc}")

    # 4. Recreate CAM operations from every setup in the manifest
    ops_imported = []
    ops_skipped = []
    setups = manifest.get("setups") or []
    if not setups and manifest.get("operations"):
        setups = [{"name": "Setup 1", "operations": manifest["operations"]}]

    op_counter = 0
    for setup in setups:
        for raw_op in setup.get("operations") or []:
            op_counter += 1
            op_name = str(raw_op.get("name") or f"Op {op_counter}")
            raw_type = str(raw_op.get("source_type") or raw_op.get("type") or "")
            bd_type = raw_op.get("bd_type") or _map_op_type(source, raw_type, op_name)
            if not bd_type:
                ops_skipped.append({"name": op_name, "source_type": raw_type, "reason": "No matching BD strategy yet"})
                continue

            # Determine target geometry objects
            target_objs = []
            if bd_type not in OPS_NEEDING_NO_VECTORS:
                req_layers = raw_op.get("layers") or ([] if not raw_op.get("layer") else [raw_op["layer"]])
                for rl in req_layers:
                    oid = layer_to_obj.get(str(rl).lower())
                    if oid and oid not in target_objs:
                        target_objs.append(oid)
                if not target_objs and objects_imported:
                    target_objs = list(objects_imported)
                if not target_objs:
                    ops_skipped.append({
                        "name": op_name,
                        "source_type": raw_type,
                        "reason": "2D op requires vectors; select geometry in BD Manufacture",
                    })
                    continue

            # Build native BD op params from the source CAM op
            params: dict = {}
            tool_info = raw_op.get("tool") or {}
            matched_tool = _match_shop_tool(cozy, tool_info, units)
            if matched_tool is not None:
                params["tool"] = matched_tool

            depth_in = _to_inches(raw_op.get("depth_in") if "depth_in" in raw_op else raw_op.get("depth"),
                                  "in" if "depth_in" in raw_op else units)
            start_in = _to_inches(raw_op.get("start_depth_in") if "start_depth_in" in raw_op else raw_op.get("start_depth"),
                                  "in" if "start_depth_in" in raw_op else units)
            if depth_in is not None and depth_in > 0:
                if bd_type == "vcarve":
                    params["max_depth"] = round(depth_in, 4)
                else:
                    params["depth"] = round(depth_in, 4)
            if start_in is not None and start_in > 0:
                params["start_depth"] = round(start_in, 4)

            if bd_type == "profile" and raw_op.get("side") in ("outside", "inside", "on"):
                params["side"] = raw_op["side"]

            # Carry over explicit feeds / passes when valid positive numbers
            for src_k, dst_k in (
                ("feed_ipm", "feed"),
                ("plunge_ipm", "plunge"),
                ("stepdown_in", "depth_per_pass"),
                ("stepover_in", "stepover"),
            ):
                val = tool_info.get(src_k)
                if val is not None:
                    try:
                        fv = float(val)
                        if fv > 0:
                            params[dst_k] = round(fv, 4)
                    except (TypeError, ValueError):
                        pass

            if bd_type == "relief" and (copied_assets.get("stl") or copied_assets.get("relief")):
                params["file"] = copied_assets.get("stl") or copied_assets.get("relief")

            op_id = _safe_id(f"{op_counter}_{op_name}", f"op_{op_counter}")
            try:
                cozy.mfg_op(doc_name, type=bd_type, objects=target_objs, id=op_id, label=op_name, params=params)
                ops_imported.append({"id": op_id, "label": op_name, "type": bd_type, "tool": matched_tool})
            except Exception as exc:
                ops_skipped.append({"name": op_name, "source_type": raw_type, "bd_type": bd_type, "reason": str(exc)})

    # 5. Record provenance & machine target in the BD recipe
    rec = cozy.store.recipe(doc_name)
    if machine in ("Cash", "Tango"):
        rec.setdefault("cam", {})["machine"] = machine
    elif manifest.get("machine") in ("Cash", "Tango"):
        rec.setdefault("cam", {})["machine"] = manifest["machine"]
    rec["imported_from"] = {
        "schema": manifest.get("schema", SCHEMA_VERSION),
        "source": source,
        "source_file": manifest.get("source_file", ""),
        "imported_at": datetime.now().isoformat(timespec="seconds"),
        "assets": copied_assets,
        "ops_imported": len(ops_imported),
        "ops_skipped": len(ops_skipped),
    }
    cozy.store.save_recipe(doc_name, rec)

    return {
        "doc": doc_name,
        "source": source,
        "machine": rec.get("cam", {}).get("machine", "Cash"),
        "stock": setup_res.get("stock"),
        "assets": copied_assets,
        "objects_imported": objects_imported,
        "ops_imported": ops_imported,
        "ops_skipped": ops_skipped,
        "warnings": warnings,
    }
