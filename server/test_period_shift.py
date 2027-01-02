"""Synthetic authenticated save_turn chains with a fixed clock and offline model."""
import unittest
from unittest.mock import patch

import advisory
import advisory_context
import test_gx71_tools
from test_advisory_days import CalendarClock


class PeriodShift(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(advisory, 'datetime', CalendarClock))
        self.chat = test_gx71_tools.ScheduleTurns()
        self.addCleanup(self.chat.doCleanups)
        self.chat.setUp()

    def month(self, question, year, month, prior=None, action='continue', focus=('month',)):
        self.chat.route = dict(route='personal', chart_request='self', reading_action=action,
                               reading_focus=list(focus))
        message = self.chat.ask(question)
        self.assertEqual(message['answer_mode'], 'tianji')
        data = self.chat.writers[-1]
        if prior:
            self.assertEqual(data['prior_reading']['period_target'], prior)
        extras = data['calendar_now'].get('civil_months', {})
        self.assertFalse(set(extras) - {f'{year}-{month:02}'})
        window = data['chart_reading']['periods']['month']
        self.assertEqual(window['requested_period'], f'{year}年{month}月')
        segments = window['civil_window']['segments']
        self.assertEqual(segments[0]['starts_at'], f'{year}-{month:02}-01T00:00:00+08:00')
        self.assertEqual(segments[-1]['until_exclusive'],
                         f'{year + month // 12}-{month % 12 + 1:02}-01T00:00:00+08:00')
        for left, right in zip(segments, segments[1:]):
            self.assertEqual(left['until_exclusive'], right['starts_at'])

    def test_chain_uses_last_committed_month_not_last_written_year(self):
        self.month('按我的盘看看2029年12月的财运。', 2029, 12, action='new')
        self.month('接着往后推一个月，我的财运呢？', 2030, 1, '2029年12月', focus=())
        self.month('还是那个月，说说感情运吧。', 2030, 1, '2030年1月')
        self.month('那往前挪两个月呢？', 2029, 11, '2030年1月')
        self.month('那下一个月呢？', 2029, 12, '2029年11月')
        self.month('再往后两个月呢？', 2030, 2, '2029年12月')
        self.month('沿用这个月，我的事业运如何？', 2030, 2, '2030年2月')
        self.month('再往回推一个月呢？', 2030, 1, '2030年2月')
        self.month('那个月的下个月呢？', 2030, 2, '2030年1月')

    def test_explicit_dates_replace_prior_and_current_month_resets_anchor(self):
        self.month('查我2028年1月的工作运。', 2028, 1, action='new')
        self.month('前一个月呢？', 2027, 12, '2028年1月')
        self.month('改看五月呢？', 2027, 5, '2027年12月')
        self.month('改成2031年四月，我的工作运如何？', 2031, 4)
        self.month('回到本月，我的工作运怎么样？', 2026, 12)
        self.month('再向后移一个月看看。', 2027, 1, '2026年12月')
        self.month('那上个月呢？', 2026, 11)

    def test_fresh_single_month_required(self):
        anchor = dict(summary='写答提及2032年2月', question='问某月', verified=['month'],
                      period_target='2028年2月')
        shift = advisory_context.continued_month
        self.assertEqual(shift('再往后推一个月', anchor), (2028, 3))
        for changes in [dict(summary=''), dict(verified=['year']), dict(period_target=''),
                        dict(verified=['year'], period_target='2028年')]:
            self.assertIsNone(shift('再往后推一个月', {**anchor, **changes}))
        for q in ('比较三月和五月', '下个月', '当前这个月', '明年九月', '往后一个月内', '农历二月'):
            self.assertIsNone(shift(q, anchor))
