"""Relief CAM plugin: heightfield (npz from the engine, read from the FreeCAD model) -> Masso programs + relief_nc's own audit.
inputs: hf (npz path: z rows bottom-up, res), name, w, l, T, prefix, job, runs, setup_note, carve_floor, detail, cut_out,
        margin, rough_tool, feeds {T: [feed, plunge]}, env {RELIEF_*: value}, names {R|F|D|E|C: plain program name}, header {DATUM|SETUP: text}"""
import os
import numpy as np
from shapely.geometry import box as sbox
from cozy.public import relief_nc as rn, post


def run(ctx):
    I = ctx.inputs
    for k, v in I.get("env", {}).items():
        os.environ[k] = str(v)
    rn.FEED.update({int(k): tuple(v) for k, v in I.get("feeds", {}).items()})
    rn.MARGIN = float(I.get("margin", rn.MARGIN))
    rn.ROUGH_TOOL = int(I.get("rough_tool", rn.ROUGH_TOOL))
    hf = np.load(I["hf"])
    ctx.progress(5, "heightfield loaded")
    part = rn.Part(I["name"], hf["z"].astype(np.float64), I["w"], I["l"], I["T"], res=float(hf["res"]), outline=sbox(0, 0, I["w"], I["l"]))
    paths, rep = rn.make_part_programs(part, I["prefix"], I["job"], I["runs"], I["setup_note"], carve_floor=I.get("carve_floor"),
                                       out_dir=ctx.out_dir, detail=I.get("detail", True), cut_out=I.get("cut_out", True),
                                       finish_tool=int(I.get("finish_tool", 7)))
    ctx.progress(90, "programs written + audited")
    files = []
    for p in paths:
        sfx = os.path.basename(p)[:-3][len(I["prefix"]):]
        lines = open(p).read().splitlines()
        hdr = I.get("header", {})
        lines = [post.comment("DATUM: " + hdr["DATUM"]) if s.startswith("(DATUM") and "DATUM" in hdr else
                 post.comment("SETUP: " + hdr["SETUP"]) if s.startswith("(SETUP") and "SETUP" in hdr else s for s in lines]
        name = I.get("names", {}).get(sfx)
        dst = ctx.path(name) if name else p
        with open(dst, "w", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        if name:
            os.remove(p)
        files.append(dict(step=sfx, file=os.path.basename(dst)))
    audit = {k: v for k, v in rep.items() if not isinstance(v, list)}
    if rep.get("fails"):                                   # W422: a bare pass False with no reason cannot be acted on
        audit["why"] = "; ".join(str(s) for s in rep["fails"])[:300]
    return dict(files=files, audit=audit)
