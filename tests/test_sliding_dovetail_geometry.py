"""Recognize the window's exact loft/capsule contract without a CLI dependency."""
import json
import math
import os

import numpy as np
import pytest

from cozy.vector import sliding_dovetail_geometry as G


def design(stopped=True, tapered=True, high=False, fit=.005, neck=.375):
    mm, tan = 25.4, math.tan(math.radians(14))
    B, S, D, N, T = 10*mm, (1 if stopped else 0)*mm, (.375+fit)*mm, (neck+2*fit)*mm, (.0625 if tapered else 0)*mm
    m = T/(2*(B-S)); q = math.hypot(1,m); c = (N-T)/2-(.25*mm-D*tan)*q
    sign = -1 if high else 1
    front = B if high else 0
    rd, xd, yd = [0,sign,0], [-1,0,0], [0,0,1]
    point = lambda d,s: [.75*mm-d,front+sign*s,5.375*mm]
    fs=[]
    def sketch(name, origin, x, y, pts, curves=None):
        if curves is None:
            curves=[dict(type='line',a=i+1,b=(i+1)%len(pts)+1) for i in range(len(pts))]
        fs.append(dict(id=name,name=name,type='sketch',plane={'plane':dict(origin=origin,x_dir=x,y_dir=y)},
                       sketch=dict(points=[dict(id='origin',pos=[0,0])]+[dict(id=str(i),pos=p) for i,p in enumerate(pts)],curves=curves or [])))
    def loft(name, origins, x, y, pts, op, target):
        for i in range(2): sketch(f'{name}_{i}_sketch',origins[i],x,y,pts[i])
        fs.append(dict(id=name,name=name,type='loft',operation=op,targets=[target],sections=[dict(sketch=f'{name}_{i}_sketch') for i in range(2)]))
    def tailsec(s):
        h=(neck*mm-T+2*m*(s-S))/2; w=h+.375*mm*tan*q
        return [[-1,-h],[0,-h],[.375*mm,-w],[.375*mm,w],[0,h],[-1,h]]
    loft('Shelf:tail_Side',[point(0,S),point(0,B)],xd,yd,[tailsec(S),tailsec(B)],'join','Shelf')
    def foot(d):
        rho=.25*mm-(D-d)*tan; f=S-rho*m/q if stopped else -1; e=B+1
        h=lambda s:c+m*(s-S)+rho*q
        return [[f,-h(f)],[e,-h(e)],[e,h(e)],[f,h(f)]]
    loft('Side:socket_Shelf',[point(-1,0),point(D,0)],rd,yd,[foot(-1),foot(D)],'cut','Side')
    if stopped:
        rho=.25*mm-(D+1)*tan
        pts=[[-rho,-c],[-rho,c],[rho,c],[rho,-c],[0,c],[0,-c]]
        # Arc point references include the sketch's origin at index zero.
        curves=[dict(type='line',a=1,b=2),dict(type='arc',c=5,a=3,b=2),dict(type='line',a=3,b=4),dict(type='arc',c=6,a=1,b=4)]
        sketch('end-sk',point(-1,S),rd,yd,pts,curves)
        fs += [dict(id='cutter',name='Side:socket_Shelf_end_cutter',type='extrude',operation='new_body',body_names=['cutter'],sketch='end-sk',
                    extent=dict(taper='14 deg',direction='positive' if high else 'negative',distance=f'{D+1} mm')),
               dict(id='end',name='Side:socket_Shelf_end',type='combine',operation='cut',target='Side',tools=['cutter'],keep_tools=False)]
    return dict(features=fs)


