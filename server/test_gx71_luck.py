"""Synthetic calendar examples for the Tianji age-range tool."""
import unittest
from datetime import datetime, timedelta

from luck_periods import luck_schedule, render_luck_schedule, timeline
from test_luck_periods import FULL, NOW


class LuckScheduleTests(unittest.TestCase):
    def test_reverse_full_century_including_before_first_period(self):
        data = luck_schedule(FULL, NOW, expected_luck='甲戌')
        rows = data['periods']
        self.assertEqual([r['pillar'] for r in rows],
                         [None, '乙亥', '甲戌', '癸酉', '壬申', '辛未', '庚午', '己巳', '戊辰', '丁卯', '丙寅'])
        self.assertEqual(rows[0]['starts_at'], '2000-01-01T12:00:00+08:00')
        self.assertEqual(rows[0]['ends_before'], '2008-03-12T14:00:00+08:00')
        self.assertEqual(rows[-1]['ends_before'], '2101-01-01T12:00:00+08:00')
        self.assertEqual((rows[-1]['start_age'], rows[-1]['end_age']), (98, 100))
        for previous, row in zip(rows, rows[1:]):
            self.assertEqual(previous['ends_before'], row['starts_at'])
            at = datetime.fromisoformat(row['starts_at'])
            self.assertIsNotNone(timeline(FULL, at, expected_luck=row['pillar']))
            self.assertIsNotNone(timeline(FULL, at - timedelta(seconds=1), expected_luck=previous['pillar']))
        text = render_luck_schedule(data)
        self.assertIn('逆行', text)
        self.assertIn('北京时间', text)
        self.assertIn('未起运', text)
        self.assertIn('2098-03-12 14:00  98岁  丙寅', text)
        self.assertNotIn('|', text)

    def test_forward_split_within_one_age(self):
        data = luck_schedule(dict(FULL, gender='female'), NOW, 11, 11)
        self.assertEqual(data['direction'], '顺行')
        a, b = data['periods']
        self.assertEqual((a['pillar'], b['pillar']), ('丁丑', '戊寅'))
        self.assertEqual(a['starts_at'], '2011-01-01T12:00:00+08:00')
        self.assertEqual(b['starts_at'], '2011-08-16T12:00:00+08:00')
        self.assertEqual(b['ends_before'], '2012-01-01T12:00:00+08:00')
        self.assertEqual(a['end_age'], b['start_age'])

    def test_birth_clock_anniversary_and_leap_day(self):
        p = dict(FULL, day=9, hour=9, pillars={})
        before, first = luck_schedule(p, NOW, 0, 1)['periods']
        self.assertEqual(before['end_age'], 0)
        self.assertEqual(first['start_age'], 1)
        self.assertEqual(first['starts_at'], '2001-01-09T09:00:00+08:00')
        self.assertEqual(luck_schedule(p, NOW, 1, 1)['periods'], [first])
        leap = dict(FULL, month=2, day=29, pillars={})
        self.assertEqual(luck_schedule(leap, NOW, 0, 0)['periods'][0]['ends_before'],
                         '2001-02-28T12:00:00+08:00')

    def test_birth_timezone_and_lunar_leap_month(self):
        ny = dict(FULL, year=1999, month=12, day=31, hour=23, birth_timezone='America/New_York',
                  pillars=dict(FULL['pillars'], hour='壬子'))
        data = luck_schedule(ny, NOW)
        self.assertEqual(data['first_starts_at'], '2008-03-12T02:00:00-04:00')
        self.assertIn('America/New_York', render_luck_schedule(data))
        p = dict(FULL, year=2020, month=4, day=1, hour=0, gender='female',
                 calendar='lunar', leap_month=True, pillars={})
        lunar = luck_schedule(p, NOW)
        self.assertEqual(lunar['first_starts_at'], '2026-04-07T18:00:00+08:00')
        self.assertEqual(lunar['first_age'], 5)

    def test_invalid_birth_range_and_conflicts(self):
        for changes in (dict(hour_known=False), dict(date_known=False), dict(minute=None),
                        dict(birth_timezone='Unknown'), dict(gender='unknown'),
                        dict(pillars=dict(FULL['pillars'], month='丁丑')),
                        dict(pillars=dict(FULL['pillars'], day='己未'))):
            self.assertIsNone(luck_schedule(dict(FULL, **changes), NOW))
        self.assertIsNone(luck_schedule(FULL, NOW, expected_luck=None))
        for lo, hi in [(-1, 0), (7, 6), (False, 10), (0, 5.5)]:
            self.assertIsNone(luck_schedule(FULL, NOW, lo, hi))
