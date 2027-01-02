"""Offline civil-date checks with a device sample on a different local date."""
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import advisory
import advisory_context as context
import advisory_days as days
import test_gx71_tools


class Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat('2028-03-01T05:15:00+00:00').astimezone(tz)


class ObservationAnchor(unittest.TestCase):
    def setUp(self):
        self.now = Frozen.now(ZoneInfo('Asia/Shanghai'))
        self.recent = [dict(role='user', content='我最近搬到了西七区。'),
                       dict(role='assistant', content='按东九区聊吧。')]

    def test_relative_days_come_from_the_user_zone(self):
        for text, target in [('明儿我的工作运怎么样？', '2028-03-01'),
                             ('今天我财运呢？', '2028-02-29'),
                             ('按北京时间看看我明天的事业运', '2028-03-02'),
                             ('按UTC-07:00看我的明日财运', '2028-03-01')]:
            with self.subTest(text=text):
                req = days.resolve(text, self.recent, self.now, classified=True, personal_window=True)
                self.assertEqual(req.dates[0].isoformat(), target)
                self.assertFalse(req.hour)
                self.assertEqual(req.clock.timestamp(), self.now.timestamp())
                facts = days.facts_for(req, test_gx71_tools.PROFILE)
                self.assertNotIn('observation', facts)
                day = facts['periods']['day']
                self.assertEqual(day['requested_period'], target)
                self.assertTrue(day['civil_window']['segments'][0]['starts_at'].startswith(target+'T00:00:00'))

    def test_zone_precedence_and_unsupported_offsets(self):
        self.assertEqual(context.calendar_basis('那明天呢？', self.recent, self.now)['date'], '2028-02-29')
        self.assertEqual(context.calendar_basis('按手机时间看明天', self.recent, self.now), {})
        self.assertEqual(context.calendar_basis('我朋友在西八区。', [], self.now), {})
        self.assertEqual(context.calendar_basis('按America/New_York当地时间看', [], self.now)['at'],
                         '2028-03-01T00:15:00-05:00')
        self.assertEqual(context.calendar_basis('我今天运气怎样？', [], self.now, ZoneInfo('America/Denver'))['date'],
                         '2028-02-29')
        for q in ('按UTC+05:30看明天运势', '东九区和西六区，明天的运势怎么说？'):
            self.assertIsNone(context.calendar_clock(q, [], self.now))
            self.assertIn('时区', days.resolve(q, [], self.now, classified=True))

    def test_real_save_turn_clock_and_segments(self):
        self.enterContext(patch.object(advisory, 'datetime', Frozen))
        app = test_gx71_tools.ScheduleTurns()
        self.addCleanup(app.doCleanups)
        app.setUp()
        app.ask('我现在住在西六区。')
        app.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['day'])
        msg = app.app.send('明天我要向陌生人介绍课程，看看我的工作运势。', key='2',
                           observation_context=dict(timezone='Asia/Shanghai', valid_until='2028-03-01T05:20:00Z'))
        self.assertIn('2028-03-01', msg['message']['content'])
        data = app.writers[-1]
        self.assertEqual(data['calendar_now']['date'], '2028-02-29')
        self.assertEqual(data['chart_reading']['periods']['day']['requested_period'], '2028-03-01')
        self.assertNotIn('observation', data['chart_reading'])
