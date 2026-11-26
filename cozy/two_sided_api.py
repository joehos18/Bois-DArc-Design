"""Ladder #169 (10-23-2026): MANUFACTURE > SETUP > Lay Part on Blank + the two-sided check. The work is cozy/vector/two_sided.py.

  mfg_lay              the part's triangles AS POSED in the design (inches, the design's frame) -> laid flat in the job's blank (the
                       matrix kept with the setup; the design never moves) -> side A's and side B's Manufacturing Models (each to its
                       side's depth: the parting depth + the overlap), the fit / screw checks, and (ops=True) the four ops:
                       Side A Rough / Finish / Detail (top), Side B the same (bottom face = the blank turned over about Y)
  mfg_two_sided_check  after both sides are generated green: side A's programs then side B's cut in one simulated block of wood and
                       compared with the laid part - gouges, stock left (at the parting line too), the moat cut through, the sprues,
                       program times - plus a picture of the simulated part. Reads only (the picture goes in the job's cam folder)."""
import hashlib
import json
import os
import time

import numpy as np

from .core.api import COMMANDS, UI, Cozy, write

PANEL = ("Manufacture", None)

# the four ops the lay makes (label, type, face, tool chooser key)
# rough (the 1/2 flat, 3D Adaptive in 1/4 levels, nothing left on the walls; z-level overloaded the bit and plunged on the L14 arm)
# -> finish (the ball, parallel rows both ways at 45 deg, riding the walls;
# Steep and Shallow plunged 0.37 in into the L14 arm, refused by both checks). The rougher clears the full ball-radius + 0.05
# overlap. A shorter finishing ball has its own depth limit; it never caps the shared moat target.
SIDE_OPS = (("Side A Rough", "adaptive3d", "top", "rough"), ("Side A Finish", "parallel", "top", "finish"),
            ("Side A Detail", "parallel", "top", "detail"), ("Side A Carving", "parallel", "top", "carving"),
            ("Side B Rough", "adaptive3d", "bottom", "rough"), ("Side B Finish", "parallel", "bottom", "finish"),
            ("Side B Detail", "parallel", "bottom", "detail"), ("Side B Carving", "parallel", "bottom", "carving"))
# detail: the 1/4 ball where the long 1/2 ball finished (the carving's grooves are narrower than 1/2), rest only, held by a DEPTH LIMIT
# to what it reaches (1.125 - 0.025) - the carving is on the faces, the deep walls stay the 1/2 ball's
DETAIL_TOOL = 7
DETAIL = dict(rest_only="yes", stepover=0.02)
# carving: Fusion's R4 chair (fusion_cam_build.py, 10-10) ended every carved side with a REST scallop of the SpeTool W01014 1/8-tip
# tapered ball (stepover 0.010, top 0.9 in) after the 1/4 ball - the beads, veins and tight coves a 1/4 ball cannot enter (10-24: the
# rear post's bead run kept 0.10 in without it). Here on BOTH faces, rest only (it cuts only what the 1/4 ball left), held to its reach.
CARVING_TOOL = 8
CARVING = dict(rest_only="yes", stepover=0.01)
ROUGH = dict(allowance=0.0, depth_per_pass=0.25)      # 1/4 levels: where a helix cannot open a level (beside a sprue) its plunge stays
                                                     # inside the 1/2 bit's 0.3 (the 1/2 levels plunged 0.5 there on the L14 arm)


def _attach(fn):
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _pick_tool(kind, depth):
    """the shop's bit for a side that is `depth` deep: rough = the 1/2 compression (3 in flute); finish = the 1/4 ball where it reaches,
    else the long-reach 1/2 ball (Amana 46493, 4.5 in: Joe measured its 4.75 stick-out 10-24)"""
    from .vector import bits as B
    order = ((1, 2) + tuple(n for n, b in sorted(B.BITS.items()) if n not in (1, 2) and b["shape"] == "flat")
             if kind == "rough" else (7, 29))
    for n in order:
        if B.reach(n) >= depth - 1e-9:
            return n
    deepest = max(order, key=B.reach)
    raise ValueError(f"each side is {depth:.3f} deep - past the {B.reach(deepest)} in T{deepest} ({B.bit(deepest)['label']}) can reach: "
                     "lower the overlap, measure a longer bit into the Tool Library, or use a thinner blank")


