"""Fusion 360 -> Bois D'Arc Design bridge script.

Exports the active Fusion 360 document:
  1. Exact solid geometry as `model.step`
  2. Full CAM setups (stock size in inches, WCS) and operations
     (strategy, tool number/diameter/type, feeds, speeds, stepdown,
     stepover, cut depths) as `manifest.json`
  3. Sends the bundle straight to Bois D'Arc Design's local engine
     (`http://127.0.0.1:8765/call`) so the design + CAM land ready in
     BD's Manufacture workspace.
"""

import json
import os
import re
import traceback
import urllib.request
from datetime import datetime

import adsk.cam
import adsk.core
import adsk.fusion

CM_TO_IN = 1.0 / 2.54
BD_IMPORTS_ROOT = r"/path/to/workspace\Claude\cozycad\imports\fusion"
BD_ENGINE_URL = "http://127.0.0.1:8765/call"


def _safe_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", (name or "Fusion_Design").strip())
    return cleaned or "Fusion_Design"


def _param_num(params, name: str, scale: float = 1.0):
    try:
        p = params.itemByName(name)
        if p is None:
            return None
        val = getattr(p.value, "value", None)
        if isinstance(val, (int, float)):
            return round(float(val) * scale, 4)
    except Exception:
        pass
    return None


def _param_str(params, name: str):
    try:
        p = params.itemByName(name)
        if p is None:
            return None
        return str(p.expression or getattr(p.value, "value", ""))
    except Exception:
        return None


def _extract_tool(op) -> dict:
    info = {}
    try:
        tool = op.tool
        if tool is not None:
            tjson = json.loads(tool.toJson())
            geom = tjson.get("geometry") or {}
            post = tjson.get("post-process") or {}
            units = (tjson.get("unit") or "inches").lower()
            to_in = (1.0 / 25.4) if "millimeter" in units or units == "mm" else 1.0

            info["name"] = tjson.get("description") or ""
            info["type"] = tjson.get("type") or ""
            if post.get("number") is not None:
                info["number"] = int(post["number"])
            if geom.get("DC") is not None:
                info["diameter_in"] = round(float(geom["DC"]) * to_in, 4)
            if geom.get("TA") is not None:
                info["angle_deg"] = round(float(geom["TA"]), 2)
            if geom.get("NOF") is not None:
                info["flutes"] = int(geom["NOF"])
    except Exception:
        pass

    # Override / fill feeds & passes from operation parameters (Fusion stores cm and cm/min internally)
    try:
        params = op.parameters
        feed_cm_min = _param_num(params, "tool_feedCutting", 1.0)
        plunge_cm_min = _param_num(params, "tool_feedPlunge", 1.0)
        rpm = _param_num(params, "tool_spindleSpeed", 1.0)
        stepdown_in = _param_num(params, "maximumStepdown", CM_TO_IN)
        stepover_in = _param_num(params, "stepover", CM_TO_IN) or _param_num(params, "maximumStepover", CM_TO_IN)

        if feed_cm_min and feed_cm_min > 0:
            info["feed_ipm"] = round(feed_cm_min * CM_TO_IN, 2)
        if plunge_cm_min and plunge_cm_min > 0:
            info["plunge_ipm"] = round(plunge_cm_min * CM_TO_IN, 2)
        if rpm and rpm > 0:
            info["rpm"] = int(round(rpm))
        if stepdown_in and stepdown_in > 0:
            info["stepdown_in"] = stepdown_in
        if stepover_in and stepover_in > 0:
            info["stepover_in"] = stepover_in
    except Exception:
        pass

    return info


def _extract_stock_box(setup, design) -> dict:
    w = h = t = None
    # 1. Try CAM setup stock dimensions directly from parameters
    try:
        sp = setup.parameters
        wx = _param_num(sp, "job_stockInfoDimensionX", CM_TO_IN)
        wy = _param_num(sp, "job_stockInfoDimensionY", CM_TO_IN)
        wz = _param_num(sp, "job_stockInfoDimensionZ", CM_TO_IN)
        if wx and wy and wz:
            w, h, t = wx, wy, wz
    except Exception:
        pass

    # 2. Fallback to root component bounding box
    if not (w and h and t) and design is not None:
        try:
            bb = design.rootComponent.boundingBox
            w = round((bb.maxPoint.x - bb.minPoint.x) * CM_TO_IN, 4)
            h = round((bb.maxPoint.y - bb.minPoint.y) * CM_TO_IN, 4)
            t = round((bb.maxPoint.z - bb.minPoint.z) * CM_TO_IN, 4)
        except Exception:
            pass

    return {
        "w": w or 12.0,
        "h": h or 12.0,
        "t": t or 0.75,
        "material": "pine",
        "z_origin": "top",
        "xy_origin": "front_left",
    }


