# Changelog

## v0.47.1 — 2026-11-26

First public open-source release of **Bois D'Arc Design** (`Apache-2.0`).

### Safety & CAM Verification
- **Through-cut not-cut-free tab guard:** Refuses flat/body profile cut-outs and door panel cut-outs whose tabs run together or fail to cut through, propagating the exact refusal reason into door summaries, `READ FIRST.md`, and publish errors.
- **Rotary keep-out guard:** Rotary jobs (`run_rotary` / `rotary3d`) now fail the audit when toolpaths intersect clamp or screw-head keep-outs.
- **Large-relief CozyCheck chaining:** Subsequent relief passes verify against the prior pass's real remaining wood (`after_wood.npz`) instead of an uncut blank.
- **Two-sided check RED naming:** `mfg_two_sided_check` reports both the failing program ID and its specific failure reason.
- **20-Strategy 3D Carving Torture Test (`40/40 PASS` on Masso `.nc` & Redline `.ngc`):**
  - Fixed `horizontal` and `flat` steep-foot gouge (`0.0000 in` gouge).
  - Fixed `morph` and `blend` guide-curve swept ribbon zone (`0.0%` uncut).
  - Fixed `profile3d` finish pass audit region (`0.0000 in` gouge).
  - Fixed classic `relief` tapered-ball (`T8`/`T9`) step-down plunge protection on deep `5/8 in` reliefs while preserving single-pass behavior on shallow areas.
- **4-Sided Turn (Rotary + Flat-Bed):** Both rotary 4-Sided Turn (with square-blank corner-swing clearance checks) and flat-bed 4-Sided Turn supported side by side; narrow `2 in` square flat-bed blanks now auto-select `T29` and pass GREEN out of the box.

### Woodworking UX, Joinery, Nesting, FEA & Quotes
- **Machine-envelope nesting:** Nesting limits now follow the active machine's real bed (`47 1/2 × 47 1/2 in` Cash, `49 × 49 3/8 in` Tango, and hobby machine profiles) instead of a fixed `45 1/2 in` cap; fixed `Refresh: objects` on nested Manufacture tabs.
- **Default New Door:** Rail Tenons hold-down placement and vertical-leaf `g54_at` travel checks fixed so default New Door generates 100% GREEN.
- **General `cozy.quote`:** Works across non-door cabinets, shelves, benches, nested jobs, and vector jobs with human-readable hours/minutes and fractional 18-hour shop days.
- **Woodshop fractions & IDC checklist:** `CUT LIST.md` opens on line 1 with the IDC Woodcraft CNC Operations Checklist reminder; Cut Lists and CAM `Why` lines format dimensions in woodworking fractions.
- **3D C3D10 FEA study:** Fixed pin end-support boundary condition (sag and stress within `2%` of beam theory across coarse, normal, and fine meshes).
- **Hobby CNC presets & maker bit importer:** 7 hobby CNC machine profiles, 3 starter maker bit packs, and hardened CSV/TSV/JSON/Fusion `.tools` import.
- **Clean open-source release gate:** Isolated optional `PyMuPDF` (`AGPL-3.0`) calls (0 mandatory AGPL imports) and verified `545` staged files with `0` privacy violations, `0` oversized blobs, and `0` AGPL violations.
