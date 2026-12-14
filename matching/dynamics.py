"""Directed, bounded ten-channel dynamics with simultaneous updates and shared exposures."""
from itertools import combinations
from math import fsum

from .charts import ZERO
from .interactions import pair_edges, three_edges, transmit


def distance(a, b):
    return max(fsum(abs(x-y) for x, y in zip(a[i], b[i])) for i in a)


def weights(ids, contacts=None):
    """Weights are receiver rows. Removing a person frees only their actual contact share."""
    rows = {i: {} for i in ids}
    if contacts is None:
        contacts = [(j, i, 1.) for i in ids for j in ids if j != i]
    for j, i, value in contacts:
        if value and j in rows and i in rows:
            rows[i][j] = value
    for i, row in rows.items():
        denom = max(1., fsum(row.values()))
        rows[i] = {j: row[j]/denom for j in sorted(row)}
    return rows


class Structure:
    """Cache position-level facts within one observation, independent of the active roster."""

    def __init__(self, charts):
        self.charts = charts
        self.edges = {}
        self.channels = {}

    def relations(self, *ids):
        key = tuple(sorted(ids))
        if key not in self.edges:
            make = pair_edges if len(key) == 2 else three_edges
            self.edges[key] = list(make(*(self.charts[i] for i in key)))
        return self.edges[key]

    def channel(self, source, target, extra=(), explain=False):
        if not extra and (source, target) in self.channels:
            return self.channels[source, target]
        edges = [(e, 1.) for e in self.relations(source, target)]
        ch = transmit(self.charts[source], self.charts[target], [*edges, *extra], ledger=explain or not extra)
        if not extra:
            self.channels[source, target] = ch
        return ch


class Network:
    def __init__(self, structure, rows, *, triples=True, explain=False):
        self.rows = rows
        self.zero = dict.fromkeys(rows, ZERO)
        self.channels = {}
        self.triples = []
        for i, row in rows.items():
            extra = {j: [] for j in row}
            if triples:
                for j, k in combinations(row, 2):
                    for edge in structure.relations(i, j, k):
                        # Both sources reach i in this frame. No j <-> k contact is inferred.
                        extra[j].append((edge, row[k]))
                        extra[k].append((edge, row[j]))
                        self.triples.append(dict(receiver=i, sources=[j, k], joint_weight=row[j]*row[k],
                                                 **edge.record()))
            for j in row:
                self.channels[j, i] = structure.channel(j, i, extra[j], explain)

    def target(self, x, ratio, masses=None):
        """What reaches each receiver this round, before its own memory update."""
        if masses is None:
            masses = {i: fsum(v) for i, v in x.items()}
        out = {}
        for i, row in self.rows.items():
            acc = [0.] * 10
            for j, w in row.items():
                ch = self.channels[j, i]
                scale = ratio*w/(1+masses[j])
                for s, direct in enumerate(ch.vector):
                    acc[s] += scale*(direct + ch.passed*x[j][s])
            out[i] = tuple(acc)
        return out

    def step(self, x, ratio):
        fresh = self.target(x, ratio)
        return {i: tuple((a+b)/2 for a, b in zip(x[i], fresh[i])) for i in x}

    def equilibrium(self, ratio):
        """The equilibrium mass is known. Solve the remaining affine fixed point by iteration."""
        masses = {i: ratio * fsum(w*self.channels[j, i].passed for j, w in row.items())
                  for i, row in self.rows.items()}
        x = self.zero
        for count in range(1, 65):
            nxt = self.target(x, ratio, masses)
            if distance(nxt, x) < 1e-13:
                residual = distance(self.target(nxt, ratio), nxt)
                return nxt, dict(iterations=count, residual=residual,
                                 error_bound=residual/(1-2*ratio), contraction=0.5+ratio)
            x = nxt
        raise ArithmeticError('定点迭代超出收缩界')
