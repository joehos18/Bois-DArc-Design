# COZY CAD COPY of /path/to/shop-drive\1 Joes Folder\Our Cozy Shop\Marigold Reliefs - Rowan\scripts\heightmap_gate.py (sha256 60f270054f466929, 10-17-2026) so every machine has the gate. The original is never edited.
"""HEIGHTMAP GATE (Rowan 2026-10-07) - every relief heightmap passes this BEFORE it goes into Fusion or VCarve.
Joe: "get all the height maps right from the beginning so we don't make mistakes in Fusion."

Checks, at the REAL carved size (detail that is fine at 150 mm can be uncuttable at 60 mm):
  1 LEVELS     16-bit, enough distinct heights (no stair-steps)
  2 SCALE      physical width x height in mm from the pixel aspect
  3 DIRECTION  subject higher than background (not inverted) - needs a mask/alpha
  4 BACKGROUND flat where the mask says background
  5 TILT       best-fit plane rise across the panel (scene slope eating the depth)
  6 DETAIL     BY EYE on the GATE picture (no reliable number) - shallow carving -> flatten pass
  7 EDGES      no cliff at the panel border
  8 SPIKES     single-pixel spikes/pits (noise that becomes toolpath chatter)
  9 BIT REACH  what the finishing ball (default W01014, R 1/16 in) cannot reach: closing of the surface by the ball
Verdict PASS / FIX with the recipe step that fixes each problem. Writes <name> - GATE.png (red = bit can't reach) + GATE.json.
usage: python heightmap_gate.py <heightmap.png> [--width-mm 150] [--depth-mm 12] [--mask source_with_alpha.png] [--ball-r-in 0.0625]
"""
import argparse, json, pathlib
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

def gate(hm_path, width_mm=150.0, depth_mm=12.0, mask_path=None, ball_r_in=0.0625):
    p = pathlib.Path(hm_path); raw = np.asarray(Image.open(p)); res = {'file': p.name, 'checks': {}}
    C = res['checks']
    def put(k, ok, msg, fix=None, **v):
        C[k] = dict(status='PASS' if ok else ('WARN' if ok is None else 'FIX'), msg=msg, **({'fix': fix} if fix and not ok else {}), **v)
    levels = len(np.unique(raw)); bits16 = raw.dtype in (np.uint16, np.int32) or raw.max() > 255
    put('1 LEVELS', bits16 and levels >= 2000, f'{levels} distinct heights, {"16" if bits16 else "8"}-bit',
        'export 16-bit; never pass through an 8-bit image step', levels=levels)
    h = raw.astype(float); h = (h - h.min()) / max(h.max() - h.min(), 1) * depth_mm      # mm above the relief floor
    H, W = h.shape; px = width_mm / W; height_mm = H * px
    put('2 SCALE', True, f'{width_mm:.1f} x {height_mm:.1f} mm, {depth_mm:.1f} mm deep, {px:.3f} mm/pixel', width_mm=width_mm, height_mm=round(height_mm, 2))
    m = None
    if mask_path:
        a = np.asarray(Image.open(mask_path))
        if a.ndim == 3 and a.shape[2] == 4 and a.shape[:2] == h.shape: m = a[..., 3] > 127
    if m is not None and m.any() and (~m).any():
        inside, outside = h[ndi.binary_erosion(m, iterations=3)], h[ndi.binary_erosion(~m, iterations=3)]
        put('3 DIRECTION', inside.mean() > outside.mean(), f'subject {inside.mean():.1f} mm vs background {outside.mean():.1f} mm', 'invert the depth')
        put('4 BACKGROUND', outside.std() < 0.05, f'background spread {outside.std():.3f} mm', 'turn on Flatten transparent background')
        fit_on = m
    else:
        put('3 DIRECTION', None, 'no mask - check by eye that the subject is raised')
        put('4 BACKGROUND', None, 'no mask - background not checked')
        fit_on = np.ones_like(h, bool)
    yy, xx = np.mgrid[0:H, 0:W]; A = np.c_[xx[fit_on], yy[fit_on], np.ones(fit_on.sum())]
    c = np.linalg.lstsq(A, h[fit_on], rcond=None)[0]; plane = c[0] * xx + c[1] * yy + c[2]
    rise = float(plane[fit_on].max() - plane[fit_on].min())
    masked = m is not None and m.any() and (~m).any()
    tilt_ok = (True if rise < 0.25 * depth_mm else (None if rise < 0.4 * depth_mm else False)) if masked else (True if rise < 0.25 * depth_mm else (None if rise < 0.6 * depth_mm else False))
    put('5 TILT', tilt_ok, f'slope across the panel = {rise:.1f} mm of {depth_mm:.0f}' + ('' if masked else ' (no mask: open space and slope look alike)'),
        'flatten pass (basrelief.py) - the scene slope is using the depth', tilt_mm=round(rise, 2))
    # 6 DETAIL is a BY-EYE sign-off: tested 10-7, no single number separated real carving from edges/curves
    # (the shallow as-is apron scored deeper than the flattened one). Look at the GATE picture: is the carving clearly readable?
    put('6 DETAIL', None, 'BY EYE: is the carving clearly readable in the GATE picture? if shallow -> flatten pass')
    b = np.concatenate([h[0], h[-1], h[:, 0], h[:, -1]]); inner = np.concatenate([h[3], h[-4], h[:, 3], h[:, -4]])
    edge = float(np.percentile(np.abs(b - inner), 99))
    put('7 EDGES', edge < 1.0, f'border step {edge:.2f} mm', 'pad the source or crop inside the subject', edge_mm=round(edge, 2))
    nb = np.stack([np.roll(h, s, a) for a in (0, 1) for s in (1, -1)])                   # true single-pixel peaks/pits only (not an outline step)
    spikes = int(((h > nb.max(0) + 0.5) | (h < nb.min(0) - 0.5))[1:-1, 1:-1].sum())
    put('8 SPIKES', spikes < 0.0005 * h.size, f'{spikes} spike/pit pixels', 'smoothing 1 (edge-preserving) in the STL step', spikes=spikes)
    r = ball_r_in * 25.4 / px; n = int(np.ceil(r))                                            # ball radius in pixels
    u = np.hypot(*np.mgrid[-n:n + 1, -n:n + 1]); inside_ball = u <= r
    prof = np.where(inside_ball, (np.sqrt(np.maximum(r * r - u * u, 0)) - r) * px, -1e9)    # ball surface (mm), centre = 0
    tool_tip = ndi.grey_dilation(h, footprint=inside_ball, structure=np.where(inside_ball, prof, 0)) # lowest tip height at each spot
    cut = ndi.grey_erosion(tool_tip, footprint=inside_ball, structure=np.where(inside_ball, prof, 0))
    left = np.maximum(cut - h, 0)
    rb = ball_r_in * 25.4
    soft = float((left > 0.25)[fit_on].mean() * 100)                                        # ball rounds it over (normal fillet at walls + softened detail)
    lost = float((left > rb)[fit_on].mean() * 100)                                          # deeper than the ball radius = gap narrower than the bit: detail LOST
    put('9 BIT REACH', lost < 1.0 and soft < 15.0, f'R{ball_r_in:g} ball: {lost:.1f}% lost (gaps narrower than the bit), {soft:.1f}% rounded >0.25 mm',
        'carve it bigger, or add a smaller bit pass (W01015 R1/32), or smooth the finest detail', lost_pct=round(lost, 2), rounded_pct=round(soft, 2), max_left_mm=round(float(left.max()), 2))
    left = np.where(left > rb, left, 0)                                                      # picture shows only the LOST areas
    res['verdict'] = 'FIX' if any(v['status'] == 'FIX' for v in C.values()) else 'PASS - after by-eye sign-off'
    return res, h, left

