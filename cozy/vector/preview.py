"""VCarve-style preview of a vector job: the blank on the bed, every object's vectors, and the toolpaths the helper would cut (colour per
bit, rapids dotted), so Joe sees the job before anything is generated. Read-only: writes one PNG into the document's preview folder."""
import os

import numpy as np

from . import bits as B
from . import workspace as W

COLORS = ["#d0402a", "#2a6ad0", "#2a9a3a", "#a03ad0", "#d08a2a", "#333333"]


def picture(cozy, doc, toolpaths=True, planner=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    pl = (planner or W.plan)(cozy, doc)
    fig, ax = plt.subplots(figsize=(11, 8))
    legend = []
    for s in pl["setups"]:
        x0, y0, x1, y1, T = s["stock"]
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc="#ecd3a8", ec="#8a6a3a", lw=1.2))
        for k in s.get("keepouts", []):
            if k["type"] == "circle":
                ax.add_patch(plt.Circle((k["x"], k["y"]), k["r"], fc="none", ec="#888", ls="--", lw=0.8))
        for i, p in enumerate(s["programs"]):
            for v in p["vectors"]:
                a = np.asarray(v["pts"])
                if v.get("closed"):
                    a = np.vstack([a, a[:1]])
                ax.plot(a[:, 0], a[:, 1], color="#222", lw=0.6)
            if not toolpaths:
                continue
            segs, _ = W.build(p, s)
            c = COLORS[i % len(COLORS)]
            last = None
            for sg in segs:
                P = np.asarray(sg["pts"])
                if last is not None:
                    ax.plot([last[0], P[0, 0]], [last[1], P[0, 1]], color=c, lw=0.4, ls=":")
                ax.plot(P[:, 0], P[:, 1], color=c, lw=0.7)
                last = P[-1]
            legend.append(plt.Line2D([0], [0], color=c, label=f"{p['label']}: T{p['tool']} {B.bit(p['tool'])['label']}"))
    ax.set_aspect("equal")
    ax.set_title(f"{pl['name']} - preview (G54: X0 Y0 = front-left fence corner)", fontsize=10)
    if legend:
        ax.legend(handles=legend, loc="upper right", fontsize=7)
    path = cozy.store.p(doc, "preview", "preview.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)
    return dict(picture=path)
