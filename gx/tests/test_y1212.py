"""Offline synthetic tests for conditional interpretation. No server or private fixtures."""
from itertools import product
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import y1212 as y

A = ['庚午','甲申','戊午','癸亥']
B = ['己卯','丙子','戊午','戊午']


class Conditions(unittest.TestCase):
    def test_every_condition_against_all_boolean_completions(self):
        # Unknown if completing missing predicates can change the result.
        for key,(_,kind,condition,_) in y.RULES.items():
            groups = [g.split('/') for g in condition.split()]
            names = sorted({t.lstrip('!') for g in groups for t in g})
            for values in product((True,False,None),repeat=len(names)):
                f=dict(zip(names, values))
                missing=[k for k in names if f[k] is None]
                possible=set()
                for completion in product([True,False],repeat=len(missing)):
                    x=f|dict(zip(missing,completion))
                    possible.add(all(any(x[t.lstrip('!')]!=t.startswith('!') for t in g) for g in groups))
                wanted = 'U' if len(possible)==2 else ('F' if False in possible else
                         {'普通':'T','禁断':'B','存疑':'L'}[kind])
                self.assertEqual(y.check(key,f)['status'],wanted,(key,f))

    def test_kinship_and_verse_are_separate(self):
        f,_ = y.facts_for(A)
        self.assertEqual(y.check('月透', f|y.sex('female'))['status'],'T')
        self.assertEqual(y.check('月透', f|y.sex('male'))['status'],'F')
        self.assertEqual(y.check('月透', f|y.sex('unknown'))['status'],'U')
        self.assertFalse(f['时七杀'])
        self.assertFalse(f['日比肩'])
        self.assertTrue(f['日正印'])
        self.assertTrue(f['时支含七杀'])
        f,_ = y.facts_for(B[:3])
        self.assertIsNone(f['七杀'])
        self.assertFalse(f['七杀多'])
        self.assertFalse(f['月干七杀'])
        self.assertNotIn('时有财',f)

    def test_unknown_and_wrong_control_do_not_activate(self):
        f=dict(弱=True,七杀多=True,七杀旺=True,时七杀=True,食制=False)
        self.assertEqual(y.check('警觉',f)['status'],'U')
        self.assertEqual(y.check('警觉',f|dict(印化=False))['status'],'T')
        self.assertEqual(y.check('时化',f|dict(食制=True,印化=False))['status'],'F')
        self.assertEqual(y.check('时化',f|dict(印化=True))['status'],'T')
        self.assertEqual(y.check('杀忌',dict(七杀=False,七杀忌=True,食制=False,印化=False))['status'],'F')

    def test_not_all_pressure_reduction_improves_utility(self):
        row = y.review(A,'female')
        controls = row['model']['paths']
        self.assertTrue(all(c['减杀']>0 and c['净效用']<0 for c in controls[0]['contrasts']))
        self.assertIsNone(controls[0]['decision'])
        self.assertTrue(controls[1]['decision'])
        self.assertEqual(row['model'],y.review(A,'male')['model'])
        other = y.review(B,'female')
        self.assertTrue(all(not x['exists'] for x in other['model']['paths'][:2]))
        self.assertFalse(any(x['key']=='杀忌' and x['status'] in ('T','H') for x in other['rows']))

    def test_two_ends_of_the_ranking_are_independent(self):
        out = y.scores(A)[1]['polarity']
        actions = y.gx.rank_all_32(A,k=32)['actions']
        for r in actions:
            if r['kind']=='branch' or r['symbol'] not in y.gx.STEMS:
                continue
            god = y.rc._stem(r['symbol'],A[2][0])['ten_god']
            high,low,_ = out[god]['actions'][r['name']]
            ties=sum(x['key']==r['key'] for x in actions)
            self.assertEqual(high+low+ties,34)
        self.assertEqual(out['食神']['K5'],'忌')
        self.assertEqual(out['正印']['K5'],'喜')

    def test_flow_does_not_move_natal_seats(self):
        nine = A + ['戊子','丙午','庚子','己未','甲戌']
        augmented = y.review(nine,'male')
        self.assertEqual(augmented['model'],y.scores(A)[1])
        self.assertNotEqual(augmented['model']['balance'],augmented['flow']['balance'])
        self.assertEqual(augmented['stages'],y.stage_rows(A,'male'))
        self.assertRaises(ValueError,y.review,nine[:-1]+['壬戌'],'male')
        self.assertRaises(ValueError,y.review,A,'bad')
