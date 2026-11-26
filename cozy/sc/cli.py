"""Run solidcraft-cli headless (no console window). Our fork's release build first; the portable 0.15.0 copy second."""
import json
import os
import subprocess

FORK = r"/path/to/workspace\Claude\cozycad-sc\target\release\solidcraft-cli.exe"     # Rowan: the build being worked on
INSTALLED = r"/path/to/workspace\Tools\cozycad-sc\solidcraft-cli.exe"                   # every machine: the lockstep copy
PORTABLE = r"/path/to/workspace\Tools\solidcraft\0.15.0\solidcraft-0.15.0-windows-x64-portable\solidcraft-cli.exe"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def find():
    env = os.environ.get("COZY_SOLIDCRAFT_CLI")
    if env and os.path.exists(env):
        return env
    # the INSTALLED one: what passed the full suite and runs on every machine. The fork's build is whatever a session last
    # compiled (10-23: an untested branch's build sat in the fork's release folder) - it is used only when named (COZY_SOLIDCRAFT_CLI)
    # or when nothing is installed
    for p in (INSTALLED, FORK, PORTABLE):
        if p and os.path.exists(p):
            return p
    raise FileNotFoundError("solidcraft-cli not found (build the fork: cargo build --release in cozycad-sc)")


def run(args, cwd=None, timeout=600):
    r = subprocess.run([find(), *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"solidcraft-cli {' '.join(args[:2])} failed ({r.returncode}): {(r.stderr or r.stdout)[-2000:]}")
    return r


def run_script(script_path, save=None, results=None, cwd=None):
    args = ["run", script_path, "--quiet"]
    if save:
        args += ["--save", save]
    if results:
        args += ["--results", "--json-out", results]
    return run(args, cwd=cwd or os.path.dirname(os.path.abspath(script_path)))


def evaluate(design_path, out_json):
    """SolidCraft's own numbers for a design: parameter values, every body's bbox + volume (mm), sketch dof, timeline errors."""
    run(["eval", design_path, "--json-out", out_json], cwd=os.path.dirname(os.path.abspath(design_path)))
    with open(out_json, encoding="utf-8") as f:
        return json.load(f)
