"""Fractional woodworking cut list and board-feet engine.

Given named solid parts (bounding boxes in inches), produce a shop cut list in
shop FRACTIONS (1/16 or 1/32 in - never raw decimals), with grain direction,
board-feet (net plus a waste allowance) and a 4x8 sheet count.

Nothing here cuts anything or touches a machine; this is shop paperwork.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import ceil

# 4x8 ft sheet in inches
SHEET_L = 96.0
SHEET_W = 48.0
SHEET_AREA = SHEET_L * SHEET_W  # 4608 sq in

GRAIN_LENGTH = "length"
GRAIN_WIDTH = "width"

# default usable fraction for cabinets/sheets is 1/16; 1/32 when a part needs it
DEFAULT_DENOM = 16


def _gcd(a: int, b: int) -> int:
    while b:
        a, b = b, a % b
    return a


def to_fraction(value: float, denom: int = DEFAULT_DENOM) -> str:
    """Nearest shop fraction string, never a decimal.

    denom is 16 by default (1/32 allowed for parts that need it). Returns e.g.
    "3/4", "1 1/2", "2". Raises on a value that would round to a decimal.
    """
    if denom not in (16, 32):
        raise ValueError("denom must be 16 or 32 (shop fractions only)")
    n = int(round(value * denom))
    if n == 0:
        return "0"
    whole, rem = divmod(n, denom)
    if rem == 0:
        return str(whole)
    g = _gcd(rem, denom)
    frac = f"{rem // g}/{denom // g}"
    return f"{whole} {frac}" if whole else frac


@dataclass
class Part:
    name: str
    length: float      # inches (along the grain by default)
    width: float       # inches
    thickness: float   # inches
    qty: int = 1
    species: str = ""
    grain: str = GRAIN_LENGTH
    sheet: bool = False  # cut from a 4x8 sheet rather than solid stock


@dataclass
class CutRow:
    name: str
    qty: int
    length: str
    width: str
    thickness: str
    grain: str
    species: str
    sheet: bool
    board_feet: float

    def as_dict(self) -> dict:
        return {
            "name": self.name, "qty": self.qty,
            "length": self.length, "width": self.width, "thickness": self.thickness,
            "grain": self.grain, "species": self.species, "sheet": self.sheet,
            "board_feet": round(self.board_feet, 4),
        }


def _board_feet(length: float, width: float, thickness: float, qty: int) -> float:
    return (length * width * thickness / 144.0) * qty


def cut_list(parts, waste: float = 0.15, denom: int = DEFAULT_DENOM) -> dict:
    """Build a shop cut list from parts.

    Returns a dict with rows (fractional), net board-feet, the waste allowance,
    total board-feet, the 4x8 sheet count, and a printable HTML shop sheet.
    """
    rows = []
    net_bf = 0.0
    sheet_area = 0.0
    for p in parts:
        bf = _board_feet(p.length, p.width, p.thickness, p.qty)
        net_bf += bf
        if p.sheet:
            sheet_area += p.length * p.width * p.qty
        rows.append(CutRow(
            name=p.name, qty=p.qty,
            length=to_fraction(p.length, denom),
            width=to_fraction(p.width, denom),
            thickness=to_fraction(p.thickness, denom),
            grain=p.grain, species=p.species, sheet=p.sheet,
            board_feet=bf,
        ))
    waste_bf = net_bf * waste
    # 4x8 sheets: allow 15% loss to layout/kerf
    sheets = ceil(sheet_area / (SHEET_AREA * 0.85)) if sheet_area > 0 else 0
    result = {
        "rows": rows,
        "net_board_feet": round(net_bf, 4),
        "waste_board_feet": round(waste_bf, 4),
        "total_board_feet": round(net_bf + waste_bf, 4),
        "sheet_count": sheets,
    }
    result["html"] = shop_sheet_html(rows, result)
    return result


def _esc(s) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def shop_sheet_html(rows, result, shop: str = "Our Cozy Shop") -> str:
    """One-page printable shop sheet (inches are fractions, never decimals)."""
    tr = []
    for r in rows:
        tr.append(
            "<tr><td>{n}</td><td>{q}</td><td>{l}</td><td>{w}</td><td>{t}</td>"
            "<td>{g}</td><td>{s}</td><td>{m}</td></tr>".format(
                n=_esc(r.name), q=r.qty, l=_esc(r.length), w=_esc(r.width),
                t=_esc(r.thickness), g=_esc("sheet" if r.sheet else r.grain),
                s=_esc(r.species or "-"), m=("sheet" if r.sheet else f"{r.board_feet:.2f} bf")))
    return (
        "<!doctype html>\n<html><head><meta charset=\"utf-8\">\n"
        f"<title>{_esc(shop)} cut list</title>\n"
        "<style>body{font-family:Arial,Helvetica,sans-serif;font-size:11pt}"
        "table{border-collapse:collapse;width:100%}"
        "th,td{border:1px solid #333;padding:4px 6px;text-align:left}"
        "th{background:#eee}.tb{border:2px solid #000;padding:8px;margin-bottom:10px}"
        ".tb h1{margin:0;font-size:15pt}</style></head><body>\n"
        f"<div class=\"tb\"><h1>{_esc(shop)} &mdash; Cut List</h1>"
        f"<div>All dimensions in inches (shop fractions). Grain runs along the length unless noted.</div></div>\n"
        "<table><thead><tr><th>Part</th><th>Qty</th><th>Length</th><th>Width</th>"
        "<th>Thickness</th><th>Grain</th><th>Species</th><th>Stock</th></tr></thead><tbody>\n"
        + "\n".join(tr) +
        "\n</tbody></table>\n"
        f"<p><b>Net board-feet:</b> {result['net_board_feet']:.2f} &nbsp; "
        f"<b>Waste:</b> {result['waste_board_feet']:.2f} &nbsp; "
        f"<b>Total board-feet:</b> {result['total_board_feet']:.2f} &nbsp; "
        f"<b>4x8 sheets:</b> {result['sheet_count']}</p>\n"
        "<p>Check every dimension against the drawing before cutting. This sheet is not machine approval.</p>\n"
        "</body></html>\n"
    )
