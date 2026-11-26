"""The collet-nut (holder) profile for a machine - Cash measured vs an unmeasured stand-in.

The ER20 collet nut that holds the bit is what must clear the wood above the flute: the rotary reach /
holder shadow and the machine simulation all judge against its size. Until now that size was a stand-in
(1.378 in across, 0.69 in radius - "ER20 35 mm", never measured on Joe's machine). Joe measured the ER20
collet nut on Cash (the OneFinity Elite Foreman + Masso G3) at 1.336 in across (radius 0.668 in) on 11-13.

This module is the single place a machine's nut size comes from, so a cut or safety decision can always
tell whether the number is measured or a stand-in:
  * a machine RECORD that carries a measured holder -> that measured number, marked measured;
  * any other machine (no measured holder - e.g. a Tango blank) -> the 1.378 in stand-in, FLAGGED as one.

Read-only: nothing here changes how a part is cut. It exists so the "will the holder hit" checks stop
silently using an assumed nut on a machine nobody measured.
"""
import math

STANDIN_NUT_DIA = 1.378    # in - the old tilted-leaf default ("ER20 35 mm", never measured)
STANDIN_NUT_R = 0.69       # in - its radius (the code used 0.69)
CASH_MACHINE_ID = "onefinity_elite_foreman_masso_g3"
CASH_NUT_DIA = 1.336       # in - Joe measured 11-13 (ER20 collet nut across)
CASH_NUT_R = 0.668         # in - half of 1.336

STANDIN_SOURCE = "stand-in (ER20 35 mm assumed; this machine's nut was never measured)"
CASH_SOURCE = "Joe measured 11-13: ER20 collet nut 1.336 in across"


def machine_holder(mach):
    """The collet-nut numbers for a machine RECORD (as shop.machine() returns) or None.

    Returns dict(nut_dia, nut_r, measured, standin, source): the measured value when the record carries one,
    else the stand-in with standin=True. None (no machine) -> the flagged stand-in.
    """
    h = (mach or {}).get("holder") or {}
    dia = h.get("collet_nut_dia_in")
    if dia:
        dia = float(dia)
        meas = bool(h.get("measured", True))
        return dict(nut_dia=dia, nut_r=dia / 2.0, measured=meas, standin=not meas,
                    source=h.get("source") or "machine record")
    return dict(nut_dia=STANDIN_NUT_DIA, nut_r=STANDIN_NUT_R, measured=False, standin=True,
                source=STANDIN_SOURCE)


def nut_dia(mach):
    return machine_holder(mach)["nut_dia"]


def nut_r(mach):
    return machine_holder(mach)["nut_r"]