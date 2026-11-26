"""HALFTONE, our own code (plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026"; modelled on what the VCarve Halftoner DOES - holes drilled
at varying depth with a V or ball bit, on a screen at an angle; the dot maths is the printing trade's, done here in numpy - the
cfinke/Halftone idea, no code taken).

  * the picture (a photo, a scan, or one of our relief heightmaps .npy) is read as darkness 0 (white) .. 1 (black), `width` inches
    wide at x, y on the blank;
  * a square screen of dots `spacing` apart, turned `angle` degrees (45 = the classic newspaper screen: the eye sees the rows least);
  * every dot's AREA follows the darkness under it (radius = max_radius x sqrt(darkness)); dots smaller than min_radius are left out
    (white stays wood);
  * a hole of radius r is a plunge to the depth where the bit is r across: V bit r / tan(half angle), ball R - sqrt(R^2 - r^2);
    never deeper than the part of the bit we KNOW (T25: its 1/4 shank width), never more than the bit's single-plunge limit;
  * rows serpentine (both directions), one plunge per dot."""
import math
import os

import numpy as np

from . import bits as B


def load(path, invert=False):
    """darkness 0..1 (row 0 = the picture's BOTTOM, so it reads the right way up on the blank)"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".npy":                                             # a relief: high = light (the carving's top), low = dark
        z = np.load(path).astype(float)
        g = (z - z.min()) / max(float(np.ptp(z)), 1e-9)
        dark = 1.0 - g
    else:
        from PIL import Image
        im = Image.open(path).convert("L")
        a = np.asarray(im, float) / 255.0
        dark = 1.0 - a[::-1]                                       # image row 0 is the TOP
    if invert:
        dark = 1.0 - dark
    return np.clip(dark, 0.0, 1.0)


def depth_for(tool, r):
    b = B.bit(tool)
    if b["shape"] == "v":
        return r / math.tan(math.radians(b["angle"] / 2.0))
    if b["shape"] in ("ball", "tapered_ball"):
        R = b["dia"] / 2.0 if b["shape"] == "ball" else b["ball_r"]
        r = min(r, R)
        return R - math.sqrt(max(R * R - r * r, 0.0))
    raise ValueError(f"T{tool} ({b['shape']}): a halftone needs a V or ball bit")


def max_radius_for(tool):
    """the widest hole the bit makes inside what we know of it"""
    b = B.bit(tool)
    peck = B.PECK_MAX.get(int(tool), {7: 0.20}.get(int(tool), 0.2))
    if b["shape"] == "v":
        d = min(b["flute"], peck)
        return d * math.tan(math.radians(b["angle"] / 2.0))
    if b["shape"] == "ball":
        return b["dia"] / 2.0
    if b["shape"] == "tapered_ball":
        return b["ball_r"]
    raise ValueError(f"T{tool}: a halftone needs a V or ball bit")


def dots(dark, x, y, width, max_radius, angle=45.0, spacing=None, min_radius=0.008, gamma=1.0):
    """[(x, y, r)] on the screen; the picture covers width x (width * rows / cols) at x, y"""
    ny, nx = dark.shape
    W = float(width)
    H = W * ny / nx
    s = float(spacing) if spacing else 2.0 * max_radius * 1.08                     # dots never touch at full black
    th = math.radians(float(angle))
    c, sn = math.cos(th), math.sin(th)
    cx, cy = x + W / 2, y + H / 2
    R = 0.5 * math.hypot(W, H) + s
    k = np.arange(-math.ceil(R / s), math.ceil(R / s) + 1)
    out = []
    for j, v in enumerate(k):
        row = []
        us = k if j % 2 == 0 else k[::-1]                                         # serpentine: both directions
        for u in us:
            px, py = cx + s * (u * c - v * sn), cy + s * (u * sn + v * c)
            if not (x <= px <= x + W and y <= py <= y + H):
                continue
            # the darkness under this dot's cell (a box average of the picture over the cell)
            fx, fy = (px - x) / W * (nx - 1), (py - y) / H * (ny - 1)
            hw = max(1, int(round(s / W * nx / 2)))
            i0, i1 = int(max(0, fy - hw)), int(min(ny, fy + hw + 1))
            j0, j1 = int(max(0, fx - hw)), int(min(nx, fx + hw + 1))
            d = float(dark[i0:i1, j0:j1].mean()) ** float(gamma)
            r = max_radius * math.sqrt(max(d, 0.0))
            if r >= min_radius:
                row.append((px, py, r))
        out += row
    return out, s, H


def halftone(path, x, y, width, tool, max_radius=None, angle=45.0, spacing=None, invert=False, min_radius=0.008, gamma=1.0,
             feed=60.0, plunge=20.0):
    """segments (one plunge per dot) + info"""
    dark = load(path, invert)
    rmax_bit = max_radius_for(tool)
    rmax = min(float(max_radius), rmax_bit) if max_radius else rmax_bit
    pts, s, H = dots(dark, float(x), float(y), float(width), rmax, angle, spacing, min_radius, gamma)
    segs = []
    deepest = 0.0
    for px, py, r in pts:
        d = depth_for(tool, r)
        deepest = max(deepest, d)
        segs.append(dict(pts=np.array([[px, py, -round(d, 4)]]), feed=feed, plunge=plunge))
    return segs, dict(dots=len(pts), spacing=round(s, 4), max_radius=round(rmax, 4), deepest=round(deepest, 4), width=float(width), height=round(H, 4),
                      angle=float(angle), picture=dark.shape)
