"""CUT LIST for a trim takeoff, optimised against the stock lengths Joe buys (8 / 10 / 12 / 16 ft, any he picks): every piece placed on
a board, the fewest feet bought, then waste, linear feet, board feet and cost per moulding - and the quote (cozy quote's own lines:
CNC programs through cam/timing.py, hand work, 18-hour shop days, done-by date, plus the lumber).

Packing: best-fit decreasing on the longest stock, then each board cut down to the shortest stock that still holds its pieces; the same
with every single stock length alone; the plan that buys the fewest feet (then the fewest boards) wins. Each piece is cut `allowance`
long (fit on site) with a saw kerf between pieces."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import math

from . import profiles as PF
from . import scale as SC

# Joe's hands-on minutes per piece (Rowan's starting guesses - Joe to confirm; the quote says so)
HAND_MIN = dict(base=6.0, chair_rail=6.0, crown=12.0, casing=4.0, head=4.0, stool=12.0, apron=5.0, frame=3.0, plinth=3.0, rosette=2.0,
                cope=6.0, board=5.0)
RATE_MACHINE, RATE_HAND = 7.35, 10.00      # $/h (shop-costing skill)


def _bff(items, cap, kerf):
    """best-fit decreasing: items [(len, id)] -> boards [{cap, used, pieces}]"""
    boards = []
    for L, pid in sorted(items, key=lambda x: -x[0]):
        best = None
        for b in boards:
            need = L + (kerf if b["pieces"] else 0.0)
            room = b["cap"] - b["used"] - need
            if room >= -1e-9 and (best is None or room < best[0]):
                best = (room, b)
        if best is None:
            b = dict(cap=cap, used=0.0, pieces=[])
            boards.append(b)
        else:
            b = best[1]
        b["used"] += L + (kerf if b["pieces"] else 0.0)
        b["pieces"].append((pid, L))
    return boards


def pack(items, stocks_in, kerf):
    """-> (boards, how). items [(cut length, id)], stocks in inches"""
    stocks = sorted(stocks_in)
    too_long = [pid for L, pid in items if L > stocks[-1] + 1e-9]
    if too_long:
        raise ValueError(f"{', '.join(too_long)} longer than the longest stock ({SC.show(stocks[-1])})")
    plans = []
    mixed = _bff(items, stocks[-1], kerf)
    for b in mixed:
        b["cap"] = next(s for s in stocks if s >= b["used"] - 1e-9)
    plans.append((mixed, "mixed lengths"))
    for s in stocks:
        if all(L <= s + 1e-9 for L, _ in items):
            plans.append((_bff(items, s, kerf), f"all {SC.show(s)}"))
    best = min(plans, key=lambda p: (sum(b["cap"] for b in p[0]), len(p[0])))
    return best


def cut_list(take, opts, lib=None):
    """takeoff -> per moulding: boards, pieces on each, LF, BF, waste, cost"""
    lib = lib or PF.library()
    P = lib["profiles"]
    groups = {}
    for q in take["pieces"]:
        for k in range(q["qty"]):
            groups.setdefault(q["profile"], []).append((q["length"] + opts["allowance"], q["id"] + (f"#{k + 1}" if q["qty"] > 1 else ""), q))
    out, rows = [], []
    for pk, items in groups.items():
        p = P[pk]
        if p.get("fixed_stock"):
            stocks = [float(p["fixed_stock"])]
        elif p["use"] in ("plinth", "rosette"):
            stocks = [48.0]                                     # blocks come out of a 4 ft board
        else:
            stocks = [ft * 12.0 for ft in opts["stock_ft"]]
        boards, how = pack([(L, pid) for L, pid, _ in items], stocks, opts["kerf"])
        bought = sum(b["cap"] for b in boards)
        installed = sum(q["length"] for _, _, q in items)
        counts = {}
        for b in boards:
            counts[b["cap"]] = counts.get(b["cap"], 0) + 1
        bf = sum(PF.board_feet(p, b["cap"]) for b in boards)
        price = lib["prices"].get(p.get("species", "pine"), lib["prices"].get("pine", 3.25))
        g = dict(profile=pk, name=p["name"], use=p["use"], make=p["make"], species=p.get("species"), blank=p.get("blank"), pack=how,
                 boards=[dict(n=i + 1, stock=b["cap"], stock_show=SC.show(b["cap"]), pieces=[x[0] for x in b["pieces"]],
                              lengths=[SC.show(x[1] - opts["allowance"]) for x in b["pieces"]], offcut=round(b["cap"] - b["used"], 3),
                              offcut_show=SC.show(max(0.0, b["cap"] - b["used"]))) for i, b in enumerate(boards)],
                 buy={SC.show(k): v for k, v in sorted(counts.items())}, pieces=len(items),
                 lf_installed=round(installed / 12, 2), lf_bought=round(bought / 12, 2),
                 waste_pct=round(100 * (1 - installed / bought), 1) if bought else 0.0, board_feet=round(bf, 2), price_bf=price,
                 cost=round(bf * price, 2))
        out.append(g)
        for _, pid, q in sorted(items, key=lambda x: x[1]):
            rows.append(dict(part=f"{pid} {q['room_name']} side {q['side']} {q['kind'].replace('_', ' ')}", qty=1,
                             size=f"{q['show']} {p['name']}"))
    out.sort(key=lambda g: PF.USES.index(g["use"]) if g["use"] in PF.USES else 99)
    tot = dict(lf_installed=round(sum(g["lf_installed"] for g in out), 1), lf_bought=round(sum(g["lf_bought"] for g in out), 1),
               board_feet=round(sum(g["board_feet"] for g in out), 1), cost=round(sum(g["cost"] for g in out), 2),
               boards=sum(len(g["boards"]) for g in out), pieces=sum(g["pieces"] for g in out))
    tot["waste_pct"] = round(100 * (1 - tot["lf_installed"] / tot["lf_bought"]), 1) if tot["lf_bought"] else 0.0
    return dict(mouldings=out, total=tot, rows=rows, prices_confirmed=lib["prices_confirmed"])


def hand_minutes(take, cl):
    """Joe's hands-on time: cutting / coping / nailing each piece + milling each board (starting guesses - Joe to confirm)"""
    m = {}
    for q in take["pieces"]:
        k = q["kind"]
        m[k] = m.get(k, 0.0) + HAND_MIN.get(k, 4.0) * q["qty"]
        if any(str(e).startswith("cope") for e in q["ends"]):
            m["cope"] = m.get("cope", 0.0) + HAND_MIN["cope"] * q["qty"]
    m["board"] = HAND_MIN["board"] * cl["total"]["boards"]
    return {k: round(v, 1) for k, v in m.items()}


