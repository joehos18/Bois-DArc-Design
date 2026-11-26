"""DRAWER BINS + LID MAKER (group B, 10-20): a Gridfinity-STYLE organiser made for WOOD on the CNC - our own layout, not their files.

The grid: `pitch` squares (default 42 mm = 1.654 in, so a wooden bin also drops into a printed Gridfinity baseplate's grid spacing and the
other way round). Wood rules instead of plastic ones:
  baseplate   a board with a square POCKET per cell (pitch - web wide, `base_depth` deep, corners the bit's radius); the webs between
              the pockets are the rails that hold the bins
  bins        hollowed from a solid block `height` thick (one setup for the cavity + cut-out), u x v cells. Each bin stands on one FOOT
              per cell: the bottom side is cut first (board face down) - a channel round every foot `foot_h` deep - then the board is
              turned over left-to-right (same corner on the fence block) and the cavity + cut-out are cut. The feet drop into the
              baseplate pockets; the body rests on the webs.
  lid         a plug lid: a board `t` thick cut UNDERSIDE UP in one setup - the waste round a plug (the opening less `clearance`) is
              pocketed `lip` deep, then the outline is cut out. The plug drops into the bin or box; the rest overhangs the walls.
Wood movement: bins and lids are small; every fit has `gap` / `clearance` all round (default 1/50 in) for seasonal swell."""
import math

from shapely import affinity
from shapely.geometry import box

PITCH_42MM = 42.0 / 25.4


def rbox(x0, y0, x1, y1, r):
    """a rectangle with corners rounded to r"""
    r = max(0.0, min(r, (x1 - x0) / 2 - 1e-6, (y1 - y0) / 2 - 1e-6))
    b = box(x0 + r, y0 + r, x1 - r, y1 - r)
    return b.buffer(r, quad_segs=12) if r > 0 else box(x0, y0, x1, y1)


def parse_bins(spec):
    """"2x1:3, 1x1:4" -> [(2, 1), (2, 1), (2, 1), (1, 1) x4]"""
    out = []
    for part in str(spec).replace(";", ",").split(","):
        part = part.strip().lower()
        if not part:
            continue
        size, _, n = part.partition(":")
        u, _, v = size.partition("x")
        try:
            u, v, n = int(u), int(v or u), int(n or 1)
        except ValueError:
            raise ValueError(f"bins: {part!r} is not like 2x1:3 (2 cells by 1 cell, 3 of them)") from None
        if not (1 <= u <= 8 and 1 <= v <= 8 and 1 <= n <= 50):
            raise ValueError(f"bins: {part!r} - 1..8 cells each way, 1..50 of a size")
        out += [(u, v)] * n
    if not out:
        raise ValueError("bins: say which bins, like 2x1:3, 1x1:4")
    return out


def baseplate(cols, rows, pitch=PITCH_42MM, web=0.25, bit_r=0.125, margin=1.25):
    """-> (blank w, h, cell pockets [polygons], plate outline polygon) in blank inches"""
    cell = pitch - web
    if cell <= 2 * bit_r:
        raise ValueError(f"a {pitch:.3f} in pitch less a {web} in web leaves no pocket")
    W, H = cols * pitch, rows * pitch
    cells = [rbox(margin + i * pitch + web / 2, margin + j * pitch + web / 2, margin + (i + 1) * pitch - web / 2, margin + (j + 1) * pitch - web / 2, bit_r)
             for i in range(cols) for j in range(rows)]
    return W + 2 * margin, H + 2 * margin, cells, box(margin, margin, margin + W, margin + H)


def bin_parts(u, v, pitch=PITCH_42MM, web=0.25, gap=0.02, wall=0.25, corner_r=0.1875, cavity_r=0.25, bit_r=0.125):
    """one bin at the origin: outline, cavity, feet (one per cell, each a gap smaller than its baseplate pocket)"""
    W, D = u * pitch - 2 * gap, v * pitch - 2 * gap
    outline = rbox(0, 0, W, D, corner_r)
    if W - 2 * wall <= 2 * cavity_r or D - 2 * wall <= 2 * cavity_r:
        raise ValueError(f"a {u}x{v} bin with {wall} in walls has no room inside")
    cavity = rbox(wall, wall, W - wall, D - wall, cavity_r)
    feet = [rbox(i * pitch - gap + web / 2 + gap, j * pitch - gap + web / 2 + gap, (i + 1) * pitch - gap - web / 2 - gap, (j + 1) * pitch - gap - web / 2 - gap,
                 bit_r + gap) for i in range(u) for j in range(v)]
    return dict(W=W, D=D, outline=outline, cavity=cavity, feet=feet)


def shelf(sizes, spacing=0.75, margin=1.25, max_w=44.0):
    """lay the bins out in rows on one board (shelf packing, biggest first) -> ([(index, x, y)], board w, board h)"""
    order = sorted(range(len(sizes)), key=lambda k: (-sizes[k][1], -sizes[k][0]))
    x, y, row_h, place, w_used = margin, margin, 0.0, [], 0.0
    for k in order:
        W, D = sizes[k]
        if x + W > max_w - margin + 1e-9 and x > margin:
            x, y, row_h = margin, y + row_h + spacing, 0.0
        place.append((k, x, y))
        x += W + spacing
        row_h = max(row_h, D)
        w_used = max(w_used, x - spacing)
    return place, w_used + margin, y + row_h + margin


def mirror_x(poly, board_w):
    """the same shape seen from the other face after the board is turned over left-to-right"""
    return affinity.scale(poly, xfact=-1, yfact=1, origin=(board_w / 2.0, 0))


def lid(w, d, opening_w, opening_d, opening_r=0.25, clearance=0.02, corner_r=0.1875, margin=1.25, overrun=0.375):
    """a plug lid w x d (outline) with a plug that fits an opening_w x opening_d hole -> outline, plug, waste ring (to pocket), blank"""
    if opening_w + 2 * clearance >= w or opening_d + 2 * clearance >= d:
        raise ValueError("the opening must be smaller than the lid (the lid rests on the walls)")
    W, H = w + 2 * margin, d + 2 * margin
    outline = rbox(margin, margin, margin + w, margin + d, corner_r)
    ox, oy = margin + (w - opening_w) / 2 + clearance, margin + (d - opening_d) / 2 + clearance
    plug = rbox(ox, oy, ox + opening_w - 2 * clearance, oy + opening_d - 2 * clearance, max(opening_r - clearance, 0.0) + 2 * clearance)
    waste = outline.buffer(overrun, join_style="mitre").difference(plug)
    return dict(W=W, H=H, outline=outline, plug=plug, waste=waste, fit=round(clearance, 4))


def stats(cols, rows, pitch):
    return dict(cols=cols, rows=rows, pitch_in=round(pitch, 4), pitch_mm=round(pitch * 25.4, 2), size_in=[round(cols * pitch, 4), round(rows * pitch, 4)],
                cells=cols * rows, drawer_note=f"the plate is {cols * pitch:.3f} x {rows * pitch:.3f} in - "
                                               f"{math.floor(cols)} x {math.floor(rows)} cells")
