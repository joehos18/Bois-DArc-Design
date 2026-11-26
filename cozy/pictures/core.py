"""Making pictures: fast drafts (Z-Image Turbo) -> pick one -> full quality (Qwen-Image 2512) with the same prompt and seed;
edits of Joe's own photo or sketch (Qwen-Image-Edit 2511). Every picture is saved with its prompt, model, licence and OK-to-sell.
Then one click sends a picture on: Cozy Create (relief -> heightmap gate -> library), Hi3D (through Cozy Create's budget), or the
window's Picture Trace."""
import os
import secrets
import threading
import time

from . import comfy, presets, store, workflows as wf

ENGINE = "Area51 RTX 3090 (ComfyUI, local)"
IDLE_FREE_S = 600                                    # the 3090 is shared with Piper's workers: let go of the models after 10 idle min
_timer = None
_run_lock = threading.Lock()                         # one picture at a time on the card


def _seed(seed):
    if seed in (None, "", -1, "-1", "random"):
        return secrets.randbelow(2 ** 31 - 1)
    return int(seed)


def _idle_free():
    global _timer
    if _timer is None:
        import atexit
        atexit.register(comfy.free)                  # a short-lived script (a proof, a test run) lets go of the 3090 when it ends
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(IDLE_FREE_S, comfy.free)
    _timer.daemon = True
    _timer.start()


def _wait_for_card(ctx):
    """another program busy on the 3090 (Piper workers) and our engine idle -> wait, up to 10 min"""
    t0 = time.time()
    while time.time() - t0 < 600:
        g = comfy.gpu_free_mib()
        if not g or g["util"] < 40 or g["free_mib"] > 20000:
            return
        ctx.progress(3, f"the 3090 is busy ({g['util']} %, {g['free_mib']} MiB free) - waiting for it")
        time.sleep(10)
        if ctx.cancelled:
            raise RuntimeError("cancelled")


def _generate(ctx, graph, meta, pct0, pct1, label):
    with _run_lock:
        t = time.time()
        span = max(1.0, pct1 - pct0)
        est = 30.0 if meta["kind"] == "draft" else 150.0
        out = comfy.run(graph, progress=lambda s: ctx.progress(min(pct1 - 1, pct0 + span * min(0.95, s / est)), f"{label} ({int(s)} s)"),
                        cancelled=lambda: ctx.cancelled)
        meta["seconds"] = round(time.time() - t, 1)
    if not out:
        raise RuntimeError("the picture engine gave back no picture")
    return store.save(out[0][0], meta)


def _meta(kind, prompt, seed, by, **kw):
    m = wf.MODELS["draft" if kind == "draft" else ("edit" if kind == "edit" else "final")]
    return dict(kind=kind, prompt=prompt, seed=seed, model=m["label"], model_file=m["unet"], licence=m["licence"],
                model_source=m["source"], text_encoder=m["encoder_licence"], ok_to_sell=m["ok_to_sell"],
                licence_note=("Apache-2.0 model run on Joe's own machine: the picture is Joe's to use and sell. "
                              "No cloud service, no credits, no account."), engine=ENGINE, by=by, **kw)


def drafts(cozy, prompt=None, style="relief", subject="", motif="none", text="", room="", aspect="", n=4, seed=None):
    """JOB: n fast drafts (Z-Image Turbo, about 20 s each) with seeds kept -> their records"""
    prompt = (prompt or "").strip() or presets.build(style, subject, motif, text, room)
    aspect = aspect or presets.STYLES.get(style, presets.STYLES["free"])["aspect"]
    if aspect not in wf.ASPECTS:
        raise ValueError(f"aspect {aspect!r}: have {sorted(wf.ASPECTS)}")
    n = max(1, min(8, int(n)))
    s0 = _seed(seed)
    by = cozy.caller

    def work(ctx):
        ctx.progress(1, "starting the picture engine on Area51's 3090")
        comfy.ensure()
        _wait_for_card(ctx)
        recs = []
        try:
            _draft_loop(ctx, recs)
        finally:
            _idle_free()
        return dict(pictures=recs, prompt=prompt, next="pick one -> pictures_final (same prompt and seed, full quality)")

    def _draft_loop(ctx, recs):
        for i in range(n):
            s = (s0 + i) % (2 ** 31 - 1)
            meta = _meta("draft", prompt, s, by, style=style, motif=motif, subject=subject, aspect=aspect)
            recs.append(_generate(ctx, wf.text_to_image("draft", prompt, s, aspect), meta, 5 + 90 * i / n, 5 + 90 * (i + 1) / n,
                                  f"draft {i + 1} of {n}"))

    return cozy.submit(work, kind="Pictures: drafts", time_limit=1800)


