"""Read the window's stopped/tapered sliding dovetail as one analytic joint.

The legacy symmetric extrusion reader deliberately remains in sliding_dovetail.
All design lengths here are millimetres until ``in_part`` returns inches.
"""
import math
import re

import numpy as np

MM = 25.4
TAN = math.tan(math.radians(14.0))
EPS = 1.e-4


def _require(ok, why):
    if not ok:
        raise ValueError(why)


def _close(a, b, why):
    _require(np.shape(a) == np.shape(b) and np.allclose(a, b, atol=EPS, rtol=0), why)


def _mm(v):
    s = str(v).strip()
    return float(s[:-2])*MM if s.endswith('in') else float(s[:-2]) if s.endswith('mm') else float(s)


def _plane(sk):
    p = sk['plane']['plane']
    o, x, y = (np.asarray(p[k], float) for k in ('origin', 'x_dir', 'y_dir'))
    _close([np.dot(x,x), np.dot(y,y), np.dot(x,y)], [1,1,0], 'non-orthonormal section plane')
    return o,x,y


def _points(sk):
    points=sk['sketch']['points']
    P=np.asarray([p['pos'] for p in points if p.get('id') != 'origin'],float)
    curves=[c for c in sk['sketch']['curves'] if not c.get('construction') and not c.get('centerline')]
    _require(len(curves)==len(P) and all(c.get('type')=='line' for c in curves),
             'the loft section must be a closed polygon of exact straight segments')
    actual=sorted(tuple(sorted((tuple(points[c['a']]['pos']),tuple(points[c['b']]['pos'])))) for c in curves)
    expected=sorted(tuple(sorted((tuple(a),tuple(b)))) for a,b in zip(P,np.roll(P,-1,axis=0)))
    _close(actual,expected,'the loft section lines do not follow the complete polygon outline')
    return P


def _all_profiles(f):
    return f.get('profiles') in (None,'all',{'type':'all'}) and not f.get('point')


def _sections(f, feats):
    _require(len(f['sections']) == 2, 'the joint loft needs both section planes')
    _require(not f.get('guides') and not f.get('rails') and not f.get('closed'),
             'guided or closed joint lofts are not the planar T10 contact model')
    _require(all(_all_profiles(s) for s in f['sections']), 'the joint loft must use each complete section profile')
    sk = [feats[s['sketch']] for s in f['sections']]
    return [(_plane(s), _points(s)) for s in sk]


def _polygon(actual, expected, why):
    """Compare exact vertices irrespective of the sketch's start or winding."""
    A, B = np.asarray(actual), np.asarray(expected)
    _require(A.shape == B.shape, why)
    _require(any(np.allclose(A, np.roll(B,k,axis=0),atol=EPS,rtol=0) or
                 np.allclose(A, np.roll(B[::-1],k,axis=0),atol=EPS,rtol=0) for k in range(len(B))), why)


def _tail_section(P):
    _require(P.shape == (6,2), 'the tail section is not the six-point shoulder profile')
    inside=P[P[:,0] >= -EPS]
    _require(len(inside)==4,'the tail section has no readable shoulder and end')
    d=float(inside[:,0].max())
    front=inside[np.abs(inside[:,0])<EPS]
    end=inside[np.abs(inside[:,0]-d)<EPS]
    _require(d>0 and len(front)==2 and len(end)==2,'the tail has no readable depth')
    _close([front[:,1].mean(),end[:,1].mean()],[0,0],'the tail is not symmetric about its centre')
    return d,float(np.ptp(front[:,1])),float(np.ptp(end[:,1]))


def _transfer(d,body):
    T=np.eye(4)
    for f in d.get('features',[]):
        if not f.get('suppressed') and f.get('type')=='body_transfer' and body in (f.get('bodies') or []) and f.get('transform'):
            T=np.asarray(f['transform'],float) @ T
    _require(T.shape==(4,4), 'unreadable body transfer')
    _close(T[:3,:3].T@T[:3,:3],np.eye(3),'body transfer changes joint scale')
    return T


