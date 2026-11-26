"""PLANS -> TRIM commands (Joe 10-20: "if we are going to do trim for a contractor and he sends the plans we need to read them and build
the trim for that room or building"). The work lives in cozy/plans/; plans are read INTO the BIM workspace's building documents.

  plans_to_trim   (shop)  a plan file (vector PDF, DXF, DWG, IFC, a scan) or a BIM building -> rooms read, trim taken off per room,
                          cut list on the stock lengths, MANUFACTURE moulding jobs (generated + published to a TEST folder in the
                          background), the quote and the installer sheet (the window's COZY > HOUSE > Plans to Trim dialog)
  plans_read      (shop)  only read a plan into a building document + the "what the reader found" picture
  plans_library   (read)  the moulding library (profiles, what makes each, prices per board foot)

Revit (.rvt) is Autodesk's closed format: ask the contractor for IFC or a PDF of the plan. Nothing here reaches the Masso or the
REMOVABLE_USB_DRIVE; programs are "MM-DD-YYYY what it is.nc"."""
import os

from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("House", None)


def _attach(fn, kind=None):
    if kind:
        fn.cozy_kind = kind
        COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _flag(v, default=True):
    if v is None or v == "":
        return default
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1", "on")
    return bool(v)


def plans_to_trim(self, plan=None, name=None, page=1, scale=None, rooms=None, fixes=None, wood=None, base=None, casing=None, casing_style=None,
                  window_style=None, crown=None, chair_rail=None, chair_height=None, frames=None, stock=None, allowance=None, reveal=None,
                  cnc=True, generate=True, publish_dir=None, out_dir=None, date=None):
    """a contractor's plan -> the trim for every room (or the rooms named): base (coped inside, mitred outside, scarfed long runs,
    stopped at casings), door / window casing (mitred, butt head or plinth + rosette; stool + apron or picture frame), crown, chair rail,
    wall frames; the cut list on the stock lengths (8 / 10 / 12 / 16 ft); MANUFACTURE moulding programs to a TEST folder; the quote;
    the installer sheet. plan = PDF / DXF / DWG / IFC / PNG / JPG (blank = trim the BIM building `name`); fixes = Joe's quick edits, one
    per line (rename R2 Kitchen, D3 width 36, skip R4, scale 1/4 ...); wood = one species for every moulding (blank = each profile's
    own: poplar paint grade, SYP for the House Trim crown)"""
    from .plans import pipeline as P
    if plan:
        plan = str(plan).strip().strip('"')
        if not os.path.isabs(plan):
            raise ValueError("plan: the whole path of the plan file (C:\\...\\plan.pdf)")
    page = int(page or 1)
    return P.plans_to_trim(self, plan=plan or None, name=(name or None), page=page, scale=scale or None, rooms=rooms or None,
                           fixes=fixes or None, cnc=_flag(cnc), generate=_flag(generate), publish_dir=publish_dir or None,
                           out_dir=out_dir or None, date=date or None, wood=wood, base=base, casing=casing, casing_style=casing_style,
                           window_style=window_style, crown=crown, chair_rail=chair_rail, chair_height=chair_height, frames=frames,
                           stock_ft=stock, allowance=allowance, reveal=reveal)


_attach(plans_to_trim, "shop")


def plans_read(self, plan, name=None, page=1, scale=None, fixes=None, replace=True):
    """read a plan into a BIM building document (rooms, walls, doors, windows, cased openings) + the picture of what was found"""
    from .plans import bim_link as BL, fixes as FX, installer as I, pipeline as P
    b, info, sheet, rplan = P.read_plan(str(plan).strip().strip('"'), name, int(page or 1), scale or None, fixes)
    nm = b["name"]
    if self.store.exists(nm):
        old = self.store.recipe(nm)
        if old.get("kind") != "bim" or not old.get("plan") or not _flag(replace):
            raise ValueError(f"{nm!r} already exists - give the plan a building name of its own")
    applied = FX.apply(b, fixes) if fixes else []
    self.store.save_recipe(nm, b)
    from .plans import model as PM
    pb = BL.as_plan(b)
    lv = PM.merged(pb)
    out = self.store.p(nm, "trim")
    pic = I.plan_read_picture(os.path.join(out, f"{nm} Plan Read.png"), nm, rplan["levels"][0] if rplan else
                              max(PM.all_levels(pb), key=lambda x: len(x["rooms"])), sheet,
                              rplan.get("map") if rplan else None, P._report_lines(info, lv))
    return dict(doc=nm, building=nm, lines=P._report_lines(info, lv), picture=pic["png"], fixes=[dict(line=a, result=r) for a, r in applied],
                rooms=[dict(id=r["id"], name=r["name"], area_sqft=r["area_sqft"]) for r in lv["rooms"]],
                openings=[dict(id=o["id"], kind=o["kind"], wall=o["wall"], width=o["width"]) for o in lv["openings"]])


_attach(plans_read, "shop")


@read
def plans_library(self):
    """the moulding library for house trim: every profile (what it is for, size, blank, species, how the shop makes it) + prices / bd ft"""
    from .plans import profiles as PF
    lib = PF.library()
    return dict(profiles={k: {f: v.get(f) for f in ("name", "use", "face", "thick", "blank", "species", "make", "note", "programs")}
                          for k, v in lib["profiles"].items()}, prices_per_bf=lib["prices"], prices_confirmed=lib["prices_confirmed"],
                file=PF.LIB_FILE)


_attach(plans_library)
