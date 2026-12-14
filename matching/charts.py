"""Single-person boundaries and GX readouts. No cross-person pillar insertion."""
from dataclasses import dataclass
from functools import cached_property
from itertools import permutations
import json
from math import fsum

from .bridge import ROOT, gx, rc

CELLS = json.loads((ROOT / 'gx/rules/universal_source_locations.json').read_text())['cells']
UTILITY = ('尊', '佐', '寒暖', '结构', '承载')
ZERO = (0.,) * 10


def god(stem, day):
    return rc._stem(stem, day)['ten_god']


@dataclass(frozen=True)
class Atom:
    person: str
    slot: int
    layer: str
    symbol: str
    parts: tuple  # (stem index, directly retained mass) for one stem or one whole branch
    mass: float

    def ref(self):
        return [self.person, '年月日时'[self.slot] + ('干' if self.layer == 'S' else '支'), self.symbol]


class Chart:
    """GX owns intra-chart interactions. Each retained quantity has exactly one owner."""

    def __init__(self, person, pillars):
        self.id = person
        self.pillars = tuple(pillars)
        _, slots = gx.validate_and_normalize_pillars(self.pillars)
        trace = {}
        base = gx._evaluate_normalized(slots, (), trace=trace)
        self.day = base['day_stem']
        self.month = base['natal_month']
        self.flow = slots[6][1] if slots[6] else None
        self.u = tuple(map(float, base['u']))
        self.exact_j = base['J']
        self.base = gx._score_network(self.u, self.day, self.month, self.flow)
        self.weights = tuple(map(float, base['regime_weights']))
        parts = {}
        for slot, layer, stem, amount in trace['retained']:
            if slot < 4:
                parts.setdefault((slot, layer), []).append((stem, float(amount)))
        self.atoms = tuple(
            Atom(person, slot, layer, slots[slot][0 if layer == 'S' else 1], tuple(items),
                 fsum(mass for _, mass in items))
            for (slot, layer), items in parts.items()
        )
        self.stems, self.branches = self.atoms[:4], self.atoms[4:]
        self.mass = fsum(a.mass for a in self.atoms)

    def score(self, signal):
        u = [v + self.mass * s for v, s in zip(self.u, signal)]
        return gx._score_network(u, self.day, self.month, self.flow)

    def gain(self, signal):
        return float(self.score(signal)['J'] - self.base['J'])

    def _contrasts(self, signal):
        # Rotate whole yin-yang pairs after transmission. No fictitious chart is cast.
        trial = self.score(signal)
        rotations = [trial] + [self.score(signal[k:]+signal[:k]) for k in (2, 4, 6, 8)]
        control = fsum(r['J'] - self.base['J'] for r in rotations)/5
        return trial, rotations, control

    def fit(self, signal):
        trial, _, control = self._contrasts(signal)
        return float(trial['J'] - self.base['J']) - max(0., control)

    def read(self, signal):
        """Outperform both no contact and an equal-dose phase rotation reference."""
        trial, rotations, control = self._contrasts(signal)
        actual = trial['utilities']
        reference = [fsum(col)/5 for col in zip(*(s['utilities'] for s in rotations))]
        baseline = float(self.base['J'])
        delta = float(trial['J'] - baseline)
        aligned = delta - control
        contrasts = []
        for other, value in ((self.base['utilities'], delta), (reference, aligned)):
            diff = [float(a-b) for a, b in zip(actual, other)]
            terms = {name: w*d for name, w, d in zip(UTILITY, self.weights, diff)}
            radius = (max(diff) - min(diff))/40
            contrasts.append((terms, value-radius, value+radius))
        # min over both comparators. The upper endpoint is a conservative envelope.
        bounds = [min(c[k] for c in contrasts) for k in (1, 2)]
        return dict(delta=delta, rotation_delta=control, fit=min(delta, aligned),
                    comparator='solo' if delta <= aligned else 'rotations',
                    terms=contrasts[0 if delta <= aligned else 1][0],
                    weight_bounds=bounds, signal=list(signal), added_mass=self.mass*fsum(signal))

    @cached_property
    def ranking(self):
        return gx.rank_all_32(self.pillars, k=1)

    @property
    def plans(self):
        return [r['elements'] for r in self.ranking['directions'] if r['pure'] and r['elements']]

    def supply_from(self, donor):
        """A separate finite assignment test. Only one use per rooted visible position."""
        if not self.plans:
            return dict(status='no_additional_need', plans=[])
        roots = {s//2 for a in donor.branches for s, mass in a.parts if mass > 0}
        slots = [(a.slot, a.parts[0][0]//2) for a in donor.stems if a.parts[0][0]//2 in roots]
        results = []
        for plan in self.plans:
            solutions = []
            for candidate in permutations(slots, len(plan)):
                paths = []
                for (slot, elem), target in zip(candidate, plan):
                    if target not in (gx.ELEMENTS[elem], gx.ELEMENTS[(elem+1) % 5]):
                        break
                    paths.append(['年月日时'[slot], gx.ELEMENTS[elem], target])
                else:
                    solutions.append(paths)
            # Show all tied ways of using the fewest indirect (生) paths.
            cost = lambda route: sum(a != b for _, a, b in route)
            best = min(map(cost, solutions), default=None)
            results.append(dict(elements=plan, routes=[r for r in solutions if cost(r) == best]))
        status = 'covered' if any(r['routes'] for r in results) else 'known_zero'
        return dict(status=status, plans=results)

    def profile(self):
        """Retain joint plans and ties. An empty eligible set is a result of its own."""
        ranking = self.ranking
        cell = CELLS[self.day + self.month]
        plans = self.plans
        return dict(id=self.id, pillars=list(self.pillars), day=self.day, month=self.month,
                    base_j=float(self.base['J']), u=list(self.u), retained_mass=self.mass,
                    rule=ranking['rule_id'], primary=self.base['primary_god'],
                    secondary=self.base['secondary_god'],
                    reference={k: cell[k] for k in ('source', 'section', 'passage_id', 'relationship')},
                    plans=plans, need='alternatives' if plans else 'no_additional_need',
                    actions=[dict(name=a['name'], delta=float(a['delta_J'])) for a in ranking['actions']])

    def view_of(self, donor):
        """See every visible and hidden stem through both day masters."""
        rows = []
        for a in donor.atoms:
            for stem, amount in a.parts:
                symbol = gx.STEMS[stem]
                own = '日主' if (a.layer, a.slot) == ('S', 2) else god(symbol, donor.day)
                rows.append(dict(at=a.ref()[1], symbol=a.symbol, stem=symbol,
                                 native=own, seen_as=god(symbol, self.day), mass=amount))
        return rows

    def joint_probe(self, donor):
        """Separate GX discrete counterfactual. Its units differ from the trajectory input."""
        actions = sorted({2*gx.STEMS.index(s) for s, _ in donor.pillars[:4]} |
                         {20+gx.BRANCHES.index(b) for _, b in donor.pillars[:4]})
        trial = gx.evaluate_state(self.pillars, actions)
        return dict(actions=[gx.ACTION_CATALOG_32[i]['name'] for i in actions],
                    delta=float(trial['J'] - self.exact_j))
