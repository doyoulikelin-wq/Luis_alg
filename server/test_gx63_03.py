"""Synthetic writer inputs and pre-display checks. No live model or account."""
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import advisory
import advisory_prompts as prompts
import position_verifier
import streaming
from test_gx_sync import FLOW, PROFILE, WINDOW, ObservationClock, sample


class FollowupTests(unittest.TestCase):
    def test_practical_turn_keeps_the_advice_and_streams_without_a_second_reading(self):
        history = {'current_thread': [
            dict(role='user', content='想开课，也有人想找我做咨询。'),
            dict(role='assistant', content='建议先试咨询。具体月份还没核实。')]}
        parts = ['先做咨询。', '从已经来问的人里约一位，试试他愿不愿意付费。']
        visible = []

        def write(system, data, purpose, emit):
            self.assertEqual(purpose, 'answer')
            self.assertIn(prompts._FOLLOW_UP, system)
            self.assertNotIn(prompts.PROFESSIONAL, system)
            self.assertEqual(data['memory'], history)
            self.assertNotIn('saved_profile', data)
            self.assertNotIn('chart_reading', data)
            for part in parts:
                emit(part)
                self.assertEqual(visible[-1], part)
            return ''.join(parts)

        with patch.object(advisory, 'model_json', return_value={'route': 'chat'}), \
             patch.object(streaming, 'model_text', side_effect=write) as writer, \
             patch.object(advisory, 'analyze', side_effect=self.fail):
            text, _ = advisory.answer('再具体些，我该全力做哪个？', history, PROFILE, None,
                                      on_mode=lambda _: None, previous_mode='tianji', on_delta=visible.append)
        writer.assert_called_once()
        self.assertEqual(text, ''.join(visible))

    def test_reading_uses_checked_periods_and_preserves_intervening_turns(self):
        thread = [dict(role='user', content='看看今天工作运。'),
                  dict(role='assistant', content='到场前先把交接时间问清。'),
                  dict(role='user', content='已经到了，接我的人还没来。'),
                  dict(role='assistant', content='在门口干等确实烦。')]
        for question, focus, routes in (
            ('最近运气怎么样？', ['luck', 'year'], {}),
            ('为什么会这样，算一算。', ['day'], {}),
            ('今年流年和下一步大运呢？', ['year', 'luck'],
             {'period_reference': 'different', 'unavailable_periods': ['luck']}),
        ):
            recent = thread if focus == ['day'] else []
            with self.subTest(question=question), patch.object(advisory, 'datetime', ObservationClock), \
                 patch.object(advisory, 'model_json', return_value={'answer': '合成回答。'}) as writer:
                advisory.chart_answer(question, {'current_thread': recent}, PROFILE, sample(), WINDOW,
                                      focus, routes, [], None, recent=recent, report={'current': True},
                                      clock=ObservationClock.now(ZoneInfo('Asia/Shanghai')), calendar_now={})
                writer.assert_called_once()
                system, data, _ = writer.call_args.args
                self.assertIn(prompts._FOLLOW_UP, system)
                self.assertEqual(data['memory']['current_thread'], recent)
                self.assertNotIn('目标尚未排出', data['instruction'])
                chart = data['chart_reading']
                for key in focus:
                    if key in routes.get('unavailable_periods', []):
                        self.assertIn(key, chart['unavailable_periods'])
                        self.assertNotIn(key, chart['periods'])
                    else:
                        self.assertEqual(chart['periods'][key]['pillar']['ganzhi'], FLOW[key])

    def test_current_year_mismatch_is_corrected_before_first_delta(self):
        data = dict(route='personal', question='今年的流年干支呢？',
                    position_checks={'字位': {'外来流层': {'流年': {'柱': '丙午'}}}})
        for wrong in ('今年流年为乙巳。', '你今年的流年是乙巳。'):
            visible = []

            def stream(system, payload, purpose, emit):
                for char in wrong[:-1]:
                    emit(char)
                self.assertFalse(visible)
                emit(wrong[-1])
                return wrong

            with self.subTest(wrong=wrong), patch.object(streaming, 'model_text', side_effect=stream), \
                 patch.object(advisory, 'model_json', return_value={'answer': wrong}):
                streamed = advisory.compose(data, {}, visible.append)
                saved = advisory.compose(data, {}, None)
                self.assertEqual(streamed, saved)
                self.assertEqual(''.join(visible), saved[0])
                self.assertIn('丙午', saved[0])
                self.assertNotIn('乙巳', saved[0])

    def test_year_verification_keeps_non_claims_and_specific_corrections(self):
        checks = {'flow': {'year': '丙午'}}
        for text in ('今年的流年是丙午。', '去年流年是乙巳。', '明年流年是丁未。',
                     '听说，今年流年是乙巳。', '你说今年流年是乙巳。', '假如今年流年是乙巳。', '今年流年是乙巳吗？',
                     '今年流年是乙巳的说法有误，核对后是丙午。'):
            self.assertIsNone(position_verifier.check_sentence(text, checks), text)
        self.assertIsNone(position_verifier.check_sentence('今年流年为乙巳。', {}))

    def check_answer(self, data, raw, expected=None):
        visible = []

        def write(system, payload, purpose, emit):
            for char in raw:
                emit(char)
            return raw

        with self.subTest(raw=raw, expected=expected), \
             patch.object(streaming, 'model_text', side_effect=write), \
             patch.object(advisory, 'model_json', return_value={'answer': raw}):
            streamed, _ = advisory.compose(data, {}, visible.append)
            saved, _ = advisory.compose(data, {}, None)
            self.assertEqual(streamed, expected or raw)
            self.assertEqual(''.join(visible), saved)
            self.assertEqual(saved, streamed)

    def test_reported_error_requires_a_matching_prior_and_checked_fact(self):
        report, checked = '前面我把流日报成辛亥了，算错了。', '核过了，今天是庚戌日。'
        day = {'status': 'ready', 'pillar': {'ganzhi': '庚戌'}}
        data = dict(route='personal', question='请核对刚才的流日，错了再改。',
                    chart_reading={'status': 'ready', 'periods': {'day': day}})
        for prior in ('今天是庚戌日。', '今天是辛亥日。', '他问今天是庚戌日吗？'):
            data['memory'] = {'current_thread': [dict(role='assistant', content=prior)]}
            expected = checked if prior == '今天是庚戌日。' else report + checked
            self.check_answer(data, report + checked, expected)
            self.check_answer(dict(data, chart_reading={}), report + checked)
            if expected == checked:
                self.check_answer(data, report, '核对过了，流日是庚戌，和上一答一致。')

    def test_unprompted_retraction_and_task_or_quote_controls(self):
        data = dict(route='chat', answer_mode='renli', question='再具体一点呢？',
                    memory={'current_thread': [dict(role='assistant', content='先试咨询，流月还没核实。')]})
        pull, advice = '刚才我算错了，收回前面的判断。', '先约一位愿意付费的客户。'
        self.check_answer(data, pull + advice, advice)
        self.check_answer(data, advice + '\n\n之前我把命盘说得太满了。', advice)
        self.check_answer(data, pull)
        self.check_answer(data, '刚才我算错了，少算了一趟车费。')
        self.check_answer(data, '“' + pull + '”是朋友的原话。')
        for change in (dict(text_task=True), dict(delivery_language='zh'), dict(question='你刚才算错了吗？'),
                       dict(question='请把上一行原样抄给我。'), dict(memory={})):
            self.check_answer(dict(data, **change), pull)

    def test_real_world_corrections_keep_apology_even_after_a_reading(self):
        for prior in ('你要去苏州。', '今天是庚戌日。你要去苏州。'):
            data = dict(route='chat', answer_mode='renli', question='去杭州，我没说去苏州。',
                        memory={'current_thread': [dict(role='assistant', content=prior)]})
            self.check_answer(data, '我刚才说错了。')
            self.check_answer(data, '刚才我说错了。是杭州。')
        data = dict(route='chat', answer_mode='renli', question='来回两趟要算四程。',
                    memory={'current_thread': [dict(role='assistant', content='一共两程。')]})
        self.check_answer(data, '刚才我算错了，收回前面的判断。来回两趟是四程。')

    def test_absence_only_conflicts_with_available_current_periods(self):
        periods = {k: {'status': 'ready', 'pillar': {'ganzhi': v}}
                   for k, v in [('year', '丙午'), ('month', '己亥')]}
        data = dict(route='personal', question='最近运气如何？',
                    chart_reading={'status': 'ready', 'periods': periods})
        self.check_answer(data, '流年和流月还没排出来。', '本次所查流年为丙午，流月为己亥。')
        for text in ('上次没排出流年。', '没排出大运和流年。', '本轮没排出下一步大运。',
                     '如果流月还没核实，就先看流年。', '他说本轮没排出流年。'):
            self.check_answer(data, text)
        data['chart_reading']['unavailable_periods'] = ['month']
        self.check_answer(data, '本轮没排出流月。')
