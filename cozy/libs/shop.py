"""Machine, tool, feeds, material and post libraries (plan 3e). Plain JSON files in the shop-data folder, shared by every machine.

TOOLS:  imported from CNC Tool Catalog R2. Tool NUMBERS are owned by the library: the shop's packet numbers T1-T10 are fixed, every other
        CNC bit gets the next free number once and keeps it on every re-import - numbers never collide and never move.
FEEDS:  per tool x material x operation. Joe's hand edits (source "joe") always win: seeding the shop defaults or assigning a tool to an
        operation NEVER changes a feed that exists."""
import contextlib
import functools
import json
import os

from .. import safefile as SF  # T3d: the one safe save for every shared file
from . import tool_import

HERE = os.path.dirname(os.path.abspath(__file__))
SHOPDATA = os.environ.get("COZY_SHOPDATA", os.path.join(os.path.dirname(os.path.dirname(HERE)), "shopdata"))
CATALOG = r"/path/to/shop-drive\1 Joes Folder\Masso\Fusion 360 Masso Files\Shop References\CNC Tool Catalog\Tool Inventory R2.csv"

# The shop's own packet numbers + the geometry and rpm proven on the dresser / crown / bed jobs (ncgen.TOOLS, relief_nc, CozyCheck).
SHOP_TOOLS = {
    1: dict(shop_id="SHOP-010", label="SpeTool W02012 SPXL", desc="1/2 compression, 3 in flute", dia_in=0.5, flute_in=3.0, rpm=15000, shape="flat", load_limit=0.12, peck_max=0.30),
    2: dict(shop_id="SHOP-026", label="EANOSIC E218", desc="1/4 upcut, 1 in flute", dia_in=0.25, flute_in=1.0, rpm=18000, shape="flat", load_limit=0.0625, peck_max=0.25),
    3: dict(shop_id="SHOP-144", label="EANOSIC E251", desc="1/4 upcut, 2 in cut", dia_in=0.25, flute_in=2.0, rpm=18000, shape="flat", load_limit=0.0625, peck_max=0.125),
    4: dict(shop_id="SHOP-005", label="SpeTool W04006", desc="1/8 downcut, 1/2 in flute", dia_in=0.125, flute_in=0.5, rpm=18000, shape="flat"),
    5: dict(shop_id="SHOP-044", label="EANOSIC E104", desc="1/4 compression, 1 in flute", dia_in=0.25, flute_in=1.0, rpm=18000, shape="flat", load_limit=0.0625, peck_max=0.20),
    6: dict(shop_id="SHOP-127", label="Genmitsu 3.175 mm flat (40-pc set)", desc="1/8 flat, 1/8 shank, 17 mm flute", dia_in=0.125, flute_in=0.669, rpm=18000, shape="flat"),
    7: dict(shop_id="SHOP-027", label="EANOSIC E231", desc="1/4 ball nose, 1-1/8 flute", dia_in=0.25, flute_in=1.125, rpm=18000, shape="ball", load_limit=0.0625, peck_max=0.20),
    8: dict(shop_id="SHOP-016", label="SpeTool W01014", desc="tapered ball 1/8 tip (R1/16), 3.58 deg, 1 in flute", dia_in=0.125, flute_in=1.0, rpm=18000,
            shape="tapered_ball", taper_deg=3.58, load_limit=0.02, peck_max=0.15),
    9: dict(shop_id="SHOP-014", label="SpeTool W01015", desc="tapered ball 1/16 tip (R1/32), 5.38 deg, 1 in flute", dia_in=0.0625, flute_in=1.0, rpm=18000,
            shape="tapered_ball", taper_deg=5.38, load_limit=0.012, peck_max=0.10),
    10: dict(shop_id="SHOP-051", label="Amana 45804", desc="1/2 x 14 deg dovetail - MATCHFIT", dia_in=0.5, flute_in=0.5, rpm=16000, shape="dovetail", load_limit=0.1),
}

# Joe's feeds as run on the dresser (10-17), the bed channels (10-14) and the crown (10-11): (feed ipm, plunge ipm, depth per pass, stepover)
SHOP_FEEDS = {
    (1, "pine", "relief_rough"): (300, 40, 0.125, 0.35), (2, "pine", "relief_rough"): (250, 30, 0.125, 0.17),
    (7, "pine", "relief_finish"): (300, 40, None, 0.05), (8, "pine", "relief_detail"): (250, 25, None, 0.025),
    (9, "pine", "relief_fine_detail"): (150, 15, None, 0.015), (5, "pine", "cutout"): (100, 20, 0.17, None),
    (1, "pine", "pocket"): (100, 15, 0.125, None), (2, "pine", "pocket"): (100, 15, 0.125, None),      # Joe 10-14: channels 1/8 per pass ~100 IPM
    (2, "pine", "mortise"): (55, 12, 0.125, None),   # Joe's October R13 door programs (VRT/PTR1I): mortise channel cut F55, plunge F12
    (3, "pine", "pocket"): (100, 15, 0.125, None),   # T3 SHOP-144: same gentle 1/4 pocket as T2. No proven row for a ~2.2 in stickout.
    (1, "pine", "profile"): (90, 20, 0.17, None), (1, "pine", "tenon"): (70, 15, 0.25, None),
    (1, "pine", "tenon_finish"): (60, 15, 0.25, None),
}


