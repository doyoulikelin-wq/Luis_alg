"""Compare H2 labels and their effects on ordinary Y1212 branches, offline only."""
import argparse
from fractions import Fraction as F
import json

import y1212 as y
from y1212 import gx

METHODS = ('K3', 'K5', 'K7', '明藏同向', '加减同向', '加减复核', '五项复核')
BRANCHES = tuple(k for k, (_, kind, c, _) in y.RULES.items()
                 if kind == '普通' and ('喜' in c or '忌' in c))
# Each pair transfers 1/40 of total weight to the first utility from the second.
STRESS = {'原权重': None, '尊增寒暖减': (0, 2), '尊减寒暖增': (2, 0),
          '佐增承载减': (1, 4), '佐减承载增': (4, 1)}


def _delta(row, weights):
    """Recover the fifth utility difference from GX's exact dot product and tie key."""
    dj, *du = row['key']
    cap = (dj - sum(w*x for w, x in zip(weights, du))) / weights[4]
    return (dj, *du, cap)


def _shift(d, pair):
    return d[0] if pair is None else d[0] + (d[1+pair[0]] - d[1+pair[1]]) / 40


def _direction(values):
    return '喜' if min(values) > 0 else '忌' if max(values) < 0 else '待核'


def _radius(row):
    """Maximum change when the sum of positive weight transfers is at most 1/40."""
    return (max(row[1:]) - min(row[1:])) / 40


def _retention(base, trace):
    """Remove a fraction of each directly retained source, leaving conversions fixed."""
    mass = [F(0)] * 10
    for slot, layer, idx, amount in trace['retained']:
        if (slot, layer) != (2, 'S'):
            mass[idx] += amount
    result = {}
    for i, amount in enumerate(mass):
        if not amount:
            continue
        rows = []
        for numerator in (1, 2, 3):
            u = list(base['u'])
            u[i] -= amount * F(numerator, 4)
            off = gx._score_network(u, base['day_stem'], base['natal_month'], None)
            diff = tuple(a-b for a, b in zip(base['utilities'], off['utilities']))
            rows.append((base['J'] - off['J'], *diff))
        result[i] = rows
    return result


def _classify(actions, retained, gods, stress):
    # The original four tiebreakers stay fixed. Only H2 utility weights change.
    keys = {i: (_shift(row, stress), *row[1:5]) for i, row in actions.items()}
    ordered = sorted(keys.values(), reverse=True)
    reverse = ordered[::-1]
    ranks = {i: (ordered.index(k)+1, reverse.index(k)+1) for i, k in keys.items()}
    labels = {name: {} for name in METHODS}
    evidence = {}
    for i, drops in retained.items():
        g = gods[i]
        a, b = 2*i, 2*i+1
        deltas = (keys[a][0], keys[b][0], _shift(drops[1], stress))
        adding = _direction(deltas[:2])
        both = _direction(deltas)
        side = 1 if adding == '忌' else 0
        best = min(ranks[a][side], ranks[b][side]) if adding != '待核' else None
        for k in (3, 5, 7):
            labels[f'K{k}'][g] = adding if best is not None and best <= k else '待核'
        labels['明藏同向'][g] = adding
        labels['加减同向'][g] = both
        # Signs must agree at both endpoints of the primary / structure transfer.
        rows = (actions[a], actions[b], drops[1])
        robust = all(abs(d) > abs(r[1] - r[4])/40 for d, r in zip(deltas, rows))
        labels['加减复核'][g] = both if robust else '待核'
        radius = tuple(_radius(r) for r in rows)
        labels['五项复核'][g] = both if all(abs(d) > r for d, r in zip(deltas, radius)) else '待核'
        evidence[g] = dict(rank=best, delta=list(map(y.number, deltas)), radius=list(map(y.number, radius)),
                           check=_direction([_shift(drops[j], stress) for j in (0, 2)]))
    return labels, evidence


def _branches(facts, labels):
    f = facts | y.preference_facts(labels)
    result = {}
    for gender in ('male', 'female', 'unknown'):
        combined = f | y.sex(gender)
        result[gender] = [k for k in BRANCHES if y.check(k, combined)['status'] == 'T']
    return result


def focus(trial, method, k):
    """Filter a decided direction for presentation without changing any predicates."""
    if type(k) is not int or k < 1:
        raise ValueError('k must be a positive integer')
    labels = trial['labels'][method]
    ranks = {g: trial['evidence'][g]['rank'] for g in labels if labels[g] != '待核'}
    return {side: sorted((g for g, rank in ranks.items() if rank <= k and labels[g] == side),
                         key=ranks.get) for side in ('喜', '忌')}


def compare(pillars):
    """One natal chart. Compare seven methods, then rerun each under four weight shifts."""
    if len(pillars) != 4:
        raise ValueError('请提供完整本命四柱')
    structure, _ = y.facts_for(pillars)
    calc, summary, raw, base, trace = y._evaluate(pillars)
    gods = [y.rc._stem(s, base['day_stem'])['ten_god'] for s in gx.STEMS]
    # Clear all previous preference flags, even if the new wealth aggregate is unknown.
    facts = {k: v for k, v in calc.items() if not k.endswith(('喜', '忌'))}
    facts.update({k: v for k, v in structure.items() if v is not None})
    actions = {r['id']: _delta(r, base['regime_weights']) for r in raw}
    retained = _retention(base, trace)
    trials = {}
    for name, pair in STRESS.items():
        labels, evidence = _classify(actions, retained, gods, pair)
        trials[name] = dict(labels=labels, evidence=evidence,
                            hits={m: _branches(facts, tags) for m, tags in labels.items()})
    return dict(pillars=pillars, strength=summary['strength'], trials=trials)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pillars', nargs=4)
    parser.add_argument('--top', type=int, default=5, help='只影响加减复核和五项复核的展示')
    args = parser.parse_args()
    result = compare(args.pillars)
    view = {m: focus(result['trials']['原权重'], m, args.top) for m in METHODS[-2:]}
    print(json.dumps(dict(top=args.top, focus=view, **result), ensure_ascii=False, indent=2))
