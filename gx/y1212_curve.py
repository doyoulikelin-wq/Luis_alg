"""Offline, one-factor response curves on GX's settled ten-stem quantities."""
import argparse
from fractions import Fraction as F
from functools import lru_cache
import json
import math

import y1212 as y
from y1212 import gx

CHANNELS = gx.ELEMENTS + gx.STEMS


def _turn(value, left, right, sign):
    """Refine a sampled local maximum (+1) or minimum (-1), including sharp corners."""
    ratio = (math.sqrt(5)-1)/2
    a = right - ratio * (right-left)
    b = left + ratio * (right-left)
    for _ in range(38):
        if sign * value(a) < sign * value(b):
            left, a = a, b
            b = left + ratio * (right-left)
        else:
            right, b = b, a
            a = right - ratio * (right-left)
    return (left+right)/2


def _cross(value, left, right):
    positive = value(left) > 0
    for _ in range(35):
        mid = (left+right)/2
        if value(mid) == 0:
            return mid
        if (value(mid) > 0) == positive:
            left = mid
        else:
            right = mid
    return (left+right)/2


def _scan(evaluate, q, end, steps):
    """Bounded numerical search. Split at every detected extremum and baseline crossing."""
    @lru_cache(None)
    def value(x):
        return evaluate(x)

    grid = {0.0}
    for extent in (-q, end):
        if extent:
            grid.update(extent*(i/steps) for i in range(1, steps+1))
            grid.update([extent*1e-6, extent*(1-1e-6)])
    xs = sorted(grid)
    turns = []
    for a, b, c in zip(xs, xs[1:], xs[2:]):
        rising = value(b)-value(a)
        falling = value(b)-value(c)
        if rising*falling > 0:
            sign = 1 if rising > 0 else -1
            x = _turn(value, a, c, sign)
            if sign*value(b) >= sign*value(x):
                x = b
            turns.append((x, sign))
            grid.add(x)
    xs = sorted(grid)
    peak = max(xs, key=lambda x: (value(x), -abs(x)))
    crossings = set()
    for a, b in zip(xs, xs[1:]):
        if value(a) * value(b) < 0:
            crossings.add(_cross(value, a, b))
    zeros = crossings | {x for x in xs if value(x) == 0}
    bounds = sorted(zeros | {-q, end})
    better = [(a, b) for a,b in zip(bounds, bounds[1:]) if value((a+b)/2) > 0]
    points = [(x, 0.0 if x in zeros else value(x)) for x in sorted(grid | zeros)]
    return peak, better, turns, points


class Response:
    """Freeze interactions once. Change only retained natal sources, never transiting inputs."""

    def __init__(self, pillars):
        _, slots = gx.validate_and_normalize_pillars(pillars)
        self.slots = slots
        self.day = slots[2][0]
        self.month = slots[1][1]
        self.flow = slots[6][1] if slots[6] else None
        trace = {}
        self.base = gx._evaluate_normalized(slots, (), trace=trace)
        self.mass = [F(0)] * 10
        for slot, layer, i, amount in trace['retained']:
            if slot < 4 and (slot, layer) != (2, 'S'):
                self.mass[i] += amount
        self.u = tuple(float(v) for v in self.base['u'])
        self.origin = gx._score_network(self.u, self.day, self.month, self.flow)

    def axis(self, key):
        if key in gx.STEMS:
            i = gx.STEMS.index(key)
            return self.mass[i], ((i, F(1)),)
        if key not in gx.ELEMENTS:
            raise ValueError('请选择一个五行或天干')
        i = 2*gx.ELEMENTS.index(key)
        q = self.mass[i] + self.mass[i+1]
        share = self.mass[i]/q if q else F(1, 2)
        return q, ((i, share), (i+1, 1-share))

    def exact(self, key, change):
        """Independent rational replay of a specified change in settled units."""
        q, weights = self.axis(key)
        # A reported float endpoint such as -1.55 may round just below -31/20.
        x = -q if isinstance(change, float) and change == -float(q) else F(change)
        if x < -q:
            raise ValueError('减量超过该方向的本命留存量')
        vec = list(self.base['u'])
        for i, share in weights:
            vec[i] += x*share
        return gx._score_network(vec, self.day, self.month, self.flow)['J'] - self.base['J']

    def action_check(self, stem):
        """Test the two discrete GX actions without inferring their effects from a curve."""
        i = gx.STEMS.index(stem)
        unit = gx.SEASON_BY_BRANCH[self.month][i//2]
        if self.flow is not None:
            unit = (2*unit + gx.SEASON_BY_BRANCH[self.flow][i//2])/3
        rows = []
        for action, amount in ((2*i, unit), (2*i+1, unit/2)):
            trial = gx._evaluate_normalized(self.slots, (action,))
            direct = trial['J'] - self.base['J']
            fixed = self.exact(stem, amount)
            rows.append(dict(action=gx.ACTION_CATALOG_32[action]['name'],
                             x=float(amount), gx=float(direct), fixed=float(fixed),
                             equal=direct == fixed, opposite=direct*fixed < 0))
        return rows

    def curve(self, key, steps=32, reach=2):
        if type(steps) is not int or steps < 4 or not math.isfinite(reach) or reach <= 0:
            raise ValueError('每侧至少四等分，试加范围须为正且有限')
        amount, weights = self.axis(key)
        q = float(amount)
        axis = [(i, float(share)) for i,share in weights]
        end = max(q, float(reach))

        def state(x):
            vec = list(self.u)
            for i, share in axis:
                vec[i] = max(0., vec[i] + x*share)
            return gx._score_network(vec, self.day, self.month, self.flow)

        def gain(x):
            return state(x)['J'] - self.origin['J'] if x else 0.0

        x, better, turns, points = _scan(gain, q, end, steps)
        edge = '原量' if not x else '右端' if x == end else '左端' if x == -q else '内点'
        best = state(x)
        delta = best['J'] - self.origin['J']
        du = [v-w for v,w in zip(best['utilities'], self.origin['utilities'])]
        floor = delta - (max(du)-min(du))/40
        god = y.rc._stem(key, self.day)['ten_god'] if key in gx.STEMS else '五行合看'
        return dict(q=q, god=god, peak=(x, delta), edge=edge, better=better, points=points,
                    turns=turns, floor=floor, span=(-q, end))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('pillars', nargs='+', help='四柱或九槽，未起运用 -')
    cli.add_argument('--key', required=True, choices=CHANNELS, help='五行或天干')
    cli.add_argument('--steps', type=int, default=32)
    cli.add_argument('--reach', type=float, default=2)
    args = cli.parse_args()
    chart = Response([None if p == '-' else p for p in args.pillars])
    result = chart.curve(args.key, args.steps, args.reach)
    if args.key in gx.STEMS:
        result['discrete'] = chart.action_check(args.key)
    print(json.dumps(result, ensure_ascii=False, indent=2))
