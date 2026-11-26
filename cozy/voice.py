"""Esme voice commands (plan 3l-1): plain spoken sentences -> the same API everyone else uses. One hand, no shortcuts.

  voice("run the checks", doc)          -> answers at once (pre-flight + CAM lights), with a sentence for Esme to say
  voice("how long will it take", doc)   -> the job time estimate
  voice("regenerate the cam", doc)      -> needs confirm=True (it writes); returns the job id
  voice("show the door from the front") -> a screen action for the workbench ({"gui": "ViewFront"}); the engine never drives the screen
Unknown sentences are never guessed into a write: the answer says what Esme can do."""
import re

GUI = [(r"\bfront\b", "ViewFront"), (r"\b(back|rear)\b", "ViewRear"), (r"\b(top|above)\b", "ViewTop"), (r"\b(iso|three ?quarter|3/4)\b", "ViewAxo"),
       (r"\b(left side|from the left)\b", "ViewLeft"), (r"\b(right side|from the right)\b", "ViewRight"), (r"\b(fit|whole thing|all of it)\b", "ViewFit")]
HELP = ("I can run the checks, tell you what is left or how long it will take, show the cut list, show a view (front, top, iso, fit), "
        "or regenerate the CAM when you say yes.")


def intent(text):
    t = text.lower().strip()
    if re.search(r"\b(show|look|view|turn)\b", t):
        for pat, cmd in GUI:
            if re.search(pat, t):
                return dict(kind="gui", gui=cmd)
    if re.search(r"\b(check|checks|pre-?flight|ready)\b", t):
        return dict(kind="read", command="checks")
    if re.search(r"\b(how long|time|hours|when.*done)\b", t):
        return dict(kind="read", command="time")
    if re.search(r"\b(left|status|lights|where are we)\b", t):
        return dict(kind="read", command="lights")
    if re.search(r"\bcut ?list\b", t):
        return dict(kind="read", command="cut_list")
    if re.search(r"\b(regenerate|generate|make|run)\b.*\b(cam|programs|g-?code|toolpaths)\b", t):
        return dict(kind="write", command="cam_generate")
    return dict(kind="unknown")


def handle(cozy, text, doc=None, confirm=False):
    it = intent(text)
    if it["kind"] == "gui":
        return dict(it, say={"ViewFront": "Front view.", "ViewTop": "From the top.", "ViewAxo": "Three-quarter view.", "ViewFit": "The whole thing."}
                    .get(it["gui"], "Done."))
    if it["kind"] == "unknown":
        return dict(it, say=f"Sorry, I didn't catch that. {HELP}")
    if not doc:
        return dict(it, say="Which design? Open one first.")
    if it["command"] == "checks":
        p = cozy.preflight(doc)
        bad = [c["name"] for c in p["checks"] if not c["pass_"]]
        t = cozy.cam_tree(doc)
        red = [s["label"] for s in t["setups"] if s["light"] == "red"]
        say = ("The design checks all pass. " if not bad else f"Fix first: {', '.join(bad)}. ") + \
              (f"CAM problems on {', '.join(red)}." if red else ("Every CAM setup is green." if t["all_green"] else "Some CAM setups still need generating."))
        return dict(it, say=say, preflight=p)
    if it["command"] == "lights":
        t = cozy.cam_tree(doc)
        counts = {c: sum(1 for s in t["setups"] if s["light"] == c) for c in ("green", "yellow", "red")}
        nxt = next((s["label"] for s in t["setups"] if s["light"] != "green"), None)
        return dict(it, say=f"{counts['green']} setups green, {counts['yellow']} waiting, {counts['red']} failed." +
                    (f" Next up: {nxt}." if nxt else " Everything is ready to publish."), lights=counts)
    if it["command"] == "time":
        runs = cozy.cam_runs(doc)
        if not runs:
            return dict(it, say="There is no CAM run to time yet.")
        import json, os
        with open(os.path.join(runs[-1]["folder"], "cam_summary.json")) as f:
            tm = json.load(f).get("time")
        if not tm:
            return dict(it, say="The last CAM run has no time estimate yet.")
        return dict(it, say=f"About {tm['total_h']:.1f} hours all in - {tm['machine_min'] / 60:.1f} of them cutting. "
                            f"That's {tm['shop_days']:.2f} of your shop days, done by {tm['done_by']}.", time=tm)
    if it["command"] == "cut_list":
        rows = cozy.cut_list(doc)
        from .units import frac
        return dict(it, say="; ".join(f"{r['qty']} {r['part']}, {frac(r['T'])} by {frac(r['W'])} by {frac(r['L'])}" for r in rows) + ".", rows=rows)
    if it["command"] == "cam_generate":
        if not confirm:
            return dict(it, needs_confirm=True, say="That makes new programs for every setup that isn't green. Say yes to go.")
        cozy.lock(doc, "voice: regenerate the CAM")
        return dict(it, job=cozy.cam_generate(doc), say="Started. I'll tell you when the lights change.")
    return dict(it, say=HELP)
