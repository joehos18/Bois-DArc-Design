"""The body publish test designs (11-11, Esme's READ FIRST ruling): flat parts, each with one window (a TOOL BODY Combine-CUT out of it,
so the part goes the body route), each one body job with a Windows and a Cutout program. Built headless with solidcraft-cli commands
the way tests/body_route_design.py builds the stool.

  build(d, "pub2", TWO)   rail 12 x 3 x 3/4 and stile 10 x 4 x 3/4: two body jobs
  build(d, "pub1", ONE)   the rail alone: one body job
Inches; Pine."""
import json
import os

TWO = (("rail", 12.0, 3.0, 0.75), ("stile", 10.0, 4.0, 0.75))
ONE = TWO[:1]


def L(v):
    return f"{v} in"


def script(parts, export):
    names = [p[0] for p in parts]
    shop = {"schema": 1, "assembly": "pub", "species": "Pine", "order": names, "joints": [],
            "components": {n: {"role": "rail", "cutlist": n, "grain": "x", "setup": "flat"} for n in names}}
    cmds = [{"command": "document.units", "params": {"units": "in"}}]
    tools = []
    for k, (name, length, width, thick) in enumerate(parts):
        y = 6 * k
        cmds.append({"command": "solid.box", "params": {"corner": [L(0), L(y), L(0)], "length": L(length), "width": L(width),
                                                        "height": L(thick), "body_name": name}})
        tools.append(f"{name}_window")                       # a 2 x 1 window in the middle of the part
        cmds.append({"command": "solid.box", "params": {"corner": [L(length / 2 - 1), L(y + width / 2 - 0.5), L(0)], "length": L(2),
                                                        "width": L(1), "height": L(thick), "body_name": tools[-1]}})
        cmds.append({"command": "solid.combine", "params": {"target": name, "tools": [tools[-1]], "operation": "cut", "keep_tools": True}})
    cmds += [{"command": "document.metadata.set", "params": {"key": "com.ourcozyshop.cozy", "value": shop}},
             {"command": "component.from_bodies", "params": {"bodies": names + tools}},
             {"command": "file.export", "params": {"path": export, "format": "json"}}]
    return {"commands": cmds}


def build(d, name, parts):
    """write and run the script in folder d -> the export's path"""
    from cozy.sc import cli
    sp = os.path.join(d, f"{name}_script.json")
    with open(sp, "w") as f:
        json.dump(script(parts, f"{name}.json"), f, indent=1)
    cli.run_script(sp, save=os.path.join(d, f"{name}.solidcraft"))
    return os.path.join(d, f"{name}.json")