# T3c 11-18-2026: every save of the shop's files is safe against a second writer. T3d: the helpers are the one safe save every shared
# file uses (cozy/safefile.py); these keep the shop's words and its waits (SAVE_WAIT_S / LOCK_STALE_S, read at each call).
SAVE_WAIT_S = 10.0          # how long a save or a read waits for another program to let go of a shop file
LOCK_STALE_S = 60.0         # a lock older than this was left by a writer that died: it is taken over
WHO = "the shop's file"
ShopFileBusy = SF.FileBusy


def _retry(path, what, fn):
    return SF.retry(path, what, fn, SAVE_WAIT_S, WHO)


@contextlib.contextmanager
def _held(path):
    """the file for this writer alone while it reads, changes and writes it (the thread's own hold; a dead writer's lock taken over)"""
    with SF.held(path, SAVE_WAIT_S, LOCK_STALE_S, WHO):
        yield


def _holds(attr):
    """a Shop writer's read - change - write of the file self.<attr> holds that file for this writer alone"""
    def deco(fn):
        @functools.wraps(fn)
        def run(self, *a, **k):
            with _held(getattr(self, attr)):
                return fn(self, *a, **k)
        return run
    return deco


def _read_bytes(path):
    return SF.read_bytes(path, SAVE_WAIT_S, WHO)


def _load(path, default):
    raw = _read_bytes(path)
    return default if raw is None else json.loads(raw.decode("utf-8"))


def _save(path, data):
    SF.save_json(path, data, SAVE_WAIT_S, WHO)


CAM_DEFAULTS = {"cut_out_tabs_leave_wood"}        # T3b: the names cam_defaults.json may hold (a yes / no setting each)

GRIP = 0.75   # the least of a shank the collet must hold (in; cozy/vector/rotary3d.GRIP) - the T45/W44 rule


def _shank_cap(t):
    """W44: no length on a tool record may exceed the bit's own body less the collet grip, or the shank
    enters the cut (the same rule cozy.vector.bits.bit keeps since T45). Only a record that states its
    overall length can be capped."""
    oal = t.get("oal_in")
    if oal is None:
        return
    cap = float(oal) - GRIP
    for k in ("flute_in", "reach"):
        v = t.get(k)
        if v is not None and float(v) > cap + 1e-9:
            raise ValueError(
                f"T{t.get('number')}: its record gives a {float(v):g} in {k} but the bit is only "
                f"{float(oal):g} in overall - the shank would be in the cut (leave 3/4 in for the collet)")


def _maker_import(tool):
    """a tool record written by import_pasted_tools (a starter pack or pasted rows), not by the catalog"""
    src = str(tool.get("source") or "")
    return src.startswith("pack:") or src == "pasted-import"


def _bundled_catalog():
    """Load clean catalog rows from the repo's bundled shopdata/tools.json when the external Google Drive CSV
    is absent, stripping assigned numbers and hand overrides so import_tools() exercises the full catalog pipeline."""
    bundled = os.path.join(SHOPDATA, "tools.json")
    if not os.path.exists(bundled):
        return None
    d = _load(bundled, None) or {}
    rows = []
    for t in d.get("tools") or []:
        if _maker_import(t):
            continue
        row = {k: v for k, v in t.items() if k not in ("number", "joe", "catalog")}
        if isinstance(t.get("catalog"), dict):
            row.update(t["catalog"])
        rows.append(row)
    return rows or None


