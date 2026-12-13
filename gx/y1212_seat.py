"""Offline sensitivity check for the day branch's own principal hidden stem."""
import argparse
from fractions import Fraction
import json

import y1212_compare as comparison
from y1212 import gx, number, rc
from y1212_match import match


def _classify(points):
    if all(d > r for d, r in points):
        return '正'
    if all(d < -r for d, r in points):
        return '负'
    return '未定'


def seat_effect(natal):
    """Remove only the direct retained share of the seated stem, keeping conversions fixed."""
    if len(natal) != 4:
        raise ValueError('只比较完整本命四柱')
    _, slots = gx.validate_and_normalize_pillars(natal)
    trace = {}
    base = gx._evaluate_normalized(slots, (), trace=trace)
    day, branch = natal[2]
    stem = rc.hidden_stems(branch)[0]
    idx = gx.STEMS.index(stem)
    amount = sum(q for slot, layer, i, q in trace['retained']
                 if (slot, layer, i) == (2, 'B', idx))
    tests = {}
    for eighths in (2, 4, 6, 1, 7):
        u = list(base['u'])
        u[idx] -= amount * Fraction(eighths, 8)
        reduced = gx._score_network(u, day, natal[1][1], None)
        delta = base['J'] - reduced['J']
        parts = [x - z for x, z in zip(base['utilities'], reduced['utilities'])]
        tests[eighths] = delta, comparison._radius((delta, *parts))
    return dict(stem=stem, amount=number(amount),
                direction=_classify([tests[n] for n in (2, 4, 6)]),
                holdout=_classify([tests[n] for n in (1, 7)]),
                points=[dict(removed=str(Fraction(n, 8)), delta=number(d), radius=number(r))
                        for n, (d, r) in tests.items()])


def review(pillars, gender='unknown'):
    """Test a proposed reading, without changing an existing verdict or ranking."""
    if len(pillars) not in (4, 9):
        raise ValueError('请提供完整本命四柱或九槽')
    chart = match(pillars, gender)
    god = chart['seat']
    if god not in ('比肩','正财'):
        raise ValueError('本试验只核对日坐比肩或正财')
    local = seat_effect(pillars[:4])
    labels = {k: tags.get(god, '待核') for k, tags in chart['model']['labels'].items()}
    keys = ('互助', '争执') if god == '比肩' else ('日助', '日压')
    rows = [r for r in chart['rows'] if r['key'] in keys]
    current = [r['key'] for r in rows if r['status'] in ('T','H')]
    expected = {'喜':'正','忌':'负'}.get(labels['五项复核'])
    proposed = [r['key'] for r in rows
                if r['modes'][:2] == 'TT' and expected == local['direction']]
    return dict(seat=god, gender=gender, labels=labels, effect=local,
                evidence=chart['model']['evidence'].get(god), rows=rows,
                original=current, trial=proposed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pillars', nargs='+')
    parser.add_argument('--gender', choices=['male','female','unknown'], default='unknown')
    args = parser.parse_args()
    p = [None if x == '-' else x for x in args.pillars]
    print(json.dumps(review(p, args.gender), ensure_ascii=False, indent=2))
