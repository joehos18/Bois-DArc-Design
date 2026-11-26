"""2D shop-drawing SVG exporter for Bois D'Arc Design - W02.

Render clean orthographic Top / Front / Side views of a wood part (or an
assembly of parts) onto a printable ANSI Letter or Tabloid sheet as SVG, with
shop-FRACTIONAL dimensions (never raw decimals), grain-direction arrows,
numbered joinery callouts and an "Our Cozy Shop" title block.

Pure standard library. Inch units. This module only builds and returns an SVG
string: it does not read or write the design store, touch the network, or send
anything to a machine.
"""
from __future__ import annotations

import math
import xml.sax.saxutils as _sax

# ANSI sheet sizes in inches (width x height).
ANSI_SHEETS = {"letter": (8.5, 11.0), "tabloid": (11.0, 17.0)}
POINTS_PER_INCH = 72.0

DRAFT_NOTE = "DRAFT - shop drawing, not a CAM or machine approval"


def to_fraction(value, denom=16):
    """Nearest shop fraction as text ('1 1/2', '3/4', '12'); NEVER a decimal."""
    if denom not in (16, 32):
        raise ValueError("denom must be 16 or 32")
    ticks = int(round(float(value) * denom))
    whole, rem = divmod(ticks, denom)
    if rem == 0:
        return str(whole)
    g = math.gcd(rem, denom)
    rem //= g
    d = denom // g
    if whole == 0:
        return "{}/{}".format(rem, d)
    return "{} {}/{}".format(whole, rem, d)


def dim_label(value, denom=16):
    """A dimension label like '1 1/2"' - always a fraction, never a decimal."""
    return to_fraction(value, denom) + '"'


class Part:
    """A rectangular wood part, all dimensions in inches."""

    def __init__(self, name, length, width, thickness, grain="length",
                 joinery=(), qty=1, species=""):
        self.name = str(name)
        self.length = float(length)
        self.width = float(width)
        self.thickness = float(thickness)
        if grain not in ("length", "width"):
            raise ValueError("grain must be 'length' or 'width'")
        self.grain = grain
        self.joinery = [str(j) for j in joinery]
        self.qty = int(qty)
        self.species = str(species)


def _esc(s):
    return _sax.escape(str(s))


def _fmt_in(v):
    """Inch attribute text: 11.0 -> '11', 8.5 -> '8.5'."""
    return str(int(v)) if float(v) == int(v) else str(v)


def _line(x1, y1, x2, y2, cls="shape"):
    return ('<line x1="{:.2f}" y1="{:.2f}" x2="{:.2f}" y2="{:.2f}" class="{}"/>'
            .format(x1, y1, x2, y2, cls))


def _rect(x, y, w, h, cls="shape"):
    return ('<rect x="{:.2f}" y="{:.2f}" width="{:.2f}" height="{:.2f}" class="{}"/>'
            .format(x, y, w, h, cls))


def _text(x, y, s, size=8, anchor="start", cls="dim"):
    return ('<text x="{:.2f}" y="{:.2f}" font-size="{}" text-anchor="{}" class="{}">{}</text>'
            .format(x, y, size, anchor, cls, _esc(s)))


def _circle(cx, cy, r, cls="callout"):
    return ('<circle cx="{:.2f}" cy="{:.2f}" r="{:.2f}" class="{}"/>'
            .format(cx, cy, r, cls))


def _arrow(x1, y1, x2, y2, cls="grain"):
    """A line with an arrowhead at (x2,y2)."""
    import math as _m
    ang = _m.atan2(y2 - y1, x2 - x1)
    hl = 4.0
    ax = x2 - hl * _m.cos(ang - 0.4)
    ay = y2 - hl * _m.sin(ang - 0.4)
    bx = x2 - hl * _m.cos(ang + 0.4)
    by = y2 - hl * _m.sin(ang + 0.4)
    return (_line(x1, y1, x2, y2, cls)
            + '<polygon points="{:.2f},{:.2f} {:.2f},{:.2f} {:.2f},{:.2f}" class="{}"/>'
            .format(x2, y2, ax, ay, bx, by, cls))