@pytest.mark.parametrize('stopped,tapered',[(True,False),(False,True),(True,True)])
@pytest.mark.parametrize('high',[False,True])
def test_recovers_both_halves_and_front(stopped,tapered,high):
    js=G.from_export(design(stopped,tapered,high))
    assert set(js)=={'Side','Shelf'}
    sa=dict(axes=['+z','+y','+x'],shift_mm=[0,0,-.75*25.4],size_mm=[12*25.4,10*25.4,.75*25.4])
    ta=dict(axes=['+x','+y','+z'],shift_mm=[-.375*25.4,0,-5.75*25.4],size_mm=[12.375*25.4,10*25.4,.75*25.4])
    for body,a in [('Side',sa),('Shelf',ta)]:
        g=G.in_part(js[body][0],a)
        assert 'error' not in g,g
        assert g['variant']==1 and g['stopped']==stopped and g['tapered']==tapered
        assert g['start']==pytest.approx(1 if stopped else 0)
        assert g['stop']==pytest.approx(.75 if stopped else 0)
        assert g['taper']==pytest.approx(.0625 if tapered else 0)
        assert g['fit']==pytest.approx(.005)
        assert g['insertion_check']['pass_'] and g['insertion_check']['final_insertion']
        assert g['insertion_check']['fit_in']==pytest.approx(.005)
        assert g['insertion_check']['floor_clearance_in']==pytest.approx(.005)
        assert g['insertion_check']['max_interference_in']==pytest.approx(0,abs=1.e-12)
        assert g['run_length']==pytest.approx(10)
        assert g['front_high']==high
        assert not g['body_history_exclusive']  # These synthetic fixtures omit the original box history.
        json.dumps(g)  # Stored operation geometry must survive the recipe JSON roundtrip.
        if body=='Shelf': assert g['front_high']==high
        else: assert (g['line'][0][1]>g['line'][1][1])==high


@pytest.mark.parametrize('damage',['missing_capsule','draft','arc','tail','missing_section','wrong_operation','loft_curve','loft_profile'])
def test_malformed_named_joint_blocks_both_halves(damage):
    d=design()
    if damage=='missing_capsule': d['features']=[f for f in d['features'] if f['type']!='combine']
    if damage=='draft': next(f for f in d['features'] if f['type']=='extrude')['extent']['taper']='13 deg'
    if damage=='arc': next(f for f in d['features'] if f['id']=='end-sk')['sketch']['curves'][1]['type']='spline'
    if damage=='tail': d['features'][0]['sketch']['points'][3]['pos'][1]-=.1
    if damage=='missing_section': next(f for f in d['features'] if f['type']=='loft')['sections'].pop()
    if damage=='wrong_operation': next(f for f in d['features'] if f['type']=='loft')['operation']='cut'
    if damage=='loft_curve': d['features'][0]['sketch']['curves'][0]['b']=4
    if damage=='loft_profile': next(f for f in d['features'] if f['type']=='loft')['sections'][0]['profiles']={'type':'indices','indices':[]}
    js=G.from_export(d)
    assert js['Side'][0].get('error'),js
    assert js['Shelf'][0].get('error'),js


def test_transferred_front_is_transformed_with_both_sections():
    d=design()
    T=np.eye(4); T[:3,:3]=[[0,-1,0],[1,0,0],[0,0,1]]; T[:3,3]=[100,200,300]
    d['features'].append(dict(type='body_transfer',bodies=['Side'],transform=T.tolist()))
    j=G.from_export(d)['Side'][0]
    a=dict(axes=['+z','-x','+y'],shift_mm=[-300,100,-200-.75*25.4],size_mm=[12*25.4,10*25.4,.75*25.4])
    g=G.in_part(j,a)
    assert 'error' not in g,g
    np.testing.assert_allclose(g['line'],[[5.375,0],[5.375,10]],atol=1.e-10)


def test_legacy_extrudes_are_not_returned_twice():
    d=dict(features=[dict(type='extrude',name='Side:socket_Shelf',operation='cut',targets=['Side'],extent=dict(direction='symmetric'))])
    assert G.from_export(d)=={}


@pytest.mark.parametrize('change',[dict(type='sweep'),dict(operation='join'),dict(targets=[]),dict(extent=dict(direction='positive'))])
def test_unknown_or_malformed_named_legacy_feature_is_blocking(change):
    f=dict(id='joint',type='extrude',name='Side:socket_Shelf',operation='cut',targets=['Side'],extent=dict(direction='symmetric'))
    f.update(change)
    assert G.from_export(dict(features=[f]))['Side'][0]['error']


