"""Interactive 3D Structural FEA Study (`cozy.fea_study`) powered by Gmsh + CalculiX (`ccx`).

Runs 100 % out-of-process with `CREATE_NO_WINDOW` (preserving clean permissive Rust licensing while giving
Bois D'Arc Design a real C3D10 10-node quadratic tetrahedral solver):
  - Reads STEP geometry exported directly from SolidCraft (`solidcore-step`, mm).
  - Supports USDA Wood Handbook orthotropic wood species (`pine`, `syp`, `poplar`, `red_oak`, `white_oak`,
    `walnut`, `maple`, `cherry`, `baltic_birch_plywood`) aligned along the chosen grain axis (`x`, `y`, `z`),
    plus `a36_steel`, `aluminum_6061`, `petg`, and `pla`.
  - Supports picked face constraints (`fixed`, `pinned`, `roller`) or shop presets (`ends`, `cantilever_x0`,
    `cantilever_x1`, `bottom`) and picked face / mid-span patch loads (`force_lbf`, `distributed_lbf`, `gravity`).
  - Returns the outer boundary surface mesh + per-vertex 3D displacement vectors, Von Mises stress, safety factor,
    and shop fraction-formatted sag (`3/64 in`, `1/16 in`, etc.) for live GPU viewport rendering."""
import json
import math
import os
import re
import subprocess
import tempfile
import time
from collections import Counter

import numpy as np

from . import fem
from .units import frac, parse as parse_in

MM = 25.4
LBF_N = 4.4482216152605
MPA_PSI = 145.0377377

EXTRA_MATERIALS = {
    "baltic_birch_plywood": {
        "name": "Baltic birch plywood (13-ply)",
        "kind": "wood_ply",
        "E_gpa": 9.8,
        "MOR_mpa": 68.0,
        "nu": 0.30,
        "density_kg_m3": 680.0,
    },
    "a36_steel": {
        "name": "A36 Structural Steel",
        "kind": "isotropic",
        "E_gpa": 200.0,
        "MOR_mpa": 250.0,  # yield strength MPa
        "nu": 0.26,
        "density_kg_m3": 7850.0,
    },
    "aluminum_6061": {
        "name": "6061-T6 Aluminum",
        "kind": "isotropic",
        "E_gpa": 68.9,
        "MOR_mpa": 276.0,
        "nu": 0.33,
        "density_kg_m3": 2700.0,
    },
    "petg": {
        "name": "PETG (3D Printed Functional Shop Part)",
        "kind": "isotropic",
        "E_gpa": 2.1,
        "MOR_mpa": 45.0,
        "nu": 0.38,
        "density_kg_m3": 1270.0,
    },
    "pla": {
        "name": "PLA+ (3D Printed Prototype / Jig)",
        "kind": "isotropic",
        "E_gpa": 3.2,
        "MOR_mpa": 52.0,
        "nu": 0.36,
        "density_kg_m3": 1240.0,
    },
}


def available_materials(shop_root):
    """Return merged catalog of shop wood species + sheet goods, metals, and 3D-print polymers."""
    mats_file = os.path.join(shop_root, "materials.json")
    wood = json.load(open(mats_file, encoding="utf-8"))["materials"] if os.path.exists(mats_file) else {}
    out = {}
    for k, v in wood.items():
        rho = float(v.get("density_lb_ft3", 35.0)) * 16.018463
        out[k] = {
            "id": k,
            "name": v["name"],
            "kind": "orthotropic_wood",
            "E_gpa": float(v["E_gpa"]),
            "MOR_mpa": float(v["MOR_mpa"]),
            "nu": 0.35,
            "density_kg_m3": round(rho, 1),
        }
    for k, v in EXTRA_MATERIALS.items():
        out[k] = dict(v, id=k)
    return out


