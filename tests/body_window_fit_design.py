"""The Windows fit test design (11-11, Esme's Bench Cleat ruling): four plain flat parts with windows (through holes), built headless
with solidcraft-cli commands the way tests/body_route_design.py builds the stool - each window a TOOL BODY (a box) Combine-CUT out of
its part, so nothing here is read by the named importer.

  cleat  the Bench's Cleat L by its numbers: 202 x 62 x 38 mm (1.4961 in thick) with three windows 11 mm (0.4331 in) across. The
         cut-out bit that reaches through 1.4961 is the 1/2 in T1; a 1/2 in bit does not go into a 0.4331 in window, and the 1/4 in T5
         that would go in reaches only 1 in
  mixed  the same thickness, one 11 mm window and one 1-1/2 in window: the 1/2 in bit goes into one and not the other
  post   the same thickness, one 1-1/2 in window: the 1/2 in T1 fits and reaches (a Windows op as before)
  plate  3/4 in thick, one 2 x 1 in window: the 1/4 in T5 fits and reaches (a Windows op as before)
Inches; Pine."""
import json
import os

MM = 25.4
T_CLEAT = 38.0 / MM
PARTS = ("cleat", "mixed", "post", "plate")


def L(v):
    return f"{v} in"


def script(export="winfit.json"):
    shop = {"schema": 1, "assembly": "winfit", "species": "Pine", "order": list(PARTS), "joints": [],
            "components": {n: {"role": "rail", "cutlist": n, "grain": "x", "setup": "flat"} for n in PARTS}}
    w11 = 11.0 / MM
    cmds = [{"command": "document.units", "params": {"units": "in"}}]
    tools = []

    def part(name, y, length, width, height, windows):
        """a box lying on Z0 with its front-left corner at (0, y), and its windows: (centre x, centre y, x size, y size) in the part"""
        cmds.append({"command": "solid.box", "params": {"corner": [L(0), L(y), L(0)], "length": L(length), "width": L(width),
                                                        "height": L(height), "body_name": name}})
        pins = []
        for k, (cx, cy, sx, sy) in enumerate(windows):
            pins.append(f"{name}_window{k + 1}")
            cmds.append({"command": "solid.box", "params": {"corner": [L(round(cx - sx / 2, 6)), L(round(y + cy - sy / 2, 6)), L(0)],
                                                            "length": L(sx), "width": L(sy), "height": L(height), "body_name": pins[-1]}})
        cmds.append({"command": "solid.combine", "params": {"target": name, "tools": pins, "operation": "cut", "keep_tools": True}})
        tools.extend(pins)

    part("cleat", 0, 202 / MM, 62 / MM, T_CLEAT, [(x / MM, 31 / MM, w11, w11) for x in (40.0, 101.0, 162.0)])
    part("mixed", 5, 8, 3, T_CLEAT, [(2.0, 1.5, w11, w11), (5.5, 1.5, 1.5, 1.5)])
    part("post", 10, 6, 3, T_CLEAT, [(3.0, 1.5, 1.5, 1.5)])
    part("plate", 15, 6, 3, 0.75, [(3.0, 1.5, 2.0, 1.0)])
    cmds += [{"command": "document.metadata.set", "params": {"key": "com.ourcozyshop.cozy", "value": shop}},
             {"command": "component.from_bodies", "params": {"bodies": list(PARTS) + tools}},
             {"command": "file.export", "params": {"path": export, "format": "json"}}]
    return {"commands": cmds}


def build(d, name="winfit"):
    """write and run the script in folder d -> the export's path"""
    from cozy.sc import cli
    sp = os.path.join(d, f"{name}_script.json")
    with open(sp, "w") as f:
        json.dump(script(f"{name}.json"), f, indent=1)
    cli.run_script(sp, save=os.path.join(d, f"{name}.solidcraft"))
    return os.path.join(d, f"{name}.json")
