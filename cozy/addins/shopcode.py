"""SHOP CODE (group B, 10-20): a QR code or a Code 128 barcode as cut geometry, for part labels ("LJ01-57", a job name, a URL).

  qr        the module grid from segno (BSD-3-Clause, already on every machine - our use is the matrix only); the dark modules are
            merged into a few outlines (touching squares become one shape) so a V-bit or a flat bit cuts them as pockets
  code128   our own Code 128 encoder (code set B for text, C for runs of digits), checksum, quiet zones: bars as rectangles

Carving rule (checked here, not left to CozyCheck): a pocket's inside corners take the bit's radius, so a flat bit needs modules at
least 2 x its diameter; a V-carve leaves sharp corners at the top, so 1/8 in modules carve with the T25 90 deg V (1/16 deep).
Dark = cut: paint or wax the face first, carve, sand back - the cut modules stay dark (or fill them with epoxy)."""
import numpy as np

# Code 128 bar / space widths, values 0 .. 106 (106 = STOP, 7 elements). Every symbol is 11 modules wide (STOP 13).
C128 = ("212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 123122 123221 "
        "223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 232121 111323 131123 131321 "
        "112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 "
        "311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 "
        "122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 "
        "214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112").split()
START_B, START_C, CODE_B, CODE_C, STOP = 104, 105, 100, 99, 106


def code128_values(data):
    """data -> the symbol values (start, data, checksum, stop): set C for 4+ digits in a row (two digits per symbol), set B otherwise"""
    s = str(data)
    if not s:
        raise ValueError("nothing to encode")
    bad = sorted({c for c in s if not 32 <= ord(c) <= 126})
    if bad:
        raise ValueError(f"Code 128 B takes printable ASCII only - not {bad}")
    vals, i, cur = [], 0, None
    while i < len(s):
        run = 0
        while i + run < len(s) and s[i + run].isdigit():
            run += 1
        if run >= 4 or (cur == "C" and run >= 2):
            take = run - (run % 2)
            if cur != "C":
                vals.append(START_C if cur is None else CODE_C)
                cur = "C"
            vals += [int(s[i + k:i + k + 2]) for k in range(0, take, 2)]
            i += take
            continue
        if cur != "B":
            vals.append(START_B if cur is None else CODE_B)
            cur = "B"
        vals.append(ord(s[i]) - 32)
        i += 1
    check = (vals[0] + sum(k * v for k, v in enumerate(vals[1:], 1))) % 103
    return vals + [check, STOP]


def code128_bars(data, quiet=10):
    """-> (bars [(start module, width modules)], total modules incl. both quiet zones)"""
    x, bars = quiet, []
    for v in code128_values(data):
        for k, w in enumerate(C128[v]):
            if k % 2 == 0:
                bars.append((x, int(w)))
            x += int(w)
    return bars, x + quiet


def qr_matrix(data, ecc="M", border=4):
    """-> the module grid (rows top to bottom, True = dark) with its quiet zone, and the version"""
    import segno
    if ecc.upper() not in "LMQH" or len(ecc) != 1:
        raise ValueError("ecc: L, M, Q or H")
    q = segno.make_qr(str(data), error=ecc.lower(), boost_error=False)
    m = np.array([[bool(c) for c in row] for row in q.matrix_iter(scale=1, border=border)], bool)
    return m, q.version


def matrix(kind, data, ecc="M"):
    """the code as a grid of modules, rows top to bottom (QR) - or one row (Code 128: 1 = bar) - with quiet zones"""
    if kind == "qr":
        m, ver = qr_matrix(data, ecc)
        return dict(kind=kind, rows=[[int(c) for c in r] for r in m], version=ver, size=m.shape[1])
    if kind == "code128":
        bars, n = code128_bars(data)
        row = [0] * n
        for x, w in bars:
            row[x:x + w] = [1] * w
        return dict(kind=kind, rows=[row], symbols=len(code128_values(data)), size=n)
    raise ValueError("kind: qr or code128")


def vectors(kind, data, x=0.0, y=0.0, module=0.125, ecc="M", bar_height=None):
    """the dark parts as closed vectors in inches, front-left corner of the quiet zone at (x, y). QR: merged dark modules (holes kept
    as their own outlines, so the pocket leaves the light islands). Code 128: one rectangle per bar, `bar_height` tall (default 15
    modules or 1/2 in, whichever is more)."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    from ..vector import geom as G
    m = float(module)
    if m <= 0:
        raise ValueError("module must be > 0")
    if kind == "qr":
        grid, ver = qr_matrix(data, ecc)
        n = grid.shape[0]
        sq = [box(x + c * m, y + (n - 1 - r) * m, x + (c + 1) * m, y + (n - r) * m) for r, c in zip(*np.nonzero(grid))]
        shape = unary_union(sq).buffer(1e-9, join_style="mitre").buffer(-1e-9, join_style="mitre")
        out = []
        for p in G.polys(shape):
            for ring in [p.exterior, *p.interiors]:
                pts = np.round(np.asarray(G.simplify(np.asarray(ring.coords)[:-1], 1e-7)), 6).tolist()
                out.append(dict(closed=True, pts=pts))
        return dict(vectors=out, w=round(n * m, 4), h=round(n * m, 4), version=ver, modules=n, dark=int(grid.sum()))
    if kind == "code128":
        bars, n = code128_bars(data)
        hh = float(bar_height) if bar_height else max(15 * m, 0.5)
        out = [dict(closed=True, pts=[[x + s * m, y], [x + (s + w) * m, y], [x + (s + w) * m, y + hh], [x + s * m, y + hh]]) for s, w in bars]
        return dict(vectors=out, w=round(n * m, 4), h=round(hh, 4), modules=n, bars=len(bars))
    raise ValueError("kind: qr or code128")


def check_bit(module, how, bit_dia, v_max_width=None):
    """refuse a code the bit can't carve readably"""
    if how == "pocket" and module < 2.0 * bit_dia - 1e-9:
        raise ValueError(f"a {module} in module pocketed with a {bit_dia} in bit rounds every corner away - modules at least "
                         f"{2 * bit_dia} in, or carve it with the V-bit (op=vcarve)")
    if how == "vcarve" and v_max_width is not None and module > v_max_width + 1e-9:
        raise ValueError(f"a {module} in module is wider than the V-bit cuts ({v_max_width} in) - smaller modules, or op=pocket")


def raster(kind, data, px_per_module=8, ecc="M"):
    """a picture of the code (white paper, black modules) - what a phone sees; used by the tests and the proof to read it back"""
    md = matrix(kind, data, ecc)
    a = np.array(md["rows"], np.uint8)
    if kind == "code128":
        a = np.repeat(a, 40, axis=0)
        a = np.pad(a, ((10, 10), (0, 0)))
    img = np.where(a > 0, 0, 255).astype(np.uint8)
    return np.kron(img, np.ones((px_per_module, px_per_module), np.uint8))


def read_back(img):
    """decode a picture -> the text, or None: zxing-cpp (Apache-2.0, a reader we did not write, so it proves our encoder) when it is
    installed, else OpenCV's QR detector (QR only)"""
    try:
        import zxingcpp
        hits = zxingcpp.read_barcodes(img)
        return hits[0].text if hits else None
    except ImportError:
        import cv2
        txt, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
        return txt or None
