"""Paired, marginal and flow contrasts for offline directional label studies."""
from math import fsum

from .bridge import gx
from .charts import Chart, UTILITY
from .dynamics import Network, Structure, weights
from .interactions import branch_rules

CORE = ('delta', 'fit', *UTILITY)
ROLES = ('比劫', '食伤', '财', '官杀', '印')
LINKS = ('五合', '六合', '六冲')


def _features(chart, signal, peers):
    """Measure each endpoint before differencing, including receiver interactions."""
    read = chart.read(signal)
    actual = chart.score(signal)['utilities']
    terms = {key: w * float(a - b) for key, w, a, b in
             zip(UTILITY, chart.weights, actual, chart.base['utilities'])}
    values = dict(delta=read['delta'], fit=read['fit'], **terms)
    element = gx.STEMS.index(chart.day) // 2
    support = 2 * float(chart.base['rho']) - 1
    heat = float(chart.base['theta'])
    for offset, name in enumerate(ROLES):
        k = 2 * ((element + offset) % 5)
        amount = signal[k] + signal[k + 1]
        values[name] = amount
        values[name + '×强弱'] = amount * support
    values['火×寒暖'] = (signal[2] + signal[3]) * heat
    values['水×寒暖'] = (signal[8] + signal[9]) * heat
    values['暖度输入×寒暖'] = heat * fsum(
        float(w) * s for w, s in zip(gx.STEM_THERMAL_WEIGHTS, signal))
    links = dict.fromkeys(LINKS, 0.)
    for other, weight in peers:
        a, b = (gx.STEMS.index(c.day) for c in (chart, other))
        rules = {kind for kind, _ in branch_rules(chart.pillars[2][1], other.pillars[2][1])}
        links['五合'] += weight * (abs(a-b) == 5)
        links['六合'] += weight * ('branch_comb' in rules)
        links['六冲'] += weight * ('clash' in rules)
    for key, share in links.items():
        values[key] = share * fsum(signal)
    return values


def _endpoint(people, flow, ratio):
    ids = 'ABCD'[:len(people)]
    suffix = () if flow is None else (None, *flow)
    charts = {i: Chart(i, (*p, *suffix)) for i, p in zip(ids, people)}
    rows = weights(ids)
    x, check = Network(Structure(charts), rows).equilibrium(ratio)
    readings = {
        i: _features(charts[i], x[i], [(charts[j], w) for j, w in rows[i].items()])
        for i in 'AB'
    }
    return readings, check['residual']


def contrast(people, *, flow=None, budget=0.10):
    """First two receivers. Compare against solo, before the last join, or natal."""
    if not isinstance(people, (list, tuple)) or len(people) not in (2, 3, 4):
        raise ValueError('对照实验需要两至四位成员，依次为 A、B、C、D')
    if not all(isinstance(p, (list, tuple)) and len(p) == 4 for p in people):
        raise ValueError('每人需要完整本命四柱')
    if flow is not None and (len(people) != 2 or not isinstance(flow, (list, tuple))
                             or len(flow) != 4 or None in flow):
        raise ValueError('共同流盘对照仅接受两人和完整的流年、月、日、时')
    if type(budget) not in (float, int) or not 0 <= budget <= 0.25:
        raise ValueError('budget 须在 0 至 0.25 之间')
    ratio = budget / (1 - budget)
    after, residual = _endpoint(people, flow, ratio)
    if flow is None and len(people) == 2:
        return dict(kind='solo', receivers=after, residual=residual)
    prior = people if flow is not None else people[:-1]
    before, other_residual = _endpoint(prior, None, ratio)
    changes = {i: {k: v - before[i][k] for k, v in after[i].items()} for i in 'AB'}
    return dict(kind='flow' if flow is not None else 'join', receivers=changes,
                residual=max(residual, other_residual))