def _exclusive_history(d,body,primary):
    """True only when a fresh box and these recognized features made the body.

    Native gap analysis reports connected-cell bounding boxes. This certificate
    allows a consumer to attribute such a box to this analytic joint; any other
    modeling mutation must retain the consumer's stricter geometry comparison.
    """
    from ..sc.body_route import history
    mutations=history(d)[0].get(body,[])
    ids=[f.get('id') for f in primary]
    if not mutations or any(i is None for i in ids) or len(set(ids))!=len(ids):
        return False
    base=mutations[0]
    return bool(len(mutations)==len(ids)+1 and base.get('type')=='box' and base.get('operation')=='new_body' and
                base.get('body_names')==[body] and {f.get('id') for f in mutations[1:]}==set(ids))


def _capsule(f, feats, origin, run, across, into, start, depth, c):
    _require(f.get('type')=='combine' and f.get('operation')=='cut' and not f.get('keep_tools',False),
             'the closed end must be a consumed Combine Cut cutter')
    tools=f.get('tools') or []
    _require(len(tools)==1,'the closed end must have one drafted capsule cutter')
    matches=[g for g in feats.values() if g.get('type')=='extrude' and tools[0] in (g.get('body_names') or [g.get('name')])]
    _require(len(matches)==1,'the closed-end capsule cutter is missing')
    cutter=matches[0]; sk=feats[cutter['sketch']]
    _require(_all_profiles(cutter),'the capsule must use its complete circular profile')
    o,x,y=_plane(sk)
    _close(o,origin+start*run-into,'the capsule is not at the stopped turnaround')
    _close(x,run,'the capsule run direction disagrees with the loft')
    _close(y,across,'the capsule across direction disagrees with the loft')
    ext=cutter.get('extent') or {}
    _require(not any(ext.get(k) for k in ('distance2','start_offset','through_all','to','from','to_offset')),
             'the capsule extent contains an unsupported offset or second side')
    draft=ext.get('taper',cutter.get('taper'))
    _require(draft is not None and abs(float(str(draft).removesuffix('deg').strip())-14)<1.e-9,
             'the closed-end cutter does not have the T10 14-degree draft')
    _require(cutter.get('operation')=='new_body','the capsule is not a separate consumed cutter body')
    _require(abs(_mm(ext['distance'])-(depth+1))<EPS,'the capsule extent misses the socket floor')
    sg=1 if ext.get('direction')=='positive' else -1 if ext.get('direction')=='negative' else 0
    _close(sg*np.cross(x,y),into,'the capsule extrudes away from the socket floor')
    rho=.25*MM-(depth+1)*TAN
    pts=np.asarray([p['pos'] for p in sk['sketch']['points']],float)
    curves=[g for g in sk['sketch']['curves'] if not g.get('construction') and not g.get('centerline')]
    arcs=[g for g in curves if g.get('type')=='arc']
    lines=[g for g in curves if g.get('type')=='line']
    _require(len(arcs)==2 and len(lines)==(2 if c>EPS else 0) and len(curves)==len(arcs)+len(lines),
             'the closed end must contain two exact circular arcs and its transverse links')
    centers=[]
    arc_starts=[]
    for arc in arcs:
        C,A,B=(pts[arc[k]] for k in ('c','a','b'))
        _require(abs(C[0])<EPS and abs(abs(C[1])-c)<EPS,'a capsule arc has the wrong cutter-end centre')
        _close(sorted([tuple(A),tuple(B)]),sorted([(-rho,C[1]),(rho,C[1])]),'a capsule arc has the wrong radius or endpoints')
        # Arc is counterclockwise: endpoints must trace the outward semicircle.
        cross=A[0]-C[0]
        _require((cross>0)==(C[1]>=0) or c<EPS,'a capsule arc turns toward the inside of the joint')
        centers.append(tuple(C))
        arc_starts.append(float(A[0]))
    _close(sorted(centers),[(0,-c),(0,c)],'the capsule arcs do not cover both cutter-end centres')
    _close(sorted(arc_starts),[-rho,rho],'the capsule arcs do not cover both outward semicircles')
    for line in lines:
        A,B=(pts[line[k]] for k in ('a','b'))
        _require(abs(A[0]-B[0])<EPS and abs(abs(A[0])-rho)<EPS and
                 abs(min(A[1],B[1])+c)<EPS and abs(max(A[1],B[1])-c)<EPS,'the capsule transverse link is malformed')
    return dict(centres=[[start,-c],[start,c]],radius_floor=.25*MM,radius_mouth=.25*MM-depth*TAN,draft=14.0,
                extent=depth+1,direction=sg)


