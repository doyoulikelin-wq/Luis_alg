"""Authenticated synthetic chats. Deliberately unhelpful router, real account and calendar."""
import json
import unittest
from unittest.mock import patch

import advisory
import reading_tools
import test_feng_shui
from test_shape_chat import PROFILE


class ScheduleTurns(unittest.TestCase):
    def setUp(self):
        self.app = test_feng_shui.FengShuiTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.profile(PROFILE)
        self.route = {'route':'chat'}
        self.writers = []
        self.routed = []
        self.number = 0
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.model))
        self.enterContext(patch.object(advisory.classics_search, 'retrieve', return_value={}))

    def profile(self, profile):
        with self.app.db as con:
            con.execute('UPDATE accounts SET profile=?', (json.dumps(profile) if profile else None,))

    def model(self, system, data, purpose):
        if purpose == 'routing':
            self.routed.append(data)
            return dict(self.route)
        self.writers.append(data)
        return {'answer':'解释一下这个概念。', 'source_ids':[]}

    def ask(self, text):
        self.number += 1
        return self.app.send(text, key=str(self.number))['message']

    def test_chat_and_theory_between_verified_lookups(self):
        first = self.ask('请按我的生辰排一下大运表')
        self.assertIn('2011-08-16', first['detail'])
        self.route = {'route':'theory'}
        self.ask('丁丑大运是什么意思，按照什么来的？')
        self.route = {'route':'chat'}
        self.ask('丁丑之前是什么？')
        self.ask('丁丑是流盘吗')
        count = len(self.writers)
        answer = self.ask('可以帮我按年份梳理一下0到100岁的大运吗？')
        self.assertIn('prior_reading', self.routed[-1])
        self.assertEqual(answer['answer_mode'], 'tianji')
        self.assertIn('2101-01-01', answer['detail'])
        self.assertNotIn('1990', answer['detail'])
        self.assertIn('一致', self.ask('我是00年出生的')['content'])
        check = self.ask('谁来核对，你不是有我的信息吗？')
        self.assertIn('2001年8月16日', check['content'])
        self.assertEqual(count, len(self.writers))

    def test_scope_and_rechecking_a_conflicting_claim(self):
        self.route = reading_tools.route({'tool_calls':[dict(type='function',function=dict(
            name='request_reading',arguments=json.dumps(dict(reading_action='schedule',reading_focus=['luck']))))]})
        result = self.ask('按我的八字列每步大运，20岁至40岁')
        self.assertIn('20至40周岁', result['detail'])
        self.assertNotIn('2101-01-01', result['detail'])
        self.route = {'route':'chat'}
        for q in ['我2002年出生，按年龄列我的大运表', '你不是有我信息吗', '按年份列我的大运表']:
            self.assertIn('年份不同', self.ask(q)['content'])
        self.assertIn('2011-08-16', self.ask('沿用原资料，列我的大运表')['detail'])

    def test_no_account_schedule_for_other_tasks(self):
        self.ask('排一下我的大运表')
        for text in ['什么是大运表', '我的大运表用英语怎么说', '大运表的英文是什么',
                     '我想知道0到100岁的平均身高', '给我女朋友列个大运表', '帮她列个大运表',
                     '用另一个八字排大运表', '别查我的信息，列个大运表']:
            with self.subTest(text=text):
                reply = self.ask(text)
                self.assertNotIn('起运，', reply['content'])
                self.assertNotIn('2000-01-01', reply.get('detail') or '')
                self.assertNotIn('saved_profile', self.writers[-1])

    def test_retrying_the_schedule_tool_does_not_override_a_profile_check(self):
        self.route = dict(route='personal', chart_request='self', reading_action='schedule', reading_focus=['luck'])
        self.assertIn('2011-08-16', self.ask('按我的生辰排大运表')['detail'])
        for text in ('谁来核实，你不是有我信息吗？', '我的生辰资料你不是都已经有了吗？'):
            reply = self.ask(text)
            self.assertIn('不用再填', reply['content'])
            self.assertFalse(reply.get('detail'))
        self.assertNotIn('起运，', self.ask('我想知道0到100岁的平均身高')['content'])

    def test_profile_status_and_only_real_gaps(self):
        self.assertEqual(self.ask('你不是有我的生辰资料吗？')['content'], '你的生辰资料已经存好了，不用再填。')
        self.profile(dict(PROFILE, hour_known=False))
        reply = self.ask('帮我列一下我的大运表')['content']
        self.assertIn('出生时分', reply)
        self.assertNotIn('出生日期', reply)
        self.assertNotIn('出生地', reply)
        self.assertFalse(self.writers)
