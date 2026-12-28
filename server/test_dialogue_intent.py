"""App turn decisions with synthetic profiles, real history and no network."""
import json
import unittest
from unittest.mock import Mock, patch

import advisory
import advisory_days
import advisory_routing
import server
import test_feng_shui
from test_shape_chat import PROFILE


class DialogueIntent(unittest.TestCase):
    def setUp(self):
        self.app = test_feng_shui.FengShuiTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.reply))
        self.enterContext(patch.object(advisory, 'analyze', return_value={'current': None}))
        self.enterContext(patch('advisory.classics_search.retrieve', return_value={}))
        self.route = {'route': 'chat', 'chart_request': 'none'}
        self.sequence = 0

    def reply(self, system, data, purpose):
        self.calls.append(purpose)
        if purpose == 'routing':
            return dict(self.route)
        self.assertEqual(purpose, 'answer')
        self.writer = data
        return {'answer': '合成答复。', 'source_ids': []}

    def turn(self, question, mode):
        self.sequence += 1
        self.calls = []
        self.writer = {}
        msg = self.app.send(question, str(self.sequence))['message']
        self.assertEqual(mode, msg['answer_mode'], question)
        self.assertLessEqual(self.calls.count('routing'), 1)
        self.assertLessEqual(self.calls.count('answer'), 1)
        return msg['content']

    def save_profile(self):
        with self.app.db as con:
            con.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(PROFILE),))

    def test_explicit_luck_requests_use_the_reading_path_even_if_classified_as_chat(self):
        for q in ('我最近运气怎么样？', '请帮我算算最近的运气。', '我的运势如何？'):
            self.assertIn('生辰资料', self.turn(q, 'tianji'))
            self.assertNotIn('answer', self.calls)
        self.save_profile()
        for q in ('运气怎么样？', '我最近运气怎么样？', '下个月运气如何？', '明年我的运气怎么样？'):
            self.turn(q, 'tianji')
            self.assertEqual((self.writer['route'], self.writer['question']), ('personal', q))
            self.assertIn('chart_reading', self.writer)

    def test_separate_outlook_question_after_mishap_uses_only_the_requested_day(self):
        from test_advisory_days import CalendarClock
        self.enterContext(patch.object(advisory, 'datetime', CalendarClock))
        self.enterContext(patch('storage.stamp', return_value='2026-12-20T09:04:00Z'))
        self.save_profile()
        for route in ({'route':'chat', 'chart_request':'none'},
                      {'route':'personal', 'chart_request':'self', 'reading_focus':['day']}):
            self.route = route
            for q, date in (('今天打碎了杯子，明天运气怎么样？', '2026-12-21'),
                            ('今天打碎了杯子，明天运势怎么样？', '2026-12-21'),
                            ('今天打碎了杯子，那明天运气怎么样？', '2026-12-21'),
                            ('今天打碎了杯子，那明天运势怎么样？', '2026-12-21'),
                            ('昨天摔了一跤，后天运气咋样？', '2026-12-22'),
                            ('昨天摔了一跤，那么我后天运气咋样？', '2026-12-22')):
                with self.subTest(route=route['route'], question=q):
                    for question in (q, '那天的财运呢？'):
                        self.turn(question, 'tianji')
                        self.assertEqual(question, self.writer['question'])
                        day = self.writer['chart_reading']['periods']['day']
                        self.assertEqual(day.get('requested_period'), date, question)
            for q in ('昨天摔了一跤，那明后天的运势如何？', '今天打碎了杯子，明天和后天的运气怎么样？',
                      '今天打碎了杯子，明天和后天的运势怎么样？', '今天打碎了杯子，那明天与后天的运气如何？'):
                with self.subTest(route=route['route'], question=q):
                    for question in (q, '那两天的财运呢？'):
                        self.turn(question, 'tianji')
                        self.assertEqual(question, self.writer['question'])
                        days = self.writer['chart_reading']['periods']['day']['windows']
                        self.assertEqual([d['requested_period'] for d in days], ['2026-12-21', '2026-12-22'])

    def test_only_conjunctions_between_dates_are_removed(self):
        self.assertEqual(advisory_days._without_dates('明天、后天和大后天我和对方的运气怎么样？'),
                         '我和对方的运气怎么样？')
        self.assertEqual(advisory_days._without_dates('我和明天来的朋友'), '我和来的朋友')

    def test_mentions_of_luck_do_not_request_a_reading(self):
        self.save_profile()
        for q in ('我最近运气真差。', '运气', '朋友问我最近运气怎么样？', '不想算运气，只想吐槽。',
                  '帮我把“我最近运气怎么样？”翻译成英文。', '帮我写一句祝你好运气的祝福。'):
            self.turn(q, 'renli')
            self.assertNotIn('chart_reading', self.writer)
        self.route = {'route':'personal', 'chart_request':'self', 'reading_focus':['day']}
        for q in ('摔了一跤，是不是我运气不好？', '今天打碎了杯子，那是不是说明我运气不好？',
                  '我今天打碎了杯子，真倒霉。',
                  '右眼皮一直跳，有点疼怎么办？', '打碎杯子，别人说我运气差。',
                  '摔了一跤，别分析我的运气，陪我聊聊。', '先别给我算运气。'):
            self.turn(q, 'renli')
            self.assertNotIn('chart_reading', self.writer)

    def test_method_not_profile_availability_decides_a_choice(self):
        q = '留在现在的公司还是回老家，按我的命你怎么看？'
        self.assertIn('生辰资料', self.turn(q, 'tianji'))
        self.assertNotIn('answer', self.calls)
        self.save_profile()
        self.turn(q, 'tianji')
        self.assertEqual('personal', self.writer['route'])
        self.route = {'route': 'personal', 'chart_request': 'self'}
        self.turn('留在原公司还是去创业？', 'renli')
        self.assertNotIn('chart_reading', self.writer)

    def test_pair_method_followups_need_no_personal_chart(self):
        self.save_profile()
        self.assertIn('甲方', self.turn('帮我和他合盘', 'tianji'))
        self.assertEqual([], self.calls)
        for q in ('假如我只知道他的生日呢？', '他的出生时间是估的，这份资料可信吗？',
                  '能从合盘推断他真实的动机吗？'):
            self.turn(q, 'tianji')
            self.assertEqual('theory', self.writer['route'])
            self.assertEqual(q, self.writer['question'])
            self.assertNotIn('saved_profile', self.writer)
            self.assertNotIn('chart_reading', self.writer)
        self.turn('算了，先不看了。陪我聊聊天吧。', 'renli')
        self.turn('他的生日快到了，送什么好？', 'renli')

    def test_new_scope_and_quoted_tasks_take_precedence(self):
        self.turn('帮我和朋友合盘', 'tianji')
        self.assertIn('生辰资料', self.turn('先别合盘了，看看我的八字。', 'tianji'))
        self.assertIn('甲方', self.turn('不看我的八字，只看我们两个人的合盘', 'tianji'))
        self.route = {'route': 'personal', 'chart_request': 'self'}
        for q in ('我不想合盘了，聊点实际的。', '请把今天的运势写成一句祝福。',
                  '“我的八字怎么看？”这句话语气自然吗？', '朋友问我“帮我合盘”，怎么回他？'):
            self.turn(q, 'renli')
            self.assertEqual('chat', self.writer['route'])
            self.assertNotIn('chart_reading', self.writer)

    def test_previous_mode_absent_requires_evidence_from_the_user(self):
        q = '找到了两处记载，一个写22:58，一个写23:03，要紧吗？'
        self.turn(q, 'renli')
        self.turn('想给我和对象合盘，生日都有。', 'tianji')
        for question in ('我能不能先填中午？', q, '差几分钟会影响合盘吗？'):
            with self.app.db as con:
                con.execute('DELETE FROM answer_modes')
            self.turn(question, 'tianji')
            self.assertEqual('theory', self.writer.get('route'))
        self.turn('换个话题，明天几点开会？', 'renli')
        self.turn('日期能不能先填明天？', 'renli')

    def test_pair_form_followup_needs_an_active_request_not_a_mention(self):
        q = '双方的年月日都有，就不知道他几点生。能不能直接填中午十二点？'
        for topic, expected in (('我和他想在这里合盘。', 'method'), ('刚刷到合盘视频。', None)):
            rows = [dict(role='user', content=topic)]
            self.assertEqual(advisory_routing.pair_question(q, rows, None), expected)
        self.turn('看完合盘，我心里有点难受。', 'renli')

    def test_memory_challenge_and_interpretation_basis(self):
        self.turn('出差前我把车次又核了一遍。', 'renli')
        self.route = {'route': 'personal', 'chart_request': 'self', 'result_followup': 'basis'}
        self.turn('你说我做决定前总会先算时间，这个判断是从哪儿来的？', 'renli')
        self.assertEqual('chat', self.writer['route'])
        self.assertIn('生辰资料', self.turn('你说我的命盘喜木火，依据是什么？', 'tianji'))

    def test_stopping_a_reading_also_changes_the_next_implicit_turn(self):
        self.save_profile()
        self.route = {'route': 'personal', 'chart_request': 'self', 'reading_focus': ['chart']}
        self.turn('按我的八字看看事业。', 'tianji')
        self.turn('先不算了，今天只想有人听我说说。', 'renli')
        self.assertNotIn('chart_reading', self.writer)
        self.turn('然后呢？', 'renli')
        self.assertNotIn('chart_reading', self.writer)
        self.turn('先别安慰我，帮我看看我的命盘。', 'tianji')
        self.assertIn('chart_reading', self.writer)

    def test_skip_classification_only_for_unambiguous_chat(self):
        for question in ('我摔了一跤，跟我的命有没有关系？', '工作上有点烦，先别帮我想办法，听我说会儿就好。'):
            self.turn(question, 'renli')
            self.assertEqual(['answer'], self.calls)
        for question in ('还记得我上次摔倒了吗？', '我妹妹摔倒了，我该怎么帮她？',
                         '把“我摔了一跤”改写成英文', '我打碎了杯子，按我的八字看喜用。'):
            self.assertIsNone(advisory_routing.local_intent(question, []))
        history = [dict(role='user', content='接下来每句话都翻译成英文。')]
        self.assertIsNone(advisory_routing.local_intent('我摔了一跤。', history))

    def test_streaming_local_chat_skips_router_and_replay_skips_writer(self):
        self.calls = []
        stream = Mock(spec=server.TurnStream)
        def write(system, data, purpose, emit):
            emit('我听着。')
            return '我听着。'

        q = '今天开会有点烦。我只想跟人说说，别给我列计划。'
        with patch('streaming.model_text', side_effect=write) as writer:
            result = self.app.send(q, stream=stream)
            self.assertEqual(self.app.send(q), result)
            writer.assert_called_once()
        self.assertEqual(self.calls, [])
        self.assertEqual(result['message']['answer_mode'], 'renli')
        deltas = [d for (kind, d), _ in stream.event.call_args_list if kind == 'delta']
        self.assertEqual([(d['text'], d['answer_mode']) for d in deltas], [('我听着。', 'renli')])
