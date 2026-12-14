"""Verify that labels compare the intended counterfactual on the same receiver."""
from math import fsum
import unittest

from matching.charts import Chart, UTILITY
from matching.contrast import contrast
from matching.dynamics import Structure
from matching.experiments import group

PEOPLE = [s.split() for s in ('壬子 癸卯 甲寅 丙寅', '辛酉 丁酉 乙卯 丁亥',
                               '戊辰 庚申 丙午 己丑', '癸卯 甲寅 壬子 庚子')]
FLOW = ['丙午', '庚寅', '壬子', '庚子']


def reference(people, flow=None):
    charts = {i: Chart(i, p + ([None] + flow if flow else []))
              for i, p in zip('ABCD', people)}
    return group(Structure(charts), None, 1/9)


class ContrastTests(unittest.TestCase):
    def test_solo_join_and_reallocated_contact(self):
        prior = {}
        for n in (2, 3, 4):
            people = PEOPLE[:n]
            after = reference(people)
            result = contrast(people)
            self.assertEqual(result['kind'], 'solo' if n == 2 else 'join')
            self.assertLess(result['residual'], 1e-11)
            for i, entry in result['receivers'].items():
                for key in ('delta', 'fit'):
                    expected = after['people'][i][key] - prior.get(i, {}).get(key, 0)
                    self.assertAlmostEqual(entry[key], expected, places=12)
                self.assertAlmostEqual(fsum(entry[u] for u in UTILITY), entry['delta'])
                if n > 2:
                    removal = after['removals'][-1]
                    self.assertAlmostEqual(removal['renormalized'][i], entry['fit'])
            prior = after['people']

    def test_flow_is_difference_of_relative_gains(self):
        people = PEOPLE[:2]
        result = contrast(people, flow=FLOW)
        self.assertEqual(result['kind'], 'flow')
        solo = reference(people)['people']
        timed = reference(people, FLOW)['people']
        reverse = contrast(people[::-1], flow=FLOW)
        for i, other in zip('AB', 'BA'):
            for key in ('delta', 'fit'):
                actual = result['receivers'][i][key]
                self.assertAlmostEqual(actual, timed[i][key] - solo[i][key])
                self.assertAlmostEqual(actual, reverse['receivers'][other][key])

    def test_zero_budget_and_incompatible_contrasts(self):
        for n in (2, 3, 4):
            r = contrast(PEOPLE[:n], budget=0)
            for values in r['receivers'].values():
                self.assertTrue(all(abs(v) < 1e-12 for v in values.values()))
        for people, flow in ((PEOPLE, FLOW), (PEOPLE[:2], [None]*4),
                             (PEOPLE[:2], FLOW[:3]), (PEOPLE[:1], None)):
            with self.assertRaises(ValueError):
                contrast(people, flow=flow)
