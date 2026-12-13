"""Counterexamples for the offline matcher. Synthetic charts, no private answer key."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import y1212_match as m


def row(answer, key):
    return next(r for r in answer['rows'] if r['key']==key)


class Match(unittest.TestCase):
    def test_every_day_has_exactly_one_principal_seat_and_day_palace(self):
        from collections import Counter
        counts = Counter()
        for gz in m.gx.JIAZI_60:
            p = ['甲辰','丙寅',gz]
            for gender in ('male','female','unknown'):
                a = m.match(p, gender)
                self.assertTrue(a['stages'][2]['available'])
                self.assertIn(a['day_ref'], {r['ref'] for r in a['rows']})
                self.assertEqual(len(a['rows']), 130)
                self.assertIsNone(a['model'])
                self.assertFalse(any(r['status'] in ('H','V') for r in a['rows']))
                self.assertNotIn('无财', a['groups'])
                self.assertEqual(a['seat'],a['structure']['hidden'][2][0])
            counts[a['seat']]+=1
        self.assertEqual(set(counts), set(m.y.GODS))
        self.assertEqual(counts['正财'],4)

    def test_synthetic_pair_and_unknown(self):
        p = ['庚午','甲申','戊午','癸亥']
        man, woman, unknown = (m.match(p,s) for s in ('male','female','unknown'))
        self.assertIn('子象',man['groups'])
        self.assertIn('侣象',woman['groups'])
        self.assertIn('月透',woman['groups'])
        self.assertEqual(woman['model'],man['model'])
        self.assertFalse({'子象','侣象','月透'} & unknown['groups'].keys())
        self.assertEqual(unknown['day_ref'],'D08')
        self.assertEqual(unknown['stages'][2]['tags'],['日刃'])
        self.assertEqual(row(m.match(['甲辰','丙寅',*p[2:]],'female'),'月透')['status'],'F')
        self.assertNotIn('晚压',woman['groups'])

    def test_pillar_specific_blade_and_uncertain_scope(self):
        p = ['乙未','戊寅','乙巳','戊寅']
        f = m.match(p,'female')
        self.assertEqual(row(f,'伤刃')['modes'],'FTFT')
        self.assertNotIn('伤刃',f['groups'])
        self.assertEqual(row(m.match(p,'male'),'伤刃')['status'],'F')
        self.assertEqual(row(m.match(['甲辰','丙寅','甲午','丁卯'],'female'),'伤刃')['status'],'H')
        # D06's month condition cannot be supplied by the day itself.
        for month, expected in [('丙寅','F'), ('庚午','L')]:
            a=m.match(['甲辰',month,'丙午','戊子'])
            self.assertEqual(row(a,'劫刃')['status'],expected)
            self.assertNotIn('劫刃',a['groups'])

    def test_store_requires_both_the_store_and_its_own_clash(self):
        p = ['辛卯','壬辰','己亥','壬申']
        t = [None,'庚戌','庚辰','丙寅','甲午']
        self.assertEqual(row(m.match(p),'冲库')['status'],'U')
        self.assertEqual(row(m.match(p+t),'冲库')['status'],'H')
        self.assertEqual(row(m.match(p+[None,'丙午','庚子','己未','甲戌']),'冲库')['status'],'F')
        self.assertEqual(row(m.match(['辛卯','辛卯',*p[2:]]+t),'冲库')['status'],'F')

    def test_flow_cannot_supply_natal_wealth(self):
        p = ['癸丑','乙丑','癸亥','癸亥']
        a=m.match(p+[None,'丙午','庚子','己未','甲戌'])
        self.assertEqual(row(a,'待运')['status'],'T')
        self.assertIn('逢财',a['groups'])
        self.assertNotIn('待运',a['groups'])
        self.assertNotIn('生财',a['groups'])
        self.assertIn('无财',a['groups'])
        self.assertEqual(a['model'],m.match(p)['model'])

    def test_incomplete_scope_and_editorial_blocks(self):
        a=m.match(['癸巳','乙卯','丁卯','庚子'],'male')
        self.assertEqual(a['scope']['local_peers'],[])
        self.assertEqual(a['scope']['all_peers'],['劫财'])
        self.assertEqual(a['facts']['时财免劫'],[False,True,False,True])
        self.assertNotIn('晚侣',a['groups'])
        b=m.match(['己卯','丙子','戊午','戊午'],'female')
        self.assertEqual([r['name'] for r in b['stages']], ['沐浴','胎','帝旺','帝旺'])
        self.assertIn('日刃关系磨合',b['stages'][2]['tags'])
        self.assertNotIn('职责',b['groups'])
        self.assertEqual(row(b,'坐墓')['status'],'L')
        self.assertNotIn('坐墓',b['groups'])
        self.assertFalse(m.match(['甲辰','丙寅','戊午','己未'])['stages'][3]['available'])

    def test_five_way_direction_consistency_and_negative_evidence(self):
        p=['甲辰','丙寅','甲寅','甲子']
        a=m.match(p)
        expected=m.comparison.compare(p)['trials']['原权重']
        for method,tags in a['model']['labels'].items():
            self.assertEqual(tags,expected['labels'][method])
        self.assertFalse({'互助','争执'} <= a['groups'].keys())
        self.assertIn('建禄',a['groups'])
        self.assertEqual(m.match(p[:3])['facts']['时有财'],[None]*4)
        with self.assertRaises(ValueError):
            m.match(['甲辰','丙寅','甲寅','乙子'])
        with self.assertRaises(ValueError):
            m.match(p,'other')
