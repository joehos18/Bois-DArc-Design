"""Independent written-NC examples for continuous variant sweep certificates."""
import math

import pytest

from cozy.vector.sliding_dovetail_sweep import section_check

TAN = math.tan(math.radians(14))


def joint(half='socket', stopped=True, tapered=True):
    return dict(variant=1, half=half, p0=[0, 0], u=[1, 0], w=[0, -1],
                L=8., depth=.25, neck=.5, wide=.5+2*.25*TAN,
                start=1. if stopped else 0., stop=.75 if stopped else 0.,
                taper=.0625 if tapered else 0., stopped=stopped,
                tapered=tapered, board=[-.375, .375])


def write(tmp_path, name, tool, points):
    path = tmp_path/name
    text = ['G20', 'G90', f'T{tool} M6']
    first_s, first_a, _ = points[0]
    text.append(f'G0 X{first_s:.9f} Y{-first_a:.9f} Z0.2')
    text += [f'G1 X{s:.9f} Y{-a:.9f} Z{z:.9f}' for s, a, z in points]
    path.write_text('\n'.join(text), encoding='ascii')
    return path


def socket_path(dv):
    S, L, d, T = (dv[k] for k in ('start', 'L', 'depth', 'taper'))
    m = T/(2*(L-S))
    c = (dv['neck']-T)/2-(.25-d*TAN)*math.hypot(1,m)
    offset = lambda s: c+m*(s-S)
    front = S if dv['stopped'] else -.31
    return [(L+.31, -offset(L+.31), .2),
            (L+.31, -offset(L+.31), -d),
            (front, -offset(front), -d), (front, offset(front), -d),
            (L+.31, offset(L+.31), -d),
            (L+.31, offset(L+.31), .2)]


def tail_path(dv):
    S, L, d, T = (dv[k] for k in ('start', 'L', 'depth', 'taper'))
    m = T/(2*(L-S))
    A = (dv['neck']-T)/2+.25*math.hypot(1,m)
    offset = lambda s: A+m*(s-S)
    f, b = S-.55, L+.55
    return [(b, offset(b), .2), (b, offset(b), -d),
            (f, offset(f), -d), (f, -offset(f), -d),
            (b, -offset(b), -d), (b, -offset(b), .2)]


def clear_path(dv):
    # Transverse raster with its exact square terminal boundary at S-r2.
    S, d = dv['start'], dv['depth']
    rows = max(1, math.ceil(S/.2))
    pts = []
    for i in range(rows+1):
        s = -.125 + S*i/rows
        aa = (-.6, .6) if i % 2 == 0 else (.6, -.6)
        pts += [(s, aa[0], -d), (s, aa[1], -d)]
    return pts


@pytest.mark.parametrize('stopped,tapered', [(True,False),(False,True),(True,True)])
def test_socket_written_continuous_sweep(tmp_path, stopped, tapered):
    dv = joint(stopped=stopped,tapered=tapered)
    result = section_check(write(tmp_path,'socket.nc',10,socket_path(dv)),dv,True)
    assert result['pass_'], result['fails']
    assert result['over_in'] == 0
    assert result['under_in'] < .0005


@pytest.mark.parametrize('stopped,tapered', [(True,False),(False,True),(True,True)])
def test_tail_written_continuous_sweep(tmp_path, stopped, tapered):
    dv = joint('tail',stopped,tapered)
    if stopped:
        dv['clear_nc'] = str(write(tmp_path,'clear.nc',2,clear_path(dv)))
    result = section_check(write(tmp_path,'tail.nc',10,tail_path(dv)),dv,True)
    assert result['pass_'], result['fails']
    assert result['over_in'] == 0


def test_ignored_stop_fails(tmp_path):
    dv = joint()
    pts = socket_path(dv)
    pts[2] = (-.31, pts[2][1], -.25)
    pts[3] = (-.31, pts[3][1], -.25)
    result = section_check(write(tmp_path,'overrun.nc',10,pts),dv,True)
    assert not result['pass_']
    assert result['over_in'] > .5
    assert any('stop' in x for x in result['fails'])