def auto_overlap(hi, t):
    """Full roughing overlap (never reduced to fit a shorter finishing ball): the finishing ball's RADIUS + 0.05. A ball cleans a wall only down to its own
    centre, so each side's ball must reach one radius past the plane - and 0.05 more - for the two to meet with no ridge round the
    parting line. The rougher clears this depth; a finishing op has its own reach limit. (The sprues are in the model: no overlap cuts them.)"""
    from .vector import bits as B
    from .vector import two_sided as TS
    p = hi["parting"]
    # 10-24 (#218): the ball is chosen for the depth it must FINISH - the side plus its own radius + 0.05 - not the side + 0.05. A
    # 1/4 ball picked for 1.081 and then asked for 1.206 stopped at its 1.12 reach and left 0.086 on every wall at the parting line.
    for n in (7, 29):
        ov = round(B.bit(n)["dia"] / 2.0 + TS.BALL_MARGIN, 4)
        if B.reach(n) >= max(p, t - p) + ov - 1e-9:
            return ov
    n = _pick_tool("finish", max(p, t - p) + TS.OVERLAP)
    return round(B.bit(n)["dia"] / 2.0 + 0.05, 4)


def _biggest_ball(finish):
    from .vector import bits as B
    return max(finish, key=lambda n: B.bit(n)["dia"])


def side_tools(hi, t, what="the overlap"):
    """The flat rougher owns the full moat; a ball may finish only as far as measured. The overlap must let the finishing balls
    meet at the parting line (TS.ball_overlap: refused only below the radius less the ridge tolerance, #207) - its own message,
    never the moat-reach one; the moat itself is the rougher's reach (#203)."""
    from .vector import bits as B
    from .vector import two_sided as TS
    p = hi["parting"]
    finish = []
    for base in (p, t - p):                       # the ball that finishes the whole side (#218); a depth-limited one only when none does
        try:
            finish.append(_pick_tool("finish", base + hi["overlap"]))
        except ValueError:
            finish.append(_pick_tool("finish", base + min(TS.OVERLAP, hi["overlap"])))
    problem, _ = TS.ball_overlap(hi["overlap"], _biggest_ball(finish), what)
    if problem:
        raise ValueError(problem)
    rough_reach = max(B.reach(n) for n, bit in B.BITS.items() if bit["shape"] == "flat")
    problem = TS.moat_reach_problem(p, t, hi["overlap"], [rough_reach, rough_reach])
    if problem:
        raise ValueError(problem)
    rough = [_pick_tool("rough", hi[k]) for k in ("side_depth_a", "side_depth_b")]
    return rough, finish


