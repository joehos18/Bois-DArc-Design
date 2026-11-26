r"""CREATE in Bois D'Arc Design (Joe 10-20: "I want it to be integrated with Piper somehow so basically we can do everything in one place"):
the CREATE workspace's engine commands. Pictures are the pictures_* commands (Area51's 3090, our own ComfyUI); these add the
rest, with Piper Studio on Area51 as the engine behind them (engine\cozy_api.py there, Piper's own engines + GPU lock):

  create_status       the picture engine, Piper, and the relief engines (what each costs) in one answer
  create_relief       a picture -> relief: Cozy Create (Marigold, free / Hi3D, 1 credit when allowed) -> heightmap gate -> library
  create_mesh         JOB: a picture -> 3D mesh (TRELLIS.2 in Piper) -> STL in mm, Z up, sized -> ready to insert as a part
  create_upscale      JOB: a picture -> upscaled (SeedVR2 in Piper) -> a new picture in Pictures with its record
  create_gallery      Piper's gallery (pictures, meshes, reliefs - never videos), newest first, searchable
  create_gallery_get  one gallery item's file (or thumbnail) copied to this machine
  create_gallery_add  a gallery picture into Pictures (with a record) so it can go on to relief / 3D / trace
No video here (Joe 10-20: "leave that separate")."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import os
import re
import shutil
import time

from .core.api import COMMANDS, UI, Cozy

PANEL = ("Create", None)
# what Piper's gallery models are, for OK to sell on a picture brought in from the gallery
SELLABLE_MODELS = ("z_image", "z-image", "qwen", "seedvr", "trellis", "flux_schnell", "flux1-schnell", "wan")


def _attach(fn, kind, job=False):
    fn.cozy_kind = kind
    if job:
        fn.cozy_job = True
    COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _picture(p):
    """a picture id from Pictures or a file -> (path, record or None)"""
    from .pictures import store
    p = (p or "").strip().strip('"')
    if p and os.path.isfile(p):
        return p, None
    rec = store.item(p)
    return rec["path"], rec


def _cache():
    from .libs.shop import SHOPDATA
    d = os.path.join(SHOPDATA, "piper_cache")
    os.makedirs(d, exist_ok=True)
    return d


def create_status(self):
    """the picture engine (Area51 3090), Piper Studio (its Bois D'Arc Design door) and the relief engines, without starting anything"""
    from .pictures import comfy, piper, store
    from .relief import create
    return dict(pictures=comfy.status(), piper=piper.status(), relief_engines=create.options(), folder=store.root())


def create_relief(self, picture, engine="marigold", width_in=8.0, depth_in=0.25, crop=True, name=""):
    """a picture (id or file) -> relief through Cozy Create: marigold (Area51, free) or hi3d (1 credit, only when Joe's budget allows)
    -> heightmap gate at the real size -> relief library (then SCULPT can open it). Cropped to the carving first"""
    from .units import parse
    from .pictures import core, store
    if engine not in ("marigold", "hi3d"):
        raise KeyError("engine: marigold or hi3d")
    path, rec = _picture(picture)
    if rec is None:                                      # a file: give it a record so the crop and the result can be traced back
        rec = self.pictures_add(path, source="photo", subject=os.path.splitext(os.path.basename(path))[0])
    crop = crop if isinstance(crop, bool) else str(crop).lower() in ("1", "true", "yes", "on")
    return core.use(self, rec["id"], "relief" if engine == "marigold" else "hi3d", float(parse(width_in)), float(parse(depth_in)),
                    crop, None, name or None)


def _glb_to_stl(glb, stl, size_mm, axis):
    """TRELLIS's GLB (Y up, unscaled) -> STL in mm, Z up, the largest side (or the chosen axis) = size_mm, sitting on Z = 0"""
    import numpy as np
    import trimesh
    m = trimesh.load(glb, force="mesh")
    m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))    # glTF +Y up -> our +Z up
    ext = m.extents
    ref = {"x": ext[0], "y": ext[1], "z": ext[2]}.get(axis, float(max(ext)))
    if ref <= 0:
        raise RuntimeError("the mesh came back empty")
    m.apply_scale(size_mm / ref)
    b = m.bounds
    m.apply_translation([-(b[0][0] + b[1][0]) / 2, -(b[0][1] + b[1][1]) / 2, -b[0][2]])
    m.export(stl)
    return dict(faces=int(len(m.faces)), size_mm=[round(float(v), 2) for v in m.extents], watertight=bool(m.is_watertight))