def _single_socket(d, socket, tail, feats):
    """Parse a single-step 14-deg drafted swept T10 Combine Cut socket (SolidCore v0.50.0+)."""
    _require(socket.get('operation') == 'cut' and socket.get('target') == socket['body'] and not socket.get('keep_tools', False),
             'the stopped socket Combine Cut must consume its cutter on the socket body')
    _require(tail.get('operation') == 'join' and tail['body'] in (tail.get('targets') or tail.get('participants') or []),
             'the named tail loft does not join its body')
    ts = _sections(tail, feats)
    (to, into, across), tp = ts[0]
    (te, tx, ty), ep = ts[1]
    _close(tx, into, 'the tail section planes disagree')
    _close(ty, across, 'the tail section planes disagree')
    run = (te - to) / np.linalg.norm(te - to)
    _close([np.dot(run, into), np.dot(run, across)], [0, 0], 'the tail loft runs obliquely to its sections')
    td, tn0, tw0 = _tail_section(tp)
    td1, tn1, tw1 = _tail_section(ep)
    _close(td1, td, 'the tail depth changes along its run')

    tools = socket.get('tools') or []
    _require(len(tools) == 1, 'the stopped socket must have one drafted cutter')
    matches = [g for g in feats.values() if g.get('type') == 'extrude' and tools[0] in (g.get('body_names') or [g.get('name')])]
    _require(len(matches) == 1, 'the stopped socket cutter is missing')
    cutter = matches[0]
    sk = feats[cutter['sketch']]
    _require(_all_profiles(cutter), 'the stopped socket cutter must use its complete profile')
    so, sx, sy = _plane(sk)
    _close(sx, run, 'the socket cutter run direction disagrees with the tail')
    _close(sy, across, 'the socket cutter across direction disagrees with the tail')
    _close(so + into, to, 'the socket cutter origin does not sit at the tail front turnaround')
    ext = cutter.get('extent') or {}
    _require(not any(ext.get(k) for k in ('distance2', 'start_offset', 'through_all', 'to', 'from', 'to_offset')),
             'the socket cutter extent contains an unsupported offset or second side')
    draft = ext.get('taper', cutter.get('taper'))
    _require(draft is not None and abs(float(str(draft).removesuffix('deg').strip()) - 14) < 1.e-9,
             'the stopped socket cutter does not have the T10 14-degree draft')
    _require(cutter.get('operation') == 'new_body', 'the socket cutter is not a separate consumed cutter body')
    D = _mm(ext['distance']) - 1.0
    _require(D > 0, 'the stopped socket depth must be positive')
    sg = 1 if ext.get('direction') == 'positive' else -1 if ext.get('direction') == 'negative' else 0
    _close(sg * np.cross(sx, sy), into, 'the socket cutter extrudes away from the socket floor')

    # Recover board front along `run` from the socket body's base box or evaluated bbox
    body_name = socket['body']
    b_lo = b_hi = None
    for b in d.get('bodies') or []:
        if b.get('name') == body_name and b.get('bbox_min') is not None and b.get('bbox_max') is not None:
            b_lo, b_hi = np.asarray(b['bbox_min'], float), np.asarray(b['bbox_max'], float)
            break
    if b_lo is None:
        for f in d.get('features') or []:
            if f.get('type') == 'box' and body_name in (f.get('body_names') or [f.get('name')]):
                o0 = np.asarray([_mm(v) for v in (f.get('corner') or f.get('origin') or [0, 0, 0])], float)
                sz = np.asarray([_mm(f['length']), _mm(f['width']), _mm(f['height'])], float)
                b_lo, b_hi = o0, o0 + sz
                break
    _require(b_lo is not None, 'cannot find socket body bounds for stopped socket front')
    corners = np.array([[x, y, z] for x in (b_lo[0], b_hi[0]) for y in (b_lo[1], b_hi[1]) for z in (b_lo[2], b_hi[2])], float)
    front_proj = float(np.min(corners @ run))
    S = float(np.dot(to, run) - front_proj)
    origin = to - S * run
    B = float(np.dot(te - origin, run))
    _require(B > S + EPS and S >= 0.25 * MM + EPS, 'the stopped joint has no valid contact run')

    m = (tn1 - tn0) / (2 * (B - S))
    q = math.hypot(1, m)
    taper = 2 * m * (B - S)
    _require(m >= -EPS, 'the taper narrows toward the insertion back')
    fit = D - td
    _require(-EPS <= fit <= 0.03 * MM + EPS, 'the socket and tail do not have a valid floor fit')
    N = tn1 + 2 * fit
    c = (N - taper) / 2 - (0.25 * MM - D * TAN) * q
    _require(c >= -EPS and tn0 >= 0.125 * MM - EPS, 'the taper is too narrow for T10')
    c = 0.0 if abs(c) <= EPS else c
    for s_val, P in ((S, tp), (B, ep)):
        h = (N - 2 * fit - taper + 2 * m * (s_val - S)) / 2
        w = h + td * TAN * q
        _polygon(P, [[-1, -h], [0, -h], [td, -w], [td, w], [0, h], [-1, h]], 'the tail flanks do not match the normal T10 taper and fit')

    # Verify the single-sketch swept T10 arcs and flanks at z = -1
    rho = 0.25 * MM - (D + 1.0) * TAN
    xt = -rho * m / q
    yt = c + rho / q
    e_loc = (B + 1.0) - S
    yb = c + m * e_loc + rho * q
    pts = np.asarray([p['pos'] for p in sk['sketch']['points']], float)
    curves = [g for g in sk['sketch']['curves'] if not g.get('construction') and not g.get('centerline')]
    arcs = [g for g in curves if g.get('type') == 'arc']
    lines = [g for g in curves if g.get('type') == 'line']
    _require(len(arcs) == (2 if c > EPS else 1) and len(lines) == (4 if c > EPS else 3) and len(curves) == len(arcs) + len(lines),
             'the stopped socket sketch does not match the swept T10 arc + flank outline')
    for arc in arcs:
        C, A, Bpt = (pts[arc[k]] for k in ('c', 'a', 'b'))
        _require(abs(C[0]) < EPS and abs(abs(C[1]) - c) < EPS, 'socket end arc has wrong centre')
        _require(abs(np.linalg.norm(A - C) - rho) < EPS and abs(np.linalg.norm(Bpt - C) - rho) < EPS, 'socket end arc has wrong radius')
    _seg_key = lambda seg: tuple(round(v, 4) for p in seg for v in p)
    _norm_seg = lambda a, b: (a, b) if (round(a[0], 4), round(a[1], 4)) <= (round(b[0], 4), round(b[1], 4)) else (b, a)
    expected_lines = sorted([
        _norm_seg((xt, -yt), (e_loc, -yb)),
        _norm_seg((e_loc, -yb), (e_loc, yb)),
        _norm_seg((e_loc, yb), (xt, yt)),
    ] + ([_norm_seg((-rho, c), (-rho, -c))] if c > EPS else []), key=_seg_key)
    actual_lines = sorted((_norm_seg(tuple(pts[ln['a']]), tuple(pts[ln['b']])) for ln in lines), key=_seg_key)
    _close(actual_lines, expected_lines, 'the stopped socket flanks do not match the exact normal T10 sweep')

    capsule = dict(centres=[[S, -c], [S, c]], radius_floor=0.25 * MM, radius_mouth=0.25 * MM - D * TAN, draft=14.0,
                   extent=D + 1.0, direction=sg)
    from .sliding_dovetail_sweep import insertion_check
    certificate_halves = []
    for half, dep, nk in (('socket', D, N), ('tail', td, N - 2 * fit)):
        certificate_halves.append(dict(half=half, L=B / MM, start=S / MM, stop=(S - 0.25 * MM) / MM,
                                       taper=taper / MM, stopped=True, tapered=taper > EPS, depth=dep / MM,
                                       neck=nk / MM, wide=(nk + 2 * dep * TAN * q) / MM, fit=max(fit, 0) / MM))
    certificate = insertion_check(*certificate_halves)
    _require(certificate['pass_'], 'the recovered joint fails exact insertion: ' + '; '.join(certificate['fails']))
    common = dict(variant=1, stopped=True, tapered=taper > EPS, start=S, stop=S - 0.25 * MM,
                  taper=taper, run_length=B, fit=max(fit, 0), run_dir=run, depth_dir=into, across_dir=across, origin=origin,
                  capsule=capsule, contact_length=B - S, centre_front=c, normal_factor=q, insertion_check=certificate)

    # Synthesize socket section_planes / section_outlines at z=-1 and z=D matching the analytic loft
    ss_planes = [origin - into, origin + D * into]
    ss_outlines = []
    for z, pl_o in ((-1.0, ss_planes[0]), (D, ss_planes[1])):
        rz = 0.25 * MM - (D - z) * TAN
        fz = S - rz * m / q
        ez = B + 1.0
        hz = lambda s_v: c + m * (s_v - S) + rz * q
        poly = [[fz, -hz(fz)], [ez, -hz(ez)], [ez, hz(ez)], [fz, hz(fz)]]
        ss_outlines.append([(pl_o + run * p[0] + across * p[1]).tolist() for p in poly])

    result = {}
    for f, dep, nk in ((socket, D, N), (tail, td, N - 2 * fit)):
        primary = [f]
        result[f['body']] = [dict(
            common, half=f['half'], name=f['name'], other=f['other'], depth=dep, neck=nk,
            body_history_exclusive=_exclusive_history(d, f['body'], primary),
            wide=nk + 2 * dep * TAN * q, transform=_transfer(d, f['body']),
            section_planes=[p.tolist() for p in ss_planes] if f['half'] == 'socket' else [z[0][0].tolist() for z in ts],
            section_outlines=ss_outlines if f['half'] == 'socket' else [[(o + x * p[0] + y * p[1]).tolist() for p in pts_]
                                                                         for ((o, x, y), pts_) in ts])]
    return result


