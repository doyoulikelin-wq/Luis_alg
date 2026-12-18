"""Day/hour score boundaries and explanations using synthetic charts."""
import unittest

from ripple_score import _display, _key, calculate

CHART = dict(year='庚辰', month='戊子', day='甲寅', hour='己巳')


class RippleScoreTests(unittest.TestCase):
    def test_recommendation_before_rounding(self):
        self.assertEqual(_display(959/1440), (False, '清三成'))
        self.assertEqual(_display(2/3), (True, '清三成'))
        self.assertEqual(_display(.25), (False, '清八成'))
        self.assertEqual(_display(.95), (True, '清一成'))
        self.assertEqual(_display(.96), (True, '清不足一成'))

    def test_comparison_keys_in_order(self):
        self.assertEqual(_key([.25, .5], [-.125, .25]), (15625000, 203125000, 140625000))
        # Same disagreement and distance. Hour stem/branch contrast breaks the tie.
        self.assertLess(_key([0, 0], [.25, .25]), _key([0, 0], [.25, -.25]))

    def test_midrank_for_tied_slots(self):
        repeated = dict.fromkeys(CHART, '甲子')
        score = calculate(repeated, '甲子', '戊辰')
        self.assertEqual((score['lower'], score['tied'], score['total']), (222, 2, 720))
        self.assertEqual(score['rank'], 223/720)

    def test_hourly_change_and_direction(self):
        early = calculate(CHART, '丁卯', '癸卯')
        late = calculate(CHART, '丁卯', '戊申')
        self.assertEqual((early['clarity'], early['settle']), ('清八成', False))
        self.assertEqual((late['clarity'], late['settle']), ('清不足一成', True))
        self.assertEqual((late['opposed_count'], late['aligned_count']), (4, 3))
        hit = late['opposition']
        self.assertEqual((hit['slot'], hit['channel'], hit['natal'], hit['day'], hit['hour']),
                         ('year', 'stem', '庚', '丁', '戊'))
        self.assertLess(hit['day_value'], 0)
        self.assertGreater(hit['hour_value'], 0)

    def test_zero_response_is_neither_alignment_nor_opposition(self):
        score = calculate(CHART, '乙丑', '庚辰')
        self.assertEqual((score['opposed_count'], score['aligned_count']), (0, 7))
        self.assertIsNone(score['opposition'])
        hit = score['difference']
        self.assertEqual((hit['slot'], hit['channel'], hit['natal']), ('hour', 'stem', '己'))
        self.assertIsNone(calculate(CHART, '甲子', '甲子')['difference'])

    def test_inconsistent_pair_rejected(self):
        with self.assertRaises(ValueError):
            calculate(CHART, '丁卯', '甲子')
