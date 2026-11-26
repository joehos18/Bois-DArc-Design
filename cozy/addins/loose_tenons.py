"""LOOSE TENONS ("Dominos") for Bois D'Arc Design's Domino Joint (Add-ins A, Joe 10-20: "all I need to know is what size you want and if I don't
have them already we can just order them and keep track of the cost so we can apply that to the order or we can make our own").

Joe owns NO Domino tool: the CNC cuts both halves of every joint (round-ended slots: end-grain halves on the folding leaf, face halves
flat). This module is the supply side, our own code:

  SIZES        the standard tenons (DF500 / DF700 sizes, mm) + the shop-made Cozy Dominos CD-12 (0.495) and CD-16 (0.620), any length
  stock        shopdata/loose_tenons.json: what is on the shelf (seeded: Festool 5x19x30 beech 2 x 300, Taytools 8x50x22 beech 120) and
               every design's planned use; a use's tenons come off the shelf when one of the design's jobs is PUBLISHED
  Joseph's List shopdata/shop_shopping_list.json: the shop's buy list - part number, qty, price (blank = "Joe to confirm"), the design it is
               for. Never buys anything.
  Cozy Dominos the CNC job that makes them from quartersawn stock planed to thickness: a 1/4 ball sweeps the full bullnose along every
               strip's long edges (top face, then the board turned end over end; bridges hold the strips), then the miter saw cuts
               them to length (shop recipe, door-engineering 06-shop-method).

Prices are Joe's: a blank price stays blank and the quote says "price not set" instead of guessing."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import datetime
import json
import math
import os
import threading

MM = 1 / 25.4
_LOCK = threading.Lock()

# thickness -> (width, [lengths]) in mm; DF500 and DF700 standard tenons
STANDARD = {4: (17, [20]), 5: (19, [30]), 6: (20, [40]), 8: (22, [40, 50, 80, 100]), 10: (24, [50, 80, 100]), 12: (26, [100, 140]),
            14: (28, [100, 140])}
PART_NO = {"12x26x100": "Festool 498216", "14x28x100": "Festool 498218"}
# shop-made Cozy Dominos: thickness (in), the widths the shop rips (in)
COZY = {"CD-12": (0.495, [1.0, 2.0, 2.5, 3.0]), "CD-16": (0.620, [2.5, 3.0])}
SEED_STOCK = [
    dict(id="festool_5x19x30", size="5x19x30", maker="Festool", part_no="Festool 5x30 beech (part no: Joe to confirm)", species="beech", qty=600, price=None,
         note="2 packs x 300 (shop-tool-assets) - Joe to confirm the count and the price"),
    dict(id="taytools_8x22x50", size="8x22x50", maker="Taytools", part_no="Taytools 8x50x22", species="beech", qty=120, price=None,
         note="sold as 8x50x22 (= 8 thick x 22 wide x 50 long) - Joe to confirm the price"),
]
SEED_LIST = [
    dict(item="Festool Domino 12x26x100 beech", part_no="Festool 498216", size="12x26x100", qty=None, price=None, for_="doors (backup to Cozy "
         "Dominos CD-12)", added="10-06-2026", status="to order", note="already on Joseph's List; qty and price - Joe to confirm"),
    dict(item="Festool Domino 14x28x100 beech", part_no="Festool 498218", size="14x28x100", qty=None, price=None, for_="doors (backup to Cozy "
         "Dominos CD-16)", added="10-06-2026", status="to order", note="already on Joseph's List; qty and price - Joe to confirm"),
]

from .. import safefile as SF  # T3d: the one safe save for every shared file

def folder():
    from ..libs import shop
    return os.environ.get("COZY_LOOSE_TENONS_DIR") or shop.SHOPDATA


def _path(name):
    return os.path.join(folder(), name)


def _load(name, seed):
    p = _path(name)
    d = SF.load_json(p)
    return json.loads(json.dumps(seed)) if d is None else d


def _save(name, data):
    SF.save_json(_path(name), data)


def stock():
    return _load("loose_tenons.json", dict(note="Loose tenons on the shelf (qty) and every design's planned use. A use comes off the shelf "
                                                "when one of the design's jobs is published. Prices: Joe's (blank = not set).",
                                           stock=SEED_STOCK, uses=[]))


def buy_list():
    return _load("shop_shopping_list.json", dict(note="Joseph's List: what the shop needs to buy. Bois D'Arc Design adds lines, never buys. Prices are "
                                                  "Joe's (blank = Joe to confirm).", items=SEED_LIST))


# ------------------------------------------------------------------ sizes
def parse_size(s):
    """'8x22x50' / 'CD-12 x 2 x 3' -> dict(kind, t, w, l) in INCHES (l None = any length for a Cozy Domino)"""
    s = str(s).strip().upper().replace(" ", "")
    if s.startswith("CD-"):
        parts = s.split("X")
        kind = parts[0]
        if kind not in COZY:
            raise ValueError(f"{s}: Cozy Dominos are {sorted(COZY)}")
        t, widths = COZY[kind]
        w = float(parts[1]) if len(parts) > 1 and parts[1] else max(widths)
        l = float(parts[2]) if len(parts) > 2 and parts[2] else None
        return dict(kind=kind, t=t, w=w, l=l, name=f"{kind} x {w:g} x {l:g}" if l else f"{kind} x {w:g}", shop_made=True)
    try:
        t, w, l = (float(x) for x in s.split("X"))
    except ValueError:
        raise ValueError(f"{s}: a tenon size is thick x wide x long in mm (8x22x50) or CD-12 / CD-16")
    if int(t) not in STANDARD or STANDARD[int(t)][0] != int(w) or int(l) not in STANDARD[int(t)][1]:
        raise ValueError(f"{s}: not a standard tenon - {', '.join(f'{k}x{v[0]}x{v[1]}' for k, v in STANDARD.items())}")
    return dict(kind="standard", t=t * MM, w=w * MM, l=l * MM, name=f"{int(t)}x{int(w)}x{int(l)}", shop_made=False)


def in_stock(size_name):
    st = stock()
    return sum(int(x.get("qty") or 0) for x in st["stock"] if x["size"].upper() == size_name.upper())


def reserved(size_name, but=None):
    """tenons of this size planned (not yet published) by other designs"""
    st = stock()
    return sum(int(u["qty"]) for u in st["uses"] if u["size"].upper() == size_name.upper() and u["status"] == "planned"
               and u["supply"] == "stock" and (u["design"], u["joint"]) != but)


def unit_price(size_name):
    for x in stock()["stock"]:
        if x["size"].upper() == size_name.upper() and x.get("price") not in (None, ""):
            return float(x["price"])
    return None


# ------------------------------------------------------------------ a design's use
def plan_use(design, joint, size_name, qty, supply, made_job=None, made_cost=None):
    """record (or replace) one joint's tenons for a design: supply stock | order | make -> the use + the shelf's answer"""
    if supply not in ("stock", "order", "make"):
        raise ValueError("supply: stock, order or make")
    with _LOCK, SF.held(_path("loose_tenons.json")):            # T3d: another engine's write is not lost
        st = stock()
        st["uses"] = [u for u in st["uses"] if (u["design"], u["joint"]) != (design, joint) or u["status"] == "published"]
        have = in_stock(size_name) - reserved(size_name, but=(design, joint))
        short = max(0, int(qty) - max(have, 0)) if supply == "stock" else 0
        price = unit_price(size_name) if supply != "make" else None
        use = dict(design=design, joint=joint, size=size_name, qty=int(qty), supply=supply, status="planned",
                   unit_price=price, cost=(round(price * int(qty), 2) if price is not None else made_cost),
                   made_job=made_job, short=short, added=_RD.job_date())
        st["uses"].append(use)
        _save("loose_tenons.json", st)
    return dict(use=use, on_shelf=in_stock(size_name), free=max(have, 0), short=short)


def order(design, size_name, qty, part_no=None):
    """a line on Joseph's List (never buys): part number, qty, price blank = Joe to confirm, the design it is for"""
    with _LOCK, SF.held(_path("shop_shopping_list.json")):           # T3d
        bl = buy_list()
        line = next((i for i in bl["items"] if i.get("size", "").upper() == size_name.upper() and i.get("for_") == design and i["status"] == "to order"), None)
        if line is None:
            line = dict(item=f"Domino loose tenon {size_name}", part_no=part_no or PART_NO.get(size_name) or "Joe to confirm", size=size_name, qty=0,
                        price=None, for_=design, added=_RD.job_date(), status="to order",
                        note="price: Joe to confirm - Bois D'Arc Design never buys")
            bl["items"].append(line)
        line["qty"] = int(qty)
        _save("shop_shopping_list.json", bl)
    return line