def final(cozy, from_id="", prompt=None, seed=None, aspect="", style="", subject="", motif="none", text="", room="", steps=None):
    """JOB: one full-quality picture (Qwen-Image 2512, about 2 min) - from a draft (its prompt + seed) or from words"""
    base = store.item(from_id) if from_id else {}
    if base and base.get("kind") == "edit":
        raise ValueError("an edit has no text-only recipe to make again - run the edit again at full steps instead")
    prompt = (prompt or "").strip() or base.get("prompt") or presets.build(style or "relief", subject, motif, text, room)
    s = _seed(seed if seed not in (None, "") else base.get("seed"))
    style = style or base.get("style", "free")
    aspect = aspect or base.get("aspect") or presets.STYLES.get(style, presets.STYLES["free"])["aspect"]
    if aspect not in wf.ASPECTS:
        raise ValueError(f"aspect {aspect!r}: have {sorted(wf.ASPECTS)}")
    by = cozy.caller

    def work(ctx):
        ctx.progress(1, "starting the picture engine on Area51's 3090")
        comfy.ensure()
        _wait_for_card(ctx)
        meta = _meta("final", prompt, s, by, style=style, motif=base.get("motif", motif), subject=base.get("subject", subject),
                     aspect=aspect, parent=from_id or None, steps=int(steps or wf.MODELS["final"]["steps"]))
        try:
            rec = _generate(ctx, wf.text_to_image("final", prompt, s, aspect, steps=steps), meta, 5, 98, "full quality")
        finally:
            _idle_free()
        return dict(picture=rec)

    return cozy.submit(work, kind="Pictures: full quality", time_limit=1800)


def edit(cozy, pictures, mode="to_relief", extra="", room="", seed=None, steps=None, mine=True):
    """JOB: Joe's photo / sketch (1 to 3 files or picture ids) -> an edited picture (Qwen-Image-Edit 2511, about 2 min)"""
    if isinstance(pictures, str):
        pictures = [p for p in pictures.replace(";", "\n").splitlines() if p.strip()]
    paths = []
    for p in pictures:
        p = p.strip().strip('"')
        if not os.path.isfile(p):
            p = store.item(p)["path"]
        paths.append(p)
    if not 1 <= len(paths) <= 3:
        raise ValueError("an edit takes 1 to 3 pictures")
    prompt = presets.build_edit(mode, extra, room)
    s = _seed(seed)
    mine = mine if isinstance(mine, bool) else str(mine).lower() in ("1", "true", "yes", "on")
    by = cozy.caller

    def work(ctx):
        ctx.progress(1, "starting the picture engine on Area51's 3090")
        comfy.ensure()
        _wait_for_card(ctx)
        ctx.progress(4, "sending the picture(s) to Area51")
        names = [comfy.upload(p) for p in paths]
        meta = _meta("edit", prompt, s, by, mode=mode, subject=extra or presets.EDITS[mode]["label"], sources=paths,
                     steps=int(steps or wf.MODELS["edit"]["steps"]))
        if not mine:
            meta["ok_to_sell"] = False
            meta["licence_note"] = "made from a picture that is not Joe's own: NOT to sell unless its owner allows it"
        else:
            meta["licence_note"] += " The starting picture is Joe's own photo / sketch."
        try:
            rec = _generate(ctx, wf.edit(prompt, names, s, steps=steps), meta, 6, 98, f"edit: {presets.EDITS[mode]['label']}")
        finally:
            _idle_free()
        return dict(picture=rec)

    return cozy.submit(work, kind="Pictures: edit", time_limit=1800)


def use(cozy, pid, to="relief", width_in=8.0, depth_in=0.25, crop=True, box=None, name=None):
    """a picture -> the next step. relief = Cozy Create (Marigold, free) -> heightmap gate -> library; hi3d = Cozy Create's Hi3D
    (only when Joe's budget allows credits); trace = the window's Trace Picture dialog (vectors); create = open Cozy Create with it"""
    rec = store.item(pid)
    src, used_box = rec["path"], None
    crop = crop if isinstance(crop, bool) else str(crop).lower() in ("1", "true", "yes", "on")
    if isinstance(box, str) and box.strip():
        box = [int(float(v)) for v in box.replace(" ", "").split(",")]
    if to in ("relief", "hi3d", "create") and (crop or box):
        src, used_box = store.cropped(rec, box)
    name = name or store.slug(rec.get("subject") or rec.get("prompt"), 30).replace(" ", "_")
    if to == "relief":
        job = cozy.cozy_create(src, engine="marigold", width_in=float(width_in), depth_in=float(depth_in), name=name)
        return dict(to=to, job=job, picture=src, box=used_box, next="follow the job: its result is the relief + its GATE picture")
    if to == "hi3d":
        job = cozy.cozy_create(src, engine="hi3d", width_in=float(width_in), depth_in=float(depth_in), name=name)
        return dict(to=to, job=job, picture=src, box=used_box, cost="1 Hi3D credit")
    if to in ("trace", "create"):
        return dict(to=to, picture=src, box=used_box, window="ui.trace" if to == "trace" else "cozy.create")
    raise KeyError(f"no step {to!r}: relief / hi3d / trace / create")