@write
def mfg_lay(self, doc, tris=None, grain=None, up=None, parting=None, overlap=None, moat=None, sprues=True, res=None, label=None, ops=True,
            machine=None):
    """LAY PART ON BLANK (ladder #169): the part as posed in the design (tris: flat x y z, inches, the design's own frame) laid flat in
    the job's blank (stock w, h, t in inches). All lengths, res, parting, overlap and moat are inches.
    grain: auto (try fitting principal orientations along the long blank side) | a unitless direction 'x, y, z' |
    two points 'x0, y0, z0; x1, y1, z1' in inches in the design frame (an edge).
    up: auto (try fitting principal axes, both flips) | +x / -x ... | a unitless direction in the design frame.
    Directions are normalized; they are not lengths or angles. The part is centred in the blank. Makes side A's and side B's
    Manufacturing Models to the parting depth (default half the part's thickness) + the overlap (default: the finishing ball's radius + 0.05, cleared by the rougher; a typed one down to the radius less the ridge tolerance is taken with a note, less is refused), a moat (0.75) round the
    part through from both sides, R4's sprues holding it to the frame, and checks the fit and the screws on both sides. ops: add
    Side A Rough / Finish / Detail and Side B's (the detail only where the finish is the long 1/2 ball; existing labels are kept and their reach limits refreshed).
    machine (TASK_015): "Cash" (Gen 1 Masso, .nc) or "Tango" (Gen 2 Redline, "Tango - ... .ngc"); left empty the job keeps its own
    machine (Cash unless vector_new made it a Tango job) - a Cash lay's recipe is byte for byte what it was."""
    from .vector import job as J
    from .vector import two_sided as TS
    rec = self.store.recipe(doc)
    if not J.is_vector_job(rec):
        raise ValueError(f"{doc} is not a vector job - make the Setup first")
    if rec.get("rotary"):
        raise ValueError("Lay Part on Blank is for a flat blank - this job is on the rotary (Rotary Projection lays a part round its axis)")
    if tris is None:
        raise ValueError("pick the part (a body): its triangles come from the window")
    if machine not in (None, ""):                       # TASK_015: named before any work, refused by name if it is neither machine
        from .post import redline as RL
        if RL.machine_id(machine) == RL.TANGO_ID:
            rec["machine"] = RL.TANGO_ID
        else:
            rec.pop("machine", None)                    # Cash: no key, exactly the recipe every Cash job has
    triangles = np.asarray(tris, float).reshape(-1, 3, 3)
    if len(triangles):
        local = triangles - triangles.reshape(-1, 3).mean(axis=0)
        volume = abs(float(np.einsum("ij,ij->i", local[:, 0], np.cross(local[:, 1], local[:, 2])).sum() / 6.0))
    else:
        volume = 0.0
    if not np.isfinite(triangles).all() or not np.isfinite(volume) or volume <= 1e-12:
        raise ValueError(f"{label or 'the part'} has no solid to lay - pick a body with volume")
    st = rec["stock"]
    w, h, t = float(st["w"]), float(st["h"]), float(st["t"])
    from .units import parse
    mo, sp = parse(moat) if moat not in (None, "") else TS.MOAT, sprues not in (False, "false", "no", 0)
    best = chosen = None
    scored = 0
    for Tb, M, li in TS.lay_candidates(tris, w, h, t, grain=grain, up=up):
        sx, sy, sz = np.ptp(Tb.reshape(-1, 3), axis=0)
        required = [sx + 2 * (mo + TS.WALL_MIN), sy + 2 * (mo + TS.WALL_MIN), sz + 2 * TS.SKIN_MIN]
        misses = [max(0.0, a - b) for a, b in zip(required, (w, h, t))]
        probs = []
        if max(misses) > 1e-9:
            probs = [f"the blank must be at least {required[0]:.3f} x {required[1]:.3f} x {required[2]:.3f} in "
                     f"including the {mo:g} in moat, {TS.WALL_MIN:g} in frame and {TS.SKIN_MIN:g} in skin on each face; "
                     f"misses by X {misses[0]:.3f}, Y {misses[1]:.3f}, thickness {misses[2]:.3f} in"]
        else:
            try:
                ZA, ZB, cover, top, bot, ring, hi = TS.heightmaps(Tb, w, h, t, res=res, parting=parting,
                    overlap=overlap if overlap not in (None, "") else TS.OVERLAP, moat=mo, sprues=sp)
                if overlap in (None, ""):
                    ov = auto_overlap(hi, t)
                    if abs(ov - hi["overlap"]) > 1e-9:
                        ZA, ZB, cover, top, bot, ring, hi = TS.heightmaps(Tb, w, h, t, res=res, parting=parting, overlap=ov, moat=mo, sprues=sp)
                rough_tools, finish_tools = side_tools(hi, t, "the overlap" if overlap in (None, "") else "the typed overlap")
                probs = TS.fit_problems(hi, w, h, t, ring, cover, rec.get("holddown"))
                if not probs:
                    moat_problem = TS.moat_access_problem(ZA, ZB, cover, hi, rough_tools)
                    if moat_problem:
                        probs = [moat_problem]
            except ValueError as e:
                probs = [str(e)]
        if not probs:
            cost = TS.lay_cost(Tb, top, bot, cover, hi, t, finish_tools, models=(ZA, ZB))
            scored += 1
            grain_axis = "y" if h >= w else "x"
            # #196: a pose whose detail the 1/4 ball cannot reach (its Detail would fail the 3 % audit) ranks after every one that can
            detail_over = max(cost["detail_lost_a"], cost["detail_lost_b"]) > TS.DETAIL_LOST_MAX
            rank = (detail_over, round(cost["total"], 10), li.get("grain_axis") != grain_axis)
            if chosen is None or rank < chosen[0]:
                chosen = (rank, Tb, M, li, ZA, ZB, cover, top, bot, ring, hi, cost)
            continue
        score = (max(misses), sum(misses), len(probs))
        if best is None or score < best[0]:
            best = (score, li, probs)
    if chosen is None:
        _, li, probs = best
        # #209: say which blank was checked - the job's, from its last Setup (a Setup typed in the window but refused or not run
        # leaves the old one: Sawyer's arm_scroll_R was checked against a 2 in blank while he had typed 2.813)
        raise ValueError(f"the laid part does not fit the job's blank {w:g} x {h:g} x {t:g} in (from its last Setup - run Setup again "
                         f"if that is not the blank you typed); best orientation up {li['up']}, grain {li['grain']} "
                         f"({li['size'][0]:.3f} x {li['size'][1]:.3f} x {li['size'][2]:.3f} in): " + "; ".join(probs))
    _, Tb, M, li, ZA, ZB, cover, top, bot, ring, hi, cost = chosen
    if cost["undercut_cells"] > 0:                      # R04 (Dory 11-20): a two-sided part cannot overhang the blank between
        raise ValueError(                               # its two faces - refuse it by name using the engine's own tolerance
            f"the laid part has an overhang neither side can reach ({cost['undercut_cells']} cells, up to "
            f"{cost['undercut_max']:.3f} in deep): a two-sided part cannot overhang the blank between its two faces - "
            "split the part, choose a different up/grain pose, or cut it another way")

    detail_said = ""
    if cost["detail_lost_a"] or cost["detail_lost_b"]:              # #196: what the 1/4 detail ball cannot reach on this pose
        detail_said = (f"; detail out of the 1/4 ball's reach: A {cost['detail_lost_a']:.1%} / B {cost['detail_lost_b']:.1%} of the "
                       f"surface ({'auto: the lowest of ' + str(scored) + ' poses' if (grain in (None, '', 'auto') and up in (None, '', 'auto')) else 'this pose'})")
        if chosen[0][0]:
            detail_said += (f". WARNING: over {TS.DETAIL_LOST_MAX:.0%} on a side - its Detail will likely fail the 3 % uncut audit; "
                            "type the grain and up (R4's lay) or a thinner part")
    keep = cover | hi.pop("sprue_mask")                         # what the ops leave standing: the part + its sprues
    os.makedirs(self.store.p(doc, "assets"), exist_ok=True)
    res_in = float(hi["res"])
    bufA, bufB = ZA.astype(np.float32), ZB.astype(np.float32)
    hsh = hashlib.sha256(bufA.tobytes() + bufB.tobytes() + json.dumps([bufA.shape, res_in, li["matrix"]]).encode()
                         + np.packbits(keep).tobytes()).hexdigest()
    made = time.strftime("%Y-%m-%d %H:%M:%S")
    files = {}
    for side, buf in (("a", bufA), ("b", bufB)):
        rel = f"assets/model_{hsh[:10]}_{side}.npy"
        np.save(self.store.p(doc, *rel.split("/")), buf)
        np.save(self.store.p(doc, *rel[:-4].split("/")) + "_cover.npy", keep)
        meta = dict(res_in=res_in, absolute=True, origin="blank front-left corner", made=made,
                    side="A: from the top" if side == "a" else "B: from the bottom, in the top view's orientation (the bottom setup mirrors it)")
        with open(self.store.p(doc, *rel[:-4].split("/")) + ".json", "w", encoding="utf-8") as f:
            json.dump(meta, f)
        files[side] = rel
    part_rel = f"assets/laid_{hsh[:10]}.npy"                     # the laid part itself (blank frame) - the two-sided check's reference
    np.save(self.store.p(doc, *part_rel.split("/")), Tb.astype(np.float64))
    lay_rec = dict(cost=cost, candidates_scored=scored, matrix=li["matrix"], grain=li["grain"], grain_from=li["grain_from"], up=li["up"], up_from=li["up_from"],
                   size=li["size"], thickness=hi["thickness"], skin_top=li["skin_top"], skin_bottom=li["skin_bottom"],
                   parting=hi["parting"], parting_default=hi["parting_default"], best_parting=hi["best_parting"], overlap=hi["overlap"],
                   side_depth_a=hi["side_depth_a"], side_depth_b=hi["side_depth_b"], moat=hi["moat"], sprues=hi["sprues"],
                   clip_left_max=hi["clip_left_max"], clip_left_cells=hi["clip_left_cells"], part=part_rel, flip="about Y (the blank's Y edge)",
                   registration=("squared blank; side A: X0 Y0 = the front-left FENCE corner, the blank's front-left corner on the 2x3x4 block, "
                                 "Z0 = the blank top. Side B: turn the blank over END FOR END about its Y edge - the front edge stays on "
                                 "the front fence, the old RIGHT end goes against the block; Z0 = touch off again on the new top (the old bottom)"))
    rec["model"] = dict(file=files["a"], file_b=files["b"], sha256=hsh, res=res_in, label=label or "part (laid on the blank)",
                        source="design, laid flat on the blank (two-sided)", deepest=hi["side_depth_a"], deepest_b=hi["side_depth_b"],
                        footprint=hi["footprint"], triangles=int(len(Tb)), covered_pct=hi["covered_pct"], outside="moat", lay=lay_rec)
    # the ops' boundary: the part + its moat (the frame and its screws are never passed over - CozyCheck's keep-outs, 10-23)
    zone = TS.zone_vectors(cover, ring, res_in)
    zobj = dict(type="vectors", id="laid_zone", label="the laid part + its moat (Lay Part on Blank)", vectors=zone)
    zi = next((i for i, o in enumerate(rec["objects"]) if o["id"] == "laid_zone"), None)
    if zi is None:
        rec = J.add_object(rec, zobj, self.store, doc)
    else:
        rec["objects"][zi] = zobj
    added = []
    rough_tools, finish_tools = side_tools(hi, t)
    _, overlap_note = TS.ball_overlap(hi["overlap"], _biggest_ball(finish_tools),
                                      "the overlap" if overlap in (None, "") else "the typed overlap")
    if overlap_note:
        rec["model"]["lay"]["overlap_note"] = overlap_note
    if ops:
        from .vector import workspace as W
        have = {o.get("label") for o in rec["ops"]}
        for lbl, typ, face, kind in SIDE_OPS:
            d = hi["side_depth_a"] if face == "top" else hi["side_depth_b"]
            side_index = 0 if face == "top" else 1
            if lbl in have:
                from .vector import bits as B
                old = next(o for o in rec["ops"] if o.get("label") == lbl)
                tool = int(old.get("tool") or (rough_tools if kind == "rough" else finish_tools)[side_index])
                if kind == "rough" and B.reach(tool) < d - 1e-6:
                    old["tool"] = rough_tools[side_index]
                elif kind != "rough":
                    limit = round(B.reach(tool) - (0.025 if kind in ("detail", "carving") else 0.005), 4)
                    if d > limit and (old.get("depth") is None or float(old["depth"]) > limit):
                        old["depth"] = limit
                W.helper_op(self, rec, old, [])
                continue
            if kind in ("detail", "carving"):
                if kind == "detail" and finish_tools[side_index] == DETAIL_TOOL:
                    continue                           # the finish is the 1/4 ball already
                from .vector import bits as B
                tool_, extra = (DETAIL_TOOL, DETAIL) if kind == "detail" else (CARVING_TOOL, CARVING)
                op = dict(type=typ, objects=["laid_zone"], label=lbl, face=face, tool=tool_,
                          depth=round(min(B.reach(tool_) - 0.025, d), 4), **extra)
                rec = J.add_op(rec, op)
                W.helper_op(self, rec, rec["ops"][-1], [])
                added.append(rec["ops"][-1]["id"])
                continue
            tool = rough_tools[side_index] if kind == "rough" else finish_tools[side_index]
            op = dict(type=typ, objects=["laid_zone"], label=lbl, face=face, tool=tool)
            if kind == "finish":
                from .vector import bits as B
                if d > B.reach(tool) - 0.005:
                    op["depth"] = round(B.reach(tool) - 0.005, 4)
            if kind == "rough":
                op.update(ROUGH)                   # allowance 0: the flat bit leaves the walls exact (no ball fillet strip at the parting line)
            rec = J.add_op(rec, op)
            W.helper_op(self, rec, rec["ops"][-1], [])                 # the helper must accept it (a bad op is refused before it is stored)
            added.append(rec["ops"][-1]["id"])
    clip_said = ""
    if hi["clip_left_cells"]:                                   # R05b: the plan leaves wood neither side reaches - say so (patch A, not applied to the shared repo)
        clip_said = (f". WARNING: this plan leaves wood neither side reaches: up to {hi['clip_left_max']:.3f} in over "
                     f"{hi['clip_left_cells']} cells - lower the parting, raise the overlap, or type the depth Fusion used")
    v, _, _ = self.store.save_recipe(doc, rec)
    pic = self.store.p(doc, "assets", f"model_{hsh[:10]}.png")
    from .cam_more_api import _height_picture
    _height_picture(np.hstack([ZA, np.full((ZA.shape[0], 3), ZA.min()), ZB[:, ::-1]]), res_in, pic,
                    f"{doc} - side A from above | side B from below ({hi['side_depth_a']} / {hi['side_depth_b']} in deep)")
    return dict(version=v, model={k: v_ for k, v_ in rec["model"].items()}, ops_added=added, picture=pic,
                **({"machine": rec["machine"]} if "machine" in rec else {}),
                said=(f"laid flat: {li['size'][0]:.3f} x {li['size'][1]:.3f} x {li['size'][2]:.3f} in; blank {w:g} x {h:g} x {t:g} in, grain "
                      f"along {'X' if w > h and TS._vec(grain, 'grain') is None and TS._vec(up, 'up') is None else 'Y'}; parting {hi['parting']:.3f} in below the top, each side cuts {hi['overlap']:g} in past it (A {hi['side_depth_a']:.3f}, "
                      f"B {hi['side_depth_b']:.3f} in deep); {len(hi['sprues'])} sprues; screws clear on both sides"
                      + (f". NOTE: {overlap_note}" if overlap_note else "") + detail_said + clip_said))