def _pair(d, socket, tail, feats):
    if socket.get('type') == 'combine':
        return _single_socket(d, socket, tail, feats)
    _require(socket.get('operation')=='cut' and socket['body'] in (socket.get('targets') or socket.get('participants') or []),
             'the named socket loft does not cut its body')
    _require(tail.get('operation')=='join' and tail['body'] in (tail.get('targets') or tail.get('participants') or []),
             'the named tail loft does not join its body')
    ts=_sections(tail,feats); ss=_sections(socket,feats)
    (to,into,across),tp=ts[0]; (te,tx,ty),ep=ts[1]
    _close(tx,into,'the tail section planes disagree'); _close(ty,across,'the tail section planes disagree')
    run=(te-to)/np.linalg.norm(te-to)
    _close([np.dot(run,into),np.dot(run,across)],[0,0],'the tail loft runs obliquely to its sections')
    td,tn0,tw0=_tail_section(tp); td1,tn1,tw1=_tail_section(ep)
    _close(td1,td,'the tail depth changes along its run')
    (so,sx,sy),sp=ss[0]; (se,ex,ey),fp=ss[1]
    for x in (sx,ex): _close(x,run,'the socket footprint plane loses the chosen front direction')
    for y in (sy,ey): _close(y,across,'the socket footprint plane loses the tail across direction')
    D=float(np.dot(se-so,into)-1)
    _close(se-so,(D+1)*into,'the socket section planes do not span its depth')
    origin=so+into
    S=float(np.dot(to-origin,run)); B=float(np.dot(te-origin,run))
    _close(to-origin,S*run,'the tail shoulder does not meet the socket face')
    _close(te-origin,B*run,'the tail end does not meet the socket face')
    _require(B>S+EPS and S>=-EPS and D>0,'the joint has no contact run')
    m=(tn1-tn0)/(2*(B-S)); q=math.hypot(1,m); taper=2*m*(B-S)
    _require(m>=-EPS,'the taper narrows toward the insertion back')
    fit=D-td
    _require(-EPS<=fit<=.03*MM+EPS,'the socket and tail do not have a valid floor fit')
    N=tn1+2*fit; c=(N-taper)/2-(.25*MM-D*TAN)*q
    _require(c>=-EPS and tn0>=.125*MM-EPS,'the taper is too narrow for T10')
    end=next((f for f in feats.values() if f.get('name')==socket['name']+'_end' and not f.get('suppressed')),None)
    stopped=end is not None
    if stopped:
        _require(end.get('target')==socket['body'],'the closed-end Combine Cut does not cut its socket body')
    _require((stopped and S>=.25*MM+EPS) or (not stopped and abs(S)<EPS),
             'the stopped joint is missing its drafted circular end and Combine Cut')
    for s,P in ((S,tp),(B,ep)):
        h=(N-2*fit-taper+2*m*(s-S))/2; w=h+td*TAN*q
        _polygon(P,[[-1,-h],[0,-h],[td,-w],[td,w],[0,h],[-1,h]],'the tail flanks do not match the normal T10 taper and fit')
    for z,P in ((-1,sp),(D,fp)):
        rho=.25*MM-(D-z)*TAN
        f=S-rho*m/q if stopped else -1
        e=B+1
        h=lambda s:c+m*(s-S)+rho*q
        _polygon(P,[[f,-h(f)],[e,-h(e)],[e,h(e)],[f,h(f)]],'the socket flanks do not match the exact normal T10 sweep')
    capsule=_capsule(end,feats,origin,run,across,into,S,D,c) if stopped else None
    # Certify the recovered pair before either half can become a recipe. This
    # certificate is already in inches; raw export coordinates below stay mm.
    from .sliding_dovetail_sweep import insertion_check
    certificate_halves=[]
    for half,dep,nk in (('socket',D,N),('tail',td,N-2*fit)):
        certificate_halves.append(dict(half=half,L=B/MM,start=S/MM,stop=(S-.25*MM)/MM if stopped else 0,
                                       taper=taper/MM,stopped=stopped,tapered=taper>EPS,depth=dep/MM,
                                       neck=nk/MM,wide=(nk+2*dep*TAN*q)/MM,fit=max(fit,0)/MM))
    certificate=insertion_check(*certificate_halves)
    _require(certificate['pass_'],'the recovered joint fails exact insertion: '+ '; '.join(certificate['fails']))
    common=dict(variant=1,stopped=stopped,tapered=taper>EPS,start=S,stop=S-.25*MM if stopped else 0,
                taper=taper,run_length=B,fit=max(fit,0),run_dir=run,depth_dir=into,across_dir=across,origin=origin,
                capsule=capsule,contact_length=B-S,centre_front=c,normal_factor=q,insertion_check=certificate)
    result={}
    for f,dep,nk in ((socket,D,N),(tail,td,N-2*fit)):
        primary=[f]+([end] if f['half']=='socket' and end is not None else [])
        result[f['body']]=[dict(common,half=f['half'],name=f['name'],other=f['other'],depth=dep,neck=nk,
                                 body_history_exclusive=_exclusive_history(d,f['body'],primary),
                                 wide=nk+2*dep*TAN*q,transform=_transfer(d,f['body']),
                                 section_planes=[z[0][0].tolist() for z in (ss if f['half']=='socket' else ts)],
                                 section_outlines=[[(o+x*p[0]+y*p[1]).tolist() for p in pts]
                                                   for ((o,x,y),pts) in (ss if f['half']=='socket' else ts)])]
    return result


