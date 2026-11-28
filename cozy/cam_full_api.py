"""Bois D'Arc Design - CAM full coverage (10-20-2026, Joe: "all of the cam operations that Vetric VCarve and Fusion 360 have from 2D to 3D"):
the commands of the later batches.

  cam_rotary_projection   Aspire's Rotary Projection: a 3D part modelled along X -> the round blank's development heightmap + a Relief
                          op that cuts it as rows along X at fixed A (the rotary shop rule)

Imported by cam_more_api (registration at the bottom)."""
import hashlib
import json
import math
import os
import time

import numpy as np

from .core.api import UI, Cozy, write

PANEL = ("Manufacture", None)


@write
def cam_rotary_projection(self, doc, tris=None, stl=None, mm=False, x_at=None, res=0.02, label="Rotary Projection", create=True, blank=None,
                          strategy=None):
    """ROTARY PROJECTION (Aspire): the part - tris (flat x y z, inches; mm=True for millimetres) or an STL / OBJ - modelled with its axis
    along X (round the design's X axis, or its bounding box's centre) is projected onto the round blank: its radius at every angle and X
    becomes the blank's development heightmap (assets/rotary_<sha>.npy), and with create a Relief op cuts it (rows along X at a fixed A,
    A turning between rows - the shop rule). x_at = where the part's chuck end sits on the blank (default: centred). blank="block": the
    blank is a glued-up block round the axis (the part's section + 1/4 a side), not a round one. A part deeper than a 1/4 ball reaches as a
    wrap gets a Rotary 3D op (carved round the axis) instead of a Relief (strategy = "relief" / "rotary3d" to choose)."""
    from .vector import cam_rotary_more as RM
    rec = self.store.recipe(doc)
    ro = rec.get("rotary")
    if not ro:
        raise ValueError(f"{doc} is not a rotary job - make the Setup with the rotary blank (diameter, length) first")
    if stl:
        import trimesh
        m = trimesh.load(stl, force="mesh")
        T = np.asarray(m.vertices, float)[np.asarray(m.faces)]
    elif tris is not None:
        T = np.asarray(tris, float).reshape(-1, 3, 3)
    else:
        raise ValueError("give tris (the part from the window) or stl")
    if mm:
        T = T / 25.4
    from .units import parse
    res = parse(res)
    if x_at not in (None, ""):
        x_at = parse(x_at)
    Z, info = RM.development(T, float(ro["dia"]), float(ro["length"]), res, x_at)
    buf = Z.astype(np.float32)
    h = hashlib.sha256(buf.tobytes() + json.dumps([buf.shape, info["res"], info["y_step"]]).encode()).hexdigest()
    rel = f"assets/rotary_{h[:10]}.npy"
    os.makedirs(self.store.p(doc, "assets"), exist_ok=True)
    np.save(self.store.p(doc, *rel.split("/")), buf)
    meta = dict(res_in=float(info["res"]), absolute=True, origin="development: X from the chuck end, Y = A x radius",
                made=time.strftime("%Y-%m-%d %H:%M:%S"))
    with open(self.store.p(doc, *rel[:-4].split("/")) + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f)
    from .cam_more_api import _height_picture
    pic = self.store.p(doc, "assets", f"rotary_{h[:10]}.png")
    _height_picture(Z, info["res"], pic, f"{doc} - rotary projection ({info['deepest']} in deep, the development unrolled)")
    out = dict(file=rel, sha256=h, picture=pic, **info)
    rec = self.store.recipe(doc)
    if info.get("core_r", RM.CORE_R) < RM.CORE_R:                 # the part is the core (it surrounds the axis): CozyCheck M4 checks to it
        rec["rotary"]["core_r"] = info["core_r"]
    if blank == "block":                                         # a glued-up block round the axis, not a round blank (10-22 L13b)
        Tp, _, _ = RM.part_frame(T)
        P = Tp.reshape(-1, 3)
        m = 0.25
        loY, hiY, loZ, hiZ = float(P[:, 1].min()), float(P[:, 1].max()), float(P[:, 2].min()), float(P[:, 2].max())
        sec = dict(rect=[round(hiY - loY + 2 * m, 3), round(hiZ - loZ + 2 * m, 3)], axis=[round(hiY + m, 3), round(-loZ + m, 3)], up_deg=90.0)
        corner = max(math.hypot(y, z) for y in (loY - m, hiY + m) for z in (loZ - m, hiZ + m))
        if corner > float(ro["dia"]) / 2.0 + 1e-6:
            raise ValueError(f"a {sec['rect'][0]:g} x {sec['rect'][1]:g} block round this axis swings {2 * corner:.3f} - set the rotary "
                             f"blank diameter to at least {math.ceil(2 * corner * 4) / 4:g}")
        rec["rotary"]["section"] = sec
        out["block"] = sec
    self.store.save_recipe(doc, rec)
    if create:
        fp = self.store.p(doc, *rel.split("/"))
        # deeper than a 1/4 ball reaches as a flat wrap: carve it round the axis (the bit dropped radially at every A)
        if strategy == "rotary3d" or (strategy is None and info["deepest"] > 1.125):
            r = self.mfg_op(doc, "rotary3d", [], label=label, params=dict(file=fp))
        else:
            r = self.mfg_op(doc, "relief", [], label=label, params=dict(file=fp, x=0.0, y=0.0))   # (copied in by its sha)
        out["op"] = r.get("op")
    return out


