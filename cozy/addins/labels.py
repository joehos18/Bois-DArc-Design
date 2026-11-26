"""Text tools, group B of the Fusion add-in map (10-20): our own code on our own outline text (cozy/vector/text.py), no add-in code.

  arc_text      a line of text bent round an arc: on top of the arc reading clockwise (letters standing on it), or under it reading
                counter-clockwise (letters hanging from it) - every point of every letter is bent, so a T's bar follows the arc too
  number_run    consecutive numbers (prefix + number + suffix, zero padded) spread along a line from one point to another, each turned
                to the line - part numbers, drawer numbers, ruler marks
  fill_fields   a text with {fields} filled in from the job: {w} {h} {t} (inches as fractions), {w_mm} {h_mm} {t_mm}, {material}, {date},
                {doc}, {version}, {design} - so a label says the board's real size and the job's version

Everything comes out as closed vectors {closed, pts} in inches, the same as any text object."""
import math
import re

import numpy as np

from ..vector import text as TX

SEG = 0.02          # longest straight piece of a letter before it is bent (a bar across a T follows the arc)


def _densify(pts, closed=True, seg=SEG):
    p = np.asarray(pts, float)
    if closed:
        p = np.vstack([p, p[:1]])
    out = []
    for a, b in zip(p[:-1], p[1:]):
        n = max(1, int(math.ceil(np.hypot(*(b - a)) / seg)))
        t = np.arange(n)[:, None] / n
        out.append(a + (b - a) * t)
    if not closed:
        out.append(p[-1:])
    return np.vstack(out)


def straight(text, height, font="arial bold", spacing=1.0):
    """the text on a straight baseline from (0, 0) -> (vectors, width)"""
    o = TX.outline(str(text), font=font, height=float(height), x=0.0, y=0.0, align="left", spacing=float(spacing))
    if not o["vectors"]:
        raise ValueError(f"{text!r} draws nothing in {font}")
    x0, _, x1, _ = o["bbox"]
    return o["vectors"], float(x1), o


def arc_text(text, cx, cy, radius, height=0.75, font="arial bold", center_deg=90.0, inside=False, spacing=1.0):
    """text bent round a circle of `radius` about (cx, cy), centred at `center_deg` (90 = the top). The baseline lies ON the circle.
    inside=False: the letters stand on it, reading clockwise (a sign's top line); inside=True: they hang inside it, reading
    counter-clockwise (the bottom line, center_deg 270)."""
    R = float(radius)
    if R <= float(height):
        raise ValueError(f"the radius {R} must be bigger than the letter height {height}")
    vecs, width, o = straight(text, height, font, spacing)
    if width / R > 2 * math.pi * 0.95:
        raise ValueError(f"{text!r} is {width:.2f} in long - it goes more than once round a {R} in radius; a bigger radius or smaller letters")
    c = math.radians(float(center_deg))
    out = []
    for v in vecs:
        p = _densify(v["pts"])
        x, y = p[:, 0] - width / 2.0, p[:, 1]
        if inside:                                            # baseline on the arc, the letters' tops toward the centre
            th, r = c + x / R, R - y
        else:
            th, r = c - x / R, R + y
        q = np.c_[cx + r * np.cos(th), cy + r * np.sin(th)]
        out.append(dict(closed=True, pts=np.round(q, 6).tolist()))
    return dict(vectors=out, width=round(width, 4), sweep_deg=round(math.degrees(width / R), 2), font=o["font"], font_sha=o["font_sha"])


def run_texts(start=1, count=10, step=1, prefix="", suffix="", digits=0):
    if int(count) < 1 or int(count) > 500:
        raise ValueError("count: 1 .. 500")
    return [f"{prefix}{str(int(start) + k * int(step)).zfill(int(digits))}{suffix}" for k in range(int(count))]


def number_run(x0, y0, x1, y1, start=1, count=10, step=1, prefix="", suffix="", digits=0, height=0.5, font="arial bold", upright=False):
    """the numbers spread evenly from (x0, y0) to (x1, y1) (the first ON the first point, the last ON the second), each centred on its
    point and turned to the line (upright=True keeps them level)"""
    texts = run_texts(start, count, step, prefix, suffix, digits)
    n = len(texts)
    ang = 0.0 if upright else math.atan2(y1 - y0, x1 - x0)
    ca, sa = math.cos(ang), math.sin(ang)
    out, marks = [], []
    for k, t in enumerate(texts):
        f = k / (n - 1) if n > 1 else 0.5
        px, py = x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
        vecs, width, _ = straight(t, height, font)
        for v in vecs:
            p = np.asarray(v["pts"], float) - [width / 2.0, float(height) / 2.0]
            q = np.c_[px + p[:, 0] * ca - p[:, 1] * sa, py + p[:, 0] * sa + p[:, 1] * ca]
            out.append(dict(closed=True, pts=np.round(q, 6).tolist()))
        marks.append(dict(text=t, x=round(px, 4), y=round(py, 4)))
    if n > 1:                                                 # neighbours must not run into each other
        gap = math.hypot(x1 - x0, y1 - y0) / (n - 1)
        widest = max(straight(t, height, font)[1] for t in texts)
        need = widest if not upright else (widest if abs(math.cos(math.atan2(y1 - y0, x1 - x0))) > 0.7 else float(height))
        if gap < need * 1.05:
            raise ValueError(f"{n} numbers {gap:.3f} in apart overlap (the widest is {need:.3f} in) - a longer line, fewer numbers or smaller ones")
    return dict(vectors=out, texts=marks, angle_deg=round(math.degrees(ang), 3))


FIELD = re.compile(r"\{([a-z_]+)\}")


def job_fields(recipe, doc, version=None):
    from ..units import frac
    s = recipe["stock"]
    f = dict(w=frac(s["w"], 16), h=frac(s["h"], 16), t=frac(s["t"], 16), w_mm=f"{s['w'] * 25.4:.0f}", h_mm=f"{s['h'] * 25.4:.0f}",
             t_mm=f"{s['t'] * 25.4:.1f}", material=str(recipe.get("material", "")), date=str(recipe.get("cam", {}).get("date", "")),
             doc=str(doc), version=str(version if version is not None else ""), design=str(recipe.get("design") or recipe.get("name") or doc))
    return f


def fill_fields(template, fields):
    """{name} -> its value; an unknown field is refused (a typo would cut wrong words into the wood); {{ and }} are a plain brace"""
    bad = sorted({m for m in FIELD.findall(template.replace("{{", "").replace("}}", "")) if m not in fields})
    if bad:
        raise ValueError(f"unknown field(s) {bad} - known: {sorted(fields)}")
    out = FIELD.sub(lambda m: str(fields[m.group(1)]), template.replace("{{", "\x00").replace("}}", "\x01"))
    return out.replace("\x00", "{").replace("\x01", "}")
