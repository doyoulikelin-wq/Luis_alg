"""App reading decisions against the public GX example, with no live providers."""
import unittest
from unittest.mock import patch

import advisory
import streaming
from test_gx_sync import ObservationClock, PROFILE, WINDOW, response, sample


AT = '2026-12-02T08:30:00Z'
CHAT = dict(route='chat', chart_request='none')
OUTLOOK = '请看看我近来的运。'
WORK = '帮我看看今日的工作运。'
FOLLOW_UP = '怎么会这样？再算一算'


def tool(action, focus='chart'):
    return dict(route='personal', chart_request='self', reading_action=action, reading_focus=[focus])


class ReadingDecisions(unittest.TestCase):
    def setUp(self):
        self.history = []
        self.mode = None
        self.prior = None
        self.enterContext(patch.object(advisory, 'datetime', ObservationClock))
        self.enterContext(patch.object(advisory, 'private_file', return_value='fixture'))
        self.engine = self.enterContext(patch.object(advisory, 'remote', return_value=response()))
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.model))
        self.enterContext(patch.object(streaming, 'model_text', side_effect=self.stream))
        self.enterContext(patch.object(advisory.classics_search, 'retrieve', return_value={}))

    def model(self, system, data, purpose):
        if purpose == 'routing':
            self.assertIsNone(self.routing)
            self.routing = data
            if data.get('reading_tools'):
                self.assertIn('request_reading', system)
            return dict(self.route)
        self.writer = data
        return {'answer':'先做一次小范围试验。', 'source_ids':[]}

    def stream(self, system, data, purpose, emit):
        text = self.model(system, data, purpose)['answer']
        emit(text)
        return text

    def turn(self, question, route=CHAT, *, live=True, stream=False, native=True, profile=PROFILE):
        self.route, self.routing, self.writer = route, None, {}
        modes, chunks = [], []
        state = {'prior':self.prior} if self.prior else {}
        delta = chunks.append if stream else None
        result, _ = advisory.answer(
            question, {'current_thread':self.history.copy()}, profile, sample() if native else None,
            observation_context=WINDOW, on_mode=modes.append, on_reading=lambda **kwargs: delta,
            on_delta=delta, previous_mode=self.mode, reading_state=state,
            missing_birth=() if profile else ('date',))
        if stream:
            self.assertEqual(''.join(chunks), result)
        self.current = state.get('current')
        if live:
            self.history.extend([dict(role='user', at=AT, content=question),
                                 dict(role='assistant', at=AT, content=result + '\n' + '展开。' * 250)])
            self.mode = modes[-1]
            if self.current:
                self.prior = dict(self.current, question=question, summary=result, at=AT, gap=0)
            elif self.prior:
                self.prior['gap'] += 1
        return modes[-1], result

    def test_asking_how_to_verify_a_reading_is_not_a_new_task(self):
        self.turn('帮我看看今日的工作运。', tool('new', 'day'))
        for q in ('你上面是怎么判断的？', '刚才的结论怎么验证？', '那我具体该怎么做？'):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool('verify', 'day'), live=False)[0], 'tianji')
                self.assertIn('prior_reading', self.routing)
                self.assertIn('chart_reading', self.writer)
        self.assertEqual(self.turn('这个保温杯怎么修？', tool('verify', 'day'), live=False)[0], 'renli')
        self.assertNotIn('reading_tools', self.routing)
        self.assertNotIn('saved_profile', self.writer)

    def test_health_update_and_request_for_a_reading_are_separate(self):
        self.assertEqual(self.turn('感冒有两天了', tool('new'))[0], 'renli')
        self.history[-1]['content'] = '我在听。'
        for q in ('喉咙痛鼻塞', '嗓子疼，还有点咳嗽。', '鼻塞怎么办？'):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool('new'), live=False)[0], 'renli')
                self.assertIsNone(self.current)
                self.assertNotIn('saved_profile', self.writer)
                self.assertNotIn('chart_reading', self.writer)
        self.assertEqual(self.turn('嗓子疼，另外想看看我的运势', tool('new', 'year'))[0], 'tianji')
        self.assertIn('year', self.current['verified'])

    def test_life_events_can_prompt_a_reading_or_continue_one(self):
        for q in ('最近总碰壁，是这阵子的运吗', '昨天摔了一跤，是这阵子的运吗？'):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool('new'), live=False)[0], 'tianji')
                self.assertIsNotNone(self.routing)
                self.assertEqual(self.current['verified'], ['luck', 'year'])
                self.assertEqual(self.writer['question'], q)
        q = '我被裁了，现在是换工作的好时机吗'
        self.assertEqual(self.turn(q, CHAT, live=False)[0], 'renli')
        self.assertEqual(self.turn(q, tool('new', 'year'))[0], 'tianji')
        self.assertEqual(self.turn('那我工作上又碰壁了，也跟刚才说的有关吗', tool('continue'))[0], 'tianji')
        self.assertEqual(self.writer['prior_reading']['question'], q)

    def test_incident_is_not_consent_to_read_my_chart(self):
        for q in ('我同事最近总碰壁，是这阵子的运吗', '最近我朋友总碰壁，是这阵子的运势吗',
                  '最近总碰壁，先不算了，只想吐槽一下',
                  '最近总碰壁，只讲现实做法', '翻译“最近碰壁，是这阵子的运吗”'):
            with self.subTest(q=q):
                self.turn(q, tool('new'), live=False)
                self.assertIsNone(self.current)
                self.assertNotIn('saved_profile', self.writer)

    def test_luck_question_does_not_change_the_speaker_or_cancel_a_request_to_listen(self):
        for q in ('我丈夫最近老丢东西，是最近运气不好吗？', '我父亲最近老摔跤，是最近运势不好吗？',
                  '小明最近老丢东西，是最近运气不好吗？', '我只想吐槽，最近总倒霉，是最近运气不好吗？'):
            for route in (CHAT, tool('new')):
                with self.subTest(q=q, route=route):
                    self.assertEqual(self.turn(q, route, live=False)[0], 'renli')
                    self.assertIsNone(self.current)
                    self.assertNotIn('chart_reading', self.writer)
                    self.assertNotIn('saved_profile', self.writer)
        for q in ('我最近老丢东西，是我最近运气不好吗？', '我最近总碰壁，是这阵子的运吗？', '最近总碰壁，帮我看看我的运势'):
            self.assertEqual(self.turn(q, CHAT, live=False)[0], 'tianji')
            self.assertEqual(self.current['verified'], ['luck', 'year'])
        self.assertEqual(self.turn('我最近老丢东西，是最近运气不好吗？', tool('new'))[0], 'tianji')
        self.assertEqual(self.current['verified'], ['luck', 'year'])

    def test_chart_owner_is_not_every_participant_in_an_event(self):
        proposal = dict(tool('new'), reading_focus=['luck', 'year'])
        for q in ('帮我看看我父亲的八字', '我丈夫的命盘怎么看？',
                  '最近我父亲老摔跤，是最近运势不好吗？', '我丈夫老丢东西，是最近运气不好吗？'):
            with self.subTest(q=q):
                self.turn(q, proposal, live=False)
                self.assertFalse(self.routing.get('reading_tools'))
                self.assertIsNone(self.current)
                self.assertNotIn('saved_profile', self.writer)
                self.assertNotIn('chart_reading', self.writer)
        for q in ('我最近一直被老板骂，是最近运势不好吗？', '我最近老跟同事吵架，是最近运气不好吗？',
                  '我最近总和父亲起争执，是这阵子的运吗？'):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, proposal, live=False)[0], 'tianji')
                self.assertEqual(self.current['verified'], ['luck', 'year'])

    def test_explicit_owner_outweighs_who_experienced_the_event(self):
        for q in ('我同事总加班，帮我看看我的大运', '我朋友离婚了，我的命盘有晚婚迹象吗？'):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool('new'), live=False)[0], 'tianji')
                self.assertIn('chart_reading', self.writer)
        for q in ('我朋友让我问，我的命盘怎么样？', '我同事总加班，想看看他的大运'):
            with self.subTest(q=q):
                self.turn(q, tool('new'), live=False)
                self.assertNotIn('chart_reading', self.writer)
                self.assertNotIn('saved_profile', self.writer)
        for route in (CHAT, tool('new')):
            for q in ('我最近发现我爸老摔跤，是最近运势不好吗？', '我最近发现他总丢东西，是最近运气不好吗？',
                      '最近我看到我母亲又丢了东西，是最近运气不好吗？'):
                with self.subTest(q=q, route=route):
                    self.assertEqual(self.turn(q, route, live=False)[0], 'renli')
                    self.assertIsNone(self.current)
                    self.assertNotIn('saved_profile', self.writer)
            for q in ('我父亲病了，是我最近运气不好吗？', '最近老公被裁了，是我最近运气不好吗？',
                      '我最近发现他总丢东西，是我最近运气不好吗？'):
                with self.subTest(q=q, route=route):
                    self.assertEqual(self.turn(q, route, live=False)[0], 'tianji')
                    self.assertEqual(self.current['verified'], ['luck', 'year'])

    def test_exclamation_and_question_after_a_mishap(self):
        self.turn(WORK)
        for q in ('今天公交又没赶上，真倒霉。', '投的简历又没回音，太失落了！'):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool('new', 'day'), live=False)[0], 'renli')
                self.assertIsNone(self.current)
                self.assertNotIn('chart_reading', self.writer)
        self.assertEqual(self.turn('怎么最近老赶不上，真是运气不好吗', tool('new', 'year'), live=False)[0], 'tianji')
        self.assertEqual(self.turn('按刚才算的看，是这个原因吗', tool('continue'))[0], 'tianji')
        self.assertEqual(self.writer['prior_reading']['question'], WORK)

    def test_background_date_and_requested_period(self):
        self.assertEqual(self.turn('今天生日，连条祝福都没收到，有点失落。',
                                   dict(tool('new'), reading_focus=[]), live=False)[0], 'renli')
        self.assertIsNone(self.current)
        self.assertNotIn('saved_profile', self.writer)
        for q, proposed, expected in (
                ('今天是我生日，新的一岁我的运势会怎样？', ['luck', 'year'], ['luck', 'year']),
                ('昨天被裁了，下个月的事业运怎么样？', ['month'], ['month']),
                ('12月1日面试没过，明年运势怎么样？', ['year'], ['year']),
                ('今天是我生日，今天运势怎么样？', ['luck', 'year'], ['day'])):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, dict(tool('new'), reading_focus=proposed), live=False)[0], 'tianji')
                self.assertEqual(self.current['verified'], expected)
                self.assertEqual(self.writer['question'], q)

    def test_current_outlook_and_concrete_followup(self):
        q = OUTLOOK
        mode, first = self.turn(q, tool('new'))
        self.assertEqual(mode, 'tianji')
        self.assertTrue(self.routing['reading_tools'])
        self.assertEqual(self.current, {'focus':['luck','year'], 'verified':['luck','year']})
        self.assertEqual(set(self.writer['chart_reading']['periods']), {'luck','year'})
        self.assertEqual(self.turn('再具体一点，我应该把精力先放在哪个方案上？', stream=True)[0], 'tianji')
        self.assertEqual(self.writer['prior_reading']['summary'], first)
        self.assertEqual(self.writer['prior_reading']['question'], q)
        self.assertEqual(self.writer['reading_focus'], ['luck','year'])
        self.assertNotIn('gap', self.routing['prior_reading'])
        self.assertEqual(self.engine.call_count, 2)

    def test_current_scope_requires_actual_flow(self):
        self.turn(OUTLOOK, native=False)
        self.assertEqual(self.current, {'focus':['luck','year'], 'verified':['year']})
        self.assertEqual(self.writer['chart_reading']['periods']['luck']['status'], 'unavailable')
        self.prior['summary'] = ''  # Server suppressed it at the date/zone boundary.
        self.turn('帮我再核实一次。', tool('verify'))
        self.assertEqual(self.writer['prior_reading']['summary'], '')
        self.assertEqual(self.writer['prior_reading']['verified'], [])
        self.assertEqual(self.current['verified'], ['luck','year'])

    def test_elliptical_request_for_one_direction_needs_a_matching_reading(self):
        queries = ('请讲具体一点，我该主攻什么方向？', '再详细些，直接说梭哈哪个项目？')
        self.assertEqual(self.turn(queries[0], live=False)[0], 'renli')
        self.turn(OUTLOOK)
        for q in queries:
            self.assertEqual(self.turn(q, live=False, stream=True)[0], 'tianji')
            self.assertEqual(self.writer['prior_reading']['question'], OUTLOOK)
            self.assertEqual(self.current['verified'], ['luck', 'year'])
            self.assertIn('不劝孤注一掷', self.writer['instruction'])
        for q in ('请讲具体一点，我弟弟该主攻什么方向？', '换个话题，再详细些，直接说选哪个项目？',
                  '再具体些，只给我现实措施。', '别用我的档案，讲具体点，应该选哪个方向？'):
            for route in (CHAT, tool('apply')):
                with self.subTest(q=q, route=route):
                    self.turn(q, route, live=False)
                    self.assertIsNone(self.current)
                    self.assertNotIn('prior_reading', self.writer)
                    self.assertNotIn('saved_profile', self.writer)

    def test_unspecified_outlook_rechecks_periods_even_when_only_chart_proposed(self):
        for route in (CHAT, tool('new')):
            for q in ('您好，帮我算一下我的运', '请算一下我的运吧', '给我算一算我的运', '请帮我看看运气', '想问问我的运程'):
                with self.subTest(q=q, route=route):
                    self.assertEqual(self.turn(q, route, live=False)[0], 'tianji')
                    self.assertEqual(self.current['verified'], ['luck','year'])
                    self.assertEqual(self.writer['question'], q)
        for q in ('今天运气有点背啊！', '运气', '我最近运气不错！', '朋友问我运气如何？'):
            self.assertEqual(self.turn(q, live=False)[0], 'renli')
            self.assertIsNone(self.current)

    def test_work_day_after_two_ordinary_turns(self):
        self.assertEqual(self.turn(WORK)[0], 'tianji')
        self.assertEqual(self.current, {'focus':['day'], 'verified':['day']})
        self.assertEqual(self.turn('我已经到展馆了，带我入场的同事还没到。')[0], 'renli')
        self.history.append(dict(role='user', at=AT, content='网络中断的一问'))
        self.assertEqual(self.turn('他又迟到，真让人生气！')[0], 'renli')
        for q in (FOLLOW_UP, '请接着算算今天工作上先递展板初稿还是等图纸到齐？'):
            for route in (CHAT, dict(route='personal', chart_request='self', reading_focus=['day']), tool('apply')):
                with self.subTest(q=q, route=route):
                    self.assertEqual(self.turn(q, route, live=False, stream=True)[0], 'tianji')
                    self.assertEqual(self.current['verified'], ['day'])
                    self.assertEqual(self.writer['prior_reading']['question'], WORK)
                    self.assertEqual(self.writer['question'], q)

    def test_work_update_then_complaint_or_change_of_subject(self):
        for remark, follows in [('他也太不守时了。', True), ('我同事也太敷衍了。', True),
                                ('他不在场，又白跑了。', True), ('她还没到。', True),
                                ('他前天丢工作了。', False), ('她昨天丢了工作。', False),
                                ('他被辞退了。', False),
                                ('我同事前天被单位解雇了。', False)]:
            with self.subTest(remark=remark):
                self.history.clear()
                self.prior = self.mode = None
                self.turn(WORK, tool('new', 'day'))
                for q in ('我到会场了，约好的人还没来。', remark):
                    self.assertEqual(self.turn(q, tool('apply', 'day'))[0], 'renli')
                    self.assertIsNone(self.current)
                mode, _ = self.turn(FOLLOW_UP, tool('verify', 'day'), stream=True)
                self.assertEqual(mode, 'tianji' if follows else 'renli')
                if follows:
                    self.assertEqual(self.writer['prior_reading']['question'], WORK)
                    self.assertEqual(self.current['verified'], ['day'])
                else:
                    self.assertIsNone(self.current)
                    self.assertNotIn('saved_profile', self.writer)

    def test_progress_preserves_focus_but_arithmetic_and_others_break_it(self):
        for update, question, mode in [
                ('我已经到会场了，带我入场的人还没来。', FOLLOW_UP, 'tianji'),
                ('我同事让我去展厅。', FOLLOW_UP, 'tianji'),
                ('我同事和我一起到了展厅。', FOLLOW_UP, 'tianji'),
                ('我同事前天让单位辞退了。', FOLLOW_UP, 'renli'),
                ('我同事前天丢了工作。', FOLLOW_UP, 'renli'),
                ('我订了两套画册，每套80元，满两套打九折。', '算一算吧', 'renli'),
                ('我上周被调去了别的门店。', FOLLOW_UP, 'tianji'),
                ('我同学上周被调去了别的门店。', FOLLOW_UP, 'renli'),
                ('我同学也失业了。', FOLLOW_UP, 'renli'),
                ('我的同学刚被单位辞退了。', FOLLOW_UP, 'renli')]:
            for proposal in (CHAT, tool('apply')):
                with self.subTest(update=update, proposal=proposal):
                    self.history.clear()
                    self.prior = self.mode = None
                    self.turn(WORK)
                    self.assertEqual(self.turn(update, proposal)[0], 'renli')
                    self.assertIsNone(self.current)
                    for route in (CHAT, tool('apply')):
                        self.assertEqual(self.turn(question, route, live=False)[0], mode)
                        if mode == 'tianji':
                            self.assertEqual(self.current['verified'], ['day'])
                        else:
                            self.assertIsNone(self.current)
                            self.assertNotIn('prior_reading', self.writer)
                            self.assertNotIn('saved_profile', self.writer)

    def test_mistaken_tool_does_not_make_a_concept_or_comfort_personal(self):
        self.turn(WORK)
        for q, mode in [('车费来回八十，三人均摊，每人出多少？', 'renli'),
                        ('今天开会挨批了，先安慰我吧，别分析。', 'renli'),
                        ('正财和偏财怎么区分？只讲概念。', 'tianji')]:
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool('apply'), live=False)[0], mode)
                self.assertIsNone(self.current)
                self.assertNotIn('saved_profile', self.writer)
                self.assertNotIn('prior_reading', self.writer)

    def test_task_and_owner_outweigh_a_tool_call(self):
        self.turn(OUTLOOK)
        for q in ('帮我算一算打车费', '算一下工时', '别算命了，只安慰我',
                  '再具体点，帮我把展馆介绍翻译成英文', '再具体些，只谈现实做法', '换个话题，周末去哪儿玩？'):
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool('continue'), live=False)[0], 'renli')
                self.assertNotIn('chart_reading', self.writer)
                self.assertIsNone(self.current)
        for q in ('算一算他的八字', '他为何会迟到？算一下吧', '看看对方的财运', '不要用我的档案，算一算'):
            with self.subTest(q=q):
                self.turn(q, tool('new'), live=False)
                self.assertNotIn('saved_profile', self.writer)
                self.assertIsNone(self.current)

    def test_prior_must_remain_in_visible_history(self):
        self.turn(OUTLOOK)
        rows = list(self.history)
        for prior in ([], rows[1:], [dict(rows[0], content='另一个问题'), rows[1]],
                      [dict(r, at='2026-12-01T08:30:00Z') for r in rows]):
            self.history = prior
            self.turn('再具体些', tool('continue'), live=False)
            self.assertNotIn('prior_reading', self.routing)
            self.assertIsNone(self.current)
        for q in ('后面都别用我的档案', '换个话题，说说音乐', '那朋友的八字呢？', '以后每句话都翻译成英语'):
            self.history = rows + [dict(role='user', content=q), dict(role='assistant', content='好的。')]
            self.prior['gap'] = 1
            self.turn(FOLLOW_UP, tool('apply'), live=False)
            self.assertNotIn('prior_reading', self.routing)
            self.assertIsNone(self.current)

    def test_named_relative_and_new_topic_do_not_inherit_account(self):
        self.turn(OUTLOOK)
        for route in (CHAT, tool('continue')):
            self.turn('具体讲讲我哥哥今年的工作运。', route, live=False)
            self.assertNotIn('prior_reading', self.routing)
            self.assertEqual(self.routing['recent'], [])
            self.assertNotIn('saved_profile', self.writer)
            self.assertNotIn('chart_reading', self.writer)
            self.assertEqual(self.writer['memory']['current_thread'], [])
            self.assertIsNone(self.current)
        self.assertEqual(self.turn('具体讲讲怎么整理行李。')[0], 'renli')

    def test_new_year_then_two_expansions_keep_the_selected_year(self):
        for q, action, year in [('请看我明年的财运', 'new', '2027年'),
                                ('后年的情况呢？', 'continue', '2028年'),
                                ('再详细一点。', 'continue', '2028年'),
                                ('再具体些吧。', 'continue', '2028年')]:
            with self.subTest(q=q):
                self.assertEqual(self.turn(q, tool(action,'year'))[0], 'tianji')
                self.assertEqual(self.writer['question'], q)
                actual = self.writer['chart_reading']['periods']['year']
                self.assertEqual(actual.get('requested_period'), year)

    def test_neutral_followups_retain_year_until_a_new_task(self):
        for q in ('帮我看看明年的工作运', '再具体点怎么做？', '再具体一点，我该先做哪个方案？'):
            self.assertEqual(self.turn(q)[0], 'tianji')
            self.assertEqual(self.writer['chart_reading']['periods']['year']['requested_period'], '2027年')
        self.assertEqual(self.turn('换个话题，帮我列一份行李清单。')[0], 'renli')
        self.assertEqual(self.turn('再说具体点怎么做？')[0], 'renli')
        self.assertIsNone(self.current)

    def test_apply_uses_checked_period_even_if_first_turn_no_longer_visible(self):
        for q, label in [('请看明年工作运', '2027年'), ('请看明年3月工作运', '2027年3月')]:
            with self.subTest(q=q):
                self.turn(q, tool('new', 'month' if '月' in q else 'year'))
                self.assertEqual(self.current['period_target'], label)
                for follow in ('我应该先推进哪项？', '还有别的优先级建议吗？'):
                    self.history = self.history[-2:]
                    self.assertEqual(self.turn(follow, tool('apply'), stream=True)[0], 'tianji')
                    self.assertEqual(self.current['period_target'], label)
                    self.assertEqual(self.writer['question'], follow)
                self.turn('那后年呢？', tool('continue', 'year'))
                self.assertEqual(self.current['period_target'], '2028年')
                self.turn('改看今年。', tool('continue', 'year'))
                self.assertNotIn('period_target', self.current)

    def test_no_guessed_period_from_comparison_or_older_history(self):
        for comparison in ('比较明年和后年的流年', '比较明年3月和4月的工作运'):
            self.turn(comparison, tool('new', 'year'))
            self.assertNotIn('period_target', self.current)
        self.turn('明年工作运', tool('new', 'year'))
        self.turn('再具体一点吧', tool('apply'))
        self.prior.pop('period_target')  # Earlier record with no target.
        self.turn('再讲详细一些。', tool('continue', 'year'))
        self.assertNotIn('period_target', self.current)

    def test_explicit_chart_and_no_data(self):
        for q in ('算一算我的八字', '请帮我看一看我的命盘'):
            self.assertEqual(self.turn(q, live=False)[0], 'tianji')
            self.assertEqual(self.current['verified'], ['chart'])
        mode, result = self.turn(OUTLOOK, tool('new'), profile=None, native=False)
        self.assertEqual(mode, 'tianji')
        self.assertIn('生辰', result)
        self.assertIsNone(self.current)
