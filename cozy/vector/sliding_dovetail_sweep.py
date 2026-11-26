"""Continuous certificates for the stopped/tapered written sliding-dovetail NC.

No tessellation, heightfield or point sampling is used here.  A cone swept along
one NC line has affine support functions.  Convex support inequalities therefore
need only their interval endpoints; a union of separating-plane intervals proves
that an external tail pass never intersects the retained tail.  Finished boundary
coverage is certified by intervals on the exact generating centre lines.  Paths
outside this certifiable family are refused rather than accepted approximately.
"""
import math
import re
from dataclasses import dataclass

from . import bits as B
from .sim import read_nc

TOL = 0.0005
EPS = 1e-8
TAN = math.tan(math.radians(14.0))


@dataclass(frozen=True)
class AnalyticTarget:
    """The complete 3D intended removal, queried in (s,a,z) inches.

    Socket z is below its face. Tail z is above its shoulder (the shoulder is
    -depth in the end-up CAM frame). Rounded socket ends use exact ray/segment
    distances and conical radii; neither arcs nor draft are tessellated.
    """
    dv: dict

    def contains(self, s, a, z):
        v = self.dv
        d,S,L,T = (float(v[k]) for k in ('depth','start','L','taper'))
        if not (0 <= s <= L and -d <= z <= 0):
            return False
        m,q = T/(2*(L-S)),math.hypot(1,T/(2*(L-S)))
        if v['half'] == 'socket':
            c = (v['neck']-T)/2-(.25-d*TAN)*q
            rho = .25-(d+z)*TAN
            return _signed_distance(s,a,S,c,m,v['stopped']) <= rho
        a0,a1 = v['board']
        if not a0 <= a <= a1:
            return False
        h = (v['neck']-T)/2+m*(s-S)+(z+d)*TAN*q
        return s < S or abs(a) >= h

    def retains(self, s, a, z):
        v = self.dv
        if not (0 <= s <= v['L'] and z <= 0):
            return False
        if v['half'] == 'tail' and not v['board'][0] <= a <= v['board'][1]:
            return False
        return not self.contains(s,a,z)


def target(dv):
    """Return the analytic 3D new-variant target, independent of toolpath data."""
    return AnalyticTarget(dict(dv))


def insertion_check(socket, tail):
    """Exact final/partial insertion certificate for the normalized joint pair.

    Overlap widths are affine in s and insertion displacement delta.  For a
    nonnegative taper, their minimum clearance is attained at delta=0.  In the
    stopped end, convex distance attains its maximum at the tail section's
    vertices; height dependence is convex too, so its two height endpoints
    suffice.  These are analytic extrema, not sampled fit checks.
    """
    fails = []
    if socket.get('half') != 'socket' or tail.get('half') != 'tail':
        return dict(pass_=False,fails=['insertion requires socket and tail'],max_interference_in=None)
    for key in ('L','start','taper'):
        if abs(socket[key]-tail[key]) > 1e-6:
            fails.append(f'paired {key} dimensions disagree')
    if bool(socket['stopped']) != bool(tail['stopped']):
        fails.append('paired stopped ends disagree')
    S,L,T = (float(socket[k]) for k in ('start','L','taper'))
    if L <= S or T < 0:
        return dict(pass_=False,fails=fails+['invalid insertion run/taper'],max_interference_in=None)
    D,d = socket['depth'],tail['depth']
    fit = (socket['neck']-tail['neck'])/2
    floor = D-d
    if fit < -1e-7 or floor < -1e-7:
        fails.append('tail interferes with socket flanks or floor')
    if abs(floor-fit) > 2e-6:
        fails.append('floor clearance does not equal the designed fit')
    for v in (socket,tail):
        if 'fit' in v and abs(v['fit']-fit) > 2e-6:
            fails.append('paired geometry does not preserve its recorded fit')
    m,q = T/(2*(L-S)),math.hypot(1,T/(2*(L-S)))
    c = (socket['neck']-T)/2-(.25-D*TAN)*q
    worst = max(0.,d-D)
    for s in (S,L):
        for x in (0.,d):
            rho = .25-(D-x)*TAN
            h = (tail['neck']-tail['taper'])/2 + tail['taper']/(2*(tail['L']-tail['start']))*(s-tail['start'])+x*TAN*q
            for a in (-h,h):
                worst = max(worst,_signed_distance(s,a,S,c,m,socket['stopped'])-rho)
    if worst > 1e-6:
        fails.append(f'final insertion interferes by {worst:.8f} in')
    return dict(pass_=not fails,fails=fails,fit_in=fit,normal_fit_in=fit/q,
                floor_clearance_in=floor,max_interference_in=max(0.,worst),
                final_insertion=not fails,partial_insertion=not fails,
                method='affine clearance and convex analytic extrema')


