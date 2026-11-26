"""The BODY ROUTE (10-22): SolidCraft parts the named importer does not read go to CAM as their EXACT SolidCraft body.

The named route (importer.py) rebuilds a part from boxes, named box / round cuts, tenons and raised-field lofts, so CAM knows what
every cut is. A part whose history holds anything else - a sketch extrude (a spline leg), a fillet, a Combine cut by another body,
a split, a mirror, a relief - is read here instead:

  classify(d)      every body's history (splits and mirrors inherit their source's), and its route: "named" when every feature
                   that shaped it is in the named grammar, else "body" with the features that sent it there
  evaluate(...)    SolidCraft's eval of the design AND, in the same load (solidcraft-cli eval --then), the body analysis of every
                   part (cozy.mfg.native_body, crates/cam/src/body.rs): what each side of the part sees, the gaps only an end or an
                   edge reaches, leftovers no side reaches, the depth maps of curved regions, and each part's STEP
  definition(...)  a body-route part as a definition: its stock box, shop data and the analysis it was cut from - the CAM is the
                   analysis (cozy/cam/body_jobs.py), never an approximation of it
  prove(...)       the analysed mesh against SolidCraft's own numbers for the body (box + volume)

Nothing is approximated silently: the Send report (proof[part]) says which route each part took and why; material no setup reaches
is listed with its volume (hand work), never dropped."""
import hashlib
import json
import os

from . import META_KEY

MM = 25.4
TOL_MM = 0.01                # the body's tessellation for CAM: 0.0004 in chord
GRID_MM = 0.5                # the dexel grid for gaps (a domino slot is 12.6 mm wide)
MAP_SPACING_MM = 0.254       # depth maps on the relief CAM's 0.01 in grid
MAP_MARGIN_MM = 12.7         # 1/2 in round the curved region: the 1/2 in rough bit's reach
SCHEMA = 2                   # 2: curved_deepest_mm per side
NAMED_TYPES = ("box", "cylinder", "loft")
QUIET = ("sketch", "construction_plane", "construction_axis", "construction_point", "body_transfer")


def _list(v):
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _display(d):
    return {f.get("component") for f in d.get("features", []) if f.get("type") == "mesh_import" and str(f.get("name", "")).startswith("relief ")}


def _skin_feature(f, skins):
    """a mesh import (or its Scale Mesh copy) that only makes carved skins (Sawyer's L14 #160, 10-23): the carving, not a part"""
    made = _list(f.get("body_names"))
    return f.get("type") == "mesh_import" and bool(made) and all(b in skins for b in made)


