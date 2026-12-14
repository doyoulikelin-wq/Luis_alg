"""Deterministic structural experiments, never relationship labels or training data."""
from collections import Counter
from itertools import product
import json
from math import fsum
from random import Random

from .bridge import gx
from .charts import Chart
from .dynamics import Network, Structure, distance, weights
from .experiments import sign


def grid():
    """A fixed sample over the Cartesian product of all day stems and natal months."""
    rng = Random(1212)
    charts = []
    for d, month in product(range(10), range(12)):
        year = rng.choice(gx.JIAZI_60)
        day = gx.JIAZI_60[d + 10*rng.randrange(6)]
        hour = rng.randrange(12)
        m = (gx.STEMS.index(year[0])*2 + 2 + (month-2) % 12) % 10
        h = (d*2+hour) % 10
        p = [year, gx.STEMS[m]+gx.BRANCHES[month], day, gx.STEMS[h]+gx.BRANCHES[hour]]
        charts.append(Chart(str(len(charts)), p))
    rng.shuffle(charts)
    return charts


def run():
    charts = grid()
    pairs = Counter()
    checks = Counter()
    ratio = 1/9
    max_residual = max_replay = max_mass_error = 0.
    # A cycle with five forward neighbours gives each person ten distinct partners.
    for k, a in enumerate(charts):
        for offset in range(1, 6):
            b = charts[(k+offset) % len(charts)]
            nodes = {a.id: a, b.id: b}
            net = Network(Structure(nodes), weights(nodes))
            x, info = net.equilibrium(ratio)
            max_residual = max(max_residual, info['residual'])
            effects = []
            for i, j in ((a.id, b.id), (b.id, a.id)):
                chart = nodes[i]
                mass = fsum(x[i])
                max_mass_error = max(max_mass_error, abs(mass-ratio*net.channels[j, i].passed))
                r = chart.read(x[i])
                effects.append(sign(r['fit']))
                checks['raw_positive'] += sign(r['delta']) > 0
                checks['uniform_positive'] += sign(chart.gain([mass/10]*10)) > 0
                checks['fit_positive'] += sign(r['fit']) > 0
                checks['weight_envelope_crosses_zero'] += r['weight_bounds'][0] <= 0 <= r['weight_bounds'][1]
            pairs[str(tuple(sorted(effects)))] += 1
    for pos in range(0, len(charts), 3):
        nodes = {c.id: c for c in charts[pos:pos+3]}
        net = Network(Structure(nodes), weights(nodes))
        eq, _ = net.equilibrium(ratio)
        state = net.zero
        for _ in range(80):
            state = net.step(state, ratio)
        max_replay = max(max_replay, distance(eq, state))
        off = Network(Structure(nodes), net.rows, triples=False).equilibrium(ratio)[0]
        checks['groups_with_three_person_edges'] += bool(net.triples)
        checks['groups_changed_by_three_person_edges'] += any(
            sign(c.fit(eq[i])-c.fit(off[i])) != 0 for i, c in nodes.items())
    return dict(cells=len({(c.day, c.month) for c in charts}), pairs=sum(pairs.values()),
                patterns=dict(pairs), trios=len(charts)//3, checks=dict(checks),
                max_residual=max_residual, max_mass_error=max_mass_error, max_replay_error=max_replay)


if __name__ == '__main__':
    print(json.dumps(run(), indent=2))
