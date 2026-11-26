"""BIT LABELS (group B, 10-20): printable labels for the bit holders, from OUR tool library (shopdata/tools.json - the 143-bit inventory
with its Masso T numbers) and the proven geometry in cozy/vector/bits.py.

One label per bit: the T number big, what it is (type, diameter as a fraction, shank, cut length, V angle / ball radius), the brand and
model, the SHOP id, and a small QR code of "T<n> <SHOP id>" (so a phone finds the bit's row). Black on white, nothing under 10 pt
(Joe's print rule). Letter paper, a grid of labels with thin cut lines; a PDF (matplotlib's own PDF writer - nothing new installed)."""
import json
import os

from ..units import frac

PT_MIN = 10.0


def _f(v):
    return frac(float(v), 64) + '"' if v not in (None, "") else None


def label_rows(tools, numbers=None, only_cnc=True):
    """tools.json rows -> one label each: (T, title, lines, code text). Proven geometry (bits.py) wins over the inventory's numbers."""
    from ..vector import bits as B
    want = None
    if numbers:
        want = {int(n) for n in (numbers if isinstance(numbers, (list, tuple)) else str(numbers).replace(" ", "").split(",")) if str(n).strip()}
    rows = []
    for t in tools:
        n = t.get("number")
        if n is None or (want is not None and int(n) not in want):
            continue
        if only_cnc and not t.get("cnc_ok", True):
            continue
        g = B.BITS.get(int(n), {})
        dia = g.get("dia", t.get("dia_in"))
        bits = [t.get("type") or g.get("shape", "bit")]
        if dia:
            bits.append(f"{_f(dia)} dia")
        if g.get("angle") and g.get("shape") == "v":
            bits.append(f"{g['angle']:.0f} deg V")
        elif t.get("taper_deg"):
            bits.append(f"{t['taper_deg']} deg taper")
        if g.get("ball_r") or t.get("ball_radius_in"):
            bits.append(f"R{_f(g.get('ball_r') or t.get('ball_radius_in'))}")
        cut = g.get("flute", t.get("flute_in"))
        lines = [" - ".join(bits)]
        dims = []
        if t.get("shank_in"):
            dims.append(f"shank {_f(t['shank_in'])}")
        if cut:
            dims.append(f"cut {_f(cut)}")
        if t.get("oal_in"):
            dims.append(f"OAL {_f(t['oal_in'])}")
        if dims:
            lines.append(", ".join(dims))
        lines.append(f"{t.get('brand', '')} {t.get('model', '')}".strip())
        rows.append(dict(T=int(n), title=f"T{int(n)}", lines=lines, shop_id=t.get("shop_id", ""), code=f"T{int(n)} {t.get('shop_id', '')}".strip(),
                         proven=bool(g)))
    rows.sort(key=lambda r: r["T"])
    if not rows:
        raise ValueError(f"no bits to label (asked for {sorted(want) if want else 'all'})")
    return rows


def make_pdf(rows, out, label_w=2.625, label_h=1.0, cols=3, page=(8.5, 11.0), margin=0.5, qr=True, font_pt=10.0):
    """the labels on letter pages -> the PDF path, pages, labels"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = ["Arial", "Microsoft YaHei", "MS Gothic", "DejaVu Sans"]   # some makers' names are Chinese
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.patches import Rectangle
    from . import shopcode as SC
    font_pt = max(float(font_pt), PT_MIN)
    big = max(font_pt * 2.0, 20.0)
    pw, ph = page
    per_row = max(1, min(int(cols), int((pw - 2 * margin) // label_w)))
    per_col = max(1, int((ph - 2 * margin) // label_h))
    per_page = per_row * per_col
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    pages = 0
    sizes = []
    with PdfPages(out) as pdf:
        for p0 in range(0, len(rows), per_page):
            fig = plt.figure(figsize=(pw, ph))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(0, pw)
            ax.set_ylim(0, ph)
            ax.axis("off")
            for k, r in enumerate(rows[p0:p0 + per_page]):
                cx, cy = margin + (k % per_row) * label_w, ph - margin - (k // per_row + 1) * label_h
                ax.add_patch(Rectangle((cx, cy), label_w, label_h, fill=False, lw=0.4, ec="black", ls=(0, (2, 2))))
                qr_w = 0.0
                if qr:
                    m, _ = SC.qr_matrix(r["code"], "L", border=0)
                    n = m.shape[0]
                    s = (label_h - 0.16) / n
                    qr_w = n * s + 0.08
                    ox, oy = cx + label_w - qr_w, cy + 0.08
                    for i, j in zip(*m.nonzero()):
                        ax.add_patch(Rectangle((ox + j * s, oy + (n - 1 - i) * s), s, s, lw=0, fc="black"))
                tx = cx + 0.08
                ax.text(tx, cy + label_h - 0.08, r["title"], fontsize=big, fontweight="bold", color="black", va="top", ha="left")
                sizes.append(big)
                ax.text(tx + 0.75, cy + label_h - 0.1, r["shop_id"], fontsize=font_pt, color="black", va="top", ha="left")
                y = cy + label_h - 0.48
                for ln in r["lines"]:
                    width_in = label_w - qr_w - 0.16
                    fs = font_pt
                    txt = ln if len(ln) * fs * 0.55 / 72 <= width_in else ln[: max(4, int(width_in * 72 / (fs * 0.55)) - 1)] + "~"
                    ax.text(tx, y, txt, fontsize=fs, color="black", va="top", ha="left")
                    sizes.append(fs)
                    y -= fs / 72 * 1.25
                    if y < cy + 0.05:
                        break
            pdf.savefig(fig)
            plt.close(fig)
            pages += 1
    return dict(pdf=out, pages=pages, labels=len(rows), smallest_pt=min(sizes) if sizes else None, per_page=per_page)


def load_tools(shopdata):
    with open(os.path.join(shopdata, "tools.json"), encoding="utf8") as f:
        return json.load(f)["tools"]