def history(d, touched=None):
    """-> (hist, tools): hist = body name -> the features (dicts) that shaped it, in order; tools = bodies used as Combine tools.
    touched (a dict, filled): feature id -> the bodies it shaped or made"""
    display = _display(d)
    from . import carved
    skins = carved.skin_names(d)
    hist, tools, copies = {}, set(), {}
    touched = {} if touched is None else touched

    def touch(bs, f):
        for b in bs:
            hist.setdefault(b, []).append(f)
            touched.setdefault(f.get("id"), set()).add(b)

    for f in d.get("features", []):
        if f.get("suppressed"):
            continue
        t = f.get("type")
        if t in QUIET or (t == "mesh_import" and f.get("component") in display) or (skins and _skin_feature(f, skins)):
            continue
        if t == "remove" and skins and all(b in skins for b in _list(f.get("bodies"))):
            continue
        comp = str(f.get("name", "")).partition(":")[0]
        made = _list(f.get("body_names"))
        op = f.get("operation")
        if t in ("box", "cylinder", "loft", "extrude", "revolve", "sweep") or "operation" in f and t not in ("combine",):
            if op == "new_body":
                for b in made:
                    hist[b] = [f]
                    touched.setdefault(f.get("id"), set()).add(b)
            else:
                # the TARGETS are the bodies a cut / join shapes; participants may be ["*"] (any body the profile passes) - 10-23 #136:
                # the arched panel's two arch cuts (participants ["*"], targets ["panel"]) went to a body named "*", so the panel stayed
                # on the named route and its rebuild dropped the arch. A bare "*" with no targets: every body (the body route for all)
                ps, ts = _list(f.get("participants")), _list(f.get("targets"))
                bs = ts or [p for p in ps if p != "*"] or (list(hist) if "*" in ps else []) or ([comp] if comp and comp in hist else [])
                touch(bs, f)
        elif t == "combine":
            touch(_list(f.get("target")), f)
            tools.update(_list(f.get("tools")))
        elif t == "split":
            src = f.get("body")
            touch(_list(src), f)
            for b in made:
                hist[b] = list(hist.get(src, [])) if src else [f]
                touched.setdefault(f.get("id"), set()).add(b)
        elif t == "remove":
            for b in _list(f.get("bodies")):
                hist.pop(b, None)
        elif t in ("mirror", "pattern", "pattern_rect", "pattern_circular", "copy"):
            src = _list(f.get("bodies"))
            for i, b in enumerate(made):
                base = hist.get(src[i], []) if len(src) == len(made) else [g for s in src for g in hist.get(s, [])]
                copies[b] = src[i] if len(src) == len(made) else None
                hist[b] = list(base) + [f]
                touched.setdefault(f.get("id"), set()).add(b)
        else:
            hit = _list(f.get("body")) + _list(f.get("bodies")) + _list(f.get("target")) + _list(f.get("targets")) + _list(f.get("participants"))
            if hit:
                touch(hit, f)
            for b in made:
                hist[b] = hist.get(b, []) + [f]
                touched.setdefault(f.get("id"), set()).add(b)
            if not hit and not made:                         # a feature that names no body: it may have shaped any of them
                for b in hist:
                    hist[b].append(f)
                    touched.setdefault(f.get("id"), set()).add(b)
    # a mirrored / patterned copy of a Combine tool (the left chair's Dominos) is a tool body too
    grew = True
    while grew:
        grew = False
        for b, src in copies.items():
            if src in tools and b not in tools:
                tools.add(b)
                grew = True
    return hist, tools


def classify(d):
    """-> {body: dict(route="named"|"body", why=[the features the named importer does not read])}"""
    hist, _ = history(d)
    out = {}
    for b, fs in hist.items():
        why = [f"{f.get('name', '?')} ({f.get('type')}{' ' + f['operation'] if f.get('type') == 'box' and f.get('operation') not in ('new_body', 'cut', 'join') else ''})"
               for f in fs if f.get("type") not in NAMED_TYPES or (f.get("type") == "box" and f.get("operation") not in ("new_body", "cut", "join"))
               or (f.get("type") == "loft" and str(f.get("name", "")).partition(":")[2].startswith(("socket_", "tail_")))]
        out[b] = dict(route="body" if why else "named", why=why)
    # a part no feature names: a sketch extruded under SolidCraft's default body name, so the export carries no body_names or
    # targets to tie its features to it. The named importer has nothing to build it from; its exact body is the only reading
    # (10-23, Esme Lesson 3: Send of a hand-drawn board died on KeyError 'Body1')
    for b in _bodies_of(d):
        if b not in out:
            out[b] = dict(route="body", why=["no feature names it (drawn from a sketch)"])
    # Sawyer's L14 #160 (10-23): a carved part is its exact solid + its carved skin (cozy/sc/carved.py) - not an envelope to analyse
    from . import carved
    for b in carved.skin_names(d):
        out.pop(b, None)
    for part, c in carved.in_design(d).items():
        out[carved.solid_name(part, c)] = dict(route="carved", why=[carved.WHY])
    return out


def cli_has_body():
    """does this solidcraft-cli know the body route (eval --then + cozy.mfg.native_body)? (the usage text names --then)"""
    import subprocess
    from . import cli
    try:
        r = subprocess.run([cli.find()], capture_output=True, text=True, timeout=60, creationflags=cli.NO_WINDOW)
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return False
    return "--then" in (r.stderr or "") + (r.stdout or "")


def needs_body(export_path):
    """does any part of this export go the body route (so its eval must carry the analysis)?"""
    from . import importer
    return any(r["route"] == "body" for r in classify(importer.load(export_path)).values())


# ---------------------------------------------------------------------------------------------------- SolidCraft: eval + analysis
def art_dir(export_path):
    """the analysis, depth maps and STEPs of an export live beside it: <export stem>.body/"""
    return os.path.splitext(export_path)[0] + ".body"


