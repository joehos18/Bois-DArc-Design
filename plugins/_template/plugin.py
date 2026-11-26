"""STARTER PLUGIN (copy this folder, rename it, rename manifest.template.json -> manifest.json and set "name" to the folder name).
Example: a rectangular cut-out for a board W x L, with tabs - using ONLY the public API (cozy.public).
inputs: width, length (inches), thickness (default 0.75), date (MM-DD-YYYY, optional)."""
from shapely.geometry import LineString, box
from shapely.ops import unary_union

from cozy.public import joinery, ncgen, post


def run(ctx):
    W, L = float(ctx.inputs["width"]), float(ctx.inputs["length"])
    T = float(ctx.inputs.get("thickness", 0.75))
    ncgen.JOB = "PLUGIN TEMPLATE"
    part = box(2, 2, 2 + W, 2 + L)                      # the board sits 2 in off both fences (2x3x4 block)
    # Prog(name, title, work area, tool #, datum, setup, runs, audit domain, part outline, thickness)
    pr = ncgen.Prog("Template Board Cutout", f"BOARD CUT-OUT {W} x {L} x {T}, tabs", "FLAT SPOILBOARD (Do-It-All bed)", 5,
                    "X0 Y0 = the front-left FENCE corner; Z0 = the board top", "board 2 in off both fences (2x3x4 block)", "1",
                    (0, 0, W + 4, L + 4), part, T)
    pr.fname = post.program_name("Template Board Cutout", ctx.inputs.get("date"))
    ctx.progress(30, "cut-out path")
    path = ncgen.offset_path(part, pr.r)                  # tool centre outside the board
    tab_top = -(T - 0.15)                                 # 0.15 tabs, 4 of them by arc length
    per = sum(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(path, path[1:] + path[:1]))
    pr.loop_arc(path, T + 0.02, 0.17, 100, 20, tab_top, [per * (k + 0.5) / 4 for k in range(4)], 0.25 + pr.r)
    pr.allow.append((box(0, 0, W + 4, L + 4).difference(part), -(T + 0.02)))   # the kerf outside the board may go through
    pr.floor = -(T + 0.03)
    ring = LineString(path + path[:1])                    # the audit must SEE the cut go through, tabs excepted
    tabs = [ring.interpolate(per * (k + 0.5) / 4) for k in range(4)]
    must = part.buffer(0.02, join_style=2).difference(part.buffer(0.005, join_style=2))
    pr.must.append((must.difference(unary_union([t.buffer(0.25 + pr.r + 0.05) for t in tabs])), -T + 0.004))
    ctx.progress(70, "audit + write")
    rep = joinery.finish(pr, ctx.out_dir)                 # independent heightfield audit, then the file is written in the job folder
    return {"file": pr.fname, "audit": rep}