def frac_64(inches_val):
    """Format an inch measurement cleanly as a woodshop fraction to the nearest 1/64 in (never raw decimals in UI headlines)."""
    v = abs(float(inches_val))
    if v < 1.0 / 128.0:
        if v < 1e-5:
            return "0 in"
        # Express tiny engineering deflections as 1/128 or 1/256 fraction rather than decimal
        denom = 256 if v >= 1.0 / 512.0 else 1024
        num = max(1, int(round(v * denom)))
        while num % 2 == 0 and denom > 64:
            num //= 2
            denom //= 2
        return f"{num}/{denom} in"
    return f"{frac(round(v * 64.0) / 64.0)} in"


def _select_nodes_in_bbox(N, ids, bbox_mm, tol=1.5):
    x0, y0, z0, x1, y1, z1 = [float(c) for c in bbox_mm]
    lo_x, hi_x = min(x0, x1) - tol, max(x0, x1) + tol
    lo_y, hi_y = min(y0, y1) - tol, max(y0, y1) + tol
    lo_z, hi_z = min(z0, z1) - tol, max(z0, z1) + tol
    mask = (
        (N[:, 0] >= lo_x) & (N[:, 0] <= hi_x)
        & (N[:, 1] >= lo_y) & (N[:, 1] <= hi_y)
        & (N[:, 2] >= lo_z) & (N[:, 2] <= hi_z)
    )
    return ids[mask]


def _extract_boundary_faces(elems):
    """Extract outer boundary corner triangles (0-based into node id lookup) from C3D10 tetrahedra."""
    # CalculiX C3D10 corner nodes (1..4): outward-pointing corner triangles
    face_defs = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2))
    counts = Counter()
    oriented = {}
    for e in elems:
        c = (e[1], e[2], e[3], e[4])
        for i, j, k in face_defs:
            tri = (c[i], c[j], c[k])
            key = tuple(sorted(tri))
            counts[key] += 1
            oriented[key] = tri
    return [oriented[k] for k, cnt in counts.items() if cnt == 1]


def _parse_displacements(dat_path):
    """Parse CalculiX `.dat` nodal displacements -> {node_id: (ux, uy, uz)} in mm."""
    txt = open(dat_path, encoding="utf-8", errors="replace").read()
    blk = re.search(r"displacements \(vx,vy,vz\)[^\n]*\n\n(.*?)(?:\n\n|\Z)", txt, re.S)
    if not blk:
        return {}
    out = {}
    for line in blk.group(1).strip().splitlines():
        parts = line.split()
        if len(parts) >= 4:
            try:
                out[int(parts[0])] = (float(parts[1]), float(parts[2]), float(parts[3]))
            except ValueError:
                continue
    return out


def _von_mises(s):
    sxx, syy, szz, sxy, syz, szx = s
    return math.sqrt(max(
        0.0,
        0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2 + 6.0 * (sxy ** 2 + syz ** 2 + szx ** 2)),
    ))