def create_mesh(self, picture, size="6", axis="max", name=""):
    """JOB: a picture (id or file) -> 3D mesh with TRELLIS.2 in Piper (about 1-3 min) -> GLB + STL (mm, Z up; the largest side
    or axis x / y / z = size inches) beside the picture in Pictures, with a record -> insert it as a part"""
    from .units import parse
    from .pictures import piper, store
    path, rec = _picture(picture)
    size_mm = float(parse(size)) * 25.4
    if not 0.1 * 25.4 <= size_mm <= 48 * 25.4:
        raise ValueError("size: 0.1 to 48 in")
    if axis not in ("max", "x", "y", "z"):
        raise ValueError("axis: max, x, y or z")
    by = self.caller
    stem = store.slug(name or (rec or {}).get("subject") or os.path.splitext(os.path.basename(path))[0], 40)

    def work(ctx):
        ctx.progress(1, "cutting the subject out of its background")
        cut = os.path.join(_cache(), f"cut_{os.getpid()}_{int(time.time() * 1000)}.png")
        store.cutout_square(path, cut)
        ctx.progress(2, "sending the picture to Piper on Area51")
        r = piper.run_job("mesh", cut, progress=lambda s, note: ctx.progress(min(90, 5 + s / 2), f"TRELLIS.2: {note} ({int(s)} s)"),
                          cancelled=lambda: ctx.cancelled, name=stem)
        day = _RD.job_date()
        d = os.path.join(store.root(), day)
        os.makedirs(d, exist_ok=True)
        base = os.path.join(d, f"{time.strftime('%H%M%S')} {stem} 3D")
        piper.download(f"/api/cozy/output/{r['id']}", base + ".glb")
        ctx.progress(94, "STL in mm, Z up")
        info = _glb_to_stl(base + ".glb", base + ".stl", size_mm, axis)
        rec_out = dict(kind="mesh", subject=stem, source=path, source_id=(rec or {}).get("id"), glb=base + ".glb", stl=base + ".stl",
                       model="TRELLIS.2 (in Piper, Area51)", licence=r["engine"]["licence"], ok_to_sell=r["engine"]["ok_to_sell"],
                       seconds=r.get("seconds"), piper_job=r["id"], by=by, made=time.strftime("%Y-%m-%d %H:%M:%S"), **info)
        import json
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump(rec_out, f, indent=1)
        return rec_out

    return self.submit(work, kind="Create: picture -> 3D", time_limit=3000)


def create_upscale(self, picture, short_side=2160):
    """JOB: a picture (id or file) -> upscaled with SeedVR2 in Piper (Apache-2.0) to short_side pixels -> a new picture in Pictures
    (kind upscale; OK to sell follows the picture it came from)"""
    from .pictures import piper, store
    path, rec = _picture(picture)
    short_side = int(short_side)
    if not 512 <= short_side <= 4096:
        raise ValueError("short_side: 512 to 4096 pixels")
    short_side -= short_side % 2
    by = self.caller

    def work(ctx):
        ctx.progress(2, "sending the picture to Piper on Area51")
        r = piper.run_job("upscale", path, progress=lambda s, note: ctx.progress(min(90, 5 + s), f"SeedVR2: {note} ({int(s)} s)"),
                          cancelled=lambda: ctx.cancelled, resolution=short_side, name=os.path.basename(path))
        tmp = os.path.join(_cache(), f"up_{r['id']}.png")
        piper.download(f"/api/cozy/output/{r['id']}", tmp)
        with open(tmp, "rb") as f:
            png = f.read()
        os.remove(tmp)
        ok = (rec or {}).get("ok_to_sell", False) and r["engine"]["ok_to_sell"] is True
        meta = dict(kind="upscale", prompt=(rec or {}).get("prompt", ""), subject=((rec or {}).get("subject") or os.path.basename(path)),
                    seed=None, model="SeedVR2 3B (in Piper, Area51)", licence=r["engine"]["licence"], ok_to_sell=bool(ok),
                    source=path, source_id=(rec or {}).get("id"), short_side=short_side, seconds=r.get("seconds"), by=by,
                    licence_note=("SeedVR2 is Apache-2.0; OK to sell follows the picture it came from" if rec else
                                  "a file with no record: check where it came from before selling"))
        return dict(picture=store.save(png, meta))

    return self.submit(work, kind="Create: upscale", time_limit=2400)


