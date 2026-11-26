"""The plugin worker process: python -m cozy.plugins.worker <plugin folder> <module:function> <input.json> <out dir> <permissions>

Runs ONE plugin entry with its permissions ENFORCED by a Python audit hook:
  * files may be written only inside the job's out dir (and the temp folder / __pycache__);
  * no network unless "internet"; no other programs unless "run_programs";
  * the engine internals (cozy.core) cannot be imported - plugins see only cozy.public.
Messages to the engine are single lines "@cozy {json}" on stdout (progress, log, result)."""
import json
import os
import sys
import tempfile


def _emit(**msg):
    sys.stdout.write("@cozy " + json.dumps(msg, default=str) + "\n")
    sys.stdout.flush()


def _norm(p):
    try:
        return os.path.normcase(os.path.abspath(os.fsdecode(p)))
    except Exception:
        return ""


def install_guard(out_dir, perms):
    roots = [_norm(out_dir), _norm(tempfile.gettempdir())]
    WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

    def allowed(path):
        n = _norm(path)
        return any(n == r or n.startswith(r + os.sep) for r in roots) or (os.sep + "__pycache__" + os.sep) in n

    def hook(event, args):
        if event == "open":
            path, mode, flags = (list(args) + [None, None, None])[:3]
            if path is None or isinstance(path, int):
                return
            wr = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & WRITE_FLAGS)
            if wr and not allowed(path):
                raise PermissionError(f"plugin may write only into its job folder - refused: {path}")
        elif event in ("os.remove", "os.rmdir", "os.mkdir", "shutil.rmtree", "os.truncate"):
            if args and not isinstance(args[0], int) and not allowed(args[0]):
                raise PermissionError(f"plugin may change files only in its job folder - refused {event} {args[0]}")
        elif event in ("os.rename", "os.replace", "shutil.move", "shutil.copyfile"):
            if len(args) > 1 and not allowed(args[1]):
                raise PermissionError(f"plugin may write only into its job folder - refused {event} -> {args[1]}")
        elif event.startswith("socket.") and event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
            if "internet" not in perms:
                raise PermissionError("plugin has no 'internet' permission")
        elif event in ("subprocess.Popen", "os.system", "os.startfile", "os.posix_spawn") or event.startswith(("os.exec", "os.spawn")):
            if "run_programs" not in perms:
                raise PermissionError("plugin has no 'run_programs' permission")
        elif event == "import":
            mod = args[0] if args else ""
            if isinstance(mod, str) and (mod == "cozy.core" or mod.startswith("cozy.core.") or mod.startswith("cozy.plugins.loader")):
                raise ImportError("plugins use the public API (cozy.public), not the engine internals")

    sys.addaudithook(hook)


def main():
    folder, entry, inp, out_dir, perms = sys.argv[1:6]
    perms = set(p for p in perms.split(",") if p)
    with open(inp, encoding="utf-8") as f:
        job = json.load(f)
    # import what the plugin may need BEFORE the guard (library caches), then lock down
    import numpy  # noqa: F401
    from .. import public
    install_guard(out_dir, perms)
    sys.path.insert(0, folder)
    mod_name, _, fn_name = entry.partition(":")
    import importlib
    mod = importlib.import_module(mod_name)
    ctx = public.PluginContext(job["inputs"], out_dir, job.get("caller", "?"), job.get("plugin", "?"), _emit)
    result = getattr(mod, fn_name)(ctx)
    _emit(result=result)


if __name__ == "__main__":
    main()