def run_study(
    step_path,
    shop_root,
    material="walnut",
    grain="auto",
    support_preset="ends",
    constraints=None,
    load_lbf=225.0,
    load_kind="mid_patch",
    patch_in=4.0,
    loads=None,
    include_gravity=False,
    mesh_fineness="normal",
    work_dir=None,
):
    """Run a 3D static structural FEA study on `step_path` (mm STEP) via Gmsh + CalculiX (`CREATE_NO_WINDOW`)."""
    t0 = time.time()
    if not os.path.exists(step_path):
        raise FileNotFoundError(f"STEP file not found: {step_path}")

    catalog = available_materials(shop_root)
    mat_key = (material or "walnut").strip().lower()
    if mat_key not in catalog:
        raise ValueError(f"material `{material}`: choose one of {', '.join(sorted(catalog))}")
    mat = catalog[mat_key]

    work = work_dir or tempfile.mkdtemp(prefix="bd_fea_")
    os.makedirs(work, exist_ok=True)
    local_step = os.path.join(work, "study.step")
    if os.path.abspath(step_path) != os.path.abspath(local_step):
        with open(step_path, "rb") as src_f, open(local_step, "wb") as dst_f:
            dst_f.write(src_f.read())

    # Initial probe or direct meshing with Gmsh
    gmsh_exe = os.path.join(fem.BIN, "gmsh.exe")
    ccx_exe = os.path.join(fem.BIN, "ccx.exe")
    if not os.path.exists(gmsh_exe) or not os.path.exists(ccx_exe):
        raise FileNotFoundError(f"Gmsh / CalculiX binaries not found in {fem.BIN}")

    # First quick bounding check via coarse surface or direct clscale
    fineness_div = {"coarse": 24.0, "normal": 36.0, "fine": 52.0}.get(str(mesh_fineness).lower(), 36.0)
    # Use Gmsh characteristic length factor so small brackets and 8 ft tables both get ~3k-15k C3D10 elements (~3-6s solve)
    cl_factor = {"coarse": "0.18", "normal": "0.13", "fine": "0.08"}.get(str(mesh_fineness).lower(), "0.13")
    fem._run(
        [
            gmsh_exe, "study.step", "-3", "-order", "2",
            "-clscale", cl_factor,
            "-format", "inp", "-o", "mesh.inp",
        ],
        work,
        timeout=300,
    )
    nodes, elems = fem._read_inp(os.path.join(work, "mesh.inp"))
    used = sorted({n for e in elems for n in e[1:]})
    N = np.array([nodes[k] for k in used], dtype=np.float64)
    ids = np.array(used, dtype=np.int64)

    lo = N.min(axis=0)
    hi = N.max(axis=0)
    ext = hi - lo
    span_ax = {"x": 0, "y": 1, "z": 2}.get(str(grain).lower())
    if span_ax is None:
        span_ax = int(np.argmax(ext[:2])) if max(ext[0], ext[1]) > 1e-3 else int(np.argmax(ext))
    other_horiz = 1 - span_ax if span_ax in (0, 1) else 0
    span_mm = float(ext[span_ax])
    tol = max(1.0, 0.015 * min( float(ext.max()), max(float(ext.min()), 2.0) ))

    # Build boundary conditions
    bcs = []  # list of (nset_name, node_array, dofs_tuple)
    explicit_constraints = list(constraints or [])
    if explicit_constraints:
        for idx, c in enumerate(explicit_constraints):
            bb = c.get("bbox_mm")
            if not bb or len(bb) != 6:
                continue
            c_nodes = _select_nodes_in_bbox(N, ids, bb, tol=max(tol, 2.0))
            if len(c_nodes) == 0:
                continue
            ckind = str(c.get("kind") or "fixed").lower()
            dofs = (1, 2, 3) if ckind in ("fixed", "pinned") else (3,)
            bcs.append((f"BC{idx + 1}", c_nodes, dofs))

    if not bcs:
        preset = str(support_preset or "ends").lower()
        if preset in ("cantilever", "cantilever_left", "cantilever_x0"):
            end0 = ids[N[:, span_ax] <= lo[span_ax] + tol]
            bcs.append(("FIX_END0", end0, (1, 2, 3)))
        elif preset in ("cantilever_right", "cantilever_x1"):
            end1 = ids[N[:, span_ax] >= hi[span_ax] - tol]
            bcs.append(("FIX_END1", end1, (1, 2, 3)))
        elif preset == "bottom":
            bot = ids[N[:, 2] <= lo[2] + tol]
            bcs.append(("FIX_BOT", bot, (1, 2, 3)))
        else:
            # Simply-supported furniture rail / shelf / tabletop resting on its two ends
            end0 = ids[N[:, span_ax] <= lo[span_ax] + tol]
            end1 = ids[N[:, span_ax] >= hi[span_ax] - tol]
            # the pin along the span: ONE row of nodes, the end's bottom edge. (11-25: it was a strip a fifth of the thickness tall -
            # two rows on a normal mesh, which held the end from turning: a clamp. Sag read 17 in 100 small, stress 3.8 x too high.)
            pin = ids[(N[:, span_ax] <= lo[span_ax] + tol) & (N[:, 2] <= lo[2] + tol)]
            if len(pin) == 0:
                pin = end0[:max(1, len(end0) // 2)]
            axial_dof = span_ax + 1
            side_dof = other_horiz + 1
            bcs.append(("SUP_END0", end0, (3, side_dof)))
            bcs.append(("SUP_END1", end1, (3, side_dof)))
            bcs.append(("SUP_PIN", pin, (axial_dof,)))

    if any(len(ns) == 0 for _, ns, _ in bcs):
        raise RuntimeError("Selected support faces matched 0 mesh nodes — pick a face or choose Ends / Cantilever support")

    # Build loads
    cload_lines = []
    total_force_lbf = 0.0
    explicit_loads = list(loads or [])
    if explicit_loads:
        for l_item in explicit_loads:
            f_lbf = float(parse_in(l_item.get("force_lbf", load_lbf))) if isinstance(l_item.get("force_lbf"), str) else float(l_item.get("force_lbf", load_lbf))
            total_force_lbf += abs(f_lbf)
            dvec = l_item.get("direction") or [0.0, 0.0, -1.0]
            dn = math.sqrt(sum(float(x) ** 2 for x in dvec)) or 1.0
            dunit = [float(x) / dn for x in dvec]
            bb = l_item.get("bbox_mm")
            if bb and len(bb) == 6:
                lnodes = _select_nodes_in_bbox(N, ids, bb, tol=max(tol, 2.0))
            else:
                lnodes = ids[N[:, 2] >= hi[2] - tol]
            if len(lnodes) == 0:
                continue
            per_node_n = (f_lbf * LBF_N) / len(lnodes)
            for nid in lnodes:
                for dof_i in range(3):
                    val = per_node_n * dunit[dof_i]
                    if abs(val) > 1e-9:
                        cload_lines.append(f"{int(nid)},{dof_i + 1},{val:.9g}\n")
    else:
        f_lbf = float(parse_in(load_lbf)) if isinstance(load_lbf, str) else float(load_lbf)
        total_force_lbf = abs(f_lbf)
        lkind = str(load_kind or "mid_patch").lower()
        if lkind in ("distributed", "uniform_top", "shelf_uniform"):
            top = ids[N[:, 2] >= hi[2] - tol]
        elif lkind in ("tip", "end_tip"):
            top = ids[(N[:, 2] >= hi[2] - tol) & (N[:, span_ax] >= hi[span_ax] - max(patch_in * MM, 2.0 * tol))]
        else:
            mid = 0.5 * (lo[span_ax] + hi[span_ax])
            half = max(0.5 * float(parse_in(patch_in)) * MM, 2.0 * tol)
            top = ids[(N[:, 2] >= hi[2] - tol) & (np.abs(N[:, span_ax] - mid) <= half)]
            if len(top) == 0:
                top = ids[N[:, 2] >= hi[2] - tol]
        if len(top) == 0:
            raise RuntimeError("Load region matched 0 top-surface nodes")
        per_n = -(f_lbf * LBF_N) / len(top)
        for nid in top:
            cload_lines.append(f"{int(nid)},3,{per_n:.9g}\n")

    # Material card (orthotropic wood along grain axis vs isotropic)
    E_mpa = mat["E_gpa"] * 1000.0
    MOR = mat["MOR_mpa"]
    rho_tonne_mm3 = mat["density_kg_m3"] * 1e-12  # kg/m^3 -> tonne/mm^3 (consistent with mm, N, MPa)
    mat_block = []
    sec_orient = ""
    if mat["kind"] == "orthotropic_wood":
        # Local axis 1 = grain direction, axis 2 = radial/across, axis 3 = tangential/thickness
        if span_ax == 0:
            ori_a, ori_b = "1.,0.,0.", "0.,1.,0."
        elif span_ax == 1:
            ori_a, ori_b = "0.,1.,0.", "-1.,0.,0."
        else:
            ori_a, ori_b = "0.,0.,1.", "1.,0.,0."
        mat_block.append(f"*ORIENTATION, NAME=WOODGRAIN\n{ori_a},{ori_b}\n")
        e1 = E_mpa
        e2 = 0.10 * e1
        e3 = 0.055 * e1
        nu12, nu13, nu23 = 0.37, 0.42, 0.47
        g12, g13, g23 = 0.075 * e1, 0.065 * e1, 0.018 * e1
        mat_block.append(
            f"*MATERIAL, NAME=MAT1\n"
            f"*DENSITY\n{rho_tonne_mm3:.6e}\n"
            f"*ELASTIC, TYPE=ENGINEERING CONSTANTS\n"
            f"{e1:.6g},{e2:.6g},{e3:.6g},{nu12},{nu13},{nu23},{g12:.6g},{g13:.6g}\n"
            f"{g23:.6g}\n"
        )
        sec_orient = ", ORIENTATION=WOODGRAIN"
    else:
        mat_block.append(
            f"*MATERIAL, NAME=MAT1\n"
            f"*DENSITY\n{rho_tonne_mm3:.6e}\n"
            f"*ELASTIC\n{E_mpa:.6g},{mat['nu']}\n"
        )

    inp_path = os.path.join(work, "job.inp")
    with open(inp_path, "w", encoding="utf-8") as f:
        f.write("*NODE\n" + "".join(f"{k},{nodes[k][0]:.9g},{nodes[k][1]:.9g},{nodes[k][2]:.9g}\n" for k in used))
        f.write("*ELEMENT, TYPE=C3D10, ELSET=EALL\n" + "".join(",".join(map(str, e)) + "\n" for e in elems))
        f.write("*NSET, NSET=NOUT\n" + "".join(f"{int(k)},\n" for k in ids))
        for nm, ns, _ in bcs:
            f.write(f"*NSET, NSET={nm}\n" + "".join(f"{int(k)},\n" for k in ns))
        f.write("".join(mat_block))
        f.write(f"*SOLID SECTION, ELSET=EALL, MATERIAL=MAT1{sec_orient}\n")
        f.write("*STEP\n*STATIC\n*BOUNDARY\n")
        for nm, _, dofs in bcs:
            for d in dofs:
                f.write(f"{nm},{d},{d},0.0\n")
        if cload_lines:
            f.write("*CLOAD\n" + "".join(cload_lines))
        if include_gravity:
            f.write("*DLOAD\nEALL,GRAV,9806.65,0.,0.,-1.\n")
        f.write("*NODE PRINT, NSET=NOUT\nU\n*EL FILE\nS\n*END STEP\n")

    fem._run([ccx_exe, "job"], work, timeout=600)

    disp_map = _parse_displacements(os.path.join(work, "job.dat"))
    stress_map = fem._frd_stress(os.path.join(work, "job.frd"))
    if not disp_map or not stress_map:
        raise RuntimeError(f"CalculiX wrote incomplete results in {work}")

    # Evaluate peak sag & away-from-support peak stress
    bc_node_set = {int(nid) for _, ns, _ in bcs for nid in ns}
    u_mags = []
    uz_vals = []
    vm_away = []
    vm_all = {}
    for nid in used:
        ux, uy, uz = disp_map.get(nid, (0.0, 0.0, 0.0))
        u_mags.append(math.sqrt(ux * ux + uy * uy + uz * uz))
        uz_vals.append(uz)
        st6 = stress_map.get(nid, (0.0,) * 6)
        vm = _von_mises(st6)
        vm_all[nid] = vm
        # Ignore support singularity ring within 5 % of span when judging wood MOR safety factor
        if nid not in bc_node_set:
            vm_away.append(vm)

    max_disp_mm = max(u_mags) if u_mags else 0.0
    max_sag_mm = max(0.0, -min(uz_vals)) if uz_vals else 0.0
    peak_deflection_in = max(max_disp_mm, max_sag_mm) / MM
    smax_mpa = max(vm_away) if vm_away else (max(vm_all.values()) if vm_all else 0.0)
    sf = MOR / smax_mpa if smax_mpa > 1e-6 else 99.9
    span_in = span_mm / MM
    sag_limit_in = span_in / 240.0

    green = (sf >= 4.0) and (peak_deflection_in <= sag_limit_in + 1e-6)
    red = (sf < 2.0) or (peak_deflection_in > span_in / 120.0)
    light = "green" if green else ("red" if red else "yellow")

    # Extract outer boundary surface mesh for live DX12 GPU viewport overlay
    b_tris = _extract_boundary_faces(elems)
    surf_nodes = sorted({nid for tri in b_tris for nid in tri})
    nid_to_idx = {nid: i for i, nid in enumerate(surf_nodes)}

    positions_mm = [[round(nodes[nid][0], 4), round(nodes[nid][1], 4), round(nodes[nid][2], 4)] for nid in surf_nodes]
    displacements_mm = [
        [round(disp_map.get(nid, (0.0, 0.0, 0.0))[0], 5),
         round(disp_map.get(nid, (0.0, 0.0, 0.0))[1], 5),
         round(disp_map.get(nid, (0.0, 0.0, 0.0))[2], 5)]
        for nid in surf_nodes
    ]
    stress_mpa_arr = [round(vm_all.get(nid, 0.0), 3) for nid in surf_nodes]
    sf_arr = [round(min(99.0, MOR / max(vm_all.get(nid, 0.0), 1e-4)), 2) for nid in surf_nodes]
    tri_indices = [[nid_to_idx[a], nid_to_idx[b], nid_to_idx[c]] for a, b, c in b_tris]

    # Auto deformation scale so peak visual deflection equals ~8 % of longest span at 1.0 slider
    auto_scale = round(min(250.0, max(1.0, (0.08 * span_mm) / max(max_disp_mm, 1e-4))), 1)

    sag_frac = frac_64(peak_deflection_in)
    limit_frac = frac_64(sag_limit_in)
    why = (
        f"{mat['name']} ({'along ' + 'XYZ'[span_ax] + ' grain' if mat['kind'] == 'orthotropic_wood' else 'isotropic'}), "
        f"{total_force_lbf:g} lbf load over {frac_64(span_in)} span: max sag {sag_frac} (limit L/240 = {limit_frac}), "
        f"peak stress {smax_mpa * MPA_PSI:,.0f} psi vs {MOR * MPA_PSI:,.0f} psi strength -> Safety Factor {min(sf, 99.9):.1f}x"
    )

    return {
        "light": light,
        "why": why,
        "material": mat["name"],
        "material_id": mat_key,
        "grain_axis": "XYZ"[span_ax],
        "load_lbf": round(total_force_lbf, 2),
        "include_gravity": bool(include_gravity),
        "span_frac": frac_64(span_in),
        "sag_frac": sag_frac,
        "sag_limit_frac": limit_frac,
        "sag_in": round(peak_deflection_in, 5),
        "sag_limit_in": round(sag_limit_in, 5),
        "max_stress_mpa": round(smax_mpa, 3),
        "max_stress_psi": round(smax_mpa * MPA_PSI, 1),
        "allowable_mpa": round(MOR, 2),
        "allowable_psi": round(MOR * MPA_PSI, 1),
        "safety_factor": round(min(sf, 99.9), 2),
        "nodes": len(used),
        "elements": len(elems),
        "surface_triangles": len(tri_indices),
        "seconds": round(time.time() - t0, 2),
        "auto_deform_scale": auto_scale,
        "mesh": {
            "positions_mm": positions_mm,
            "displacements_mm": displacements_mm,
            "von_mises_mpa": stress_mpa_arr,
            "safety_factor": sf_arr,
            "triangles": tri_indices,
        },
    }
