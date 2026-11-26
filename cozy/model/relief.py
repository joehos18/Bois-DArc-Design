"""Relief heightmaps: 16-bit PNG in, numbers 0..1 out (1 = the highest point of the carving). Rows of a CAM grid run BOTTOM-UP
(row 0 = the bottom edge of the carving), the same as designs/welsh_dresser/cam/door_panels_cam.py.
Inside the FreeCAD GUI (no OpenCV there) the display path falls back to Pillow; CAM always uses the OpenCV recipe in the engine."""
import os

import numpy as np

# The Welsh door recipe records this path. That carvings folder is not on every machine.
# A byte-identical copy ships with the engine (tests/common.py).
SHOP_DOOR_MAP = r"/path/to/workspace\Claude\designs\welsh_dresser\carvings\hi3d\WD_door_hm16.png"


def shipped_door_map():
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests", "data", "WD_door_hm16.png"))


def locate(path):
    """The file a recipe named. A missing Welsh door map uses the copy that ships with the engine. Any other missing file stays missing."""
    if not path or os.path.exists(path):
        return path
    if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(SHOP_DOOR_MAP)):
        shipped = shipped_door_map()
        if os.path.exists(shipped):
            return shipped
    return path


def load_map(path):
    try:
        import cv2
        h = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    except ImportError:
        from PIL import Image
        h = np.array(Image.open(path))
    if h is None:
        raise FileNotFoundError(path)
    if h.ndim == 3:
        h = h[..., 0]
    scale = 65535.0 if h.dtype == np.uint16 or (h.dtype == np.int32 and h.max() > 255) else 255.0
    return h.astype(np.float64) / scale


def resample(h, nx, ny):
    """coarse display grid, bottom-up rows"""
    try:
        import cv2
        g = cv2.resize(h, (nx, ny), interpolation=cv2.INTER_AREA)
    except ImportError:
        from PIL import Image
        g = np.array(Image.fromarray(h.astype(np.float32), mode="F").resize((nx, ny), Image.BOX))
    return g[::-1]


def cam_grid(h, nx, ny, smooth=0.8):
    """the CAM grid (door_panels_cam recipe): area resize to nx x ny cells, gaussian 0.8 cell, bottom-up rows"""
    import cv2
    from scipy import ndimage as ndi
    return ndi.gaussian_filter(cv2.resize(h, (nx, ny), interpolation=cv2.INTER_AREA), smooth)[::-1]
