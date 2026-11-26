"""The STRENGTH LIGHT (plan 7a FEM, R2-1): a wood part as a beam under Joe's 225 lbf (BIFMA) load, solved with the gmsh + CalculiX
that ship with FreeCAD 1.1 (run as separate programs, hidden, no FreeCAD window and no Qt).

The check (one part): the part rests on its two ends along its GRAIN (the end faces cannot move down; one end is held along the
grain, both ends sideways), and the load presses down on a 4 in patch in the middle of its top face. Wood is taken as an isotropic
solid with its along-grain stiffness (E) - right for bending along the grain, which is how furniture rails, stretchers and shelves fail.
  stress   the largest bending stress (along the grain) away from the supports, against the species' rupture strength (MOR)
  sag      the largest downward movement, against span / 240 (green) and span / 120 (yellow)
  light    green: safety factor >= 4 and sag <= span/240; red: safety factor < 2 or sag > span/120; yellow in between
Values: USDA Wood Handbook, clear wood at 12 % MC (shopdata/materials.json). Knots and joints weaken real wood - hence a factor of 4.
Every run keeps its folder (mesh, CalculiX input and output) so it can be checked by hand."""
import json
import os
import re
import subprocess
import tempfile
import time

import numpy as np

BIN = os.environ.get("COZY_FEM_BIN", r"C:\Program Files\FreeCAD 1.1\bin")
NOWIN = 0x08000000 if os.name == "nt" else 0
MM = 25.4
LBF_N = 4.4482216152605
SF_GREEN, SF_RED = 4.0, 2.0
SAG_GREEN, SAG_RED = 240.0, 120.0


def _run(args, cwd, timeout=900):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)
    if r.returncode:
        raise RuntimeError(f"{os.path.basename(args[0])} failed ({r.returncode}): {(r.stdout + r.stderr)[-800:]}")
    return r


def _read_inp(path):
    """gmsh INP -> nodes {id: (x, y, z)} and the second-order tetrahedra (C3D10) [[id, n1..n10], ...]"""
    txt = open(path).read()
    nodes = {}
    blk = re.search(r"\*NODE[^\n]*\n(.*?)(?=\n\*)", txt, re.S | re.I)
    if not blk:
        raise RuntimeError("gmsh wrote no nodes")
    for line in blk.group(1).splitlines():
        p = line.split(",")
        if len(p) >= 4:
            nodes[int(p[0])] = (float(p[1]), float(p[2]), float(p[3]))
    elems = []
    for part in re.split(r"(?=\*ELEMENT)", txt, flags=re.I):
        if not re.match(r"\*ELEMENT,\s*type=C3D10", part, re.I):
            continue
        nums = [int(x) for x in re.findall(r"-?\d+", part.split("\n", 1)[1].split("*", 1)[0])]
        elems += [nums[i:i + 11] for i in range(0, len(nums) - 10, 11)]
    if not elems:
        raise RuntimeError("gmsh wrote no solid (C3D10) elements")
    return nodes, elems


def _frd_stress(path):
    """CalculiX .frd (ASCII): the nodal STRESS block -> {node: (sxx, syy, szz, sxy, syz, szx)} (fixed-width columns: values can touch)"""
    out, inside = {}, False
    with open(path) as f:
        for line in f:
            if line.startswith(" -4") and "STRESS" in line:
                inside = True
                continue
            if inside:
                if line.startswith(" -3"):
                    break
                if line.startswith(" -1"):
                    node = int(line[3:13])
                    out[node] = tuple(float(line[13 + 12 * i:25 + 12 * i]) for i in range(6))
    return out