def _interval(lo, hi, f0, f1, threshold=0.0):
    """Intersect [lo, hi] with affine f(t) <= threshold, without sampling."""
    d = f1 - f0
    if abs(d) < 1e-15:
        return (lo, hi) if f0 <= threshold else None
    t = (threshold - f0) / d
    lo, hi = (lo, min(hi, t)) if d > 0 else (max(lo, t), hi)
    return (lo, hi) if lo <= hi + EPS else None


def _covered(intervals, lo, hi, tol=EPS):
    end = lo
    for a, b in sorted(intervals):
        if b < end:
            continue
        if a > end + tol:
            return False
        end = max(end, b)
    return end >= hi - tol


def _point_segment(p, a, b, ray=False):
    dx, dy = b[0] - a[0], b[1] - a[1]
    v = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)
    v = max(0.0, v) if ray else max(0.0, min(1.0, v))
    return math.hypot(p[0] - a[0] - v * dx, p[1] - a[1] - v * dy)


def _signed_distance(s, a, S, c, m, stopped):
    """Signed support violation of the exact centre region, open back.

    Its boundary is two rays and (when stopped) one transverse line.  Outside
    a stopped corner this is Euclidean distance, using vertex/ray projection.
    Through joints have only flank protection planes: their two normalized
    affine supports are exact on the physical run, where width is nonnegative.
    """
    q = math.hypot(1.0, m)
    v = [(a - c - m * (s - S)) / q, (-a - c - m * (s - S)) / q]
    if stopped:
        v.append(S - s)
    if max(v) <= 0:
        return max(v)
    if not stopped:
        return max(v)
    p = (s, a)
    return min(_point_segment(p, (S, -c), (S, c)) if c > EPS else math.hypot(s - S, a),
               _point_segment(p, (S, c), (S + 1, c + m), True),
               _point_segment(p, (S, -c), (S + 1, -c - m), True))


def _read(path, dv):
    inch, absolute, tools = False, False, set()
    with open(path, encoding='ascii') as stream:
        for ln, raw in enumerate(stream, 1):
            code = re.sub(r'\([^)]*\)', '', raw).upper().strip()
            if not code:
                continue
            # Keep the supported grammar identical to the NC reader's numeric
            # grammar. Plus signs, exponents, expressions or separated axis
            # values must not become real moves that read_nc silently misses.
            tokens = re.findall(r'[GMTSFXYZPN]-?(?:\d+(?:\.\d*)?|\.\d+)',code)
            if ''.join(tokens) != re.sub(r'\s+','',code):
                raise ValueError(f'line {ln}: unsupported NC word or number syntax')
            if re.search(r'G0?[01](?=[A-Z])',code):
                raise ValueError(f'line {ln}: motion code must be separated from the following word')
            raw_g = re.findall(r'G(\d+(?:\.\d+)?)',code)
            if any('.' in v for v in raw_g):
                raise ValueError(f'line {ln}: unsupported NC modal command')
            if any(v not in {'0','00','1','01','4','04','17','20','28','54','90','91','94'} for v in raw_g):
                raise ValueError(f'line {ln}: unsupported NC modal command')
            if sum(int(v) in (0,1) for v in raw_g) > 1:
                raise ValueError(f'line {ln}: multiple motion modes in one NC block')
            words = {int(v) for v in raw_g}
            if words.difference({0,1,4,17,20,28,54,90,91,94}):
                raise ValueError(f'line {ln}: unsupported NC modal command')
            if 21 in words or (91 in words and 28 not in words) or words.intersection({52,53,92}):
                raise ValueError(f'line {ln}: sweep requires absolute inch work coordinates')
            axes = re.findall(r'([XYZ])-?(?:\d+(?:\.\d*)?|\.\d+)',code)
            if axes and 28 not in words and (words.difference({0,1}) or re.search(r'[SMT]\d',code)):
                raise ValueError(f'line {ln}: axis motion mixed with a nonmotion declaration')
            if 28 in words and (set(axes).difference({'Z'}) or words.difference({28,91})):
                raise ValueError(f'line {ln}: unsupported home move')
            m_codes = {int(v) for v in re.findall(r'M(\d+)',code)}
            if m_codes.difference({0,1,2,3,5,6,30}):
                raise ValueError(f'line {ln}: unsupported NC machine/subprogram command')
            if bool(re.search(r'T\d+',code)) != (6 in m_codes):
                raise ValueError(f'line {ln}: cutter selection and change must share one block')
            inch |= 20 in words
            absolute |= 90 in words
            if 28 in words:
                continue
            if axes and not (inch and absolute):
                raise ValueError(f'line {ln}: motion precedes absolute inch coordinate declaration')
            tools.update(int(v) for v in re.findall(r'\bT(\d+)\s*M0?6\b', code))
    if len(tools) != 1:
        raise ValueError('sweep requires exactly one declared cutter per written program')
    tool, moves = read_nc(path)
    p0, u, w = dv['p0'], dv['u'], dv['w']
    segs, prev = [], None
    for kind, x, y, z, ln in moves:
        if None in (x, y, z):
            prev = None
            continue
        dx, dy = x - p0[0], y - p0[1]
        cur = (dx * u[0] + dy * u[1], dx * w[0] + dy * w[1], z)
        if prev is None and z < -EPS:
            raise ValueError(f'line {ln}: first known cutter position is already below the stock face')
        if prev is not None:
            segs.append((prev, cur, ln, kind))
        prev = cur
    return tool, segs


