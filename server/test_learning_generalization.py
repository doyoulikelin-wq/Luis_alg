"""同一句话同时过三条实验室管线，核对实际调用和返回的交节分段。"""
import unittest
from unittest.mock import patch

import advisory_context
import learning_context
import learning_intent
import learning_tools


# 实验室时钟为北京时间 2026-12-30，月界为左闭右开。
MONTHS = {
    'this_month': ((2026, 12), '2026-12-01', '2027-01-01'),
    'next_month': ((2027, 1), '2027-01-01', '2027-02-01'),
}


class Generalization(unittest.TestCase):
    def check_reading(self, question, month, history=(), topic='财运', continuity='switch', *, action='personal'):
        case = dict(question=question, history=list(history), context={})
        with self.subTest(axis='intent'):
            self.assertEqual(learning_intent.run(case, 1)['actual']['action'], action)

        with self.subTest(axis='context'):
            context = learning_context.run(case, 1)
            self.assertEqual(bool(context['evidence']['profile_revision']), month is not None)
            if action == 'chat':
                self.assertIn(context['actual']['subject'], ('none', 'other'))
            else:
                subject = 'self' if month else 'other'
                self.assertEqual(context['actual'], dict(subject=subject, continuity=continuity))
                self.assertEqual(context['evidence']['topic'], topic)

        with self.subTest(axis='tools'):
            self.check_calendar(case, month)

    def check_calendar(self, case, month):
        periods = []

        def observe(profile, layer, target, now):
            result = civil_period(profile, layer, target, now)
            periods.append((layer, target, result))
            return result

        civil_period = advisory_context.civil_period
        with patch.object(advisory_context, 'civil_period', observe), \
                patch.object(learning_tools, '_profile', wraps=learning_tools._profile) as load:
            result = learning_tools.run(case, 1)
        evidence = result['evidence']
        actual = (result['actual']['window'], load.call_count, [(k, t) for k, t, _ in periods])
        if month is None:
            self.assertEqual(actual, ('none', 0, []))
            self.assertNotIn('profile', evidence)
            self.assertEqual(evidence['segments'], [])
            self.assertEqual(evidence['tool'], 'none')
            return

        target, start, end = MONTHS[month]
        self.assertEqual(actual, (month, 1, [('month', target)]))
        raw = periods[0][2]['civil_window']['segments']
        rows = evidence['segments']
        self.assertEqual([(r['starts_at'], r['until_exclusive'], r['month']) for r in rows],
                         [(r['starts_at'], r['until_exclusive'], r['pillar']['ganzhi']) for r in raw])
        self.assertGreaterEqual(len({r['month'] for r in rows}), 2)
        cursor = start + 'T00:00:00+08:00'
        for row in rows:
            self.assertEqual(row['starts_at'], cursor)
            self.assertGreater(row['until_exclusive'], cursor)
            cursor = row['until_exclusive']
        self.assertEqual(cursor, end + 'T00:00:00+08:00')

    def test_month_paraphrase_and_correction(self):
        for phrase, month in [('这个月', 'this_month'), ('下个月', 'next_month'),
                              ('明年一月', 'next_month'), ('2027年1月', 'next_month'),
                              ('这个月，打错了，是下个月', 'next_month'),
                              ('下个月，打错了，是这个月', 'this_month')]:
            with self.subTest(phrase=phrase):
                self.check_reading(f'我想看看{phrase}的财运。', month)

    def test_subject_and_exclusion(self):
        for who, month in [('我', 'next_month'), ('我哥哥', None)]:
            question = f'请看看{who}下个月的财运。'
            with self.subTest(question=question):
                self.check_reading(question, month)
        for skip, focus, month in [('我哥哥', '我', 'next_month'), ('我', '我哥哥', None)]:
            with self.subTest(focus=focus):
                self.check_reading(f'先不看{skip}的财运，只看{focus}下个月的财运。', month)

    def test_time_followup_and_explicit_topic_change(self):
        for who, month in [('我', 'next_month'), ('我哥哥', None)]:
            history = [f'看看{who}这个月的事业运。', '好，先聊这个月的事业运。']
            with self.subTest(who=who, follow=True):
                self.check_reading('那下个月呢？', month, history, '事业运', 'continue')
            with self.subTest(who=who, follow=False):
                # 同一人可以继续用本人档案，但话题与月份都须随本轮更新。
                self.check_reading('事业先放一放，单独看看我下个月的财运。', 'next_month', history,
                                   continuity='continue' if who == '我' else 'switch')

    def test_reporting_writing_and_editing_are_not_readings(self):
        for question in ('我只是转述，哥哥说他下个月的财运会很好。',
                         '帮我给哥哥写一句祝他下个月财运好的祝福语。',
                         '把我哥哥档案里的出生地改成泉州。'):
            with self.subTest(question=question):
                self.check_reading(question, None, action='chat')
