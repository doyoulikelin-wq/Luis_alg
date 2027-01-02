"""Check the day supplied to the writer through synthetic authenticated save_turn calls."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo
import unittest
from unittest.mock import patch

import advisory
import advisory_days
import advisory_context
import test_gx71_tools
from test_advisory_days import CalendarClock


class DayAnchor(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(advisory, 'datetime', CalendarClock))
        self.chat = test_gx71_tools.ScheduleTurns()
        self.addCleanup(self.chat.doCleanups)
        self.chat.setUp()

    def day(self, question, expected, action='new'):
        self.chat.route = dict(route='personal', chart_request='self', reading_action=action,
                               reading_focus=['day'])
        count = len(self.chat.writers)
        message = self.chat.ask(question)
        if not expected:
            self.assertEqual(count, len(self.chat.writers))
            self.assertIn('公历', message['content'])
            return
        self.assertIn(expected, message['content'])
        self.assertEqual(count + 1, len(self.chat.writers))
        data = self.chat.writers[-1]
        self.assertNotIn('day', data['calendar_now'])
        self.assertNotIn('observation', data['chart_reading'])
        day = data['chart_reading']['periods']['day']
        self.assertEqual(day['requested_period'], expected)
        segments = day['civil_window']['segments']
        tomorrow = date.fromisoformat(expected) + timedelta(days=1)
        self.assertEqual(segments[0]['starts_at'], expected + 'T00:00:00+08:00')
        self.assertEqual(segments[-1]['until_exclusive'], f'{tomorrow}T00:00:00+08:00')

    def test_event_followup_and_leap_day(self):
        self.chat.ask('我约了2028年3月1号去面试。')
        self.day('提前一天我的财运怎样？', '2028-02-29')
        self.day('再往后推两天呢？', '2028-03-02', 'continue')
        self.day('那天的事业运呢？', '2028-03-02', 'continue')
        self.day('改查2030年元旦当天的运势。', '2030-01-01')
        self.day('那前一天呢？', '2029-12-31', 'continue')

    def test_reference_does_not_change_observation_clock(self):
        self.chat.ask('我的车票订在2027年12月31日。')
        self.day('那天我的工作运如何？', '2027-12-31')
        self.day('再顺延一天看看我财运。', '2028-01-01')
        self.day('我2028年4月11日考科三，查一下前一天财运。', '2028-04-10')
        self.day('明天我财运如何？', '2026-12-21')

    def test_no_guessed_day(self):
        self.day('我那天的工作运怎么样？', None)
        self.day('我明年中秋那天的财运怎么样？', None)
        self.day('农历五月初五当天我的运势怎么样？', None)
        self.chat.route = {'route':'chat'}
        self.chat.ask('我出发可能选2028年1月9号，也可能选1月12号。')
        self.day('当天我的财运呢？', None)

    def test_no_current_observation_for_unresolved_request(self):
        clock = CalendarClock.now(ZoneInfo('Asia/Shanghai'))
        for text in ('那一天我的事业运', '我中秋节的运势', '下周三的财运', '再往后挪一天'):
            self.assertTrue(advisory_context.other_observation_day(text, clock))
            self.assertTrue(advisory_days.other_date_mentioned(text))
        self.assertFalse(advisory_context.other_observation_day('看看今天的运势', clock))

    def test_assistant_and_birth_date_cannot_supply_an_appointment(self):
        clock = CalendarClock.now(ZoneInfo('Asia/Shanghai'))
        for origin in ('我的生日是2000年1月1日。', '未定时间。', '翻译“2028年11月3号”。'):
            recent = [dict(role='user', content=origin), dict(role='assistant', content='那就2028年9月9日。')]
            result = advisory_days.resolve('那天的财运呢？', recent, clock, classified=True)
            self.assertIsInstance(result, str)
            self.assertIn('公历', result)
