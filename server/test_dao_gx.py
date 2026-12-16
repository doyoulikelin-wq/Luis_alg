"""Contract tests using the constructed examples from gx/tests."""
import json
import os
import sys
import unittest
from fractions import Fraction
from unittest.mock import patch

from dao_gx import _intervals, gx_evidence


class DaoGX(unittest.TestCase):
    def test_120_cell_source_and_no_server_import_pollution(self):
        paths = sys.path.copy()
        modules = {k: sys.modules.get(k) for k in ('reading_context', 'reading_notes', 'y1212', 'y1212_match')}
        out = gx_evidence('甲辰 丙子 戊辰 庚申'.split(), 'unknown')
        self.assertEqual(sys.path, paths)
        self.assertEqual(modules, {k: sys.modules.get(k) for k in modules})
        self.assertEqual(out['source']['段号'], 'U013Q-WU-WI-P05')
        self.assertEqual(out['source']['与原文关系'], 'explicit_pair')
        self.assertEqual(out['natal']['rule_id'], 'GX-120-TOPK-V2::戊-子')
        self.assertGreaterEqual(len(out['natal']['动作Top5']), 5)
        self.assertEqual(sum(out['yang']['分支计数'].values()), 130)
        self.assertEqual(json.loads(json.dumps(out, allow_nan=False)), out)

    def test_gender_controls_topics_but_not_natal_scores(self):
        p = '庚午 甲申 戊午 癸亥'.split()
        man, woman = (gx_evidence(p, gender) for gender in ('male', 'female'))
        self.assertEqual(man['natal'], woman['natal'])
        self.assertIn('QS-0/子象', man['yang']['结构议题'])
        self.assertNotIn('QS-0/子象', woman['yang']['结构议题'])
        self.assertIn('QS-M/月透', woman['yang']['结构议题'])
        self.assertNotIn('QS-M/月透', man['yang']['结构议题'])
        self.assertEqual(man['source']['与原文关系'], 'different_pair')

    def test_three_months_do_not_inherit_one_wealth_reading(self):
        a, b, c = [gx_evidence(['丙戌', month, '己亥', '癸酉'], 'male')
                   for month in ('甲午', '庚子', '庚寅')]
        self.assertEqual([z['yang']['本命十神']['五项复核']['正财'] for z in (a, b, c)], ['喜', '忌', '待核'])
        self.assertEqual(a['yang']['本命强弱'], '偏强候选')
        self.assertIn('ZC-D+D01/日助', a['yang']['四读候选'])
        self.assertIn('ZC-D/日压', b['yang']['四读候选'])
        self.assertNotIn('ZC-D/日压', c['yang']['四读候选'])
        self.assertEqual(b['natal']['首选组合'], ['木火土'])
        self.assertEqual(b['natal']['动作Top5'][0], '1.明丙')
        self.assertEqual(c['natal']['日支复核']['日坐补充候选'], [])

    def test_local_retention_can_disagree_with_top5(self):
        a, b = [gx_evidence([year, '癸酉', '戊辰', '戊午'], 'male') for year in ('甲子', '己亥')]
        self.assertEqual(a['yang']['本命十神']['K5']['比肩'], '待核')
        self.assertIn('BJ-D/互助', a['natal']['日支复核']['日坐补充候选'])
        check = b['natal']['日支复核']
        self.assertEqual(check['变权七点'], '负疑疑疑正正正')
        self.assertEqual(check['局部保留方向'], '疑')
        self.assertNotIn('日坐补充候选', check)

        self.assertEqual((check['首次变判档'], check['最敏感档']), (2, 4))
        self.assertEqual(check['最敏感减量'], '8/16')
        self.assertGreater(check['七档[差,界,比]'][-1][2], 1)
        stable = a['natal']['日支复核']
        self.assertIsNone(stable['首次变判档'])
        self.assertNotIn('变权方向', stable)

    def test_interval_peak_before_rounding_and_zero_step(self):
        tiny = Fraction(1, 10**12)
        rows, peak = _intervals([0, 1, 2], [0, 1, -tiny])
        self.assertEqual(rows, [(1, 1), (1, -1-tiny)])
        self.assertEqual(peak, [2, 3])
        self.assertEqual(_intervals([0, 0], [0, 0]), ([(0, None)], None))

    def test_seven_bounds_and_removal_baselines(self):
        p = '戊寅 丙辰 丙戌 壬辰'.split()
        out = gx_evidence(p, 'male', [None, '丙午', '庚子', '甲子', '乙丑'])
        natal, flow = out['natal'], out['flow']
        seat = natal['日支复核']
        self.assertAlmostEqual(seat['本气保留量'], 7/30)
        self.assertEqual((seat['在场判'], seat['撤下判']), ('疑', '正'))
        self.assertEqual(seat['在场[差,界]'], [-0.000374735, 0.000651939])
        self.assertEqual(seat['撤下[差,界]'], [0.071338035, 0.003459741])
        self.assertEqual(seat['原七点'], '负'*7)
        self.assertEqual(seat['变权七点'], '负负负负疑疑疑')
        self.assertEqual((seat['变权首判'], seat['最大比档']), ('负', 1))
        self.assertEqual((seat['首次变判档'], seat['最敏感档']), (5, 7))
        self.assertEqual(seat['最靠近判别界档'], 5)
        self.assertEqual(seat['最敏感减量'], '15/16')
        self.assertEqual(seat['变权方向'], '结构→寒暖')
        self.assertEqual(seat['绝对斜率最大区间'], [1, 2])
        steps, slopes = zip(*seat['相邻六段[档距,斜率]'])
        self.assertEqual(steps, tuple(round(7*n/480, 9) for n in (1, 2, 4, 4, 2, 1)))
        self.assertEqual(slopes, (-0.004824611, -0.004137725, -0.002701934,
                                  -0.000663358, 0.000963935, 0.001813772))
        rows = seat['七档[差,界,比]']
        self.assertEqual([r[0] for r in rows], [
            -0.000076871, -0.000147230, -0.000267913, -0.000425526,
            -0.000464222, -0.000436107, -0.000409656])
        for (delta, bound, ratio), sign in zip(rows, seat['变权七点']):
            self.assertAlmostEqual(abs(delta), bound * ratio, delta=2e-9)
            self.assertEqual(sign, '疑' if abs(delta) <= bound else '负')
        current = flow['日支复核']
        self.assertEqual(current['变权首判'], '疑')
        self.assertEqual(current['相邻六段[档距,斜率]'][0], [0.012760417, -0.001155519])
        self.assertEqual((seat['加半判'], current['加半判']), ('负', '疑'))
        self.assertIsNone(current['首次变判档'])
        self.assertAlmostEqual(flow['相对本命效用差'], 0.086634113)
        self.assertAlmostEqual(flow['总效用J'] - natal['总效用J'], flow['相对本命效用差'])

    def test_flow_separate_from_natal(self):
        p = '癸丑 乙丑 癸亥 癸亥'.split()
        flows = [None, '丙午', '庚子', '己未', '甲戌']
        out = gx_evidence(p, 'male', flows)
        self.assertIn('SS-0/待运', out['yang']['结构议题'])
        self.assertIn('SS-0/逢财', out['flow']['替换议题栏']['结构议题'])
        self.assertIsNone(out['flow']['流层'][0])
        partial = gx_evidence(p, 'male', flows[:2]+[None]*3)
        self.assertIsNone(partial['flow'])
        self.assertEqual(partial['natal'], out['natal'])
        self.assertEqual(partial['yang'], out['yang'])

    def test_unknown_hour_and_invalid_input(self):
        p = ['甲辰', '丙寅', '甲寅']
        out = gx_evidence(p, 'unknown')
        self.assertIsNone(out['natal'])
        self.assertNotIn('本命十神', out['yang'])
        self.assertEqual(len(out['yang']['十二宫']), 3)
        with self.assertRaises(ValueError):
            gx_evidence([*p, '乙子'], 'male')
        with self.assertRaises(ValueError):
            gx_evidence([*p, '丁卯'], 'female', [None, '丙午', '丙子', '己未', '甲戌'])
        with self.assertRaises(ValueError):
            gx_evidence(p, 'unreported')
        with patch.dict(os.environ, {'GUIGUI_ALG_ROOT': '/missing-alg'}):
            with self.assertRaises(RuntimeError):
                gx_evidence(p, 'unknown')


if __name__ == '__main__':
    unittest.main()
