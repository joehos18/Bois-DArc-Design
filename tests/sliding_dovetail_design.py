"""The sliding dovetail's test design (10-23): Esme Lesson 4's boards, built headless with solidcraft-cli commands.

  Side   3/4 x 10 x 12 (X thickness, Y depth, Z height), grain up
  Shelf  12 x 10 x 3/4, its end against the Side's inside face (x = 3/4), 5 in up, grain along X
  COZY > JOINERY > Sliding Dovetail (Side, Shelf): T10 1/2 in x 14 deg; 3/8 deep, 3/16 shoulders, 0.005 fit a side
Inches; Pine. Lesson 4 proves the volumes: the Side 88.17697 cu in (the socket out), the Shelf 91.756868 (the tail on)."""
import json
import os


def L(v):
    return f"{v} in"


def script(export="sliding_dovetail.json", joint=None):
    shop = {"schema": 1, "assembly": "shelf", "species": "Pine", "order": ["Side", "Shelf"], "joints": [],
            "components": {
                "Side": {"role": "side", "cutlist": "side", "grain": "z", "setup": "flat"},
                "Shelf": {"role": "shelf", "cutlist": "shelf", "grain": "x", "setup": "flat"}}}
    cmds = [
        {"command": "document.units", "params": {"units": "in"}},
        {"command": "solid.box", "params": {"corner": [L(0), L(0), L(0)], "length": L(0.75), "width": L(10), "height": L(12), "body_name": "Side"}},
        {"command": "solid.box", "params": {"corner": [L(0.75), L(0), L(5)], "length": L(12), "width": L(10), "height": L(0.75),
                                            "body_name": "Shelf"}},
        {"command": "document.metadata.set", "params": {"key": "com.ourcozyshop.cozy", "value": shop}},
        {"command": "cozy.addin.sliding_dovetail", "params": dict({"a": "Side", "b": "Shelf"}, **(joint or {}))},
        {"command": "component.from_bodies", "params": {"bodies": ["Side", "Shelf"]}},
        {"command": "file.export", "params": {"path": export, "format": "json"}},
    ]
    return {"commands": cmds}


def build(d, name="sliding_dovetail", joint=None):
    """write and run the script in folder d -> the export's path"""
    from cozy.sc import cli
    sp = os.path.join(d, f"{name}_script.json")
    with open(sp, "w") as f:
        json.dump(script(f"{name}.json", joint), f, indent=1)
    cli.run_script(sp, save=os.path.join(d, f"{name}.solidcraft"))
    return os.path.join(d, f"{name}.json")
