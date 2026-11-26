"""Pictures that sell, early (plan 3l-6): a photoreal render of the design straight from the model, through the shop's proven Blender
showcase set on GOLF_SIM (C:/AI/RenderSet, RTX 3090, Cycles/OptiX). The golf sim always wins: no render while JOE_SIM_SESSION or
GOLF_BUSY is set, a sim app runs, or Resolve is rendering. Files go only into our own subfolders there (models/cozy, renders/cozy)."""
import os
import re
import subprocess
import time

from . import fleet

GOLF = fleet.HOSTS["GOLF_SIM"]
SCP = os.path.join(os.path.dirname(fleet.OPENSSH), "scp.exe")
BLENDER = r"C:\Program Files\Blender Foundation\Blender 5.0\blender.exe"
SET = r"C:\AI\RenderSet"
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "render", "cozy_floor_render.py")
CHECK = """$apps = @(Get-Process | Where-Object { $_.ProcessName -match 'Uneekor|EYEXO|GSPro|^VIEW$|LaunchMonitor' } | Select-Object -ExpandProperty ProcessName)
@{sim=(Test-Path 'C:/AI/dispatch/JOE_SIM_SESSION'); busy=(Test-Path 'C:/AI/dispatch/GOLF_BUSY'); resolve=(Test-Path 'C:/AI/dispatch/RESOLVE_RENDERING');
  apps=($apps -join ','); set=(Test-Path 'C:/AI/RenderSet/template/showcase_set_v1.blend')} | ConvertTo-Json -Compress"""


def golf_free():
    import json
    rc, out, err = fleet.ps(GOLF, CHECK, timeout=60)
    try:
        s = json.loads(out.strip().splitlines()[-1])
    except Exception:
        return False, f"GOLF_SIM did not answer ({err[-200:] or out[-200:]})"
    if s["sim"] or s["busy"] or s["apps"]:
        return False, "the golf sim has priority right now (JOE_SIM_SESSION / GOLF_BUSY / sim running)"
    if s["resolve"]:
        return False, "Resolve is rendering on GOLF_SIM's 3090"
    if not s["set"]:
        return False, "the showcase set is missing on GOLF_SIM"
    return True, "free"


def export_obj(des, path):
    """every wood part as its own OBJ object, world-placed (mirrors included), inches -> metres, Z up"""
    k = 0.0254
    with open(path, "w", newline="\n") as f:
        f.write("# Bois D'Arc Design export (metres, Z up)\n")
        base = 1
        for o in des.occurrences():
            if des.defs[o.comp]["kind"] != "part":
                continue
            s = des.world_shape(o, des.body(o.comp).Shape)
            verts, tris = s.tessellate(0.01)
            f.write(f"o {re.sub(r'[^A-Za-z0-9_]', '_', o.path)}\n")
            for v in verts:
                f.write(f"v {v.x * k:.6f} {v.y * k:.6f} {v.z * k:.6f}\n")
            for a, b, c in tris:
                f.write(f"f {a + base} {b + base} {c + base}\n")
            base += len(verts)
            rl = des.defs[o.comp]["data"].get("relief")                # the carving itself (the body only has its seat)
            img = getattr(des, "relief_paths", {}).get(rl["key"]) if rl else None
            if img and os.path.exists(img):
                base = _relief_mesh(f, o, des, rl, img, base, k)
    return path


