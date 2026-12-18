"""主仓只含桥接器，给 GUIGUI_RELATIONS_ROOT 指定独立研究包才跑集成用例。"""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import dao_compute
from lundao_pair import _edges, pair_evidence


def people():
    return [dict(name='同名', gender='male', pillars='壬子 癸卯 甲寅 丙寅'.split()),
            dict(name='同名', gender='female', pillars='辛酉 丁酉 乙卯 丁亥'.split())]


class Boundary(unittest.TestCase):
    def test_half_requires_cross_chart_center_and_incomplete_natal_trio(self):
        def notes(a, b):
            return dao_compute._cross_half({'甲方': a.split(), '乙方': b.split()})

        self.assertEqual(notes('甲寅 丙寅 丁亥', '丙戌 己亥 丁亥'), [])
        self.assertEqual(notes('甲午 甲戌 丁亥', '丁亥 辛亥 丁亥'), [])
        self.assertEqual(notes('甲午 乙亥 丁亥', '丙戌 庚寅 丁亥'), [])
        timed = '甲午 乙亥 丁亥 辛亥 甲寅 丙午 庚子 己未 甲子'
        self.assertEqual(notes(timed, '丙戌 己亥 丁亥 辛亥 丙戌 丙午 庚子 己未 甲子'),
                         ['甲方年支午、乙方年支戌，午戌半合候火（中神午，未判成化）'])
        self.assertEqual(notes(timed, '丁亥 辛亥 丁亥 辛亥 丙戌 丙午 庚子 己未 甲子'), [])

    def test_repetition_keeps_other_combinations_and_clashes(self):
        repeated = [dict(name='六冲', candidate=None, at=[('甲方', x+'支', '寅'), ('乙方', y+'支', '申')])
                    for x in '年月日时' for y in '年月日']
        extra = dict(name='六合', candidate='木', at=[('甲方', '日支', '寅'), ('乙方', '时支', '亥')])
        edges = _edges(repeated + [extra])
        self.assertEqual(len(edges), 2)
        self.assertIn('乙方年/月/日支申、甲方年/月/日/时支寅六冲', edges)
        self.assertTrue(any('六合' in s for s in edges))

    @patch('lundao_pair.pair_evidence')
    def test_received_signal_is_not_a_natal_stem(self, kernel):
        a, b = people()
        flow = [None, '丙午', '庚子', '己未', '甲子']
        kernel.return_value = dict(
            people=[dict(a, id='甲方', pillars=a['pillars'] + flow),
                    dict(b, id='乙方', pillars=b['pillars'] + flow)],
            limits=[], missing_hours=[],
            directions=[dict(source='乙方', receiver='甲方', day_role='劫财',
                             channels=[dict(stem='丙', role='食神'), dict(stem='丁', role='伤官')])])
        row = dao_compute.pair(kernel.return_value['people'])['directions'][0]
        self.assertEqual(row['perspective'], '时点 乙方女日主乙→甲方男日主甲')
        self.assertEqual(len(row['source_pillars']), 4)
        self.assertEqual(row['source_pillars']['时柱丁亥']['明干'], '丁伤官')
        self.assertEqual(row['source_pillars']['时柱丁亥']['本方明干'], '丁食神')
        first, second = row['receiver_signals']
        self.assertEqual(first['来源本命同字'], '明藏均无')
        self.assertEqual(second['来源本命同字'], ['月干', '时干'])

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


ROOT = Path(os.environ.get('GUIGUI_RELATIONS_ROOT', '/opt/example-app/relations'))


@unittest.skipUnless((ROOT / 'matching/study.py').exists(), '必须单独安装双人算核')
class Integration(unittest.TestCase):
    def test_cross_half_coexists_with_clash_outside_scoring(self):
        a = dict(pillars='丙戌 庚子 己亥 甲戌'.split())
        b = dict(pillars='甲子 癸酉 戊辰 戊午'.split())
        for rows, positions in (([a, b], '甲方年/时支戌、乙方时支午'),
                                ([b, a], '甲方时支午、乙方年/时支戌')):
            raw = pair_evidence(rows)
            result = dao_compute.pair(rows)
            fire = [s for s in result['cross_half'] if '午戌' in s]
            self.assertEqual(fire, [positions + '，午戌半合候火（中神午，未判成化）'])
            self.assertTrue(any('辰' in s and '戌' in s and '六冲' in s for s in result['relations']))
            for key in ('relations', 'relation_count'):
                self.assertEqual(result[key], raw[key])
            self.assertEqual([d['fit'] for d in result['directions']], [d['fit'] for d in raw['directions']])

    def test_role_ownership_survives_reversal_and_gender_swap(self):
        a, b = people()
        for rows, label in (([a, b], '甲方男日主甲→乙方女日主乙'),
                            ([b, a], '乙方男日主甲→甲方女日主乙'),
                            ([dict(a, gender='female'), dict(b, gender='male')], '甲方女日主甲→乙方男日主乙')):
            report = dao_compute.pair(rows, 'team')
            row = next(d for d in report['directions'] if d['perspective'] == '本命 ' + label)
            self.assertEqual(row['source_pillars']['时柱丙寅']['明干'], '丙伤官')
            self.assertEqual(row['source_pillars']['时柱丙寅']['本方明干'], '丙食神')
            self.assertAlmostEqual(row['fit'], .0408584138)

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
        result = dao_compute.pair([a, b], 'partners')
        self.assertEqual(result['status'], 'pending_hour')
        self.assertEqual(result['samples'], 13)
        self.assertEqual(result['cross_half'], ['甲方月支卯、乙方时支亥，亥卯半合候木（中神卯，未判成化）'])
        self.assertEqual(result['tradition']['reason'], 'hour')
        d = next(x for x in result['directions'] if x['receiver'] == '甲方')
        self.assertEqual(d['fit_range']['signs'], [-1, 1])
        self.assertNotIn('fit', d)
        other = next(x for x in result['directions'] if x['source'] == '甲方')
        self.assertEqual(list(other['source_pillars']), ['年柱壬子', '月柱癸卯', '日柱甲寅'])
        self.assertNotIn('receiver_signals', other)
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
