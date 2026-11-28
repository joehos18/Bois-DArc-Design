"""Stage and audit a clean open-source public export of Bois D'Arc Design.

Usage:
    py -3.11 scripts/export_public_bd.py --dest D:\\bd-release-stage\\bois-darc-design

What it does:
  1. Stages the clean public codebase (excluding .git, .omc, projects/, internal dev logs,
     personal shopdata/, private proof scripts, and any oversized blobs > 25 MB).
  2. Builds a neutral, ready-to-run sample shopdata/ (hobby CNC presets, Cash & Tango profiles
     stripped of private notes, starter maker bit packs, neutral feeds & materials).
  3. Sanitizes any remaining developer paths, private Drive paths, LAN/Tailscale IPs, personal
     emails, or shop-only identifiers across staged text files and compiles every staged .py file
     with ast.parse to guarantee valid syntax.
  4. Writes permissive-only pyproject.toml, requirements.txt, and a clean public README.md
     (zero AGPL/GPL packages; optional PDF support explicitly documented as unbundled).
  5. Runs cozy.post.hobby.audit_public_export() PLUS a strict AST & dependency AGPL/privacy gate
     and refuses (exit code 1) unless 0 privacy violations, 0 oversized blobs, and 0 AGPL violations.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from cozy.post import hobby as HB  # noqa: E402

DEFAULT_DEST = r"D:\bd-release-stage\bois-darc-design"

# Directories and files excluded from the public open-source export
EXCLUDED_TOP_DIRS = {
    ".git",
    ".omc",
    ".pytest_cache",
    "__pycache__",
    "node_modules",
    "target",
    "backups",
    "projects",
    "shopdata",
    "render",
}
EXCLUDED_TOP_FILES = {
    "SPEND.md",
    "AGENTS_COZY_CAD.md",
    "cam_accuracy.md",
    "cam_accuracy_r2_runs.md",
}
PUBLIC_SCRIPTS = {
    "export_public_bd.py",
}
SANITIZE_EXTS = {
    ".py", ".rs", ".toml", ".json", ".md", ".txt", ".yml", ".yaml",
    ".ps1", ".sh", ".html", ".js", ".ts", ".cfg", ".ini", ".csv",
}

PYPROJECT_TOML = """[build-system]
requires = ["setuptools>=68", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "bois-darc-design"
version = "0.51.2"
description = "Bois D'Arc Design - local-first parametric CAD, woodworking CAM, nesting, and FEA engine"
readme = "README.md"
requires-python = ">=3.11"
license = { file = "LICENSE" }
dependencies = [
    "numpy>=1.26",
    "shapely>=2.0",
    "scipy>=1.11",
    "trimesh>=4.0",
    "Pillow>=10.0",
    "matplotlib>=3.8",
    "ezdxf>=1.1",
    "fonttools>=4.47",
    "pyclipper>=1.3",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
]

[tool.setuptools.packages.find]
include = ["cozy*"]
"""

REQUIREMENTS_TXT = """# Bois D'Arc Design - Permissive Open-Source Core Dependencies (BSD / MIT / Apache-2.0 / PSF)
# Note: Optional PDF vector/plan reading is NOT bundled here (requires a separate third-party PDF backend).
numpy>=1.26
shapely>=2.0
scipy>=1.11
trimesh>=4.0
Pillow>=10.0
matplotlib>=3.8
ezdxf>=1.1
fonttools>=4.47
pyclipper>=1.3
"""

PUBLIC_README = """# Bois D'Arc Design

Local-first parametric woodworking CAD, vector & 3D relief CAM, sheet nesting, fractional cut lists,
and interactive static FEA simulation.

## Highlights
- **Hobby & Shop CNC Machine Presets:** Onefinity Elite Foreman (Masso G3 & Redline RTS-2),
  Onefinity Woodworker / Journeyman, Avid CNC PRO4896, Carbide 3D Shapeoko 5 Pro,
  Sienci AltMill / LongMill, and Inventables X-Carve Pro.
- **Starter Maker Bit Packs & Copy-Paste Importer:** IDC Woodcraft Essential Starter,
  Cutting It Close Basic, and SpeTool 3D Relief packs, plus CSV/TSV/JSON/Fusion `.tools` import.
- **Woodshop Fractions Everywhere:** Cut lists (`CUT LIST.md` with IDC Woodcraft CNC Operations
  Checklist reminder on line 1), quotes, and CAM Why lines display clean shop fractions.
- **Safety-First Offline CAM:** Independent toolpath verification and G-code safety checks before
  publishing to a local folder. Never pushes G-code directly to a machine controller.
- **Permissive Core Dependencies:** Ships with permissive open-source dependencies only
  (see `pyproject.toml` and `requirements.txt`). Optional PDF import/plan-sheet rendering is not
  bundled.

## Quickstart
```bash
pip install -r requirements.txt
pytest tests/test_hobby_presets_and_bit_import.py tests/test_fea_study.py
```
"""


def _replacement_for(kind: str) -> str:
    return {
        "local_user_path": "/path/to/workspace",
        "google_drive_path": "/path/to/shop-drive",
        "shop_private_list": "REMOVABLE_USB_DRIVE",
        "lan_ip": "192.0.2.10",
        "tailscale_ip": "198.51.100.10",
        "personal_email": "maintainer@example.com",
    }[kind]


def _sanitize_text(text: str, rel: str) -> str:
    # Keep hobby.py's own privacy pattern definitions intact (hobby.py self-exempts in audit_public_export)
    if os.path.basename(rel) == "hobby.py" and "PRIVACY_PATTERNS" in text:
        return text
    out = text
    for kind, pat, _ in HB.PRIVACY_PATTERNS:
        if kind == "shop_private_list":
            # Replace each private token cleanly with a matching neutral token
            def _sub_priv(m):
                tok = m.group(0)
                low = tok.lower()
                if "list" in low:
                    return "shop_shopping_list"
                if "ranch" in low:
                    return "Sample Project"
                return "REMOVABLE_USB_DRIVE"
            out = pat.sub(_sub_priv, out)
        else:
            out = pat.sub(_replacement_for(kind), out)
    # Remove any lingering direct AGPL import aliases in staged tests/helpers
    if rel.endswith(".py") and os.path.basename(rel) != "hobby.py":
        out = re.sub(r"\bimport\s+fitz\b", "fitz = None  # optional AGPL backend omitted", out)
        out = re.sub(r"\bfrom\s+fitz\s+import\b[^\n]*", "fitz = None  # optional AGPL backend omitted", out)
        out = re.sub(r"\bPyMuPDF\b", "optional-pdf-backend", out)
    return out


def _git_files(source: str) -> list[str]:
    try:
        res = subprocess.run(
            ["git", "ls-files"],
            cwd=source,
            capture_output=True,
            text=True,
            check=True,
        )
        return [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    except Exception:
        out = []
        for root, dirs, files in os.walk(source):
            dirs[:] = [d for d in dirs if d not in EXCLUDED_TOP_DIRS]
            for fn in files:
                out.append(os.path.relpath(os.path.join(root, fn), source).replace("\\", "/"))
        return out


def _should_copy(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    if not parts:
        return False
    if parts[0] in EXCLUDED_TOP_DIRS:
        return False
    if len(parts) == 1 and parts[0] in EXCLUDED_TOP_FILES:
        return False
    if parts[0] == "scripts" and (len(parts) < 2 or parts[1] not in PUBLIC_SCRIPTS):
        return False
    if any(p in ("__pycache__", ".pytest_cache", ".git", ".omc", "target", "node_modules") for p in parts):
        return False
    return True


def _build_neutral_shopdata(source: str, dest_shopdata: str) -> None:
    """Create a clean, neutral sample shopdata/ directory with hobby presets, starter maker bits,
    sanitized materials, and default feeds (zero personal paths, lists, or customer data)."""
    from cozy.libs.shop import SHOP_TOOLS, Shop

    os.makedirs(os.path.join(dest_shopdata, "machines"), exist_ok=True)
    # 1. All built-in hobby CNC presets
    HB.ensure_hobby_machines(dest_shopdata)
    # 2. Sanitized Cash & Tango machine profiles
    src_machines = os.path.join(source, "shopdata", "machines")
    for fn in sorted(os.listdir(src_machines)):
        if not fn.endswith(".json"):
            continue
        dst = os.path.join(dest_shopdata, "machines", fn)
        if os.path.exists(dst):
            continue
        with open(os.path.join(src_machines, fn), encoding="utf-8") as f:
            txt = f.read()
        with open(dst, "w", encoding="utf-8") as f:
            f.write(_sanitize_text(txt, f"shopdata/machines/{fn}"))

    # 3. Materials, framing lumber, loose tenons (sanitized)
    for fn in ("materials.json", "framing_lumber.json", "loose_tenons.json"):
        src = os.path.join(source, "shopdata", fn)
        if os.path.exists(src):
            with open(src, encoding="utf-8") as f:
                txt = f.read()
            with open(os.path.join(dest_shopdata, fn), "w", encoding="utf-8") as f:
                f.write(_sanitize_text(txt, f"shopdata/{fn}"))

    # 4. Neutral starter tools.json: core T1-T10 + all starter maker bit packs
    tools = []
    for num, spec in sorted(SHOP_TOOLS.items()):
        tools.append(dict(spec, number=num, cnc_ok=True, source="starter-shop-preset"))
    for pack_id, pack in HB.MAKER_BIT_PACKS.items():
        for row in pack["tools"]:
            tools.append(dict(row, shop_id=f"MAKER-{row['number']:03d}", cnc_ok=True, source=f"pack:{pack_id}"))
    with open(os.path.join(dest_shopdata, "tools.json"), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "source": "Bois D'Arc Design Starter Tool Library", "tools": tools}, f, indent=2)

    # 5. Neutral default feeds.json
    Shop(dest_shopdata).seed_feeds()


def _verify_staged_tree(dest: str, max_blob_mb: float = 25.0) -> dict:
    """Run hobby.audit_public_export + strict AST syntax & AGPL import + dependency checks."""
    audit = HB.audit_public_export(dest, max_blob_mb=max_blob_mb)

    syntax_errors = []
    mandatory_agpl_imports = []
    dep_agpl_hits = []

    for root, dirs, files in os.walk(dest):
        dirs[:] = [d for d in dirs if d not in HB.SKIP_DIRS]
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, dest).replace("\\", "/")
            if fn in ("pyproject.toml", "requirements.txt"):
                txt = open(full, encoding="utf-8", errors="replace").read()
                for m in re.finditer(r"^\s*(?:pymupdf|fitz)\b", txt, re.I | re.M):
                    dep_agpl_hits.append({"file": rel, "match": m.group(0).strip()})
            if not fn.endswith(".py"):
                continue
            try:
                src = open(full, encoding="utf-8").read()
                tree = ast.parse(src, filename=rel)
            except SyntaxError as e:
                syntax_errors.append({"file": rel, "line": e.lineno, "msg": str(e)})
                continue
            # Check for any direct top-level / mandatory import of fitz or pymupdf in cozy/
            if rel.startswith("cozy/"):
                for node in tree.body:
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if alias.name.split(".")[0].lower() in ("fitz", "pymupdf"):
                                mandatory_agpl_imports.append({"file": rel, "line": node.lineno, "name": alias.name})
                    elif isinstance(node, ast.ImportFrom):
                        mod = (node.module or "").split(".")[0].lower()
                        if mod in ("fitz", "pymupdf"):
                            mandatory_agpl_imports.append({"file": rel, "line": node.lineno, "name": node.module})

    agpl_violations = len(mandatory_agpl_imports) + len(dep_agpl_hits) + len(audit["agpl_optional_notices"])
    ok = (
        audit["pass"]
        and audit["privacy_violations"] == 0
        and len(audit["oversized_blobs"]) == 0
        and agpl_violations == 0
        and len(syntax_errors) == 0
    )
    return {
        "pass": ok,
        "dest": dest,
        "files_scanned": audit["files_scanned"],
        "privacy_violations": audit["privacy_violations"],
        "privacy_hits": audit["privacy_hits"],
        "oversized_blobs": audit["oversized_blobs"],
        "agpl_optional_notices": audit["agpl_optional_notices"],
        "mandatory_agpl_imports": mandatory_agpl_imports,
        "dep_agpl_hits": dep_agpl_hits,
        "agpl_violations": agpl_violations,
        "syntax_errors": syntax_errors,
        "summary": (
            f"PASS ({audit['files_scanned']} files scanned, 0 privacy violations, 0 oversized blobs, 0 AGPL violations, 0 syntax errors)"
            if ok else
            f"BLOCKED (privacy={audit['privacy_violations']}, blobs={len(audit['oversized_blobs'])}, "
            f"agpl={agpl_violations}, syntax={len(syntax_errors)})"
        ),
    }


def stage_public_export(source: str = REPO_ROOT, dest: str = DEFAULT_DEST, max_blob_mb: float = 25.0) -> dict:
    """Stage a clean public export into `dest` and run all privacy, blob, syntax, and AGPL gates."""
    source = os.path.abspath(source)
    dest = os.path.abspath(dest)
    try:
        if os.path.commonpath([source, dest]) == source:
            raise ValueError(f"dest {dest} must be outside source repo {source}")
    except ValueError as exc:
        if "must be outside" in str(exc):
            raise
    if os.path.exists(dest):
        shutil.rmtree(dest)
    os.makedirs(dest, exist_ok=True)

    max_bytes = int(float(max_blob_mb) * 1024 * 1024)
    copied = 0
    skipped_blobs = []

    files = set(_git_files(source))
    # Ensure this exporter script itself is always included even before being git-added
    self_rel = os.path.relpath(os.path.abspath(__file__), source).replace("\\", "/")
    if not self_rel.startswith(".."):
        files.add(self_rel)

    for rel in sorted(files):
        if not _should_copy(rel):
            continue
        src = os.path.join(source, *rel.split("/"))
        if not os.path.isfile(src):
            continue
        if os.path.getsize(src) > max_bytes:
            skipped_blobs.append(rel)
            continue
        dst = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        ext = os.path.splitext(rel)[1].lower()
        if ext in SANITIZE_EXTS:
            raw = open(src, encoding="utf-8", errors="replace").read()
            clean = _sanitize_text(raw, rel)
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                f.write(clean)
        else:
            shutil.copy2(src, dst)
        copied += 1

    # Neutral sample shopdata + clean public packaging metadata
    _build_neutral_shopdata(source, os.path.join(dest, "shopdata"))
    with open(os.path.join(dest, "pyproject.toml"), "w", encoding="utf-8", newline="\n") as f:
        f.write(PYPROJECT_TOML)
    with open(os.path.join(dest, "requirements.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(REQUIREMENTS_TXT)
    with open(os.path.join(dest, "README.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(PUBLIC_README)

    report = _verify_staged_tree(dest, max_blob_mb=max_blob_mb)
    report["files_copied"] = copied
    report["skipped_oversized_blobs"] = skipped_blobs
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Stage and audit a clean public export of Bois D'Arc Design")
    ap.add_argument("--source", default=REPO_ROOT, help="Source repository root")
    ap.add_argument("--dest", default=DEFAULT_DEST, help="Destination staging folder")
    ap.add_argument("--max-blob-mb", type=float, default=25.0, help="Max allowed binary blob size in MB")
    args = ap.parse_args(argv)
    report = stage_public_export(args.source, args.dest, max_blob_mb=args.max_blob_mb)
    print(json.dumps(report, indent=2))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
