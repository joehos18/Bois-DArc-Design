"""Plan scale and dimension text (Plans -> Trim, Joe 10-20).

A contractor's plan says its scale in the title block ("SCALE: 1/4" = 1'-0"") and repeats real sizes in its dimension strings
("12'-6""). We read both: the title block gives the scale as drawn, the dimensions prove it on THIS print (a plan printed "fit to
page" no longer matches its title block - then the dimensions win and the answer says so)."""
import math
import re

_FRAC = r"(?:\d+\s*-\s*\d+/\d+|\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"


def _num(s):
    """'3/4' -> 0.75, '1-1/2' / '1 1/2' -> 1.5, '12' -> 12.0"""
    s = s.strip()
    m = re.fullmatch(r"(\d+)\s*[- ]\s*(\d+)/(\d+)", s)
    if m:
        return int(m.group(1)) + int(m.group(2)) / int(m.group(3))
    m = re.fullmatch(r"(\d+)/(\d+)", s)
    if m:
        return int(m.group(1)) / max(int(m.group(2)), 1)
    return float(s)


_Q = "[\"”″']"          # inch marks as plans print them (straight, curly, double prime)


def feet_inches(text, loose=False):
    """a dimension string -> inches, or None: 12'-6", 12' - 6 1/2", 12'6", 3'-0", 8', 36", 2'-11 3/4", 14'-0 1/2"; a plain number is NOT
    a dimension (door tags, room numbers)"""
    t = str(text).strip()
    if loose:                                     # OCR: inch marks read as * or a replacement character, the foot mark dropped
        t = re.sub("[*�°]", '"', t)
        m = re.fullmatch(r"(\d{1,2})\s*[-–]\s*(\d{1,2})\s*\"?", t)
        if m and int(m.group(2)) < 12:
            return int(m.group(1)) * 12.0 + int(m.group(2))
    t = t.replace("′", "'").replace("’", "'").replace("”", '"').replace("″", '"').replace("''", '"')
    m = re.fullmatch(r"(\d+)\s*'\s*(?:-?\s*(" + _FRAC + r")\s*\"?)?", t)
    if m:
        ft = int(m.group(1))
        inch = _num(m.group(2)) if m.group(2) else 0.0
        if inch >= 12:
            return None
        return ft * 12.0 + inch
    m = re.fullmatch(r"(" + _FRAC + r")\s*\"", t)
    if m:
        return _num(m.group(1))
    return None


def show(inches, den=16):
    """inches -> 12'-6 1/2" the way plans print it"""
    neg = inches < 0
    n = round(abs(inches) * den)
    ft, rem = divmod(n, 12 * den)
    whole, frac = divmod(rem, den)
    s = f"{ft}'-{whole}"
    if frac:
        g = math.gcd(frac, den)
        s += f" {frac // g}/{den // g}"
    return ("-" if neg else "") + s + '"'


def title_scale(texts):
    """the scale the title block states -> (real inches per paper inch, the text) or (None, None).
    1/4" = 1'-0" -> 48; 1/8"=1' -> 96; 3/16" = 1'-0" -> 64; 1" = 10' -> 120; 1:50 -> 50 (metric ratio)"""
    for t in texts:
        s = t["text"].replace("”", '"').replace("″", '"').replace("′", "'").replace("’", "'")
        m = re.search(r"(" + _FRAC + r")\s*\"\s*=\s*(\d+)\s*'\s*(?:-?\s*(\d+)\s*\"?)?", s)
        if m:
            paper = _num(m.group(1))
            real = int(m.group(2)) * 12.0 + (float(m.group(3)) if m.group(3) else 0.0)
            if paper > 0 and real > 0:
                return real / paper, t["text"].strip()
        m = re.search(r"(?:scale|SCALE)\s*:?\s*1\s*:\s*(\d+)", s)
        if m and int(m.group(1)) > 1:
            return float(m.group(1)), t["text"].strip()
    return None, None


