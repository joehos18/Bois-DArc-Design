"""Hobby & Maker CNC Machine Presets, Starter Bit Libraries, Copy-Paste Tool Importer, and Clean Public Export Gate.

Covers out-of-the-box setup for first-time makers alongside Our Cozy Shop's Cash (Masso G3) and Tango (Redline RTS-2):
  1. Hobby CNC Machine Presets:
       - Cash: Onefinity Elite Foreman Gen 1 + Masso G3 (.nc)
       - Tango: Onefinity Elite Foreman Gen 2 + Redline RTS-2 (.ngc)
       - Onefinity Woodworker (32-1/4 x 32-1/4) & Journeyman (48 x 32-1/4) Buildbotics (.ngc)
       - Avid CNC PRO4848 / PRO4896 EX / Mach4 (48 x 96) (.tap)
       - Carbide 3D Shapeoko 5 Pro 4x4 / 4x2 (GRBL, .nc)
       - Sienci Labs AltMill MK2 48x48 (SLB / grblHAL, .nc)
       - Sienci Labs LongMill MK2 30x30 (GRBL, .nc)
       - Inventables X-Carve Pro 4x4 (GRBL, .nc)
  2. Copy-Paste & Starter Maker Bit Libraries (IDC Woodcraft Starter, Cutting It Close Basic <= 1-1/2 in,
     SpeTool 3D Relief Pack, Amana Furniture & Joinery Pack) + CSV / JSON / plain-text table parser.
  3. Clean Public Export Gate (`audit_public_export`): scans files/repos before public release to block
     personal paths (`C:\\Users\\jhos1`, `G:\\My Drive`, `josephs_list`), LAN/Tailscale IPs, emails,
     oversized blobs, and AGPL `fitz` leaks."""
import csv
import io
import json
import os
import re

from .masso import comment

