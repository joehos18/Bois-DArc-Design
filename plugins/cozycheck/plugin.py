"""CozyCheck plugin: inputs: jobs [CozyCheck job dicts without 'out'] -> every report lands in this run's folder.
No program can be published without pass_all."""
import os
import sys

COZYCHECK = os.environ.get("COZYCHECK_DIR", r"/path/to/workspace\Claude\cozycheck")


def run(ctx):
    from cozy.cam import cozycheck_m4 as cozycheck
    reps = []
    jobs = ctx.inputs["jobs"]
    for k, job in enumerate(jobs):
        ctx.progress(100.0 * k / len(jobs), job["name"])
        job = dict(job, out=ctx.path(job.get("slug", f"job{k + 1}")))
        rep = cozycheck.run_job(job)
        reps.append(dict(name=job["name"], out=job["out"], pass_all=rep["pass_all"], masso_est_h=rep["masso_est_h"],
                         programs=[dict(program=p["program"], tool=p["tool"], pass_=p["pass_"], fails=p["fails"], masso_est_min=p["masso_est_min"],
                                        programmed_min=p["programmed_min"], max_load_in2=p.get("max_load_in2"), lowest_cut_z=p.get("lowest_cut_z"))
                                   for p in rep["programs"]]))
    return dict(jobs=reps, pass_all=all(r["pass_all"] for r in reps))
