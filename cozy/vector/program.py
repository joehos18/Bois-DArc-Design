"""Segments -> a Masso program (the "Masso G3 (Our Cozy Shop)" post: header, body, trailer, word check).

Between segments: up to CLEAR (0.15 above the stock top) for a short hop, up to SAFE (0.75) for a long one; down fast to CLEAR, then a
G1 plunge at the plunge feed to the segment's first point. A segment may carry `link` (a short hop as G1 moves at that height - the
CAM knows the wood there) and `zair` (per point: a straight drop there is through air down to this height - cutting feed - and only
the rest goes at the plunge feed).
Straight lines only (G0/G1)."""
import numpy as np

from ..post.masso import MassoPost, comment  # noqa: F401  (MassoPost: callers import it from here)
from ..post.redline import post_for
from . import bits as B

SAFE = 0.75
CLEAR = 0.15
HOP = 2.0            # hops shorter than this stay at CLEAR


def body(segs, safe=SAFE, clear=CLEAR):
    out = []
    pos = None                                            # (x, y, z) after the last line
    f_cur = None

    def fmt(v):
        return f"{v:.4f}"
    for sg in segs:
        P = np.asarray(sg["pts"], float)
        if not len(P):
            continue
        x, y, z = P[0]
        if pos is None:
            out.append(f"G0 X{fmt(x)} Y{fmt(y)}")
            out.append(f"G0 Z{fmt(clear)}")
        else:
            near = np.hypot(x - pos[0], y - pos[1]) < 1e-6
            if near and abs(z - pos[2]) < 1e-6:
                pass                                       # continue where we are
            else:
                long_hop = np.hypot(x - pos[0], y - pos[1]) >= HOP
                up = safe if long_hop else clear
                lk = sg.get("link")
                if lk is not None and not near and lk < clear:
                    lk = max(lk, pos[2], z)
                    if lk > pos[2] + 5e-5:
                        out.append(f"G1 Z{fmt(lk)} F{sg['feed']:.0f}")
                        f_cur = sg["feed"]
                    out.append(f"G1 X{fmt(x)} Y{fmt(y)}" + (f" F{sg['feed']:.0f}" if f_cur != sg["feed"] else ""))
                    f_cur = sg["feed"]
                    pos = (x, y, lk)
                elif not near:
                    out.append(f"G0 Z{fmt(up)}")
                    out.append(f"G0 X{fmt(x)} Y{fmt(y)}")
                    out.append(f"G0 Z{fmt(clear)}")
                elif z > pos[2]:
                    out.append(f"G0 Z{fmt(clear)}")
        za = sg.get("zair")

        def drop(z0, z1, k):
            """a straight drop z0 -> z1 at point k: through the air at the cutting feed, into wood at the plunge feed"""
            nonlocal f_cur
            if za is not None and za[k] < z0 - 5e-5 and z1 < z0:
                zm = max(z1, za[k])
                out.append(f"G1 Z{fmt(zm)}" + (f" F{sg['feed']:.0f}" if f_cur != sg["feed"] else ""))
                f_cur = sg["feed"]
                if zm <= z1 + 5e-5:
                    return
            out.append(f"G1 Z{fmt(z1)}" + (f" F{sg['plunge']:.0f}" if f_cur != sg["plunge"] else ""))
            f_cur = sg["plunge"]
        if pos is None or not (np.hypot(x - pos[0], y - pos[1]) < 1e-6 and abs(z - pos[2]) < 1e-6):
            z0 = clear if pos is None or not np.hypot(x - pos[0], y - pos[1]) < 1e-6 else pos[2]
            if pos is None and z < -0.15 and not sg.get("air_entry"):
                # Step initial program entry down in safe <=0.15 in pecks so a corner fillet never causes a >0.20 in first-line plunge
                # (only into WOOD: a segment whose entry the CAM knows is air - `air_entry`, TASK_005 - goes straight down as before
                # 175d9da: the sliding dovetail's T10 pecked down through its own cleared approach pocket at -0.15 / -0.3)
                _zc = min(0.0, z0)
                while _zc - 0.15 > z + 5e-5:
                    _zc = round(_zc - 0.15, 4)
                    out.append(f"G1 Z{fmt(_zc)}" + (f" F{sg['plunge']:.0f}" if f_cur != sg["plunge"] else ""))
                    f_cur = sg["plunge"]
                out.append(f"G1 Z{fmt(z)}" + (f" F{sg['plunge']:.0f}" if f_cur != sg["plunge"] else ""))
                f_cur = sg["plunge"]
            else:
                drop(z0 if pos is not None else clear, z, 0)
        last = (x, y, z)
        opened = z                                         # deepest point already reached in this drill hole
        for k, q in enumerate(P[1:], 1):
            if abs(q[0] - last[0]) < 5e-5 and abs(q[1] - last[1]) < 5e-5 and q[2] < last[2] - 5e-5 and za is not None:
                drop(last[2], q[2], k)                     # a straight drop (a wall): air first, then wood
                last = tuple(q)
                opened = min(opened, last[2])
                continue
            if abs(q[0] - last[0]) < 5e-5 and abs(q[1] - last[1]) < 5e-5 and q[2] > last[2] + 5e-5 and za is not None:
                out.append(f"G0 Z{fmt(q[2])}")             # a straight lift off a wall: nothing to cut, rapid
                last = tuple(q)
                continue
            if abs(q[0] - last[0]) < 5e-5 and abs(q[1] - last[1]) < 5e-5 and abs(q[2] - last[2]) < 5e-5:
                continue
            words = []
            if abs(q[0] - last[0]) >= 5e-5:
                words.append(f"X{fmt(q[0])}")
            if abs(q[1] - last[1]) >= 5e-5:
                words.append(f"Y{fmt(q[1])}")
            if abs(q[2] - last[2]) >= 5e-5:
                words.append(f"Z{fmt(q[2])}")
            # a straight drop (pecks, tab ends) goes at the plunge feed; everything else at the cutting feed
            f = sg["plunge"] if (len(words) == 1 and words[0][0] == "Z" and q[2] < last[2]) else sg["feed"]
            # where the machine IS: only the axes a word was written for move (a change under 5e-5 is not written, so it must not
            # move `last` either - else many tiny steps on a long gentle slope drift; gadgets batch 2 found it 10-19)
            emitted = tuple(q[i] if abs(q[i] - last[i]) >= 5e-5 else last[i] for i in range(3))
            # A peck retracts to clear the chips, and that retract is never the last point. The
            # return down that same hole, stopping above the floor already cut, is a rapid too. The
            # last 0.02 into fresh wood stays a feed. A bore's last move is the climb out of the
            # finished hole: that one stays a feed so the flutes do not scrape the wall.
            same_xy = abs(q[0] - last[0]) < 5e-5 and abs(q[1] - last[1]) < 5e-5
            if sg.get("drill") and same_xy and k < len(P) - 1 and (
                    q[2] > last[2] + 0.05 or (q[2] < last[2] - 5e-5 and q[2] > opened + 1e-4)):
                out.append("G0 " + " ".join(words))
                last = emitted
                continue
            if f != f_cur:
                words.append(f"F{f:.0f}")
                f_cur = f
            out.append("G1 " + " ".join(words))
            last = emitted
            opened = min(opened, last[2])
        pos = last
    out.append(f"G0 Z{fmt(safe)}")
    return out


def write(path, segs, job, name, title, tool, area, datum, setup, runs, machine=None, safe=SAFE, clear=CLEAR):
    """safe / clear: raised for a job carved to a probed surface (the board may stand above Z0).
    machine: the machine profile (Shop().machine(...)) - Tango's (Redline, .ngc) gets the Tango post, anything else Cash's Masso post"""
    post = post_for(machine)
    lines = post.header(job, name, title, area, int(tool), B.header_tool(tool), datum, setup, runs, safe=safe)
    lines += body(segs, safe, clear)
    lines += post.trailer(safe=safe)
    bad = post.check(lines)
    if bad:
        raise RuntimeError(f"{name}: the post check refused it: {bad[:5]}")
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return dict(file=path, lines=len(lines))


def note(text):
    return comment(text)