def _clip_stock(p, r, L, stopped, q):
    # Tangency to an end plane removes zero stock.  In particular the deeper
    # approach pocket's inner centreline sits at exactly L+r (or -r).
    if min(p[0], q[0]) >= L + r - EPS or max(p[0], q[0]) <= -r + EPS:
        return None
    it = (0.0, 1.0)
    # If even the bounding cylinder is above/off the stock the move is air.
    for f0, f1 in ((p[2], q[2]), (p[0] - L - r, q[0] - L - r)):
        it = _interval(*it, f0, f1) if it else None
    if it:
        it = _interval(*it, -p[0] - r, -q[0] - r)
    return it


def _at(p, q, t):
    return tuple(x + t * (y - x) for x, y in zip(p, q))


def _clip_polygon(poly, fn):
    """Intersect an exact parameter polygon with one affine half-plane."""
    if not poly:
        return []
    out, prev = [], poly[-1]
    fp = fn(prev)
    for cur in poly:
        fc = fn(cur)
        if (fp <= 0) != (fc <= 0):
            u = fp/(fp-fc)
            out.append(tuple(a+u*(b-a) for a,b in zip(prev,cur)))
        if fc <= 0:
            out.append(cur)
        prev,fp = cur,fc
    return out


def _quadratic_roots(a,b,c):
    scale = max(abs(a),abs(b),abs(c),1e-30)
    if abs(a) <= scale*1e-13:
        return [] if abs(b) <= scale*1e-13 else [-c/b]
    disc = b*b-4*a*c
    if disc < -scale*scale*1e-12:
        return []
    disc = math.sqrt(max(0.,disc))
    v = -.5*(b+math.copysign(disc,b))
    return [-b/(2*a)] if v == 0 else [v/a,c/v]


def _cap_edge_max(a,b,linear,offset,q):
    """Maximize linear(t,rho)+sqrt(rho²-offset(t)²)/q on one edge.

    Its derivative equation squares to a quadratic. All roots are evaluated;
    extraneous squared roots are harmless additional valid evaluation points.
    """
    r0,dr = a[1],b[1]-a[1]
    v0,dv = offset(a),offset(b)-offset(a)
    k0,dk = linear(a),linear(b)-linear(a)
    A,Bb,C = dr*dr-dv*dv,2*(r0*dr-v0*dv),r0*r0-v0*v0
    aa = 4*dk*dk*q*q*A-4*A*A
    bb = 4*dk*dk*q*q*Bb-4*A*Bb
    cc = 4*dk*dk*q*q*C-Bb*Bb
    candidates = [0.,1.]+[x for x in _quadratic_roots(aa,bb,cc) if 0 <= x <= 1]
    # If both squared derivative polynomials vanish identically, the function
    # is affine or constant on this edge; endpoints already give its maximum.
    return max(k0+dk*x+math.sqrt(max(0.,A*x*x+Bb*x+C))/q for x in candidates)


