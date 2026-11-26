"""The framing LUMBER LIST (Bois D'Arc Design BIM, 10-20): what to buy for the framing - 2x4 / 2x6 / 2x10 ... by stock length, counts,
board feet and dollars - from framing.py's members.

  * full-length studs, kings and backers that are exactly a precut length (92-5/8 for the 97-1/8 wall) are bought precut
  * everything else is packed into stock sticks (8 .. 20 ft) longest first, each short piece into the first offcut it fits
    (1/8 kerf), so cripples, jacks and blocks come out of the plates' and headers' offcuts before a new stick is opened
  * board feet are NOMINAL (2 x 6 x 14 ft = 14 bf), the way the yard bills
  * prices come from shopdata/framing_lumber.json (seed prices until Joe confirms them; the file says which) - the quote adds
    the extra-for-waste the file sets (10 % by default, whole sticks)"""
import collections
import json
import math
import os

from . import model as M

NOM_T = 2
NOM_W = {"2x4": 4, "2x6": 6, "2x8": 8, "2x10": 10, "2x12": 12}
SHOPDATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "shopdata")
FULL_ROLES = {"stud", "king", "backer", "tee"}


def prices_path():
    return os.environ.get("COZY_FRAMING_LUMBER") or os.path.join(SHOPDATA, "framing_lumber.json")


def load_prices(path=None):
    with open(path or prices_path(), encoding="utf-8") as f:
        return json.load(f)


def board_feet(lumber, length_in):
    return NOM_T * NOM_W[lumber] * (length_in / 12.0) / 12.0


def cut_list(members):
    """every cut length per lumber size: [{lumber, length, length_text, count, roles}]"""
    g = collections.defaultdict(lambda: dict(count=0, roles=collections.Counter()))
    for m in members:
        if m["length"] <= 1e-6:
            continue
        k = (m["lumber"], round(m["length"] * 16) / 16)
        g[k]["count"] += 1
        g[k]["roles"][m["role"]] += 1
    out = []
    for (lum, L), v in sorted(g.items(), key=lambda kv: (NOM_W.get(kv[0][0], 99), -kv[0][1])):
        out.append(dict(lumber=lum, length=L, length_text=M.feet_inches(L), count=v["count"],
                        roles=", ".join(f"{n} {r.replace('_', ' ')}" for r, n in sorted(v["roles"].items()))))
    return out


