"""Part types (parametric generators) by name. A part type is a module with PARAMS, DEFAULTS, build(params) and any shape helpers
its definitions name (e.g. loft_field). Built-in types live in cozy.parts; plugin part types register here too (M2).
"sc:<path>" is a design imported from SolidCraft (cozy.sc.parttype): same interface, its parameters live in SolidCraft."""
import importlib
import os

_TYPES = {"frame_panel_door": "cozy.parts.frame_panel_door", "cozy_case": "cozy.parts.cozy_case", "cozy_cabinet": "cozy.parts.cozy_cabinet"}


class _ScStub:
    """the recipe-level name "solidcraft": the real part type needs the project folder (Design resolves it to sc:<path>)"""
    PARAMS, DEFAULTS, SPECIES = {}, {}, "pine"
    SOLIDCRAFT = True


def register(name, module_path):
    _TYPES[name] = module_path


def resolve(component, base_dir=None):
    """recipe component -> the part type name its objects carry"""
    if component["type"] != "solidcraft":
        return component["type"]
    src = component.get("source")
    if not src:
        raise KeyError("a solidcraft component needs its source (the JSON export)")
    if not os.path.isabs(src):
        if not base_dir:
            raise ValueError(f"solidcraft source {src!r} is relative and the design has no project folder")
        src = os.path.join(base_dir, src)
    return "sc:" + os.path.abspath(src)


def get(name):
    if name.startswith("sc:"):
        from ..sc import parttype
        return parttype.get(name[3:])
    if name == "solidcraft":
        return _ScStub
    if name not in _TYPES:
        raise KeyError(f"unknown part type {name!r}; known: {sorted(_TYPES)}")
    return importlib.import_module(_TYPES[name])


def names():
    return sorted(_TYPES)