def _through_support_max(p,end,tool,dv):
    """Exact maximum support violation of a stock-clipped 3D cutter sweep.

    For a cone, rho ranges from its top-face radius to its tip radius. The
    admissible (segment parameter,rho) domain is a polygon. Front/back disk
    caps have support sqrt(rho²-offset²); its concave homogeneous function has
    a rank-one Hessian. Any interior stationary maximum extends along a flat
    radial direction to a polygon edge. Thus edge quadratic extrema suffice.
    """
    D,S,L,T = (float(dv[k]) for k in ('depth','start','L','taper'))
    m,q = T/(2*(L-S)),math.hypot(1,T/(2*(L-S)))
    c = (dv['neck']-T)/2-(.25-D*TAN)*q
    r = B.bit(tool)['dia']/2
    cone = B.bit(tool)['shape'] == 'dovetail'
    sv = lambda x:p[0]+(end[0]-p[0])*x[0]
    av = lambda x:p[1]+(end[1]-p[1])*x[0]
    zv = lambda x:p[2]+(end[2]-p[2])*x[0]
    poly = [(0.,0. if cone else r),(1.,0. if cone else r),(1.,r),(0.,r)]
    if cone:
        poly = _clip_polygon(poly,lambda x:r+zv(x)*TAN-x[1])
    poly = _clip_polygon(poly,zv)
    if not poly:
        return 0.
    delta = (lambda x:(zv(x)+D)*TAN) if cone else (lambda x:r-(.25-D*TAN))
    worst = 0.
    for side in (-1,1):
        middle = _clip_polygon(poly,lambda x:x[1]*m/q-sv(x))
        middle = _clip_polygon(middle,lambda x:sv(x)-x[1]*m/q-L)
        if middle:
            worst=max(worst,max((side*av(x)-m*(sv(x)-S)-c)/q+delta(x) for x in middle))
        for front in (True,False):
            boundary = 0. if front else L
            offset = lambda x,boundary=boundary:sv(x)-boundary
            cap = _clip_polygon(poly,lambda x:offset(x)-x[1])
            cap = _clip_polygon(cap,lambda x:-offset(x)-x[1])
            cap = _clip_polygon(cap,(lambda x:sv(x)-x[1]*m/q) if front else
                               (lambda x:L-sv(x)+x[1]*m/q))
            if not cap:
                continue
            linear = lambda x,boundary=boundary:(side*av(x)-m*(boundary-S)-c)/q+delta(x)-x[1]
            for a,b in zip(cap,cap[1:]+cap[:1]):
                worst=max(worst,_cap_edge_max(a,b,linear,offset,q))
    return worst


def _socket_safety(segs, tool, dv):
    d, S, L, T = (float(dv[k]) for k in ('depth', 'start', 'L', 'taper'))
    m = T / (2 * (L - S))
    q = math.hypot(1, m)
    c = (dv['neck'] - T) / 2 - (.25 - d * TAN) * q
    r = B.bit(tool)['dia'] / 2
    cone = B.bit(tool)['shape'] == 'dovetail'
    fails, over = [], 0.0
    for p, end, ln, kind in segs:
        it = _clip_stock(p, r, L, dv['stopped'], end)
        if not it:
            continue
        if not dv['stopped']:
            err = _through_support_max(p,end,tool,dv)
            err = max(err,max(-d-_at(p,end,t)[2] for t in it))
            over = max(over,err)
            if err > TOL:
                fails.append(f'line {ln}: stock-clipped cutter sweep exceeds socket/taper by {err:.6f} in')
            continue
        # Signed distance to a convex set is convex (supremum of supports).
        # Its sum with affine cone expansion reaches its maximum at an end.
        for t in it:
            s, a, z = _at(p, end, t)
            dist = _signed_distance(s, a, S, c, m, dv['stopped'])
            err = dist + (TAN * (z + d) if cone else r - (.25 - d * TAN))
            err = max(err, -d - z)
            over = max(over, err)
            if err > TOL:
                fails.append(f'line {ln}: cutter sweep exceeds socket/stop by {err:.6f} in')
                break
    return fails, max(0.0, over)