def _notify_bd_engine(manifest_path: str, doc_name: str):
    payload = json.dumps({
        "caller": "Fusion360",
        "command": "import_bridge_bundle",
        "args": {
            "manifest_path": manifest_path,
            "doc": doc_name,
        },
    }).encode("utf-8")
    req = urllib.request.Request(
        BD_ENGINE_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface
        doc = app.activeDocument
        if doc is None:
            ui.messageBox("Open a Fusion 360 design first.", "Send to Bois D'Arc Design")
            return

        doc_name = _safe_name(doc.name)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = os.path.join(BD_IMPORTS_ROOT, f"{doc_name}_{stamp}")
        os.makedirs(out_dir, exist_ok=True)

        design = adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
        cam = adsk.cam.CAM.cast(doc.products.itemByProductType("CAMProductType"))

        geometry = {}
        # 1. Export exact B-Rep geometry as STEP
        if design is not None:
            step_path = os.path.join(out_dir, "model.step")
            exp_mgr = design.exportManager
            step_opts = exp_mgr.createSTEPExportOptions(step_path, design.rootComponent)
            if exp_mgr.execute(step_opts):
                geometry["step"] = "model.step"

            # Export first visible root sketch as DXF if any exist
            try:
                for sk in design.rootComponent.sketches:
                    if sk.isVisible and sk.sketchCurves.count > 0:
                        dxf_path = os.path.join(out_dir, "vectors.dxf")
                        if sk.saveAsDXF(dxf_path):
                            geometry["dxf"] = "vectors.dxf"
                        break
            except Exception:
                pass

        # 2. Extract CAM setups & operations
        setups_out = []
        stock_summary = _extract_stock_box(None, design)
        total_ops = 0

        if cam is not None and cam.setups.count > 0:
            stock_summary = _extract_stock_box(cam.setups.item(0), design)
            for s_idx in range(cam.setups.count):
                setup = cam.setups.item(s_idx)
                s_stock = _extract_stock_box(setup, design)
                ops_out = []
                for op in setup.allOperations:
                    total_ops += 1
                    params = op.parameters
                    depth_in = None
                    try:
                        top_off = _param_num(params, "topHeight_offset", CM_TO_IN) or 0.0
                        bot_off = _param_num(params, "bottomHeight_offset", CM_TO_IN)
                        if bot_off is not None and bot_off < top_off:
                            depth_in = round(abs(top_off - bot_off), 4)
                    except Exception:
                        pass

                    ops_out.append({
                        "name": op.name,
                        "source_type": op.strategy,
                        "tool": _extract_tool(op),
                        "depth_in": depth_in,
                        "has_toolpath": bool(getattr(op, "hasToolpath", False)),
                    })

                setups_out.append({
                    "name": setup.name,
                    "stock": s_stock,
                    "operations": ops_out,
                })

        manifest = {
            "schema": "bois_darc_bridge_v1",
            "source": "fusion360",
            "source_file": doc.name,
            "doc_name": doc_name,
            "units": "in",
            "machine": "Cash",
            "stock": stock_summary,
            "geometry": geometry,
            "setups": setups_out,
        }
        manifest_path = os.path.join(out_dir, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)

        # 3. Push straight to Bois D'Arc Design local engine
        bd_note = "Saved bundle (BD engine not running on :8765; import anytime with import_bridge_bundle)."
        try:
            res = _notify_bd_engine(manifest_path, doc_name)
            if isinstance(res, dict) and res.get("ok"):
                r = res.get("result") or {}
                bd_note = (
                    f"Imported straight into Bois D'Arc Design as '{r.get('doc', doc_name)}': "
                    f"{len(r.get('ops_imported', []))} CAM ops imported, "
                    f"{len(r.get('ops_skipped', []))} skipped."
                )
        except Exception:
            pass

        ui.messageBox(
            f"Exported '{doc.name}' to Bois D'Arc Design!\n\n"
            f"Stock: {stock_summary['w']:.3f} x {stock_summary['h']:.3f} x {stock_summary['t']:.3f} in\n"
            f"Geometry: {', '.join(geometry.keys()) or 'none'}\n"
            f"CAM Setups: {len(setups_out)} | Operations: {total_ops}\n\n"
            f"{bd_note}",
            "Send to Bois D'Arc Design",
        )
    except Exception:
        if ui:
            ui.messageBox(f"Export failed:\n{traceback.format_exc()}", "Send to Bois D'Arc Design")