def parse_scale(text):
    """Joe's typed scale: '1/4', '1/4" = 1'', '48', '1:50' -> real per paper"""
    s = str(text).strip()
    f, _ = title_scale([{"text": s}])
    if f:
        return f
    m = re.fullmatch(r"1\s*:\s*(\d+(?:\.\d+)?)", s)
    if m:
        return float(m.group(1))
    m = re.fullmatch(r"(" + _FRAC + r")\s*\"?", s)
    if m:
        v = _num(m.group(1))
        return 12.0 / v if v < 3 else v                    # "1/4" = quarter inch per foot; "48" = the factor itself
    raise ValueError(f"scale {text!r}: type 1/4 (for 1/4\" = 1'-0\"), 1/8, 3/16, 48 or 1:50")


def dimension_ratios(texts, segments):
    """every printed dimension matched to its dimension line: the line parallel to the text, under / over it, the text inside its span ->
    real / drawn. segments = [(x0, y0, x1, y1)] in sheet units; texts in the same units. Returns [(ratio, value, text)]"""
    out = []
    if not segments:
        return out
    S = [tuple(map(float, s)) for s in segments]
    for t in texts:
        v = feet_inches(t["text"], loose=t.get("ocr", False))
        if v is None or v < 12:
            continue
        ang = math.radians(t.get("angle", 0.0))
        ux, uy = math.cos(ang), math.sin(ang)
        h = max(t.get("h", 0.1), 1e-6)
        best = None
        for x0, y0, x1, y1 in S:
            dx, dy = x1 - x0, y1 - y0
            L = math.hypot(dx, dy)
            if L < 4 * h:
                continue
            if abs(abs(dx * ux + dy * uy) / L - 1.0) > 0.002:          # parallel to the text
                continue
            sx, sy = dx / L, dy / L
            px, py = t["x"] - x0, t["y"] - y0
            along = px * sx + py * sy
            if along < 0.15 * L or along > 0.85 * L:                     # the text sits inside the line's span
                continue
            off = abs(px * -sy + py * sx)
            if off > 2.5 * h:
                continue
            if best is None or off < best[0]:
                best = (off, L)
        if best:
            out.append((v / best[1], v, t["text"].strip()))
    return out


def agree(ratios, tol=0.02):
    """the biggest group of ratios within tol of each other -> (median, count, total) or (None, 0, n)"""
    if not ratios:
        return None, 0, 0
    rs = sorted(r for r, _, _ in ratios)
    best = (0, 0)
    for i in range(len(rs)):
        j = i
        while j + 1 < len(rs) and rs[j + 1] <= rs[i] * (1 + tol):
            j += 1
        if j - i + 1 > best[1] - best[0]:
            best = (i, j + 1)
    grp = rs[best[0]:best[1]]
    med = grp[len(grp) // 2] if len(grp) % 2 else 0.5 * (grp[len(grp) // 2 - 1] + grp[len(grp) // 2])
    return med, len(grp), len(rs)


def find_scale(texts, segments, given=None):
    """-> dict(factor, how, title, title_factor, dims_factor, dims_agree, dims_total, warning)"""
    tf, tt = title_scale(texts)
    ratios = dimension_ratios(texts, segments)
    df, n, total = agree(ratios)
    r = dict(title=tt, title_factor=tf, dims_factor=df, dims_agree=n, dims_total=total, warning=None)
    if given:
        r.update(factor=float(given), how="typed by Joe")
        return r
    if df and n >= 2 and (n >= 0.5 * total or n >= 4):
        if tf and abs(df / tf - 1) <= 0.03:
            r.update(factor=tf, how=f"title block {tt!r}, proved by {n} of {total} printed dimensions")
        else:
            r.update(factor=df, how=f"{n} of {total} printed dimensions agree")
            if tf:
                r["warning"] = (f"the title block says {tt!r} but the printed dimensions measure 1 : {df:.1f} - this print is not to its "
                                "stated scale (printed to fit?); the dimensions are used")
        return r
    if tf:
        r.update(factor=tf, how=f"title block {tt!r}" + (" (no printed dimension could prove it)" if not n else
                                                           f" ({n} of {total} dimensions agree only)"))
        return r
    if df:
        r.update(factor=df, how=f"only {n} printed dimension(s) - check it", warning="scale from too few dimensions: type the scale in Fixes")
        return r
    r.update(factor=None, how="no scale found", warning="no scale: type it in Fixes (scale 1/4)")
    return r
