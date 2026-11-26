"""Slow check (minutes): the rotary plugin, run through the engine as a job in its own worker, writes programs byte-identical to the
T1B originals (designs/t1b_table/nc). Writes tests/out/rotary_compare.json."""
import hashlib, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cozy.core.api import Cozy
from cozy.plugins import loader
c = Cozy("Rowan")
t = time.time()
jid = loader.run(c, "rotary", {"date": "10-17-2026"})
st = c.wait(jid, 3600)
res = dict(job=st["status"], seconds=round(time.time() - t, 1), error=st.get("error"), files={})
if st["status"] == "done":
    out = st["result"]["out_dir"]
    for f in st["result"]["result"]["files"]:
        a = open(os.path.join(out, f), "rb").read(); b = open(os.path.join(r"/path/to/workspace\Claude\designs\t1b_table\nc", f), "rb").read()
        res["files"][f] = dict(identical=a == b, new=hashlib.sha256(a).hexdigest()[:16], original=hashlib.sha256(b).hexdigest()[:16], bytes=len(a))
    res["check"] = st["result"]["result"]["check"]
os.makedirs(os.path.join(os.path.dirname(__file__), "out"), exist_ok=True)
json.dump(res, open(os.path.join(os.path.dirname(__file__), "out", "rotary_compare.json"), "w"), indent=1)
print(json.dumps(res, indent=1))
