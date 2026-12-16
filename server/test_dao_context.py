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
