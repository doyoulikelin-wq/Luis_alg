"""Regular lab and App chart evidence use the same ingress and the same turn."""
import json
import unittest
from unittest.mock import patch

import advisory
import dao_compute
import dao_context
from test_gx_sync import FLOW, PROFILE, WINDOW, ObservationClock, response, sample

PAIR = '请合婚，男命壬子 癸卯 甲寅 丙寅，女命辛酉 丁酉 乙卯 丁亥'


def trial(people, scene):
    return {'people': people, 'missing_hours': [], 'relations': ['日支'], 'cross_half':['半合候选'],
            'tradition': {'hypotheses': 'exclude'},
            'directions': [{'source': a, 'receiver': b, 'day_role': '劫财', 'fit': 0.2,
                            'reading': 'exclude', 'sensitivity': 'exclude'} for a, b in [('甲方','乙方'), ('乙方','甲方')]]}


class Dialogue(unittest.TestCase):
    def setUp(self):
        self.profile = dict(PROFILE, birthplace='出生地勿传双人')
        self.routes = dict(route='personal', chart_request='self', reading_focus=['chart'])
        self.memory = {'current_thread': []}
        self.enterContext(patch.object(advisory, 'datetime', ObservationClock))
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.model))
        self.enterContext(patch('streaming.model_text', side_effect=self.stream))
        self.enterContext(patch.object(advisory, 'private_file', return_value='fixture'))
        self.enterContext(patch.object(advisory, 'remote', return_value=response()))

    def model(self, system, data, purpose):
        if purpose == 'routing':
            return self.routes.copy()
        self.writer = data
        return {'answer': '已核。', 'source_ids': []}

    def stream(self, system, data, purpose, emit):
        self.writer = data
        emit('已核。')
        return '已核。'

    def ask(self, question, *, lab=False, ref='selected'):
        self.writer = None
        chunks = []
        body, _ = advisory.answer(question, self.memory, self.profile, sample(),
                                  observation_context=WINDOW, on_delta=None if lab else chunks.append,
                                  test_chart=ref if lab else None)
        if not lab:
            self.assertEqual(''.join(chunks), body)
        return body

    def test_own_claim_needs_chart_even_when_routed_as_theory(self):
        self.routes = dict(route='theory')
        self.profile = dict(gender='female',hour_known=False,
                            pillars=dict(year='辛未',month='癸巳',day='丁酉'))
        for lab in (True, False):
            for q in ('师傅说我日主为癸，按哪柱看？','我原来把月干的癸看作正官，对吗？'):
                self.ask(q,lab=lab)
                self.assertEqual(self.writer['route'],'personal')
                facts = self.writer['position_checks']['字位']
                self.assertEqual(facts['明面五行']['日'],'丁火酉金')
                self.assertEqual(facts['十干对本日主的十神查表']['癸'],'七杀')
        for q in ('朋友的日主为癸，怎么看？','假设我日主是癸，日主这个词怎么解释？'):
            self.ask(q)
            self.assertNotIn('position_checks',self.writer)

    def test_gender_position_agreement_and_app_lab_parity(self):
        for gender in ('male','female','unknown'):
            self.profile = dict(PROFILE, gender=gender)
            self.ask('想看看我的婚恋')
            checks = self.writer['position_checks']
            self.assertEqual(checks['字位']['性别'], gender)
            self.assertIn('本命十神同向项', checks)
            self.assertNotIn('女命伤劫位置核对', checks['字位'])
            self.assertNotIn('分歧待核', str(checks))
            self.ask('想看看我的婚恋', lab=True)
            self.assertEqual(checks, self.writer['position_checks'])

    def test_same_day_different_month_uses_local_and_global_agreement(self):
        for month, sign, topic in (('甲午','正','家庭协作'), ('庚子','负','家庭资源分配压力'), ('庚寅',None,None)):
            self.profile = dict(hour_known=True, gender='male',
                                pillars=dict(year='丙戌', month=month, day='己亥', hour='癸酉'))
            self.ask('想看看我的婚恋')
            checks = self.writer['position_checks']
            self.assertEqual(checks.get('日支局部保留方向', {}).get('正财'), sign)
            themes = set(checks['本命核对话题']) & {'家庭协作','家庭资源分配压力'}
            self.assertEqual(themes, {topic} if topic else set())
            self.assertNotIn('四读候选', checks)
            self.assertNotIn('同干撤下翻向', checks)

    def test_annual_window_never_gets_an_observation(self):
        self.routes['reading_focus'] = ['year', 'month']
        self.ask('2028年每个月的运势如何')
        self.assertEqual(self.writer['chart_reading']['periods']['year']['pillar']['ganzhi'], '戊申')
        self.assertEqual(len(self.writer['chart_reading']['periods']['month']['solar_months']), 12)
        self.assertNotIn('外来流层', self.writer['position_checks']['字位'])
        self.assertNotIn('本时刻首选组合', self.writer['position_checks'])

    def test_approved_day_is_not_full_hour(self):
        self.ask('我今日运势怎么样')
        checks = self.writer['position_checks']
        self.assertEqual(checks['字位']['外来流层']['流日']['柱'], FLOW['day'])
        self.assertNotIn('流时', checks['字位']['外来流层'])
        self.assertNotIn('本时刻首选组合', checks)

    def test_approved_hour_keeps_the_one_observation(self):
        self.routes['reading_focus'] = ['hour']
        self.ask('我当前时辰的运势')
        checks = self.writer['position_checks']
        self.assertEqual(checks['字位']['外来流层']['流时']['柱'], FLOW['hour'])
        self.assertIn('本时刻首选组合', checks)

    def test_no_hour_never_trials_a_full_chart(self):
        self.profile = {'hour_known':False, 'pillars': PROFILE['pillars']}
        with patch('dao_compute.gx') as gx:
            self.ask('想看看我的婚恋')
            checks = self.writer['position_checks']
            self.assertNotIn('时', checks['字位']['已知柱'])
            self.assertNotIn('本命首选组合', checks)
            gx.assert_not_called()

    def test_worker_failure_never_substitutes_a_result(self):
        with patch('dao_compute.gx', side_effect=RuntimeError):
            self.ask('想看看我的婚恋')
            checks = self.writer['position_checks']
            self.assertIn('限制', checks)
            self.assertNotIn('本命首选组合', checks)

    def test_plain_chat_and_translation_stay_out(self):
        with patch('dao_compute.pair') as pair, patch('dao_compute.gx') as gx:
            self.routes = {'route': 'chat'}
            self.ask('你好')
            self.ask('请翻译' + PAIR)
            pair.assert_not_called()
            gx.assert_not_called()

    def test_pair_no_saved_identity_history_or_experiment(self):
        self.memory['current_thread'] = [{'role':'user', 'content':'历史地址勿传双人'}]
        with patch('dao_compute.pair', side_effect=trial) as pair:
            self.routes = {'route':'chat', 'chart_request':'other'}
            for lab in (True,False):
                body = self.ask(PAIR, lab=lab, ref='different')
                self.assertIn('以乙方日主乙看甲方日干甲，是劫财', body)
                self.assertEqual(self.writer['pair_reading']['cross_half'],['半合候选'])
                self.assertIn('以甲方日主甲看乙方日干乙，是劫财', body)
                output = json.dumps(self.writer, ensure_ascii=False)
                for word in ('勿传双人','saved_profile','exclude','"fit"', 'sensitivity'):
                    self.assertNotIn(word, output)
                self.assertEqual(len(self.writer['pair_reading']['directions']), 2)
                self.assertEqual([p['gender'] for p in pair.call_args.args[0]], ['male','female'])
                self.assertEqual(pair.call_args.args[1], 'partners')

    def test_pair_requires_explicit_profile_use(self):
        with patch('dao_compute.pair', side_effect=trial) as pair:
            self.assertIn('分别给出', self.ask('朋友要合盘，壬子 癸卯 甲寅'))
            for q in ('不用我的八字，只拿甲子 癸酉 戊辰 戊午和朋友合盘',
                      '不要用我的命盘合盘，对方是甲子 癸酉 戊辰 戊午'):
                self.assertIn('分别给出', self.ask(q))
            pair.assert_not_called()
            self.ask('不用我的八字，' + PAIR)
            self.assertEqual(pair.call_args.args[0][0]['pillars'], '壬子 癸卯 甲寅 丙寅'.split())
            self.ask('用我的八字和对方合盘，壬子 癸卯 甲寅')
            people = pair.call_args.args[0]
            self.assertEqual(people[0]['pillars'], list(PROFILE['pillars'].values()))
            self.assertEqual(people[1]['gender'], 'unknown')
            self.assertNotIn('出生地', str(people))

    def test_pair_boundary_never_steals_a_pillar(self):
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for gap in (' ', '\n', '，', '；', '\t'):
                self.ask('壬子癸卯甲寅' + gap + '辛酉丁酉乙卯丁亥 他俩适合吗')
                self.assertEqual([len(p['pillars']) for p in pair.call_args.args[0]], [3, 4])
                self.ask('辛酉丁酉乙卯丁亥' + gap + '壬子癸卯甲寅 可以在一起吗')
                self.assertEqual([len(p['pillars']) for p in pair.call_args.args[0]], [4, 3])
            pair.reset_mock()
            self.assertIn('分两行', self.ask('壬子 癸卯 甲寅 辛酉 丁酉 乙卯 丁亥 合盘'))
            pair.assert_not_called()

    def test_no_reuse_of_another_thread_or_assistant_chart(self):
        self.memory = {'archive':[{'role':'user','content':PAIR,'is_current':False},
                                  {'role':'assistant','content':PAIR,'is_current':True}]}
        self.routes = {'route':'chat'}
        with patch('dao_compute.pair', side_effect=trial) as pair:
            self.ask('两人谁对谁有帮助？')
            pair.assert_not_called()
            self.memory['archive'][0]['is_current'] = True
            self.ask('两人谁对谁有帮助？')
            pair.assert_called_once()

    def test_no_account_fallback_after_pair_fault(self):
        with patch('dao_compute.pair', side_effect=RuntimeError):
            self.assertIn('暂时', self.ask(PAIR))
            self.assertIsNone(self.writer)

    def test_explicit_party_labels_override_paste_order_in_app_and_lab(self):
        a = '丙戌 庚子 己亥'
        b = '辛酉 丁酉 乙卯 丁亥'
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for lab, q in ((True, f'乙方女命：{b}\n甲方男命：{a}，合盘'),
                           (True, f'乙：坤造{b}，甲：乾造{a}，请合盘'),
                           (True, f'女命{b}是乙方，男命{a}是甲方，请合盘'),
                           (False, f'合盘，乙方的命盘是女命{b}\n甲方的命盘是男命{a}'),
                           (False, f'合盘，乙方（女）{b}\n甲方（男）{a}')):
                self.ask(q, lab=lab)
                self.assertEqual(pair.call_args.args[0],
                                 [dict(pillars=a.split(), gender='male'), dict(pillars=b.split(), gender='female')])
            pair.reset_mock()
            for q in (f'甲方：{a}\n甲方：{b} 合盘', f'合盘，我的八字是{b}，帮我和对方合盘',
                      f'合盘，甲方{a}\n乙方辛酉 丁酉', f'甲方{a}，流年丁亥\n乙方{b} 合盘',
                      '合盘，甲方壬子 癸卯 甲寅，乙方辛酉 丁酉 乙卯，流年丁亥'):
                self.assertIn('分两行', self.ask(q))
            pair.assert_not_called()

    def test_pair_history_respects_subject_and_current_scene(self):
        history = self.memory['current_thread']
        history.append(dict(role='user', content=PAIR.replace('合婚', '合盘看合作')))
        history.append(dict(role='assistant', content='不作为输入'))
        with patch('dao_compute.pair', side_effect=trial) as pair:
            self.ask('改看双方的婚姻呢')
            self.assertEqual(pair.call_args.args[1], 'partners')
            self.ask('反过来呢')
            self.assertEqual(pair.call_args.args[1], 'team')
            pair.reset_mock()
            for q in ('和另一个人合盘', '不用之前的，换个人合盘', '我和她合盘呢'):
                self.assertIn('分两行', self.ask(q))
            for q in ('这两天有什么变化', '两人合同是谁签的', '合盘是什么意思', '不用合盘了'):
                self.assertIsNone(dao_context.comparison(q, history, self.profile))
            history[0]['content'] = '不要合盘，' + PAIR
            self.assertIsNone(dao_context.comparison('反过来呢', history, self.profile))
            pair.assert_not_called()

    def test_no_pillars_only_an_explicit_request_asks_for_both_charts(self):
        self.routes = {'route': 'chat'}
        with patch('dao_compute.pair') as pair:
            for q in ('他刚说合盘没意义，我听着有点烦', '合盘的分数怎么看', '我想写篇讲合盘的文章',
                      '合盘到底准不准', '什么是八字合婚', '我有点后悔合盘', '合盘需要哪些资料？'):
                with self.subTest(q=q):
                    self.assertEqual(self.ask(q), '已核。')
                    self.assertNotIn('pair_reading', self.writer)
            for q in ('请帮我合盘', '我想和另一个人合盘', '麻烦你帮我们俩合婚吧', '换个人合盘'):
                with self.subTest(q=q):
                    self.assertIn('分两行', self.ask(q))
                    self.assertIsNone(self.writer)
            pair.assert_not_called()

    def test_ownership_precedes_chart_equality(self):
        b = ' '.join(self.profile['pillars'].values())
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for own in ('我的八字是', '我的八字', '我自己的命盘是女命'):
                self.assertIn('分两行', self.ask(f'我和男友合盘。{own}{b}，他的八字还不知道。'))
            pair.assert_not_called()
            for q in (f'请合盘。甲方{b}，乙方{b}', f'用我的八字和对方合盘，对方男命{b}'):
                self.ask(q)
                self.assertEqual([p['pillars'] for p in pair.call_args.args[0]], [b.split(), b.split()])
            self.assertEqual(pair.call_count, 2)

    def test_identity_statements_and_consent_apply_before_profile_insertion(self):
        a = '壬子 癸卯 甲寅 丙寅'
        b = ' '.join(self.profile['pillars'].values())
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for q in (f'甲方是我，乙方是他。我和他合盘。甲方{b}，乙方还没提供。',
                      f'我和同事合盘，不要用我的档案，他的四柱是{a}',
                      f'请不要用我自己的八字，我和同事合盘，他的四柱是{a}'):
                self.assertIn('分两行', self.ask(q))
            pair.assert_not_called()
            for q in (f'我是乙方，他是甲方，用我的八字和对方合盘，他的八字是{a}。',
                      f'把我的八字和他的合盘，男命{a}是甲方，我是乙方。'):
                self.ask(q)
                self.assertEqual([row['pillars'] for row in pair.call_args.args[0]], [a.split(), b.split()])

    def test_account_source_applies_to_selection_first_turn_and_followup(self):
        other = '壬子 癸卯 甲寅 丙寅'
        first = f'用我自己的盘和朋友合盘，他的八字是{other}'
        history = [dict(role='user', content=first)]
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for refusal in ('别用已保存的盘', '别用我自己的盘', '不要取系统里以前存的八字',
                            '别用本人当前选中的命盘', '不要用档案里的四柱', '别用账号里已存的盘',
                            '别用我的', '不要用我个人的出生资料', '别用之前存的那张命盘',
                            '我的档案不要用', '不用我的八字，也别用已保存的盘'):
                with self.subTest(refusal=refusal):
                    q = f'我和朋友合盘，{refusal}，他的八字是{other}'
                    self.assertFalse(dao_context.uses_account_pair(q))
                    dao_context.comparison(q, [], self.profile)
                    follow = refusal + '，反过来呢？'
                    dao_context.comparison(follow, history, self.profile)
                    dao_context.comparison('反过来呢？', history + [dict(role='user', content=follow)], self.profile)
                    pair.assert_not_called()
            for q in (first, f'用勾选的本人盘与朋友合盘，对方{other}', '不用看流年只' + first,
                      '不只看本命，也' + first):
                with self.subTest(q=q):
                    self.assertTrue(dao_context.uses_account_pair(q))
                    self.ask(q)
                    self.assertEqual([row['pillars'] for row in pair.call_args.args[0]],
                                     [list(PROFILE['pillars'].values()), other.split()])
                    pair.reset_mock()
            for source in ('他自己的盘', '他已保存的盘', '朋友以前存的盘'):
                self.ask(f'用{source}和对方合盘，对方{other}')
                pair.assert_not_called()

    def test_stopping_a_pair_blocks_implicit_reuse_but_allows_fresh_requests(self):
        prior = [dict(role='user', content=PAIR)]
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for stop in ('现在不合盘了，咱们说点别的。', '这次不合盘了', '刚才的算了，不再合盘。'):
                with self.subTest(stop=stop):
                    self.assertIsNone(dao_context.comparison(stop, prior, self.profile))
                    history = prior + [dict(role='user', content=stop)]
                    self.assertIsNone(dao_context.comparison('反过来呢？', history, self.profile))
                    pair.assert_not_called()
                    dao_context.comparison('改主意了，' + PAIR, history, self.profile)
                    pair.assert_called_once()
                    pair.reset_mock()
            for q in ('能不能合盘？', '不看流年，合盘。', '不只看本命，合盘。'):
                dao_context.comparison(q + PAIR.split('，', 1)[1], prior, self.profile)
                pair.assert_called_once()
                pair.reset_mock()

    def test_pair_stop_keeps_the_requested_single_chart_and_respects_source_refusal(self):
        self.routes = dict(route='profile', chart_request='self', fields=['day_master'])
        question = '请只告诉我自己的日主是什么？'

        def profile_answer(text):
            return advisory.answer(text, self.memory, self.profile, sample(), observation_context=WINDOW)[0]

        expected = profile_answer(question)
        self.assertIn('戊土', expected)
        self.memory['current_thread'] = [dict(role='user', content=PAIR)]
        with patch('dao_compute.pair') as pair:
            for prefix in ('不用合盘了，', '现在不合盘了，', '不合盘了只看我的八字，'):
                with self.subTest(prefix=prefix):
                    self.assertEqual(profile_answer(prefix + question), expected)
            for prefix in ('不用合盘了，也别用我的档案。', '请不要用已保存的盘，', '别看本人的资料，'):
                with self.subTest(prefix=prefix):
                    self.assertNotIn('戊土', profile_answer(prefix + question))
                    self.assertNotIn('saved_profile', self.writer)
            self.routes = dict(route='chat')
            for q in ('不用合盘了，我晚饭吃什么？', '他为什么不理我？', '我不知道怎么用我的八字'):
                self.ask(q)
                self.assertIn('saved_profile', self.writer)
            pair.assert_not_called()

    def test_continued_pair_questions_do_not_reopen_a_refused_source(self):
        self.routes = dict(route='chat')
        first = '用我的八字和对方合盘，对方男命壬子 癸卯 甲寅 丙寅'
        history = self.memory['current_thread']
        history.append(dict(role='user', content=first))
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for q in ('接下来都别用已保存的盘，反过来呢？', '那哪个方向更稳？', '反过来呢？'):
                self.ask(q)
                self.assertNotIn('saved_profile', self.writer)
                pair.assert_not_called()
                history.extend([dict(role='user', content=q), dict(role='assistant', content='合成答复')])
            self.ask(first)
            pair.assert_called_once()
            history.append(dict(role='user', content=first))
            self.ask('反过来呢？')
            self.assertEqual(pair.call_count, 2)

    def test_pair_consultation_keeps_source_limit_without_recalculating(self):
        self.routes = dict(route='chat')
        history = self.memory['current_thread']
        start = '接下来都别用已保存的盘，'
        other = '对方男命壬子 癸卯 甲寅 丙寅'
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for request in (start + '我和同事合盘，' + other, start + PAIR):
                history[:] = [dict(role='user', content=request)]
                for q in ('合婚前双方该准备什么？', '合婚必须知道出生时辰吗？', '那对方时辰不准呢？',
                          '两张命盘怎么看出差异？', '配对能看出哪些事？'):
                    with self.subTest(q=q):
                        self.ask(q)
                        self.assertNotIn('saved_profile', self.writer)
                        self.assertNotIn('pair_reading', self.writer)
                        history.extend([dict(role='user', content=q), dict(role='assistant', content='合成回答')])
                        pair.assert_not_called()
            self.ask('我和同事合盘，' + other)
            pair.assert_not_called()
            self.ask(PAIR)
            pair.assert_called_once()
            self.ask('不用合盘了，今晚吃什么？')
            self.assertEqual(self.writer['route'], 'chat')
            self.assertNotIn('saved_profile', self.writer)
            authorized = '现在用我自己的盘和同事合盘，' + other
            self.ask(authorized)
            self.assertEqual(pair.call_count, 2)
            history.append(dict(role='user', content=authorized))
            self.ask('合盘一般按什么顺序看？')
            self.assertIn('saved_profile', self.writer)
            self.assertEqual(pair.call_count, 2)

    def test_pair_source_limit_survives_omitted_subjects_until_reset(self):
        self.routes = dict(route='chat')
        history = self.memory['current_thread']
        start = '我和同事合盘，接下来都别用已保存的盘，对方男命壬子 癸卯 甲寅'
        with patch('dao_compute.pair') as pair:
            for questions in (('合盘要哪些资料？', '那还缺什么资料？', '合盘先看什么？'),
                              ('还需要准备什么？', '能先看吗？', '具体怎么做？', '那接下来呢？'),
                              ('时间只记得大概', '时辰不知道', '能不能先看？', '我补一下信息'),
                              ('她只记得年月日', '还差哪些信息？', '先看行不行？', '那下一步是什么？'),
                              ('对方只记得生日', '然后呢？', '再展开说说', '哪个方向更稳？')):
                history[:] = [dict(role='user', content=start)]
                for q in questions:
                    with self.subTest(q=q):
                        self.ask(q)
                        self.assertNotIn('saved_profile', self.writer)
                        self.assertNotIn('pair_reading', self.writer)
                    history.extend([dict(role='user', content=q), dict(role='assistant', content='用我的八字合盘')])
            for end in ('现在可以用我的档案。', '现在可以用我的档案，帮我们继续。', '我同意用我的档案继续'):
                with self.subTest(end=end):
                    history[:] = [dict(role='user', content=start), dict(role='user', content=end)]
                    self.ask('那还缺什么资料？')
                    self.assertIn('saved_profile', self.writer)
            for turn in ('先停一下。', '算了吧。', '不用合盘了。', '换个话题，项目还需要哪些资料？',
                         '午饭吃什么？', '我想问自己的工作方向。', '我自己的时辰是什么？',
                         '我不知道下次开会的时间', '翻译“用我的八字合盘”'):
                for before, allowed in ((start, False), ('我和同事合盘，别用已保存的盘', True)):
                    with self.subTest(turn=turn, before=before):
                        history[:] = [dict(role='user', content=t) for t in (before, turn)]
                        self.ask('那还缺什么资料？')
                        self.assertEqual('saved_profile' in self.writer, allowed)
            for before in ('我和同事合盘', '仅本轮别用我的档案，合盘要哪些资料？'):
                history[:] = [dict(role='user', content=before)]
                self.ask('具体怎么做？')
                self.assertIn('saved_profile', self.writer)
            pair.assert_not_called()

    def test_standing_refusal_allows_a_single_explicit_self_lookup(self):
        history = self.memory['current_thread']
        for limit in ('接下来都别用已保存的盘', '之后一直不用我的档案'):
            for stop, lookup in (('先停一下。', '只告诉我自己的日主。'),
                                 ('换个话题，项目还需要哪些资料？', '不用合盘了，请只告诉我自己的日主是什么？')):
                with self.subTest(limit=limit, stop=stop), patch('dao_compute.pair') as pair:
                    history[:] = [dict(role='user', content='我和同事合盘，' + limit)]
                    self.routes = dict(route='chat')
                    self.ask(stop)
                    self.assertNotIn('saved_profile', self.writer)
                    history.append(dict(role='user', content=stop))
                    self.routes = dict(route='profile', chart_request='self', fields=['day_master'])
                    self.assertIn('戊土', advisory.answer(lookup, self.memory, self.profile, sample(),
                                                        observation_context=WINDOW)[0])
                    history.append(dict(role='user', content=lookup))
                    self.routes = dict(route='chat')
                    self.ask('合盘先看什么？')
                    self.assertNotIn('saved_profile', self.writer)
                    pair.assert_not_called()

    def test_separate_first_person_consent_reaches_the_next_pair(self):
        self.routes = dict(route='chat')
        history = self.memory['current_thread']
        start = dict(role='user', content='我和同事合盘，接下来都别用已保存的盘。')
        consent = '我现在同意用我的档案。'
        for turn, allowed in (('他提醒我保护隐私。' + consent, True),
                              ('他提醒我“注意隐私”。' + consent, True),
                              ('我想清楚了。现在我授权你使用我的档案。', True),
                              ('他说：“注意隐私。' + consent + '”', False),
                              ('他说了一句。' + consent, False),
                              ('他提醒我保护隐私。他同意用我的档案。', False),
                              ('请帮我写一句。' + consent, False),
                              ('帮我回复这句话。' + consent, False),
                              ('假设我这样说。' + consent, False),
                              ('他提醒我保护隐私。我没有同意用我的档案。', False),
                              ('他提醒我保护隐私。我现在同意用我的档案吗？', False)):
            with self.subTest(turn=turn), patch('dao_compute.pair', side_effect=trial) as pair:
                history[:] = [start]
                self.ask(turn)
                pair.assert_not_called()
                history.append(dict(role='user', content=turn))
                self.ask('我和同事合盘，对方男命壬子 癸卯 甲寅 丙寅')
                if allowed:
                    pair.assert_called_once()
                    self.assertEqual([p['pillars'] for p in pair.call_args.args[0]],
                                     ['己卯 丙子 戊午 戊午'.split(), '壬子 癸卯 甲寅 丙寅'.split()])
                else:
                    pair.assert_not_called()

    def test_mentioning_an_account_request_neither_reads_nor_reauthorizes(self):
        self.routes = dict(route='chat')
        history = self.memory['current_thread']
        start = dict(role='user', content='我和同事合盘，接下来都别用已保存的盘。')
        for q in ('不用告诉我自己的日主。', '我没让你告诉我自己的日主。', '我不想知道我的日主是什么。',
                  '他问我的日主是什么，我怎么回绝？', '难道非要告诉我自己的日主？',
                  '替我写一句，告诉我自己的日主。', '“只告诉我自己的日主。”这句话怎么回？',
                  '用我的档案会泄露信息吗？', '用我的档案合盘有什么后果？', '用我的档案，安全吗？',
                  '假如用我的档案合盘，会怎么样？', '用我的档案怎么操作？', '他说，现在可以用我的档案。',
                  '帮我写一句，用我的档案合盘。', '“用我的档案合盘”是什么意思？',
                  '我允许用我的档案了，不是吗？', '我同意用我的档案了，怎么操作？',
                  '用我的档案分析我的八字有风险吗？'):
            with self.subTest(q=q):
                history[:] = [start]
                self.assertTrue(dao_context.pair_excludes_account(q, history))
                self.ask(q)
                self.assertNotIn('saved_profile', self.writer)
                history.append(dict(role='user', content=q))
                self.ask('那还缺什么资料？')
                self.assertNotIn('saved_profile', self.writer)
        for grant in ('用我的档案合盘', '我允许使用我保存的盘。', '我授权你使用我的档案。',
                      '请把我的八字和她的八字合盘。', '现在允许用我的档案了，接下来看什么',
                      '请用我的档案看看我的事业。', '用我的档案分析我的八字。',
                      '现在，你可以用我的档案了。', '请你用我的档案来合盘。'):
            history[:] = [start, dict(role='user', content=grant)]
            self.ask('那还缺什么资料？')
            self.assertIn('saved_profile', self.writer)

    def test_pair_input_fields_keep_consent_without_starting_a_calculation(self):
        self.routes = dict(route='chat')
        history = self.memory['current_thread']
        start = '我和同事合盘，接下来都别用已保存的盘，对方时辰不知道，男命壬子 癸卯 甲寅。'
        with patch('dao_compute.pair') as pair:
            for field in ('出生日期', '出生时辰', '出生地', '性别', '干支', '时区', '历法'):
                for q in (f'需要{field}吗？', f'{field}也要填吗？'):
                    with self.subTest(q=q):
                        history[:] = [dict(role='user', content=start)]
                        self.ask(q)
                        self.assertNotIn('saved_profile', self.writer)
                        history.append(dict(role='user', content=q))
                        self.ask('合盘先看什么？')
                        self.assertNotIn('saved_profile', self.writer)
            for q in ('只有生日可以吗？', '出生要精确到几分？', '日期只写到月份行吗？',
                      '出生地要精确到市还是区？', '只给四柱干支够吗？', '农历还是公历？',
                      '性别是必填项吗？', '日期和时区都要吗？', '换一个人，时辰不清楚呢？',
                      '是否需要双方的性别？', '需要精确到分钟吗？', '只有生日，没有时辰行吗？',
                      '换另一个人，需要填哪些资料？', '我的出生地也填吗？', '时辰不详怎么办？'):
                with self.subTest(q=q):
                    history[:] = [dict(role='user', content=start)]
                    self.ask(q)
                    self.assertNotIn('saved_profile', self.writer)
            for supplied in (('他是晚上八点出生的。', '我们都是在上海出生的。', '写到城市就行吗？'),
                             ('我把我们俩的生日直接发你可以吗？', '我应该说公历，还是农历？', '1998-04-03 07:20'),
                             ('2001年4月3日 下午两点 女', '女方家里说好像是晚上十一点多，行不行',
                              '两个都是农历哈', '出生地的话我们一个北京、一个成都'),
                             ('我把我的八字发给你吧。', '男命壬子 癸卯 甲寅', '另一位是辛酉 丁酉 乙卯。')):
                history[:] = [dict(role='user', content=start)]
                for q in (*supplied, '合盘先看什么？'):
                    with self.subTest(q=q):
                        self.ask(q)
                        self.assertNotIn('saved_profile', self.writer)
                        history.append(dict(role='user', content=q))
            for q in ('我的时辰是什么？', '我当时填的出生日期是哪天？', '我之前录入的时辰是什么？',
                      '我自己的出生地呢？', '现在可以用我自己的档案了', '我不记得我的生日了，能帮我查一下吗？',
                      '能告诉我出生时间吗？', '我填的性别是什么？', '我是在哪个城市出生的？',
                      '我的日主是什么？', '我的档案里保存的生日是什么？', '请问，我自己的日主是什么？'):
                with self.subTest(q=q):
                    history[:] = [dict(role='user', content=start)]
                    self.ask(q)
                    self.assertIn('saved_profile', self.writer)
            for previous in ('我和朋友想合盘', '只限本轮别用我的档案，合盘先看什么？'):
                history[:] = [dict(role='user', content=previous)]
                self.ask('出生地也要填吗？')
                self.assertIn('saved_profile', self.writer)
            pair.assert_not_called()

    def test_proxy_pair_keeps_the_friends_as_subjects_while_supplying_details(self):
        history = self.memory['current_thread']
        self.routes = dict(route='chat')
        with patch('dao_compute.pair') as pair:
            for start in ('我替两位朋友问合盘，需要哪些信息？', '我替朋友问一下，两个人想合个盘，需要哪些材料？',
                          '两个同事合盘，需要准备什么？', '他俩合婚，需要哪些资料？'):
                history.clear()
                for q in (start, '她只记得出生日期，没记住几点。', '那还缺什么资料？',
                          '他是晚上八点出生的。', '出生地在上海。', '他的生日是公历1998年5月20日。',
                          '2001年4月3日 下午两点 女',
                          '男命壬子 癸卯 甲寅', '具体怎么做？'):
                    with self.subTest(start=start, q=q):
                        self.ask(q)
                        self.assertNotIn('saved_profile', self.writer)
                        self.assertNotIn('pair_reading', self.writer)
                    history.append(dict(role='user', content=q))
            pair.assert_not_called()

    def test_proxy_pair_does_not_outlive_subject_or_task(self):
        history = self.memory['current_thread']
        self.routes = dict(route='chat')
        proxy = dict(role='user', content='我替两位朋友问合盘，需要哪些信息？')
        for change in ('换个话题，项目还需要哪些资料？', '午饭吃什么？', '我和朋友想合盘，需要什么？',
                       '现在可以用我的档案。', '我的出生时间呢？', '我想先看自己的八字。', '出生证明要怎么补办？'):
            with self.subTest(change=change):
                history[:] = [proxy]
                self.ask(change)
                self.assertIn('saved_profile', self.writer)
                history.append(dict(role='user', content=change))
                self.ask('那还缺什么资料？')
                self.assertIn('saved_profile', self.writer)
        for role, text in (('user', '他说“我替两位朋友问合盘”，是什么意思？'), ('assistant', proxy['content'])):
            history[:] = [dict(role=role, content=text)]
            self.ask('那还缺什么资料？')
            self.assertIn('saved_profile', self.writer)
        history[:] = [dict(role='user', content='现在可以用我的档案。'), proxy]
        self.ask('她只记得出生日期，没记住几点。')
        self.assertNotIn('saved_profile', self.writer)
        history[:] = [proxy]
        with patch('dao_compute.pair', side_effect=trial) as pair:
            self.ask('我和朋友合盘，他的四柱是男命壬子 癸卯 甲寅 丙寅')
            pair.assert_called_once()
            self.assertEqual(pair.call_args.args[0][0]['pillars'], '己卯 丙子 戊午 戊午'.split())

    def test_standing_limit_does_not_change_conversation_or_term_explanations(self):
        self.routes = dict(route='chat')
        history = self.memory['current_thread']
        with patch('dao_compute.pair') as pair:
            for q in ('给同事办签证需要出生日期吗？', '对方生日要准备什么礼物？', '为什么要换算时区？',
                      '天干地支是什么意思？', '我不知道时区是什么意思', '同事生日我不知道送什么',
                      '明天晚上八点约了朋友吃饭。', '公司地址写到城市就行吗？', '我准备给他发生日祝福。',
                      '什么是七杀？', '我自己查我的八字发给你', '我要是用我的八字，和提供生日有什么不同？',
                      '他总说要用我的档案', '我没有同意用我的档案', '怎么用我的八字？'):
                with self.subTest(q=q):
                    history[:] = [dict(role='user', content='我和同事合盘')]
                    self.ask(q)
                    route = self.writer['route']
                    self.assertEqual('saved_profile' in self.writer, route == 'chat')
                    history[0]['content'] += '，之后一直不用我的档案'
                    self.ask(q)
                    self.assertEqual(self.writer['route'], route)
                    self.assertNotIn('saved_profile', self.writer)
                    self.assertNotIn('pair_reading', self.writer)
            pair.assert_not_called()

    def test_spoken_pair_requests_and_refusals_use_the_same_verb(self):
        charts = '，甲方壬子 癸卯 甲寅，乙方辛酉 丁酉 乙卯'
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for verb in ('合个盘', '合一下盘'):
                request = '帮我们' + verb
                self.assertIn('分两行', self.ask(request))
                self.ask(request + charts)
                pair.assert_called_once()
                pair.reset_mock()
                prior = [dict(role='user', content=request + charts)]
                stop = '别给我们' + verb + '了'
                self.assertIsNone(dao_context.comparison(stop + charts, prior, self.profile))
                self.assertIsNone(dao_context.comparison('反过来呢？', prior + [dict(role='user', content=stop)], self.profile))
                self.ask('我和朋友' + verb + '，别用我的盘，对方壬子 癸卯 甲寅')
                pair.assert_not_called()
                dao_context.comparison('双方相处需要注意什么？', prior, self.profile)
                pair.assert_called_once()
                pair.reset_mock()
            self.assertIsNone(dao_context.comparison('结合盘面分析' + charts, [], self.profile))
            pair.assert_not_called()

    def test_app_saved_pair_revision_and_independent_pasted_charts(self):
        from test_feng_shui import FengShuiTests
        fixture = FengShuiTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()

        def save_profile(hour, day, time):
            p = dict(PROFILE, calendar='solar', year=2000, month=1, day=1, leap_month=False,
                     hour=hour, minute=0, birthplace='合成地', birth_timezone='Asia/Shanghai', birth_longitude=120,
                     pillars=dict(PROFILE['pillars'], day=day, hour=time))
            with fixture.db:
                fixture.db.execute('UPDATE accounts SET profile=? WHERE id=?', (json.dumps(p), 'a'))

        self.routes = dict(route='personal', chart_request='other', reading_focus=['chart'])
        with patch('dao_compute.pair', side_effect=trial) as pair:
            save_profile(12, '戊午', '戊午')
            fixture.send('用我的八字和对方合盘，对方壬子 癸卯 甲寅 丙寅，先不用看流年', 'first')
            fixture.send('反过来呢？', 'same')
            self.assertEqual(pair.call_count, 2)
            self.assertNotIn('pair_revision', str(self.writer))
            save_profile(23, '己未', '甲子')
            self.assertIn('确认', fixture.send('反过来呢？', 'changed')['message']['content'])
            self.assertEqual(pair.call_count, 2)
            fixture.send(PAIR + '，先不用看流年。', 'pasted')
            self.assertEqual(pair.call_count, 3)
            save_profile(12, '戊午', '戊午')
            fixture.send('反过来呢？', 'pasted-follow')
            self.assertEqual(pair.call_count, 4)
            self.assertEqual(pair.call_args.args[0][1]['pillars'][2], '乙卯')
            for i, limit in enumerate(('别用已保存的盘', '不要用我的八字', '不用看流年')):
                with self.subTest(limit=limit):
                    pair.reset_mock()
                    fixture.send(limit + '，' + PAIR, f'limit-{i}')
                    pair.assert_called_once()
                    self.assertEqual([row['pillars'][2] for row in pair.call_args.args[0]], ['甲寅', '乙卯'])
            self.routes = dict(route='chat')
            pair.reset_mock()
            fixture.send('别用已保存的盘，反过来呢？', 'decline')
            self.assertNotIn('saved_profile', self.writer)
            field = fixture.send('需要出生时辰吗？', 'field')
            self.assertEqual(field['message']['answer_mode'], 'renli')
            self.assertNotIn('saved_profile', self.writer)
            fixture.send('现在不合盘了，咱们说点别的。', 'stop')
            self.assertNotIn('pair_reading', self.writer)
            fixture.send('反过来呢？', 'stopped')
            pair.assert_not_called()
            business = fixture.send('双方合作合同该怎么写？', 'business')
            self.assertEqual(business['message']['answer_mode'], 'renli')
            self.assertNotIn('saved_profile', self.writer)
            self.assertNotIn('pair_reading', self.writer)

    def test_uninterrupted_followups_are_scoped_to_the_same_two_people(self):
        history = self.memory['current_thread']
        history.append(dict(role='user', content=PAIR))
        with patch('dao_compute.pair', side_effect=trial) as pair:
            for q in ('合同里甲方和乙方谁先付款？', '换一对朋友，双方都不知道时辰，能合盘吗？',
                      '合同里甲方和乙方的合作期限通常写多久？', '双方合作合同该怎么写？',
                      '另外两人也想合盘，双方都没时辰怎么办？', '别算了，双方合作有纠纷怎么办？',
                      '不看八字了，双方吵架怎么沟通？', '换个话题，买卖合同里甲方通常是买方还是卖方？'):
                self.assertIsNone(dao_context.comparison(q, history, self.profile))
                self.assertIsNone(dao_context.comparison('反过来呢？', history + [dict(role='user', content=q)], self.profile))
            pair.assert_not_called()
            self.ask('甲方和乙方合作合适吗？')
            pair.assert_called_once()
            pair.reset_mock()
            history.append(dict(role='user', content='哪个方向更稳？'))
            self.ask('双方日主各自怎么看对方？')
            pair.assert_called_once()
            history[:] = [dict(role='user', content='用我的八字和对方合盘，对方男命壬子 癸卯 甲寅 丙寅')]
            self.ask('反过来呢？')
            self.assertEqual(pair.call_count, 2)
            self.assertEqual(pair.call_args.args[0][0]['pillars'], list(self.profile['pillars'].values()))

    def test_shared_cache_returns_independent_values(self):
        rows = list(PROFILE['pillars'].values())
        first = dao_compute.gx(rows, 'female')
        first['natal']['首选组合'] = ['mutated']
        self.assertNotEqual(dao_compute.gx(rows, 'female')['natal']['首选组合'], ['mutated'])


if __name__ == '__main__':
    unittest.main()


class PeriodLinks(unittest.TestCase):
    def test_clashes_do_not_carry_across_lichun(self):
        natal = dict(年='癸丑', 月='壬戌', 日='癸亥')
        segments = [{'pillar':dict(ganzhi=v)} for v in ('丙午','丁未')]
        dao_context._period_links({'year':{'civil_window':{'segments':segments}}},natal)
        self.assertNotIn('三刑',str(segments[0]['position_links']))
        self.assertIn('三刑',str(segments[1]['position_links']))