# ------------------------------------------------------------------------------------------------ batch 5: op states, one NC file
def _flag(self, doc, op_id, key, on, what):
    from .cam_more_api import _op, _save_checked
    rec = self.store.recipe(doc)
    op = _op(rec, op_id)
    on = on if isinstance(on, bool) else str(on).strip().lower() in ("1", "true", "yes", "on")
    if on:
        op[key] = True
    else:
        op.pop(key, None)
    v = _save_checked(self, doc, rec)
    return dict(version=v, op=op_id, **{key: on}, note=what if on else f"{op_id}: {key} off")


@write
def cam_suppress(self, doc, op_id, on=True):
    """SUPPRESS (Fusion): the op stays in the job with every setting, but makes no program until it is back (on=False)"""
    return _flag(self, doc, op_id, "suppressed", on, f"{op_id} suppressed: no program until it is back")


@write
def cam_lock(self, doc, op_id, on=True):
    """LOCK (Fusion): no setting, geometry or dressup of the op can change until it is unlocked (on=False)"""
    return _flag(self, doc, op_id, "locked", on, f"{op_id} locked: its settings cannot change")


@write
def cam_visibility(self, doc, op_id, hidden=True):
    """VISIBILITY (VCarve / Fusion): hide an op's toolpath in the 3D view (hidden=False shows it again); nothing else changes"""
    return _flag(self, doc, op_id, "hidden", hidden, f"{op_id}'s toolpath hidden in the view")


