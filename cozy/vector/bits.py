"""The bits the vector toolpaths may use, with the geometry each one is PROVEN to have and where that came from.

Rules:
  * the Masso runs spindle tools T1-T100 only (T0 = dry-run laser, T111 = laser; docs.masso.com.au/supported-g-codes/t-tool-number),
    so a library number above 100 cannot be posted - it is listed with the reason and refused;
  * a V-bit carves no deeper than the part of its cone we KNOW: the T25 90 deg is confirmed by its shank marking "1/4 x 2 x 90"
    (1/4 shank); its cutting diameter is not measured yet, so we never ask for more than the 1/4 shank width (0.125 deep at 90 deg);
  * feeds: Joe's feed in shopdata/feeds.json always wins; otherwise the default here, marked with where it came from."""
import math

from ..cam import ncgen

# number: shape, dia (cutting), angle (V included angle), flute (usable cut length), rpm, label, source of the geometry
BITS = {
    1: dict(shape="flat", dia=0.5, flute=3.0, rpm=15000, label="SpeTool W02012 1/2 compression (SHOP-010)", source="shop packet, proven 10-10+"),
    2: dict(shape="flat", dia=0.25, flute=1.0, rpm=18000, label="EANOSIC E218 1/4 upcut (SHOP-026)", source="shop packet, proven 10-10+"),
    3: dict(shape="flat", dia=0.25, flute=2.0, rpm=18000, label="EANOSIC E251 1/4 upcut, 2 in cut (SHOP-144)",
          source="Tool Inventory R2.csv 10-26-2026, IMG_1738: E251 1/4 shank, 1/4 dia, 2 in cut, 4 in overall"),
    4: dict(shape="flat", dia=0.125, flute=0.5, rpm=18000, label="SpeTool W04006 1/8 downcut (SHOP-005)", source="manufacturer: 1/8 cutter, 1/2 flute"),
    6: dict(shape="flat", dia=0.125, flute=0.669, rpm=18000, label="Genmitsu 3.175 mm flat (SHOP-127)",
            source="tool library T6 (shop.py SHOP_TOOLS): 1/8 cutter, 17 mm flute - the long 1/8 for 5 / 6 mm Domino slots (Add-ins A)"),
    5: dict(shape="flat", dia=0.25, flute=1.0, rpm=18000, label="EANOSIC E104 1/4 compression (SHOP-044)", source="shop packet, proven 10-10+"),
    7: dict(shape="ball", dia=0.25, flute=1.125, rpm=18000, label="EANOSIC E231 1/4 ball (SHOP-027)", source="shop packet, proven 10-10+"),
    29: dict(shape="ball", dia=0.5, flute=1.0, reach=4.5, oal=6.0, stickout=4.75, to_flare=5.0, rpm=16000,
             label="Amana 46493 1/2 ball, long reach (SHOP-023)",
             source="Amana: 1/2 dia R1/4, 1 in cut, 1/2 shank, 6 in OAL, REDUCED NECK; Joe measured 10-24: 5 in from the tip to the flare, "
                    "4.75 in stick-out as he chucks it - reach = stick-out less 1/4 under the collet nut (the flare is inside the collet)"),
    47: dict(shape="flat", dia=0.5, flute=1.25, reach=5.0, oal=7.0, rpm=16000, label="Amana 46596 1/2 3-flute upcut, 7 in long (SHOP-047)",
             source="Amana: 1/2 dia, 1-1/4 cut, 1/2 shank, 7 in OAL, reduced neck - bought for deep work (Joe 10-22); T47 = SHOP-047 "
                    "(no Masso number was set): deep rotary roughing, set to the stick-out each program names"),
    8: dict(shape="tapered_ball", dia=0.125, ball_r=0.0625, taper=3.58, flute=1.0, rpm=18000, label="SpeTool W01014 1/8 tapered ball (SHOP-016)",
            source="manufacturer: R1/16 tip, 3.58 deg taper; proven on the dresser carvings"),
    9: dict(shape="tapered_ball", dia=0.0625, ball_r=0.03125, taper=5.38, flute=1.0, rpm=18000, label="SpeTool W01015 1/16 tapered ball (SHOP-014)",
            source="manufacturer: R1/32 tip, 5.38 deg taper; proven on the dresser carvings"),
    25: dict(shape="v", dia=0.25, angle=90.0, flute=0.125, rpm=18000, label="FSCGE-60297 90 deg carving V (SHOP-019)",
             source="angle + 1/4 shank CONFIRMED by the shank marking (IMG_1624); cutting dia not measured - carving limited to the "
                    "1/4 shank width (0.125 deep)"),
    10: dict(shape="dovetail", dia=0.5, angle=14.0, flute=0.5, rpm=16000, label="Amana 45804 1/2 x 14 deg dovetail (SHOP-051)",
             source="tool library T10 (MATCHFIT leaf 10-12): 1/2 dia at the tip, 14 deg, 1/2 cut; the heightfield sees it as a 1/2 column "
                    "(it cannot show an undercut), so it is judged against the socket's widest outline"),
    24: dict(shape="v", dia=0.25, angle=60.0, flute=0.2165, rpm=18000, label="FSCGE-60297 60 deg carving V (SHOP-018)",
             source="angle from the set label only (convention not confirmed) - not chosen by the helper"),
    26: dict(shape="v", dia=0.25, angle=30.0, flute=0.4665, rpm=18000, label="FSCGE-60297 30 deg carving V (SHOP-020)",
             source="Tool Inventory R2.csv SHOP-020 (FSCGE-60297 30deg, 1/4 shank) - angle from set label, not chosen by helper"),
}
NOT_POSTABLE = {101: "Whiteside 1541 60 deg V (fully specified) is library number 101 - the Masso takes T1-T100 only; give it a number "
                     "1-100 in the tool library before CAM can use it"}
