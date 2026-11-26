"""The shop's moulding library for house trim (Plans -> Trim). Each profile says what it is for, its finished size, the blank it comes
from (board feet + cost), and how the shop makes it:

  cnc_moulding  our MANUFACTURE moulding op (a 1/4 ball sweeps the profile along the board), the board slid along the fence on the
                4 in dog grid between runs - any stock length (8 / 10 / 12 / 16 ft)
  house_trim    the House Trim family's own proven panel programs (crown R2, chair rail R1 - floral reliefs, 46 in sections joined
                with dowel end joints) - stock is the 46 in section
  stock         square stock from the planer / table saw, edges eased (plinth blocks)

Profiles are [[u, h], ...] across the FACE as it lies face-up on the bed: u from the board edge that rides the rail (in), h <= 0 = depth
below the top. Profiles never have vertical walls (a ball rastering sideways cannot clean one - the chair rail lesson, 10-11).
Joe's own additions / price changes go in shopdata/trim_library.json (same keys); prices there win."""
import json
import math
import os

SHOPDATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "shopdata")
LIB_FILE = os.path.join(SHOPDATA, "trim_library.json")


def _s(a, b, n=12):
    """a smooth S step from depth a to depth b (cosine), n points, unit width"""
    return [(i / n, a + (b - a) * (0.5 - 0.5 * math.cos(math.pi * i / n))) for i in range(n + 1)]


def _seg(u0, u1, pts):
    return [[round(u0 + (u1 - u0) * s, 4), round(h, 4)] for s, h in pts]


def _join(*parts):
    out = []
    for p in parts:
        for q in p:
            if out and abs(out[-1][0] - q[0]) < 1e-6:
                out[-1] = q
            else:
                out.append(q)
    return out


def _round_edge(u0, u1, depth, n=8):
    """a quarter round from the top (h 0) at u0 down to depth at u1 (a roundover at a board edge)"""
    return [[round(u0 + (u1 - u0) * math.sin(t), 4), round(-depth * (1 - math.cos(t)), 4)]
            for t in (i * math.pi / 2 / n for i in range(n + 1))]


DEFAULT = {
    "base_ogee": dict(name="Cozy Ogee Base 5-1/4", use="base", face=5.25, thick=0.75, blank="1x6", species="poplar", make="cnc_moulding",
                      profile=_join([[0.0, 0.0], [4.25, 0.0]], _seg(4.25, 5.0, _s(0.0, -0.375)), [[5.25, -0.375]])),
    "base_square": dict(name="Square Edge Base 3-1/2", use="base", face=3.5, thick=0.75, blank="1x4", species="pine", make="cnc_moulding",
                        profile=_join([[0.0, 0.0], [3.25, 0.0]], _round_edge(3.25, 3.5, 0.1875))),
    "casing_colonial": dict(name="Cozy Colonial Casing 3-1/4", use="casing", face=3.25, thick=0.75, blank="1x4", species="poplar",
                            make="cnc_moulding", note="bead on the jamb edge, flat field, ogee on the outside edge (passes only where wood comes off)",
                            profile=_join(_seg(0.0, 0.375, _s(-0.1875, 0.0, 8)), [[2.375, 0.0]], _seg(2.375, 3.125, _s(0.0, -0.25, 10)),
                                          [[3.25, -0.25]])),
    "casing_craftsman": dict(name="Craftsman Flat Casing 3-1/2", use="casing", face=3.5, thick=0.75, blank="1x4", species="poplar",
                             make="cnc_moulding", profile=_join([[0.0, -0.0625], [0.125, 0.0], [3.375, 0.0], [3.5, -0.0625]])),
    "crown_cove": dict(name="Cozy Cove Crown 3-1/2 (45 deg)", use="crown", face=3.5, thick=0.75, blank="1x4", species="poplar",
                       make="cnc_moulding", spring=45.0, projection=2.5, drop=2.5,
                       note="back bevels (45 deg both edges) ripped on the Delta table saw after the face is cut",
                       profile=_join([[0.0, -0.125]], _seg(0.25, 3.0, _s(-0.125, -0.5, 16)[:9] + [(1.0, -0.5)]), [[3.25, -0.25], [3.5, -0.25]])),
    "crown_r2": dict(name="House Trim Crown R2 6 in (floral)", use="crown", face=6.0, thick=1.25, blank="2x8", species="syp",
                     make="house_trim", spring=45.0, projection=4.25, drop=4.25, fixed_stock=46.0,
                     programs=r"River\Fusion 360 Post\Crown R2 6-up Panel (re-done 10-12 for the Do-It-All bed)",
                     note="6 crowns per panel, 46 in sections joined end to end with 1/4 dowels (Crown R2 Dowel Joint)"),
    "chair_classic": dict(name="Cozy Chair Rail 2-1/2", use="chair_rail", face=2.5, thick=0.75, blank="1x4", species="poplar",
                          make="cnc_moulding",
                          profile=_join(_seg(0.0, 0.5, _s(-0.3125, 0.0, 8)), [[0.75, 0.0]], _seg(0.75, 1.75, _s(0.0, -0.1875, 8)[:5]
                                        + [(s, -0.1875 + 0.1875 * (s - 0.5) * 2) for s in (0.75, 1.0)]),
                                        [[2.0, 0.0]], _seg(2.0, 2.5, _s(0.0, -0.3125, 8)))),
    "chair_r1": dict(name="House Trim Chair Rail R1 3-1/8 (floral)", use="chair_rail", face=3.125, thick=1.0, blank="5/4x4", species="syp",
                     make="house_trim", fixed_stock=46.0, programs=r"River\Chair Rail R1", note="9 per panel, 46 in sections"),
    "frame_stick": dict(name="Cozy Wall Frame Stick 1-1/4", use="frame", face=1.25, thick=0.5, blank="1x6", species="poplar",
                        make="cnc_moulding", per_blank=4,
                        profile=_join(_seg(0.0, 0.5, _s(-0.1875, 0.0, 8)), [[1.0, 0.0]], _round_edge(1.0, 1.25, 0.125))),
    "rosette_bullseye": dict(name="Bullseye Rosette 3-3/4", use="rosette", face=3.75, thick=1.0, blank="5/4x4", species="poplar",
                             make="cnc_rosette", rings=[[0.0, -0.25], [0.25, -0.0625], [0.5, -0.25], [0.75, -0.1], [1.0, -0.3],
                                                         [1.25, -0.125], [1.45, -0.3125]]),
    "plinth_block": dict(name="Plinth Block 3-3/4 x 7", use="plinth", face=3.75, thick=1.0, height=7.0, blank="5/4x4", species="poplar",
                         make="stock", note="square stock 1 in thick, top edge eased by hand"),
    "stool_flat": dict(name="Window Stool 1 in", use="stool", face=5.5, thick=1.0, blank="5/4x6", species="poplar", make="stock",
                       note="nose rounded on the router table; horns notched to the wall"),
    "apron_flat": dict(name="Window Apron (casing stock)", use="apron", face=3.25, thick=0.75, blank="1x4", species="poplar",
                       make="cnc_moulding", same_as="casing"),
}