def _dim_h(x1, x2, y, label):
    """Horizontal dimension between x1..x2 at height y, label centred above."""
    return (_line(x1, y, x2, y, "dimline")
            + _line(x1, y - 3, x1, y + 3, "dimline")
            + _line(x2, y - 3, x2, y + 3, "dimline")
            + _text((x1 + x2) / 2.0, y - 2.0, label, 8, "middle", "dim"))


def _dim_v(y1, y2, x, label):
    """Vertical dimension between y1..y2 at column x, label rotated left."""
    mid = (y1 + y2) / 2.0
    return (_line(x, y1, x, y2, "dimline")
            + _line(x - 3, y1, x + 3, y1, "dimline")
            + _line(x - 3, y2, x + 3, y2, "dimline")
            + ('<text x="{:.2f}" y="{:.2f}" font-size="8" text-anchor="middle" '
               'class="dim" transform="rotate(-90 {:.2f} {:.2f})">{}</text>'
               .format(x - 2.0, mid, x - 2.0, mid, _esc(label))))


def build_svg(parts, sheet="letter", denom=16, title=None, scale=None,
              margin=0.5, gap=0.6):
    """Build a printable ANSI sheet SVG for one part or an assembly.

    parts: a Part or a list of Part (each gets a Top / Front / Side view row).
    sheet: 'letter' or 'tabloid'.
    denom: 16 or 32 - the smallest shop fraction used for dimensions.
    scale: points-per-drawing-inch; None = fit to the sheet.
    Returns the SVG document as a string.
    """
    if sheet not in ANSI_SHEETS:
        raise ValueError("sheet must be one of {}".format(sorted(ANSI_SHEETS)))
    if isinstance(parts, Part):
        parts = [parts]
    parts = list(parts)
    if not parts:
        raise ValueError("need at least one part")

    sw_in, sh_in = ANSI_SHEETS[sheet]
    page_w = sw_in * POINTS_PER_INCH
    page_h = sh_in * POINTS_PER_INCH

    # --- layout in drawing inches ----------------------------------------
    # Each part is a row: Top (L x W), Front (L x T), Side (W x T).
    rows = []
    for p in parts:
        row_w = 2.0 * p.length + p.width + 2.0 * gap
        row_h = max(p.width, p.thickness)
        rows.append((p, row_w, row_h))
    draw_w = max(r[1] for r in rows)
    draw_h = sum(r[2] for r in rows) + gap * (len(rows) - 1)

    # --- available area (points) -----------------------------------------
    m = margin * POINTS_PER_INCH
    title_h = 1.35 * POINTS_PER_INCH
    avail_w = page_w - 2 * m
    avail_h = page_h - 2 * m - title_h
    fit = min(avail_w / (draw_w * POINTS_PER_INCH),
              avail_h / (draw_h * POINTS_PER_INCH))
    s = (fit if scale is None else float(scale)) * POINTS_PER_INCH  # pts per inch
    ox = m
    oy = m

    body = []
    callouts = []
    n = 0
    y_cursor = oy
    for (p, row_w, row_h) in rows:
        x0 = ox
        # --- Top view (L x W) ---
        tw, th = p.length * s, p.width * s
        tx, ty = x0, y_cursor
        body.append(_rect(tx, ty, tw, th, "outline"))
        body.append(_text(tx, ty - 4, "TOP", 9, "start", "view"))
        body.append(_dim_h(tx, tx + tw, ty + th + 12, dim_label(p.length, denom)))
        body.append(_dim_v(ty, ty + th, tx - 8, dim_label(p.width, denom)))
        # grain arrow inside the top view
        if p.grain == "length":
            gx1, gx2 = tx + 6, tx + tw - 6
            gy = ty + th / 2.0
            body.append(_arrow(gx1, gy, gx2, gy))
            body.append(_text((gx1 + gx2) / 2.0, gy - 3, "GRAIN", 6, "middle", "grainlbl"))
        else:
            gy1, gy2 = ty + 6, ty + th - 6
            gx = tx + tw / 2.0
            body.append(_arrow(gx, gy1, gx, gy2))
            body.append(_text(gx + 4, (gy1 + gy2) / 2.0, "GRAIN", 6, "start", "grainlbl"))

        # --- Front view (L x T) ---
        fx = tx + tw + gap * s
        fw, fh = p.length * s, p.thickness * s
        fy = ty
        body.append(_rect(fx, fy, fw, fh, "outline"))
        body.append(_text(fx, fy - 4, "FRONT", 9, "start", "view"))
        body.append(_dim_h(fx, fx + fw, fy + fh + 12, dim_label(p.length, denom)))
        body.append(_dim_v(fy, fy + fh, fx - 8, dim_label(p.thickness, denom)))

        # --- Side view (W x T) ---
        sx = fx + fw + gap * s
        sw, sh = p.width * s, p.thickness * s
        sy = ty
        body.append(_rect(sx, sy, sw, sh, "outline"))
        body.append(_text(sx, sy - 4, "SIDE", 9, "start", "view"))
        body.append(_dim_h(sx, sx + sw, sy + sh + 12, dim_label(p.thickness, denom)))
        body.append(_dim_v(sy, sy + sh, sx - 8, dim_label(p.width, denom)))

        # --- joinery callouts on the top view ---
        for j in p.joinery:
            n += 1
            cx = tx + 10 + ((n - 1) % 3) * 12
            cy = ty + 10
            body.append(_circle(cx, cy, 5.0, "callout"))
            body.append(_text(cx, cy + 2.5, str(n), 7, "middle", "calloutn"))
            callouts.append("{}  {}: {}".format(n, p.name, j))

        y_cursor += row_h * s + gap * s

    # --- callout legend (bottom-left) ---
    legend = []
    if callouts:
        lx = ox
        ly = page_h - m - title_h - (len(callouts) + 1) * 9
        legend.append(_text(lx, ly, "JOINERY CALLOUTS", 8, "start", "legend"))
        for i, c in enumerate(callouts):
            legend.append(_text(lx, ly + (i + 1) * 9, c, 7, "start", "legend"))

    # --- title block (bottom-right) ---
    tb_w, tb_h = 3.2 * POINTS_PER_INCH, title_h
    tb_x, tb_y = page_w - m - tb_w, page_h - m - tb_h
    tb = [_rect(tb_x, tb_y, tb_w, tb_h, "titleblock")]
    rows_tb = [
        ("OUR COZY SHOP", 11, "title"),
        (title or parts[0].name, 9, "sub"),
        ("SHEET: {} {} x {}".format(sheet.upper(), to_fraction(sw_in), to_fraction(sh_in)),
         7, "meta"),
        ("SCALE: FIT TO SHEET", 7, "meta"),
        ("DATE: __________   BY: __________", 7, "meta"),
        (DRAFT_NOTE, 6, "note"),
    ]
    ty2 = tb_y + 13
    for (s_txt, sz, cls) in rows_tb:
        tb.append(_text(tb_x + 6, ty2, s_txt, sz, "start", cls))
        ty2 += 12

    # --- assemble ---
    head = ('<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
            'width="{w}in" height="{h}in" viewBox="0 0 {W:.0f} {H:.0f}">'
            .format(w=_fmt_in(sw_in), h=_fmt_in(sh_in), W=page_w, H=page_h))
    style = ('<style>'
             '.outline{fill:none;stroke:#000;stroke-width:1}'
             '.shape{fill:none;stroke:#000;stroke-width:1}'
             '.dimline{stroke:#000;stroke-width:0.6}'
             '.dim{fill:#000;font-family:sans-serif}'
             '.view{fill:#000;font-family:sans-serif;font-weight:bold}'
             '.grain{stroke:#000;stroke-width:0.8;fill:#000}'
             '.grainlbl{fill:#000;font-family:sans-serif}'
             '.callout{fill:none;stroke:#000;stroke-width:0.8}'
             '.calloutn{fill:#000;font-family:sans-serif}'
             '.legend{fill:#000;font-family:sans-serif}'
             '.titleblock{fill:none;stroke:#000;stroke-width:1.2}'
             '.title{fill:#000;font-family:sans-serif;font-weight:bold}'
             '.sub{fill:#000;font-family:sans-serif}'
             '.meta{fill:#000;font-family:sans-serif}'
             '.note{fill:#000;font-family:sans-serif;font-style:italic}'
             '</style>')
    border = _rect(m / 2.0, m / 2.0, page_w - m, page_h - m, "outline")
    return (head + style + border + "".join(body) + "".join(legend)
            + "".join(tb) + "</svg>")
