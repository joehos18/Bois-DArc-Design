"""REVIT IMPORT (Bois D'Arc Design BIM, 10-20, Joe: "There are now open source capabilities that will take the place of Revit"): an
architect's .rvt becomes a building without Revit.

    .rvt  --rvt-rs (Apache-2.0, clean-room reader, `pip install rvt`)-->  IFC4  --cozy/bim/ifc.py (standard IFC)-->  the building

rvt-rs reads Revit 2023 - 2025 projects (2015 - 2022, 2026 and 2027 experimental): walls, floors, doors, windows, stairs, rooms,
levels - exact where it decodes the bytes, the element's bounding box where it does not, most parameters not read, hip / gable roofs
not decoded. Every import carries rvt's own DIAGNOSTICS (what it approximated or left out) so Joe knows what to check against the
drawings; when a file cannot be read the answer says to ask the architect for an IFC export instead (Revit: File > Export > IFC)."""
import json
import os

ASK_FOR_IFC = ("ask the architect for an IFC export instead (in Revit: File > Export > IFC, IFC4 Reference View) and open that "
               "with Open IFC")
SUPPORTED = range(2023, 2026)            # rvt-rs 0.6.1: typed elements + geometry measured on real projects
EXPERIMENTAL = set(range(2015, 2023)) | {2026, 2027}
MODES = ("geometry", "typed-no-geometry", "scaffold")

# rvt's unsupported-feature keys in shop words
FEATURES = {
    "revit_compound_assemblies_and_walltype_widths": "wall build-ups (the layers of each wall type) - widths come from the shapes; check "
                                                     "the wall types",
    "opening_index_to_ifc_openingelement_host_join": "which wall each door / window sits in was matched by position - check the openings",
    "schema_field_wall_instances": "some wall instance fields were not decoded",
    "partial_revit_element_parameters": "most Revit parameters (fire rating, marks, comments ...) were not read",
}


def _short(s, n=240):
    s = str(s)
    return s if len(s) <= n else s[:n - 3] + "..."


def report_lines(rep):
    """the diagnostics as lines a woodworker reads: what came in, how sure, what to check"""
    out = [f"Revit {rep.get('revit_version') or '?'} file read by rvt-rs {rep.get('rvt')} ({rep.get('mode')} mode)"
           + (" - EXPERIMENTAL for this release: check every wall" if rep.get("experimental") else "")]
    c = rep.get("by_ifc_type") or {}
    if c:
        out.append("came in: " + ", ".join(f"{n} {k.replace('IFC', '').lower()}" for k, n in sorted(c.items())))
    conf = rep.get("confidence") or {}
    cov = rep.get("coverage") or {}
    if conf:
        out.append(f"confidence {conf.get('score')} ({conf.get('level')}); geometry for {round(100 * (cov.get('geometry_element_fraction') or 0))} % "
                   f"of what came in")
    for f in rep.get("unsupported_features") or []:
        out.append("approximated / omitted: " + FEATURES.get(f, f.replace("_", " ")))
    if rep.get("skipped"):
        out.append(f"left out: {len(rep['skipped'])} element(s) - " + _short(", ".join(map(str, rep["skipped"][:12]))))
    if rep.get("missing_streams"):
        out.append("file note: streams not in this file - " + ", ".join(rep["missing_streams"][:6]))
    for w in rep.get("warnings") or []:
        out.append("rvt note: " + _short(w))
    out.append("roofs: rvt-rs does not decode hip / gable roofs - add the roof (BIM > Roof) from the drawings")
    return out


def convert(path, ifc_path):
    """.rvt -> IFC4 file + rvt's diagnostics (a dict); ValueError (with what to do) when it cannot be read"""
    try:
        import rvt
    except ImportError as e:                                        # pragma: no cover - installed on all three machines
        raise ValueError(f"the Revit reader (rvt-rs) is not installed here: py -m pip install rvt ({e})")
    if not os.path.isfile(path):
        raise ValueError(f"no Revit file at {path}")
    if os.path.splitext(path)[1].lower() not in (".rvt", ".rfa", ".rte", ".rft"):
        raise ValueError(f"{os.path.basename(path)}: not a Revit file (.rvt)")
    try:
        f = rvt.RevitFile(path)
    except (OSError, ValueError) as e:
        raise ValueError(f"{os.path.basename(path)}: rvt-rs cannot open it ({_short(e, 160)}) - {ASK_FOR_IFC}")
    ver = f.version
    if os.path.splitext(path)[1].lower() != ".rvt":
        raise ValueError(f"{os.path.basename(path)} is a Revit family / template, not a project - open the project .rvt")
    if ver is None or (ver not in SUPPORTED and ver not in EXPERIMENTAL):
        raise ValueError(f"{os.path.basename(path)}: Revit {ver or 'release unknown'} - rvt-rs reads 2015 - 2027 projects; {ASK_FOR_IFC}")
    missing = list(f.missing_required_streams() or [])         # a note, not a refusal: real 2024 projects lack PartAtom and export fine
    text, used, why = None, None, []
    for mode in MODES:
        try:
            text, used = f.write_ifc(mode=mode), mode
            break
        except ValueError as e:
            why.append(f"{mode}: {_short(e, 120)}")
    if text is None:
        raise ValueError(f"{os.path.basename(path)}: rvt-rs could not export it ({'; '.join(why)}) - {ASK_FOR_IFC}")
    with open(ifc_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    d = f.export_diagnostics()
    ex = d.get("exported") or {}
    rep = dict(rvt=getattr(rvt, "__version__", "?"), revit_version=ver, build=(d.get("input") or {}).get("build"), mode=used,
               experimental=ver in EXPERIMENTAL, ifc=ifc_path, by_ifc_type=ex.get("by_ifc_type") or {},
               storeys=ex.get("storey_names") or [], unsupported_features=d.get("unsupported_features") or [],
               skipped=d.get("skipped") or [], warnings=d.get("warnings") or [], confidence=d.get("confidence") or {},
               coverage=d.get("source_coverage") or {}, modes_refused=why, missing_streams=missing)
    with open(os.path.splitext(ifc_path)[0] + " rvt diagnostics.json", "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1, default=str)
    return rep


def open_revit(path, ifc_path):
    """.rvt -> the building (model.py dict) with b["revit_import"] = the report and its lines"""
    from . import ifc as IFC
    rep = convert(path, ifc_path)
    b = IFC.open(ifc_path, use_cozy_psets=False)
    rep["lines"] = report_lines(rep)
    b["revit_import"] = {k: v for k, v in rep.items() if k != "warnings"} | {"warnings": [_short(w, 400) for w in rep["warnings"]]}
    return b