@write
def cam_nc_combine(self, doc, name, folder):
    """the NC PROGRAM as ONE file with tool changes (Fusion's NC program, several toolpaths in one file): its ops' programs - all
    green, one setup - joined in order; each section is the CozyCheck-checked program's body UNCHANGED (checked by its sha), led by the
    shop's own tool-change block (T# M6 / S M3 / G4 P2000 / G54) and closed by the spindle stop + Z home. Written with a READ FIRST to a
    River / TEST folder, never the stick."""
    from .cam_more_api import _no_stick
    from .post.masso import comment, program_name
    from .post import redline as _RL
    from .vector import workspace as W
    rec = self.store.recipe(doc)
    ops = rec.get("cam", {}).get("nc_programs", {}).get(name)
    if not ops:
        raise KeyError(f"no NC program {name!r}")
    dest = _no_stick(folder)
    tree = self.vector_tree(doc)
    st = W.load_state(self, doc)
    sel = [(s, q) for s in tree["setups"] for q in s["programs"] if q["op"] in ops]
    if not sel:
        raise ValueError(f"NC program {name}: none of its ops has a program")
    if len({s["id"] for s, _ in sel}) > 1:
        raise ValueError(f"NC program {name}: its programs are in {len({s['id'] for s, _ in sel})} setups (a flip / another blank needs Joe "
                         "between them) - one file per setup")
    if any(s.get("rotary") for s, _ in sel):
        raise ValueError(f"NC program {name}: rotary programs are published one by one")
    bad = [q["label"] for _, q in sel if q["light"] != "green"]
    if bad:
        raise ValueError(f"NC program {name}: not green yet: {bad}")
    import hashlib
    mach_id = W.job_machine(rec)
    tango = mach_id == _RL.TANGO_ID
    mach_rec = self.shop.machine(mach_id) if hasattr(self.shop, "machine") else None
    post = _RL.post_for(mach_rec or mach_id)
    head_prefix = ["G90 G94 G17", "G20", "G53 G0 Z0."] if tango else ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90"]
    tail_suffix = ["M5", "G53 G0 Z0.", "M30"] if tango else ["M5", "G28 G91 Z0.", "G90", "M30"]
    tc_close = ["M5", "G53 G0 Z0."] if tango else ["M5", "G28 G91 Z0.", "G90"]
    pre_len = len(head_prefix)
    tail_len = len(tail_suffix) + 1  # +1 for retract G0 Z<safe>
    out, sections = None, []
    for k, (s, q) in enumerate(sel):
        f = (st.get(q["id"]) or {}).get("file")
        raw = open(f, encoding="ascii").read()
        L = raw.splitlines()
        try:
            g54 = L.index("G54")
        except ValueError:
            raise ValueError(f"{q['label']}: not a program of our post (no G54 line)")
        if not (g54 >= pre_len + 3 and L[g54 - (pre_len + 3):g54 - 3] == head_prefix and L[g54 - 3].endswith(" M6")
                and L[g54 + 1].startswith("G0 Z") and L[-tail_len].startswith("G0 Z") and L[-(tail_len - 1):] == tail_suffix):
            raise ValueError(f"{q['label']}: not the shape our post writes - refused")
        head, body = L[:g54 - (pre_len + 3)], L[g54 + 2:-tail_len]
        tc = L[g54 - 3:g54 + 2]                              # T# M6 / S#### M3 / G4 P... / G54 / G0 Z<safe>: the shop's tool change
        sections.append(dict(program=os.path.basename(f), sha256=hashlib.sha256(raw.encode("ascii")).hexdigest(), tool=q["tool"],
                             lines=len(body), masso_min=q.get("masso_min")))
        if out is None:
            out = [x for x in head if x.startswith("(")][:2] + [comment(f"NC PROGRAM {name}: {len(sel)} programs, tool changes between")]
            out += [comment(f"SECTION {i + 1}: {os.path.basename((st.get(qq['id']) or {}).get('file'))} - T{qq['tool']}")
                    for i, (_, qq) in enumerate(sel)]
            out += [x for x in head if x.startswith("(") and not x.startswith("(TOOL T")][2:]     # (each SECTION line names its bit)
            out += list(head_prefix)
        out += [comment(f"SECTION {k + 1} of {len(sel)}: {q['label']} - change to T{q['tool']}")] + tc + body
        out += [L[-tail_len]] + list(tc_close)              # retract, spindle off, Z home: the tool change spot
    out += ["M30"]
    probs = post.check(out)
    if probs:
        raise RuntimeError(f"NC program {name}: the post check refused the joined file: {probs[:4]}")
    os.makedirs(dest, exist_ok=True)
    fname = program_name(f"{rec['name']} {name} All Tools", date=(rec.get("cam", {}).get("date")), machine=W.name_machine(rec))
    path = os.path.join(dest, fname)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    if tango:
        rprobs = _RL.check_file(path, mach_rec or mach_id)
        if rprobs:
            os.remove(path)
            raise RuntimeError(f"NC program {name}: Redline gate refused the joined file: {rprobs[:4]}")
    ctrl = "Redline HMI" if tango else "Masso"
    rf = os.path.join(dest, os.path.splitext(fname)[0] + " - READ FIRST.txt")
    with open(rf, "w", encoding="utf-8") as f:
        f.write(f"{fname}\n\nONE file with {len(sel)} programs of NC program '{name}' and a tool change before each.\n"
                "Each section is the program that passed our own audit + CozyCheck, byte for byte (sha256 below); CozyCheck itself checks one "
                f"tool per file, so check the sections there, not this file.\nAt each tool change the {ctrl} stops (M6): change the bit, let the "
                "auto tool zero run, then cycle start.\n\n")
        for i, sc in enumerate(sections, 1):
            f.write(f"{i}. T{sc['tool']}  {sc['program']}  {sc['lines']} lines  ~{sc['masso_min']} min  sha256 {sc['sha256'][:16]}\n")
    return dict(file=path, read_first=rf, sections=sections, lines=len(out), machine=_RL.machine_short(mach_id))