def _tail_safety(segs, tool, dv):
    d, S, L, T = (float(dv[k]) for k in ('depth', 'start', 'L', 'taper'))
    m, r = T / (2 * (L - S)), B.bit(tool)['dia'] / 2
    q = math.hypot(1, m)
    h = (dv['neck'] - T) / 2
    cone = B.bit(tool)['shape'] == 'dovetail'
    fails = []
    for p, end, ln, kind in segs:
        it = _clip_stock(p, r, L, False, end)
        if not it:
            continue
        # The retained tail is the intersection of these exact planes.  Every
        # instant must have at least one separating plane with the whole cutter.
        good = []
        for side in (-1, 1):
            def flank(v):
                s, a, z = v
                margin = .25 * q + (z + d) * TAN * q if cone else (d * TAN + r) * q
                return h + margin - side * a + m * (s - S)
            ii = _interval(*it, flank(p), flank(end), TOL)
            if ii:
                good.append(ii)
        for f0, f1 in ((p[0] + r - S, end[0] + r - S),
                       (L + r - p[0], L + r - end[0])):
            ii = _interval(*it, f0, f1, TOL)
            if ii:
                good.append(ii)
        if not _covered(good, *it):
            fails.append(f'line {ln}: cutter sweep intersects retained tail (including stop/taper or unsafe lift)')
        if min(_at(p, end, t)[2] for t in it) < -d - TOL:
            # A below-shoulder tool must be outside the whole board, not merely
            # outside the tail.  No released path needs a below-shoulder move.
            fails.append(f'line {ln}: cutter tip passes below the tail shoulder')
    return fails, 0.0 if not fails else None


def _line_coverage(segs, a, b, depth):
    """Exact interval cover of a generating line by full-depth NC line segments.

    Endpoint residual is an upper bound on Hausdorff error of the conical sweep;
    the bound includes written decimal rounding and is reported, never sampled.
    """
    ds, da = b[0] - a[0], b[1] - a[1]
    ll = ds * ds + da * da
    intervals, error = [], 0.0
    for p, q, ln, kind in segs:
        if kind != 1 or max(abs(p[2] + depth), abs(q[2] + depth)) > TOL / 4:
            continue
        e0 = abs((p[0] - a[0]) * da - (p[1] - a[1]) * ds) / math.sqrt(ll)
        e1 = abs((q[0] - a[0]) * da - (q[1] - a[1]) * ds) / math.sqrt(ll)
        if max(e0, e1) > TOL / 4:
            continue
        t0 = ((p[0] - a[0]) * ds + (p[1] - a[1]) * da) / ll
        t1 = ((q[0] - a[0]) * ds + (q[1] - a[1]) * da) / ll
        intervals.append((min(t0, t1), max(t0, t1)))
        error = max(error, e0 + abs(p[2] + depth)*TAN,
                    e1 + abs(q[2] + depth)*TAN,
                    abs(p[2] + depth), abs(q[2] + depth))
    # Bound along-line residuals too: accepting a decimal-rounded endpoint
    # within tolerance must not silently report its uncut end sliver as zero.
    end, gap = 0., 0.
    for lo,hi in sorted(intervals):
        if hi < end or lo > 1:
            continue
        gap = max(gap,max(0.,min(1.,lo)-end))
        end = max(end,min(1.,hi))
    gap = max(gap,1.-end)
    return _covered(intervals, 0, 1, TOL / (8 * math.sqrt(ll))), error + gap*math.sqrt(ll)


