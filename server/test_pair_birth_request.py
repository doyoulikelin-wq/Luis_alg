"""A dated request about us can use the existing pair form without guessing a chart."""
import json
import unittest
from unittest.mock import Mock, patch

import dao_context
import server
from test_dao_context import PAIR, trial
from test_gx_sync import PROFILE


REQUEST = '换个话题，按八字给我俩合盘，看相处上容易在哪儿卡住。他是公历1999年5月8日上午十点在杭州出生的。'


class PairBirthRequestTests(unittest.TestCase):
    def test_saved_birth_needs_no_reentry_in_json_and_stream(self):
        from test_feng_shui import FengShuiTests
        app = FengShuiTests()
        self.addCleanup(app.doCleanups)
        app.setUp()
        profile = dict(PROFILE, calendar='solar', year=2000, month=1, day=1, hour=12, minute=0,
                       birthplace='合成地', birth_timezone='Asia/Shanghai', birth_longitude=120)
        with app.db:
            app.db.execute('UPDATE accounts SET profile=? WHERE id=?', (json.dumps(profile), 'a'))

        def route(system, data, purpose):
            self.assertEqual(purpose, 'routing')
            return dict(route='personal', chart_request='other', reading_focus=['chart'])

        with patch('advisory.model_json', side_effect=route), patch('dao_compute.pair') as compute:
            for stream in (None, Mock(spec=server.TurnStream)):
                result = app.send(REQUEST, 'json' if stream is None else 'stream', stream=stream)['message']
                text = result['content']
                self.assertEqual(result['answer_mode'], 'tianji')
                self.assertIn('不用重填', text)
                self.assertIn('添加对方', text)
                self.assertIn('开始合盘', text)
                for term in ('没看到', '四柱', '年柱', '合成地'):
                    self.assertNotIn(term, text)
                if stream:
                    events = [call.args[1] for call in stream.event.call_args_list if call.args[0] == 'delta']
                    self.assertEqual(events[0]['answer_mode'], 'tianji')
                    self.assertEqual(''.join(event['text'] for event in events), text)
            compute.assert_not_called()

    def test_only_a_direct_request_can_open_the_form_prompt(self):
        for question in ('请帮我和男朋友合盘，他出生于1999年5月8日。', '她的生日是1999-05-08，帮我们合个盘。',
                         '按八字给我俩合盘\n他是公历1999年5月8日上午十点在杭州出生的。',
                         '用我的八字和对方合婚，对方农历1999年四月初八出生。'):
            with self.subTest(question=question):
                self.assertIn('添加对方', dao_context.comparison(question, [], None))
        for question in ('转述一下：“' + REQUEST + '”', '请翻译：' + REQUEST,
                         '她说要帮我俩合盘。他是1999年5月8日出生的。',
                         '她说，帮我俩合盘。他是1999年5月8日出生的。',
                         '帮我写一段话，给我俩合盘，他是1999年5月8日出生的。',
                         '别给我俩合盘。他是1999年5月8日出生的。',
                         '我俩合盘需要哪些资料？他是1999年5月8日出生的。',
                         '帮我俩合盘，1999年5月8日适合结婚吗？',
                         REQUEST + '算了，换个话题。'):
            with self.subTest(question=question):
                self.assertIsNone(dao_context.comparison(question, [], PROFILE))

    def test_refusal_and_previously_verified_pair_are_separate(self):
        prior = [dict(role='user', content=PAIR)]
        refusal = '接下来都别用已保存的盘。'
        with patch('dao_compute.pair', side_effect=trial) as compute:
            for question, history in ((REQUEST + refusal, prior), (REQUEST, prior + [dict(role='user', content=refusal)])):
                text = dao_context.comparison(question, history, PROFILE)
                self.assertIn('添加对方', text)
                self.assertNotIn('已存', text)
                self.assertNotIn('重填', text)
            compute.assert_not_called()
            self.assertIn('directions', dao_context.comparison(PAIR, [], PROFILE))
            self.assertIn('directions', dao_context.comparison(
                '用我的八字和对方合盘，对方壬子 癸卯 甲寅 丙寅', [], PROFILE))
            self.assertEqual(compute.call_count, 2)