def published(design):
    """a job of `design` was published: its planned stock uses come off the shelf (once) -> what changed"""
    out = []
    with _LOCK, SF.held(_path("loose_tenons.json")):            # T3d
        st = stock()
        for u in st["uses"]:
            if u["design"] != design or u["status"] != "planned":
                continue
            if u["supply"] == "stock":
                left = int(u["qty"])
                for x in st["stock"]:
                    if x["size"].upper() == u["size"].upper() and left > 0:
                        take = min(left, int(x.get("qty") or 0))
                        x["qty"] = int(x.get("qty") or 0) - take
                        left -= take
                u["short_at_publish"] = left
            u["status"] = "published"
            u["published"] = _RD.job_date()
            out.append(dict(size=u["size"], qty=u["qty"], supply=u["supply"]))
        if out:
            _save("loose_tenons.json", st)
    return out


def design_lines(design):
    """the quote's hardware lines for a design's loose tenons"""
    lines = []
    for u in stock()["uses"]:
        if u["design"] == design:
            lines.append(dict(item=f"loose tenons {u['size']}", qty=u["qty"], supply=u["supply"], unit_price=u.get("unit_price"),
                              cost=u.get("cost"), status=u["status"], joint=u["joint"]))
    return lines


# ------------------------------------------------------------------ Cozy Dominos: the CNC job's geometry
def bullnose_profile(t, channel):
    """a moulding profile (u from the rail outward-in, h below the top): a channel `channel` wide to half the thickness, then a quarter
    round of radius t/2 up to the face - one face's half of the full bullnose"""
    r = t / 2.0
    prof = [[0.0, -r], [channel, -r]]
    for k in range(1, 25):
        u = r * k / 24.0
        prof.append([round(channel + u, 5), round(-(r - math.sqrt(max(r * r - (r - u) ** 2, 0.0))), 5)])
    return prof


