"""The Do-It-All bed as nesting sees it - every number from the machine profile (shopdata/machines), so one fix there fixes nesting:
  * the 47.5 x 47.5 cutting area, G54 X0 Y0 = the front-left FENCE corner;
  * fence keep-out: parts stay 2 in off the front and left fences (fixtures.do_it_all_bed.nesting.fence_keepout_in);
  * the 4 in dog grid (X x0 + 4i, Y y0 + 4j, 20 mm holes): a hole is a keep-out (1 in) for every CUT - a dog may be standing in it -
    unless it is the stop; a part may sit over a hole, its cut path may not cross one;
  * VacuDogs sit in dog holes: their seal (2.5 in square - an assumption until Joe measures it) is a keep-out lane for every cut;
  * the 4 flush mag locks: a cut through a part over one would cut its steel face - keep-outs for every cut.
The grid is the bed AS BUILT (explicit column / row lists: the leaf skips a column at the hinge bevel); VacuDog holes may still be pending."""
from ..libs.shop import Shop

VACUDOG_SEAL_IN = 2.5        # NOT measured yet (vacuum-holddown memory: "seal's outside size still not confirmed")


def profile():
    m = Shop().machine()
    b = m["fixtures"]["do_it_all_bed"]
    return m, b


def describe(holddown="vacudogs"):
    m, b = profile()
    g = b["dog_grid"]
    n = b.get("nesting", {})
    fence = float(n.get("fence_keepout_in", 2.0))
    area = b["area"]
    cols, rows = grid_lines(g)
    dogs = [(x, y) for x in cols for y in rows if x < area[0] and y < area[1]]
    v = b.get("vacudogs", {})
    vac = [(x, y) for x in v.get("x", []) for y in v.get("y", [])] if holddown == "vacudogs" else []
    mags = [tuple(r) for r in b.get("mag_locks", {}).get("pockets", [])]
    return dict(area=area, fence_keepout_in=fence, usable=[fence, fence, area[0], area[1]], dog_holes=dogs,
                dog_keepout_dia_in=float(n.get("dog_keepout_dia_in", 1.0)), dog_grid=g, vacudogs=vac, vacudog_seal_in=VACUDOG_SEAL_IN,
                mag_pockets=mags, holddown=holddown, note=g.get("note", ""),
                assumptions=[f"VacuDog seal {VACUDOG_SEAL_IN} in square (not measured yet)",
                             "dog grid = the bed as built (machine profile)"]
                + (["VacuDog holes not cut yet - no VacuDogs to hold with (Joe is picking the spots)"] if holddown == "vacudogs" and v.get("pending") else [])
                + (["mag-lock pockets at their planned size until Joe measures the body"] if mags else []))


def grid_lines(g):
    """the dog columns + rows: explicit lists (as built) or x0 / y0 + pitch"""
    cols = [float(x) for x in g["cols"]] if g.get("cols") else [round(g["x0"] + g["pitch"] * i, 4) for i in range(g["nx"])]
    rows = [float(y) for y in g["rows"]] if g.get("rows") else [round(g["y0"] + g["pitch"] * j, 4) for j in range(g["ny"])]
    return cols, rows
