r"""Where pictures go: /path/to/shop-drive\1 Joes Folder\Our Cozy Shop\Pictures\<MM-DD-YYYY>\ - each PNG with a sidecar <same name>.json that
records the prompt, model, licence, seed and "OK to sell", so any picture can be made again or explained later. A sandboxed
engine (COZY_SHOPDATA set: tests, smoke runs, window walks) keeps its pictures under its own shopdata and never writes Joe's Drive."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import json
import os
import re
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..libs.shop import SHOPDATA

DRIVE = r"/path/to/shop-drive\1 Joes Folder\Our Cozy Shop\Pictures"


def root():
    if os.environ.get("COZY_PICTURES_DIR"):
        return os.environ["COZY_PICTURES_DIR"]
    if os.environ.get("COZY_SHOPDATA") or not os.path.isdir(os.path.dirname(DRIVE)):
        return os.path.join(SHOPDATA, "pictures")
    return DRIVE


def slug(s, n=40):
    return re.sub(r"[^A-Za-z0-9]+", " ", s or "").strip()[:n].strip() or "picture"


def save(png, meta):
    """png bytes + what made it -> the picture's record (id, path, ...)"""
    day = _RD.job_date()
    d = os.path.join(root(), day)
    os.makedirs(d, exist_ok=True)
    base = f"{time.strftime('%H%M%S')} {slug(meta.get('subject') or meta.get('prompt'))} {meta['kind']}"
    if meta.get("seed") is not None:
        base += f" s{meta['seed']}"
    stem, i = base, 2
    while True:                                              # claim the name atomically: two jobs in one second never share a file
        path = os.path.join(d, stem + ".png")
        try:
            with open(path, "xb") as f:
                f.write(png)
            break
        except FileExistsError:
            stem, i = f"{base} ({i})", i + 1
    with Image.open(path) as im:
        size = list(im.size)
    rec = dict(meta, id=f"{day}/{stem}", path=path, size=size, made=time.strftime("%Y-%m-%d %H:%M:%S"))
    side = os.path.join(d, stem + ".json")
    from .. import safefile as SF
    SF.save_json(side, rec)                                 # the sidecar appears whole or not at all (T3d: the one safe save)
    return rec


def _path(pid):
    day, _, stem = (pid or "").replace("\\", "/").partition("/")
    if (not re.fullmatch(r"\d\d-\d\d-\d{4}", day) or not stem or stem.startswith(".")
            or any(ch in stem for ch in r'/\:*?"<>|')):          # no drive letter, no folder climbing
        raise KeyError(f"no picture {pid!r}")
    base = os.path.realpath(root())
    p = os.path.realpath(os.path.join(base, day, stem))
    if os.path.commonpath([base, p]) != base:
        raise KeyError(f"no picture {pid!r}")
    return p


def item(pid):
    p = _path(pid) + ".json"
    if not os.path.isfile(p):
        raise KeyError(f"no picture {pid!r}")
    with open(p, encoding="utf-8") as f:
        rec = json.load(f)
    rec["path"] = _path(pid) + ".png"                        # where it is now (Drive letters differ per machine)
    return rec


def listing(day="", limit=60, kind=""):
    """newest first"""
    r = root()
    if not os.path.isdir(r):
        return []
    days = sorted((d for d in os.listdir(r) if re.fullmatch(r"\d\d-\d\d-\d{4}", d)),
                  key=lambda d: (d[6:], d[:5]), reverse=True)
    if day:
        days = [d for d in days if d == day]
    out = []
    for d in days:
        js = sorted((f for f in os.listdir(os.path.join(r, d)) if f.endswith(".json")), reverse=True)
        for f in js:
            try:
                rec = item(f"{d}/{f[:-5]}")
            except (KeyError, ValueError, OSError):
                continue
            if kind and rec.get("kind") != kind:
                continue
            out.append(rec)
            if len(out) >= limit:
                return out
    return out


