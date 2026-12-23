"""Offline App integration checks for overlapping intents and interrupted retries."""
import json
import unittest
from unittest.mock import Mock, patch

import advisory
import server
import shape_knowledge
import storage
import test_feng_shui as layout
import test_ripple_chat as home
import test_shape_chat as orbit
from test_advisory_days import CalendarClock
from test_chat_images import BLACK, WHITE


class AnswerModeTests(unittest.TestCase):
    def setUp(self):
        fixture = layout.FengShuiTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.send = fixture.send
        self.db = fixture.db
        self.model = self.enterContext(patch.object(advisory, 'model_json'))

    def test_current_task_can_override_stale_reading_even_without_birth_fields(self):
        stale = {'route':'personal', 'chart_request':'self', 'reading_focus':['chart']}
        for i, q in enumerate(('不要看我的八字了，只想聊聊同事的事', '不聊命理了', '不想算命，只要安慰',
                               '我不是在问星图算法，我在问怎么劝朋友', '不要讲命理和风水，我只想聊人际',
                               '不看风水，先停一下。', '不看风水，别再算我的八字', '不看风水，先陪我聊聊',
                               '今天十二时辰宜忌，不对，我只想找人聊聊', '换个话题，我想聊聊工作压力',
                               '今天运势怎么样？算了，陪我聊会儿吧。', '今天运势怎么样？今天先聊到这里吧。',
                               '星图算法是怎么回事，算了，安慰我就好', '请翻译“我的命盘怎么看”')):
            with self.subTest(q=q):
                self.model.reset_mock()
                direct = q == '不看风水，先陪我聊聊'
                self.model.side_effect = ([] if direct else [stale]) + [{'answer':'我在。'}]
                reply = self.send(q, str(i), answer_mode='tianji')['message']
                self.assertEqual((reply['answer_mode'],reply['content']), ('renli','我在。'))
                self.assertEqual([c.args[2] for c in self.model.call_args_list], ['answer'] if direct else ['routing','answer'])
                data = self.model.call_args.args[1]
                self.assertEqual((data['route'],data['answer_mode']), ('chat','renli'))
                self.assertNotIn('生辰',data['instruction'])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM shape_daily_usage').fetchone()[0], 0)

    def test_companionship_after_a_dated_remark_does_not_need_a_chart(self):
        for saved in (False, True):
            if saved:
                with self.db as db:
                    db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
            for i, q in enumerate(('不看风水，今天运气真差，安慰我', '今天运气真差，安慰我',
                                   '我今天运气真差，想吐槽一下', '他今天运气也太差了，陪我聊聊天吧',
                                   '今天运气真差，能不能听我说说？', '我今天运气真差',
                                   '我昨天运气真差，能陪我聊会儿吗？', '我前天运气不错，捡到了钱包',
                                   '今天感觉运势不太好', '我今天运势真好，想跟你分享一下！',
                                   '今天运势也太差了吧，真烦', '昨天运势真差，帮我分析一下我为什么会这么难过。',
                                   '昨天运势真差，我想跟你说说。', '昨天运势真差，我不想让你分析。',
                                   '朋友都说我昨天运势差，帮我分析下怎么跟她沟通。',
                                   '昨天运势真差，怎么和同事沟通你能帮我分析一下吗？',
                                   '帮我分析一下朋友说我昨天运势不好是不是在吓我？',
                                   '帮我分析一下，朋友说我昨天运势不好是不是在吓我？',
                                   '帮我分析下同事说我今天运势差，是在挖苦我吗？',
                                   '帮我分析一下朋友跟我说昨天运势不好是不是在吓唬我？',
                                   '帮我分析下我昨天运势不好这句话是什么意思？',
                                   '我今天感觉运势不太好，能陪我聊会儿吗？', '我昨天运势真好，想和你分享一下。',
                                   '我今天运势真差，怎么让自己开心起来？',
                                   '昨天有人给我八字分析，说我明天运势差。',
                                   '我昨天的运势一言难尽。', '难道这就能说明明天运势不好？',
                                   '今天真是好运气！', '昨天真是好运气呢！', '朋友说“昨天运气如何”，我该怎么回？',
                                   '我没问你昨天的运气怎么样', '他说昨天的运气怎么样？')):
                with self.subTest(saved=saved, q=q):
                    self.model.reset_mock()
                    self.model.side_effect = [{'route':'chat','chart_request':'none'}, {'answer':'我在。'}]
                    reply = self.send(q, f'comfort{saved}{i}')['message']
                    self.assertEqual((reply['answer_mode'], reply['content']), ('renli','我在。'))
                    self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing','answer'])
                    data = self.model.call_args.args[1]
                    self.assertEqual((data['answer_mode'],data['question']), ('renli',q))
                    self.assertNotIn('chart_reading', data)

    def test_luck_questions_keep_dates_but_anecdotes_end_the_reading(self):
        self.enterContext(patch.object(advisory, 'datetime', CalendarClock))
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        chat = {'route':'chat','chart_request':'none'}
        for i, (q, dates) in enumerate((
                ('昨天的运气怎么样？', ['2026-12-19']), ('明天的运气如何？', ['2026-12-21']),
                ('那后天的运气呢？', ['2026-12-22']), ('2027年3月8日的运气怎么样？', ['2027-03-08']),
                ('帮我算算昨天的运气', ['2026-12-19']), ('算一下2027年3月8日的运气', ['2027-03-08']),
                ('为什么我昨天运势不好', ['2026-12-19']),
                ('帮我分析一下为什么我昨天运势不好', ['2026-12-19']),
                ('昨天运势真差，能帮我详细分析一下吗？', ['2026-12-19']),
                ('昨天运势真差，能讲讲原因吗？', ['2026-12-19']),
                ('昨天上午十点的运势不太好，帮我详细分析一下', ['2026-12-19']),
                ('昨天运势差，明天上午十点呢？', ['2026-12-21']),
                ('我想看看2027年3月8日的运气怎么样？', ['2027-03-08']),
                ('能帮我查一下明天的运气吗？', ['2026-12-21']),
                ('我昨天运气真差，明天的运气怎么样？', ['2026-12-21']),
                ('我昨天运气真差，明天运势如何？', ['2026-12-21']),
                ('今天感觉运势不太好，明天的运势如何？', ['2026-12-21']),
                ('明天运势咋样', ['2026-12-21']),
                ('请详细分析明天的运势', ['2026-12-21']),
                ('明天上午十点的运势怎么样？', ['2026-12-21']),
                ('明后天运势分别怎么样', ['2026-12-21','2026-12-22']),
                ('明后天的运势和配饰建议', ['2026-12-21','2026-12-22']),
                ('今天感觉运势不太好，请详细分析明后天的运势', ['2026-12-21','2026-12-22']),
                ('昨天运势真差，看看今天的运势呢？', ['2026-12-20']),
                ('昨天运势还不错，明天怎么样？', ['2026-12-21']),
                ('昨天运势如何，明天的运势如何', ['2026-12-19','2026-12-21']),
                ('我前天运气不错。明后天运气如何？', ['2026-12-21','2026-12-22']),
                ('昨天，明天的运气怎么样？', ['2026-12-19','2026-12-21']),
                ('昨天和明天运气如何？', ['2026-12-19','2026-12-21']),
                ('昨天运气如何，明天运势如何？', ['2026-12-19','2026-12-21']),
                ('你帮我看看昨天运气如何，明天运气如何？', ['2026-12-19','2026-12-21']),
                ('老师，昨天运气好不好，明天的运气怎么样？', ['2026-12-19','2026-12-21']),
                ('能讲讲昨天运气好不好，明天运势如何？', ['2026-12-19','2026-12-21']),
                ('明天和后天的运势怎么样？', ['2026-12-21','2026-12-22']))):
            with self.subTest(q=q):
                self.model.side_effect = [chat, {'answer':'已按日期解读。'}]
                reply = self.send(q, str(i))['message']
                self.assertEqual(reply['answer_mode'], 'tianji')
                data = self.model.call_args.args[1]
                self.assertEqual(data['question'], q)
                day = data['chart_reading']['periods']['day']
                self.assertEqual([w['requested_period'] for w in day.get('windows', [day])], dates)
                if '上午十点' in q:
                    self.assertTrue(data['chart_reading']['periods']['hour']['requested_period'].startswith(dates[0]+'T10:00'))
        self.model.side_effect = [chat, {'answer':'真为你高兴。'}]
        reply = self.send('我这两天运气真好，想跟你分享一下！', 'share')['message']
        self.assertEqual((reply['answer_mode'], reply['content']), ('renli', '真为你高兴。'))
        self.assertNotIn('chart_reading', self.model.call_args.args[1])

    def test_explicit_daily_outlook_requests_survive_a_chat_classification(self):
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        for i, q in enumerate(('今天运势是不是不太好？', '今天运势', '帮我分析一下今天的运势',
                               '为什么今天运势不太好', '今天运势真好，能帮我分析一下吗？',
                               '帮我分析一下我今天的运势是不是不太好？',
                               '今天运势真的很差吗？', '为什么说今天运势差？',
                               '今天感觉运势不太好，帮我分析一下', '先别安慰我，帮我看看今天的运势')):
            with self.subTest(q=q):
                self.model.side_effect = [{'route':'chat','chart_request':'none'}, {'answer':'流日解读。'}]
                reply = self.send(q, str(i))['message']
                data = self.model.call_args.args[1]
                self.assertEqual((reply['answer_mode'], data['question']), ('tianji', q))
                self.assertIn('day', data['chart_reading']['periods'])

    def test_reading_method_can_precede_or_follow_the_request(self):
        self.enterContext(patch.object(advisory, 'datetime', CalendarClock))
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        for route in ({'route':'chat','chart_request':'none'},
                      {'route':'personal','chart_request':'self','reading_focus':['chart']}):
            for i, q in enumerate(('昨天运势真差，能帮我结合八字分析一下吗？',
                                   '昨天运势真差，能结合八字帮我分析一下吗？',
                                   '昨天运势真差，能请你结合命盘再帮我分析一下吗？',
                                   '昨天运势真差，结合我的八字给我详细分析一下。')):
                with self.subTest(route=route['route'], q=q):
                    self.model.side_effect = [route, {'answer':'流日解读。'}]
                    reply = self.send(q, route['route']+str(i))['message']
                    data = self.model.call_args.args[1]
                    self.assertEqual((reply['answer_mode'], data['question']), ('tianji', q))
                    day = data['chart_reading']['periods']['day']
                    self.assertEqual(day['requested_period'], '2026-12-19')

    def test_outlook_mentions_only_start_a_reading_when_requested(self):
        self.enterContext(patch.object(advisory, 'datetime', CalendarClock))
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        for i, (q, mode) in enumerate((
                ('今天这运势啊，真是一言难尽。', 'renli'),
                ('等了很久还是白跑一趟。朋友说我昨天运势差。', 'renli'),
                ('迟到也得怪昨天的运势吗？', 'renli'),
                ('不过我真想看看，按我的八字分析今天的运势。', 'tianji'),
                ('那明天呢？', 'tianji'),
                ('算了，先不看了。我就是心疼那俩小时。', 'renli'),
                ('好啦，晚安。', 'renli'))):
            with self.subTest(q=q):
                self.model.side_effect = [{'route':'chat','chart_request':'none'}, {'answer':'收到。'}]
                reply = self.send(q, str(i))['message']
                data = self.model.call_args.args[1]
                self.assertEqual((reply['answer_mode'], data['question']), (mode, q))
                if mode == 'renli':
                    self.assertNotIn('chart_reading', data)
                else:
                    day = data['chart_reading']['periods']['day']
                    if q == '那明天呢？':
                        self.assertEqual(day['requested_period'], '2026-12-21')

    def test_negated_or_reported_comfort_does_not_cancel_a_reading(self):
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        for i, q in enumerate(('先别安慰我，看看我明天运气怎么样？', '帮我看今天的运势，别只安慰我。',
                               '今天的运势如何？她说她只想安慰我。', '先安慰我一下，再看看我今天的运气。',
                               '今天的运气如何？', '昨天的运气怎么样？别只安慰我。')):
            with self.subTest(q=q):
                route = ({'route':'chat'} if q == '今天的运气如何？' else
                         {'route':'personal','chart_request':'self','reading_focus':['day']})
                self.model.side_effect = [route, {'answer':'流日解读。'}]
                reply = self.send(q, str(i))['message']
                self.assertEqual(reply['answer_mode'], 'tianji')
                self.assertIn('day', self.model.call_args.args[1]['chart_reading']['periods'])

    def test_other_person_is_a_profile_boundary_not_a_request_for_a_reading(self):
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        for i, (question, subject, mode) in enumerate((
                ('他明天就走了，我很难过', 'none', 'renli'),
                ('他今天就走了，我很难过', 'none', 'renli'),
                ('朋友明天过生日，我送什么好？', 'none', 'renli'),
                ('明天朋友过生日，我送什么好？', 'other', 'renli'),
                ('我朋友明天运势如何？', 'none', 'tianji'),
                ('他问我昨天运气如何？', 'none', 'renli'),
                ('他明天的运气怎么样？', 'none', 'tianji'),
                ('帮我看看她的八字', 'other', 'tianji'))):
            with self.subTest(question=question):
                self.model.side_effect = [{'route':'chat','chart_request':subject}, {'answer':'回答。'}]
                reply = self.send(question, str(i))['message']
                data = self.model.call_args.args[1]
                self.assertEqual(reply['answer_mode'], mode)
                self.assertEqual(data.get('answer_mode') == 'renli', mode == 'renli')
                self.assertNotIn('saved_profile', data)
                self.assertNotIn('chart_reading', data)

    def test_topic_switch_preserves_the_new_question_and_its_evidence(self):
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        with patch('classics_search.retrieve', return_value={}):
            for i, q in enumerate(('换个话题，什么是正财？', '换个话题，我想聊聊正财和偏财的区别',
                                   '不看风水，什么是正财？', '先别分析我的八字了。什么是正财？')):
                self.model.side_effect = [{'route':'theory'}, {'answer':'术语解释。'}]
                reply = self.send(q, str(i))['message']
                self.assertEqual(reply['answer_mode'], 'tianji')
                data = self.model.call_args.args[1]
                self.assertEqual((data['route'], data['question']), ('theory', q))
                self.assertIn(advisory._TERMS['正财'], data['native']['definitions'])
                self.assertNotIn(advisory._TERMS['八字'], data['native']['definitions'])
        for i, q in enumerate(('换个话题，明天的运气怎么样？', '不看风水，明天的运气怎么样？',
                               '先不聊風水了；明天的运势怎么样？')):
            self.model.side_effect = [{'route':'personal','chart_request':'self','reading_focus':['day']},
                                      {'answer':'流日解读。'}]
            reply = self.send(q, 'day'+str(i))['message']
            self.assertEqual(reply['answer_mode'], 'tianji')
            data = self.model.call_args.args[1]
            self.assertEqual(data['question'], q)
            self.assertIn('day', data['chart_reading']['periods'])

    def test_profile_lookup_after_declining_a_reading_stays_local(self):
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        for i, (prefix, q, field) in enumerate((
                ('不看风水，', '帮我查一下我的用户名', 'username'),
                ('我不想听风水了。', '我的出生地填了哪里？', 'place'),
                ('不看风水，', '我存的生日是哪天？', 'date'),
                ('别再看日主了，', '我的出生地填了哪里？', 'place'))):
            with self.subTest(q=prefix+q):
                self.model.reset_mock()
                self.model.return_value = {'route':'profile', 'fields':[field]}
                baseline = self.send(q, 'base'+str(i))['message']
                switched = self.send(prefix+q, 'switch'+str(i))['message']
                self.assertEqual(switched['answer_mode'], 'renli')
                self.assertEqual(switched['content'], baseline['content'])
                self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing','routing'])
        self.model.side_effect = [{'route':'profile', 'fields':['place'], 'chart_request':'other'},
                                  {'answer':'没有对方的资料。'}]
        self.send('不聊风水，帮我查一下她的出生地', 'other')
        self.assertNotIn('saved_profile', self.model.call_args.args[1])

    def test_home_terms_use_definitions_even_without_a_profile_on_chat_fallback(self):
        with patch('classics_search.retrieve', return_value={}):
            for i, q in enumerate(('八字里的日主怎么看？', '大运和流年有什么区别？', '什么是正财和偏财？')):
                with self.subTest(q=q):
                    self.model.reset_mock()
                    self.model.side_effect = [{'route':'chat'}, {'answer':'术语解释。'}]
                    reply = self.send(q, str(i))['message']
                    self.assertEqual((reply['answer_mode'], reply['content']), ('tianji', '术语解释。'))
                    self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing','answer'])
                    data = self.model.call_args.args[1]
                    self.assertEqual(data['route'], 'theory')
                    self.assertTrue(data['native']['definitions'])

    def test_personal_fortune_on_chat_fallback_uses_the_existing_profile_gate(self):
        self.model.return_value = {'route':'chat'}
        for i, q in enumerate(('最近财运怎么样？', '接下来一个月我的财运怎么样', '我的运势如何？')):
            with self.subTest(q=q):
                self.model.reset_mock()
                reply = self.send(q, str(i))['message']
                self.assertEqual(reply['answer_mode'], 'tianji')
                self.assertIn('生辰资料', reply['content'])
                self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing'])
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        self.model.reset_mock()
        self.model.side_effect = [{'route':'chat'}, {'answer':'下月解读。'}]
        reply = self.send('下个月财运如何？', 'saved')['message']
        self.assertEqual((reply['answer_mode'], reply['content']), ('tianji', '下月解读。'))
        self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing','answer'])
        data = self.model.call_args.args[1]
        self.assertEqual((data['route'], data['reading_focus']), ('personal', ['month']))
        self.assertIn('month', data['chart_reading']['periods'])

    def test_chat_mentions_and_translated_questions_do_not_start_readings(self):
        mentions = ('你会看八字吗？', '你能看八字吗？', '能算八字吗？', '别人说我八字不好，我有点害怕', '看八字的说我命不好，我很害怕',
                    '我不是问财运，我担心钱不够', '最近工作怎么样？', '帮我翻译“大运和流年有什么区别？”')
        subtitles = ('八字里的日主怎么看？', '最近财运怎么样？', '不看风水，明天的运气怎么样？',
                     '不聊风水，按我的八字看下事业。')
        for i, q in enumerate((*mentions, '接下来每句都翻译成英语。', *subtitles)):
            with self.subTest(q=q):
                self.model.side_effect = [{'route':'chat'}, {'answer':'普通回答。'}]
                reply = self.send(q, str(i))['message']
                self.assertEqual((reply['answer_mode'], reply['content']), ('renli','普通回答。'))
                data = self.model.call_args.args[1]
                self.assertEqual((data['answer_mode'], data['question']), ('renli', q))
                if q in subtitles:
                    self.assertTrue(data['text_task'])
                    self.assertNotIn('saved_profile', data)

    def test_layout_spatial_problems_and_replacement_chart(self):
        for i, q in enumerate(('有人拿风水吓我', '我没让你看风水', '床头靠窗会晒醒吗', '书桌背对门怎么避免屏幕反光',
                               '我不信风水，为了方便老人走路，卧室怎么布置？')):
            with self.subTest(q=q):
                self.model.side_effect = [{'route':'feng_shui'}, {'answer':'普通回答'}]
                self.assertEqual(self.send(q,str(i))['message']['answer_mode'], 'renli')
        for i, q in enumerate(('按风水看这算门冲吗', '那门外呢')):
            self.model.side_effect = [{'detail':layout.SHORT}, {'summary':layout.SHORT}]
            reply = self.send(q,'fs'+str(i))['message']
            self.assertEqual((reply['answer_mode'],reply['detail']), ('tianji',layout.SHORT))
        self.model.side_effect = [{'route':'chat'}, {'answer':'猫咪在玩。'}]
        self.assertEqual(self.send('猫跳上沙发了','cat')['message']['answer_mode'], 'renli')
        for i, route in enumerate(('feng_shui','chat')):
            self.model.side_effect = [{'route':route}]
            reply = self.send('不看风水只问八字喜用', 'chart'+str(i))['message']
            self.assertEqual(reply['answer_mode'], 'tianji')
            self.assertIn('生辰资料', reply['content'])

    def test_explicit_layout_remedies_skip_routing_and_replay_without_calls(self):
        for i, q in enumerate(('床头对着门怎么化解？', '床头朝东有什么忌讳？', '书桌背对门有何讲究？',
                               '镜子正对床怎么化解？', '入户门正对阳台怎么化解？', '书桌背对门，怎么化解？',
                               '大门正对电梯怎么化解？')):
            with self.subTest(q=q):
                self.model.reset_mock()
                self.model.side_effect = [{'detail':layout.SHORT}]
                result = self.send(q, str(i))
                self.assertEqual(result['message']['detail'], layout.SHORT)
                self.assertEqual(self.send(q, str(i)), result)
                self.assertEqual(result['message']['content'],layout.SHORT)
                self.assertEqual([c.args[2] for c in self.model.call_args_list], ['answer'])

    def test_declining_one_reading_does_not_cancel_the_other_in_either_order(self):
        for i, question in enumerate(('帮我看看风水，不用看八字', '不用看八字，帮我看看风水',
                                      '帮我看看风水和八字，八字先不看了',
                                      '看看房间的风水和我的八字，八字先不看了',
                                      '我想看看卧室风水，命理先不看了。')):
            with self.subTest(question=question):
                self.model.reset_mock()
                self.model.side_effect = [{'detail':layout.SHORT}]
                reply = self.send(question, 'layout'+str(i))['message']
                self.assertEqual((reply['answer_mode'], reply['detail']), ('tianji', layout.SHORT))
                self.model.assert_called_once()
                self.assertEqual(self.model.call_args.args[1]['question'], question)
        for i, question in enumerate(('帮我看八字，不用看风水', '不用看风水，帮我看八字',
                                      '帮我看看八字和风水，风水先不看了',
                                      '帮我看看八字和卧室风水，风水先不看了',
                                      '帮我看看客厅的风水和我的八字，风水先不看了',
                                      '我想看看我的八字和新房主卧的风水，先不用看风水。')):
            self.model.side_effect = [{} if i == 2 else {'route':'chat'}]
            reply = self.send(question, 'chart'+str(i))['message']
            self.assertEqual(reply['answer_mode'], 'tianji')
            self.assertIn('生辰资料', reply['content'])
            self.assertNotIn('detail', reply)
        for i, question in enumerate(('不用看风水，也不用看八字', '帮我看看风水，不用看八字，安慰我就好',
                                      '请把“帮我看看风水，不用看八字”翻译成英文')):
            self.model.side_effect = [{'route':'feng_shui'}, {'answer':'普通回答。'}]
            reply = self.send(question, 'ordinary'+str(i))['message']
            self.assertEqual((reply['answer_mode'], reply['content']), ('renli','普通回答。'))

    def test_photo_entrance_reaches_layout_before_writing_but_not_for_everyday_tasks(self):
        for i, question in enumerate(('开门见灶会破财吗', '開門見灶會破財嗎？')):
            stream = Mock(spec=server.TurnStream)
            self.model.reset_mock()
            self.model.side_effect = [{'detail':layout.SHORT}]
            reply = self.send(question, str(i), stream=stream, image_jpeg=BLACK)['message']
            self.assertEqual((reply['answer_mode'], reply['detail']), ('tianji', layout.SHORT))
            self.model.assert_called_once()
            self.assertEqual(self.model.call_args.args[1]['image_jpeg'], BLACK)
            frames = [c.args for c in stream.event.call_args_list]
            self.assertEqual(frames[1][0], 'progress')
            self.assertEqual(frames[1][1]['answer_mode'], 'tianji')
            self.assertEqual(frames[-1], ('delta', {'answer_mode':'tianji','text':layout.SHORT}))
        for i, question in enumerate(('开门见灶怎么避免油烟？', '开门见灶让我害怕，安慰我',
                                      '请翻译“开门见灶会破财吗”')):
            self.model.side_effect = ([{'route':'image'}] if not i else []) + [{'message':'普通图片。'}]
            reply = self.send(question, 'photo'+str(i), image_jpeg=BLACK)['message']
            self.assertEqual((reply['answer_mode'], reply['content']), ('renli', '普通图片。'))

    def test_layout_orientation_and_ellipsis_do_not_override_a_changed_task(self):
        def answer(system, data, purpose):
            if purpose == 'routing':
                return {'route':'chat', 'chart_request':'none'}
            return {'detail':layout.SHORT} if 'rules' in data else {'answer':'日常回答。'}
        self.model.side_effect = answer
        for i, (question, reading) in enumerate((
                ('我在看一本关于风水的书。', False),
                ('我最近因为风水的事很焦虑。', False),
                ('我最近很焦虑，按风水看这算门冲吗？', True),
                ('那要怎么化解？', True),
                ('那一定要加屏风吗？', True),
                ('我不信风水，为了方便老人走路，卧室怎么布置？', False),
                ('我不相信风水，客厅怎么布局？', False),
                ('考虑轮椅通行，那一定要加屏风吗？', False),
                ('我很担心，按风水师的要求买屏风太贵了。', False),
                ('有人拿风水吓我，按风水看这到底算门冲吗？', True),
                ('我只想按传统讲究选大门颜色，哪种更吉利？', True),
                ('我只想知道风水摆件多少钱？', False),
                ('先不看财位，改问客厅的风水。', True),
                ('他拿风水吓我，先别安慰我，讲讲门冲怎么化解。', True),
                ('风水的英文是什么？', False),
                ('帮我看看风水，这个户型怎么样？', True),
                ('想看看家里的风水，房子朝向怎么选？', True),
                ('那客厅的布局呢？', True),
                ('那卧室应该怎么布置？', True),
                ('这套房子的朝向，冬天采光够吗？', False),
                ('那朝向呢？', False),
                ('请帮我看看家里的风水，客厅如何布局？', True),
                ('我不信风水。', False),
                ('我不信风水但想了解床头对门有什么讲究？', True),
                ('我正在学风水。', False),
                ('房子朝向有什么讲究？', True),
                ('不想讨论风水，卧室应该怎么布局？', False),
                ('家居布局怎样方便老人走路？', False))):
            with self.subTest(question=question):
                self.model.reset_mock()
                result = self.send(question, str(i))['message']
                self.assertEqual(result['answer_mode'], 'tianji' if reading else 'renli')
                self.assertEqual('detail' in result, reading)
                self.assertEqual([call.args[2] for call in self.model.call_args_list],
                                 ['answer'] if reading else ['routing','answer'])

    def test_clear_chart_request_after_chat_survives_neutral_routing(self):
        self.model.side_effect = [{'route':'chat'}, {'answer':'慢慢讲。'}]
        self.assertEqual(self.send('今天累得不想动了。')['message']['answer_mode'], 'renli')
        for i, question in enumerate(('我想看下我的八字', '请帮我算一下八字', '从八字看我的事业运怎么样？',
                                      '想请你从命理角度看看我的运势')):
            with self.subTest(question=question):
                self.model.side_effect = [{'route':'chat', 'chart_request':'none'}]
                reply = self.send(question, str(i))['message']
                self.assertEqual(reply['answer_mode'], 'tianji')
                self.assertIn('生辰资料', reply['content'])

    def test_ambiguous_layout_uses_one_semantic_pass_for_the_final_request(self):
        for i, (question, reading) in enumerate((
                ('有人说我家犯门冲吓得我睡不着', False), ('书桌靠墙能省空间吗？', False),
                ('入户门正对阳台能让屋里更通风吗？', False),
                ('大门正对电梯，怎么隔音？', False),
                ('床头对着门，怎么遮光？', False),
                ('床头对着门，隐私问题怎么化解？', False),
                ('为了隐私而非风水，需要装帘子吗？', False),
                ('床头对着门，遮光有什么讲究？', False),
                ('入户门正对阳台，屏风挡光，怎么化解？', False),
                ('镜子正对床，换衣服时没有隐私，怎么化解？', False),
                ('有人拿风水吓我，我家床头对着门怎么化解？', True),
                ('這兩套辦公室格局都租得起，請按工位數和會議室動線比較，不考慮風水。', False),
                ('先别算八字，想听听店铺收银台招财的摆法', True),
                ('先不聊我的八字了，回到刚说的卧室，怎么化解？', True),
                ('换个话题，店铺收银台的位置有什么招财讲究？', True),
                ('我很担心，家里人坚持要加屏风，该怎么沟通？', False))):
            with self.subTest(question=question):
                self.model.reset_mock()
                self.model.side_effect = ([{'route':'feng_shui'}, {'detail':layout.SHORT}]
                                          if reading else [{'route':'chat'}, {'answer':'普通回答'}])
                reply = self.send(question,str(i))['message']
                self.assertEqual(reply['answer_mode'], 'tianji' if reading else 'renli')
                self.assertEqual('detail' in reply, reading)
                self.assertEqual(reply['content'], layout.SHORT if reading else '普通回答')
                self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing','answer'])

    def test_photo_mode_respects_term_questions_versus_image_quality_or_maintenance(self):
        for i, (q, mode) in enumerate((('正官和七杀有什么区别？', 'tianji'),
                                       ('什么是偏印？', 'tianji'),
                                       ('请解释一下图里的偏印。', 'tianji'),
                                       ('解释这张图里食神和伤官。', 'tianji'),
                                       ('图里的日柱字迹清晰吗？', 'renli'),
                                       ('请把图里的四柱抄出来。', 'renli'),
                                       ('图上正官和七杀这几个字清楚吗？', 'renli'),
                                       ('请把图上正官和七杀抄下来', 'renli'),
                                       ('请翻译“图上正官和七杀有什么区别？”', 'renli'),
                                       ('不用解释图里的正官和七杀，只读出文字。', 'renli'),
                                       ('这张八字排盘截图清楚吗？', 'renli'),
                                       ('这张命盘照片模糊吗？', 'renli'),
                                       ('这个风水摆件怎么清洗？', 'renli'))):
            with self.subTest(question=q), patch('chat_images.answer', return_value='图片回复。') as photo:
                self.model.reset_mock()
                answer = self.send(q, str(i), image_jpeg=BLACK)['message']
                self.assertEqual(answer['answer_mode'], mode)
                self.assertEqual(photo.call_args.kwargs['answer_mode'], mode)
                self.model.assert_not_called()

    def test_long_photo_reading_has_local_excerpt_but_ordinary_photo_still_streams(self):
        opening = '正官和七杀都克日主，异性为正官，同性为七杀。'
        detail = opening + '\n\n' + ('甲木是阳木，庚金为阳金，辛金为阴金。金克木，甲木见庚金为七杀，见辛金为正官。'
                                  '乙木是阴木，乙木见庚金为正官，见辛金为七杀。区分时先找到日主，再看克它的天干。'
                                  '还要分清克我和我克，避免把关系看反了。')
        cases = [('tianji', prefix + '正官和七杀有什么区别？') for prefix in ('', '图上', '图里的', '这张图里')]
        cases.extend([('tianji', '请解释图里的偏印。'),
                      ('renli', '请把图上八字抄下来'),
                      ('renli', '图上的八字排盘这几个字清楚吗？'),
                      ('renli', '这张八字排盘截图清楚吗？')])
        pairs = [('tianji', '这两张图里的正官和七杀有什么区别？'),
                 ('renli', '请翻译“这两张图里的正官和七杀有什么区别？”'),
                 ('renli', '请把这两张图上的八字抄下来'),
                 ('renli', '这两张图上的八字排盘这几个字清楚吗？')]
        photos = [(mode, q, BLACK) for mode, q in cases] + [(mode, q, [BLACK, WHITE]) for mode, q in pairs]
        for i, (mode, question, images) in enumerate(photos):
            payload = dict(image_jpegs=images) if isinstance(images, list) else dict(image_jpeg=images)
            stream = Mock(spec=server.TurnStream)
            def deltas():
                return [data['text'] for (kind,data),_ in stream.event.call_args_list if kind=='delta']
            def writer(system, data, purpose, receive):
                self.assertEqual((purpose,data['image_jpeg'],data['question']), ('answer',images,question))
                receive(detail[:10])
                self.assertEqual(deltas(), [] if mode=='tianji' else [detail[:10]])
                receive(detail[10:])
                return detail
            with patch('streaming.model_text', side_effect=writer) as model:
                reply = self.send(question,str(i),stream=stream,**payload)['message']
                self.assertEqual(self.send(question,str(i),**payload)['message'], reply)
                model.assert_called_once()
            self.assertEqual(reply['answer_mode'], mode)
            self.assertEqual(reply['content'], opening if mode=='tianji' else detail)
            self.assertEqual(reply.get('detail'), detail if mode=='tianji' else None)
            self.assertEqual(''.join(deltas()), reply['content'])
            self.assertEqual(storage.as_message(storage.turn_messages(self.db,'c')[-1]), reply)
            self.assertIsNone(storage.last_feng_shui(self.db,'c'))
        self.model.assert_not_called()

    def test_photo_task_and_reference(self):
        with patch('chat_images.answer', return_value='图片回答') as photo:
            self.send('请帮我看看这张图片。',image_jpeg=BLACK)
            self.assertEqual(photo.call_args.kwargs['answer_mode'], 'renli')
        self.model.assert_not_called()
        for i, q in enumerate(('刚才那张图，窗帘是什么颜色？','图里窗帘是什么色')):
            self.model.side_effect = [{'route':'chat'}, {'answer':'浅色。'}]
            reply = self.send(q,'color'+str(i))['message']
            self.assertEqual((reply['answer_mode'],reply['content']), ('renli','浅色。'))
        self.model.side_effect = [{'route':'feng_shui'}, {'detail':layout.SHORT}, {'summary':layout.SHORT}]
        self.assertIn('detail',self.send('刚才那张图，换个角度从风水讲讲。','change')['message'])
        self.model.side_effect = [layout.READING, {'summary':layout.SHORT}]
        reply = self.send('进屋一眼望到底会漏财吗','fs',image_jpeg=BLACK)['message']
        self.assertEqual(reply['answer_mode'], 'tianji')
        self.assertEqual(self.model.call_args.args[1]['image_jpeg'], BLACK)

    def test_reading_characters_and_practical_photo_use(self):
        with patch('chat_images.answer', return_value='图片回答') as image:
            for i, q in enumerate(('图里日柱是哪两个字？','图里这行八字帮我抄写出来。')):
                reply = self.send(q,str(i),image_jpeg=BLACK)['message']
                self.assertEqual((reply['answer_mode'],image.call_args.kwargs['answer_mode']), ('renli','renli'))
            self.model.assert_not_called()
            self.model.return_value = {'route':'image'}
            reply = self.send('镜子对着床会照到换衣服的人吗？','privacy',image_jpeg=BLACK)['message']
            self.assertEqual(reply['answer_mode'], 'renli')
            self.model.assert_called_once()
            self.assertEqual(self.model.call_args.args[2], 'routing')
            self.assertNotIn('image_jpeg', self.model.call_args.args[1])

    def test_subtitle_agreement_keeps_original_words_and_allows_real_resume_after_exit(self):
        translation = {'route':'chat','chart_request':'text_task','delivery_language':'en'}
        agreement = '下面都是字幕台词，请直接翻译成英文。'
        # The instruction leaves both the six-turn router and five-turn image windows.
        for i, q in enumerate((agreement, *('下一站。',) * 6, '我的喜用是什么？','填好了',
                               '命的形状是用什么算法生成的？','不看风水，明天的运气怎么样？')):
            self.model.side_effect = [translation, {'answer':'Subtitle.'}]
            reply = self.send(q,str(i))['message']
            self.assertEqual(reply['answer_mode'], 'renli')
            routing = self.model.call_args_list[-2].args[1]
            self.assertEqual(routing['question'], q)
            if i:
                self.assertEqual([r['content'] for r in routing['recent']].count(agreement), 1)
            data = self.model.call_args.args[1]
            self.assertEqual((data['question'],data['text_task'],data['delivery_language']), (q,True,'en'))
        self.model.side_effect = [{'message':'How is the feng shui?'}]
        reply = self.send('这房子风水好吗？','sub',image_jpeg=BLACK)['message']
        self.assertEqual(reply['answer_mode'], 'renli')
        vision = self.model.call_args.args[1]
        self.assertEqual([r['content'] for r in vision['current_thread']].count(agreement), 1)
        self.model.side_effect = [{'route':'chat'}, {'answer':'好。'}, {'route':'personal','chart_request':'self'}]
        self.send('不用翻译了。','end')
        self.assertIn('生辰资料', self.send('我的喜用是什么？','chart')['message']['content'])
        self.model.reset_mock()
        self.assertEqual(self.send('填好了','resume')['message']['answer_mode'], 'tianji')
        self.model.assert_not_called()

    def test_one_translation_does_not_turn_later_photos_into_subtitles(self):
        self.model.side_effect = [{'route':'chat','chart_request':'text_task','delivery_language':'en'},
                                  {'answer':'Hello.'}, {'detail':layout.SHORT}, {'summary':layout.SHORT}]
        self.send('帮我把接下来这句翻译成英语，只给译文：你好。')
        reply = self.send('这房子风水好吗？','fs',image_jpeg=BLACK)['message']
        self.assertEqual(reply['answer_mode'], 'tianji')
        self.assertIn('detail',reply)

    def test_photo_takes_precedence_over_an_older_star_reference_until_a_new_selection(self):
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(orbit.PROFILE),))
        self.send(orbit.PREFILL,'old',shape_context=orbit.DAILY)
        with patch('chat_images.answer', return_value='照片回答'):
            self.send('看看照片','photo',image_jpeg=BLACK)
        self.model.side_effect = [{'route':'chat'},{'answer':'浅色。'}]
        self.assertEqual(self.send('刚才那张图，窗帘是什么颜色？','color')['message']['answer_mode'],'renli')
        self.send(orbit.PREFILL,'new',shape_context=orbit.DAILY)
        self.assertIn('本命落点',self.send('刚才那张图是什么意思？','follow')['message']['detail'])

    def test_home_card_is_a_reading_even_with_chat_writer(self):
        profile = json.dumps(orbit.PROFILE)
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'",(profile,))
        card = dict(day='庚申', timezone='Asia/Shanghai', score=72,
                    suitable=['整理思路','稳步推进'], avoid=['仓促决定','重复确认'])
        self.model.side_effect = [{'route':'chat','asks_daily_fortune':True}, {'answer':'今天是72分。'}]
        with patch.object(storage,'stamp',return_value='2026-12-12T14:59:59Z'):
            direct = self.send('今天首页的分数是多少？', 'score', daily_fortune=card,
                               profile_revision=server.profile_revision(profile))['message']
            self.assertEqual((direct['answer_mode'], direct['content']), ('tianji','今天首页显示 72 分。'))
            self.model.assert_not_called()
            reply = self.send('今天首页的分数是什么意思？',daily_fortune=card,
                              profile_revision=server.profile_revision(profile))['message']
        self.assertEqual(reply['answer_mode'], 'tianji')
        writer = self.model.call_args.args[1]
        self.assertEqual((writer['route'],writer['daily_fortune']['score']), ('chat',72))
        self.assertNotIn('answer_mode',writer)

    def test_local_turn_followup_switch_replay_and_legacy_history(self):
        stream = Mock(spec=server.TurnStream)
        q = '明天的十二时辰宜忌'
        first = self.send(q, stream=stream, answer_mode='renli')
        self.model.assert_not_called()
        self.assertEqual(first['message']['answer_mode'], 'tianji')
        self.assertNotIn('answer_mode',first['user_message'])
        self.assertEqual(first['message']['client_id'], 'one')
        deltas = [d for (kind,d),_ in stream.event.call_args_list if kind == 'delta']
        self.assertEqual(deltas, [{'text':first['message']['content'],'answer_mode':'tianji'}])
        for i, (text,mode) in enumerate((('继续','tianji'),('那下个月呢？','tianji'),('我和同事吵架了','renli'),
                                        ('那下个月呢？','renli'),('为什么','renli'),('你会看八字吗','renli'))):
            self.model.side_effect = [{'route':'chat'}, {'answer':'接上文。'}]
            self.assertEqual(self.send(text,'follow'+str(i))['message']['answer_mode'], mode)
            self.assertEqual(self.model.call_args.args[1].get('answer_mode') == 'renli', mode == 'renli')
        self.model.reset_mock()
        self.assertEqual(self.send(q), first)
        self.model.assert_not_called()
        self.assertEqual(storage.recent_answers(self.db,'c')[0]['answer_mode'], 'renli')
        self.assertEqual(storage.recent_answers(self.db,'other'), [])
        self.assertEqual(storage.as_message(storage.turn_messages(self.db,'c')[1]), first['message'])
        with self.db as db:
            db.execute("INSERT INTO messages VALUES('u','c','legacy','user','旧问题','[]','0')")
            db.execute("INSERT INTO messages VALUES('a','c','legacy','assistant','旧回复','[]','0')")
        self.assertNotIn('answer_mode',self.send('旧问题','legacy')['message'])
        self.assertIsNone(storage.recent_answers(self.db,'c')[0]['answer_mode'])
        with self.db as db:
            db.execute("DELETE FROM conversations WHERE id='c'")
        self.assertIsNone(self.db.execute('SELECT 1 FROM answer_modes').fetchone())

    def test_upgrade_keeps_unlabelled_legacy_turn(self):
        with self.db as db:
            db.execute('DROP TABLE answer_modes')
            db.execute("INSERT INTO messages VALUES('u','c','legacy','user','旧问题','[]','0')")
            db.execute("INSERT INTO messages VALUES('a','c','legacy','assistant','旧回复','[]','0')")
        storage.initialize()
        self.assertNotIn('answer_mode', self.send('旧问题','legacy')['message'])
        self.model.assert_not_called()
        self.assertEqual(self.send('明天的十二时辰宜忌')['message']['answer_mode'], 'tianji')