# default feeds (ipm) per bit + operation; Joe's own entries in feeds.json win over these
DEFAULT_FEEDS = {
    (2, "profile"): dict(feed=100, plunge=20, depth_per_pass=0.125, src="shop feeds T2 pocket (proven); profile = same cut"),
    (2, "pocket"): dict(feed=100, plunge=15, depth_per_pass=0.125, stepover=0.4, src="shopdata feeds T2|pine|pocket"),
    (3, "pocket"): dict(feed=100, plunge=15, depth_per_pass=0.125, stepover=0.4,
                        src="same gentle pocket as T2 (1/4 dia, Joe 10-14 ~100 IPM at 1/8). No proven feed for a ~2.2 in stickout; not the 250 IPM relief rough"),
    (3, "profile"): dict(feed=100, plunge=15, depth_per_pass=0.125,
                         src="same gentle pocket as T2 (1/4 dia, Joe 10-14 ~100 IPM at 1/8). No proven feed for a ~2.2 in stickout"),
    (5, "profile"): dict(feed=100, plunge=20, depth_per_pass=0.17, src="shopdata feeds T5|pine|cutout (proven on the door panel cutout)"),
    (5, "pocket"): dict(feed=100, plunge=15, depth_per_pass=0.125, stepover=0.4, src="T2 pocket feeds on the same-size compression bit"),
    (1, "profile"): dict(feed=90, plunge=20, depth_per_pass=0.17, src="shopdata feeds T1|pine|profile"),
    (1, "pocket"): dict(feed=100, plunge=15, depth_per_pass=0.125, stepover=0.4, src="shopdata feeds T1|pine|pocket"),
    (4, "profile"): dict(feed=50, plunge=15, depth_per_pass=0.0625, src="Fusion owned library 'flat18' MIDLINE (Joe 10-4)"),
    (4, "pocket"): dict(feed=50, plunge=15, depth_per_pass=0.0625, stepover=0.4, src="Fusion owned library 'flat18' MIDLINE (Joe 10-4)"),
    (6, "pocket"): dict(feed=50, plunge=15, depth_per_pass=0.0625, stepover=0.4, src="T4's 1/8 feeds (same cutter size) - Joe to confirm on a test slot"),
    (6, "profile"): dict(feed=50, plunge=15, depth_per_pass=0.0625, src="T4's 1/8 feeds (same cutter size) - Joe to confirm on a test slot"),
    (2, "drill"): dict(feed=30, plunge=30, depth_per_pass=0.25, src="peck = T2 deepest single plunge 0.25 (CozyCheck PECK_MAX)"),
    (5, "drill"): dict(feed=30, plunge=30, depth_per_pass=0.2, src="peck = T5 deepest single plunge 0.20 (CozyCheck PECK_MAX)"),
    (4, "drill"): dict(feed=20, plunge=12, depth_per_pass=0.125, src="T4 1/8 pilot holes: pecks of 1/8 (its deepest single plunge 0.15), slow - a downcut packs chips"),
    (1, "drill"): dict(feed=30, plunge=25, depth_per_pass=0.25, src="peck = T1 1/2 deepest single plunge 0.30 (CozyCheck PECK_MAX), held to 1/4"),
    (25, "vcarve"): dict(feed=60, plunge=20, depth_per_pass=0.125, src="Fusion owned library 'vbit' MIDLINE (Joe 10-4)"),
    (24, "vcarve"): dict(feed=60, plunge=20, depth_per_pass=0.125, src="Fusion owned library 'vbit' MIDLINE (Joe 10-4)"),
    (26, "vcarve"): dict(feed=60, plunge=20, depth_per_pass=0.125, src="Fusion owned library 'vbit' MIDLINE (Joe 10-4)"),
    (25, "engrave"): dict(feed=60, plunge=20, depth_per_pass=0.0625, src="Fusion owned library 'vbit' MIDLINE (Joe 10-4)"),
    (4, "engrave"): dict(feed=50, plunge=15, depth_per_pass=0.0625, src="Fusion owned library 'flat18' MIDLINE (Joe 10-4)"),
    (1, "relief_rough"): dict(feed=150, plunge=30, depth_per_pass=0.25, stepover=0.20, src="Our Cozy Shop T1 1/2 in flat relief_rough (150 ipm, 1/4 in stepdown)"),
    (47, "relief_rough"): dict(feed=120, plunge=25, depth_per_pass=0.20, stepover=0.20, src="Our Cozy Shop T47 1/2 in 7-in OAL long-reach relief_rough (120 ipm, 1/5 in stepdown)"),
    (47, "pocket"): dict(feed=80, plunge=12, depth_per_pass=0.1, stepover=0.4, src="T1 pocket slowed for the 7 in long T47 (deep tilted-leaf mortises / shoulders, TASK_008) - starting numbers, not proven: air pass, then pine"),
    (2, "relief_rough"): dict(feed=250, plunge=30, depth_per_pass=0.125, stepover=0.17, src="shopdata feeds T2|pine|relief_rough"),
    (3, "relief_rough"): dict(feed=120, plunge=20, depth_per_pass=0.125, stepover=0.15, src="Our Cozy Shop T3 1/4 in 2-in cut long-reach relief_rough (120 ipm, 1/8 in stepdown)"),
    (7, "relief_finish"): dict(feed=300, plunge=40, depth_per_pass=None, stepover=0.025, src="Our Cozy Shop T7 1/4 ball relief_finish (10% stepover for quality + safe load)"),
    (29, "relief_finish"): dict(feed=140, plunge=30, depth_per_pass=None, stepover=0.05,
                                src="Fusion's Lady's Chair programs LC13A/B: Amana 46493 at 140 ipm"),
    (7, "relief_detail"): dict(feed=120, plunge=25, depth_per_pass=None, stepover=0.02, src="Fusion's Lady's Chair LC13A: E231 1/4 ball rest at 120 ipm"),
    (8, "relief_detail"): dict(feed=250, plunge=25, depth_per_pass=None, stepover=0.025, src="shopdata feeds T8|pine|relief_detail"),
    (9, "relief_fine_detail"): dict(feed=150, plunge=15, depth_per_pass=None, stepover=0.015, src="shopdata feeds T9|pine|relief_fine_detail"),
    (7, "engrave"): dict(feed=90, plunge=25, depth_per_pass=0.0625, src="Fusion owned library 'ball14' MIDLINE (Joe 10-4)"),
}
# CozyCheck limits it applies to every bit (kept here for the bits CozyCheck does not know yet - the V-bits)
LOAD_LIMIT = {3: 0.0625, 25: 0.03, 24: 0.03, 29: 0.125, 47: 0.125}   # 3: same 1/4 slot as T2; 29: a 1/2 ball takes what the 1/2 flat T1 does
PECK_MAX = {3: 0.125, 25: 0.125, 24: 0.2, 29: 0.3, 47: 0.3, 10: 0.0}  # 3: 1/8 on the long stickout; 10: a dovetail bit never plunges into wood