def _socket_coverage(segs, dv):
    d, S, L, T = (float(dv[k]) for k in ('depth', 'start', 'L', 'taper'))
    m = T / (2 * (L - S))
    q = math.hypot(1, m)
    c = (dv['neck'] - T) / 2 - (.25 - d * TAN) * q
    cb = c + m * (L - S)
    extension = .25 * abs(m) / q
    fails, under = [], 0.0
    for side in (-1, 1):
        # At the open back face the normal tangent point is forward of that
        # face by rho*m/q.  A pass ending exactly at L leaves an end-face sliver.
        ok, err = _line_coverage(segs, (S, side * c),
                                 (L + extension, side * (cb + m * extension)), d)
        under = max(under, err)
        if not ok:
            fails.append(f'incomplete full-depth socket flank {side:+d} (taper/fit not proved)')
    if dv['stopped'] and c > EPS:
        ok, err = _line_coverage(segs, (S, -c), (S, c), d)
        under = max(under, err)
        if not ok:
            fails.append('stopped socket lacks its full-depth transverse return')
    elif dv['stopped']:
        # At the bit-width limit the transverse segment degenerates to a
        # point. That point still generates the entire stopped semicircle.
        visits = any(kind == 1 and max(abs(p[2]+d),abs(end[2]+d)) <= TOL/4 and
                     _point_segment((S,0.),p[:2],end[:2]) <= TOL/8
                     for p,end,ln,kind in segs if p[:2] != end[:2])
        if not visits:
            fails.append('stopped semicircle lacks its full-depth cutter-centre turnaround')
    # Every complete internal line divides the convex centre polygon into
    # strips.  A strip's maximum horizontal width occurs at one of its ends;
    # half that width bounds distance to its bordering swept lines at ALL s.
    # Minimum cone radius is at the face, so this proves every depth together.
    lines = [(-c, -cb), (c, cb)]
    for p, end, ln, kind in segs:
        if kind != 1 or max(abs(p[2] + d), abs(end[2] + d)) > TOL / 4 or abs(p[0] - end[0]) < EPS:
            continue
        if min(p[0], end[0]) > S + EPS or max(p[0], end[0]) < L - EPS:
            continue
        slope = (end[1] - p[1]) / (end[0] - p[0])
        aa, bb = p[1] + slope * (S - p[0]), p[1] + slope * (L - p[0])
        if abs(aa) <= c + TOL and abs(bb) <= cb + TOL:
            lines.append((aa, bb))
    lines.sort()
    gap = max(max(y[0] - x[0], y[1] - x[1]) for x, y in zip(lines, lines[1:]))
    missing = max(0.0, gap / 2 - (.25 - d * TAN))
    if missing > TOL:
        fails.append(f'continuous socket interior coverage not proved: centre-line gap leaves up to {missing:.6f} in')
    return fails, max(under, missing)


def _cutback_coverage(segs, dv):
    """A rectangle is covered by transverse tool sweeps iff its row intervals
    overlap.  The terminal row at S-r proves the exact square cutback face."""
    d, S = dv['depth'], dv['start']
    a0, a1 = dv['board']
    r = B.bit(2)['dia'] / 2
    rows, error = [], 0.
    for p, q, ln, kind in segs:
        if kind == 1 and max(abs(p[2] + d), abs(q[2] + d)) <= TOL / 4 and abs(p[0] - q[0]) <= EPS:
            if min(p[1], q[1]) <= a0 + EPS and max(p[1], q[1]) >= a1 - EPS:
                rows.append(p[0])
                error = max(error,abs(p[2]+d),abs(q[2]+d))
    end,gap = 0.,0.
    for lo,hi in sorted((s-r,s+r) for s in rows):
        if hi < end or lo > S:
            continue
        gap = max(gap,max(0.,lo-end))
        end = max(end,min(S,hi))
    gap = max(gap,S-end)
    return bool(rows) and _covered([(s-r, s+r) for s in rows], 0, S, TOL / 4), max(error,gap)


def _tail_coverage(segs, dv, clear):
    d, S, L, T = (float(dv[k]) for k in ('depth', 'start', 'L', 'taper'))
    m = T / (2 * (L - S))
    q = math.hypot(1, m)
    A = (dv['neck'] - T) / 2 + .25 * q
    fails, under = [], 0.0
    # Include perpendicular-foot travel beyond both contact ends, proving the
    # boundary at the end faces as well as along the entire contacting flank.
    e = .25 * abs(m) / q
    for side in (-1, 1):
        ok, err = _line_coverage(segs, (S-e, side*(A-m*e)), (L+e, side*(A+m*(L+e-S))), d)
        under = max(under, err)
        if not ok:
            fails.append(f'incomplete full-depth tail cheek {side:+d}')
        face = max(abs(x) for x in dv['board'])
        far = max(abs(side*face - side*(A+m*(s-S))) for s in (S, L)) / q
        under = max(under,far-(.25-d*TAN))
        if far > .25 - d*TAN + TOL:
            fails.append('tail shoulder extends beyond the continuously swept cutter band')
    if dv['stopped']:
        ok, err = _cutback_coverage(clear, dv)
        under = max(under,err)
        if not ok:
            fails.append('stopped tail square cutback coverage is not proved by written T2 NC')
    return fails, under