def quote(take, cl, programs=None, start=None):
    """cozy quote's lines for the trim job: CNC programs (Masso minutes x runs, setups, bit changes, air passes - cam/timing.py) + Joe's
    hand work + the lumber -> hours, 18-hour shop days, done-by date, dollars"""
    from ..cam import timing
    progs = programs or []
    e = timing.estimate(progs, hand=None, start=start) if progs else dict(programs=[], machine_min=0.0, air_min=0.0, shop_min=0.0,
                                                                          hand_min=0.0, total_h=0.0, shop_days=0.0, done_by=None)
    hm = hand_minutes(take, cl)
    hand = sum(hm.values())
    total_min = e["shop_min"] + hand
    import datetime
    days = total_min / 60.0 / 18.0
    st = start or _RD.job_day() + datetime.timedelta(days=1)
    done = st + datetime.timedelta(days=max(0, math.ceil(days) - 1))
    machine_cost = round(e["shop_min"] / 60.0 * RATE_MACHINE, 2)
    hand_cost = round(hand / 60.0 * RATE_HAND, 2)
    lumber = cl["total"]["cost"]
    q = dict(e, hand_min=round(hand, 1), hand_lines=hm, total_h=round(total_min / 60.0, 2), shop_days=round(days, 2), done_by=done.strftime("%m-%d-%Y"),
             lumber=[dict(item=f"{g['name']}: " + ", ".join(f"{n} x {k}" for k, n in g["buy"].items()) + f" {g['species']} ({g['blank']})",
                          board_feet=g["board_feet"], price_bf=g["price_bf"], cost=g["cost"]) for g in cl["mouldings"]],
             lumber_cost=lumber, machine_cost=machine_cost, hand_cost=hand_cost, total_cost=round(lumber + machine_cost + hand_cost, 2),
             rates=dict(machine=RATE_MACHINE, hand=RATE_HAND), to_confirm=[])
    if not cl["prices_confirmed"]:
        q["to_confirm"].append("lumber prices per board foot (shopdata/trim_library.json 'prices_per_bf') - from the Joe's Hardwood mill sheet")
    q["to_confirm"].append("hand minutes per piece (cut / cope / nail) - starting guesses")
    q["sentence"] = (f"{q['total_h']:.1f} h = {q['shop_days']:.2f} of your 18-hour shop days (CNC {e['machine_min'] / 60:.1f} h cutting + "
                     f"{e['air_min'] / 60:.1f} h air passes + {(e['shop_min'] - e['machine_min'] - e['air_min']) / 60:.1f} h setups / bit changes, "
                     f"hand work {hand / 60:.1f} h); lumber ${lumber:,.2f} ({cl['total']['board_feet']} bd ft), machine ${machine_cost:,.2f}, "
                     f"hands-on ${hand_cost:,.2f} = ${q['total_cost']:,.2f}; done by {q['done_by']} if started tomorrow")
    return q