def reach(n):
    """how deep below the wood this bit may cut: its known reach (a reduced-neck bit) or its flute"""
    b = bit(n)
    return float(b.get("reach") or b["flute"])


def bit(n):
    n = int(n)
    if n in NOT_POSTABLE:
        raise ValueError(NOT_POSTABLE[n])
    if not 1 <= n <= 100:
        raise ValueError(f"T{n}: the Masso takes spindle tools T1-T100 only")
    if n not in BITS:
        raise ValueError(f"T{n} has no proven geometry for vector CAM yet (proven: {sorted(BITS)}) - measure it first (set_tool)")
    b0 = BITS[n]
    oal = b0.get("oal")
    if oal is not None:                                  # T45: the shank cap - no length on the record may exceed the bit's body
        cap = float(oal) - 0.75                          # the collet must hold at least 3/4 in of the shank (rotary3d.GRIP)
        for _k in ("flute", "reach"):
            _v = b0.get(_k)
            if _v is not None and float(_v) > cap + 1e-9:
                raise ValueError(f"T{n}: its record gives a {float(_v):g} in {_k} but the bit is only {float(oal):g} in overall - the shank would be in the cut (leave 3/4 in for the collet)")
    return dict(BITS[n], number=n)


def header_tool(n):
    """(shop id, model, desc, dia, flute, rpm) for the Masso post header"""
    b = bit(n)
    if n in ncgen.TOOLS:
        return ncgen.TOOLS[n]
    sid = b["label"].split("(")[-1].rstrip(")")
    return (sid, b["label"].split(" (")[0], f"{b['angle']:.0f} deg V, 1/4 shank" if b["shape"] == "v" else b["shape"], b["dia"], b["flute"], b["rpm"])