HOBBY_MACHINES = {
    "onefinity_woodworker_bb": {
        "id": "onefinity_woodworker_bb",
        "short": "OF-Woodworker",
        "name": "Onefinity Woodworker X-35/PRO (32-1/4 x 32-1/4, Buildbotics)",
        "version": 1,
        "units": "in",
        "controller": "Buildbotics / Onefinity BB Controller (inch)",
        "post": "buildbotics_in",
        "extension": ".ngc",
        "cutting_area": {"x": 32.25, "y": 32.25, "z": 5.25, "note": "Onefinity Woodworker 32-1/4 x 32-1/4 in"},
        "spindle": {"kw": 1.5, "max_rpm": 24000, "program_dwell": "G4 P2.0 (seconds)"},
        "words": {
            "supported_g": ["G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G90", "G91", "G94"],
            "supported_m": ["M0", "M1", "M3", "M5", "M6", "M7", "M8", "M9", "M30"],
            "work_offsets": ["G54", "G55", "G56", "G57", "G58", "G59"],
        },
    },
    "onefinity_journeyman_bb": {
        "id": "onefinity_journeyman_bb",
        "short": "OF-Journeyman",
        "name": "Onefinity Journeyman PRO (48 x 32-1/4, Buildbotics)",
        "version": 1,
        "units": "in",
        "controller": "Buildbotics / Onefinity BB Controller (inch)",
        "post": "buildbotics_in",
        "extension": ".ngc",
        "cutting_area": {"x": 48.0, "y": 32.25, "z": 6.0, "note": "Onefinity Journeyman 48 x 32-1/4 in"},
        "spindle": {"kw": 2.2, "max_rpm": 24000, "program_dwell": "G4 P2.0 (seconds)"},
        "words": {
            "supported_g": ["G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G90", "G91", "G94"],
            "supported_m": ["M0", "M1", "M3", "M5", "M6", "M7", "M8", "M9", "M30"],
            "work_offsets": ["G54", "G55", "G56", "G57", "G58", "G59"],
        },
    },
    "avid_cnc_pro4896_ex": {
        "id": "avid_cnc_pro4896_ex",
        "short": "Avid",
        "name": "Avid CNC PRO4896 / PRO4848 (EX Centroid / Mach4)",
        "version": 1,
        "units": "in",
        "controller": "Avid CNC EX (Centroid Acorn) / Mach4, inch",
        "post": "avid_ex_in",
        "extension": ".nc",
        "cutting_area": {"x": 48.5, "y": 96.5, "z": 8.0, "note": "Avid PRO4896 full 4 x 8 ft sheet envelope"},
        "spindle": {"kw": 3.0, "max_rpm": 24000, "program_dwell": "G4 P2.0 (seconds)"},
        "words": {
            "supported_g": ["G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G28", "G40", "G43", "G49", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G80", "G90", "G91", "G93", "G94"],
            "supported_m": ["M0", "M1", "M3", "M5", "M6", "M7", "M8", "M9", "M30"],
            "work_offsets": ["G54", "G55", "G56", "G57", "G58", "G59"],
        },
    },
    "carbide3d_shapeoko_5_pro": {
        "id": "carbide3d_shapeoko_5_pro",
        "short": "Shapeoko",
        "name": "Carbide 3D Shapeoko 5 Pro 4x4 (Carbide Motion / GRBL)",
        "version": 1,
        "units": "in",
        "controller": "Carbide Motion GRBL 1.1 (BitSetter M6 supported, inch)",
        "post": "grbl_inch",
        "extension": ".nc",
        "cutting_area": {"x": 48.0, "y": 48.0, "z": 6.0, "note": "Shapeoko 5 Pro 4x4 (also covers 4x2 48 x 24 in)"},
        "spindle": {"kw": 1.5, "max_rpm": 24000, "program_dwell": "G4 P2.0 (seconds)"},
        "words": {
            "supported_g": ["G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G28", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G90", "G91", "G94"],
            "supported_m": ["M0", "M3", "M5", "M6", "M8", "M9", "M30"],
            "work_offsets": ["G54", "G55", "G56", "G57", "G58", "G59"],
        },
    },
    "sienci_altmill_mk2_48x48": {
        "id": "sienci_altmill_mk2_48x48",
        "short": "AltMill",
        "name": "Sienci Labs AltMill MK2 48x48 (SuperLongBoard grblHAL)",
        "version": 1,
        "units": "in",
        "controller": "Sienci SuperLongBoard (grblHAL, closed-loop steppers, gSender, inch)",
        "post": "grblhal_inch",
        "extension": ".nc",
        "cutting_area": {"x": 49.2, "y": 49.0, "z": 6.7, "note": "Sienci AltMill MK2 48 x 48 in"},
        "spindle": {"kw": 1.5, "max_rpm": 24000, "program_dwell": "G4 P2.0 (seconds)"},
        "words": {
            "supported_g": ["G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G28", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G90", "G91", "G93", "G94"],
            "supported_m": ["M0", "M1", "M3", "M5", "M6", "M7", "M8", "M9", "M30"],
            "work_offsets": ["G54", "G55", "G56", "G57", "G58", "G59"],
        },
    },
    "sienci_longmill_mk2_30x30": {
        "id": "sienci_longmill_mk2_30x30",
        "short": "LongMill",
        "name": "Sienci Labs LongMill MK2 30x30 (GRBL / SLB)",
        "version": 1,
        "units": "in",
        "controller": "Sienci LongBoard / SLB GRBL 1.1 (gSender, inch)",
        "post": "grbl_inch",
        "extension": ".nc",
        "cutting_area": {"x": 31.25, "y": 33.25, "z": 4.5, "note": "Sienci LongMill MK2 30 x 30 in"},
        "spindle": {"kw": 0.9, "max_rpm": 24000, "program_dwell": "G4 P1.5 (seconds)"},
        "words": {
            "supported_g": ["G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G28", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G90", "G91", "G94"],
            "supported_m": ["M0", "M3", "M5", "M6", "M8", "M9", "M30"],
            "work_offsets": ["G54", "G55", "G56", "G57", "G58", "G59"],
        },
    },
    "inventables_xcarve_pro_4x4": {
        "id": "inventables_xcarve_pro_4x4",
        "short": "X-Carve",
        "name": "Inventables X-Carve Pro 4x4 (GRBL)",
        "version": 1,
        "units": "in",
        "controller": "Inventables X-Carve Pro GRBL 1.1 (inch)",
        "post": "grbl_inch",
        "extension": ".nc",
        "cutting_area": {"x": 48.0, "y": 48.0, "z": 4.0, "note": "Inventables X-Carve Pro 4 x 4 ft"},
        "spindle": {"kw": 1.5, "max_rpm": 24000, "program_dwell": "G4 P2.0 (seconds)"},
        "words": {
            "supported_g": ["G0", "G1", "G2", "G3", "G4", "G17", "G18", "G19", "G20", "G21", "G28", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G90", "G91", "G94"],
            "supported_m": ["M0", "M3", "M5", "M6", "M8", "M9", "M30"],
            "work_offsets": ["G54", "G55", "G56", "G57", "G58", "G59"],
        },
    },
}

# Starter bit packs makers can load in one click or copy-paste customize
MAKER_BIT_PACKS = {
    "idc_essential_starter": {
        "name": "IDC Woodcraft Essential Starter Pack (1/4 & 1/8 Shank)",
        "description": "Core flat, compression, V-bit, and ball nose bits for signs, boxes, and furniture.",
        "tools": [
            {"number": 101, "label": "IDC 1/4 Downcut (DC-25)", "desc": "1/4 downcut spiral, 1 in flute", "dia_in": 0.25, "flute_in": 1.0, "rpm": 18000, "shape": "flat"},
            {"number": 102, "label": "IDC 1/4 Upcut (UC-25)", "desc": "1/4 upcut spiral, 1 in flute", "dia_in": 0.25, "flute_in": 1.0, "rpm": 18000, "shape": "flat"},
            {"number": 103, "label": "IDC 1/4 Compression (CM-25)", "desc": "1/4 compression spiral, 1 in flute", "dia_in": 0.25, "flute_in": 1.0, "rpm": 18000, "shape": "flat"},
            {"number": 104, "label": "IDC 1/8 Downcut (DC-125)", "desc": "1/8 downcut spiral, 1/2 in flute", "dia_in": 0.125, "flute_in": 0.5, "rpm": 18000, "shape": "flat"},
            {"number": 105, "label": "IDC 60 deg V-Bit (VB-60)", "desc": "60 deg V-groove, 1/2 in dia", "dia_in": 0.5, "flute_in": 0.433, "angle": 60.0, "rpm": 16000, "shape": "v"},
            {"number": 106, "label": "IDC 90 deg V-Bit (VB-90)", "desc": "90 deg V-groove, 1/2 in dia", "dia_in": 0.5, "flute_in": 0.25, "angle": 90.0, "rpm": 16000, "shape": "v"},
            {"number": 107, "label": "IDC 1/4 Ball Nose (BN-25)", "desc": "1/4 ball nose, 1 in flute", "dia_in": 0.25, "flute_in": 1.0, "rpm": 18000, "shape": "ball"},
            {"number": 108, "label": "IDC 1 in Surfacing (SU-100)", "desc": "1 in spoilboard surfacing, 1/4 shank", "dia_in": 1.0, "flute_in": 0.25, "rpm": 14000, "shape": "flat"},
        ],
    },
    "cic_basic_shop_pack": {
        "name": "Cutting It Close Basic Maker Pack (<= 1-1/2 in Dia)",
        "description": "Standard router/spindle bits <= 1-1/2 in diameter for digital project plans.",
        "tools": [
            {"number": 111, "label": "1/4 Upcut End Mill", "desc": "1/4 flat upcut, 1 in flute", "dia_in": 0.25, "flute_in": 1.0, "rpm": 18000, "shape": "flat"},
            {"number": 112, "label": "1/4 Compression End Mill", "desc": "1/4 compression, 1 in flute", "dia_in": 0.25, "flute_in": 1.0, "rpm": 18000, "shape": "flat"},
            {"number": 113, "label": "1/8 Downcut End Mill", "desc": "1/8 flat downcut, 1/2 in flute", "dia_in": 0.125, "flute_in": 0.5, "rpm": 18000, "shape": "flat"},
            {"number": 114, "label": "90 deg V-Bit (1/2 in)", "desc": "90 deg V-carve bit", "dia_in": 0.5, "flute_in": 0.25, "angle": 90.0, "rpm": 16000, "shape": "v"},
            {"number": 115, "label": "1/4 Ball Nose", "desc": "1/4 3D carving ball nose, 1-1/8 in flute", "dia_in": 0.25, "flute_in": 1.125, "rpm": 18000, "shape": "ball"},
            {"number": 116, "label": "1/8 Tapered Ball Nose", "desc": "1/8 tip tapered ball, 1 in flute", "dia_in": 0.125, "flute_in": 1.0, "taper_deg": 3.58, "rpm": 18000, "shape": "tapered_ball"},
        ],
    },
    "spetool_3d_relief_pack": {
        "name": "SpeTool 3D Relief & 4-Turn Carving Pack",
        "description": "Roughing + tapered ball-nose cascade for deep 3D reliefs and 4-Sided Turn furniture parts.",
        "tools": [
            {"number": 121, "label": "SpeTool W02012 1/2 Compression", "desc": "1/2 compression, 3 in flute", "dia_in": 0.5, "flute_in": 3.0, "rpm": 15000, "shape": "flat"},
            {"number": 122, "label": "SpeTool 1/4 Upcut Long", "desc": "1/4 upcut, 2 in flute", "dia_in": 0.25, "flute_in": 2.0, "rpm": 18000, "shape": "flat"},
            {"number": 123, "label": "SpeTool W01014 Tapered Ball 1/8", "desc": "1/8 tip R1/16 tapered ball, 1-1/2 flute", "dia_in": 0.125, "flute_in": 1.5, "taper_deg": 3.58, "rpm": 18000, "shape": "tapered_ball"},
            {"number": 124, "label": "SpeTool W01015 Tapered Ball 1/16", "desc": "1/16 tip R1/32 tapered ball, 1-1/2 flute", "dia_in": 0.0625, "flute_in": 1.5, "taper_deg": 5.38, "rpm": 18000, "shape": "tapered_ball"},
        ],
    },
}


class HobbyPost:
    """Clean, controller-safe G-code post for GRBL / grblHAL / Buildbotics / Avid EX hobby CNC controllers.
    Always requires an explicit work offset (G54-G59; never silently omits G54), uses G4 P in seconds,
    expands drills to G0/G1 (no canned cycles), and parks Z at machine top (`G53 G0 Z0.`) at M30."""

    def __init__(self, machine):
        self.machine = dict(machine or {})
        self.short = self.machine.get("short") or "HobbyCNC"
        self.name = self.machine.get("name") or "Hobby CNC (Inch)"
        self.ext = self.machine.get("extension") or ".nc"
        self.MACHINE_LINE = f"MACHINE: {self.short} - {self.name} ({self.ext})"
        w = self.machine.get("words") or {}
        self.offsets = tuple(w.get("work_offsets") or ("G54", "G55", "G56", "G57", "G58", "G59"))
        self.g_ok = {round(float(g[1:]), 4) for g in (w.get("supported_g") or ())}
        self.m_ok = {round(float(m[1:]), 4) for m in (w.get("supported_m") or ())}

    def header(self, job, name, title, area, tool_no, tool, datum, setup, runs, safe=0.75, offset="G54"):
        if not offset or offset not in self.offsets:
            raise ValueError(f"work offset {offset!r} required: {self.short} supports {', '.join(self.offsets)}")
        sid, model, desc, dia, flute, rpm = tool
        C = comment
        return [
            C(f"{job} - {name}"),
            C(title),
            C(self.MACHINE_LINE),
            C(f"WORK AREA: {area}"),
            C(f"DATUM: {datum}"),
            C(f"SETUP: {setup}"),
            C(f"RUN: {runs}"),
            C(f"TOOL T{tool_no}: {model} {desc} - {sid}"),
            C(f"WORK OFFSET: {offset} - explicitly required before first move"),
            "G90 G94 G17",
            "G20",
            "G53 G0 Z0.",
            f"T{tool_no} M6",
            f"S{rpm} M3",
            "G4 P2.0",
            offset,
            f"G0 Z{safe:.4f}",
        ]

    def trailer(self, safe=0.75):
        return [f"G0 Z{safe:.4f}", "M5", "G53 G0 Z0.", "M30"]

    def check(self, lines):
        bad = []
        saw_offset = False
        for n, s in enumerate(lines, 1):
            if s.count("(") != s.count(")") or re.search(r"\([^)]*\(", s):
                bad.append(f"line {n}: nested / unbalanced comment")
                continue
            code = re.sub(r"\([^)]*\)", "", s).strip().upper()
            if not code:
                continue
            if any(off in code.split() for off in self.offsets):
                saw_offset = True
            if not saw_offset and any(ax in code for ax in ("X", "Y")) and "G53" not in code:
                bad.append(f"line {n}: XY move before explicit work offset (G54..G59)")
            if self.g_ok:
                for g in re.findall(r"G(\d+(?:\.\d+)?)", code):
                    if round(float(g), 4) not in self.g_ok:
                        bad.append(f"line {n}: G{g} not supported on {self.short}")
        return bad


def ensure_hobby_machines(shop_root):
    """Ensure all hobby CNC preset JSON files exist in `<shop_root>/machines/` without overwriting any user-edited file."""
    mdir = os.path.join(shop_root, "machines")
    os.makedirs(mdir, exist_ok=True)
    written = []
    for mid, data in HOBBY_MACHINES.items():
        path = os.path.join(mdir, f"{mid}.json")
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            written.append(mid)
    return written


def _given(*values):
    """the first value that was GIVEN (not None, not an empty cell) - a 0 that was typed is a given 0, not a blank"""
    for v in values:
        if v is not None and str(v).strip() != "":
            return v
    return None


def _sized(label, dia, flute):
    """11-25: a bit with no diameter or no flute is not a bit - refused by its name, never written into the tool library"""
    if not (dia > 0 and flute > 0):
        raise ValueError(f"{label}: a bit needs a diameter and a flute length over 0 (got {dia:g} x {flute:g} in)")


def parse_pasted_tools(text):
    """Parse copy-pasted maker bit tables (CSV, TSV, JSON array/Fusion .tools, or plain lines like
    `1/4 downcut, flute 1, 18000 rpm`) into validated Bois D'Arc Design tool records."""
    from ..units import parse as parse_in

    raw = (text or "").strip()
    if not raw:
        raise ValueError("paste one or more bit rows (JSON, CSV, TSV, or `label, dia, flute, shape, rpm`)")

    # 1. JSON array or Fusion 360 `.tools` `{data: [...]}` object
    if raw.startswith("{") or raw.startswith("["):
        obj = json.loads(raw)
        rows = obj.get("data") or obj.get("tools") if isinstance(obj, dict) else obj
        if not isinstance(rows, list):
            raise ValueError("JSON tool library must be a list or an object with `tools` / `data`")
        out = []
        for idx, r in enumerate(rows, 1):
            if "geometry" in r:  # Fusion 360 .tools schema
                g = r.get("geometry") or {}
                unit_mm = (r.get("unit") or "").lower().startswith("millim")
                k = 1.0 / 25.4 if unit_mm else 1.0
                dia = float(_given(g.get("DC"), 0.25)) * k
                flute = float(_given(g.get("LCF"), dia / k * 3.0)) * k
                _sized(r.get("description") or r.get("product-id") or f"Imported Bit {idx}", dia, flute)
                t_type = (r.get("type") or "flat end mill").lower()
                shape = "ball" if "ball" in t_type and "taper" not in t_type else ("tapered_ball" if "taper" in t_type else ("v" if "chamfer" in t_type or "engraving" in t_type else "flat"))
                rpm = int(((r.get("start-values") or {}).get("presets") or [{}])[0].get("n") or 18000)
                out.append({
                    "label": r.get("description") or r.get("product-id") or f"Imported Bit {idx}",
                    "desc": f"{t_type} ({dia:.4g} in dia, {flute:.4g} in flute)",
                    "dia_in": round(dia, 4),
                    "flute_in": round(flute, 4),
                    "rpm": rpm,
                    "shape": shape,
                    "cnc_ok": True,
                })
            else:
                dia = float(parse_in(_given(r.get("dia_in"), r.get("dia"), "1/4")))
                flute = float(parse_in(_given(r.get("flute_in"), r.get("flute"), "1")))
                _sized(str(r.get("label") or r.get("name") or f"Bit {idx}"), dia, flute)
                out.append({
                    "label": str(r.get("label") or r.get("name") or f"Bit {idx}"),
                    "desc": str(r.get("desc") or r.get("description") or f"{dia:g} in {r.get('shape', 'flat')}"),
                    "dia_in": round(dia, 4),
                    "flute_in": round(flute, 4),
                    "rpm": int(r.get("rpm") or 18000),
                    "shape": str(r.get("shape") or "flat").lower(),
                    "angle": float(r["angle"]) if r.get("angle") is not None else None,
                    "cnc_ok": True,
                })
        return out

    # 2. CSV / TSV / semicolon lines
    delim = "\t" if "\t" in raw.splitlines()[0] else (";" if ";" in raw.splitlines()[0] else ",")
    reader = list(csv.reader(io.StringIO(raw), delimiter=delim))
    if not reader:
        raise ValueError("no tool rows found")
    header = [c.strip().lower() for c in reader[0]]
    has_header = any(h in ("label", "name", "dia", "diameter", "dia_in", "flute", "shape", "type") for h in header)
    data_rows = reader[1:] if has_header else reader
    out = []
    for idx, cols in enumerate(data_rows, 1):
        cells = [c.strip() for c in cols]                  # every cell in ITS column (11-25: an empty one was dropped, and the
        cols = [c for c in cells if c]                     # rest of the row slid one heading to the left)
        if not cols:
            continue
        if has_header:
            row = {header[i]: cells[i] for i in range(min(len(header), len(cells))) if cells[i]}
            lbl = row.get("label") or row.get("name") or f"Bit {idx}"
            dia = float(parse_in(row.get("dia_in") or row.get("dia") or row.get("diameter") or "1/4"))
            flute = float(parse_in(row.get("flute_in") or row.get("flute") or "1"))
            shape = (row.get("shape") or row.get("type") or "flat").lower()
            rpm = int(float(row.get("rpm") or 18000))
            ang = float(row["angle"]) if row.get("angle") else None
        else:
            # Positional: Label, Diameter (e.g. 1/4), Flute (e.g. 1), [Shape], [RPM], [Angle]
            lbl = cols[0]
            dia = float(parse_in(cols[1])) if len(cols) > 1 else 0.25
            flute = float(parse_in(cols[2])) if len(cols) > 2 else max(0.5, dia * 3.0)
            shape = cols[3].lower() if len(cols) > 3 and not cols[3].isdigit() else "flat"
            rpm = int(float(cols[4])) if len(cols) > 4 else 18000
            ang = float(cols[5]) if len(cols) > 5 else (90.0 if shape == "v" else None)
        _sized(lbl, dia, flute)
        rec = {
            "label": lbl,
            "desc": f"{dia:g} in {shape}, {flute:g} in flute",
            "dia_in": round(dia, 4),
            "flute_in": round(flute, 4),
            "rpm": rpm,
            "shape": shape if shape in ("flat", "ball", "v", "tapered_ball", "dovetail") else "flat",
            "cnc_ok": True,
        }
        if ang is not None:
            rec["angle"] = ang
        out.append(rec)
    if not out:
        raise ValueError("no valid tool rows parsed")
    return out


# ===================================================================== Clean Public Export Privacy & License Gate
PRIVACY_PATTERNS = [
    ("local_user_path", re.compile(r"C:[\\/]+Users[\\/]+jhos1", re.I), "Contains local Windows user path (C:\\Users\\jhos1)"),
    ("google_drive_path", re.compile(r"[G-Z]:[\\/]+My Drive", re.I), "Contains personal Google Drive path"),
    ("shop_private_list", re.compile(r"josephs_list|Contractor Ranch|FUNNYFOB", re.I), "Contains private shop/customer identifier"),
    ("lan_ip", re.compile(r"\b192\.168\.50\.\d{1,3}\b"), "Contains private shop LAN IP (192.168.50.x)"),
    ("tailscale_ip", re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"), "Contains private Tailscale IP (100.x)"),
    ("personal_email", re.compile(r"[a-zA-Z0-9_.+-]+@gmail\.com", re.I), "Contains personal Gmail address"),
]
AGPL_PATTERN = re.compile(r"\bimport\s+fitz\b|\bfrom\s+fitz\s+import\b|\bPyMuPDF\b")
TEXT_EXTS = {".py", ".rs", ".toml", ".json", ".md", ".txt", ".yml", ".yaml", ".ps1", ".sh", ".html", ".js", ".ts"}
SKIP_DIRS = {".git", "target", "__pycache__", "node_modules", ".venv", "venv", "backups"}


def audit_public_export(target_path, max_blob_mb=25.0):
    """Audit a folder or file before open-source / public export (`paris-cnc-dev` release gates):
      1. Zero personal/shop paths, customer names, LAN/Tailscale IPs, or personal emails.
      2. Zero oversized binary blobs (> max_blob_mb).
      3. Reports any AGPL `PyMuPDF` (`fitz`) call sites so optional/permissive notices stay accurate."""
    if not os.path.exists(target_path):
        raise FileNotFoundError(target_path)

    privacy_hits = []
    oversized_blobs = []
    agpl_notices = []
    files_scanned = 0
    max_bytes = int(float(max_blob_mb) * 1024 * 1024)

    roots = [target_path] if os.path.isfile(target_path) else None
    walk_iter = ([(os.path.dirname(target_path), [], [os.path.basename(target_path)])] if roots
                 else os.walk(target_path))

    for root, dirs, files in walk_iter:
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, target_path) if not roots else fn
            files_scanned += 1
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            if sz > max_bytes:
                oversized_blobs.append({"file": rel, "size_mb": round(sz / (1024 * 1024), 2)})
            ext = os.path.splitext(fn)[1].lower()
            if ext not in TEXT_EXTS or sz > 5 * 1024 * 1024:
                continue
            try:
                with open(full, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            # Do not flag clean_export / hobby.py's own regex definitions
            if fn == "hobby.py" and "PRIVACY_PATTERNS" in text:
                continue
            for kind, pat, desc in PRIVACY_PATTERNS:
                m = pat.search(text)
                if m:
                    line_no = text[:m.start()].count("\n") + 1
                    privacy_hits.append({"file": rel, "line": line_no, "kind": kind, "detail": desc})
                    if len(privacy_hits) >= 200:
                        break
            if ext == ".py":
                m_agpl = AGPL_PATTERN.search(text)
                if m_agpl:
                    line_no = text[:m_agpl.start()].count("\n") + 1
                    agpl_notices.append({"file": rel, "line": line_no, "package": "PyMuPDF (fitz, AGPL-3.0)"})

    passed = (len(privacy_hits) == 0) and (len(oversized_blobs) == 0)
    return {
        "pass": passed,
        "light": "green" if passed else "red",
        "target": target_path,
        "files_scanned": files_scanned,
        "privacy_violations": len(privacy_hits),
        "privacy_hits": privacy_hits[:50],
        "oversized_blobs": oversized_blobs[:25],
        "agpl_optional_notices": agpl_notices[:50],
        "summary": (
            f"PASS ({files_scanned} files scanned, 0 privacy leaks, 0 oversized blobs)"
            if passed else
            f"BLOCKED ({len(privacy_hits)} privacy path/IP hits, {len(oversized_blobs)} blobs > {max_blob_mb:g} MB across {files_scanned} files)"
        ),
    }
