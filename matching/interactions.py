"""Cross-person interactions at real pillar positions. No scoring by counting labels."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, product
from math import fsum

from .bridge import gx
from .charts import Atom

NAMES = dict(stem_comb='五合', branch_comb='六合', clash='六冲', punish='相刑',
             self_punish='同支自刑候选', harm='六害', **{'break': '相破'},
             three_punish='三刑', three_harmony='三合', three_meeting='三会')
TRIPLES = {symbols: (kind, value[0])
           for kind, table in [('three_harmony', gx.THREE_HARMONY), ('three_meeting', gx.THREE_MEETING)]
           for symbols, value in table.items()}
TRIPLES.update({s: ('three_punish', None) for s in gx.THREE_PUNISH})


@dataclass(frozen=True)
class Edge:
    kind: str
    atoms: tuple[Atom, ...]
    target: int | None = None

    def record(self):
        return dict(kind=self.kind, name=NAMES[self.kind], at=[a.ref() for a in self.atoms],
                    candidate=gx.ELEMENTS[self.target] if self.target is not None else None)

    def request(self, atom):
        # GX harmonic allocation, cross-person distance fixed at 1/2.
        harmonic = len(self.atoms) / fsum(1/a.mass for a in self.atoms)
        return float(gx.BASE_RATES[self.kind]) * 0.5 * harmonic / atom.mass


def branch_rules(a, b):
    pair = frozenset((a, b))
    if pair in gx.SIX_COMB:
        yield 'branch_comb', gx.SIX_COMB[pair]
    if a == b and a in gx.SELF_PUNISH:
        yield 'self_punish', None
    for kind, table in [('clash', gx.SIX_CLASH), ('punish', gx.PUNISH_PAIRS),
                        ('harm', gx.SIX_HARM), ('break', gx.SIX_BREAK)]:
        if pair in table:
            yield kind, None


def _triple(atoms):
    rule = TRIPLES.get(frozenset(a.symbol for a in atoms))
    if rule:
        yield Edge(rule[0], atoms, rule[1])


def pair_edges(a, b):
    for x, y in product(a.stems, b.stems):
        lo, hi = sorted(gx.STEMS.index(s) for s in (x.symbol, y.symbol))
        if hi-lo == 5:
            yield Edge('stem_comb', (x, y), (lo+2) % 5)
    for x, y in product(a.branches, b.branches):
        for kind, target in branch_rules(x.symbol, y.symbol):
            yield Edge(kind, (x, y), target)
    # Two positions in one chart, one in the other. Intra-chart triples already belong to GX.
    for left, right in ((a, b), (b, a)):
        for x, y in combinations(left.branches, 2):
            for z in right.branches:
                yield from _triple((x, y, z))


def three_edges(a, b, c):
    for atoms in product(a.branches, b.branches, c.branches):
        yield from _triple(atoms)


def _witnesses(receiver, edge):
    """Redirect only to the receiver's non-participating, seasonally supported visible stems."""
    e = edge.target
    if e is None:
        return ()
    season = gx.SEASON_BY_BRANCH[receiver.month][e]
    if receiver.flow:
        season = (2*season + gx.SEASON_BY_BRANCH[receiver.flow][e])/3
    roots = fsum(amount for a in receiver.branches for s, amount in a.parts if s//2 == e)
    if not (season > 1 or (season >= 0.75 and roots >= 0.75)):
        return ()
    return tuple(a for a in receiver.stems if a not in edge.atoms and a.parts[0][0]//2 == e)


@dataclass
class Channel:
    vector: tuple
    passed: float
    ledger: list
    pillars: tuple


def transmit(donor, receiver, weighted_edges, *, ledger=False):
    """Allocate a single budget per donor slot across all competing requests."""
    requests = defaultdict(list)
    for edge, factor in weighted_edges:
        witnesses = _witnesses(receiver, edge)
        for a in edge.atoms:
            if a.person == donor.id:
                requests[a].append((edge, factor*edge.request(a), witnesses))
    columns = [[0.] * 10 for _ in range(4)]
    rows = []
    for a in donor.atoms:
        out = columns[a.slot]
        total = fsum(r for _, r, _ in requests[a])
        allocated = min(2/3, total)
        for s, mass in a.parts:
            out[s] += mass * (1-allocated)
        converted = 0.
        details = []
        for edge, r, witnesses in requests[a]:
            share = allocated * r / total
            if witnesses:
                converted += share
                denom = fsum(w.mass for w in witnesses)
                for w in witnesses:
                    out[w.parts[0][0]] += a.mass * share * w.mass / denom
            if ledger:
                details.append(dict(**edge.record(), fraction=share,
                                    witnesses=[w.ref() for w in witnesses]))
        if ledger:
            rows.append(dict(at=a.ref(), mass=a.mass, direct=1-allocated, redirected=converted,
                             held=max(0., allocated-converted), requests=details))
    pillars = tuple(tuple(x/donor.mass for x in col) for col in columns)
    v = tuple(map(fsum, zip(*pillars)))
    return Channel(v, fsum(v), rows, pillars)
