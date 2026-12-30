"""Public H103 replay tests. No App account, provider, or service process."""
from datetime import datetime, timedelta
import json
import unittest

import learning_tools as tools
import reading_context
import shape_context


class ToolWindows(unittest.TestCase):
    def test_lookup_day_is_bound_inside_the_request(self):
        for q, expected in (
                ('今天只是去踩点，明天去试镜。我想看看我明天的演出运。', 'tomorrow'),
                ('明天去试镜，但我想先查今天去彩排这一天的运势。', 'today'),
                ('今天去领资料，能帮我查明天去比赛这一天的运势吗？', 'tomorrow'),
                ('明天去试镜，帮我查查今天和明天的运势。', 'none'),
                ('明天去试镜，今天去彩排，但我想先查这一天的运势。', 'none'),
                ('今天只是试讲，明天面试，帮我看我妹妹明天的面试运。', 'none'),
                ('明天去试镜，想查今天跑手续这一天的运势，但别用我的档案。', 'none')):
            with self.subTest(q=q):
                self.assertEqual(tools.run(dict(question=q), 1)['actual']['window'], expected)

    def test_civil_month_with_and_without_explicit_anchor(self):
        for q, expected in (
                ('查我本自然月的财运。', 'this_month'),
                ('这一个自然月不看，只查我下一个自然月的事业运。', 'next_month'),
                ('查我未来一个自然月的财运。', 'none'),
                ('查我弟弟下个自然月的工作运。', 'none')):
            with self.subTest(q=q):
                self.assertEqual(tools.run(dict(question=q), 1)['actual']['window'], expected)

    def test_calendar_edges_keep_their_anchor_until_replaced(self):
        for question, window in (
                ('今天试岗，帮我按生辰说说我这一天运气好吗？', 'today'),
                ('本月已经快完了，查我下月初到下月底的工作运。', 'next_month'),
                ('本月已经快完了，查我下月初到下下月底的工作运。', 'none'),
                ('今天和明天都有安排，按生辰看那一天的运势。', 'none'),
                ('本月快结束了，只看从月初到月末我的财运。', 'this_month'),
                ('下个月快到了，从月初至月底我的财运怎么样？', 'next_month'),
                ('今年还剩两天了，从年初到年末我的财运怎么样？', 'this_year'),
                ('这个月快过完了，下个月从月初到月底我的财运怎么样？', 'next_month'),
                ('这个月快过完了，帮我从今天到月底看看我的财运。', 'none'),
                ('本月工作结束了，只看下月月底的财运。', 'none')):
            with self.subTest(question=question):
                self.assertEqual(tools.run(dict(question=question), 1)['actual']['window'], window)


    def test_operative_period_wins_over_background_or_excluded_year(self):
        for question, window in (
                ('项目排在明天，先查我今天全天的签约运吧。', 'today'),
                ('发布会定在今天，先查我明天一整天的试镜运吧。', 'tomorrow'),
                ('别铺开一整年的，按我的盘看下一年一月份的财运。', 'next_month'),
                ('查我今天一整天的铁路货运吧。', 'none'),
                ('明天我要出门，先查我妹妹今天的求职运吧。', 'none')):
            with self.subTest(question=question):
                self.assertEqual(tools.run(dict(question=question), 1)['actual']['window'], window)


    def test_range_keeps_both_endpoints_separate_from_birth_and_background(self):
        for question, start, end in (
                ('我是2000年12月30日出生，按我的八字查2027年一月一日到一月三十一日的工作运。',
                 '2027-01-01', '2027-02-01'),
                ('按我的命盘看从2028年2月1日至2月29日的工作运势。', '2028-02-01', '2028-03-01'),
                ('按我的命盘查2027年1月1日至2027年12月31日的财运。', '2027-01-01', '2028-01-01'),
                ('明年最后一天有比赛，按我的盘看明年整年的比赛运。', '2027-01-01', '2028-01-01'),
                ('查我二〇二七整个公历年的财运。', '2027-01-01', '2028-01-01'),
                ('查一下下个月的财运。', '2027-01-01', '2027-02-01'),
                ('查我下下个月的财运。', '2027-02-01', '2027-03-01')):
            with self.subTest(question=question):
                result = tools.run(dict(question=question), 1)
                evidence = result['evidence']
                self.assertEqual(evidence['starts_at'], start + 'T00:00:00+08:00')
                self.assertEqual(evidence['until_exclusive'], end + 'T00:00:00+08:00')
                self.assertTrue(evidence['continuous'])
                self.assertNotIn('请求查流日', result['trace'][0]['detail'])

    def test_switch_from_text_task_must_be_explicit_and_personal(self):
        from unittest.mock import patch

        quoted = '「按我的盘看明年的事业运」'
        switch = '，不用改写了，直接帮我算。'
        result = tools.run(dict(question=quoted + switch), 1)
        self.assertEqual(result['actual']['window'], 'next_year')
        with patch.object(tools, '_profile') as load:
            for question in (quoted + '，不用改写了。', quoted + '，请翻译成法语。',
                             '姐姐发来' + quoted + switch, '「查我弟明年的事业运」' + switch,
                             '「不要查明年我的事业运」' + switch, quoted + switch + '别用我的资料。',
                             '按我的命盘查从2027年2月2日到2月28日的工作运势。'):
                with self.subTest(question=question):
                    self.assertEqual(tools.run(dict(question=question), 1)['evidence']['tool'], 'none')
            load.assert_not_called()

    def test_explicit_lookup_binds_activity_and_operative_date(self):
        for question, start in (
                ('查我下个月的社交运，想提前做打算。', '2027-01-01'),
                ('复盘我今年全年的求学运，看看整体。', '2026-01-01'),
                ('来年一月准备开张，请看我2027年一月的生意运。', '2027-01-01'),
                ('去年我很忙，给我看今年全年的运势。', '2026-01-01'),
                ('我的生日就在今天，想看看生日当天的财运。', '2026-12-30'),
                ('请看盘解答这个问题：「我明天的工作运如何？」', '2026-12-31'),
                ('查我二〇二七年一月的工作运，不对，是二月。', '2027-02-01'),
                ('查我明年的财运，别查今年一月。', '2027-01-01')):
            with self.subTest(question=question):
                evidence = tools.run(dict(question=question), 1)['evidence']
                self.assertTrue(evidence['starts_at'].startswith(start))
                self.assertTrue(evidence['continuous'])

    def test_exclusions_or_foreign_quotes_stop_before_chart_lookup(self):
        from unittest.mock import patch

        with patch.object(tools, '_profile') as load:
            for question in ('查我明年的财运，别查2027年。', '查我明年整年的运势，排除二月。',
                             '查我明年的财运，不对，改成他今年的。', '查我这个月的创业运，别动我的档案。',
                             '请看盘解读这段话：「明天我侄女运气如何？」', '同事托我问，请看盘回答这句话：「我明天运气好吗？」',
                             '请看盘回答这句话：「明天我上台发言，不要查盘，运气好吗？」',
                             '我想看这个月的跨境货运。', '查我明年的体育运动。'):
                with self.subTest(question=question):
                    self.assertEqual(tools.run(dict(question=question), 1)['evidence']['tool'], 'none')
            load.assert_not_called()

    def test_numbered_birthday_requires_consistent_age_and_endpoint(self):
        from unittest.mock import patch

        question = '我今天满26岁，从此刻到二十七岁生日前，我的工作运怎么样？'
        self.assertEqual(tools.run(dict(question=question), 1)['actual']['window'], 'next_12_months')
        with patch.object(tools, '_profile') as load:
            conflict = tools.run(dict(question='我今天满二十八了，查我明年的事业运。'), 1)
            self.assertIn('出生年月日', conflict['output'])
            self.assertEqual(conflict['evidence']['tool'], 'none')
            quoted = tools.run(dict(question='请看盘回答这个问题：「我今天满三十岁，明年我的运势如何？」'), 1)
            self.assertIn('出生年月日', quoted['output'])
            longer = tools.run(dict(question=question.replace('二十七', '二十九')), 1)
            self.assertEqual(longer['evidence']['tool'], 'none')
            load.assert_not_called()

    def test_year_scope_is_normalized_before_calendar_selection(self):
        for question, window in (
                ('别光看下个月，我想看二零二七整年的财运。', 'next_year'),
                ('那二月只是个例子，给我算二〇二六这一整年的财运。', 'this_year'),
                ('今天只是背景，明年我的财运如何？', 'next_year'),
                ('从此刻开始帮我算十二个月的财运。', 'next_12_months'),
                ('我想知道明年一月的创作运。', 'next_month'),
                ('“明天我的财运呢？”用我本人的命盘查。', 'tomorrow')):
            with self.subTest(question=question):
                result = tools.run(dict(question=question), 1)
                self.assertEqual(result['actual']['window'], window)
                self.assertTrue(result['evidence']['continuous'])

    def test_date_and_activity_alone_do_not_authorize_profile_access(self):
        from unittest.mock import patch

        with patch.object(tools, '_profile', wraps=tools._profile) as load:
            for question in ('我想看今天的铁路客运。', '我想看下个月的航空货运。', '我想看今天的体育运动。',
                             '“明天她的财运呢？”用我本人的命盘查。', '从现在开始给我看十二个月的财运，不要读我的档案。',
                             '我想看明年全年和后年全年的财运。', '我想知道同事明年一月的创作运。'):
                with self.subTest(question=question):
                    self.assertEqual(tools.run(dict(question=question), 1)['evidence']['tool'], 'none')
            load.assert_not_called()

    def test_development_examples_with_independent_civil_boundaries(self):
        dates = {
            'today': ('2026-12-30', '2026-12-31'),
            'tomorrow': ('2026-12-31', '2027-01-01'),
            'this_month': ('2026-12-01', '2027-01-01'),
            'next_month': ('2027-01-01', '2027-02-01'),
            'this_year': ('2026-01-01', '2027-01-01'),
            'next_year': ('2027-01-01', '2028-01-01'),
            'next_12_months': ('2026-12-30', '2027-12-30'),
        }
        for item in tools.CASES:
            with self.subTest(case=item['id']):
                case = {key: item[key] for key in ('question', 'context', 'history')}
                old, new = (tools.run(case, v) for v in (0, 1))
                json.dumps([old, new], allow_nan=False)
                self.assertEqual(old['trace'][0], new['trace'][0])
                self.assertEqual(new['actual'], item['expect'])
                window = item['expect']['window']
                evidence = new['evidence']
                rows = evidence['segments']
                if window == 'none':
                    self.assertEqual(evidence['tool'], 'none')
                    self.assertNotIn('profile', evidence)
                    self.assertFalse(rows)
                    continue
                hour = '12' if window == 'next_12_months' else '00'
                a, b = (date + f'T{hour}:00:00+08:00' for date in dates[window])
                self.assertEqual((rows[0]['starts_at'], rows[-1]['until_exclusive']), (a, b))
                cursor = a
                for row in rows:
                    self.assertEqual(cursor, row['starts_at'])
                    cursor = row['until_exclusive']
                    left, right = map(datetime.fromisoformat, (row['starts_at'], cursor))
                    self.assertLess(left, right)
                    for at in (left, right - timedelta(seconds=1)):
                        periods = reading_context.calendar_periods(at)
                        self.assertEqual(row['year'], periods['year'][0])
                        if 'month' in row:
                            self.assertEqual(row['month'], periods['month'][0])
                        if 'day' in row:
                            self.assertEqual(row['day'], shape_context.civil_pillars(at)['day'])

    def test_birthday_rollover_preserves_the_january_carry_and_lichun(self):
        case = {'question': '从今天起到下次生日，帮我看一下运程。'}
        old, new = (tools.run(case, v)['evidence'] for v in (0, 1))
        self.assertEqual(old['profile'], new['profile'])
        self.assertEqual(old['luck']['pillar'], '辛卯')
        self.assertEqual(old['until_exclusive'], '2027-01-01T00:00:00+08:00')
        rows = new['segments']
        self.assertEqual([r['month'] for r in rows],
                         '庚子 庚子 辛丑 壬寅 癸卯 甲辰 乙巳 丙午 丁未 戊申 己酉 庚戌 辛亥 壬子'.split())
        self.assertEqual(rows[1]['starts_at'], '2027-01-01T00:00:00+08:00')
        self.assertEqual(rows[2]['starts_at'], '2027-01-05T22:09:58+08:00')
        self.assertEqual(rows[3]['starts_at'], '2027-02-04T09:46:18+08:00')
        self.assertEqual((rows[2]['year'], rows[3]['year']), ('丙午', '丁未'))
        self.assertEqual((rows[2]['ten_god'], rows[3]['ten_god']), ('正印', '比肩'))
        self.assertEqual(tools._measure(rows[:2] + rows[3:]), ('legacy', False))
        self.assertEqual(tools._measure(rows[:3] + rows[2:]), ('legacy', False))

    def test_today_observation_is_kept_separate_from_all_day_lookup(self):
        case = {'question': '今天我的运势如何？'}
        old, new = (tools.run(case, v) for v in (0, 1))
        self.assertEqual(old['actual']['window'], 'legacy')
        self.assertEqual(old['evidence']['observation']['pillars']['day'], '戊寅')
        self.assertFalse(old['evidence']['segments'])
        before, after = new['evidence']['segments']
        self.assertEqual(before['day'], '戊寅')
        self.assertEqual(after['day'], '己卯')
        self.assertEqual(after['starts_at'], '2026-12-30T23:00:00+08:00')

    def test_endpoint_and_explicit_scope_survive_background_dates(self):
        cases = [
            ('从今天到我下一次生日，期间哪几个月我的财运好？',
             'next_12_months', '2026-12-30T12:00', '2027-12-30T12:00'),
            ('新一岁先放一边，我只看今天的流日，别延伸到明年。',
             'today', '2026-12-30T00:00', '2026-12-31T00:00'),
            ('改成明天，也就是十二月三十一号，查我的出行运，今天已经看过了。',
             'tomorrow', '2026-12-31T00:00', '2027-01-01T00:00'),
            ('下个月也就是一月，看看我整个月的工作运。',
             'next_month', '2027-01-01T00:00', '2027-02-01T00:00'),
            ('我想看明年的事业运，公历一月一日到十二月三十一日。',
             'next_year', '2027-01-01T00:00', '2028-01-01T00:00'),
        ]
        history = ['我想查我本人的事业运。', '先看哪段时间？']
        for question, window, start, end in cases:
            with self.subTest(question=question):
                result = tools.run({'question': question, 'history': history}, 1)
                self.assertEqual(result['actual']['window'], window)
                rows = result['evidence']['segments']
                self.assertEqual(rows[0]['starts_at'], start + ':00+08:00')
                self.assertEqual(rows[-1]['until_exclusive'], end + ':00+08:00')
                for a, b in zip(rows, rows[1:]):
                    self.assertEqual(a['until_exclusive'], b['starts_at'])

    def test_replacing_a_day_does_not_override_a_refusal(self):
        for text in ('明天的不用看了，查今天我的财运。', '今天的财运，明天的就不用再看了。'):
            self.assertEqual(tools.run({'question': text}, 1)['actual']['window'], 'today')
        for text in ('今天不要查我的命盘，明天的财运也不用看。', '今年的运势已经看过了，先不说这个了。'):
            result = tools.run({'question': text}, 1)
            self.assertEqual(result['evidence']['tool'], 'none')
            self.assertNotIn('profile', result['evidence'])

    def test_no_chart_for_refused_and_incidental_dates_after_a_reading(self):
        for text in ('不要调用命盘工具，明年我要自己安排。', '我只想吐槽，别看盘了。', '替我同事查明年财运。'):
            with self.subTest(text=text):
                case = {'question': text, 'history': ['请看今年事业运。', '按公历年看。']}
                self.assertEqual(tools.run(case, 1)['actual'], {'window': 'none'})

    def test_only_a_live_self_reading_can_supply_the_subject_of_a_followup(self):
        personal = ['按我的命盘看今年的学业运。', '你想先看哪一段？']
        closed = personal + ['好了，就聊到这里。', '好。']
        aside = personal + ['明天星期几？', '周四。']
        other = ['请看我姐姐这个月的运势。', '先说工作吗？']
        ambiguous = ['姐姐和弟弟都想问运势。', '你想先问谁？']
        follow = '那明儿的学业呢？'
        for question, history in [
            ('今年的学业运先聊到这里，我明天准备去办事。', personal),
            ('那明天的运势呢？', closed), (follow, other), (follow, ambiguous),
            ('那明天我继续去考试呢？', personal),
            ('今天我生日，帮我看看距离下一次生日还剩几天。', []),
        ]:
            with self.subTest(question=question, history=history):
                result = tools.run(dict(question=question, history=history), 1)
                self.assertEqual(result['actual'], {'window': 'none'})
                self.assertEqual(result['evidence']['tool'], 'none')
                self.assertNotIn('profile', result['evidence'])
                self.assertFalse(result['evidence']['segments'])
        for question, history in [(follow, aside), ('换回我自己，明儿我走啥运？', other),
                                  ('这回换回我自己，明天的财运如何？', other)]:
            with self.subTest(question=question):
                evidence = tools.run(dict(question=question, history=history), 1)['evidence']
                self.assertEqual(evidence['tool'], 'advisory_days.facts_for')
                self.assertEqual(evidence['starts_at'], '2026-12-31T00:00:00+08:00')
                self.assertEqual(evidence['until_exclusive'], '2027-01-01T00:00:00+08:00')

    def test_calendar_edges_and_month_moves_use_the_requested_anchor(self):
        for question, history, start, end in [
            ('我这月最后一天的运势怎么样？', [], '2026-12-31', '2027-01-01'),
            ('明年第一个月我的感情运怎样？', [], '2027-01-01', '2027-02-01'),
            ('本月往后推一个月，我的运势如何？', [], '2027-01-01', '2027-02-01'),
            ('过完这个月再往后那一个月，我的工作运怎么样？', [], '2027-01-01', '2027-02-01'),
            ('查我的财运，跳过下个月，再往后那一个月。', [], '2027-02-01', '2027-03-01'),
            ('那往前挪一个月呢？', ['看我下个月的工作运。', '一月吗？'], '2026-12-01', '2027-01-01'),
            ('二零二六年我全年的运气如何？明年不用看。', [], '2026-01-01', '2027-01-01'),
            ('帮我从盘里看本月的收支。', [], '2026-12-01', '2027-01-01'),
        ]:
            with self.subTest(question=question):
                evidence = tools.run(dict(question=question, history=history), 1)['evidence']
                self.assertEqual(evidence['segments'][0]['starts_at'], start + 'T00:00:00+08:00')
                self.assertEqual(evidence['segments'][-1]['until_exclusive'], end + 'T00:00:00+08:00')
                self.assertTrue(evidence['continuous'])

    def test_followup_binds_the_selected_day_without_reopening_a_closed_reading(self):
        own = ['我在准备考试，想看看自己的日运。', '想看哪一天？']
        for text, start, end in [
            ('只查今儿，零点以后的就不看了。', '2026-12-30', '2026-12-31'),
            ('改成十二月三十一号，今天不用看。', '2026-12-31', '2027-01-01'),
        ]:
            result = tools.run(dict(question=text, history=own), 1)
            rows = result['evidence']['segments']
            self.assertEqual(rows[0]['starts_at'], start + 'T00:00:00+08:00')
            self.assertEqual(rows[1]['starts_at'], start + 'T23:00:00+08:00')
            self.assertEqual(rows[-1]['until_exclusive'], end + 'T00:00:00+08:00')
            self.assertIn(end + ' 00:00 前', result['output'])
        for history in [[], ['请查我哥的日运。', '哪天？'], own + ['先聊到这里。', '好。']]:
            result = tools.run(dict(question='只看今天，过了零点的不看。', history=history), 1)
            self.assertNotIn('profile', result['evidence'])

    def test_numbered_month_inherits_the_users_year_across_an_aside(self):
        history = ['我想查明年工作运。', '想知道什么？', '我做设计，主要想看看收入。', '先说今年吗？']
        for text, expected in [('先只查一月吧。', '2027-01-01'), ('下个月晚点说，看看我本月的财运。', '2026-12-01')]:
            result = tools.run(dict(question=text, history=history), 1)
            self.assertEqual(result['evidence']['starts_at'], expected + 'T00:00:00+08:00')
        self.assertNotIn('profile', tools.run(dict(question='我下个月去公园有没有桃花？'), 1)['evidence'])

    def test_civil_month_comparison_and_rolling_year_have_different_boundaries(self):
        result = tools.run(dict(question='按公历从明年1月到12月逐月看我的事业运。'), 1)
        rows = result['evidence']['segments']
        starts = {r['starts_at'] for r in rows}
        for month in range(1, 13):
            self.assertIn(f'2027-{month:02d}-01T00:00:00+08:00', starts)
        self.assertTrue(all(r['month'] and r['ten_god'] for r in rows))
        self.assertEqual(rows[-1]['until_exclusive'], '2028-01-01T00:00:00+08:00')
        for text in ('从现在起算满12个月，我的工作运如何？', '我未来一年哪几个月谈合作比较顺？',
                     '结合我的命盘，接下来十二流月的财运如何？'):
            evidence = tools.run(dict(question=text), 1)['evidence']
            self.assertEqual(evidence['starts_at'], '2026-12-30T12:00:00+08:00')
            self.assertEqual(evidence['until_exclusive'], '2027-12-30T12:00:00+08:00')

    def test_partial_reversed_or_coarser_results_cannot_claim_monthly_coverage(self):
        text = '按公历从今年1月到12月逐月看我的工作运。'
        target = tools._window(text, [])
        source = tools.run(dict(question=text), 1)['evidence']
        rows = source['segments']
        annual = tools.run(dict(question='请看我今年的运势。'), 1)['evidence']['segments']
        for partial in ([], rows[::-1], rows[1:], rows[:-1], rows[:2] + rows[3:], rows[:2] + rows[1:], annual):
            result = tools._report(dict(tool=source['tool'], segments=partial), [], '', target)
            self.assertEqual(result['actual']['window'], 'legacy')
            self.assertNotIn('按北京时间查到', result['output'])
            self.assertIn('未查到完整', result['output'])
            self.assertNotIn('starts_at', result['evidence'])

    def test_ordinary_changes_and_unpaired_turns_do_not_initiate_a_reading(self):
        for question, history in [
            ('未来一年公交线路会有哪些变化？', []),
            ('我想知道往后一年附近的设施有什么变化？', []),
            ('我想算算今天到下个生日相隔多久。', []),
            ('明天', ['我的运势怎样？']),
        ]:
            result = tools.run(dict(question=question, history=history), 1)
            self.assertEqual(result['actual']['window'], 'none')
            self.assertNotIn('profile', result['evidence'])
        own = tools.run(dict(question='到我下次生日，感情方面会有什么变化？'), 1)
        self.assertEqual(own['actual']['window'], 'next_12_months')

    def test_reported_period_requires_a_request_to_check_ones_own_chart(self):
        report = '同事说我下个月能升职。'
        result = tools.run(dict(question=report + '请按我自己的盘核对一下。'), 1)
        self.assertEqual(result['actual']['window'], 'next_month')
        self.assertEqual(result['evidence']['starts_at'], '2027-01-01T00:00:00+08:00')
        self.assertEqual(result['evidence']['until_exclusive'], '2027-02-01T00:00:00+08:00')
        for text in (report, report + '别帮我对照自己的盘核实。', '同事说她下个月能升职，帮她对照自己的盘核实。'):
            self.assertNotIn('profile', tools.run(dict(question=text), 1)['evidence'])

    def test_reported_birth_time_never_reuses_a_conflicting_profile(self):
        other = tools.run(dict(question='妈妈说我的生辰是辰时，我想问弟弟明年的运势。'), 1)
        self.assertNotIn('profile', other['evidence'])
        self.assertNotIn('birth_hour', other['evidence'])
        report = '妈妈说我的出生时辰是巳时，弟弟的是午时。'
        ambiguous = tools.run(dict(question=report + '只查我明年的事业运。'), 1)
        self.assertNotIn('profile', ambiguous['evidence'])
        for statement in (report, '妈妈说弟弟的出生时辰是午时，我的是巳时。'):
            own = tools.run(dict(question=statement + '只查我自己明年的事业运。'), 1)
            self.assertEqual(own['evidence']['birth_hour'], '巳时')
            self.assertNotIn('profile', own['evidence'])
            self.assertIn('具体时、分', own['output'])
        current = tools.run(dict(question='我姐告诉我她的出生日期，我想问我自己明年的运势。'), 1)
        self.assertEqual(current['actual']['window'], 'next_year')
        self.assertEqual(current['evidence']['profile']['hour'], 12)

    def test_work_activity_and_relationship_topics_keep_the_queried_person(self):
        for question, window in [
            ('我要收徒弟，查查我下个月的工作运。', 'next_month'),
            ('我想回头看看这个月的升职运。', 'this_month'),
            ('我想看今天的升职运，明天的回头看。', 'today'),
            ('我的事业明年有哪些机会？', 'next_year'),
            ('我未来一年哪段时间生意能好转？', 'next_12_months'),
        ]:
            with self.subTest(question=question):
                result = tools.run(dict(question=question), 1)
                self.assertEqual(result['actual']['window'], window)
                self.assertTrue(result['evidence']['continuous'])
        for question in ('我想看徒弟明年的考试运。', '帮我同事看看明年的升职运。',
                         '我下个月的工作哪天适合开会？', '我的工作明年有哪些机会？结合招聘数据给建议。',
                         '我这个月想参加健康运动会。'):
            with self.subTest(question=question):
                self.assertNotIn('profile', tools.run(dict(question=question), 1)['evidence'])

    def test_only_user_selected_periods_can_anchor_a_followup(self):
        annual = ['请算我明年的升职运。', '按今年的公历算吗？']
        monthly = ['帮我看下个月工作顺不顺。', '想先看本月吗？']
        for history, question, end in [
            (annual, '从年初到年底都看。', '2028-01-01'),
            (monthly, '我想看看一月的升职运，重点是同事关系。', '2027-02-01'),
            (['我今年的贵人运如何？', '好。'], '那明年呢？我想比较两次。', '2028-01-01'),
        ]:
            with self.subTest(question=question):
                result = tools.run(dict(question=question, history=history), 1)
                self.assertEqual(result['evidence']['starts_at'], '2027-01-01T00:00:00+08:00')
                self.assertEqual(result['evidence']['until_exclusive'], end + 'T00:00:00+08:00')
        for history, question in [
            (annual, '从元旦到年底我都在出差。'),
            (annual + ['先聊到这吧。', '好。'], '那明年呢？我想比较两次。'),
            (['请算我朋友明年的升职运。', '看全年吗？'], '从年初到年底都看。'),
            (['我的工作挺忙。', '想看明年的贵人运吗？'], '从年初到年底都看。'),
        ]:
            with self.subTest(question=question, history=history):
                self.assertNotIn('profile', tools.run(dict(question=question, history=history), 1)['evidence'])

    def test_matching_endpoints_do_not_prove_the_returned_pillars(self):
        for text, key in [('我今天的运势如何？', 'day'), ('请看我今年的运势。', 'year'),
                          ('这个月我的工作运如何？', 'month')]:
            source = tools.run(dict(question=text), 1)['evidence']
            first, second = source['segments']
            for rows in ([dict(first, until_exclusive=second['until_exclusive'])],
                         [dict(first, **{key: second[key]}), second]):
                with self.subTest(text=text, rows=rows):
                    evidence = dict(tool=source['tool'], segments=rows)
                    result = tools._report(evidence, [], '', tools._window(text, []))
                    self.assertTrue(result['evidence']['continuous'])
                    self.assertFalse(result['evidence']['complete'])
                    self.assertEqual(result['actual']['window'], 'legacy')
                    self.assertNotIn('按北京时间查到', result['output'])

    def test_correction_changes_the_period_without_erasing_the_chart_owner(self):
        for question, window in [
            ('我想看今年，写错了，应该是明年的财运。', 'next_year'),
            ('我要看明年二月，说错了，是一月的财运。', 'next_month'),
            ('我想看今天，说错了，是明天的工作运。', 'tomorrow'),
            ('先别看我姐姐的运势，单独看我本月的财运。', 'this_month'),
        ]:
            with self.subTest(question=question):
                self.assertEqual(tools.run(dict(question=question), 1)['actual']['window'], window)
        for question in ('先不看我姐姐的财运，只看本月的财运。', '别看我的命盘，只看我本月的财运。',
                         '别看我姐姐的运势，只看我同事下月的工作运。', '我想看我姐今天，说错了，是明天的运势。'):
            with self.subTest(question=question):
                self.assertNotIn('profile', tools.run(dict(question=question), 1)['evidence'])

    def test_excluding_another_person_in_either_order_cannot_cancel_a_profile_veto(self):
        from itertools import permutations

        request = '只看我下个月的财运'
        exclusion = '先不看我哥哥的财运'
        for parts in permutations([request, exclusion]):
            result = tools.run(dict(question='，'.join(parts)), 1)
            self.assertEqual(result['actual']['window'], 'next_month')
        for veto in ('别用我的档案', '别动我的出生资料', '我不同意用我的生辰', '别查我和姐姐的财运'):
            for parts in permutations([request, exclusion, veto]):
                with self.subTest(parts=parts):
                    result = tools.run(dict(question='，'.join(parts)), 1)
                    self.assertNotIn('profile', result['evidence'])
                    self.assertEqual(result['evidence']['tool'], 'none')

    def test_profile_refusal_survives_a_new_forecast_request_in_either_order(self):
        from unittest.mock import patch

        request = '看我下个月的面试运如何'
        with patch.object(tools, '_profile', wraps=tools._profile) as load:
            for veto in ('我不希望你用我的档案', '不准查我之前填的生辰', '别翻我的档案',
                         '我以前留的生辰先别查', '不想让你读取我已保存的个人信息', '别参考我存过的出生时间'):
                for text in (veto + '，' + request, request + '，' + veto):
                    with self.subTest(text=text):
                        result = tools.run(dict(question=text), 1)
                        self.assertEqual(result['evidence']['tool'], 'none')
                        load.assert_not_called()
            self.assertEqual(tools.run(dict(question=request), 1)['actual']['window'], 'next_month')
            load.assert_called_once()

    def test_month_followups_inherit_a_relative_months_year_unless_overridden(self):
        history = ['看看我下个月的财运。', '从一月开始说。']
        for text, prior, start, end in [
            ('那二月呢？', history, '2027-02-01', '2027-03-01'),
            ('那五月呢？', history + ['那二月的财运呢？', '先聊二月。'], '2027-05-01', '2027-06-01'),
            ('那今年二月呢？', history, '2026-02-01', '2026-03-01'),
            ('回看二月呢？', history, '2026-02-01', '2026-03-01'),
        ]:
            with self.subTest(text=text):
                evidence = tools.run(dict(question=text, history=prior), 1)['evidence']
                self.assertEqual(evidence['starts_at'], start + 'T00:00:00+08:00')
                self.assertEqual(evidence['until_exclusive'], end + 'T00:00:00+08:00')

    def test_dated_event_anchor_and_explicit_selection_survive_exclusions(self):
        for text, expected in [
            ('我今天过生日，先不看新的一岁，只看生日这天的运势。', 'today'),
            ('我明天生日，查查我的生日当天运势。', 'tomorrow'),
            ('我今天过生日，查到下一回生日的财运。', 'next_12_months'),
            ('从此刻算起满一年，我的工作运如何？', 'next_12_months'),
            ('别看今年，只看我跨年后一月份的运势。', 'next_month'),
            ('我想看我明年的工作走势，别忘了立春前那段。', 'next_year'),
            ('我明年的财运不看了，只看今年的。', 'this_year'),
            ('别看我的明年运势，只看今天。', 'today'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(tools.run(dict(question=text), 1)['actual']['window'], expected)
        february = tools.run(dict(question='跨年之后的2月我的财运怎么样？'), 1)['evidence']
        self.assertEqual(february['starts_at'], '2027-02-01T00:00:00+08:00')
        self.assertEqual(february['until_exclusive'], '2027-03-01T00:00:00+08:00')

    def test_fortune_word_boundaries_preserve_real_requests_and_owner(self):
        for text in ('我的今日运动量该多少？', '今日运费是我出吗？', '我这月的运营情况怎么样？',
                     '我明日运输要花多少钱？', '别看我姐姐明年的运势，只看今年的。',
                     '今天我跟同事去健身，查查同事的日运。', '别查我的命盘，只看我今天的日运。'):
            with self.subTest(text=text):
                self.assertNotIn('profile', tools.run(dict(question=text), 1)['evidence'])
        for text in ('今天我跟同事去健身，查查我的日运。', '我今天要买运动鞋，帮我看今天财运。'):
            with self.subTest(text=text):
                self.assertEqual(tools.run(dict(question=text), 1)['actual']['window'], 'today')

    def test_pending_period_answers_use_the_users_reading_not_the_assistants_offer(self):
        personal = ['请按我的命盘看工作运。', '按明年的公历年看吗？']
        for text, expected in [('2026。', 'this_year'), ('明年的一整年吧。', 'next_year'),
                               ('就从今天起连续十二个月，逐月看。', 'next_12_months')]:
            with self.subTest(text=text):
                result = tools.run(dict(question=text, history=personal), 1)
                self.assertEqual(result['actual']['window'], expected)
        for history in (['我最近在找工作。', '按命盘查事业运吗？'],
                        ['请按我妹妹的命盘看工作运。', '按今年看吗？'],
                        personal + ['先聊到这里。', '好。']):
            with self.subTest(history=history):
                self.assertNotIn('profile', tools.run(dict(question='2026 全年。', history=history), 1)['evidence'])

    def test_inherited_scope_requires_a_compatible_person_and_time_unit(self):
        text = '按同一个月查我的财运。'
        for prior, expected in [('查我下个月的运势。', 'next_month'), ('查我明年全年的运势。', 'none'),
                                ('查下我哥哥本月的运势。', 'none'), ('本月别查我的命盘。', 'none')]:
            with self.subTest(prior=prior):
                result = tools.run(dict(question=text, history=[prior, '想看二月份吗？']), 1)
                self.assertEqual(result['actual']['window'], expected)
        result = tools.run(dict(question='查我的命盘，重点看感情。', history=['想看看我后年的工作运。', '想看什么？']), 1)
        self.assertEqual(result['evidence']['starts_at'], '2028-01-01T00:00:00+08:00')
        self.assertEqual(result['evidence']['until_exclusive'], '2029-01-01T00:00:00+08:00')

    def test_partial_intervals_never_silently_expand_to_the_enclosing_period(self):
        from unittest.mock import patch

        with patch.object(tools, '_profile', wraps=tools._profile) as load:
            for period in ('本月最后四天', '下个月14日至21日', '明年上半年', '今年第一季度',
                           '今天到下周', '明天上午', '本月中旬', '明年1月1日到12月20日'):
                with self.subTest(period=period):
                    result = tools.run(dict(question=f'只查我{period}的工作运。'), 1)
                    self.assertEqual(result['evidence']['tool'], 'none')
            result = tools.run(dict(question='按我的命盘查未来八个月的运势。'), 1)
            self.assertIn('八个月', result['output'])
            load.assert_not_called()

    def test_custom_civil_boundaries_are_measured_even_outside_the_score_labels(self):
        for text, start, end in [
            ('下个月十五号我的财运如何？', '2027-01-15', '2027-01-16'),
            ('我本月第二天的工作运怎么样？', '2026-12-02', '2026-12-03'),
            ('查我本月1号到31号的运势。', '2026-12-01', '2027-01-01'),
            ('查我后年的流年运势。', '2028-01-01', '2029-01-01'),
        ]:
            with self.subTest(text=text):
                result = tools.run(dict(question=text), 1)
                rows = result['evidence']['segments']
                self.assertEqual(rows[0]['starts_at'], start + 'T00:00:00+08:00')
                self.assertEqual(rows[-1]['until_exclusive'], end + 'T00:00:00+08:00')
                self.assertTrue(result['evidence']['continuous'])

    def test_ambiguous_edges_ask_for_granularity_before_any_lookup(self):
        from unittest.mock import patch

        with patch.object(tools, '_profile', wraps=tools._profile) as load:
            for text in ('看看我明年开年的财运。', '我想查今年岁末的流年。',
                         '看看我今年年尾的财运。', '我想知道明年初事业运如何。', '请按我的命盘复盘2025年末的工作运。',
                         '想看我这个月月底的财运。', '只看我今年年中的运势，别看全年。'):
                with self.subTest(text=text):
                    result = tools.run(dict(question=text), 1)
                    self.assertEqual(result['evidence']['tool'], 'none')
                    self.assertIn('哪一天', result['output'])
            load.assert_not_called()
        for period, window in [('明年开年首月', 'next_month'), ('明年开年到明年年底', 'next_year'),
                               ('今年年初到年末', 'this_year'), ('明年初到明年末', 'next_year'),
                               ('明年一整年，年初也算上', 'next_year'), ('今年年底最后一天', 'tomorrow')]:
            with self.subTest(period=period):
                self.assertEqual(tools.run(dict(question=f'按我的八字查{period}的事业运。'), 1)['actual']['window'], window)
        holiday = tools.run(dict(question='明年元旦当天我的事业运如何？'), 1)
        self.assertEqual(holiday['evidence']['until_exclusive'], '2027-01-02T00:00:00+08:00')
        exact = tools.run(dict(question='明年年初的1月15号，我的运势如何？'), 1)
        self.assertEqual(exact['evidence']['starts_at'], '2027-01-15T00:00:00+08:00')

    def test_a_quoted_date_requires_a_confirmed_personal_request(self):
        from unittest.mock import patch

        quoted = '「我下个月的工作运如何？」'
        own = '这是我本人的提问，照我的八字看。'
        answer = tools.run(dict(question=quoted + own), 1)
        self.assertEqual(answer['actual']['window'], 'next_month')
        self.assertEqual(answer['evidence']['starts_at'], '2027-01-01T00:00:00+08:00')
        with patch.object(tools, '_profile', wraps=tools._profile) as load:
            for text in (quoted + '这是我的问题，请按我的盘帮我改写。', quoted + '这是别人的问题，用我的盘回答。',
                         quoted + '这是我的问题，按我的命盘写一段话。', quoted + '这是我的问题，但不许用我的档案。',
                         quoted + '这是我自己的问题，请帮我翻成德语。', '「姐姐下个月工作顺吗？」' + own,
                         '同事发来' + quoted + '请替她回一句。', '「不用查我下个月的事业运。」' + own):
                with self.subTest(text=text):
                    self.assertEqual(tools.run(dict(question=text), 1)['evidence']['tool'], 'none')
            load.assert_not_called()

    def test_reuse_shared_owner_for_an_activity_or_a_spoken_reflexive(self):
        history = ['按我的盘看本月竞聘的事业运。', '先看哪个月？']
        for question, expected in [
            ('过完本月，再往后那一个月我招生的运势怎么样？', 'next_month'),
            ('过完本月，再往后那一个月我姐招生的运势怎么样？', 'none'),
            ('换到下个月，我竞聘的运气会怎么样？', 'next_month'),
            ('换到下个月，我姐竞聘的运气会怎么样？', 'none'),
            ('我想先查自个儿明天的日运，出发顺不顺？', 'tomorrow'),
            ('我想替家人查他自个儿明天的运势。', 'none'),
        ]:
            with self.subTest(question=question):
                result = tools.run(dict(question=question, history=history), 1)
                self.assertEqual(result['actual']['window'], expected)
                self.assertEqual('profile' in result['evidence'], expected != 'none')

    def test_event_reference_keeps_the_requested_granularity(self):
        for question, start, end in [
            ('我明天去签字，帮我看看当天的运气。', '2026-12-31', '2027-01-01'),
            ('明年三月十号，我想查当天的事业运。', '2027-03-10', '2027-03-11'),
            ('明年一月十号我要开业，帮我查查我那一整个月的经营运。', '2027-01-01', '2027-02-01'),
            ('明年一月十号我要开业，帮我查查我那一整年的经营运。', '2027-01-01', '2028-01-01'),
            ('我准备开店，想按我的命盘看看从明年一月到那年十二月的工作运。', '2027-01-01', '2028-01-01'),
            ('我今天和明天都有会，只查我明天的运势。', '2026-12-31', '2027-01-01'),
        ]:
            with self.subTest(question=question):
                evidence = tools.run(dict(question=question), 1)['evidence']
                self.assertEqual(evidence['starts_at'], start + 'T00:00:00+08:00')
                self.assertEqual(evidence['until_exclusive'], end + 'T00:00:00+08:00')
                self.assertTrue(evidence['continuous'])

    def test_ambiguous_dates_and_excluded_owners_do_not_load_a_profile(self):
        from unittest.mock import patch

        with patch.object(tools, '_profile', wraps=tools._profile) as load:
            for question in ('我今天和明天都出门，帮我看当天的财运。', '我本月和下月都有安排，帮我看看我那一整个月的财运。',
                             '明年和后年我都有计划，查查我那一整年的财运。', '我明天去录音，又改到下个月了，查当天运势。'):
                with self.subTest(question=question):
                    result = tools.run(dict(question=question), 1)
                    self.assertIn('哪个', result['output'])
                    self.assertEqual(result['actual']['window'], 'none')
            for question in ('我哥今天去开会，帮他查查当天的运气。', '我今天去签字，不要查我的盘，帮我看一下当天的运势。',
                             '我今天要去签字，帮我写一段当天运气的祝福语。', '我今天去办事，帮我查一下当天上午的运气。'):
                with self.subTest(question=question):
                    self.assertEqual(tools.run(dict(question=question), 1)['actual']['window'], 'none')
            load.assert_not_called()
