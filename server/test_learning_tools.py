"""Public H103 replay tests. No App account, provider, or service process."""
from datetime import datetime, timedelta
import json
import unittest

import learning_tools as tools
import reading_context
import shape_context


class ToolWindows(unittest.TestCase):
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