class TurnRouterTests(unittest.TestCase):
    def test_feng_shui_redirect_to_mechanism_keeps_legacy_orbit_version(self):
        fixture = orbit.ShapeChatTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.send('从现在起，每句中文都翻成英文字幕。')
        fixture.advice.return_value = (shape_knowledge.MechanismRequest('elements'), [])
        question = '风水里的五行和命的形状里五行粒子的算法一样吗？'
        reply = fixture.send(question, shape_context=orbit.ANNUAL)
        self.assertTrue(0 < len(reply['message']['content']) <= 100)
        self.assertEqual(reply['message']['detail'], shape_knowledge.TOPICS['elements']['legacy_answer'])
        self.assertEqual(fixture.usage(), 1)

    def test_image_beats_home_and_mechanism_but_must_still_validate_attachment(self):
        fixture = home.RippleChatTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.mock_writer()
        question = '命的形状是用什么算法生成的？这个时辰为什么宜动？'
        with patch('streaming.PROVIDER','openai'), patch('chat_images.answer', return_value='已读图片') as image:
            with self.assertRaises(storage.Fault) as invalid:
                fixture.send(question, image_jpeg=BLACK, shape_context=home.MOVE | {'settle': True})
            self.assertEqual(invalid.exception.code, 'ripple_mismatch')
            args = dict(client='photo', image_jpeg=BLACK, shape_context=home.MOVE)
            answer = fixture.send(question, **args)
            self.assertEqual(answer['message']['content'], '已读图片')
            self.assertEqual(fixture.send(question, **args), answer)
            image.assert_called_once()
            self.assertEqual(image.call_args.args[4], home.MOVE)
        fixture.compose.assert_not_called()
        fixture.normal.assert_not_called()
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM ripple_readings').fetchone()[0], 0)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM shape_daily_usage').fetchone()[0], 0)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM messages').fetchone()[0], 2)

    def test_interrupted_implicit_attachment_retries_require_the_original_wire_shape(self):
        fixture = orbit.ShapeChatTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        question = '请解释一下复利'
        attached = {'shape_context': orbit.DAILY | {'mode': 'implicit'}}
        for client, first, different in [('a', attached, {}), ('b', {}, attached)]:
            with self.subTest(client=client):
                fixture.advice.side_effect = storage.Fault(502, 'model_stream_incomplete', '模拟断流')
                with self.assertRaises(storage.Fault) as failed:
                    fixture.send(question, client=client, **first)
                self.assertEqual(failed.exception.code, 'model_stream_incomplete')
                fixture.advice.side_effect = None
                with self.assertRaises(storage.Fault) as conflict:
                    fixture.send(question, client=client, **different)
                self.assertEqual(conflict.exception.code, 'id_conflict')
                reply = fixture.send(question, client=client, **first)
                self.assertEqual(reply['message']['content'], '普通咨询')
                self.assertEqual(fixture.send(question, client=client, **first), reply)
        self.assertEqual(fixture.advice.call_count, 4)
