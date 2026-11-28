# Bois D'Arc Design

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
