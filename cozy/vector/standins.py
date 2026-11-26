"""The numbers the engine still STANDS IN FOR - a value Joe has not measured at the machine.

A stand-in can feed a cut or a safety decision (will the holder hit, the folding-leaf clearance, the
dovetail-bit geometry). This registry names each one, where it lives and what Joe measures to replace it,
so no check can rely on a stand-in SILENTLY (backlog card T19). Guard only; nothing applied to a shared
repo. It does NOT make the values measured - the numbers stay stand-ins until Joe measures them.
"""
STANDINS = {
    "rotary_collet_nut": dict(
        where="cozy/vector/rotary3d.py:29", value=0.69, unit="in",
        stands_for="the ER20 collet-nut radius used by the rotary holder/reach check",
        measure="caliper the collet nut (a measured one read 1.336 in across)"),
    "sim_holder_nut_dia": dict(
        where="cozy/cam_more_api.py:748", value=1.378, unit="in",
        stands_for="the collet-nut diameter in cam_machine_sim",
        measure="caliper the collet nut (Joe measured 1.336 in on one)"),
    "sim_holder_stick_extra": dict(
        where="cozy/cam_more_api.py:748", value=0.25, unit="in",
        stands_for="the shank showing above the flute in the sim's stick-out",
        measure="measure each bit's stick-out as Joe chucks it"),
    "sim_holder_clamp_height": dict(
        where="cozy/cam_more_api.py:748", value=1.0, unit="in",
        stands_for="the toe-clamp height in cam_machine_sim",
        measure="measure the actual toe clamp as it sits on the spoilboard"),
    "sim_holder_screw_height": dict(
        where="cozy/cam_more_api.py:748", value=0.15, unit="in",
        stands_for="the screw-head height in cam_machine_sim",
        measure="measure the actual screw head above the work"),
    "leaf_nose_min": dict(
        where="cozy/vector/tilted_leaf.py:55", value=0.75, unit="in",
        stands_for="how low the collet nut goes above the bed top on the folding leaf",
        measure="jog Z to its bottom limit and measure the nut face above the bed top"),
    "leaf_gantry_z": dict(
        where="cozy/vector/tilted_leaf.py:57", value=5.5, unit="in",
        stands_for="the gantry beam / Z carriage underside above the bed top",
        measure="measure the gantry underside above the bed top"),
    "leaf_hinge_x": dict(
        where="cozy/vector/tilted_leaf.py:46", value=33.8125, unit="in",
        stands_for="the folding-leaf hinge axis position",
        measure="measure from the left fence to the knuckle centre"),
    "leaf_nut_r": dict(
        where="cozy/vector/tilted_leaf.py:58", value=0.69, unit="in",
        stands_for="the ER20 collet-nut radius in the leaf model",
        measure="caliper the collet nut"),
    "dovetail_bit_t10": dict(
        where="cozy/vector/dovetails.py:24-27 (also cozy/vector/bits.py:38)",
        value="1/2 dia, 14 deg, 1/2 cut", unit="in/deg",
        stands_for="the T10 dovetail bit (Amana 45804) geometry",
        measure="measure the dovetail bit's tip diameter, included angle and cut length"),
}


def note(*keys):
    """warning lines for the named stand-ins (or all of them) - a caller surfaces these so a result that
    relied on a stand-in is never a silent clean pass."""
    ks = keys or tuple(STANDINS)
    out = []
    for k in ks:
        e = STANDINS.get(k)
        if e:
            out.append("using a stand-in, not a measured value: %s = %s %s (%s) - Joe measures: %s"
                       % (e["stands_for"], e["value"], e["unit"], e["where"], e["measure"]))
    return out
