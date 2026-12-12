"""Reference dates from the iOS calendar's getYun(gender, 2).getStartSolar()."""
import unittest
from datetime import datetime, date
from luck_periods import birth_date, timeline


FULL = dict(year=2000, month=1, day=1, calendar='solar', hour=12, minute=0,
            birth_timezone='Asia/Shanghai', hour_known=True, gender='male',
            pillars={'year':'己卯','month':'丙子','day':'戊午','hour':'戊午'})
NOW = datetime.fromisoformat('2026-12-04T09:00:00+08:00')


class LuckCalendarTests(unittest.TestCase):
    def test_reverse_sequence_and_anniversary_switch(self):
        result = timeline(FULL, NOW, expected_luck='甲戌')
        self.assertEqual(result['first_starts_at'], '2008-03-12T14:00:00+08:00')
        self.assertEqual(result['direction'], '逆行')
        self.assertEqual([result[k]['pillar'] for k in ('previous','current','next')], ['乙亥','甲戌','癸酉'])
        boundary = datetime.fromisoformat(result['current']['ends_before'])
        self.assertIsNone(timeline(FULL, boundary, expected_luck='甲戌'))
        self.assertEqual(timeline(FULL, boundary, expected_luck='癸酉')['current']['starts_at'],
                         '2028-03-12T14:00:00+08:00')

    def test_same_instant_in_birth_timezone_and_lunar_leap_month(self):
        ny = dict(FULL, year=1999,month=12,day=31,hour=23,birth_timezone='America/New_York')
        period = timeline(ny,NOW,expected_luck='甲戌')
        self.assertEqual(datetime.fromisoformat(period['first_starts_at']),
                         datetime.fromisoformat('2008-03-12T14:00:00+08:00'))
        lunar = dict(FULL, year=2020,month=4,day=1,hour=0,gender='female',calendar='lunar',leap_month=True,
                     pillars={'year':'庚子','month':'辛巳','day':'丙寅','hour':'戊子'})
        self.assertEqual(birth_date(lunar), date(2020,5,23))
        self.assertEqual(timeline(lunar,NOW,expected_luck='庚辰')['first_starts_at'],'2026-04-07T18:00:00+08:00')

    def test_unstarted_forward_run_and_conflicting_data(self):
        infant = dict(FULL,year=2026,month=11,day=18,pillars={'year':'丙午','month':'己亥'})
        before = timeline(infant,NOW,expected_luck=None)
        self.assertIsNone(before['current'])
        self.assertEqual(before['next']['pillar'],'庚子')
        self.assertEqual(before['first_starts_at'],'2033-03-14T20:00:00+08:00')
        self.assertIsNone(timeline(dict(FULL,hour_known=False),NOW,expected_luck='甲戌'))
        self.assertIsNone(timeline(dict(FULL,pillars={'year':'庚午','month':'甲申'}),NOW,expected_luck='甲戌'))
        self.assertIsNone(timeline(dict(FULL,calendar='lunar',leap_month=True),NOW,expected_luck='甲戌'))