def from_export(d):
    """Return only variant joints; merge with the unchanged legacy extrusion reader.

    Named lofts are fail-closed: a malformed pair produces a blocking record for
    both bodies, never an empty discovery result.
    """
    feats={f.get('id'):f for f in d.get('features',[]) if not f.get('suppressed')}
    named=[]
    candidates=[]
    for f in feats.values():
        m=re.fullmatch(r'(.+):(socket|tail)_(.+)',str(f.get('name','')))
        if m:
            candidates.append(dict(f,body=m[1],half=m[2],other=m[3]))
    # Helpers are consumed as part of a primary joint, rather than discovered as
    # separate joints. Derive their exact names from BOTH primary halves; this
    # also retains a blocking result if one primary loft has gone missing.
    bases=set()
    for f in candidates:
        if f.get('type')=='loft' or f.get('type')=='extrude' and f.get('operation') in ('cut','join') or (f.get('type')=='combine' and f.get('operation')=='cut' and f['half']=='socket'):
            bases.add(f['name'])
            opposite='tail' if f['half']=='socket' else 'socket'
            bases.add(f"{f['other']}:{opposite}_{f['body']}")
    helpers={base+suffix for base in bases for suffix in ('_sketch','_cutter','_0_sketch','_1_sketch','_end_sketch','_end_cutter','_end')}
    out={}; done=set()
    for f in candidates:
        if f['name'] in helpers:
            continue
        if f.get('type')=='loft' or (f.get('type')=='combine' and f.get('operation')=='cut' and f['half']=='socket'):
            named.append(f)
            continue
        if f.get('type')=='extrude':
            expected='cut' if f['half']=='socket' else 'join'
            if f.get('operation')==expected and f['body'] in (f.get('targets') or []) and (f.get('extent') or {}).get('direction')=='symmetric':
                continue  # The original reader owns the valid legacy route.
            why='the named joint is not a supported symmetric extrusion or a complete variant loft'
        elif f.get('type')=='sketch' and f['name'].endswith('_sketch'):
            continue
        else:
            why=f"the named joint feature type {f.get('type')!r} is not a supported sliding dovetail"
        out.setdefault(f['body'],[]).append(dict(variant=1,half=f['half'],name=f['name'],other=f['other'],error=why))
    for f in named:
        key=tuple(sorted((f['body'],f['other'])))
        if key in done: continue
        done.add(key)
        pair=[x for x in named if tuple(sorted((x['body'],x['other'])))==key]
        try:
            _require(len(pair)==2 and {x['half'] for x in pair}=={'socket','tail'},'the named variant needs its matching socket and tail lofts')
            sock=next(x for x in pair if x['half']=='socket'); tail=next(x for x in pair if x['half']=='tail')
            _require(sock['other']==tail['body'] and tail['other']==sock['body'],'the named joint halves do not name each other')
            parsed=_pair(d,sock,tail,feats)
            for body,js in parsed.items(): out.setdefault(body,[]).extend(js)
        except (ValueError,KeyError,IndexError,TypeError,ZeroDivisionError) as e:
            for x in pair:
                out.setdefault(x['body'],[]).append(dict(variant=1,half=x['half'],name=x['name'],other=x['other'],error=str(e)))
    return out