def beam_check(shape_in, grain, species, load_lbf=225.0, patch_in=4.0, work=None, name="part"):
    """shape_in: a FreeCAD solid in INCHES with Z up; grain: 'x' or 'y' (the span direction); species: a materials.json entry"""
    import FreeCAD  # noqa: F401  (the caller loaded FreeCAD through cozy.fc)
    t0 = time.time()
    a = {"x": 0, "y": 1}.get(grain)
    if a is None:
        raise ValueError(f"grain {grain!r}: the strength check spans a part along x or y (a part lying flat)")
    E, MOR = float(species["E_gpa"]) * 1000.0, float(species["MOR_mpa"])
    work = work or tempfile.mkdtemp(prefix="cozy_fem_")
    os.makedirs(work, exist_ok=True)
    s = shape_in.copy()
    s.scale(MM)
    s.exportStep(os.path.join(work, "part.step"))
    bb = s.BoundBox
    lo, hi = [bb.XMin, bb.YMin, bb.ZMin], [bb.XMax, bb.YMax, bb.ZMax]
    span = hi[a] - lo[a]
    thick = hi[2] - lo[2]
    width = hi[1 - a] - lo[1 - a]
    clmax = max(2.0, min(thick / 3.0, width / 4.0, span / 40.0))
    _run([os.path.join(BIN, "gmsh.exe"), "part.step", "-3", "-order", "2", "-clmax", f"{clmax:.3f}", "-format", "inp", "-o", "mesh.inp"], work)
    nodes, elems = _read_inp(os.path.join(work, "mesh.inp"))
    used = sorted({n for e in elems for n in e[1:]})
    N = np.array([nodes[k] for k in used])
    ids = np.array(used)
    tol = max(1e-3, 1e-4 * span)
    end0, end1 = ids[N[:, a] < lo[a] + tol], ids[N[:, a] > hi[a] - tol]
    # held along the grain only on one end's BOTTOM edge: the end can still turn about it, like a board resting on a support
    pin = ids[(N[:, a] < lo[a] + tol) & (N[:, 2] < lo[2] + tol)]
    mid = (lo[a] + hi[a]) / 2
    half = patch_in * MM / 2
    top = ids[(N[:, 2] > hi[2] - tol) & (np.abs(N[:, a] - mid) <= half)]
    if not len(end0) or not len(end1) or not len(top):
        raise RuntimeError(f"{name}: the ends or the top patch have no nodes (is the part lying flat, spanning along {grain}?)")
    F = load_lbf * LBF_N
    axial, side = a + 1, (1 - a) + 1                                   # CalculiX dof numbers 1..3
    with open(os.path.join(work, "job.inp"), "w") as f:
        f.write("*NODE\n" + "".join(f"{k},{nodes[k][0]:.9g},{nodes[k][1]:.9g},{nodes[k][2]:.9g}\n" for k in used))
        f.write("*ELEMENT, TYPE=C3D10, ELSET=EALL\n" + "".join(",".join(map(str, e)) + "\n" for e in elems))
        for nm, ns in (("END0", end0), ("END1", end1), ("PIN", pin), ("NOUT", ids)):
            f.write(f"*NSET, NSET={nm}\n" + "".join(f"{k},\n" for k in ns))
        f.write(f"*MATERIAL, NAME=WOOD\n*ELASTIC\n{E:.6g},0.3\n*SOLID SECTION, ELSET=EALL, MATERIAL=WOOD\n")
        f.write(f"*STEP\n*STATIC\n*BOUNDARY\nEND0,3,3,0.0\nEND1,3,3,0.0\nPIN,{axial},{axial},0.0\nEND0,{side},{side},0.0\nEND1,{side},{side},0.0\n")
        f.write("*CLOAD\n" + "".join(f"{k},3,{-F / len(top):.9g}\n" for k in top))
        f.write("*NODE PRINT, NSET=NOUT\nU\n*EL FILE\nS\n*END STEP\n")
    _run([os.path.join(BIN, "ccx.exe"), "job"], work)
    dat = open(os.path.join(work, "job.dat")).read()
    U = re.search(r"displacements \(vx,vy,vz\)[^\n]*\n\n(.*?)(?:\n\n|\Z)", dat, re.S)
    nodal = _frd_stress(os.path.join(work, "job.frd"))
    if not U or not nodal:
        raise RuntimeError(f"{name}: CalculiX wrote no results (see {work})")
    uz = np.array([float(l.split()[3]) for l in U.group(1).strip().splitlines()])
    sag = float(-uz.min()) if len(uz) else 0.0
    # bending stress along the grain at the NODES (CalculiX extrapolates to the surface, where bending peaks; the integration points
    # inside the elements read about 8 % low), away from the supports (a support corner is a point load in a model, not in the shop)
    pos = dict(zip(used, N))
    sig = [abs(v[a]) for k, v in nodal.items() if k in pos and abs(pos[k][a] - mid) < 0.45 * span]
    smax = max(sig) if sig else 0.0
    sf = MOR / smax if smax > 0 else float("inf")
    span_in, sag_in = span / MM, sag / MM
    green = sf >= SF_GREEN and sag_in <= span_in / SAG_GREEN
    red = sf < SF_RED or sag_in > span_in / SAG_RED
    light = "green" if green else "red" if red else "yellow"
    why = (f"{load_lbf:g} lbf on a {patch_in:g} in patch mid-span, resting on its ends {span_in:.2f} in apart: bending stress "
           f"{smax:.1f} MPa vs {MOR:g} MPa rupture ({species.get('name', '')}) = safety factor {sf:.1f}; sag {sag_in:.3f} in "
           f"(limit span/{SAG_GREEN:g} = {span_in / SAG_GREEN:.3f} in)")
    out = dict(part=name, light=light, why=why, load_lbf=load_lbf, span_in=round(span_in, 4), stress_mpa=round(smax, 3), mor_mpa=MOR,
               safety_factor=round(sf, 2), sag_in=round(sag_in, 5), sag_limit_in=round(span_in / SAG_GREEN, 5), nodes=len(used),
               elements=len(elems), seconds=round(time.time() - t0, 1), folder=work)
    with open(os.path.join(work, "strength.json"), "w") as f:
        json.dump(out, f, indent=1)
    return out
