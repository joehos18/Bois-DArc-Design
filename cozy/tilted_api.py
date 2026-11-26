"""TILTED LEAF commands (Joe 10-20: the folding leaf "tilts 0-90 deg ... primarily so the CNC cuts Domino-style and other joinery").
The geometry, checks, programs and READ FIRST live in cozy/vector/tilted_leaf.py; a tilted-leaf job is a vector job whose recipe
carries `tilted` (the part + its joints), so vector_tree / vector_generate / vector_publish, the lights, the quote and the window's
MANUFACTURE workspace all work on it unchanged.

  tilted_leaf_solve   (read)  one joint -> the leaf angle, the fence angle, which face lies down, the slide, every check - no job
  tilted_leaf_job     (shop)  a part + its joints -> one job, one setup per joint (each with its own leaf angle)
  tilted_leaf_joint   (shop)  the same for ONE joint with flat arguments (the window's "Tilted Leaf Joint" dialog)
  tilted_leaf_pair    (shop)  two touching parts (the window's Mortise and Tenon / Dowel / Domino dialogs, "cut on the leaf at angle")
                              -> the joint's two halves as two leaf jobs: the leaning part's half on the tilted leaf, the other square

Same rules as every command: nothing reaches the Masso or the REMOVABLE_USB_DRIVE; programs are "MM-DD-YYYY what it is.nc"; solid wood only."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import math

import numpy as np

from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("Gadgets", None)
WOODS = ("pine", "poplar", "oak", "maple", "cherry", "walnut", "beech", "ash", "birch", "mahogany")


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _today():
    return _RD.job_date()


def _num(v, name, default=None):
    from .units import parse
    if v is None or v == "":
        if default is None:
            raise ValueError(f"{name}: a size is needed")
        return default
    return float(parse(v))


def _ang(v):
    if v is None or v == "":
        return 0.0
    return float(str(v).replace("deg", "").strip())


def _joint_args(kind, face=None, a=None, b=None, rake=0.0, splay=0.0, length=None, width=None, depth=None, thick=None, through=False,
                size=None, dia=None, count=None, spacing=None, pin_t=None, tail_t=None, splay_box=None, corners=None, fit=None, label=None,
                end=None, face_down=None, angle=None, shoulder=None, along=None):
    """flat dialog fields -> one joint dict (inches parsed, fractions ok)"""
    from .vector import tilted_leaf as TL
    kind = str(kind or "mortise").strip().lower().replace(" ", "_")
    if kind not in TL.KINDS:
        raise ValueError(f"joint: one of {', '.join(TL.KINDS)}")
    face = face or {"tenon": "end_b", "dovetail_pins": "end_b"}.get(kind, "top")
    if face not in TL.FACES:
        raise ValueError(f"face: one of {', '.join(TL.FACES)}")
    j = dict(kind=kind, face=face, rake=_ang(rake), splay=_ang(splay))
    if a not in (None, "") and b not in (None, ""):
        j["at"] = [_num(a, "a"), _num(b, "b")]
    if label:
        j["label"] = str(label)
    if face_down:
        j["face_down"] = face_down
    if fit not in (None, ""):
        j["fit"] = _num(fit, "fit")
    if along in ("e1", "e2"):
        j["along"] = along
    if kind == "mortise":
        j.update(length=_num(length, "length"), width=_num(width, "width"), through=bool(through), corners=corners or "dogbone")
        if not through:
            j["depth"] = _num(depth, "depth")
    elif kind == "domino":
        if size:
            j["size"] = str(size)
        else:
            j.update(thick=_num(thick, "thick"), width=_num(width, "width"))
        j["depth"] = _num(depth, "depth")
        j.update(count=int(count or 1), spacing=_num(spacing, "spacing", 0.0))
    elif kind == "tenon":
        j.update(thick=_num(thick, "thick"), width=_num(width, "width"), length=_num(length, "length"), corners=corners or "square")
        if shoulder not in (None, ""):
            j["shoulder"] = _num(shoulder, "shoulder")
    elif kind == "dowel":
        j.update(dia=_num(dia, "dia"), count=int(count or 1), spacing=_num(spacing, "spacing", 0.0), through=bool(through))
        if not through:
            j["depth"] = _num(depth, "depth")
    else:                                                       # dovetails (a splayed box: one board leans by splay_box)
        j.update(pin_t=_num(pin_t, "pin board thickness"), splay_box=_ang(splay_box if splay_box not in (None, "") else rake))
        j["rake"] = j["splay"] = 0.0
        if tail_t not in (None, ""):
            j["tail_t"] = _num(tail_t, "tail board thickness")
        if count not in (None, ""):
            j["count"] = int(count)
        if angle not in (None, ""):
            j["angle"] = _ang(angle)
        if end:
            j["end"] = end
    return j


def _summary(self, doc):
    from .vector import tilted_leaf as TL, workspace as W
    t = W.tree(self, doc)
    out = []
    for s in t["setups"]:
        ti = s["tilted"]
        out.append(dict(setup=s["id"], label=s["label"], leaf_deg=ti["A"], fence_deg=None if ti["fence"] is None else round(ti["fence"], 1),
                        face_down=TL.FACE_WORDS[ti["down"]], leaf=s["leaf_lines"][0], part=s["leaf_lines"][1], zero=s["zero"],
                        programs=[dict(id=q["id"], file=q["file"], tool=q["tool"], light=q["light"]) for q in s["programs"]],
                        notes=ti.get("notes", []), to_confirm=ti["to_confirm"]))
    return out


# ================================================================================ commands
@read
def tilted_leaf_solve(self, L, W, T, kind="mortise", face=None, a=None, b=None, rake=0.0, splay=0.0, length=None, width=None, depth=None,
                      thick=None, through=False, size=None, dia=None, count=None, spacing=None, pin_t=None, tail_t=None, splay_box=None):
    """ONE joint on the folding leaf, no job made: the leaf angle (0 flat .. 90 plumb) and the fence angle that make its axis plumb, which
    face lies on the leaf, where it slides to, the cuts and every reach / collision check"""
    from .vector import tilted_leaf as TL
    dims = (_num(L, "L"), _num(W, "W"), _num(T, "T"))
    j = _joint_args(kind, face, a, b, rake, splay, length, width, depth, thick, through, size, dia, count, spacing, pin_t, tail_t, splay_box)
    cfg = TL.leaf_config(self.shop.root)
    sol = TL.solve(dims, j, cfg)
    q0, P0 = TL.zero_of(sol["pose"])
    sol.update(zero_corner=q0, zero_m=P0)
    fa, up_end = TL.fence_angle(sol["pose"].Rpl)
    return dict(leaf_deg=sol["A"], leaf_exact_deg=round(sol["A_exact"], 3), fence_deg=None if fa is None else round(fa, 2), up_end=up_end,
                face_up=sol["up"], face_down=sol["down"], axis_error_deg=round(sol["axis_err"], 3), slide=round(sol["s"], 4),
                words=TL.setup_words(sol, dims, cfg), cuts=[dict(label=c["label"], tool=c["tool"], kind=c["kind"],
                                                                 floor_above_bed=round(c["floor"], 4), top_above_bed=round(c["z_top"], 4),
                                                                 why=c["why"]) for c in sol["cuts"]],
                notes=sol.get("notes", []), to_confirm=cfg["to_confirm"], checks="PASS")


_attach(tilted_leaf_solve)


def tilted_leaf_job(self, name, L, W, T, joints, material="pine", part=None, qty=1, date=None, leaf=None, runs=None):
    """a TILTED-LEAF job: the part (L along the grain x W x T) and its joints (each: kind mortise | domino | tenon | dowel | dovetail_tails |
    dovetail_pins, face, at [a, b], rake, splay + its sizes) -> one setup per joint with its LEAF ANGLE, programs one bit each, then
    vector_generate / vector_publish as any vector job"""
    from .vector import job as J
    from .vector import tilted_leaf as TL
    if material not in WOODS:
        raise ValueError(f"solid wood only: {', '.join(WOODS)}")
    part = part or name
    if self.store.exists(name):
        raise FileExistsError(f"{name} already exists")
    dims = (_num(L, "L"), _num(W, "W"), _num(T, "T"))
    if not (0.25 <= dims[2] <= dims[1] + 1e-9 and dims[1] <= dims[0] + 1e-9 and dims[0] <= 96):
        raise ValueError("the part: L >= W >= T (T at least 1/4, L at most 96)")
    js = []
    for k, j in enumerate(joints or []):
        j = dict(j)
        if "kind" not in j:
            raise ValueError(f"joint {k + 1}: kind")
        flat = {kk: j.get(kk) for kk in ("face", "rake", "splay", "length", "width", "depth", "thick", "through", "size", "dia", "count",
                                         "spacing", "pin_t", "tail_t", "splay_box", "corners", "fit", "label", "end", "face_down", "angle",
                                         "shoulder", "along")}
        at = j.get("at") or [None, None]
        jj = _joint_args(j["kind"], a=at[0], b=at[1], **flat)
        jj["id"] = j.get("id") or f"j{k + 1}"
        if j.get("runs"):
            jj["runs"] = j["runs"]
        if j.get("y") is not None:
            jj["y"] = float(j["y"])
        js.append(jj)
    if not js:
        raise ValueError("a tilted-leaf job needs at least one joint")
    cfg = TL.leaf_config(self.shop.root, leaf)
    for jj in js:                                               # refuse now (with the reasons) rather than at Generate
        TL.solve(dims, jj, cfg, part)
    r = J.new_recipe(name, min(dims[0], 47.0), min(dims[1], 47.0), max(min(dims[2], 4.0), 0.0625), material, 0.0, 0.0)
    r["tilted"] = dict(part=dict(name=str(part), L=dims[0], W=dims[1], T=dims[2], qty=int(qty)), joints=js, leaf=leaf or {})
    r["ops"] = [dict(id=jj["id"], type="tilted", objects=[], label=jj.get("label") or jj["kind"].replace("_", " ")) for jj in js]
    r["cam"]["date"] = date or _today()
    r["notes"] = [f"{part}: {dims[0]:g} x {dims[1]:g} x {dims[2]:g} {material}, cut to size and square BEFORE the leaf work"]
    st = TL.plan(self, name, r)["setups"][0]["stock"]           # Manufacture draws the blank where the first setup's cuts are (G54)
    r["stock"] = dict(x=st[0], y=st[1], w=round(st[2] - st[0], 4), h=round(st[3] - st[1], 4), t=st[4])
    self.store.lock(name, self.caller, "created")
    v, hh, _ = self.store.save_recipe(name, r)
    self.store.log(name, self.caller, "tilted_leaf_job", dict(L=dims[0], W=dims[1], T=dims[2], joints=len(js)), None, dict(recipe=hh[:16]))
    self._shoplog("tilted_leaf_job", dict(name=name, joints=[jj["kind"] for jj in js]))
    setups = _summary(self, name)
    why = {}                                                    # what a dialog shows: the LEAF ANGLE first, the part, the zero, the programs
    for k, s in enumerate(setups):
        tag = f" {k + 1}" if len(setups) > 1 else ""
        why[f"LEAF{tag}"] = s["leaf"]                          # (the dialog sorts its lines: capitals first, so the leaf angle leads)
        why[f"PART{tag}"] = s["part"].replace("PART: ", "", 1)
        why[f"ZERO{tag}"] = s["zero"]
        why[f"programs{tag}"] = ", ".join(q["file"] for q in s["programs"])
    why["to confirm (Joe)"] = "; ".join(setups[0]["to_confirm"])
    return dict(doc=name, version=v, created=True, jobs=[name], setups=setups, why=why)


_attach(tilted_leaf_job, "shop")


def tilted_leaf_joint(self, name, L, W, T, kind="mortise", face=None, a=None, b=None, rake=0.0, splay=0.0, length=None, width=None,
                      depth=None, thick=None, through=False, size=None, dia=None, count=None, spacing=None, pin_t=None, tail_t=None,
                      splay_box=None, material="pine", part=None, date=None, across=None, up=None):
    """ONE joint on the tilted leaf as a job (the window's Tilted Leaf Joint dialog): the part, the joint kind, the face it is on, where
    (a / across, b / up on that face; blank = the face's centre), how it leans (rake, splay in deg) and its sizes"""
    a = a if a not in (None, "") else across
    b = b if b not in (None, "") else up
    j = dict(kind=kind, face=face, at=[a, b] if a not in (None, "") and b not in (None, "") else None, rake=rake, splay=splay, length=length,
             width=width, depth=depth, thick=thick, through=through, size=size, dia=dia, count=count, spacing=spacing, pin_t=pin_t, tail_t=tail_t,
             splay_box=splay_box, label=str(kind).replace("_", " ").title())
    return tilted_leaf_job(self, name, L, W, T, [j], material, part, 1, date)


_attach(tilted_leaf_joint, "shop")


# ================================================================================ two touching parts (the joint dialogs)
def _frame(box_):
    """a body's box [x0, y0, z0, x1, y1, z1] (inches) -> (lo, dims (L, W, T), axes (u, v, w world indices), signs)"""
    lo = np.array(box_[:3], float)
    hi = np.array(box_[3:], float)
    ext = hi - lo
    order = sorted(range(3), key=lambda i: (-ext[i], i))           # u = longest, v, w = thinnest
    U = np.zeros((3, 3))
    for r_, i in enumerate(order):
        U[r_, i] = 1.0
    sign = 1.0
    if np.linalg.det(U) < 0:                                       # keep the part frame right-handed: v runs the other way
        U[1] *= -1.0
        sign = -1.0
    return lo, hi, U, ext[order], sign


def _to_part(P, lo, hi, U, sign):
    q = U @ (np.asarray(P, float) - lo)
    if sign < 0:
        q[1] += (hi - lo)[np.argmax(np.abs(U[1]))]
    return q


def _face_of(U, k, side, sign):
    """world axis k, side +1 (hi) / -1 (lo) -> the part's face name"""
    row = int(np.argmax(np.abs(U[:, k])))
    s = side * (U[row, k])
    return {(0, 1): "end_b", (0, -1): "end_a", (1, 1): "back", (1, -1): "front", (2, 1): "top", (2, -1): "bottom"}[(row, int(round(s)))]


def _face_ab(face, q):
    return {"top": (q[0], q[1]), "bottom": (q[0], q[1]), "front": (q[0], q[2]), "back": (q[0], q[2]), "end_a": (q[1], q[2]),
            "end_b": (q[1], q[2])}[face]


def _lean_on_face(face, o_part):
    """an out-of-wood direction in part coordinates -> (rake, splay) on that face"""
    from .vector import tilted_leaf as TL
    n, e1, e2 = (np.array(v, float) for v in TL.FACES[face])
    c = float(o_part @ n)
    if c <= 1e-6:
        raise ValueError("the joint leans 90 deg or more from that face")
    return math.degrees(math.atan2(float(o_part @ e1), c)), math.degrees(math.atan2(float(o_part @ e2), c))


def tilted_leaf_pair(self, name, a_box, b_box, joint="mortise_tenon", rake=0.0, splay=0.0, angle_on="tenon", thick=None, width=None,
                     length=None, fit=0.004, extra=0.0625, style="blind", dia=None, count=None, spacing=None, depth=None, size=None,
                     a_name="A", b_name="B", material="pine", date=None, depth_b=None):
    """CUT ON THE LEAF AT ANGLE for a joint between two touching parts (the window's Mortise and Tenon, Dowel and Domino dialogs): part B
    ends against part A and really LEANS by rake (along B's width) and splay (along its thickness) - the design keeps them square (the
    importer reads square parts) - -> two leaf jobs '<name> <A> ...' and '<name> <B> ...'.
    Mortise and tenon, angle_on tenon (the CNC way): the TENON is angled to B so its shoulder lies flat on A's face; A's mortise stays
    square (leaf flat). angle_on mortise: A's mortise follows B (leaf tilted), B's tenon is square to B (end up) - for shoulderless /
    wedged tenons (Windsor legs). Dowels and Dominos: A's holes / slot follow B (leaf tilted); B's end ones run straight down B (end up);
    cut B's end at the angle on the miter saw first."""
    from .units import parse
    rake, splay = _ang(rake), _ang(splay)
    loA, hiA, UA, dA, sA = _frame(a_box)
    loB, hiB, UB, dB, sB = _frame(b_box)
    # where B touches A: an axis k with B's face on A's face, overlapping in the other two
    k = side = None
    for i in range(3):
        o = [j_ for j_ in range(3) if j_ != i]
        ov = all(min(hiA[j_], hiB[j_]) - max(loA[j_], loB[j_]) > 1e-6 for j_ in o)
        if ov and abs(loB[i] - hiA[i]) < 1e-4:
            k, side = i, 1
        elif ov and abs(hiB[i] - loA[i]) < 1e-4:
            k, side = i, -1
    if k is None:
        raise ValueError(f"{b_name} does not end against {a_name} (their faces must touch)")
    faceA = _face_of(UA, k, side, sA)
    faceB = _face_of(UB, k, -side, sB)
    if faceB not in ("end_a", "end_b"):
        raise ValueError(f"{b_name} must END against {a_name} (it touches with its {faceB})")
    # B's cross-section centre on the contact plane, B's width / thickness directions in the world
    from .vector import tilted_leaf as TL
    cen = (np.maximum(loA, loB) + np.minimum(hiA, hiB)) / 2.0
    cen[k] = hiA[k] if side > 0 else loA[k]
    vB = np.abs(UB[1])                                             # world unit along B's width (positive world sense)
    wB = np.abs(UB[2])                                             # ... and its thickness
    into = np.zeros(3)
    into[k] = -side                                                # from B into A (the design's square axis)
    tr, ts = math.tan(math.radians(rake)), math.tan(math.radians(splay))
    lean = into + tr * vB + ts * wB                                # B's REAL axis (it leans) seen from A
    lean = lean / np.linalg.norm(lean)
    back = into - tr * vB - ts * wB                                # A's face normal seen from B (the mirror of the lean)
    back = back / np.linalg.norm(back)
    qA = _to_part(cen, loA, hiA, UA, sA)
    qB = _to_part(cen, loB, hiB, UB, sB)
    abA = _face_ab(faceA, qA)
    abB = _face_ab(faceB, qB)
    oA_lean = UA @ (-lean)                                         # out of A's wood along B's real axis (A's part frame)
    oA_sq = UA @ (-into)                                           # out of A's wood, square to its face
    oB_sq = UB @ into                                              # out of B's end along B's own length
    oB_ang = UB @ back                                             # out of B's end, square to A's face
    date = date or _today()
    jobs = []
    tB, wBsz = dB[2], dB[1]
    n_, e1, e2 = (np.array(v, float) for v in TL.FACES[faceA])
    if joint == "mortise_tenon":
        th = parse(thick) if thick not in (None, "") else max(0.25, round(tB / 3.0 * 16) / 16)
        wd = parse(width) if width not in (None, "") else wBsz - (0.75 if wBsz > 1.5 else 0.5)
        tl = parse(length) if length not in (None, "") else round(dA[2] * 0.4375 * 16) / 16
        fit, extra = parse(fit), parse(extra)
        r1, r2 = _lean_on_face(faceA, oA_lean if angle_on == "mortise" else oA_sq)
        vA = UA @ vB                                               # the mortise's long side follows B's width
        long_on_e1 = abs(vA @ e1) >= abs(vA @ e2)
        ml, mw = wd + 2 * fit, th + 2 * fit
        jm = dict(kind="mortise", face=faceA, at=list(abA), rake=r1, splay=r2, length=ml if long_on_e1 else mw, width=mw if long_on_e1 else ml,
                  depth=tl + extra, through=style == "through", label="Mortise")
        if style == "through":
            jm.pop("depth")
        jobs.append(tilted_leaf_job(self, f"{name} {a_name} Mortise", *dA, [jm], material, a_name, 1, date)["doc"])
        t1, t2 = _lean_on_face(faceB, oB_sq if angle_on == "mortise" else oB_ang)
        jt = dict(kind="tenon", face=faceB, at=list(abB), rake=t1, splay=t2, thick=th, width=wd, length=tl, label="Tenon")
        jobs.append(tilted_leaf_job(self, f"{name} {b_name} Tenon", *dB, [jt], material, b_name, 1, date)["doc"])
    elif joint in ("dowel", "domino"):
        r1, r2 = _lean_on_face(faceA, oA_lean)
        b1, b2 = _lean_on_face(faceB, oB_sq)
        vA = UA @ vB                                               # the line of dowels / the slots' long side follows B's width
        alA = "e1" if abs(vA @ e1) >= abs(vA @ e2) else "e2"
        nB, e1B, e2B = (np.array(v, float) for v in TL.FACES[faceB])
        vBb = UB @ vB
        alB = "e1" if abs(vBb @ e1B) >= abs(vBb @ e2B) else "e2"
        dep = parse(depth) if depth not in (None, "") else (0.75 if joint == "dowel" else 0.8)
        dep_b = parse(depth_b) if depth_b not in (None, "") else dep
        cnt, spc = int(count or 1), parse(spacing) if spacing not in (None, "") else 0.0
        if joint == "dowel":
            d_ = parse(dia) if dia not in (None, "") else 0.375
            ja = dict(kind="dowel", face=faceA, at=list(abA), rake=r1, splay=r2, dia=d_, depth=dep, count=cnt, spacing=spc, along=alA,
                      label="Dowel Holes")
            jb = dict(kind="dowel", face=faceB, at=list(abB), rake=b1, splay=b2, dia=d_, depth=dep_b, count=cnt, spacing=spc, along=alB,
                      label="Dowel Holes")
        else:
            ja = dict(kind="domino", face=faceA, at=list(abA), rake=r1, splay=r2, size=size or "8x22", depth=dep, count=cnt, spacing=spc,
                      along=alA, label="Domino Slots" if cnt > 1 else "Domino Slot")
            jb = dict(ja, face=faceB, at=list(abB), rake=b1, splay=b2, depth=dep_b, along=alB)
            if fit not in (None, ""):
                ja["fit"] = jb["fit"] = parse(fit)
        jobs.append(tilted_leaf_job(self, f"{name} {a_name} {ja['label']}", *dA, [ja], material, a_name, 1, date)["doc"])
        jobs.append(tilted_leaf_job(self, f"{name} {b_name} {jb['label']}", *dB, [jb], material, b_name, 1, date)["doc"])
    else:
        raise ValueError("joint: mortise_tenon, dowel or domino")
    return dict(jobs=jobs, setups={d: _summary(self, d) for d in jobs},
                why=dict(model=f"the design keeps {a_name} and {b_name} square (Send reads square parts); these leaf jobs cut the joint at "
                               f"rake {rake:g} / splay {splay:g} deg",
                         angle_on=("the TENON is angled to its part (its shoulder lies flat on the mortise face), the mortise square"
                                   if joint == "mortise_tenon" and angle_on != "mortise" else
                                   f"{a_name}'s half follows the lean (leaf tilted), {b_name}'s runs straight down it (end up) - cut "
                                   f"{b_name}'s end at the angle first")))


_attach(tilted_leaf_pair, "shop")


def _register():
    from .vector import tilted_leaf as TL, workspace as W
    W.EDITABLE["tilted"] = set(TL.EDITABLE)


_register()
