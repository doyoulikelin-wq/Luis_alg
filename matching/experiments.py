"""Isolated pairs, shared-contact group equilibria and interventions."""
from math import comb, fsum

from .bridge import gx
from .charts import Chart, god
from .dynamics import Network, Structure, weights

EPS = 1e-10


def sign(x):
    return 1 if x > EPS else -1 if x < -EPS else 0


def summary(values):
    lo, hi = min(values), max(values)
    pattern = ('双方均高于对照' if sign(lo) > 0 else '双方均低于对照' if sign(hi) < 0 else
               '方向相反' if sign(lo)*sign(hi) < 0 else '含近零方向')
    return dict(min_fit=lo, mean_fit=fsum(values)/2, gap=hi-lo, pattern=pattern)


def _attribution(receiver, channel, returning, ratio):
    """Exact 16-coalition Shapley decomposition, holding the settled graph fixed."""
    scale = ratio/(1+fsum(returning))
    columns = []
    for v in channel.pillars:
        mass = fsum(v)
        columns.append([scale*(a+mass*b) for a, b in zip(v, returning)])
    value = {0: 0.}
    for mask in range(1, 16):
        signal = tuple(fsum(col[k] for p, col in enumerate(columns) if mask & (1 << p))
                       for k in range(10))
        value[mask] = receiver.fit(signal)
    return {name: fsum((value[m | (1 << p)] - value[m]) / (4*comb(3, m.bit_count()))
                       for m in range(16) if not m & (1 << p))
            for p, name in enumerate('年月日时')}


def _sweep(net, charts, ratio):
    """Scale both contacts together. With one source per row this exactly scales the ratio."""
    def measure(level):
        x, _ = net.equilibrium(ratio*level)
        return {i: charts[i].fit(x[i]) for i in x}

    levels = [0., *(2**-k for k in range(14, 4, -1)), *(k/16 for k in range(1, 17))]
    grid = [(v, measure(v)) for v in levels]
    roots = {i: [] for i in net.rows}
    for i in net.rows:
        nonzero = [(a, v[i]) for a, v in grid if sign(v[i])]
        for (low, left), (high, right) in zip(nonzero, nonzero[1:]):
            if left*right >= 0:
                continue
            for _ in range(20):
                mid = (low+high)/2
                if measure(mid)[i]*left > 0:
                    low = mid
                else:
                    high = mid
            roots[i].append([low, high])
    return dict(samples=[dict(contact=a, fit=v) for a, v in grid], reversals=roots)


def pair(structure, ids, budget):
    """Both directions at unit contact, isolated from every other person."""
    charts = structure.charts
    net = Network(structure, weights(ids))
    ratio = budget/(1-budget)
    x, convergence = net.equilibrium(ratio)
    stress = {}
    for b in sorted({budget/2, budget, min(0.25, 1.5*budget)}):
        state = x if b == budget else net.equilibrium(b/(1-b))[0]
        stress[b] = {i: charts[i].read(state[i]) for i in ids}
    directions = []
    for i, j in (ids, ids[::-1]):
        receiver, donor = charts[i], charts[j]
        ch = net.channels[j, i]
        trials = [dict(budget=b, fit=values[i]['fit'], bounds=values[i]['weight_bounds'])
                  for b, values in stress.items()]
        lower, upper = min(t['bounds'][0] for t in trials), max(t['bounds'][1] for t in trials)
        result = stress[budget][i]
        directions.append(dict(
            source=j, receiver=i, **result, day_role=god(donor.day, receiver.day),
            roles=receiver.view_of(donor), slots=ch.ledger, passed=ch.passed,
            by_pillar=_attribution(receiver, ch, x[j], ratio),
            stress=trials, stress_sign=1 if lower > EPS else -1 if upper < -EPS else 0,
            supply=receiver.supply_from(donor), discrete_probe=receiver.joint_probe(donor)))
    a, b = ids
    return dict(ids=list(ids), scenario='isolated_mutual_unit', directions=directions, convergence=convergence,
                summary=summary([d['fit'] for d in directions]),
                day_pillars=[charts[i].pillars[2] for i in ids],
                relations=[e.record() for e in structure.relations(a, b)],
                sweep=_sweep(net, charts, ratio))


def group(structure, contacts, ratio):
    charts = structure.charts
    rows = weights(charts, contacts)
    net = Network(structure, rows, explain=True)
    x, check = net.equilibrium(ratio)
    no_relay = net.target(net.zero, ratio)
    no_triples = Network(structure, rows, triples=False).equilibrium(ratio)[0] if net.triples else x
    people = {}
    for i, chart in charts.items():
        result = chart.read(x[i])
        people[i] = dict(**result, three_way_effect=result['fit']-chart.fit(no_triples[i]),
                         relay_effect=result['fit']-chart.fit(no_relay[i]))
    removals = []
    if len(charts) >= 3:
        for removed in charts:
            rest = [i for i in charts if i != removed]
            frozen = {i: {j: w for j, w in rows[i].items() if j != removed} for i in rest}
            rebuilt = weights(rest, contacts)

            def difference(matrix):
                without = Network(structure, matrix).equilibrium(ratio)[0]
                return {i: people[i]['fit']-charts[i].fit(without[i]) for i in rest}

            held = difference(frozen)
            reallocated = held if frozen == rebuilt else difference(rebuilt)
            removals.append(dict(removed=removed, frozen=held, renormalized=reallocated))
    gains = [v['fit'] for v in people.values()]
    # Only channels with a genuine third party need an additional slot ledger.
    changed = [dict(source=j, receiver=i, passed=ch.passed, slots=ch.ledger)
               for (j, i), ch in net.channels.items() if ch is not structure.channels.get((j, i))]
    return dict(people=people, contacts=contacts, weights=rows, convergence=check,
                triples=net.triples, joint_channels=changed,
                min_fit=min(gains), mean_fit=fsum(gains)/len(gains), removals=removals)


def _hours(pillars, zi):
    if len(pillars) != 3:
        return [tuple(pillars)]
    # GX admits an early and a late 子 stem for a fixed civil day under split-zi.
    start = 2*(gx.STEMS.index(pillars[2][0]) % 5)
    stems = [(start+i) % 10 for i in range(12)]
    if zi == 'split-zi':
        stems.append((start+2) % 10)
    return [(*pillars, gx.STEMS[s]+b) for s, b in zip(stems, gx.BRANCHES+'子')]


def hour_range(left, right, ratio, zi='split-zi'):
    """No weights over possible birth hours, no midpoint imputation."""
    ids = [p['id'] for p in (left, right)]
    options = [[Chart(p['id'], q) for q in _hours(p['pillars'], zi)] for p in (left, right)]
    samples = []
    for a in options[0]:
        for b in options[1]:
            charts = {a.id: a, b.id: b}
            net = Network(Structure(charts), weights(ids))
            x = net.equilibrium(ratio)[0]
            samples.append(dict(hours=[a.pillars[3], b.pillars[3]],
                                fit={i: charts[i].fit(x[i]) for i in ids}))
    ranges = {}
    for i in ids:
        values = [s['fit'][i] for s in samples]
        ranges[i] = dict(low=min(values), high=max(values), signs=sorted(set(map(sign, values))))
    return dict(ids=ids, status='hour_range', scenario='isolated_mutual_unit', samples=samples, ranges=ranges)