def feeds(shop, n, op, material="pine"):
    """(feeds dict, why text). Joe's entry in feeds.json wins; then any shop entry; then the default here."""
    try:
        f = shop.feed(int(n), material, op)
        return dict(feed=f.get("feed"), plunge=f.get("plunge"), depth_per_pass=f.get("depth_per_pass"), stepover=f.get("stepover")), \
            f"shop feeds {f['key']} ({'Joe' if f.get('source') == 'joe' else f.get('source')})"
    except KeyError:
        pass
    d = DEFAULT_FEEDS.get((int(n), op))
    if d is None:
        raise KeyError(f"no feed for T{n} {op} - set one in Libraries (set_feed) first")
    return {k: v for k, v in d.items() if k != "src"}, d["src"]


def v_depth_for_width(n, width):
    """depth at which a V-bit cuts `width` wide"""
    b = bit(n)
    return width / 2.0 / math.tan(math.radians(b["angle"] / 2.0))


def v_width_at_depth(n, depth):
    b = bit(n)
    return 2.0 * depth * math.tan(math.radians(b["angle"] / 2.0))


def profile_fn(n):
    """height of the bit surface above its tip at radius rho (np.inf outside the cutter) - for our own audit and CozyCheck"""
    import numpy as np
    b = bit(n)
    r = b["dia"] / 2.0
    if b["shape"] in ("flat", "dovetail"):                  # a dovetail bit seen from above: its 1/2 tip as a column
        return (lambda rho: np.where(rho <= r, 0.0, np.inf)), r
    if b["shape"] == "ball":
        return (lambda rho: np.where(rho <= r, r - np.sqrt(np.clip(r * r - rho * rho, 0, None)), np.inf)), r
    if b["shape"] == "v":
        t = math.tan(math.radians(b["angle"] / 2.0))
        return (lambda rho: np.where(rho <= r, rho / t, np.inf)), r
    if b["shape"] == "tapered_ball":                         # the same shape relief_nc / CozyCheck use (cone out to 0.2 in)
        R, a = b["ball_r"], math.radians(b["taper"])
        rt, h0 = R * math.cos(a), R - R * math.sin(a)
        return (lambda rho: np.where(rho <= rt, R - np.sqrt(np.clip(R * R - rho * rho, 0, None)),
                                     np.where(rho <= 0.2, h0 + (rho - rt) / math.tan(a), np.inf))), 0.2
    raise ValueError(b["shape"])


# ------------------------------------------------------------------------------------------------ bits Joe measured (checklist D 10-20)
BUILTIN = dict(BITS)                     # the proven shop bits above: fixed (tool_add / tool_remove never touch them)


def _custom_file():
    import os
    from ..libs.shop import SHOPDATA
    return os.path.join(os.environ.get("COZY_SHOPDATA", SHOPDATA), "tools_custom.json")


def load_custom():
    """the bits Joe added in the Tool Library (cam_more_api.tool_add) join BITS; a removed one leaves it"""
    import json
    import os
    for n in [k for k in BITS if k not in BUILTIN]:
        BITS.pop(n)
    from .. import safefile as SF
    for k, e in (SF.load_json(_custom_file()) or {}).items():
        if int(k) not in BUILTIN:
            BITS[int(k)] = dict(e, custom=True)
    return {k: v for k, v in BITS.items() if k not in BUILTIN}


def save_custom(n, entry):
    import json
    import os
    from .. import safefile as SF
    p = _custom_file()
    with SF.held(p):                                                  # T3d: the one safe save, one writer at a time
        d = SF.load_json(p, {})
        d[str(int(n))] = entry
        SF.save_json(p, d)
    load_custom()
    return dict(added=int(n), bit=bit(n))


def remove_custom(n):
    import json
    import os
    if int(n) in BUILTIN:
        raise ValueError(f"T{n} is a proven shop bit - it stays")
    from .. import safefile as SF
    p = _custom_file()
    with SF.held(p):                                                  # T3d
        d = SF.load_json(p, {})
        if str(int(n)) not in d:
            raise KeyError(f"T{n} is not a bit added in the Tool Library")
        d.pop(str(int(n)))
        SF.save_json(p, d)
    load_custom()
    return dict(removed=int(n))


try:
    load_custom()
except Exception:                                            # noqa: BLE001 - a broken file never stops the proven bits
    pass

