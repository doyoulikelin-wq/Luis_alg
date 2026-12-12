"""Reprice exact GX actions independently of the offline comparison code."""
from fractions import Fraction as F
from itertools import permutations
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import y1212_compare as c
from y1212_compare import y, gx


class Comparison(unittest.TestCase):
    p = ['庚午', '甲申', '戊午', '癸亥']

    @classmethod
    def setUpClass(cls):
        cls.trials = c.compare(cls.p)['trials']

    def test_repricing_matches_full_gx_rerun(self):
        month = self.p[1][1]
        for name, pair in c.STRESS.items():
            weights = list(gx.REGIME_WEIGHTS_BY_MONTH[month])
            if pair:
                weights[pair[0]] += F(1, 40)
                weights[pair[1]] -= F(1, 40)
            with patch.dict(gx.REGIME_WEIGHTS_BY_MONTH, {month: tuple(weights)}):
                _, actual = y.scores(self.p)
            for k in ('K3', 'K5', 'K7'):
                expected = {g: actual['polarity'][g][k] for g in actual['ranks']}
                self.assertEqual(self.trials[name]['labels'][k], expected)

    def test_five_component_envelope_matches_twenty_transfers(self):
        base = gx.evaluate_state(self.p)
        for i in range(32):
            alt = gx.evaluate_state(self.p, (i,))
            du = [v-w for v, w in zip(alt['utilities'], base['utilities'])]
            d = alt['J'] - base['J']
            radius = c._radius((d, *du))
            vertices = []
            for a,b in permutations(range(5), 2):
                w = list(base['regime_weights'])
                w[a] += F(1,40)
                w[b] -= F(1,40)
                vertices.append(sum(x*v for x,v in zip(w,du)))
            self.assertEqual((d-radius, d+radius), (min(vertices), max(vertices)))
        # Exactly touching zero must stay undecided, even for same-sign increments.
        edge = (F(1,40), F(1), F(0), F(0), F(0), F(0))
        labels, _ = c._classify({0:edge, 1:edge}, {0:[edge]*3}, ['七杀'], None)
        self.assertEqual(labels['五项复核']['七杀'], '待核')

    def test_k5_branches_and_wealth_uncertainty(self):
        t = self.trials['原权重']
        for gender in ('male', 'female', 'unknown'):
            rows = y.review(self.p, gender)['rows']
            expected = [r['key'] for r in rows if r['key'] in c.BRANCHES and r['simulation']=='T']
            self.assertEqual(t['hits']['K5'][gender], expected)
        self.assertNotIn('财忌', y.preference_facts({'偏财':'待核','正财':'忌'}))
        self.assertTrue(y.preference_facts({'正财':'忌'})['财忌'])
        self.assertFalse(y.preference_facts({'偏财':'喜','正财':'忌'})['财忌'])

    def test_natal_presence_and_display_are_separate(self):
        trial = self.trials['原权重']
        for m in c.METHODS:
            self.assertNotIn('正官',trial['labels'][m])
        for m in c.METHODS[-2:]:
            before = dict(trial['labels'][m])
            three, seven = (c.focus(trial,m,k) for k in (3,7))
            for d in ('喜','忌'):
                self.assertLessEqual(set(three[d]),set(seven[d]))
            self.assertEqual(trial['labels'][m],before)
        with self.assertRaises(ValueError):
            c.compare(self.p[:3])
