"""Rotary plugin: runs the T1B cabriole-leg generator (copied here with its STL) into this job's folder.
inputs: date (MM-DD-YYYY, optional). Returns the programs + the generator's own gouge check (rough + finish)."""
import os


def run(ctx):
    os.environ["COZY_ROTARY_OUT"] = ctx.out_dir
    if ctx.inputs.get("date"):
        os.environ["COZY_DATE"] = ctx.inputs["date"]
    ctx.progress(2, "sampling the leg surface")
    import leg_rotary_cam as L
    rep = {}
    ctx.progress(20, "rough")
    pr, _ = L.rough(); p = os.path.join(ctx.out_dir, pr.name + ".nc"); open(p, "w", newline="\n").write(pr.done()); rep["rough"] = L.check(p, pr.r, False)
    ctx.progress(60, "finish")
    pf = L.finish(); p2 = os.path.join(ctx.out_dir, pf.name + ".nc"); open(p2, "w", newline="\n").write(pf.done()); rep["finish"] = L.check(p2, pf.r, True)
    return dict(files=[os.path.basename(p), os.path.basename(p2)], check=rep, pass_=rep["rough"]["gouge"] == 0 and rep["finish"]["gouge"] == 0)