# ------------------------------------------------------------------------------------------------ batch 6: templates from the window
@write
def cam_template_apply(self, doc, name, mapping):
    """Apply Toolpath Template (VCarve's templates) with a typed mapping: "0: box; 1: line, ring" = template op 0 on the job object box,
    op 1 on line and ring (vector_templates lists each op's index); a dict is passed straight through"""
    if isinstance(mapping, str):
        m = {}
        for part in mapping.replace("\n", ";").split(";"):
            if not part.strip():
                continue
            if ":" not in part:
                raise ValueError(f"mapping: '{part.strip()}' - write it as op index: object ids (0: box; 1: line, ring)")
            k, v = part.split(":", 1)
            m[str(int(k.strip()))] = [x.strip() for x in v.split(",") if x.strip()]
        mapping = m
    if not mapping:
        raise ValueError("mapping: which job objects each template op runs on (0: box; 1: line)")
    import json as _j
    import re as _re
    from . import m3_api as M3
    from .cam_more_api import _save_checked
    from .vector import job as J
    from .vector import workspace as W
    p = os.path.join(M3._tpl_dir(), _re.sub(r"[^A-Za-z0-9 _-]", "", name).strip() + ".json")
    if not os.path.exists(p):
        raise KeyError(f"no template {name!r} (Templates lists them)")
    with open(p, encoding="utf-8") as f:
        t = _j.load(f)

    def key(lbl):                                            # the program file name's own form (masso.program_name sanitizes the same)
        return _re.sub(r"\s+", " ", _re.sub(r'[\\/:*?"<>|]', " ", lbl)).strip().lower()
    rec0 = self.store.recipe(doc)
    taken = {key(o.get("label") or o["type"]) for o in rec0["ops"]}
    try:
        taken |= {key(q["label"]) for s_ in W.plan(self, doc)["setups"] for q in s_["programs"]}
    except Exception:                                        # (a job that does not plan yet: its op labels are enough)
        pass
    before = {o["id"] for o in rec0["ops"]}
    rec = J.template_apply(rec0, t, mapping)
    renamed = {}
    for o in rec["ops"]:                                     # a label already in the job, or one a program of it derives from, gets " 2" ...
        if o["id"] in before:
            continue
        lbl = o.get("label") or o["type"]
        fam = lambda x: {key(x)} | {key(f"{x} {sfx}") for sfx in ("Flats", "Rest", "Rough", "Surface")}
        k = 1
        cand = lbl
        while fam(cand) & taken:
            k += 1
            cand = f"{lbl} {k}"
        if cand != lbl:
            o["label"] = renamed[o["id"]] = cand
        taken |= fam(cand)
    v = _save_checked(self, doc, rec)                       # refused (and nothing stored) if the job would not plan
    out = dict(version=v, ops=[o["id"] for o in rec["ops"]])
    if renamed:
        out["renamed"] = renamed
    return out


for _fn in (cam_rotary_projection, cam_suppress, cam_lock, cam_visibility, cam_nc_combine, cam_template_apply):
    setattr(Cozy, _fn.__name__, _fn)
    UI[_fn.__name__] = PANEL