def _approach_coverage(clear, bounds, depth):
    """Prove a whole plunge/retract bounding box was already removed by T2.

    A cylinder swept along a run-axis segment contains a rectangle of axial
    overhang h and transverse half-width sqrt(r*r-h*h).  These exact inscribed
    rectangles must cover the entire requested box; no pocket boundary polygon
    or heightfield grid is trusted as evidence of earlier removal.
    """
    r = B.bit(2)['dia']/2
    for along, across in ((0,1),(1,0)):
        strips = []
        for p, q, ln, kind in clear:
            if kind != 1 or max(p[2], q[2]) > -depth + EPS or abs(p[2]-q[2]) > EPS:
                continue
            if abs(p[across]-q[across]) > EPS:
                continue
            lo, hi = sorted((p[along], q[along]))
            h = max(0., lo-bounds[along], bounds[along+2]-hi)
            if h > r:
                continue
            width = math.sqrt(max(0., r*r-h*h))
            strips.append((p[across]-width, p[across]+width))
        if _covered(strips, bounds[across], bounds[across+2]):
            return True
    return False


def _flat_entries(segs, dv):
    """Certify each T2 engagement against preceding written sweeps.

    At most 1/8 in of fresh wood is admitted per vertical engagement.  Earlier
    removal evidence consists of an identical swept disk or a continuous box
    cover by earlier capsules, rather than a heightfield depth at one point.
    """
    old, fails, r = [], [], B.bit(2)['dia']/2
    for p,q,ln,kind in segs:
        lateral = math.hypot(p[0]-q[0],p[1]-q[1])
        if kind == 0 and lateral > EPS and min(p[2],q[2]) < -EPS:
            fails.append(f'line {ln}: T2 lateral rapid below the stock face')
        fresh_allowance = .125 if kind == 1 else 0.
        if q[2] < p[2]-EPS and q[2] < -fresh_allowance-EPS:
            air = False
            if dv['half'] == 'tail':
                a0,a1 = dv['board']
                air = (q[0] <= -r+EPS or q[0] >= dv['L']+r-EPS or
                       q[1] <= a0-r+EPS or q[1] >= a1+r-EPS)
            need = -q[2]-fresh_allowance
            same = False
            if lateral <= EPS:
                for a,b,_,k in old:
                    if k != 1:
                        continue
                    for v in (a,b):
                        if v[2] <= -need+EPS and math.hypot(v[0]-q[0],v[1]-q[1]) <= EPS:
                            same = True
                    if abs(a[2]-b[2]) <= EPS and a[2] <= -need+EPS and a[:2] != b[:2]:
                        same |= _point_segment(q[:2],a[:2],b[:2]) <= EPS
            bounds = (min(p[0],q[0])-r,min(p[1],q[1])-r,
                      max(p[0],q[0])+r,max(p[1],q[1])+r)
            if not (air or same or _approach_coverage(old,bounds,need)):
                fails.append(f'line {ln}: T2 engages more than 0.125 in of fresh stock without preceding written clearance' if kind == 1 else
                             f'line {ln}: T2 rapid descent lacks preceding written clearance')
        old.append((p,q,ln,kind))
    return fails


def _socket_entry(segs, dv, clear, prove_clear):
    L, d, r, fails = dv['L'], dv['depth'], .25, []
    for p, q, ln, kind in segs:
        if abs(p[2]-q[2]) <= EPS or min(p[2], q[2]) >= 0:
            continue
        back = min(p[0], q[0]) >= L+r-EPS
        front = not dv['stopped'] and max(p[0], q[0]) <= -r+EPS
        if not (back or front):
            fails.append(f'line {ln}: T10 entry/retract must use the open back approach pocket' if dv['stopped'] else
                         f'line {ln}: T10 entry/retract must use an open approach pocket')
            continue
        if prove_clear:
            bounds = (min(p[0],q[0])-r, min(p[1],q[1])-r,
                      max(p[0],q[0])+r, max(p[1],q[1])+r)
            if not _approach_coverage(clear, bounds, d):
                fails.append(f'line {ln}: written T2 NC does not prove prior approach clearance for the complete T10 cutter')
    return fails


