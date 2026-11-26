"""Picture loading and image-to-heightmap conversion."""

import math
from pathlib import Path

import numpy as np
from PIL import Image


def _dpi(value):
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            result = (float(value), float(value))
        else:
            result = (float(value[0]), float(value[1]))
        if all(math.isfinite(v) and v > 0 for v in result):
            return result
    except (TypeError, ValueError, IndexError):
        pass
    return None


def _float_grayscale(array):
    array = np.asarray(array, dtype=np.float64)
    if array.ndim == 3:
        if array.shape[2] >= 3:
            array = (
                array[..., 0] * 0.299
                + array[..., 1] * 0.587
                + array[..., 2] * 0.114
            )
        elif array.shape[2] == 1:
            array = array[..., 0]
        else:
            raise ValueError("unsupported image channel count")
    if array.ndim != 2:
        raise ValueError("expected a 2D image or an RGB image")
    if not np.isfinite(array).all():
        raise ValueError("image contains non-finite brightness values")
    return np.clip(array, 0.0, 1.0)


def _read_exr(path):
    """OpenCV reads EXR only when OPENCV_IO_ENABLE_OPENEXR is set BEFORE cv2 is imported; if cv2 is already loaded without it, read the
    file in a short hidden child process that sets it first"""
    import os
    import subprocess
    import sys
    import tempfile
    os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")
    try:
        import cv2
        a = cv2.imread(os.fspath(path), cv2.IMREAD_UNCHANGED)
        if a is not None:
            return np.asarray(a, np.float32)
    except Exception:
        pass
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "exr.npy")
        code = ("import os,sys; os.environ['OPENCV_IO_ENABLE_OPENEXR']='1'; import cv2, numpy as np; "
                "a=cv2.imread(sys.argv[1], cv2.IMREAD_UNCHANGED); assert a is not None, 'unreadable'; np.save(sys.argv[2], a.astype(np.float32))")
        r = subprocess.run([sys.executable, "-c", code, os.fspath(path), out], capture_output=True, text=True, timeout=120,
                           creationflags=0x08000000)
        if r.returncode != 0:
            raise ValueError(r.stderr.strip()[-300:])
        return np.load(out)


def read_picture(path):
    """Return RGB uint8 or normalized floating-point grayscale.

    Floating-point sources use normalized brightness: values outside 0..1
    are clipped. Integer grayscale modes I and I;16 use the 16-bit scale.
    """
    path = Path(path)
    with path.open("rb") as stream:
        header = stream.read(16)

    is_heif = (
        path.suffix.lower() in {".heic", ".heif"}
        or header[4:8] == b"ftyp"
    )
    if is_heif:
        import pillow_heif

        pillow_heif.register_heif_opener()

    if path.suffix.lower() == ".exr" or header.startswith(b"\x76\x2f\x31\x01"):
        try:
            source = _read_exr(path)                    # float32, full precision (imageio gave 8-bit with a frame axis - Rowan 10-18)
            bits = source.dtype.itemsize * 8
            array = _float_grayscale(source)
        except Exception as exc:
            raise ValueError(
                f"Cannot read EXR '{path}': imageio needs an available "
                f"EXR-capable backend. Details: {exc}"
            ) from exc
        return {
            "width_px": array.shape[1],
            "height_px": array.shape[0],
            "mode": "F",
            "bits": bits,
            "array": array,
            "dpi": None,
        }

    with Image.open(path) as picture:
        picture.seek(0)
        picture.load()
        mode = picture.mode
        dpi = _dpi(picture.info.get("dpi"))
        high_precision = mode.startswith("I;16") or mode in {"I", "F"}
        if high_precision:
            source = np.asarray(picture)
            if mode == "F":
                bits = source.dtype.itemsize * 8
                array = _float_grayscale(source)
            else:
                # Pillow versions may expose 16-bit PNG as mode I.
                bits = 16 if mode.startswith("I;16") or picture.format == "PNG" else 32
                array = _float_grayscale(source.astype(np.float64) / 65535.0)
        else:
            bits = 8
            array = np.asarray(picture.convert("RGB"), dtype=np.uint8).copy()
        width, height = picture.size

    return {
        "width_px": width,
        "height_px": height,
        "mode": mode,
        "bits": bits,
        "array": array,
        "dpi": dpi,
    }


def picture_to_heightmap(path, width_in, depth_in, invert=False, res_in=None):
    """Convert brightness to heights, with row zero at the picture's bottom.

    Width and height describe the pixel footprint. Rounding to whole pixels
    can make the sampled footprint differ by at most half a cell per axis.
    """
    width_in = float(width_in)
    depth_in = float(depth_in)
    if not math.isfinite(width_in) or width_in <= 0:
        raise ValueError("width_in must be finite and positive")
    if not math.isfinite(depth_in) or depth_in < 0:
        raise ValueError("depth_in must be finite and nonnegative")

    picture = read_picture(path)
    source = picture["array"]
    if source.ndim == 3:
        brightness = _float_grayscale(source.astype(np.float64) / 255.0)
    else:
        brightness = source.astype(np.float64)

    height_in = width_in * picture["height_px"] / picture["width_px"]
    if res_in is None:
        res_in = width_in / picture["width_px"]
    res_in = float(res_in)
    if not math.isfinite(res_in) or res_in <= 0:
        raise ValueError("res_in must be finite and positive")

    width_px = max(1, int(math.floor(width_in / res_in + 0.5)))
    height_px = max(1, int(math.floor(height_in / res_in + 0.5)))
    if brightness.shape != (height_px, width_px):
        image = Image.fromarray(brightness.astype(np.float32))
        image = image.resize(
            (width_px, height_px), resample=Image.Resampling.BILINEAR
        )
        brightness = np.asarray(image, dtype=np.float64)

    brightness = np.clip(brightness, 0.0, 1.0)
    if invert:
        brightness = 1.0 - brightness
    z = np.flipud(brightness).copy() * depth_in

    return {
        "z": z,
        "res_in": res_in,
        "width_in": width_in,
        "height_in": height_in,
        "depth_in": depth_in,
    }
