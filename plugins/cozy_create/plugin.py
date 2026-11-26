"""Cozy Create plugin: inputs picture, engine, width_mm, depth_mm, name, scripts -> <name>_hm16.png + GATE.png/.json in the job folder.
Marigold V2 runs on Area51 through the shop's marigold_relief.py (it idle-gates Piper + ComfyUI itself). Every result is GATED at its
real carved width (heightmap_gate, copied into Cozy CAD as cozy.relief.gate)."""
import json
import os
import subprocess
import sys

from cozy.public import gate


def run(ctx):
    I = ctx.inputs
    name, out = I["name"], ctx.out_dir
    if I["engine"] != "marigold":
        raise ValueError(f"engine {I['engine']} is not wired in this plugin")
    ctx.progress(5, "Marigold V2 on Area51 (about a minute with the upload)")
    script = os.path.join(I["scripts"], "marigold_relief.py")
    r = subprocess.run([sys.executable, script, I["picture"], out, "--width-mm", str(I["width_mm"]), "--height-mm", str(I["depth_mm"]),
                        "--name", name], capture_output=True, text=True, timeout=1500, creationflags=0x08000000)
    if r.returncode:
        raise RuntimeError("marigold_relief.py failed: " + (r.stderr or r.stdout)[-1500:])
    hm = os.path.join(out, f"{name}_hm16.png")
    if not os.path.exists(hm):
        raise RuntimeError("Marigold returned no 16-bit heightmap")
    ctx.progress(80, "heightmap GATE at the real carved size")
    res, h, left = gate.gate(hm, I["width_mm"], I["depth_mm"])
    gate.picture(res, h, left, os.path.join(out, f"{name} - GATE.png"))
    with open(os.path.join(out, f"{name} - GATE.json"), "w") as f:
        json.dump(res, f, indent=2)
    notes = [f"{k}: {v['status']} - {v['msg']}" for k, v in res["checks"].items()]
    return dict(files=sorted(f for f in os.listdir(out) if not f.startswith("_")),
                gate=dict(pass_=res["verdict"].startswith("PASS"), verdict=res["verdict"], notes=notes))