def test_unsafe_socket_retract_fails(tmp_path):
    dv = joint()
    pts = socket_path(dv)
    pts.insert(3, (dv['start'], pts[2][1], .1))
    result = section_check(write(tmp_path,'lift.nc',10,pts),dv,True)
    assert not result['pass_']
    assert result['over_in'] > .05


def test_rapid_cutting_stop_is_checked(tmp_path):
    dv = joint()
    path = write(tmp_path,'rapid.nc',10,socket_path(dv))
    with path.open('a') as f:
        f.write('\nG0 X-0.1 Y0 Z-0.25\n')
    result = section_check(path,dv,True)
    assert not result['pass_']
    assert any('stop' in x for x in result['fails'])


def test_wrong_taper_compensation_fails(tmp_path):
    dv = joint(tapered=True)
    dv.update(L=1.5, start=1., taper=.15, neck=.7)
    dv['wide'] = dv['neck'] + 2*dv['depth']*TAN*math.hypot(1,.15)
    pts = socket_path(dv)
    # Wrong historical wide/2-R uses across-run rather than normal offset.
    for i in range(len(pts)):
        s,a,z = pts[i]
        pts[i] = s,a+math.copysign(.25*(math.hypot(1,.15)-1),a),z
    result = section_check(write(tmp_path,'wrong_q.nc',10,pts),dv,True)
    assert not result['pass_']
    assert result['over_in'] > .0005


def test_missing_stop_return_fails_coverage(tmp_path):
    dv = joint()
    pts = socket_path(dv)
    pts[3] = (dv['start']+.2,pts[3][1],-.25)
    result = section_check(write(tmp_path,'no_return.nc',10,pts),dv,True)
    assert not result['pass_']
    assert any('return' in x for x in result['fails'])


def test_tail_cutback_requires_written_coverage(tmp_path):
    dv = joint('tail')
    result = section_check(write(tmp_path,'tail.nc',10,tail_path(dv)),dv,True)
    assert not result['pass_']
    assert any('cutback coverage' in x for x in result['fails'])


def test_missing_variant_dimensions_fails_closed(tmp_path):
    dv = joint()
    del dv['stop']
    result = section_check(write(tmp_path,'socket.nc',10,socket_path(dv)),dv,True)
    assert not result['pass_']
    assert 'missing' in result['fails'][0]


def test_flute_shank_clearance_is_independently_required(tmp_path):
    dv = joint()
    dv['depth'] = .6
    result = section_check(write(tmp_path,'deep.nc',10,socket_path(dv)),dv,True)
    assert not result['pass_']
    assert any('shank' in x for x in result['fails'])


def test_stale_clear_file_cannot_prove_approach_air(tmp_path):
    dv = joint()
    dv['clear_nc'] = str(write(tmp_path,'stale.nc',2,[(3.,0.,-.25),(4.,0.,-.25)]))
    result = section_check(write(tmp_path,'socket.nc',10,socket_path(dv)),dv,True)
    assert not result['pass_']
    assert any('prior approach clearance' in x for x in result['fails'])


def test_socket_flank_must_cover_back_face_tangent(tmp_path):
    dv = joint()
    dv.update(L=1.5, start=1., taper=.15, neck=.7)
    dv['wide'] = dv['neck'] + 2*dv['depth']*TAN*math.hypot(1,.15)
    pts = socket_path(dv)
    pts[0] = (dv['L'], pts[0][1], .2)
    pts[1] = (dv['L'], pts[1][1], -.25)
    pts[4] = (dv['L'], pts[4][1], -.25)
    pts[5] = (dv['L'], pts[5][1], .2)
    result = section_check(write(tmp_path,'short_back.nc',10,pts),dv,True)
    assert not result['pass_']
    assert any('flank' in x for x in result['fails'])


@pytest.mark.parametrize('bad_mode', ['G21', 'G91'])
def test_nonabsolute_or_noninch_nc_is_refused(tmp_path, bad_mode):
    dv = joint()
    path = write(tmp_path,'bad_mode.nc',10,socket_path(dv))
    path.write_text(path.read_text().replace('G90', 'G90\n'+bad_mode),encoding='ascii')
    result = section_check(path,dv,True)
    assert not result['pass_']
    assert 'absolute inch' in result['fails'][0] or 'unsupported' in result['fails'][0]


