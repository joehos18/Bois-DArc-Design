"""Slow check: Cozy's rotary plugin is REPEATABLE (two runs byte-identical, seed fixed), and cuts the same leg as the T1B original
(the original is not repeatable itself - trimesh 5 ignores np.random.seed - so it is compared by cut surface: per A angle and 0.05 in of X,
the lowest tip Z of each file)."""
import json, os, re, sys, time
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cozy.core.api import Cozy
from cozy.plugins import loader
c = Cozy("Rowan")
outs = []
for k in range(2):
    st = c.wait(loader.run(c, "rotary", {"date": "10-17-2026"}), 3600)
    assert st["status"] == "done", st.get("error")
    outs.append(st["result"])

def surface(path):
    """lowest tip Z on a 0.01 in X grid per A angle, interpolated along every cutting move (pass end points differ between files)"""
    import numpy as np
    low = defaultdict(lambda: 9.0); x = z = None; a = 0.0; mode = "G0"
    for line in open(path):
        s = line.split("(")[0].strip()
        if not s or s.startswith(("G28", "G90 G94", "T", "S", "G4", "G54", "M")): continue
        m = re.match(r"(?:G93 )?(G[01])", s)
        if m: mode = m.group(1)
        nx, nz, na = x, z, a
        for ax in "XZA":
            v = re.search(ax + r"(-?\d*\.?\d+)", s)
            if v:
                nx, nz, na = (float(v.group(1)), nz, na) if ax == "X" else (nx, float(v.group(1)), na) if ax == "Z" else (nx, nz, float(v.group(1)))
        if mode == "G1" and na == a and None not in (x, z, nx, nz) and nx != x:
            n = max(1, int(abs(nx - x) / 0.005))
            for t in np.linspace(0, 1, n + 1):
                k = (round(a, 3), int(round((x + (nx - x) * t) / 0.01)))
                low[k] = min(low[k], z + (nz - z) * t)
        x, z, a = nx, nz, na
    return low

res = {}
for f in outs[0]["result"]["files"]:
    a = open(os.path.join(outs[0]["out_dir"], f), "rb").read(); b = open(os.path.join(outs[1]["out_dir"], f), "rb").read()
    sa, so = surface(os.path.join(outs[0]["out_dir"], f)), surface(os.path.join(r"/path/to/workspace\Claude\designs\t1b_table\nc", f))
    keys = set(sa) & set(so); d = sorted(abs(sa[k] - so[k]) for k in keys)
    res[f] = dict(repeatable=a == b, points_compared=len(keys), points_only_one=len(set(sa) ^ set(so)), max_abs_dz=round(d[-1], 4) if d else None,
                  p98_abs_dz=round(d[int(0.98 * (len(d) - 1))], 4) if d else None, mean_abs_dz=round(sum(d) / len(d), 5) if d else None)
res["check"] = [o["result"]["check"] for o in outs]
os.makedirs(os.path.join(os.path.dirname(__file__), "out"), exist_ok=True)
json.dump(res, open(os.path.join(os.path.dirname(__file__), "out", "rotary_repeat.json"), "w"), indent=1)
print(json.dumps(res, indent=1))