def _bodies_of(d):
    """every component's body (the parts): name -> (component name, shop data or None)"""
    meta = (d.get("metadata") or {}).get(META_KEY) or {}
    cm = meta.get("components", {})
    comps = {c["id"]: c for c in d.get("components", [])}
    out = {}
    for f in d.get("features", []):
        if f.get("type") == "body_transfer" and not f.get("suppressed"):
            c = comps.get(f.get("to"))
            for b in f.get("bodies", []):
                if c is not None:
                    out[b] = (c["name"], cm.get(c["name"]))
    return out


def script(d, out_dir):
    """the --then script: every part with shop data gets the body analysis (its grain names the machine frame), depth maps of its
    curved regions from the top and the bottom, and its STEP"""
    cmds = []
    for b, (_, shop) in sorted(_bodies_of(d).items()):
        if shop is None:
            continue
        g = (shop.get("grain") or "").lower()
        p = {"body": b, "tol_mm": TOL_MM, "grid_mm": GRID_MM,
             "depths": [{"view": v, "spacing_mm": MAP_SPACING_MM, "margin_mm": MAP_MARGIN_MM, "region": "curved",
                         "file": os.path.join(out_dir, f"{_safe(b)}_{v}.f32").replace("\\", "/")} for v in ("top", "bottom")]}
        if g in ("x", "y", "z"):
            p["grain"] = g
        cmds.append({"command": "cozy.mfg.native_body", "params": p})
        cmds.append({"command": "file.export", "params": {"path": os.path.join(out_dir, f"{_safe(b)}.step").replace("\\", "/"),
                                                          "format": "step", "bodies": [b]}})
    return {"commands": cmds}


def _safe(n):
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in n)


