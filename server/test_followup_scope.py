"""Synthetic App conversations without a stored reading."""
import unittest

import test_advisory_days


def turns(*questions):
    return [dict(role=role, content=text) for question in questions
            for role, text in [('user', question), ('assistant', '想问哪个时间？')]]


class FollowupScopeTests(unittest.TestCase):
    def setUp(self):
        self.app = test_advisory_days.RequestedDays()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.app.routing = dict(route='personal', chart_request='self', reading_action='continue',
                                reading_focus=['month'])
        self.history = turns('根据我的盘看一看事业。', '按自然月算。')

    def replay(self, question, history):
        state = {}
        self.app.ask(question, recent=history, reading_state=state, previous_mode='renli',
                     on_mode=lambda mode: None, on_reading=lambda **kw: None)
        self.assertNotIn('prior_reading', self.app.payloads[-1])
        return state.get('current', {}), self.app.payloads[-1]

    def test_pending_instruction_gets_new_month_evidence(self):
        for proposal in (self.app.routing, dict(route='chat')):
            self.app.routing = proposal
            state, payload = self.replay('换成二〇二八年九月呢？', self.history)
            self.assertEqual(state['period_target'], '2028年9月')
            rows = payload['chart_reading']['periods']['month']['civil_window']['segments']
            self.assertTrue(rows[0]['starts_at'].startswith('2028-09-01'))
            self.assertTrue(rows[-1]['until_exclusive'].startswith('2028-10-01'))

    def test_definition_must_belong_to_an_active_request(self):
        for start, expected in [('结合我的命盘看本月的专注力。', True), ('帮我写份专注力计划。', False)]:
            state, payload = self.replay('下个月呢？', turns(start, '我指的专注力是能安静画画。'))
            self.assertEqual('chart_reading' in payload, expected)
            self.assertEqual(bool(state), expected)

    def test_direct_chart_instruction(self):
        self.app.routing = dict(route='chat')
        state, _ = self.replay('按我的盘看下个月。', [])
        self.assertEqual(state['period_target'], '2027年1月')

    def test_no_permission_from_reply_or_interruption(self):
        unsolicited = turns('周末做什么菜？')
        unsolicited[-1]['content'] = '我看了你的八字，要换月份吗？'
        for history in ([], unsolicited, self.history + turns('帮忙写一份调休申请。'),
                        self.history + turns('先不看盘了。'), self.history + turns('再看我姐的。')):
            with self.subTest(history=history):
                state, payload = self.replay('那公历五月呢？', history)
                self.assertFalse(state)
                self.assertNotIn('chart_reading', payload)

    def test_model_cannot_initiate_reading_after_ordinary_task(self):
        self.app.routing['reading_action'] = 'new'
        state, payload = self.replay('那公历五月呢？', turns('帮我规划徒步路线。'))
        self.assertFalse(state)
        self.assertNotIn('chart_reading', payload)

    def test_only_period_refinements(self):
        for text in ('下月帮我写个总结。', '那我弟下月呢？', '紧接着那一个月呢？'):
            with self.subTest(text=text):
                state, payload = self.replay(text, self.history)
                self.assertFalse(state)
                self.assertNotIn('chart_reading', payload)
