"""主仓只含桥接器，给 GUIGUI_RELATIONS_ROOT 指定独立研究包才跑集成用例。"""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from lundao_pair import pair_evidence


def people():
    return [dict(name='同名', gender='male', pillars='壬子 癸卯 甲寅 丙寅'.split()),
            dict(name='同名', gender='female', pillars='辛酉 丁酉 乙卯 丁亥'.split())]


class Boundary(unittest.TestCase):
    def test_reject_inconsistent_flow_or_oversized_pair(self):
        a, b = people()
        with self.assertRaises(ValueError):
            pair_evidence([a, b, a])
        with self.assertRaises(ValueError):
            pair_evidence([a, b], 'bad')
        b['pillars'] += [None, '丙午', '庚子', '己未', '甲子']
        with self.assertRaises(ValueError):
            pair_evidence([a, b])
        with self.assertRaises(ValueError):
            a['pillars'] += [None] * 5
            pair_evidence([a, b])

    @patch.dict(os.environ, GUIGUI_RELATIONS_ROOT='/missing-relations')
    def test_uninstalled(self):
        with self.assertRaises(RuntimeError):
            pair_evidence(people())


ROOT = Path(os.environ.get('GUIGUI_RELATIONS_ROOT', '/opt/guigui/relations'))


@unittest.skipUnless((ROOT / 'matching/study.py').exists(), '必须单独安装双人算核')
class Integration(unittest.TestCase):
    def test_both_directions_against_full_study(self):
        a, b = people()
        report = pair_evidence([a, b], 'partners')
        self.assertEqual(report['status'], 'complete')
        self.assertEqual(report['model'], 'GX-Relations-3.0-lab')
        self.assertEqual(report['tradition']['status'], 'miss')
        self.assertTrue(any('六冲' in item for item in report['relations']))
        self.assertEqual(len(report['directions']), 2)
        vals = {d['receiver']: d for d in report['directions']}
        self.assertAlmostEqual(vals['甲方']['fit'], .0024869561)
        self.assertAlmostEqual(vals['乙方']['fit'], .0408584138)
        self.assertIn('敏感', vals['甲方']['label'])
        for d in vals.values():
            self.assertEqual(d['fit'], min(d['delta'], d['rotation']))
            self.assertIn('plans', d['supply'])
            self.assertAlmostEqual(sum(d['by_pillar'].values()), d['fit'], places=6)
            if (ROOT / 'reading.json').is_file():
                self.assertEqual(set(d['reading']), {'candidate', 'base7', 'prior39'})
        self.assertLess(len(json.dumps(report, ensure_ascii=False)), 4600)
        rev = pair_evidence([b, a], 'team')
        self.assertNotIn('tradition', rev)
        for d in rev['directions']:
            self.assertNotIn('reading', d)
            self.assertEqual(d['fit'], vals[d['source']]['fit'])

    def test_unknown_hour(self):
        a, b = people()
        a['pillars'][3] = ''
        result = pair_evidence([a, b], 'partners')
        self.assertEqual(result['status'], 'pending_hour')
        self.assertEqual(result['samples'], 13)
        self.assertEqual(result['tradition']['reason'], 'hour')
        d = next(x for x in result['directions'] if x['receiver'] == '甲方')
        self.assertEqual(d['fit_range']['signs'], [-1, 1])
        self.assertNotIn('fit', d)
        b['pillars'].pop()
        result = pair_evidence([a, b])
        self.assertEqual(result['samples'], 169)
        self.assertTrue(result['relations'])
        self.assertNotIn('时', ''.join(result['relations']))

    def test_unknown_luck_cycle_keeps_flow_and_cross_chart_stems(self):
        flow = [None, '丙午', '庚子', '己未', '甲子']
        a = dict(pillars='丙戌 庚子 己亥 癸酉'.split()+flow)
        b = dict(pillars='甲子 癸酉 戊辰 戊午'.split()+flow)
        result = pair_evidence([a, b], 'partners')
        self.assertEqual(result['tradition']['reason'], 'gender')
        self.assertEqual(result['people'][0]['pillars'][4:], flow)
        self.assertTrue(any('五合（候选土）' in s for s in result['relations']))
        for d in result['directions']:
            self.assertNotIn('specificity', d)
            self.assertNotIn('reading', d)
        a['pillars'][4] = '乙未'
        b['pillars'][4] = '戊午'
        self.assertNotEqual(result['directions'], pair_evidence([a, b], 'partners')['directions'])

    def test_illegal_month(self):
        a, b = people()
        a['pillars'][1] = '乙卯'
        with self.assertRaisesRegex(ValueError, '五虎'):
            pair_evidence([a, b])


if __name__ == '__main__':
    unittest.main()
