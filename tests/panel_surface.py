"""The dresser door panel surface exactly as designs/welsh_dresser/cam/door_panels_cam.py builds it (analytic raised field from
layout.json + the door try-1 carving) - the reference the Cozy model heightfield must match."""
import json
import cv2
import numpy as np
from scipy import ndimage as ndi

LAYOUT = r"/path/to/workspace\Claude\designs\welsh_dresser\layout.json"
from common import MAP  # noqa: E402  (the shop file, or its byte-identical test copy)


def dresser_panel_z(res=0.01):
    L = json.load(open(LAYOUT))
    pb = [q for q in L["parts"] if q["name"] == "door_1_panel"][0]["box"]; PX0, PZ0, PW, PH = pb[0], pb[2], pb[3], pb[5]
    fld = [o for o in L["ops"] if o["part"] == "door_1_panel" and o.get("why") == "raised field"][0]
    pk = [o for o in L["ops"] if o["part"] == "door_1_panel" and o.get("why", "").startswith("carving pocket")][0]["box"]
    RISE, BEV = fld["rise"], 0.875
    fx0, fz0 = fld["pts"][0][0] - PX0, fld["pts"][0][2] - PZ0; fx1, fz1 = fld["pts"][2][0] - PX0, fld["pts"][2][2] - PZ0
    nx, ny = int(round(PW / res)) + 1, int(round(PH / res)) + 1
    X, Y = np.meshgrid(np.arange(nx) * res, np.arange(ny) * res)
    dist = np.minimum.reduce([X - fx0, fx1 - X, Y - fz0, fz1 - Y])
    z = np.where(dist <= 0, -RISE, np.where(dist >= BEV, 0.0, -RISE + RISE * dist / BEV))
    cw, ch = pk[3], pk[5]; cx0, cz0 = pk[0] - PX0, pk[2] - PZ0
    h = cv2.imread(MAP, cv2.IMREAD_UNCHANGED).astype(np.float64) / 65535.0
    cnx, cny = int(round(cw / res)), int(round(ch / res))
    c = ndi.gaussian_filter(cv2.resize(h, (cnx, cny), interpolation=cv2.INTER_AREA), 0.8)[::-1]
    ix0, iy0 = int(round(cx0 / res)), int(round(cz0 / res))
    z[iy0:iy0 + cny, ix0:ix0 + cnx] = np.minimum(z[iy0:iy0 + cny, ix0:ix0 + cnx], -RISE + RISE * c)
    return np.minimum(z, 0.0), (PW, PH)
