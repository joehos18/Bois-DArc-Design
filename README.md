<p align="center">
  <img src="branding/bois_darc_icon_256.png" alt="Bois D'Arc Design Logo" width="160" />
</p>

# Bois D'Arc Design (`v0.47.1`)

**100% Free & Open-Source Woodworking CAD & CAM Engine by Our Cozy Shop.**

Named after Osage orange (*bois d'arc*) — the toughest native hardwood in North America — **Bois D'Arc Design** is built for real woodworkers who want subscription-free, offline-first CNC software that speaks in woodshop fractions, respects real router bits, and audits every toolpath before G-code ever touches wood.

---

## Key Capabilities

- **2D & 2.5D Toolpaths:** Profiles with verified tabs and ramps (with automatic not-cut-free tab guard), pockets, helical MFT dog-hole bores, peck drilling, 30°/60°/90° V-carving with flat clearance, flat and 3-setup curved V-inlays, ogee mouldings, dadoes, halftones, and photo V-carves.
- **20 Verified 3D Carving & Relief Strategies:** Full 3D roughing (`zlevel`, `pocket3d`, `adaptive3d`), 15 finishing strategies (`parallel`, `contour`, `horizontal`, `flat`, `scallop`, `pencil`, `spiral`, `radial`, `morphed_spiral`, `steep_shallow`, `corner`, `project`, `ramp`, `morph`, `blend`), `profile3d`, and classic `relief` — all torture-tested (`40/40 PASS`) on `5/8 in` reliefs in `1 in` stock with solid backing wood protection (`>= 3/8 in` solid wood preserved).
- **True Woodworking Joinery:** Frame-and-panel doors, through / half-blind / sliding dovetails, mortise & tenon, loose tenon / Domino & twin-dowel pairs, and vertical workstation setups.
- **Square-Stock 4th-Axis Rotary & 4-Sided Turn:** Built for real square blanks with automatic corner-swing clearance checks, `1/2 in` corner-rounding passes first, real-surface barley twists, ball-nose fluted columns, and both rotary and flat-bed 4-Sided Turn workflows.
- **Multi-Sheet Nesting, Cut Lists & Shop Quotes:** Machine-aware sheet nesting (`47 1/2 × 47 1/2 in` Masso / `49 × 49 3/8 in` Redline and hobby beds), fractional `CUT LIST.md` generation (opening with the IDC Woodcraft CNC Operations Checklist reminder), and general woodworking job quotes in hours/minutes and fractional 18-hour shop days.
- **3D Static FEA Simulation:** Built-in C3D10 tetrahedral finite-element beam & part deflection/stress analysis verified to within `2%` of Euler-Bernoulli beam theory.
- **9 CNC Machine Presets + Maker Bit Importer:**
  - Onefinity Elite Foreman Gen 1 (**Masso G3**, `.nc`) and Gen 2 (**Redline RTS-2**, `.ngc` with Redline controller safety gate)
  - Onefinity Woodworker & Journeyman BB, Avid CNC PRO4896 EX, Carbide 3D Shapeoko 5 Pro, Sienci AltMill Mk2 & LongMill Mk2, Inventables X-Carve Pro 4x4
  - Starter maker bit packs (IDC Woodcraft Essential Starter, Cutting It Close Basic, SpeTool 3D Relief) plus CSV/TSV/JSON/Fusion `.tools` import.
- **Dual-Audit Offline Safety Gate:** Every program goes through independent toolpath + material simulation verification before publishing to a local folder. Bois D'Arc Design **never** sends G-code directly to a CNC controller — always run an air pass first, then pine.

---

## Quickstart

Requires **Python 3.11+**.

```bash
git clone https://github.com/joehos18/Bois-DArc-Design.git
cd Bois-DArc-Design
pip install -r requirements.txt
pytest tests/test_hobby_presets_and_bit_import.py tests/test_fea_study.py tests/test_wood_cutlist.py tests/test_m3_nest.py
```

Run the full 20-strategy × 2-machine (40-run) 3D carving torture test:

```bash
python scripts/torture_test_3d.py
```

---

## License & Dependencies

- **License:** [Apache License 2.0](LICENSE) — 100% free and open source.
- **Permissive Dependencies Only:** All core dependencies in `pyproject.toml` and `requirements.txt` are permissive open-source licenses. Optional PDF vector/sheet helpers requiring `PyMuPDF` (`AGPL-3.0`) are **not** bundled and are strictly opt-in at runtime.
- **Desktop GUI Note:** The companion Rust desktop window (`SolidCraft v0.47` fork) uses upstream UI/theme crates governed by SolidCraft's separate Brand and Interface Licence (`LICENSE-BRAND`) and is kept out of this public Apache-2.0 repository.

---

Built in the woodshop by **Joe Hoskins** at **Our Cozy Shop**.