def _relief_mesh(f, occ, des, rl, img, base, k, step=0.02):
    """the relief heightmap as a mesh in the seat: map 1 = the field top (local y = face_y), 0 = the seat floor (y = depth)"""
    import cv2
    import numpy as np
    from .model.relief import load_map
    w, h = rl["size"]
    nx, ny = max(2, int(w / step) + 1), max(2, int(h / step) + 1)
    g = cv2.resize(load_map(img), (nx, ny), interpolation=cv2.INTER_AREA)[::-1]     # rows bottom-up
    cu, cv_ = rl["center"]
    u = cu - w / 2 + np.arange(nx) * w / (nx - 1)
    v = cv_ - h / 2 + np.arange(ny) * h / (ny - 1)
    U, V = np.meshgrid(u, v)
    Y = rl["face_y"] + rl["depth"] * (1 - g)
    P = np.stack([U.ravel(), Y.ravel(), V.ravel(), np.ones(U.size)], 1) @ occ.matrix().T
    NL = chr(10)
    f.write(f"o {re.sub(r'[^A-Za-z0-9_]', '_', occ.path)}_carving" + NL)
    for x, y, z in P[:, :3]:
        f.write(f"v {x * k:.6f} {y * k:.6f} {z * k:.6f}" + NL)
    for j in range(ny - 1):
        for i in range(nx - 1):
            a = base + j * nx + i
            f.write(f"f {a} {a + 1} {a + nx + 1}" + NL + f"f {a} {a + nx + 1} {a + nx}" + NL)
    return base + nx * ny


def render(cozy, doc, wood="pine", samples=128, portrait=False, log=print):
    from .core.api import FC_LOCK
    ok, why = golf_free()
    if not ok:
        raise RuntimeError(f"no render: {why}")
    slug = re.sub(r"[^A-Za-z0-9]+", "_", doc).strip("_").lower()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = cozy.store.p(doc, "renders")
    os.makedirs(out_dir, exist_ok=True)
    obj = os.path.join(out_dir, f"{slug}.obj")
    with FC_LOCK:
        export_obj(cozy.engine.design(doc), obj)
    log("model exported")
    remote_obj = f"{SET}\\models\\cozy\\{slug}.obj"
    remote_png = f"{SET}\\renders\\cozy\\{slug}_{wood}_{stamp}.png"
    bat = os.path.join(out_dir, f"run_{slug}.cmd")
    with open(bat, "w", newline="\r\n") as f:
        f.write("@echo off\n")
        f.write(f'"{BLENDER}" -b "{SET}\\template\\showcase_set_v1.blend" -P "{SET}\\scripts\\cozy_floor_render.py" -- "{remote_obj}" "{remote_png}" '
                f'{int(samples)} {wood}{" portrait" if portrait else ""} > "{SET}\\renders\\cozy\\{slug}_render.log" 2>&1\n')
    fleet.ps(GOLF, f"New-Item -ItemType Directory -Force '{SET}\\models\\cozy','{SET}\\renders\\cozy' | Out-Null")
    for src, dst in ((obj, f"/{SET}/models/cozy/{slug}.obj"), (SCRIPT, f"/{SET}/scripts/cozy_floor_render.py"),
                     (bat, f"/{SET}/models/cozy/run_{slug}.cmd")):
        r = subprocess.run([SCP, "-F", "NUL", "-o", "BatchMode=yes", src, f"{GOLF}:{dst.replace(chr(92), '/')}"], capture_output=True, text=True,
                           creationflags=fleet.NOWIN)
        if r.returncode:
            raise RuntimeError(f"copy to GOLF_SIM failed: {r.stderr[-300:]}")
    log("rendering on GOLF_SIM (Cycles, 3090)")
    rc, out, err = fleet.ps(GOLF, f"cmd /c \"{SET}\\models\\cozy\\run_{slug}.cmd\"; Test-Path '{remote_png}'", timeout=1800)
    if "True" not in out:
        rc2, tail, _ = fleet.ps(GOLF, f"Get-Content '{SET}\\renders\\cozy\\{slug}_render.log' -Tail 15")
        raise RuntimeError("Blender made no picture: " + tail[-800:])
    local = os.path.join(out_dir, os.path.basename(remote_png))
    r = subprocess.run([SCP, "-F", "NUL", "-o", "BatchMode=yes", f"{GOLF}:/{remote_png.replace(chr(92), '/')}", local], capture_output=True, text=True,
                       creationflags=fleet.NOWIN)
    if r.returncode:
        raise RuntimeError(f"copy back failed: {r.stderr[-300:]}")
    return dict(picture=local, wood=wood, samples=int(samples), machine="GOLF_SIM")
