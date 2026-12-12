"""Response curves are measured against GX, never against inferred life events."""
from fractions import Fraction as F
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from y1212_curve import Response, gx

A = ['庚午','甲申','戊午','癸亥']
FLOW = ['戊子','丙午','庚子','己未','甲戌']


class CurveTest(unittest.TestCase):
    def test_axis_excludes_day_owner_and_flow(self):
        # The only natal 甲 in this constructed input is the day stem itself.
        p = ['庚午','乙酉','甲午','庚午']
        for seq in (p, p+FLOW, p+[None]+FLOW[1:]):
            chart = Response(seq)
            self.assertEqual(chart.axis('甲')[0], 0)
            r = chart.curve('甲')
            self.assertEqual(r['span'][0], 0)
            self.assertEqual(r['points'][0], (0.,0.))
            self.assertRaises(ValueError,chart.exact,'甲',-F(1,20))
        self.assertRaises(ValueError,Response,A[:3])
        self.assertRaises(ValueError,Response,A+FLOW[:-1]+['壬戌'])

    def test_yin_yang_mix_and_endpoint_round_trip(self):
        chart = Response(['庚子','丁亥','壬子','辛丑'])
        q, weights = chart.axis('金')
        self.assertEqual(q, F(31,20))
        self.assertEqual(sum(w for _,w in weights), 1)
        for i,w in weights:
            self.assertEqual(w*q, chart.mass[i])
        self.assertEqual(chart.exact('金', -float(q)), chart.exact('金', -q))
        self.assertRaises(ValueError, chart.exact,'金',-q-F(1,100000))
        self.assertEqual(Response(['己卯','丙子','戊午','戊午']).axis('金'),
                         (0, ((6,F(1,2)),(7,F(1,2)))))

    def test_reversal_and_crossings_against_rational_scores(self):
        chart = Response(['癸卯','甲寅','戊申','癸丑'])
        r = chart.curve('癸')
        q = chart.axis('癸')[0]
        self.assertGreater(chart.exact('癸',-q/2),0)
        self.assertLess(chart.exact('癸',-3*q/4),0)
        self.assertEqual(r['edge'],'内点')
        self.assertAlmostEqual(1+r['peak'][0]/r['q'], .607296129, places=6)
        self.assertAlmostEqual(r['peak'][1],float(chart.exact('癸',r['peak'][0])),places=12)
        self.assertGreater(r['floor'],0)
        (a,b), = r['better']
        self.assertEqual(b,0)
        self.assertAlmostEqual(float(chart.exact('癸',a)),0,places=9)
        self.assertLess(chart.exact('癸',a-1e-5),0)
        self.assertGreater(chart.exact('癸',a+1e-5),0)

    def test_disjoint_intervals_do_not_bridge_a_valley(self):
        chart = Response(['壬辰','庚戌','丁酉','乙巳'])
        r = chart.curve('辛')
        (a,b),(c,d) = r['better']
        self.assertEqual([sgn for _,sgn in r['turns']], [1,-1,1])
        self.assertGreater(chart.exact('辛',(a+b)/2),0)
        self.assertLess(chart.exact('辛',(b+c)/2),0)
        self.assertGreater(chart.exact('辛',(c+d)/2),0)
        self.assertAlmostEqual(chart.curve('辛',steps=128)['peak'][0],r['peak'][0],places=5)

    def test_stem_reacts_but_hidden_probe_agrees(self):
        chart = Response(['庚寅','丙戌','辛卯','乙未'])
        visible, hidden = chart.action_check('乙')
        self.assertTrue(visible['opposite'])
        self.assertGreater(visible['gx'],0)
        self.assertLess(visible['fixed'],0)
        self.assertTrue(hidden['equal'])
        for p in (A, A+FLOW):
            chart = Response(p)
            for i,k in enumerate(gx.STEMS):
                action, qi = chart.action_check(k)
                self.assertTrue(qi['equal'])
                self.assertEqual(action['gx'],float(gx.evaluate_state(p,[2*i])['J']-chart.base['J']))

    def test_flow_has_its_own_baseline(self):
        p = ['辛丑','辛卯','戊午','癸丑']
        time = ['丙午','丙申','辛酉','甲午']
        left = Response(p+['乙酉']+time).curve('水')
        right = Response(p+['戊戌']+time).curve('水')
        self.assertLess(left['peak'][0],0)
        self.assertGreater(right['peak'][0],0)
        for item in (left,right):
            self.assertIn((0.,0.),item['points'])
            self.assertEqual(item['edge'],'内点')
            self.assertGreater(item['floor'],0)