def create_gallery(self, type="all", q="", limit=60):
    """Piper's gallery on Area51: pictures, meshes and reliefs (never videos), newest first; q searches prompt / file / pipeline"""
    from .pictures import piper
    import urllib.parse
    if type not in ("all", "image", "mesh", "relief"):
        raise ValueError("type: all, image, mesh or relief")
    qs = urllib.parse.urlencode(dict(type=type, q=q or "", limit=max(1, min(300, int(limit)))))
    r = piper.get(f"/api/cozy/gallery?{qs}")
    rows = [dict(id=x["id"], filename=x.get("filename"), type=x.get("type"), pipeline=x.get("pipeline"), prompt=(x.get("prompt") or "")[:300],
                 model=x.get("model"), created=x.get("created_at"), resolution=x.get("resolution"), seed=x.get("seed"),
                 has_thumb=bool(x.get("thumbnail_path")), exists=x.get("exists")) for x in r["rows"]]
    return dict(count=len(rows), rows=rows)


def create_gallery_get(self, id, thumb=False):
    """one gallery item's file (thumb = its small picture) copied to this machine -> its local path (cached)"""
    from .pictures import piper
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(id)):
        raise KeyError(f"no gallery item {id!r}")
    thumb = thumb if isinstance(thumb, bool) else str(thumb).lower() in ("1", "true", "yes", "on")
    d = os.path.join(_cache(), "thumbs" if thumb else "files")
    os.makedirs(d, exist_ok=True)
    have = [f for f in os.listdir(d) if f.startswith(f"{id}.")]
    if have:
        return dict(path=os.path.join(d, have[0]), cached=True)
    tmp = os.path.join(d, f"{id}.download")
    b, ctype = piper._req("GET", f"/api/cozy/gallery/{id}/file?thumb={1 if thumb else 0}", timeout=300)
    ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "model/gltf-binary": ".glb"}.get(ctype.split(";")[0], "")
    if not ext:
        ext = ".glb" if b[:4] == b"glTF" else (".png" if b[:4] == b"\x89PNG" else ".jpg" if b[:2] == b"\xff\xd8" else ".bin")
    out = os.path.join(d, f"{id}{ext}")
    from . import safefile as SF
    SF.save_bytes(out, b)                                   # (T3d: the one safe save; `tmp` is no longer written)
    return dict(path=out, cached=False)


def create_gallery_add(self, id):
    """a gallery PICTURE into Pictures (copied, with a record: OK to sell when Piper's model is one of the open-licence ones)"""
    from .pictures import store
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(id)):
        raise KeyError(f"no gallery picture {id!r}")
    rows = self.create_gallery(q="", limit=300)["rows"]
    row = next((x for x in rows if x["id"] == id), None)
    if row is None or row["type"] != "image":
        raise KeyError(f"no gallery picture {id!r}")
    src = self.create_gallery_get(id)["path"]
    with open(src, "rb") as f:
        png = f.read()
    model = (row.get("model") or "").lower()
    ok = any(k in model for k in SELLABLE_MODELS)
    meta = dict(kind="added", source="piper", prompt=row.get("prompt", ""), subject=row.get("filename"), seed=row.get("seed"),
                model=f"{row.get('model')} (Piper gallery)", licence="open licence model" if ok else "check the model's licence",
                ok_to_sell=ok, piper_id=id, by=self.caller,
                licence_note="made by Piper with an open-licence model" if ok else "Piper's record does not show an open-licence model")
    if not png.startswith(b"\x89PNG"):
        from PIL import Image
        import io
        b = io.BytesIO()
        Image.open(io.BytesIO(png)).convert("RGB").save(b, "PNG")
        png = b.getvalue()
    return store.save(png, meta)


_attach(create_status, "read")
_attach(create_relief, "shop")
_attach(create_mesh, "job", True)
_attach(create_upscale, "job", True)
_attach(create_gallery, "read")
_attach(create_gallery_get, "read")
_attach(create_gallery_add, "shop")
