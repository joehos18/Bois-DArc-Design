"""Exact analytic variant target and whole-insertion fit regressions."""
import copy
import math

import pytest

from cozy.vector.sliding_dovetail_sweep import insertion_check, target


def pair(fit=.005, stopped=True, tapered=True):
    base=dict(variant=1,p0=[0.,0.],u=[1.,0.],w=[0.,-1.],L=10.,
              start=1. if stopped else 0.,stop=.75 if stopped else 0.,
              stopped=stopped,tapered=tapered,taper=.0625 if tapered else 0.,fit=fit)
    m=base['taper']/(2*(base['L']-base['start']))
    q=math.hypot(1,m)
    tan=math.tan(math.radians(14.))
    socket=dict(base,half='socket',depth=.375+fit,neck=.375+2*fit)
    tail=dict(base,half='tail',depth=.375,neck=.375,board=[-.375,.375])
    for v in (socket,tail):
        v['wide']=v['neck']+2*v['depth']*tan*q
    return socket,tail


@pytest.mark.parametrize('fit',[0.,.005])
@pytest.mark.parametrize('stopped,tapered',[(True,False),(False,True),(True,True)])
def test_complete_insertion_clearance_is_exact(fit,stopped,tapered):
    socket,tail=pair(fit,stopped,tapered)
    check=insertion_check(socket,tail)
    assert check['pass_'],check
    assert check['final_insertion'] and check['partial_insertion']
    assert check['max_interference_in'] < 1e-12
    assert check['fit_in'] == pytest.approx(fit,abs=1e-12)
    assert check['floor_clearance_in'] == pytest.approx(fit,abs=1e-12)


def test_interfering_tail_is_refused():
    socket,tail=pair()
    tail['neck']+=.02
    check=insertion_check(socket,tail)
    assert not check['pass_']
    assert check['max_interference_in'] > .004


def test_insertion_rejects_reversed_taper_and_changed_stop():
    socket,tail=pair()
    tail['taper']=-tail['taper']
    tail['start']+=.1
    check=insertion_check(socket,tail)
    assert not check['pass_']
    assert any('taper' in x for x in check['fails'])
    assert any('start' in x for x in check['fails'])


def test_socket_target_exact_floor_and_rounded_stop():
    socket,_=pair()
    shape=target(socket)
    S,D=socket['start'],socket['depth']
    assert shape.contains(S-.25+1e-7,0.,-D)
    assert not shape.contains(S-.25-1e-7,0.,-D)
    assert not shape.contains(S-.25,0.,0.)
    assert shape.retains(S-.25-1e-7,0.,-D)
    assert not shape.contains(5.,0.,-D-1e-7)


def test_tail_target_square_cutback_preserves_shelf():
    _,tail=pair()
    shape=target(tail)
    S,d=tail['start'],tail['depth']
    assert shape.contains(S-1e-7,0.,-.1)
    assert not shape.contains(S+1e-7,0.,-.1)
    assert shape.retains(S-.1,0.,-d-1e-7)
    assert not shape.contains(S-.1,.4,-.1)