PRICES = {"pine": 3.25, "poplar": 4.25, "syp": 2.75, "red_oak": 6.50, "white_oak": 8.50, "maple": 7.50, "cherry": 9.00, "walnut": 12.00}
NOMINAL = {"1x4": (1.0, 4.0), "1x6": (1.0, 6.0), "1x8": (1.0, 8.0), "5/4x4": (1.25, 4.0), "5/4x6": (1.25, 6.0), "2x8": (2.0, 8.0),
           "2x6": (2.0, 6.0)}
USES = ("base", "casing", "crown", "chair_rail", "frame", "rosette", "plinth", "stool", "apron")


def library():
    """profiles + prices (+ Joe's file). -> dict(profiles, prices, prices_confirmed)"""
    prof = {k: dict(v, id=k) for k, v in DEFAULT.items()}
    prices, confirmed = dict(PRICES), False
    if os.path.isfile(LIB_FILE):
        try:
            with open(LIB_FILE, encoding="utf-8") as f:
                j = json.load(f)
            for k, v in (j.get("profiles") or {}).items():
                prof[k] = dict(prof.get(k, {}), **v, id=k)
            prices.update(j.get("prices_per_bf") or {})
            confirmed = bool(j.get("prices_confirmed"))
        except (OSError, ValueError):
            pass
    return dict(profiles=prof, prices=prices, prices_confirmed=confirmed)


def with_wood(lib, wood):
    """every profile in one wood (Joe's pick for the job; '' = each profile's own). Woods = the engine's materials (pine, syp, poplar,
    red_oak, white_oak, walnut, maple, cherry - the shop's species list)"""
    if not wood or str(wood).strip().lower() in ("auto", "default"):
        return lib
    import copy
    from ..libs.shop import SHOPDATA
    with open(os.path.join(SHOPDATA, "materials.json"), encoding="utf-8") as f:
        woods = list(json.load(f)["materials"])
    w = str(wood).strip().lower().replace(" ", "_")
    if w not in woods:
        raise ValueError(f"wood {wood!r}: one of {', '.join(woods)}")
    out = copy.deepcopy(lib)
    for p in out["profiles"].values():
        p["species"] = w
    return out


def find(lib, key, use=None):
    """a profile by id or by (part of) its name; None / '' / 'none' / 'off' = not wanted"""
    if key in (None, "", "none", "off", False):
        return None
    P = lib["profiles"]
    if key in P:
        p = P[key]
    else:
        m = [p for p in P.values() if str(key).lower() in p["name"].lower()]
        if not m:
            raise ValueError(f"no moulding {key!r} in the library: " + ", ".join(f"{k} ({v['name']})" for k, v in P.items()
                                                                                 if use is None or v["use"] == use))
        p = m[0]
    if use and p["use"] != use and not (use == "apron" and p["use"] == "casing"):
        raise ValueError(f"{p['name']} is a {p['use']} moulding, not {use}")
    return p


def choices(lib, use):
    return [k for k, v in lib["profiles"].items() if v["use"] == use]


def board_feet(p, length_in):
    t, w = NOMINAL.get(p.get("blank"), (max(1.0, p["thick"]), math.ceil(p["face"] + 0.5)))
    per = max(1, int(p.get("per_blank", 1)))
    return t * w * length_in / 144.0 / per


def padded(p, pad=None):
    """the profile as the moulding op wants it: air on both sides of the board (the ball reaches past each edge), board edge at u = pad"""
    r = 0.125 if pad is None else pad
    pad = r + 0.0625
    pr = p["profile"]
    W = pr[-1][0]
    left, right = pr[0][1], pr[-1][1]
    out = [[0.0, left], [pad - 0.001, left]] + [[round(u + pad, 4), h] for u, h in pr] + [[round(W + 2 * pad, 4), right]]
    return out, pad