def lumber_list(members, prices=None):
    """what to buy: rows {lumber, stock, stock_in, count, board_feet, price_each, cost} + totals and the packing (which cuts in which
    stick)"""
    P = prices or load_prices()
    kerf = float(P.get("kerf", 0.125))
    stock = [ft * 12.0 for ft in P.get("stock_ft", [8, 10, 12, 14, 16, 18, 20])]
    precut = {k: float(v) for k, v in P.get("precut", {}).items()}
    by = collections.defaultdict(list)
    for m in members:
        if m["length"] > 1e-6:
            by[m["lumber"]].append(m)
    rows, sticks_all, notes = [], [], []
    for lum in sorted(by, key=lambda x: NOM_W.get(x, 99)):
        ms = by[lum]
        pre = collections.Counter()
        rest = []
        for m in ms:
            name = next((k for k, v in precut.items() if m["role"] in FULL_ROLES and abs(m["length"] - v) < 1 / 32), None)
            if name and name in P["prices"].get(lum, {}):
                pre[name] += 1
            else:
                rest.append(m)
        for name, n in sorted(pre.items()):
            each = P["prices"][lum].get(name)
            L = precut[name]
            rows.append(dict(lumber=lum, stock=f"{name} precut", stock_in=L, count=n, board_feet=round(n * board_feet(lum, L), 2),
                             price_each=each, cost=round(n * each, 2) if each is not None else None))
        # pack the rest, longest first
        sticks = []                                                       # [stock_in, remaining, [cuts]]
        for m in sorted(rest, key=lambda m: -m["length"]):
            need = m["length"]
            if need > stock[-1] + 1e-6:
                raise ValueError(f"{m['name']}: {M.feet_inches(need)} is longer than the longest stock ({M.feet_inches(stock[-1])}) - splice it")
            fit = None
            for st in sticks:
                if st[1] >= need - 1e-6:
                    if fit is None or st[1] < fit[1]:
                        fit = st
            if fit is None:
                L = next(s for s in stock if s >= need - 1e-6)
                fit = [L, L, []]
                sticks.append(fit)
            fit[1] -= need + kerf
            fit[2].append(dict(name=m["name"], role=m["role"], length=m["length"]))
        cnt = collections.Counter(st[0] for st in sticks)
        for L in sorted(cnt):
            key = f"{int(L // 12)}"
            each = P["prices"].get(lum, {}).get(key)
            n = cnt[L]
            rows.append(dict(lumber=lum, stock=f"{int(L // 12)}'", stock_in=L, count=n, board_feet=round(n * board_feet(lum, L), 2),
                             price_each=each, cost=round(n * each, 2) if each is not None else None))
            if each is None:
                notes.append(f"no price for {lum} x {int(L // 12)}' in {os.path.basename(prices_path())}")
        sticks_all += [dict(lumber=lum, stock_in=st[0], stock=f"{int(st[0] // 12)}'", offcut=round(max(st[1], 0.0), 3),
                            cuts=[dict(c, length_text=M.feet_inches(c["length"])) for c in st[2]]) for st in sticks]
    cut_in = sum(m["length"] for m in members if m["length"] > 1e-6)
    bought_in = sum(r["stock_in"] * r["count"] for r in rows)
    waste = float(P.get("waste_pct", 10))
    known = [r["cost"] for r in rows if r["cost"] is not None]
    cost = round(sum(known), 2)
    extra_rows = []
    for r in rows:
        extra = math.ceil(r["count"] * waste / 100.0)
        extra_rows.append(dict(r, extra=extra, buy=r["count"] + extra,
                               buy_cost=round((r["count"] + extra) * r["price_each"], 2) if r["price_each"] is not None else None))
    buy_cost = round(sum(r["buy_cost"] for r in extra_rows if r["buy_cost"] is not None), 2)
    return dict(rows=extra_rows, sticks=sticks_all, total_sticks=sum(r["count"] for r in rows), buy_sticks=sum(r["buy"] for r in extra_rows),
                board_feet=round(sum(r["board_feet"] for r in rows), 2), cost=cost, buy_cost=buy_cost, waste_pct=waste,
                yield_pct=round(100.0 * cut_in / bought_in, 1) if bought_in else None, kerf=kerf,
                prices_confirmed=bool(P.get("joe_confirmed")), prices_note=P.get("note", ""), notes=notes,
                cuts=cut_list(members))


def sentence(ll):
    sizes = collections.Counter()
    for r in ll["rows"]:
        sizes[r["lumber"]] += r["count"]
    parts = ", ".join(f"{n} x {lum}" for lum, n in sorted(sizes.items(), key=lambda kv: NOM_W.get(kv[0], 99)))
    s = (f"{ll['total_sticks']} sticks ({parts}), {ll['board_feet']:.0f} board feet, ${ll['cost']:,.2f}; with {ll['waste_pct']:g} % extra "
         f"{ll['buy_sticks']} sticks ${ll['buy_cost']:,.2f}; yield {ll['yield_pct']} %")
    if not ll["prices_confirmed"]:
        s += " - SEED prices, Joe to confirm with the lumber yard"
    return s


def write_csv(ll, path):
    import csv
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Lumber", "Stock", "Count", "Extra", "Buy", "Board feet", "Each $", "Cost $ (buy)"])
        for r in ll["rows"]:
            w.writerow([r["lumber"], r["stock"], r["count"], r["extra"], r["buy"], f"{r['board_feet']:.2f}",
                        "" if r["price_each"] is None else f"{r['price_each']:.2f}", "" if r["buy_cost"] is None else f"{r['buy_cost']:.2f}"])
        w.writerow([])
        w.writerow(["TOTAL", "", ll["total_sticks"], ll["buy_sticks"] - ll["total_sticks"], ll["buy_sticks"], f"{ll['board_feet']:.2f}", "",
                    f"{ll['buy_cost']:.2f}"])
        w.writerow([])
        w.writerow(["CUT LIST", "Length", "Count", "What"])
        for c in ll["cuts"]:
            w.writerow([c["lumber"], c["length_text"], c["count"], c["roles"]])
        if not ll["prices_confirmed"]:
            w.writerow([])
            w.writerow([ll["prices_note"]])
    return path
