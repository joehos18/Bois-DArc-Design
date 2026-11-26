"""Inches and fractions everywhere (plan 3l-2): type 1-3/4, 15/16, 10.375 or 12 mm; cut lists show 1/64; CAM uses decimals."""
import math
import re

IDC_CHECKLIST_LINE = "REMINDER: Follow the IDC Woodcraft CNC Operations Checklist before every run."


def parse(text):
    """'1-3/4' -> 1.75, '15/16' -> 0.9375, '10.375' -> 10.375, '3/4 in' -> 0.75, '12 mm' -> 0.47244..., '1 1/2' -> 1.5. Floats pass through."""
    if isinstance(text, (int, float)):
        return float(text)
    s = str(text).strip().lower().replace('"', " in")
    mm = s.endswith("mm")
    s = re.sub(r"\s*(mm|in|inch|inches)$", "", s).strip()
    m = re.fullmatch(r"(-)?(?:(\d+)[- ])?(\d+)/(\d+)", s)
    if m:
        v = (int(m.group(2) or 0)) + int(m.group(3)) / int(m.group(4))
        v = -v if m.group(1) else v
    else:
        try:
            v = float(s)
        except ValueError:
            raise ValueError(f"{text!r} is not a size (try 1-3/4, 15/16, 10.375 or 12 mm)")
    return v / 25.4 if mm else v


def frac(v, den=64):
    """inches -> shop fraction to the nearest 1/64 ('1-3/4', '15/16', '0')"""
    neg = v < 0
    n = round(abs(v) * den)
    whole, rem = divmod(n, den)
    if rem == 0:
        s = f"{whole}"
    else:
        g = math.gcd(rem, den)
        s = f"{whole}-{rem // g}/{den // g}" if whole else f"{rem // g}/{den // g}"
    return "-" + s if neg and n else s


def shop_frac(v, den=64):
    """inches -> space-separated shop fraction ('3/4', '1 1/2', '17 7/8', '0')"""
    return frac(v, den).replace("-", " ", 1) if (v >= 0 and "-" in frac(v, den)) else (
        "-" + frac(abs(v), den).replace("-", " ", 1) if v < 0 and round(abs(v) * den) else frac(v, den)
    )


def frac_in(v, den=64):
    """inches -> shop fraction with unit ('3/4 in', '1 1/2 in', '17 7/8 in')"""
    return f"{shop_frac(v, den)} in"