def in_part(j,a,mm=MM):
    """Transform both section frames and the chosen front into analysed part axes."""
    if j.get('error'): return dict(error=j['error'])
    try:
        R=np.zeros((3,3))
        for i,ax in enumerate(a['axes']): R[i,'xyz'.index(ax[1])]=-1 if ax[0]=='-' else 1
        T=j['transform']; shift=np.asarray(a['shift_mm'],float)
        P=lambda p:R@(T[:3,:3]@p+T[:3,3])+shift
        V=lambda p:R@T[:3,:3]@p
        o,run,into,across=P(j['origin']),V(j['run_dir']),V(j['depth_dir']),V(j['across_dir'])
        ax=lambda v:next((i for i in range(3) if abs(abs(v[i])-1)<1.e-9),None)
        ir,idp,ia=ax(run),ax(into),ax(across)
        _require(None not in (ir,idp,ia) and len({ir,idp,ia})==3,'the joint is not square to the part')
        size=np.asarray(a['size_mm'],float); L,W,H=size/mm
        low=np.array([0,0,-size[2]]); high=np.array([size[0],size[1],0])
        start=o; end=o+j['run_length']*run
        _require(abs(min(start[ir],end[ir])-low[ir])<.01 and abs(max(start[ir],end[ir])-high[ir])<.01,
                 'the variant contact geometry does not span the part run')
        g={k:(float(j[k])/mm if k in ('start','stop','taper','run_length','fit','depth','neck','wide','contact_length','centre_front') else j[k])
           for k in ('variant','half','name','other','stopped','tapered','start','stop','taper','run_length','fit','depth','neck','wide','contact_length','centre_front','normal_factor')}
        g['run_axis']='xyz'[ir]
        g['front_high']=bool(run[ir]<0)
        g['body_history_exclusive']=bool(j.get('body_history_exclusive',False))
        g['insertion_check']=dict(j['insertion_check'])
        g['section_planes']=[(P(np.asarray(p))/mm).tolist() for p in j['section_planes']]
        g['section_outlines']=[[(P(np.asarray(p))/mm).tolist() for p in outline] for outline in j['section_outlines']]
        if j['capsule']:
            g['cutter_end']=dict(centres=j['capsule']['centres'],radius_floor=j['capsule']['radius_floor']/mm,
                                  radius_mouth=j['capsule']['radius_mouth']/mm,draft=14.0)
            g['cutter_end']['centres']=[[s/mm,v/mm] for s,v in j['capsule']['centres']]
            g['cutter_end']['floor_centres']=[((o+s*run+v*across+(j['capsule']['extent']-1)*into)/mm).tolist()
                                              for s,v in j['capsule']['centres']]
            g['cutter_end']['mouth_centres']=[((o+s*run+v*across)/mm).tolist() for s,v in j['capsule']['centres']]
        if j['half']=='socket':
            _require(idp==2 and ir!=2 and ia!=2,'the socket does not open on the top or bottom face')
            face='top' if into[2]<0 else 'bottom'
            _require(abs(o[2]-(0 if face=='top' else -size[2]))<.01,'the socket mouth is not on the part face')
            line=[(start[:2]/mm).tolist(),(end[:2]/mm).tolist()]
            P2=np.asarray(line); lo=P2.min(axis=0); hi=P2.max(axis=0); lo[ia]-=g['wide']/2; hi[ia]+=g['wide']/2
            g.update(face=face,line=line,strip=(lo[0],lo[1],hi[0],hi[1]),floor_depth=g['depth'])
        else:
            _require(idp==0 and ia==2 and ir==1,'the tail is not on the part end across its thickness and width')
            view='+x' if into[0]>0 else '-x'; tip=o[0]+j['depth']*into[0]
            _require(abs(tip-(size[0] if view=='+x' else 0))<.01,'the tail does not reach the part end')
            sx=(L-g['depth'],L) if view=='+x' else (0,g['depth'])
            g.update(view=view,centre_z=o[2]/mm,footprint=(sx[0],0,sx[1],W),length=L,width=W,thickness=H,
                     front_high=bool(run[1]<0),front_y=float(o[1]/mm))
        return g
    except (ValueError,KeyError,TypeError,IndexError) as e:
        return dict(error=str(e))