def subject_box(path, margin=0.03, tol=18):
    """the box around what is NOT background (background = the colour of the picture's border), with a small margin.
    A plain backdrop or a wide frame eats a relief's depth range (10-14 lesson) - crop to the carving first."""
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    h, w, _ = a.shape
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(edge, axis=0)
    diff = np.abs(a - bg).max(axis=2) > tol
    rows, cols = np.where(diff.any(axis=1))[0], np.where(diff.any(axis=0))[0]
    if len(rows) < 4 or len(cols) < 4:
        return [0, 0, w, h]
    m = int(round(margin * max(w, h)))
    return [max(0, int(cols[0]) - m), max(0, int(rows[0]) - m), min(w, int(cols[-1]) + 1 + m), min(h, int(rows[-1]) + 1 + m)]


def cropped(rec, box=None):
    """the picture cropped to its subject (or to box = x0, y0, x1, y1), written beside it as '<name> crop.png'"""
    src = rec["path"]
    box = list(box) if box else subject_box(src)
    out = src[:-4] + " crop {}-{}-{}-{}.png".format(*box)     # one file per box: two jobs on one picture never share a crop
    with Image.open(src) as im:
        im.crop(tuple(box)).save(out)
    return out, box


def cutout_square(path, out, size=518, tol=18):
    """the subject cut out of its plain backdrop, centred on black in a square (what TRELLIS.2 wants to see): background = the
    border's colour; holes inside the subject kept; a small margin"""
    from scipy import ndimage as ndi
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(np.int16)
    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(edge, axis=0)
    fg = np.abs(a - bg).max(axis=2) > tol
    fg = ndi.binary_opening(fg, iterations=2)
    lab, n = ndi.label(fg)
    if n == 0:
        raise ValueError("no subject found against the background")
    sizes = ndi.sum(fg, lab, range(1, n + 1))
    keep = np.isin(lab, 1 + np.flatnonzero(sizes >= max(64, 0.02 * sizes.max())))      # drop specks, keep the subject's parts
    rows, cols = np.where(keep.any(axis=1))[0], np.where(keep.any(axis=0))[0]
    y0, y1, x0, x1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    rgb = np.asarray(im).copy()
    rgb[~keep] = 0
    crop = Image.fromarray(rgb[y0:y1, x0:x1])
    side = int(max(crop.size) * 1.08)
    sq = Image.new("RGB", (side, side), (0, 0, 0))
    sq.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
    sq.resize((size, size), Image.LANCZOS).save(out)
    return out


def _font(px):
    for f in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            continue
    return ImageFont.load_default()


def sheet(recs, out, title="Bois D'Arc Design pictures", cols=3, cell=520):
    """a contact sheet: each picture with its model, seed and licence under it"""
    if not recs:
        raise ValueError("no pictures for the sheet")
    pad, lab = 16, 66
    rows = (len(recs) + cols - 1) // cols
    W = cols * (cell + pad) + pad
    H = 70 + rows * (int(cell * 9 / 16) + lab + pad) + pad
    sh = Image.new("RGB", (W, H), (30, 31, 34))
    dr = ImageDraw.Draw(sh)
    dr.text((pad, 18), title, fill=(235, 235, 235), font=_font(30))
    ch = int(cell * 9 / 16)
    for i, r in enumerate(recs):
        x = pad + (i % cols) * (cell + pad)
        y = 70 + (i // cols) * (ch + lab + pad)
        with Image.open(r["path"]) as im:
            im = im.convert("RGB")
            im.thumbnail((cell, ch))
            sh.paste(im, (x + (cell - im.width) // 2, y + (ch - im.height) // 2))
        f = _font(17)
        dr.text((x, y + ch + 6), (r.get("subject") or r.get("prompt") or "")[:58], fill=(235, 235, 235), font=f)
        sell = "OK to sell" if r.get("ok_to_sell") else "NOT to sell"
        dr.text((x, y + ch + 30), f"{r.get('model', '')[:34]}  seed {r.get('seed')}  {r.get('licence', '')}  {sell}",
                fill=(170, 200, 170) if r.get("ok_to_sell") else (230, 140, 140), font=_font(15))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    sh.save(out, quality=92)
    return out
