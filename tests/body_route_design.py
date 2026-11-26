"""The body route's test design (10-22): a small stool side made the way Sawyer made the Lady's Chair in L10 - nothing the named
importer reads. Built headless with solidcraft-cli commands:

  leg    a SKETCH SPLINE front edge (fit points, fixed) + straight back, extruded 1-1/2 thick
  seat   a box with its front top edge FILLETED 1/2, Combine-CUT by the leg (a blind notch: the leg's top sits 3/4 into its bottom)
  rail   a box butting the leg's sloped back edge, Combine-CUT by the leg (coped to it)
  domino a loose tenon (no shop data: a TOOL BODY) across the rail / leg joint, Combine-CUT into both
Inches; Pine; the shop data has no domino."""
import json
import os

MM = 25.4


def L(v):
    return f"{v} in"


def script(export="stool.json", save=None):
    p = lambda x, y: [round(x * MM, 6), round(y * MM, 6)]            # sketch points are mm numbers
    leg_pts = [p(0.0, 0.0), p(0.9, 3.0), p(1.35, 6.0), p(1.1, 9.0), p(0.6, 12.0)]
    shop = {"schema": 1, "assembly": "stool", "species": "Pine", "order": ["seat", "leg", "rail"], "joints": [],
            "components": {
                "seat": {"role": "seat", "cutlist": "seat", "grain": "x", "setup": "flat"},
                "leg": {"role": "leg", "cutlist": "leg", "grain": "y", "setup": "flat"},
                "rail": {"role": "rail", "cutlist": "rail", "grain": "x", "setup": "flat"}}}
    cmds = [
        {"command": "document.units", "params": {"units": "in"}},
        # the leg: spline front edge, straight back, 1-1/2 thick
        {"command": "sketch.create", "params": {"plane": "XY"}},
        {"command": "sketch.spline.fit_point", "params": {"points": leg_pts}},
        {"command": "sketch.line", "params": {"points": [p(0.6, 12.0), p(-0.9, 12.0), p(-1.2, 0.0), p(0.0, 0.0)]}},
        {"command": "sketch.auto_constrain", "params": {}},
        {"command": "sketch.finish", "params": {}},
        {"command": "solid.extrude", "params": {"distance": L(1.5), "profiles": "all", "operation": "new", "body_name": "leg"}},
        # the seat on top: the leg's top sits 3/4 into it
        {"command": "solid.box", "params": {"corner": [L(-3.0), L(11.25), L(-2.5)], "length": L(8.0), "width": L(1.0), "height": L(6.5),
                                            "body_name": "seat"}},
        {"command": "solid.fillet", "params": {"body": "seat", "edges": [[5.0 * MM, 12.25 * MM, 0.75 * MM]], "radius": L(0.5)}},
        {"command": "solid.combine", "params": {"target": "seat", "tools": ["leg"], "operation": "cut", "keep_tools": True}},
        # the rail, coped to the leg's sloped back edge
        {"command": "solid.box", "params": {"corner": [L(-5.0), L(5.0), L(0.25)], "length": L(4.2), "width": L(2.0), "height": L(1.0),
                                            "body_name": "rail"}},
        {"command": "solid.combine", "params": {"target": "rail", "tools": ["leg"], "operation": "cut", "keep_tools": True}},
        # a loose tenon across the joint: into the rail's end and the leg's back edge
        {"command": "solid.box", "params": {"corner": [L(-1.8), L(5.5), L(0.55)], "length": L(1.3), "width": L(1.0), "height": L(0.4),
                                            "body_name": "domino"}},
        {"command": "solid.combine", "params": {"target": "rail", "tools": ["domino"], "operation": "cut", "keep_tools": True}},
        {"command": "solid.combine", "params": {"target": "leg", "tools": ["domino"], "operation": "cut", "keep_tools": True}},
        {"command": "document.metadata.set", "params": {"key": "com.ourcozyshop.cozy", "value": shop}},
        {"command": "component.from_bodies", "params": {"bodies": ["seat", "leg", "rail", "domino"]}},
        {"command": "file.export", "params": {"path": export, "format": "json"}},
    ]
    return {"commands": cmds}


def build(d, name="stool"):
    """write and run the script in folder d -> the export's path"""
    from cozy.sc import cli
    sp = os.path.join(d, f"{name}_script.json")
    with open(sp, "w") as f:
        json.dump(script(f"{name}.json"), f, indent=1)
    cli.run_script(sp, save=os.path.join(d, f"{name}.solidcraft"))
    return os.path.join(d, f"{name}.json")
