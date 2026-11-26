"""The BIM proof house (10-20): one room 12' x 14' (outside of the framing), 2x6 walls at 16 o.c. on a 2x10 floor, a 3'-0" x 6'-8"
door in the front wall, a 2'-6" x 3'-0" window over the vanity in the back wall, a 6/12 gable roof with 12 in overhangs, and the
vanity built in under the window. Tests and the proof scripts all build this same house."""
from . import model as M


def proof_house(name="BIM Proof House", builtins=True):
    b = M.new_building(name)
    M.add_rect_walls(b, 0, 0, "14'", "12'", "ext_2x6")          # W1 front (along x), W2 right, W3 back, W4 left
    M.add_floor(b, ftype="framed_2x10")
    M.add_opening(b, "W1", "door", at="3'", width="3'", height="6'-8\"", swing="in-left", oid="D1", name="Entry door")
    M.add_opening(b, "W3", "window", at="7'", width="2'-6\"", height="3'", sill="3'-6\"", oid="WN1", name="Vanity window")
    M.add_roof(b, "gable", pitch=6, overhang=12, rake=12, ridge="x", rtype="rafter_2x6")
    M.add_room(b, "Bath", seed=("7'", "6'"), finish="Painted drywall, pine trim")
    if builtins:
        from . import builtins as BI
        BI.add_builtin(b, "vanity", wall="W3", room="RM1", at="7'", w=36, h=34.5, d=21, bid="B1", name="Vanity")
    return b