def section_check(nc_path, dv, finishing):
    """Fail-closed continuous 3D cutter-sweep proof for variant=1 recipes.

    ``clear_nc`` may name the already-written T2 file; it is required to prove a
    stopped tail's square cutback.  ``over_in``/``under_in`` are certified upper
    error bounds, not distances estimated from mesh or heightfield samples.
    """
    required = ('half', 'p0', 'u', 'w', 'L', 'depth', 'neck', 'wide', 'start', 'stop', 'taper', 'stopped', 'tapered')
    missing = [k for k in required if k not in dv]
    if missing:
        return dict(pass_=False, fails=['variant sweep missing: '+', '.join(missing)], over_in=None, under_in=None, passes=[])
    if dv['L'] <= dv['start'] or dv['depth'] <= 0:
        return dict(pass_=False, fails=['invalid variant run/depth'], over_in=None, under_in=None, passes=[])
    issues = []
    d, S, L, T = (float(dv[k]) for k in ('depth', 'start', 'L', 'taper'))
    m = T / (2 * (L-S))
    q = math.hypot(1, m)
    if T < 0 or S < 0 or bool(T) != bool(dv['tapered']):
        issues.append('inconsistent taper/start parameters')
    expected_start = float(dv['stop']) + .25 if dv['stopped'] else 0.0
    if abs(S-expected_start) > 1e-7 or (dv['stopped'] and dv['stop'] <= 0):
        issues.append('inconsistent stopped cutter centre/stop')
    if d > B.bit(10)['flute'] - .02 + EPS:
        issues.append('cutter flute/shank clearance is not proved at this depth')
    if abs(dv['wide'] - (dv['neck'] + 2*d*TAN*q)) > 2e-5:
        issues.append('section does not match the normal 14 degree cutter flank')
    if dv['half'] == 'socket' and (dv['neck']-T)/2-(.25-d*TAN)*q < -1e-6:
        issues.append('socket tip is too narrow for the cutter')
    if dv['half'] not in ('socket', 'tail'):
        issues.append('unknown dovetail half')
    if dv['half'] == 'tail' and (not dv.get('board') or len(dv['board']) != 2):
        issues.append('tail sweep requires both board faces')
    u, w = dv['u'], dv['w']
    if max(abs(sum(x*x for x in u)-1), abs(sum(x*x for x in w)-1),
           abs(sum(x*y for x,y in zip(u,w)))) > 1e-8:
        issues.append('sweep frame must be orthonormal')
    if issues:
        return dict(pass_=False, fails=issues, over_in=None, under_in=None, passes=[])
    try:
        tool, segs = _read(nc_path, dv)
    except (ValueError, OSError) as exc:
        return dict(pass_=False, fails=[str(exc)], over_in=None, under_in=None, passes=[])
    if tool != (10 if finishing else 2):
        return dict(pass_=False, fails=['variant sweep requires the released T10/T2 cutter'], over_in=None, under_in=None, passes=[])
    safety = _socket_safety if dv['half'] == 'socket' else _tail_safety
    fails, over = safety(segs, tool, dv)
    if tool == 2:
        fails.extend(_flat_entries(segs,dv))
    under, clear = 0.0, []
    if finishing:
        if dv.get('clear_nc'):
            try:
                ct, clear = _read(dv['clear_nc'], dv)
            except (ValueError, OSError) as exc:
                fails.append(f'prior clearing NC: {exc}')
                ct = None
            if ct != 2:
                fails.append('prior clearing program must use T2')
            else:
                cf, co = safety(clear, ct, dv)
                fails.extend(cf)
                fails.extend(_flat_entries(clear,dv))
                if over is not None and co is not None:
                    over = max(over, co)
        if dv['half'] == 'socket':
            fails.extend(_socket_entry(segs, dv, clear, bool(dv.get('clear_nc'))))
        cf, under = _socket_coverage(segs, dv) if dv['half'] == 'socket' else _tail_coverage(segs, dv, clear)
        fails.extend(cf)
    return dict(pass_=not fails, fails=list(dict.fromkeys(fails)), over_in=None if over is None else round(over, 8),
                under_in=round(under, 8), passes=[(p, q) for p, q, ln, k in segs if k == 1],
                method='continuous analytic support and coverage certificates', tolerance_in=TOL)
