"""scikit-image inside the engine. FreeCAD 1.1 puts its own Ext folder (with an OLDER lazy_loader, no attach_stub) in front of our
site-packages, and skimage then fails to import ("module 'lazy_loader' has no attribute 'attach_stub'"). When that happens we load
OUR site-packages lazy_loader under the same name for skimage - FreeCAD's modules that already hold the old one keep it."""
import importlib
import importlib.util
import os
import site
import sys


def _ours():
    for d in site.getsitepackages() + [site.getusersitepackages()]:
        p = os.path.join(d, "lazy_loader", "__init__.py")
        if os.path.exists(p):
            return p
    return None


def morphology():
    return sk("morphology")


def sk(name):
    """skimage.<name> (measure, graph, morphology ...), with OUR lazy_loader if FreeCAD's older one shadows it - 10-23: cam3d imported
    skimage directly, and failed whenever FreeCAD had been loaded first in the same process"""
    ll = sys.modules.get("lazy_loader")
    if ll is None:
        try:
            ll = importlib.import_module("lazy_loader")
        except ImportError:
            ll = None
    if ll is not None and not hasattr(ll, "attach_stub"):
        p = _ours()
        if p is None:
            raise ImportError("scikit-image needs lazy_loader >= 0.3 (FreeCAD's older copy shadows it and ours is missing)")
        spec = importlib.util.spec_from_file_location("lazy_loader", p, submodule_search_locations=[os.path.dirname(p)])
        mod = importlib.util.module_from_spec(spec)
        sys.modules["lazy_loader"] = mod
        spec.loader.exec_module(mod)
        for k in [k for k in sys.modules if k == "skimage" or k.startswith("skimage.")]:
            del sys.modules[k]
    return importlib.import_module(f"skimage.{name}")
