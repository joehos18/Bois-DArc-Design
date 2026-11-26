"""THE PUBLIC API for plugins (plan 3f). A plugin entry is `def run(ctx): ... return {...}`.

ctx.inputs       the JSON the engine prepared for this run (model data already extracted: frames, cuts, heightfields...)
ctx.out_dir      the ONLY folder the plugin may write to; ctx.path("name.nc") builds a path in it
ctx.progress(pct, step) / ctx.log(msg)
ctx.caller, ctx.plugin

CAM toolbox (the shop's proven generators): cam.ncgen (Prog, offset_path, audit), cam.relief_nc (Part, make_part_programs),
cam.joinery (frames, face pockets, leaf tenons), post.program_name / post.comment. Programs a plugin writes are checked by CozyCheck
before anything can be published - a plugin never publishes and never reaches the machine."""
import os

from .cam import joinery, ncgen, relief_nc  # noqa: F401  (re-exported for plugins)
from .post import masso as post  # noqa: F401
from .relief import gate  # noqa: F401  (the heightmap gate, for relief plugins)

API = "1.0"


class PluginContext:
    def __init__(self, inputs, out_dir, caller, plugin, emit):
        self.inputs, self.out_dir, self.caller, self.plugin, self._emit = inputs, out_dir, caller, plugin, emit

    def progress(self, pct, step=None):
        self._emit(progress=float(pct), step=step)

    def log(self, msg):
        self._emit(log=str(msg))

    def path(self, name):
        p = os.path.abspath(os.path.join(self.out_dir, name))
        if not p.startswith(os.path.abspath(self.out_dir)):
            raise PermissionError(f"{name} is outside the job folder")
        return p