def _side_programs(self, doc):
    from .vector import workspace as W
    t = W.tree(self, doc)
    st = W.load_state(self, doc)
    a, b = [], []
    for s in t["setups"]:
        for q in s["programs"]:
            if q["light"] != "green":
                fails = (st.get(q["id"]) or {}).get("fails") or []
                why = f" ({'; '.join(str(x) for x in fails[:3])})" if q["light"] == "red" and fails else ""
                raise RuntimeError(f"{q['id']} is {q['light']}{why} - generate both sides green first")
        if s["id"] == "S-blank":
            a = s["programs"]
        elif s["id"] == "S-bottom":
            b = s["programs"]
    return a, b


@write
def mfg_two_sided_check(self, doc, res=0.01):
    """A then B in one block of wood (ladder #169): side A's programs cut its top, side B's (turned over about Y) its bottom; compared
    with the laid part - max gouge, stock left (distance from the wood to the part), the parting line, the moat, the sprues, the
    programs' Masso times - and a picture of the simulated part. res and all distances are inches; times are minutes."""
    from .vector import two_sided as TS
    from .vector import workspace as W
    rec = self.store.recipe(doc)
    lay = (rec.get("model") or {}).get("lay")
    if not lay:
        raise ValueError(f"{doc}: no part laid on the blank (SETUP > Lay Part on Blank)")
    st = W.load_state(self, doc)
    a, b = _side_programs(self, doc)
    if not a or not b:
        raise RuntimeError("both sides need their programs (side A on the top, side B on the bottom face)")
    fa_files = [st[q["id"]]["file"] for q in a]
    fb_files = [st[q["id"]]["file"] for q in b]
    s0 = rec["stock"]
    rect = (float(s0["x"]), float(s0["y"]), float(s0["x"]) + float(s0["w"]), float(s0["y"]) + float(s0["h"]))
    t = float(s0["t"])
    Tb = np.load(self.store.p(doc, *lay["part"].split("/")))
    fa, top_w, bot_w = TS.simulate(fa_files, fb_files, rect, t, res)
    out, maps = TS.compare(Tb, rect, t, top_w, bot_w, res, lay["parting"], lay["overlap"], lay["moat"], lay["sprues"], fa)
    times = dict(A=[(q["file"], (st[q["id"]].get("masso_min"))) for q in a], B=[(q["file"], (st[q["id"]].get("masso_min"))) for q in b])
    out["minutes"] = dict(A=round(sum(x or 0 for _, x in times["A"]), 1), B=round(sum(x or 0 for _, x in times["B"]), 1), programs=times)
    run = self.store.p(doc, "cam", "vector", "two-sided-" + time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(run, exist_ok=True)
    pic = TS.picture(os.path.join(run, "two_sided_simulated_part.png"), top_w, bot_w, maps, rect,
                     f"{doc}: side A then side B, simulated in wood - max gouge {max(out['max_gouge_top'], out['max_gouge_bottom']):.4f} in, "
                     f"stock left max {out['stock_left']['max']:.4f} (at the parting line {out['parting_line']['max_left']:.4f})")
    out["picture"] = pic
    with open(os.path.join(run, "two_sided_check.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, default=str)
    return out


for _fn, _kind in ((mfg_lay, "write"), (mfg_two_sided_check, "write")):
    _fn.cozy_kind = _kind
    COMMANDS[_fn.__name__] = _fn
    _attach(_fn)