@pytest.mark.parametrize('stopped,tapered',[(True,False),(False,True),(True,True)])
@pytest.mark.parametrize('fit',[0,.005])
def test_recovered_pair_retains_exact_designed_insertion_certificate(stopped,tapered,fit):
    joints=G.from_export(design(stopped,tapered,fit=fit,neck=.4))
    certificates=[joints[body][0]['insertion_check'] for body in ('Side','Shelf')]
    assert certificates[0]==certificates[1]
    cert=certificates[0]
    assert cert['pass_'] and cert['final_insertion'] and cert['partial_insertion']
    assert cert['fit_in']==pytest.approx(fit)
    assert cert['floor_clearance_in']==pytest.approx(fit)
    assert cert['max_interference_in']==pytest.approx(0,abs=1.e-12)
    assert cert['normal_fit_in']==pytest.approx(fit/joints['Side'][0]['normal_factor'])


def test_failed_insertion_certificate_blocks_the_pair(monkeypatch):
    from cozy.vector import sliding_dovetail_sweep as sweep
    calls=[]
    def refuse(socket,tail):
        calls.append((socket,tail))
        return dict(pass_=False,fails=['deliberate interference'],max_interference_in=.001)
    monkeypatch.setattr(sweep,'insertion_check',refuse)
    joints=G.from_export(design())
    assert len(calls)==1
    assert all('deliberate interference' in joints[body][0]['error'] for body in ('Side','Shelf'))


@pytest.mark.parametrize('stopped,tapered',[(True,False),(False,True),(True,True)])
@pytest.mark.parametrize('extra_target',[None,'Side','Shelf'])
def test_only_base_box_and_recognized_joint_get_exclusive_history(stopped,tapered,extra_target):
    d=design(stopped,tapered)
    boxes=[dict(id=body,name=body,type='box',operation='new_body',body_names=[body]) for body in ('Side','Shelf')]
    d['features']=boxes+d['features']
    if extra_target:
        d['features'].append(dict(id='extra-cut',name='unrelated cut',type='extrude',operation='cut',targets=[extra_target]))
    js=G.from_export(d)
    for body in ('Side','Shelf'):
        assert not js[body][0].get('error'),js
        assert js[body][0]['body_history_exclusive']==(body!=extra_target)


@pytest.mark.skipif(not os.environ.get('COZY_SOLIDCRAFT_CLI'),reason='requires the new stopped/tapered window CLI override')
@pytest.mark.parametrize('stopped,tapered,front,fit',[
    (s,t,f,.005) for s,t in [(True,False),(False,True),(True,True)] for f in ['low','high']
]+[(True,True,'low',0),(True,True,'high',0)])
def test_native_window_export_preserves_pair_and_fit(stopped,tapered,front,fit,tmp_path):
    """This test explicitly asks for COZY_SOLIDCRAFT_CLI from sliding-dt-2."""
    import sliding_dovetail_design as D
    joint=dict(stopped=stopped,tapered=tapered,front=front,fit=fit)
    if fit==0:
        joint['shoulder']=.175  # A 0.4-inch neck admits the 0.0625-inch taper at zero fit.
    export=D.build(str(tmp_path),joint=joint)
    with open(export,encoding='utf-8') as stream:
        joints=G.from_export(json.load(stream))
    assert set(joints)=={'Side','Shelf'}
    for body,records in joints.items():
        assert len(records)==1 and not records[0].get('error'),(body,records)
        g=records[0]
        assert g['variant']==1 and g['stopped']==stopped and g['tapered']==tapered
        assert g['body_history_exclusive']  # Actual window history is a box and just this recognized joint.
        cert=g['insertion_check']
        assert cert['pass_'] and cert['final_insertion'] and cert['partial_insertion']
        assert cert['fit_in']==pytest.approx(fit,abs=1.e-8)
        assert cert['floor_clearance_in']==pytest.approx(fit,abs=1.e-8)
        assert cert['max_interference_in']==pytest.approx(0,abs=1.e-12)
