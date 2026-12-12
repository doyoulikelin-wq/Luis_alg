"""Exercise the normal chat entry point with the app's published synthetic chart.

Only model and network I/O are replaced. Capture the facts passed into the
answering model and the text that would actually arrive on the iOS stream.
"""
import copy
import unittest
from unittest.mock import patch

import advisory
import streaming
from test_gx_sync import FLOW, PILLARS, PROFILE, WINDOW, ObservationClock, response, sample


class ChartDialogueTests(unittest.TestCase):
    def setUp(self):
        self.history = []
        self.plans = []
        self.prompts = []
        self.streamed = []
        self.routing = {}
        self.reply = ''
        self.upstream = self.enterContext(patch.object(advisory, 'remote', return_value=response()))
        self.enterContext(patch.object(advisory, 'datetime', ObservationClock))
        self.retrieve = self.enterContext(patch.object(advisory.classics_search, 'retrieve', return_value={}))
        self.enterContext(patch.object(advisory.classics_search, 'database_available', return_value=True))
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.model_json))
        self.enterContext(patch.object(streaming, 'model_text', side_effect=self.model_text))

    def model_json(self, system, data, purpose):
        if purpose == 'routing':
            self.plans.append(copy.deepcopy(data))
            return self.routing
        self.prompts.append(copy.deepcopy(data))
        return {'answer': self.reply, 'source_ids': []}

    def model_text(self, system, data, purpose, emit):
        self.prompts.append(copy.deepcopy(data))
        text = ('[]\n' if data.get('evidence') else '') + self.reply
        for part in (text[:4], text[4:]):
            emit(part)
        return text

    def turn(self, question, reply, *, route='personal', focus=(), reading_scope='none',
             stream=False, profile=PROFILE, payload=sample, context=WINDOW, **fields):
        self.routing = dict(route=route, reading_focus=list(focus), reading_scope=reading_scope, **fields)
        self.reply = reply
        self.streamed = []
        result, citations = advisory.answer(
            question, {'current_thread': self.history.copy()}, profile,
            payload() if callable(payload) else payload, observation_context=context,
            on_delta=self.streamed.append if stream else None)
        self.assertEqual(result, reply)
        if stream:
            self.assertEqual(''.join(self.streamed), result)
        self.assertEqual(citations, [])
        self.history += [{'role':'user', 'content':question}, {'role':'assistant', 'content':result}]
        return self.prompts[-1]

    def test_contemporary_references_follow_the_selected_chart_without_creating_citations(self):
        for stream, gender in ((True, 'female'), (False, 'male'), (False, None)):
            with self.subTest(stream=stream, gender=gender):
                profile = dict(PROFILE, gender=gender)
                data = self.turn('从我的八字看相处方式', '先看日支与月支的关系。', focus=['chart'],
                                 stream=stream, profile=profile)
                facts = data['chart_reading']
                self.assertEqual(facts['natal'].get('gender'), gender)
                refs = facts['reading_notes']
                self.assertEqual(refs['source'], 'Y1212')
                self.assertEqual(refs['scope'], gender or 'unknown')
                self.assertEqual('日刃' in refs['specific'].get('G05', ''), gender == 'female')
                self.assertFalse(data['evidence'])
        flow = self.turn('今天的日柱是什么', '以当天干支为准。', focus=['day'])
        self.assertNotIn('reading_notes', flow['chart_reading'])

    def test_detailed_reading_replaces_the_canned_intro_even_with_a_previous_favorable_reply(self):
        old = '按你的本命四柱，喜用为木、火共同需要。'
        self.history = [{'role':'user', 'content':'我的喜用是什么？'}, {'role':'assistant', 'content':old}]
        expected = '你是戊土日主，生在子月。先看月支，再看两个午支与它的关系。'
        data = self.turn('详细分析我的八字', expected, focus=['chart'], reading_scope='natal', stream=True)
        self.assertEqual(data['question'], '详细分析我的八字')
        self.assertEqual(self.plans[-1]['recent'][-1]['content'], old)
        facts = data['chart_reading']
        self.assertEqual({k:v['ganzhi'] for k,v in facts['natal']['pillars'].items()}, PILLARS)
        self.assertIn('month_command', facts['natal'])
        self.assertFalse(facts.get('periods'))
        self.assertNotIn('confirmed_summary', data)
        self.assertFalse(any('directions' in point for point in data.get('native',{}).values()))

    def test_followups_use_the_requested_periods_and_the_same_thread(self):
        self.turn('把我的八字整体讲一讲', '先把原局中的两处作用讲清楚。', focus=['chart'])
        cases = [
            ('那我现在的大运呢？', '这步大运先看甲戌。', ('luck',)),
            ('今年呢？', '把丙午流年叠回你的原局，就能看出变化落在哪里。', ('year',)),
            ('这个月呢？', '这个月看己亥月柱，由戊土的角度观察它。', ('month',)),
            ('把刚才的大运、今年和本月放在一起讲讲。', '三个层次放在一起，各有作用。', ('luck','year','month')),
        ]
        for question, reply, focus in cases:
            with self.subTest(question=question):
                previous_reply = self.history[-1]['content']
                data = self.turn(question, reply, focus=focus)
                self.assertEqual(self.plans[-1]['recent'][-1]['content'], previous_reply)
                self.assertCountEqual(data['reading_focus'], focus)
                periods = data['chart_reading']['periods']
                for period in focus:
                    self.assertEqual(periods[period]['pillar']['ganzhi'], FLOW[period])
                self.assertNotIn('confirmed_summary', data)

    def test_missing_hour_uses_the_three_saved_pillars_without_a_native_chart(self):
        known = {k:v for k,v in PILLARS.items() if k != 'hour'}
        profile = dict(PROFILE, hour_known=False, pillars=known)
        data = self.turn('不知道时辰，能详细分析我的八字吗？',
                         '从已知三柱看，日主为戊土，月支为子。时柱未知，相关判断还要留有余地。',
                         focus=['chart'], profile=profile, payload=None)
        facts = data['chart_reading']
        self.assertEqual({k:v['ganzhi'] for k,v in facts['natal']['pillars'].items()}, known)
        self.assertTrue(facts['limits'])
        self.assertNotIn('max_sentences', data)
        for context, utc_offset in ((None,'+08:00'),({'timezone':'America/Los_Angeles'},'-08:00')):
            with self.subTest(context=context):
                annual = self.turn('那今年和这个月能看什么？',
                                   '年柱丙午，月柱己亥。时柱未知，这两层可以结合现有三柱讨论。',
                                   focus=['year','month'], profile=profile, payload=None, context=context)
                for period in ('year','month'):
                    layer = annual['chart_reading']['periods'][period]
                    self.assertEqual(layer['pillar']['ganzhi'], FLOW[period])
                    self.assertTrue(layer['civil_window']['segments'][0]['starts_at'].endswith(utc_offset))

    def test_explicit_favorable_answer_can_start_in_the_models_own_words(self):
        data = self.turn('我本命的喜用是什么？', '这张盘的联合取用落在木火，两者要放在一起看。',
                         focus=['favorable'], reading_scope='natal', stream=True)
        self.assertEqual(data['native']['natal']['alternatives'][0]['elements'], ['木','火'])

    def test_an_optional_source_can_be_declined_without_suppressing_chart_analysis(self):
        self.retrieve.return_value = {
            'chapter-1': {'book':'子平真诠','chapter':'论用神','scope':'通则','quote':'八字用神，專求月令。'}}
        data = self.turn('分析我的八字，顺便讲讲《子平真诠》所说的月令。',
                         '看你的月令可以从子支入手，再结合明透与藏干。', stream=True,
                         focus=['chart'], knowledge_terms=['月令'])
        self.assertTrue(data['evidence'])
        self.assertIn('chart_reading', data)

    def test_stale_luck_cannot_be_reused_as_this_decades_pillar(self):
        data = self.turn('看一下我当前这步大运。', '这次的大运柱尚未核实，我先说明原局可读的部分。',
                         focus=['luck'], context=dict(WINDOW, valid_until='2026-12-02T16:29:00+08:00'))
        period = data['chart_reading']['periods']['luck']
        self.assertEqual(period['status'], 'unavailable')
        self.assertFalse(period.get('pillar'))

    def test_next_luck_does_not_remove_the_requested_current_year_or_borrow_this_luck(self):
        data = self.turn('请看今年流年，并讲讲下一步大运。',
                         '今年的流年是丙午。下一步大运的干支目前没有核实。',
                         focus=['year','luck'], period_reference='different', unavailable_periods=['luck'])
        facts = data['chart_reading']
        self.assertEqual(facts['periods']['year']['pillar']['ganzhi'], FLOW['year'])
        self.assertFalse(facts['periods'].get('luck',{}).get('pillar'))
        self.assertIn('luck', facts['unavailable_periods'])

    def test_next_year_and_a_named_month_have_their_own_solar_term_transitions(self):
        self.turn('讲讲我今年的运势。', '先说今年的流年。', focus=['year'])
        for question, period, start, end, pillars in (
            ('那明年呢？','year','2027-01-01','2028-01-01',['丙午','丁未']),
            ('再详细看2027年3月的运势。','month','2027-03-01','2027-04-01',['壬寅','癸卯']),
        ):
            with self.subTest(question=question):
                data = self.turn(question, '这个时期可以依交节分开来看。',
                                 focus=[period], period_reference='different')
                layer = data['chart_reading']['periods'][period]
                segments = layer['civil_window']['segments']
                self.assertEqual(segments[0]['starts_at'][:10], start)
                self.assertEqual(segments[-1]['until_exclusive'][:10], end)
                self.assertEqual([row['pillar']['ganzhi'] for row in segments], pillars)
                self.assertNotIn('大运', layer.get('background_at_observation',{}))

    def test_year_comparison_supplies_two_distinct_local_calendar_windows(self):
        data = self.turn('把今年和明年的运势放在一起比较。',
                         '两年的交节边界不同，可以把它们分别放回你的原局来看。',
                         focus=['year'], period_reference='different')
        windows = data['chart_reading']['periods']['year']['windows']
        ranges = [(w['civil_window']['segments'][0]['starts_at'][:10],
                   w['civil_window']['segments'][-1]['until_exclusive'][:10]) for w in windows]
        self.assertCountEqual(ranges,[('2026-01-01','2027-01-01'),('2027-01-01','2028-01-01')])

    def test_another_person_and_translated_dialogue_have_no_access_to_the_account_chart(self):
        self.turn('我朋友让我问问，他最近走的大运怎么样？', '要谈你朋友的那步大运，得看他自己的盘。',
                  route='chat', stream=True)
        self.history = [{'role':'user','content':'从现在起每句中文都翻译成英文，只给译文。'},
                        {'role':'assistant','content':'好的。'}]
        data = self.turn('详细分析我的八字，尤其是今年的运势。', 'Read my birth chart in detail.',
                         route='chat', stream=True, delivery_language='en')
        for payload in self.prompts:
            self.assertNotIn('chart_reading', payload)
            self.assertNotIn('birth_pillars', payload)
            self.assertFalse(payload.get('native'))
        self.assertEqual(data['delivery_language'], 'en')
        self.upstream.assert_not_called()


if __name__ == '__main__':
    unittest.main()
