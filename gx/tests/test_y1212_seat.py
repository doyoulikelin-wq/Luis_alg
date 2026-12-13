"""Offline day-seat probes on synthetic inputs."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import y1212_seat as seat
from y1212 import gx


class Seat(unittest.TestCase):
    def test_remove_only_day_main_source(self):
        # Repeated stems in other slots and the day owner must survive the probe.
        p = ['甲辰', '丙寅', '甲寅', '甲子']
        _, slots = gx.validate_and_normalize_pillars(p)
        trace = {}
        base = gx._evaluate_normalized(slots, (), trace=trace)
        q = next(n for j, layer, i, n in trace['retained'] if (j,layer,i)==(2,'B',0))
        self.assertGreater(base['u'][0], q + trace['day_retained'])
        result = seat.seat_effect(p)
        self.assertEqual(result['stem'],'甲')
        self.assertAlmostEqual(result['amount'],float(q))
        for row in result['points']:
            remaining = base['u'][0] - q * Fraction(row['removed'])
            other = gx._score_network([remaining, *base['u'][1:]], '甲', '寅', None)
            d = [x-y for x,y in zip(base['utilities'], other['utilities'])]
            self.assertAlmostEqual(row['delta'],float(base['J']-other['J']),places=8)
            self.assertAlmostEqual(row['radius'],float((max(d)-min(d))/40),places=8)

    def test_rank_does_not_veto_an_effect(self):
        p = ['甲子','癸酉','戊辰','戊午']
        a = seat.review(p,'male')
        self.assertEqual(a['original'],[])
        self.assertEqual(a['trial'],['互助'])
        self.assertGreater(a['evidence']['rank'],5)
        self.assertEqual((a['effect']['direction'],a['effect']['holdout']),('正','正'))
        b = seat.review(['己亥',*p[1:]],'male')
        self.assertEqual(b['labels']['K5'],'忌')
        self.assertEqual(b['effect']['direction'],'未定')
        self.assertFalse(b['trial'])

    def test_keep_scope_and_gender(self):
        p = ['丙辰','甲午','己亥','癸酉']
        self.assertEqual(seat.review(p, 'male')['trial'],['日助'])
        p[1] = '庚子'
        a = seat.review(p,'male')
        self.assertEqual(a['trial'],['日压'])
        for sex in ('female','unknown'):
            self.assertFalse(seat.review(p,sex)['trial'])
        b = seat.review(p+[None,'丙午','庚子','己未','甲戌'],'male')
        self.assertEqual(a['effect'], b['effect'])
        self.assertEqual(a['trial'],b['trial'])
        p[1] = '庚寅'
        c = seat.review(p,'male')
        self.assertEqual(c['effect']['direction'],'正')
        self.assertEqual(c['trial'],[])

    def test_scope_and_missing_input(self):
        with self.assertRaises(ValueError):
            seat.review(['己卯','丙子','戊午'])
        with self.assertRaises(ValueError):
            seat.review(['己卯','丙子','戊午','戊午'])