def test_t2_deep_fresh_plunge_fails_without_prior_sweep(tmp_path):
    dv = joint()
    path = write(tmp_path,'fresh_plunge.nc',2,[(3.,0.,.2),(3.,0.,-.24),(4.,0.,-.24)])
    result = section_check(path,dv,False)
    assert not result['pass_']
    assert any('0.125 in of fresh stock' in x for x in result['fails'])


def test_t2_repeated_levels_have_proven_prior_clearance(tmp_path):
    dv = joint()
    path = write(tmp_path,'levels.nc',2,[(3.,0.,.2),(3.,0.,-.12),(4.,0.,-.12),
                                       (4.,0.,.2),(3.,0.,.2),(3.,0.,-.24),(4.,0.,-.24)])
    result = section_check(path,dv,False)
    assert result['pass_'], result['fails']


def test_t2_rapid_descent_requires_already_removed_stock(tmp_path):
    dv = joint()
    path = write(tmp_path,'rapid_plunge.nc',2,[(3.,0.,.2),(3.,0.,-.1),(4.,0.,-.1)])
    path.write_text(path.read_text().replace('G1 X3.000000000 Y-0.000000000 Z-0.100000000',
                                            'G0 X3.000000000 Y-0.000000000 Z-0.100000000'),encoding='ascii')
    result = section_check(path,dv,False)
    assert not result['pass_']
    assert any('rapid descent' in x for x in result['fails'])


@pytest.mark.parametrize('stopped',[False,True])
def test_exact_cutter_width_tip_with_taper_is_machinable(tmp_path,stopped):
    dv=joint(stopped=stopped,tapered=True)
    m=dv['taper']/(2*(dv['L']-dv['start']))
    q=math.hypot(1,m)
    dv['neck']=dv['taper']+2*(.25-dv['depth']*TAN)*q
    dv['wide']=dv['neck']+2*dv['depth']*TAN*q
    result=section_check(write(tmp_path,'tip_limit.nc',10,socket_path(dv)),dv,True)
    assert result['pass_'],result['fails']
    assert result['over_in'] < 1e-8


def test_degenerate_stopped_end_requires_turnaround_visit(tmp_path):
    dv=joint(stopped=True,tapered=True)
    m=dv['taper']/(2*(dv['L']-dv['start']))
    q=math.hypot(1,m)
    dv['neck']=dv['taper']+2*(.25-dv['depth']*TAN)*q
    dv['wide']=dv['neck']+2*dv['depth']*TAN*q
    pts=socket_path(dv)
    pts[2]=(dv['start']+.01,-m*.01,-dv['depth'])
    pts[3]=(dv['start']+.01,m*.01,-dv['depth'])
    result=section_check(write(tmp_path,'miss_semicircle.nc',10,pts),dv,True)
    assert not result['pass_']
    assert any('turnaround' in x for x in result['fails'])


@pytest.mark.parametrize('instruction',['G90 G1 X0 Y0 Z-0.25','G20 G1 X0 Y0 Z-0.25',
                                       'G54 G1 X0 Y0 Z-0.25','M3 G1 X0 Y0 Z-0.25',
                                       'G10 L2 P1 X0','G55','G68 R30','G90.1',
                                       'G90G1X.0Y.0Z-.25','G1 X+0 Y0 Z-.25',
                                       'G1 X1E-3 Y0 Z-.25','G0X0Y0Z-.25',
                                       'G001 X0 Y0 Z-.25','M98 P1','T11','M6'])
def test_hidden_motion_and_unsupported_modes_fail_closed(tmp_path,instruction):
    dv=joint()
    path=write(tmp_path,'hidden.nc',10,socket_path(dv))
    with path.open('a') as stream:
        stream.write('\n'+instruction+'\n')
    result=section_check(path,dv,True)
    assert not result['pass_']
    assert 'line' in result['fails'][0]