def strip_layout(t, w, length, qty, blank_l=43.5, blank_w=24.0, margin=1.5, channel=0.3, kerf=0.125):
    """strips W wide along X (the grain), as many tenons of `length` per strip as fit (saw kerf between): -> dict(strips [(y0, y1)],
    per_strip, tenons, blank (l, w), board_feet)"""
    per = int((blank_l - 2 * margin + kerf) // (length + kerf))
    if per < 1:
        raise ValueError(f"a {length:g} tenon is longer than a strip ({blank_l - 2 * margin:g})")
    n_strips = math.ceil(qty / per)
    pitch = w + 2 * channel
    fit = int((blank_w - 2 * margin + 2 * channel) // pitch)
    if fit < 1:
        raise ValueError(f"a {w:g} wide tenon does not fit a {blank_w:g} blank")
    n_strips = min(n_strips, fit)
    per = min(per, math.ceil(qty / n_strips))                       # strips only as long as the order needs (12 in at least, for the screws)
    blank_l = round(max(12.0, 2 * margin + per * (length + kerf) - kerf), 4)
    bw = round(2 * margin + n_strips * w + (n_strips - 1) * 2 * channel, 4)
    strips = [(round(margin + k * pitch, 4), round(margin + k * pitch + w, 4)) for k in range(n_strips)]
    rough_t = 1.0 if t <= 0.8 else 1.25                              # 4/4 rough planes to 0.495 / 0.620
    return dict(strips=strips, per_strip=per, tenons=min(qty, per * n_strips), blank=(blank_l, bw),
                board_feet=round(blank_l * bw * rough_t / 144.0, 2), rough=rough_t)
