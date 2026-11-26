"""Several AI agents at once (10-19-2026, Joe: "I might have You, GPT and Dory building at the same time").

Each agent is a CALLER with its own name (Claude, GPT, Dory; Joe is the man at the mouse). Nothing about the rules changes for them:
every write needs the document locked by the caller, so two agents can never write one design; every write lands in that document's
change log under the caller's name; long commands are jobs that run side by side (the job list says whose each one is). What this
module adds is the shop-wide view of it, for Joe and for the agents themselves:

  whoami    the name the engine has for this caller (what its change-log rows and locks will say)
  agents    every caller seen: the documents it holds, its jobs (running / done), its last change
  changes   the change logs of every document merged by time - "who changed what" across the shop; filter by caller or document

Reads only; the documents themselves stay where they are (projects/<doc>/lock.json + changelog.jsonl)."""
from .core.api import COMMANDS, UI, Cozy, read

PANEL = ("Agents", None)             # no FreeCAD workbench panel (the window and the MCP agents read these)


def _attach(fn):
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


@read
def whoami(self):
    """the caller name the engine has for you (locks and change-log rows carry it)"""
    return dict(caller=self.caller, holds=[d for d in self.store.documents() if (self.store.lock_info(d) or {}).get("owner") == self.caller])


@read
def changes(self, last=50, caller=None, doc=None):
    """every document's change log merged by time (newest last): who changed what, shop-wide; caller= / doc= narrow it"""
    docs = [doc] if doc else self.store.documents()
    rows = []
    for d in docs:
        for e in self.store.history(d):
            if caller and e.get("caller") != caller:
                continue
            rows.append(dict(e, doc=d))
    rows.sort(key=lambda e: e.get("time", ""))            # "YYYY-mm-dd HH:MM:SS" sorts as text; sort is stable within a second
    n = max(1, min(int(last), 5000))
    return rows[-n:]


@read
def agents(self):
    """every caller the engine knows of: documents it holds (locks), its jobs and its latest change"""
    out = {}

    def row(name):
        return out.setdefault(name, dict(caller=name, holds=[], jobs_running=[], jobs_done=0, last_change=None))

    for d in self.store.documents():
        info = self.store.lock_info(d)
        if info:
            row(info["owner"])["holds"].append(dict(doc=d, since=info.get("since_hm"), note=info.get("note", "")))
        h = self.store.history(d, 1)
        if h:
            e = h[-1]
            r = row(e["caller"])
            if not r["last_change"] or e["time"] > r["last_change"]["time"]:
                r["last_change"] = dict(time=e["time"], doc=d, command=e["command"])
    for j in self.jobs.list():
        r = row(j["caller"])
        if j["status"] in ("queued", "running"):
            r["jobs_running"].append(dict(id=j["id"], kind=j["kind"], progress=j["progress"], step=j["step"]))
        else:
            r["jobs_done"] += 1
    out.pop("http", None)                                  # GET /health and /api callers are not agents
    return sorted(out.values(), key=lambda r: r["caller"])


for _fn in (whoami, changes, agents):
    _attach(_fn)
assert all(f in COMMANDS for f in ("whoami", "changes", "agents"))
