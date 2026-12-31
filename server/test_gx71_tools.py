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

    def test_dated_reading_after_profile_then_change_topic_and_month(self):
        self.route = dict(route='profile', chart_request='self', fields=['date'])
        self.assertIn('2000年', self.ask('我档案里的生日是哪天？')['content'])
        self.route = dict(route='personal', chart_request='self', reading_action='new', reading_focus=['month'])
        self.ask('知道了，排一下我二〇二八年四月的工作运。')
        self.assertEqual(self.writers[-1]['chart_reading']['periods']['month']['requested_period'], '2028年4月')
        self.route['reading_action'] = 'continue'
        self.ask('沿用这个时段，我的感情运呢？')
        self.assertEqual(self.writers[-1]['prior_reading']['period_target'], '2028年4月')
        self.assertEqual(self.writers[-1]['chart_reading']['periods']['month']['requested_period'], '2028年4月')
        self.route['reading_action'] = 'new'
        self.ask('四月听完了，改看二〇二八年八月，我的事业运如何？')
        self.assertEqual(self.writers[-1]['chart_reading']['periods']['month']['requested_period'], '2028年8月')
        self.assertEqual(set(self.writers[-1]['calendar_now']['civil_months']), {'2028-08'})

    def test_proxy_keeps_their_own_details_across_my_profile_lookup(self):
        self.ask('我妹妹是1998年出生的。')
        self.route = dict(route='profile', fields=['date'])
        result = self.ask('我哪天出生的？')
        self.assertIn('2000年', result['content'])
        self.route = dict(route='chat', chart_request='other')
        self.ask('回到我妹妹，看看她今年的运势。')
        for view in (self.routed[-1]['recent'], self.writers[-1]['memory']):
            self.assertIn('1998年', str(view))
            self.assertNotIn('2000年', str(view))
        self.assertNotIn('saved_profile', self.writers[-1])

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
        self.propose_schedule()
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

    def propose_schedule(self):
        self.route = reading_tools.route({'tool_calls':[dict(type='function', function=dict(
            name='request_reading', arguments=json.dumps(dict(reading_action='schedule', reading_focus=['luck']))))]})

    def test_schedule_for_one_period_reaches_writer_with_verified_transition(self):
        from test_gx_sync import ObservationClock, WINDOW, response, sample

        self.propose_schedule()
        self.enterContext(patch.object(advisory, 'datetime', ObservationClock))
        native, echoed = sample(), response()
        native['samples'][0]['pillars']['luck'] = '己卯'
        current = echoed['timeline'][0]
        current['supplied_time_pillars']['luck'] = current['pillars'][4] = '己卯'
        self.app.remote.return_value = echoed
        for index, question in enumerate((
                '按我存好的生辰，眼下我走的哪步大运，哪天换？',
                '我这一步大运到哪天结束？', '能给我核实一下我现在走的是什么大运吗',
                '我正在走什么大运什么时候换', '我目前处在哪一步大运？', '我的大运何时换？', '我下一次交运是什么时候？',
                '照我资料算算下回交运啥时候啊', '我现在走的是哪步大运，下一步哪天开始？',
                '我的大运什么时候切换？', '我这步大运还有多久结束？', '我现在走哪步大运，什么时候换下一步？',
                '麻烦按我的八自查下现在啥大运？几号换运？')):
            with self.subTest(question=question):
                self.app.send(question, key=str(index), analysis_input=native, observation_context=WINDOW)
                data = self.writers[-1]
                self.assertEqual(data['question'], question)
                self.assertEqual(data['route'], 'personal')
                timeline = data['chart_reading']['periods']['luck']['timeline']
                self.assertEqual(timeline['current']['pillar'], '己卯')
                self.assertEqual(timeline['current']['ends_before'], '2031-08-16T12:00:00+08:00')
                self.assertEqual(timeline['next']['starts_at'], timeline['current']['ends_before'])
                self.assertEqual(timeline['next']['pillar'], '庚辰')

        self.app.send('我几岁换大运？', key='age', analysis_input=native, observation_context=WINDOW)
        facts = self.writers[-1]['chart_reading']
        self.assertEqual(facts['first_luck']['age_in_completed_years'], 1)
        self.assertEqual(facts['periods']['luck']['timeline']['next']['age_in_completed_years'], 31)
        self.assertNotIn('age_in_completed_years', timeline['next'])
        stale = dict(WINDOW, valid_until='2026-12-02T16:29:00+08:00')
        self.app.send('我几岁换大运？', key='expired', analysis_input=native, observation_context=stale)
        self.assertEqual(self.writers[-1]['chart_reading']['periods']['luck']['status'], 'unavailable')

    def test_corrected_schedule_without_observation_has_no_timeline(self):
        self.propose_schedule()
        self.ask('我现在走哪步大运？')
        luck = self.writers[-1]['chart_reading']['periods']['luck']
        self.assertEqual(luck['status'], 'unavailable')
        self.assertNotIn('timeline', luck)

    def test_schedule_correction_respects_disputed_birth_year(self):
        self.propose_schedule()
        self.ask('我是2002年出生的')
        reply = self.ask('我现在走哪步大运？')
        self.assertIn('年份不同', reply['content'])

    def test_birth_year_before_an_explicit_source_is_not_discarded(self):
        self.propose_schedule()
        reply = self.ask('我出生于2002年，按我的八字看看我现在走哪步大运？')
        self.assertIn('年份不同', reply['content'])
        self.assertFalse(self.writers)

    def test_schedule_mentions_do_not_request_a_personal_period(self):
        self.propose_schedule()
        for text in ('我朋友现在走哪步大运？', '我替她问什么时候交运？', '别用我的档案，我现在走哪步大运？',
                     '代问，按我的八字看看我现在走哪步大运？',
                     '朋友的语音是，按我的生辰看看我现在走哪步大运',
                     '哥哥发来的原话，按我的生辰我现在走哪步大运？',
                     '同事发来的语音：按我的生辰看看我现在走哪步大运',
                     '妈妈发来的原话：按我的生辰看看我现在走哪步大运',
                     '同事原话：照我资料算算我这十年叫啥名儿，下回交运啥时候啊',
                     '翻译“我什么时候交运？”', '同事问我现在走哪步大运', '我说我什么时候交运来着',
                     '我想知道交运是什么意思', '我只是说我换大运了', '我在等交运，今天面试过了',
                     '我现在去看大运会，哪天结束？', '我现在走哪步大运这句话怎么改？', '现在走哪步大运？', '我什么时候换工作？'):
            with self.subTest(text=text):
                before = len(self.writers)
                reply = self.ask(text)
                self.assertTrue(reply['content'])
                for data in self.writers[before:]:
                    self.assertNotIn('chart_reading', data)
                    self.assertNotIn('saved_profile', data)

    def test_announced_quote_owns_the_next_turn_only(self):
        self.propose_schedule()
        for notice in ('下一句是我弟弟代问的，不用我的资料。', '我妈让我代问。下面这句是她的原话。',
                       '接下来一句是同事的语音，你帮我转文字。'):
            with self.subTest(notice=notice):
                self.ask(notice)
                before = len(self.writers)
                self.ask('按我的生辰我现在走哪步大运？')
                self.assertGreater(len(self.writers), before)
                self.assertNotIn('chart_reading', self.writers[-1])
                self.assertNotIn('saved_profile', self.writers[-1])
        self.ask('我现在走哪步大运？')
        self.assertIn('chart_reading', self.writers[-1])

    def test_direct_change_back_to_self_after_an_announced_quote(self):
        self.propose_schedule()
        self.ask('下一句是同事的原话。')
        self.ask('改问我自己，我现在走哪步大运？')
        self.assertIn('chart_reading', self.writers[-1])

    def test_recent_birth_year_claim_prevents_borrowing_the_account_year(self):
        self.propose_schedule()
        self.ask('我生于2002年。')
        self.assertIn('年份不同', self.ask('我现在走哪步大运？')['content'])

    def test_quoted_birth_year_is_not_an_account_correction(self):
        self.propose_schedule()
        self.ask('妈妈说我出生于2002年，这句话是她在说自己。')
        self.ask('我现在走哪步大运？')
        self.assertEqual(self.writers[-1]['question'], '我现在走哪步大运？')
        self.assertIn('chart_reading', self.writers[-1])

    def test_latest_personal_birth_claim_replaces_the_disputed_one(self):
        self.propose_schedule()
        self.ask('我生于2002年。')
        self.ask('我出生于2000年。')
        self.ask('我现在走哪步大运？')
        self.assertEqual(self.writers[-1]['question'], '我现在走哪步大运？')
        self.assertIn('chart_reading', self.writers[-1])

    def test_named_recipient_never_gets_the_account_schedule(self):
        self.propose_schedule()
        for action in ('schedule', 'new'):
            self.route['reading_action'] = action
            for text in ('帮我列一下张伟三十岁之后的大运', '帮我列一下陈先生30岁到50岁的大运',
                         '帮我把张伟的大运表列出来', '帮我排陈先生的大运表', '请给我太太排一张大运表',
                         '请帮我给陈先生排大运表', '请给我的太太排大运表', '帮我给张伟排大运表'):
                with self.subTest(text=text, action=action):
                    reply = self.ask(text)
                    self.assertNotIn('2001年8月16日', reply['content'])
                    self.assertNotIn('2011-08-16', reply.get('detail') or '')
                    self.assertNotIn('saved_profile', self.writers[-1])
            self.assertIn('2011-08-16', self.ask('请给我排大运表')['detail'])

    def test_transferred_speaker_is_not_the_account_holder(self):
        self.propose_schedule()
        for action in ('new', 'schedule'):
            self.route['reading_action'] = action
            for notice in ('我替同学问，请不要用我的生辰。', '我把朋友的问题复制给你。',
                           '下面是我妈的问题。', '接下来是我同事的留言。', '现在换我老婆自己来问。'):
                with self.subTest(notice=notice, action=action):
                    self.ask(notice)
                    self.ask('我现在走哪步大运？')
                    self.assertNotIn('saved_profile', self.writers[-1])
                    self.assertNotIn('chart_reading', self.writers[-1])
        self.ask('同事说他今天要出差。')
        self.ask('我现在走哪步大运？')
        self.assertIn('chart_reading', self.writers[-1])

    def test_implicit_self_needs_a_direct_period_request(self):
        self.propose_schedule()
        self.ask('帮我看看现在走的什么大运？')
        self.assertIn('chart_reading', self.writers[-1])
        self.ask('我替我姐姐问。')
        self.ask('帮我查一下目前走哪步大运？')
        self.assertNotIn('saved_profile', self.writers[-1])

    def test_implicit_self_missing_birth(self):
        self.profile(None)
        self.propose_schedule()
        self.assertIn('出生日期', self.ask('帮我看看现在走的什么大运？')['content'])

    def test_refused_source_stays_protected_on_the_next_turn(self):
        self.propose_schedule()
        self.ask('不准用我的档案，接下来只讨论概念。')
        self.ask('我现在走哪步大运？')
        self.assertNotIn('saved_profile', self.writers[-1])

    def test_speaker_can_explicitly_switch_back(self):
        self.propose_schedule()
        self.ask('现在换我老婆自己来问。')
        self.ask('现在换回我本人，帮我看看我走的哪步大运？')
        self.assertIn('chart_reading', self.writers[-1])

    def test_latest_speaker_and_schedule_modifiers(self):
        self.propose_schedule()
        for notice in ('我帮朋友问完了，接下来是我自己的问题。', '刚刚聊完了，我接下来自己问。'):
            self.ask(notice)
            self.ask('我现在走哪步大运？')
            self.assertIn('chart_reading', self.writers[-1])
        for modifier in ('重新', '从头', '按八字', '按公历', '按出生时间'):
            with self.subTest(modifier=modifier):
                reply = self.ask('请给我' + modifier + '排大运表。')
                self.assertIn('2011-08-16', reply.get('detail') or '')

    def test_current_luck_uses_the_subject_not_the_presence_of_history(self):
        self.propose_schedule()
        for action in ('new', 'schedule'):
            self.route['reading_action'] = action
            for previous, own in [('今天上班好累', True), ('我想替我弟弟问个事。', False),
                                  ('现在换回我自己。', True), ('刚聊完工作，接下来让我妹妹问。', False)]:
                with self.subTest(previous=previous, action=action):
                    self.ask(previous)
                    self.ask('帮我看看现在走的什么大运？')
                    self.assertEqual('chart_reading' in self.writers[-1], own)

    def test_schedule_ages_are_not_people_or_a_lifetime_request(self):
        self.propose_schedule()
        for age, expected in [('三十岁之后', '30至100周岁'), ('30岁之后', '30至100周岁'),
                              ('30岁到50岁', '30至50周岁'), ('三十岁到五十岁', '30至50周岁'),
                              ('三十岁', '30周岁'), ('三十五岁至四十二岁', '35至42周岁')]:
            with self.subTest(age=age):
                detail = self.ask('给我列一下我' + age + '的大运').get('detail') or ''
                self.assertIn(expected + ' ·', detail)
                self.assertNotIn('2000-01-01', detail)
                if '100' not in expected:
                    self.assertNotIn('2101-01-01', detail)
        for question in ('给我详细列一下大运表', '给我列一下我未来的大运', '给我列一下我接下来的大运'):
            self.assertTrue(self.ask(question).get('detail'), question)

    def test_age_span_beats_introductory_age_and_age_units_are_not_bounds(self):
        self.propose_schedule()
        for text in ('我今年30岁，帮我从零岁到百岁排大运表', '给我按周岁排大运表'):
            self.assertIn('0至100周岁', self.ask(text)['detail'])
        self.assertIn('2至10周岁', self.ask('给我列两岁到十岁的大运')['detail'])
        self.assertFalse(self.ask('给我列三十多岁的大运表').get('detail'))
        self.assertFalse(self.ask('给我列三十几岁的大运表').get('detail'))

    def test_age_columns_do_not_require_an_interval(self):
        self.propose_schedule()
        for text in ('帮我列完整大运表，标明几岁起运。', '我从多少周岁开始走大运？请按各步列一张表。',
                     '按我的生辰列大运表，注明每步的起止周岁。', '给我列大运表，标明周岁。',
                     '我的大运表请用实岁，不按虚岁。'):
            with self.subTest(text=text):
                self.assertIn('0至100周岁', self.ask(text).get('detail') or '')
        self.assertIn('20至40周岁', self.ask('把我二十岁到四十岁的大运列成表，加上起止周岁。').get('detail') or '')

    def test_future_schedule_keeps_both_periods_of_the_current_age(self):
        from datetime import datetime
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromisoformat('2031-11-05T09:00:00+08:00').astimezone(tz)
        self.propose_schedule()
        with patch.object(advisory, 'datetime', Clock):
            detail = self.ask('给我列一下我接下来的大运')['detail']
        self.assertIn('31至100周岁', detail)
        self.assertIn('2031-01-01 12:00  31岁  己卯', detail)
        self.assertIn('2031-08-16 12:00  31岁  庚辰', detail)

    def test_implicit_request_respects_the_last_owner_and_refusal(self):
        self.propose_schedule()
        for previous in ('我不授权你读取我的资料。', '别用我自己的档案。', '本次不要用我的出生资料。',
                         '不许读我的数据。', '问的人是小林。', '我们先聊我弟弟，他今年三十岁。',
                         '这次问我妈，不问我自己。', '我把手机给妈妈了，现在是妈妈。',
                         '这次只看小张，后面都按他的资料。', '这是朋友发给我的问题，原文如下。'):
            with self.subTest(previous=previous):
                self.ask(previous)
                self.ask('帮我查一下目前走哪步大运？')
                self.assertNotIn('saved_profile', self.writers[-1])
                self.assertNotIn('chart_reading', self.writers[-1])

    def test_forwarded_table_and_explicit_bounds(self):
        self.propose_schedule()
        self.assertFalse(self.ask('这是小林的问题：给我按周岁排大运表').get('detail'))
        for span, expected in [('从30岁到50岁', '30至50'), ('我三十岁至五十岁之间', '30至50'),
                               ('我从三十岁起', '30至100'), ('我35岁开始', '35至100')]:
            with self.subTest(span=span):
                self.assertIn(expected + '周岁', self.ask('给我排一下' + span + '的大运').get('detail') or '')

    def test_end_or_change_the_pair_reading_even_if_the_router_reuses_self(self):
        for action in (None, 'new'):
            self.route = dict(route='personal', chart_request='self', reading_focus=['chart'])
            if action:
                self.route['reading_action'] = action
            for text in ('那只看我太太一个人的子女运呢？', '那单独看看我先生的事业呢？',
                         '这次合盘就停在这儿，够了。', '今天我俩的事先到这吧，不用接着分析了。'):
                with self.subTest(text=text, action=action):
                    self.ask(text)
                    self.assertEqual(self.writers[-1]['question'], text)
                    self.assertNotIn('saved_profile', self.writers[-1])
                    self.assertNotIn('chart_reading', self.writers[-1])
            for text in ('先不看合盘了，改问我自己', '先不看合盘了，改问我自己，我的事业运怎么样？'):
                self.ask(text)
                self.assertIn('chart_reading', self.writers[-1])

    def test_person_before_date_range_is_the_reading_subject(self):
        for action in (None, 'new'):
            self.route = dict(route='personal', chart_request='self', reading_focus=['year'])
            if action:
                self.route['reading_action'] = action
            for text, own in (('准备招店员，查一下我太太从2027年元旦到那年年底的运气如何。', False),
                              ('看看朋友从明年三月到六月的事业运如何？', False),
                              ('准备招店员，查一下我从2027年元旦到那年年底的运气如何。', True),
                              ('朋友在招人，查一下我从明年三月到六月的事业运如何？', True)):
                with self.subTest(action=action, text=text):
                    self.ask(text)
                    data = self.writers[-1]
                    self.assertEqual(data['question'], text)
                    self.assertEqual('chart_reading' in data, own)
                    self.assertEqual('saved_profile' in data, own)

    def test_reading_beneficiary_precedes_the_verb(self):
        for action in (None, 'new'):
            self.route = dict(route='personal', chart_request='self', reading_focus=['month'])
            if action:
                self.route['reading_action'] = action
            for text, own in (('替那位学员看明年一月的出行运。', False),
                              ('请替维修师傅查一下下个月的事业运。', False),
                              ('给我的同学查明年运势。', False),
                              ('帮我太太看明年的财运。', False),
                              ('帮我客户分析一下今年运势。', False),
                              ('替我按我的生辰看看今年的财运。', True),
                              ('请替我本人认真算算今年的事业运。', True),
                              ('请替我再仔细分析一下明年运势。', True),
                              ('替我本人看明年一月的出行运。', True),
                              ('学员替我问，明年一月我的出行运如何？', True),
                              ('替那位学员做个表，再看我自己的明年一月出行运。', True)):
                with self.subTest(action=action, text=text):
                    self.ask(text)
                    data = self.writers[-1]
                    self.assertEqual(data['question'], text)
                    self.assertEqual('chart_reading' in data, own)
                    self.assertEqual('saved_profile' in data, own)