def cli_id():
    """which solidcraft-cli made an analysis: its path, size and time. A new CLI can mesh a body differently (10-23 #136: the refined
    mesh) - an analysis the old one made is not reused (Sawyer's re-check found the arched panel still read through a stale cache)"""
    from . import cli
    try:
        p = cli.find()
        st = os.stat(p)
        return f"{os.path.normcase(p)}|{st.st_size}|{int(st.st_mtime)}"
    except (FileNotFoundError, OSError):
        return None


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def evaluate(export_path, eval_path=None, force=False):
    """SolidCraft's eval of the export + the body analysis of its parts, in ONE load of the design (the L10 chair takes minutes to
    load). Writes <export>.eval.json and <export>.body/analysis.json (+ depth maps, STEPs); reuses both while they belong to these
    export bytes. -> (eval dict, analysis dict)"""
    from . import cli, importer
    eval_path = eval_path or os.path.splitext(export_path)[0] + ".eval.json"
    d = importer.load(export_path)
    sha = _sha(export_path)
    od = art_dir(export_path)
    ap = os.path.join(od, "analysis.json")
    if not force and os.path.exists(ap) and os.path.exists(eval_path):
        with open(ap, encoding="utf-8") as f:
            an = json.load(f)
        if an.get("export_sha256") == sha and an.get("schema") == SCHEMA and an.get("cli") == cli_id():
            with open(eval_path, encoding="utf-8") as f:
                return json.load(f), an
    os.makedirs(od, exist_ok=True)
    sp = os.path.join(od, "then.json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(script(d, od), f, indent=1)
    raw = eval_path + ".raw"
    try:
        cli.run(["eval", export_path, "--json-out", raw, "--then", sp], cwd=os.path.dirname(os.path.abspath(export_path)), timeout=1800)
    except RuntimeError as e:
        if "--then" in str(e) or "usage" in str(e).lower():
            raise importer.ImportRefused(f"this solidcraft-cli ({cli.find()}) is older than the body route (it has no eval --then): install "
                                         f"the Bois D'Arc Design build with the body route, then Send again") from e
        raise
    with open(raw, encoding="utf-8") as f:
        ev = json.load(f)
    then = ev.pop("then", [])
    with open(eval_path, "w", encoding="utf-8") as f:
        json.dump(ev, f)
    os.remove(raw)
    parts = {}
    for c in then:
        if c.get("command") != "cozy.mfg.native_body":
            continue
        r = c.get("result")
        if r is None:
            continue
        for m in r.get("depths", []):                        # files by name: the folder moves into the project
            if m.get("file"):
                m["file"] = os.path.basename(m["file"])
        parts[r["body"]] = r
    errors = {}
    for c, req in zip(then, script(d, od)["commands"]):
        if c.get("error"):
            errors[req["params"].get("body") or req["params"].get("path")] = c["error"]
    an = dict(schema=SCHEMA, export_sha256=sha, cli=cli_id(), tol_mm=TOL_MM, grid_mm=GRID_MM, parts=parts, errors=errors,
              steps={b: f"{_safe(b)}.step" for b in parts if os.path.exists(os.path.join(od, f"{_safe(b)}.step"))})
    with open(ap, "w", encoding="utf-8") as f:
        json.dump(an, f)
    return ev, an


def load_analysis(export_path):
    ap = os.path.join(art_dir(export_path), "analysis.json")
    if not os.path.exists(ap):
        return None
    with open(ap, encoding="utf-8") as f:
        an = json.load(f)
    return an if an.get("export_sha256") == _sha(export_path) and an.get("schema") == SCHEMA else None


def copy_artifacts(src_export, dst_export):
    """the analysis folder goes with the export into the project"""
    import shutil
    s, t = art_dir(src_export), art_dir(dst_export)
    if os.path.isdir(s):
        if os.path.isdir(t):
            shutil.rmtree(t)
        shutil.copytree(s, t)


# ---------------------------------------------------------------------------------------------------- proof + definition
def prove(name, a, sc_body):
    """the analysed mesh is SolidCraft's body: its box within the tessellation tolerance + 1e-6 in, its volume within 1e-3 (a mesh
    at 0.01 mm chord against SolidCraft's own measure). -> proof dict (raises nothing: the caller refuses on ok=False)"""
    tol_in = a["tol_mm"] / MM
    mine = [v / MM for v in a["design_bbox_mm"]["min"] + a["design_bbox_mm"]["max"]]
    out = dict(route="body", volume_in3=round(a["mesh_volume_mm3"] / MM ** 3, 6), faces=a.get("faces"), tol_in=round(tol_in, 6),
               triangles=a.get("triangles"))
    if sc_body is None:
        out.update(ok=False, why_refused=f"SolidCraft reports no body {name}")
        return out
    theirs = [v / MM for v in sc_body["bbox"]["min"] + sc_body["bbox"]["max"]]
    db = max(abs(x - y) for x, y in zip(mine, theirs))
    sv = sc_body["volume_mm3"] / MM ** 3
    dv = abs(a["mesh_volume_mm3"] / MM ** 3 - sv) / max(sv, 1e-12)
    out.update(sc_volume_in3=round(sv, 6), bbox_err_in=float(f"{db:.2e}"), volume_rel_err=float(f"{dv:.2e}"), sc_faces=sc_body.get("faces"))
    ok = db <= tol_in + 1e-6 and dv <= 1e-3
    out["ok"] = ok
    if not ok:
        out["why_refused"] = f"{name}: the analysed mesh differs from SolidCraft's body (box {db:.2e} in, volume {dv:.2e})"
    return out


def summary(a):
    """what the part's CAM will do, in a line per side - the Send report"""
    def side(v):
        floors = [f for f in v["floors"] if f["depth_mm"] > 1e-4]
        bits = []
        if floors:
            bits.append(f"{len(floors)} floor(s) to {max(f['depth_mm'] for f in floors) / MM:.3f} in")
        if v["curved_area_mm2"] > 1.0:
            bits.append(f"3D {v['curved_area_mm2'] / MM ** 2:.1f} sq in")
        return ", ".join(bits) or "flat"
    out = dict(top=side(a["top"]), bottom=side(a["bottom"]),
               sides=[f"{s['view']}: pocket {s['area_mm2'] / MM ** 2:.2f} sq in, {s['depth_mm'] / MM:.3f} deep" for s in a["side_pockets"]],
               leftover_in3=round(sum(lo["volume_mm3"] for lo in a["leftovers"]) / MM ** 3, 4))
    if a["leftovers"]:
        out["leftovers"] = [f"{lo['volume_mm3'] / MM ** 3:.3f} in3 at x {lo['min'][0] / MM:.2f}..{lo['max'][0] / MM:.2f}, "
                            f"y {lo['min'][1] / MM:.2f}..{lo['max'][1] / MM:.2f}, z {lo['min'][2] / MM:.2f}..{lo['max'][2] / MM:.2f} "
                            f"(machine frame): {lo['why']}" for lo in a["leftovers"]]
    return out


def definition(name, a, shop, rel_dir, why, hints=None):
    """a body-route part as a definition. Its local frame is the design's axes with the box min at 0 (as every definition); the
    machine frame and the analysis travel with it for the CAM. hints: the part's named box cuts from its timeline (design inches) -
    carried as `body.hints` in the local frame, and the carving slot when the shop data names its seat (10-23 #142). They are only
    hints: CAM checks each against the exact body before it uses it. -> (definition, its box min in the design, inches)"""
    lo = [v / MM for v in a["design_bbox_mm"]["min"]]
    hi = [v / MM for v in a["design_bbox_mm"]["max"]]
    stock = [round(hi[i] - lo[i], 6) for i in range(3)]
    hs = [dict(h, corner=[round(h["corner"][i] - lo[i], 9) for i in range(3)], size=[round(v, 9) for v in h["size"]]) for h in hints or []]
    dd = dict(cutlist=shop.get("cutlist", name), stock=stock, cuts=[], adds=[], grain=shop.get("grain", ""),
              setup=shop.get("setup", "flat"), note=shop.get("note", ""), source=f"SolidCraft component {name} (exact body)", route="body",
              body=dict(name=name, dir=rel_dir, step=f"{_safe(name)}.step", origin_in=[round(v, 9) for v in lo], axes=a["axes"], shift_mm=a["shift_mm"],
                        machine_size_in=[round(v / MM, 6) for v in a["size_mm"]], why=why, summary=summary(a), hints=hs))
    rl = shop.get("relief")
    seat = next((h for h in hs if rl and h["name"] == rl.get("seat") and h["kind"] == "relief_seat"), None)
    if seat is not None:                       # the carving REPLACES its seat (as on a New Door panel): where it sits and how deep it goes
        (sx, sy, sz), (cw, depth, ch) = seat["corner"], seat["size"]
        dd["body"]["relief"] = dict(name=rl.get("name", "relief"), key=rl["key"], seat=rl["seat"], center=[sx + cw / 2, sz + ch / 2],
                                    size=[cw, ch], depth=depth, face_y=round(sy, 9), note=rl.get("note", ""))
    if shop.get("structural"):
        dd["structural"] = True
    return dd, [round(v, 9) for v in lo]


def same_shape(a, b, sc_a=None, sc_b=None):
    """two analysed parts are one shape (a mirrored pair): SolidCraft's own volumes agree (1e-6), the meshes' volumes and machine boxes
    agree within the tessellation, and their sides show the same floors (depth, area) and side pockets - mirroring keeps all of those.
    Mirrored B-spline faces tessellate a little differently, so mesh numbers get the tessellation's own allowance."""
    if sc_a is not None and sc_b is not None:
        va, vb = sc_a["volume_mm3"], sc_b["volume_mm3"]
        if abs(va - vb) > 1e-6 * max(va, vb, 1.0):
            return False, f"SolidCraft volumes {va:.3f} vs {vb:.3f} mm3"
    va, vb = a["mesh_volume_mm3"], b["mesh_volume_mm3"]
    if abs(va - vb) > 1e-4 * max(va, vb, 1.0):
        return False, f"volume {va:.3f} vs {vb:.3f} mm3"
    if max(abs(x - y) for x, y in zip(a["size_mm"], b["size_mm"])) > 2 * a.get("tol_mm", TOL_MM) + 1e-6:
        return False, f"box {a['size_mm']} vs {b['size_mm']} mm"

    def items(x):
        return sorted([(f["depth_mm"], f["area_mm2"]) for v in ("top", "bottom") for f in x[v]["floors"]]),             sorted((s_["depth_mm"], s_["area_mm2"]) for s_ in x["side_pockets"])
    for la, lb, what in zip(items(a), items(b), ("floors", "side pockets")):
        if len(la) != len(lb):
            return False, f"{what}: {len(la)} vs {len(lb)}"
        for (da, aa), (db, ab) in zip(la, lb):
            if abs(da - db) > 1e-3 or abs(aa - ab) > 1e-3 * max(aa, ab) + 1.0:
                return False, f"{what}: depth {da:.4f} / area {aa:.1f} vs {db:.4f} / {ab:.1f} mm"
    return True, ""