class Shop:
    def __init__(self, root=SHOPDATA):
        self.root = root
        self.tools_path = os.path.join(root, "tools.json")
        self.feeds_path = os.path.join(root, "feeds.json")

    # ---------------------------------------------------------------- the shop's CAM defaults (T3 11-17-2026, T3b: strict both ways)
    def cam_defaults_path(self):
        return os.path.join(self.root, "cam_defaults.json")

    def cam_defaults(self):
        """every CAM default Joe set, from cam_defaults.json - read strictly (T3b): a missing file is nothing set; a file that is
        not one {...} of settings, or holds a name this engine does not know, is refused in words that name the file"""
        p = self.cam_defaults_path()
        raw = _read_bytes(p)                                    # (T3c: waited for while another engine replaces it)
        if raw is None:
            return {}
        fix = f"write {{\"cut_out_tabs_leave_wood\": true}} (or false) in it, or delete the file - no file means nothing set, which is off"
        if raw.startswith(b"\xef\xbb\xbf"):
            raise ValueError(f"the shop's CAM defaults file {p} starts with a byte-order mark (it was saved as 'UTF-8 with BOM'): "
                             "save it again as plain UTF-8")
        if not raw.strip():
            raise ValueError(f"the shop's CAM defaults file {p} is empty: {fix}")
        try:
            d = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError(f"the shop's CAM defaults file {p} cannot be read (it is not written as JSON settings): {fix}") from None
        if not isinstance(d, dict):
            raise ValueError(f"the shop's CAM defaults file {p} must hold one {{...}} of settings, not {json.dumps(d)[:40]}: {fix}")
        unknown = sorted(k for k in d if k not in CAM_DEFAULTS)
        if unknown:
            raise ValueError(f"the shop's CAM defaults file {p} names a setting this engine does not know: "
                             f"{', '.join(repr(k) for k in unknown)} (it knows {', '.join(sorted(CAM_DEFAULTS))}) - check the spelling; "
                             "a misspelled setting would quietly be off")
        return d

    def cam_default(self, name):
        """a CAM default Joe set for the shop (cam_defaults.json beside the tool library), or None when nothing is set. Known:
        cut_out_tabs_leave_wood - the cut-outs the body route and the Drawer Bins add-in write get tab_width_is_wood ON (their tab
        width is the wood left, whatever bit they chose). Off unless it is set: nothing set writes every program as before."""
        if name not in CAM_DEFAULTS:
            raise ValueError(f"{name!r} is not a CAM default (known: {', '.join(sorted(CAM_DEFAULTS))})")
        return self.cam_defaults().get(name)

    def set_cam_default(self, name, value):
        """Joe's CAM default for the shop, checked as strictly as it is read (T3b): a known name only; a yes / no setting is stored as
        true or false (the text "false" is stored as false), and a value it does not know is refused with nothing written. None
        takes it away (back to nothing set)."""
        if name not in CAM_DEFAULTS:
            raise ValueError(f"{name!r} is not a CAM default (known: {', '.join(sorted(CAM_DEFAULTS))}) - nothing written")
        if not (value is None or (isinstance(value, str) and not value.strip())):
            from ..vector.workspace import _switch
            value = _switch(value, name)                        # (refused before the file is held)
        with _held(self.cam_defaults_path()):                   # T3c: read - change - write for this writer alone
            d = self.cam_defaults()                             # (a broken file is refused here too: it is never written over)
            if value is None or isinstance(value, str):
                d.pop(name, None)
            else:
                d[name] = value
            _save(self.cam_defaults_path(), d)
        return d

    # ---------------------------------------------------------------- machines / materials
    def machine(self, mid="onefinity_elite_foreman_masso_g3"):
        return _load(os.path.join(self.root, "machines", mid + ".json"), None)

    def machines(self):
        d = os.path.join(self.root, "machines")
        return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json"))

    def materials(self):
        return _load(os.path.join(self.root, "materials.json"), {})["materials"]

    def material(self, name):
        return self.materials()[name]

    # ---------------------------------------------------------------- tools
    @_holds("tools_path")                                   # T3c: read - change - write for this writer alone
    def import_tools(self, csv_path=CATALOG):
        """(Re)import the catalog. Existing numbers are kept; shop numbers are fixed; new CNC bits get the next free number.
        Falls back to the repo's bundled shopdata/tools.json snapshot when the default external Drive CSV is not present."""
        old = _load(self.tools_path, {"tools": []})
        by_id = {t["shop_id"]: t for t in old["tools"]}
        src_label = csv_path
        try:
            cat = tool_import.import_catalog(csv_path)
        except FileNotFoundError:
            if csv_path != CATALOG:
                raise
            cat = _bundled_catalog()
            if cat is None:
                raise
            src_label = "bundled shopdata/tools.json"
        num = {t["shop_id"]: t["number"] for t in old["tools"] if t.get("number")}
        for n, s in SHOP_TOOLS.items():
            for sid, k in list(num.items()):
                if k == n and sid != s["shop_id"]:
                    raise RuntimeError(f"T{n} is {sid} in the library but the shop packet says {s['shop_id']}")
            num[s["shop_id"]] = n
        used = set(num.values())
        nxt = 11
        out = []
        for row in cat:
            t = dict(row)
            t["number"] = num.get(t["shop_id"])
            if t["number"] is None and t["cnc_ok"]:
                while nxt in used:
                    nxt += 1
                t["number"] = nxt
                used.add(nxt)
            shop = next((dict(v, number=k) for k, v in SHOP_TOOLS.items() if v["shop_id"] == t["shop_id"]), None)
            if shop:   # the shop's proven numbers override the catalog's (and fill its blanks)
                t["catalog"] = {k: row.get(k) for k in ("dia_in", "flute_in")}
                t.update({k: v for k, v in shop.items() if k != "shop_id"})
                t["source"] = "shop packet (proven on the dresser / crown jobs) + catalog R2"
            prev = by_id.get(t["shop_id"], {})
            if prev.get("joe"):           # Joe's own edits on a tool are kept on re-import
                t.update(prev["joe"])
                t["joe"] = prev["joe"]
            out.append(t)
        have = {t["shop_id"] for t in out}                   # 11-25: the bits a maker pasted in or loaded from a pack (import_pasted_tools)
        out += [t for t in old["tools"]                      # are not in the catalog - kept as they are, under their own numbers (already
                if t["shop_id"] not in have and _maker_import(t)]    # in `used`, so no new catalog bit was given one of them)
        missing = [s["shop_id"] for s in SHOP_TOOLS.values() if s["shop_id"] not in {t["shop_id"] for t in out}]
        if missing:
            raise RuntimeError(f"shop tools missing from the catalog: {missing}")
        nums = [t["number"] for t in out if t.get("number")]
        if len(nums) != len(set(nums)):
            raise RuntimeError("tool numbers collide")
        _save(self.tools_path, {"version": 1, "source": src_label, "tools": out})
        return out

    def tools(self):
        d = _load(self.tools_path, None)
        return (d or {"tools": self.import_tools()})["tools"]

    def tool(self, number):
        t = next((t for t in self.tools() if t.get("number") == number), None)
        if t is None:
            raise KeyError(f"no tool T{number} in the library")
        return t

    def ncgen_tools(self):
        """{T#: (shop id, label, description, dia, flute, rpm)} for the program writer - the shop tools only (they have rpm + flute)."""
        out = {}
        for t in self.tools():
            if t.get("number") and t.get("rpm") and t.get("flute_in"):
                out[t["number"]] = (t["shop_id"], t["label"], t["desc"], t["dia_in"], t["flute_in"], t["rpm"])
        return out

    @_holds("tools_path")                                   # T3c: read - change - write for this writer alone
    def set_tool(self, number, **joe):
        """Joe's hand edit of a tool (e.g. measured flute length): kept across re-imports."""
        d = _load(self.tools_path, None) or {"tools": self.import_tools()}
        t = next((t for t in d["tools"] if t.get("number") == number), None)
        if t is None:
            raise KeyError(f"no tool T{number} in the tool library (the tools command lists them)")
        t.setdefault("joe", {}).update(joe)
        t.update(joe)
        _shank_cap(t)                                    # W44: a record longer than the bit is refused by name
        _save(self.tools_path, d)

    # ---------------------------------------------------------------- feeds
    def _feeds(self):
        return _load(self.feeds_path, {"version": 1, "feeds": {}})

    @staticmethod
    def _key(tool, material, op):
        return f"T{tool}|{material}|{op}"

    @_holds("feeds_path")                                   # T3c: read - change - write for this writer alone
    def seed_feeds(self):
        """Write the shop defaults where NO entry exists yet. Never touches an existing entry (Joe's edits win)."""
        d = self._feeds()
        added = 0
        for (t, m, op), (f, p, doc, so) in SHOP_FEEDS.items():
            k = self._key(t, m, op)
            if k not in d["feeds"]:
                d["feeds"][k] = dict(feed=f, plunge=p, depth_per_pass=doc, stepover=so, rpm=SHOP_TOOLS[t]["rpm"], source="shop-default")
                added += 1
        _save(self.feeds_path, d)
        return added

    def feed(self, tool, material, op):
        d = self._feeds()["feeds"]
        k = self._key(tool, material, op)
        if k not in d:
            raise KeyError(f"no feed for {k} - add it (set_feed) before CAM uses this tool")
        return dict(d[k], key=k)

    @_holds("feeds_path")                                   # T3c: read - change - write for this writer alone
    def set_feed(self, tool, material, op, source="joe", **vals):
        d = self._feeds()
        k = self._key(tool, material, op)
        cur = d["feeds"].get(k, {})
        if cur.get("source") == "joe" and source != "joe":
            raise PermissionError(f"{k} is Joe's own feed - only Joe changes it")
        cur.update(vals)
        cur["source"] = source
        d["feeds"][k] = cur
        _save(self.feeds_path, d)
        return cur

    def assign(self, op, tool, material="pine"):
        """Assign a tool to an operation: returns the feeds the op will use. NEVER writes or resets a feed."""
        return dict(op=op, tool=tool, material=material, feeds=self.feed(tool, material, op))

    # ---------------------------------------------------------------- posts
    def post(self, pid="masso_g3_ocs"):
        from ..post import masso
        if pid != "masso_g3_ocs":
            raise KeyError(f"no post {pid}")
        return masso.MassoPost(self.machine())