def picture(res, h, left, out_png):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource
    ls = LightSource(315, 40); z = ls.shade(h, cmap=plt.get_cmap('copper'), vert_exag=1, blend_mode='soft')
    z[..., :3][left > 0] = [0.9, 0.05, 0.05]
    fig = plt.figure(figsize=(17, 8)); fig.patch.set_facecolor('white')
    ax = fig.add_axes([0.01, 0.02, 0.46, 0.9]); ax.imshow(z); ax.axis('off')
    ax.set_title(f"{res['file']}  -  GATE: {res['verdict']}   (red = bit can't reach)", fontsize=12, color='black', loc='left')
    y = 0.93
    for k, v in res['checks'].items():
        import textwrap
        for i, ln in enumerate(textwrap.wrap(f"{k}: {v['msg']}", 62)):
            fig.text(0.49, y, (f"{v['status']:4}  " if i == 0 else '      ') + ln, fontsize=10, color='black', family='monospace'); y -= 0.04
        for ln in (textwrap.wrap('-> ' + v['fix'], 60) if 'fix' in v else []):
            fig.text(0.52, y, ln, fontsize=9.5, color='black', family='monospace'); y -= 0.04
    fig.savefig(out_png, dpi=90); plt.close(fig)

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('hm'); ap.add_argument('--width-mm', type=float, default=150); ap.add_argument('--depth-mm', type=float, default=12)
    ap.add_argument('--mask'); ap.add_argument('--ball-r-in', type=float, default=0.0625); a = ap.parse_args()
    res, h, left = gate(a.hm, a.width_mm, a.depth_mm, a.mask, a.ball_r_in)
    base = pathlib.Path(a.hm); stem = base.stem.replace(' heightmap', '')
    picture(res, h, left, base.with_name(stem + ' - GATE.png')); base.with_name(stem + ' - GATE.json').write_text(json.dumps(res, indent=2))
    print(res['verdict'], res['file'], ' | '.join(f"{k.split()[1]} {v['status']}" for k, v in res['checks'].items()))
