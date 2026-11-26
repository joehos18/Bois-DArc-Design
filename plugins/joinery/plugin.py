"""Joinery CAM plugin. inputs: job (title), programs: [
  {kind: "flat", fname, title, name, box, cuts, up, uv: [u_ax, v_ax, u_flip, v_flip], tool, datum, setup, runs, step, feed, plunge},
  {kind: "leaf_tenon", fname, title, W, t, tw, tt, tl, runs, feeds [[f, p] x3], step, tool}]
Every program is audited (ncgen heightfield: gouge 0, uncut 0, flute reach) before it is written; a FAIL is reported, never hidden."""
from cozy.public import joinery as J, ncgen


def run(ctx):
    I = ctx.inputs
    ncgen.JOB = I["job"]
    out = []
    for k, p in enumerate(I["programs"]):
        ctx.progress(100.0 * k / max(1, len(I["programs"])), p["fname"])
        if p["kind"] == "flat":
            pr, dims, fc = J.flat_part(p["fname"], p["title"], p["box"], p["cuts"], p["up"], *p["uv"], p["tool"], p["datum"], p["setup"], p["runs"],
                                       name=p.get("name", "part"), step=p.get("step", J.STEP), feed=p.get("feed", J.FEED), plunge=p.get("plunge", J.PLUNGE))
            if not fc:
                raise ValueError(f"{p['fname']}: no cuts open onto {p['up']} of {p.get('name')}")
            pockets = [dict(rect=[round(v, 4) for v in r], depth=round(d, 4), why=w) for r, d, w in fc]
        else:
            pr = J.leaf_tenon(p["fname"], p["title"], p["W"], p["t"], p["tw"], p["tt"], p["tl"], p["runs"],
                              feeds=tuple(tuple(f) for f in p.get("feeds", ((70, 15), (70, 15), (60, 15)))), step=p.get("step", 0.25), tool=p.get("tool", 1))
            pockets = []
        rep = J.finish(pr, ctx.out_dir)
        out.append(dict(file=p["fname"], audit=rep, pockets=pockets))
        ctx.log(("PASS " if rep["pass"] else "FAIL ") + p["fname"])
    return dict(programs=out, all_pass=all(o["audit"]["pass"] for o in out))
