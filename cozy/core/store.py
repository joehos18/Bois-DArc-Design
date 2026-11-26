"""Documents on disk (plan 3d-3..7, 3c "saving is simple and true").

projects/<doc>/
  recipe.json        the TRUE source (parameters + components); the .FCStd is rebuilt from it, never the other way round
  <doc>.FCStd        the FreeCAD model Joe opens (written by build)
  lock.json          who owns the document right now (owner, since, note) - a second caller is told who holds it
  changelog.jsonl    every write: time, caller, command, parameters, before/after hashes
  versions/v###.json every saved recipe, content-hashed; saving the same content twice makes no new version"""
from .. import safefile as SF  # T3d: the one safe save for every shared file
import datetime
import hashlib
import json
import os
import re
import threading
import time

ROOT = os.environ.get("COZY_PROJECTS", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "projects"))


class Locked(Exception):
    pass


def canon_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def slug(name):
    s = re.sub(r"[^A-Za-z0-9 _-]", "", name).strip()
    if not s:
        raise ValueError(f"bad document name {name!r}")
    return s


class Store:
    def __init__(self, root=ROOT):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def dir(self, doc):
        return os.path.join(self.root, slug(doc))

    def p(self, doc, *parts):
        return os.path.join(self.dir(doc), *parts)

    def exists(self, doc):
        return os.path.exists(self.p(doc, "recipe.json"))

    def documents(self):
        return sorted(d for d in os.listdir(self.root) if os.path.exists(os.path.join(self.root, d, "recipe.json")))

    # ---------------------------------------------------------------- recipe + versions
    def recipe(self, doc):
        if not self.exists(doc):                  # found by the full UI walk 10-19: was a raw [Errno 2] with the folder's path
            raise FileNotFoundError(f"no Cozy CAM document {doc!r} yet - Send the design from the window first (COZY > Send), or "
                                    f"make it (vector_new, create)")
        with open(self.p(doc, "recipe.json"), encoding="utf-8") as f:
            return json.load(f)

    def recipe_hash(self, doc):
        return canon_hash(self.recipe(doc)) if self.exists(doc) else None

    def save_recipe(self, doc, recipe):
        """write recipe.json + a content-hashed version; returns (version, hash, new?)

        One writer at a time: the version file is created atomically (O_EXCL) so two writers cannot share a
        version number (the loser takes the next free one), and the temp file is per-writer so two writers
        cannot clobber one another's save.  (T22: two engines on one design used to lose an edit.)"""
        os.makedirs(self.p(doc, "versions"), exist_ok=True)
        h = canon_hash(recipe)
        vers = self.versions(doc)
        if vers and vers[-1]["hash"] == h:
            return vers[-1]["version"], h, False
        while True:                                                       # T22: atomic version claim
            v = (vers[-1]["version"] + 1) if vers else 1
            vp = self.p(doc, "versions", f"v{v:03d}.json")
            try:
                fd = os.open(vp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                vers = self.versions(doc)
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(dict(version=v, hash=h, saved=time.time(), recipe=recipe), f, indent=1)
            break
        SF.save_json(self.p(doc, "recipe.json"), recipe)        # T3d: the one safe save
        return v, h, True

    def versions(self, doc):
        d = self.p(doc, "versions")
        if not os.path.isdir(d):
            return []
        out = []
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".json"):
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    j = json.load(f)
                out.append(dict(version=j["version"], hash=j["hash"], saved=j["saved"]))
        return out

    def version_recipe(self, doc, v):
        with open(self.p(doc, "versions", f"v{v:03d}.json"), encoding="utf-8") as f:
            return json.load(f)["recipe"]

    # ---------------------------------------------------------------- locks (owner + since)
    def lock_info(self, doc):
        try:
            with open(self.p(doc, "lock.json"), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def lock(self, doc, owner, note=""):
        os.makedirs(self.dir(doc), exist_ok=True)
        cur = self.lock_info(doc)
        if cur and cur["owner"] == owner:
            return cur
        if cur:
            raise Locked(f"{doc} is locked by {cur['owner']} since {cur['since_hm']}" + (f" ({cur['note']})" if cur.get("note") else ""))
        info = dict(owner=owner, since=time.time(), since_hm=datetime.datetime.now().strftime("%H:%M"), note=note, pid=os.getpid())
        try:
            fd = os.open(self.p(doc, "lock.json"), os.O_CREAT | os.O_EXCL | os.O_WRONLY)   # atomic: two callers can't both win
        except FileExistsError:
            cur = self.lock_info(doc)
            raise Locked(f"{doc} is locked by {cur['owner']} since {cur['since_hm']}")
        with os.fdopen(fd, "w") as f:
            json.dump(info, f)
        self.log(doc, owner, "lock", dict(note=note), None, None)
        return info

    def unlock(self, doc, owner):
        cur = self.lock_info(doc)
        if not cur:
            return False
        if cur["owner"] != owner:
            raise Locked(f"{doc} is locked by {cur['owner']} since {cur['since_hm']} - only they can unlock it (or break_lock with a reason)")
        os.remove(self.p(doc, "lock.json"))
        self.log(doc, owner, "unlock", {}, None, None)
        return True

    def break_lock(self, doc, by, reason):
        if not reason:
            raise ValueError("breaking someone's lock needs a reason (it goes in the change log)")
        cur = self.lock_info(doc)
        if cur:
            os.remove(self.p(doc, "lock.json"))
        self.log(doc, by, "break_lock", dict(reason=reason, was=cur), None, None)
        return cur

    def require_lock(self, doc, caller):
        cur = self.lock_info(doc)
        if not cur:
            raise Locked(f"{doc}: lock it first (write commands need the document locked by the caller)")
        if cur["owner"] != caller:
            raise Locked(f"{doc} is locked by {cur['owner']} since {cur['since_hm']}")

    # ---------------------------------------------------------------- change log
    def log(self, doc, caller, command, params, before, after):
        os.makedirs(self.dir(doc), exist_ok=True)
        e = dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), caller=caller, command=command, params=params, before=before, after=after)
        with open(self.p(doc, "changelog.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(e, default=str) + "\n")
        return e

    def history(self, doc, last=None):
        try:
            with open(self.p(doc, "changelog.jsonl"), encoding="utf-8") as f:
                rows = [json.loads(s) for s in f if s.strip()]
        except FileNotFoundError:
            rows = []
        return rows[-last:] if last else rows
