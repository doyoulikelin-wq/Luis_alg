"""Algebraic invariants and falsifying examples for the coupled system."""
from itertools import product
from math import fsum
from random import Random
import unittest

from matching.benchmark import grid
from matching.bridge import gx
from matching.charts import Chart, ZERO
from matching.dynamics import Network, Structure, distance, weights
from matching.experiments import group
from matching.interactions import branch_rules

ABC = {'A': '壬子 癸卯 甲寅 丙寅', 'B': '辛酉 丁酉 乙卯 丁亥', 'C': '戊辰 庚申 丙午 己丑'}


class NetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.charts = {i: Chart(i, p.split()) for i, p in ABC.items()}
        cls.s = Structure(cls.charts)

    def test_closed_form_mass_contraction_and_independent_replay(self):
        rng = Random(709)
        for contacts in (None, [], [('C','A',.3), ('B','C',1), ('A','C',.4)]):
            net = Network(self.s, weights(ABC, contacts))
            for r in (0., 1/9, 1/3):
                eq, info = net.equilibrium(r)
                self.assertLess(info['error_bound'], 1e-11)
                state = {i: tuple(rng.random()/30 for _ in ZERO) for i in ABC}
                for i, row in net.rows.items():
                    mass = r*fsum(w*net.channels[j, i].passed for j, w in row.items())
                    self.assertAlmostEqual(fsum(eq[i]), mass, places=12)
                    self.assertGreaterEqual(min(eq[i]), 0.)
                    self.assertLessEqual(mass, r+1e-14)
                for _ in range(100):
                    nxt = net.step(state, r)
                    self.assertLessEqual(distance(nxt, eq), (0.5+r)*distance(state, eq)+2e-13)
                    state = nxt
                self.assertLess(distance(state, eq), 1e-12)
                if contacts == [] or r == 0:
                    self.assertEqual(eq, net.zero)

    def test_relay_is_causal_and_cannot_pass_a_missing_edge(self):
        net = Network(self.s, weights(ABC, [('A','B',1), ('B','C',1)]))
        isolated = Network(self.s, weights(ABC, [('B','C',1)]))
        x, y = net.zero, isolated.zero
        x, y = net.step(x, 1/9), isolated.step(y, 1/9)
        self.assertEqual(x['C'], y['C'])
        x, y = net.step(x, 1/9), isolated.step(y, 1/9)
        self.assertNotEqual(x['C'], y['C'])
        self.assertEqual(x['A'], ZERO)
        self.assertAlmostEqual(fsum(x['C']), fsum(y['C']))

    def test_joint_triple_requires_two_incoming_contacts(self):
        edges = [('B','A',.4), ('C','A',.2)]
        net = Network(self.s, weights(ABC, edges))
        self.assertTrue(net.triples)
        self.assertEqual({t['receiver'] for t in net.triples}, {'A'})
        self.assertTrue(all(abs(t['joint_weight']-.08)<1e-14 for t in net.triples))
        self.assertTrue(any({v[2] for v in t['at']} == set('寅卯辰') for t in net.triples))
        a = net.equilibrium(1/9)[0]
        b = Network(self.s, net.rows, triples=False).equilibrium(1/9)[0]
        self.assertGreater(distance(a, b), 1e-5)
        for e in edges:
            no = Network(self.s, weights(ABC, [e]))
            self.assertEqual(no.triples, [])

    def test_removal_changes_sign_if_exposure_is_reallocated(self):
        g = group(self.s, None, 1/9)
        result = next(r for r in g['removals'] if r['removed']=='B')
        self.assertGreater(result['frozen']['A'], 0)
        self.assertLess(result['renormalized']['A'], 0)
        frozen = group(self.s, [(j,i,.5) for i in ABC for j in ABC if i!=j], 1/9)
        self.assertEqual(frozen['weights'], g['weights'])
        self.assertEqual(frozen['people'], g['people'])
        self.assertTrue(all(r['frozen']==r['renormalized'] for r in frozen['removals']))

    def test_slot_ledger_conserves_direct_redirected_and_held(self):
        net = Network(self.s, weights(ABC), explain=True)
        redirected = False
        for (j, i), channel in net.channels.items():
            self.assertEqual(len(channel.ledger), 8)
            total = 0.
            for a in channel.ledger:
                self.assertGreaterEqual(a['direct'], 1/3-1e-14)
                self.assertAlmostEqual(a['direct']+a['redirected']+a['held'], 1.)
                self.assertAlmostEqual(fsum(e['fraction'] for e in a['requests']), 1-a['direct'])
                redirects = [e for e in a['requests'] if e['witnesses']]
                self.assertAlmostEqual(fsum(e['fraction'] for e in redirects), a['redirected'])
                self.assertTrue(all(w[0]==i and w not in e['at'] for e in redirects for w in e['witnesses']))
                redirected |= bool(redirects)
                total += a['mass']*(1-a['held'])
            self.assertAlmostEqual(total, channel.passed*self.charts[j].mass)
        self.assertTrue(redirected)

    def test_simultaneous_rules_keep_multiple_labels_without_double_clash(self):
        def labels(a, b):
            return {kind for kind, _ in branch_rules(a, b)}
        for a, b in product(gx.BRANCHES, repeat=2):
            self.assertEqual(labels(a,b), labels(b,a))
        self.assertEqual(labels('巳','申'), {'branch_comb','punish'})
        self.assertEqual(labels('寅','巳'), {'harm','punish'})
        self.assertEqual(labels('戌','未'), {'punish','break'})
        self.assertEqual(labels('寅','申'), {'clash'})
        self.assertEqual(labels('丑','未'), {'clash'})
        self.assertEqual(labels('辰','辰'), {'self_punish'})


class NumericTests(unittest.TestCase):
    def test_all_120_cells_and_exact_rational_counterfactual(self):
        charts = grid()
        self.assertEqual(len({(c.day,c.month) for c in charts}),120)
        for c in charts:
            self.assertEqual(len(c.atoms), 8)
            self.assertGreater(c.mass, 0)
            self.assertEqual(c.fit(ZERO), 0)
            self.assertAlmostEqual(float(c.exact_j), float(c.base['J']), places=13)
            # A known rational perturbation in one stem, independently replayed in exact GX.
            base = gx.evaluate_state(c.pillars)
            v = list(base['u'])
            v[4] += gx.F(1,10)
            trial = gx._score_network(v, c.day, c.month, None)
            signal = [0.]*10
            signal[4] = .1/c.mass
            self.assertAlmostEqual(c.gain(signal), float(trial['J']-base['J']), places=13)

    def test_rotation_reference_preserves_yin_yang_and_total(self):
        c = Chart('A', ABC['A'].split())
        x = [.01,.02,.03,.04,0,0,0,0,0,0]
        r = c.read(x)
        values = [c.gain(x[k:]+x[:k]) for k in (0,2,4,6,8)]
        self.assertAlmostEqual(r['rotation_delta'], fsum(values)/5)
        self.assertAlmostEqual(r['fit'], values[0]-max(0., fsum(values)/5))
        self.assertAlmostEqual(r['fit'], fsum(r['terms'].values()))
        self.assertLessEqual(c.fit([.01]*10), 1e-14)
