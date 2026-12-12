"""Exercise the chat writer's flow evidence with the public synthetic GX example."""
import unittest
from unittest.mock import patch

import advisory
import streaming
from test_gx_sync import AT, FLOW, PILLARS, PROFILE, WINDOW, ObservationClock, response, sample


TODAY = '我今日运势怎么样'
CORRECTION = "为什么只有本命四柱'是我信息不够完善么"


class DailyFlowDialogueTests(unittest.TestCase):
    def setUp(self):
        self.routing = {'route': 'personal', 'reading_focus': ['year']}
        self.history = []
        self.payloads = []
        self.enterContext(patch.object(advisory, 'datetime', ObservationClock))
        self.enterContext(patch.object(advisory, 'private_file', return_value='fixture'))
        self.gateway = self.enterContext(patch.object(advisory, 'remote', return_value=response()))
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.model_json))
        self.enterContext(patch.object(streaming, 'model_text', side_effect=self.model_stream))
        self.enterContext(patch.object(advisory.classics_search, 'retrieve', return_value={}))
        self.enterContext(patch.object(advisory.classics_search, 'database_available', return_value=True))

    def model_json(self, system, payload, purpose):
        if purpose == 'routing':
            return self.routing.copy()
        return {'answer': self.read_evidence(payload), 'source_ids': []}

    def model_stream(self, system, payload, purpose, emit):
        text = self.read_evidence(payload)
        emit(text)
        return text

    def read_evidence(self, payload):
        self.payloads.append(payload)
        periods = payload.get('chart_reading', {}).get('periods', {})
        day = periods.get('day', {}).get('pillar', {}).get('ganzhi')
        return f'本轮核对的流日为{day}。' if day else '本轮没有给出已核对的流日。'

    def turn(self, question, *, profile=PROFILE, window=WINDOW, stream=False):
        chunks = []
        answer, _ = advisory.answer(question, {'current_thread': self.history.copy()},
                                    profile, sample(), observation_context=window,
                                    on_delta=chunks.append if stream else None)
        if stream:
            self.assertEqual(''.join(chunks), answer)
        return answer

    def assert_current_day(self, answer):
        self.assertEqual(answer, '本轮核对的流日为庚戌。')
        payload = self.payloads[-1]
        self.assertEqual(payload['route'], 'personal')
        facts = payload['chart_reading']
        day = facts['periods']['day']
        self.assertEqual(day['status'], 'ready')
        self.assertEqual(day['pillar']['ganzhi'], FLOW['day'])
        self.assertEqual(facts['observation']['at'], AT)
        self.assertEqual(facts['observation']['pillars'], FLOW)

    def test_today_reading_overrides_year_only_or_chat_classification(self):
        for route in ('personal', 'chat'):
            with self.subTest(route=route):
                self.routing['route'] = route
                self.assert_current_day(self.turn(TODAY, stream=True))

    def test_challenged_limitation_rechecks_this_turns_observation(self):
        self.history = [
            {'role': 'user', 'content': TODAY},
            {'role': 'assistant', 'content': '我只看得到本命四柱和流年，没有流日流时。'},
        ]
        self.routing = {'route': 'chat'}
        self.assert_current_day(self.turn(CORRECTION))
        self.gateway.assert_called()

    def test_repeated_day_pillar_questions_check_new_sample_despite_old_denials(self):
        self.history = [
            {'role': 'user', 'content': TODAY, 'at': AT},
            {'role': 'assistant', 'content': '只能读出流年，没有今日流日。', 'at': AT},
            {'role': 'user', 'content': CORRECTION, 'at': AT},
            {'role': 'assistant', 'content': '这里只有本命四柱，暂时无法排出今日干支。', 'at': AT},
        ]
        turns = [
            ('但是本日运势不行是么', 'chat', '对，这一轮只有本命四柱。'),
            ('你今日干支排不出来对么', 'chat', '我没有取得今天的日干支。'),
            ('可是你知道今天的日期，但是不知道干支是为什么', 'theory', '日期和干支不同，我无法换算。'),
            ('那你如何才能排出日干支呢', 'theory', '需要先查万年历。'),
        ]
        for question, route, old_answer in turns:
            with self.subTest(question=question):
                self.routing = {'route': route, 'chart_request': 'none', 'reading_focus': []}
                self.assert_current_day(self.turn(question))
            # At rollout, each of these turns could resume after the old server's mistaken reply.
            self.history.extend([{'role': 'user', 'content': question, 'at': AT},
                                 {'role': 'assistant', 'content': old_answer, 'at': AT}])

    def test_method_translation_and_another_person_do_not_use_the_account_chart(self):
        prior_daily = [{'role': 'user', 'content': TODAY, 'at': AT},
                       {'role': 'assistant', 'content': '我没有拿到流日。', 'at': AT}]
        cases = [
            ('日干支如何计算', [], {'route': 'theory'}, 'theory'),
            ('把“你今日干支排不出来对么”翻译成英语', prior_daily,
             {'route': 'chat', 'delivery_language': 'en'}, 'chat'),
            ('换成我朋友的盘看，他今天运势怎么样？', prior_daily,
             {'route': 'personal', 'chart_request': 'other'}, 'chat'),
        ]
        for question, history, plan, expected_route in cases:
            with self.subTest(question=question):
                self.history, self.routing = history, plan
                self.turn(question)
                payload = self.payloads[-1]
                self.assertEqual(payload['route'], expected_route)
                self.assertFalse(payload.get('native'))
                self.assertNotIn('chart_reading', payload)
                self.assertNotIn('birth_pillars', payload)
                self.assertNotIn('saved_profile', payload)
                self.gateway.assert_not_called()

    def test_current_hour_has_the_checked_hour_pillar(self):
        self.turn('按我的盘看看此刻这个时辰的运势')
        hour = self.payloads[-1]['chart_reading']['periods']['hour']
        self.assertEqual(hour['status'], 'ready')
        self.assertEqual(hour['pillar']['ganzhi'], FLOW['hour'])

    def test_other_days_do_not_borrow_today_or_this_hour(self):
        for question in ('我明天的运势怎么样？', '我昨天这个时辰的运势怎么样？',
                         '帮我看2027年3月8日的流日和流时。'):
            with self.subTest(question=question):
                self.routing = {'route': 'personal', 'chart_request': 'self',
                                'reading_focus': ['day', 'hour']}
                self.turn(question)
                facts = self.payloads[-1].get('chart_reading', {})
                self.assertFalse(facts.get('observation'))
                for layer in ('day', 'hour'):
                    period = facts.get('periods', {}).get(layer, {})
                    self.assertNotEqual(period.get('pillar', {}).get('ganzhi'), FLOW[layer])

    def test_challenging_a_tomorrow_reading_still_means_tomorrow(self):
        self.history = [
            {'role': 'user', 'content': '我明日运势怎么样'},
            {'role': 'assistant', 'content': '我只有你的本命四柱，没有明天的流日。'},
        ]
        self.routing = {'route': 'chat'}
        self.turn(CORRECTION)
        facts = self.payloads[-1].get('chart_reading', {})
        self.assertFalse(facts.get('observation'))
        day = facts.get('periods', {}).get('day', {})
        self.assertNotEqual(day.get('pillar', {}).get('ganzhi'), FLOW['day'])

    def test_next_day_correction_keeps_the_original_local_date(self):
        self.history = [
            {'role': 'user', 'content': TODAY, 'at': '2026-12-01T08:30:00Z'},
            {'role': 'assistant', 'content': '只有本命四柱，没有当天流日。', 'at': '2026-12-01T08:30:05Z'},
        ]
        self.routing = {'route': 'chat'}
        self.turn(CORRECTION)
        payload = self.payloads[-1]
        self.assertEqual(payload['route'], 'personal')
        facts = payload['chart_reading']
        self.assertFalse(facts.get('observation'))
        self.assertNotEqual(facts['periods'].get('day', {}).get('pillar', {}).get('ganzhi'), FLOW['day'])

    def test_today_with_next_hour_keeps_day_without_loaning_current_hour(self):
        self.routing = {'route': 'personal', 'reading_focus': ['day', 'hour'], 'period_reference': 'active'}
        self.turn('看看我今天的流日和下个时辰的流时。')
        facts = self.payloads[-1]['chart_reading']
        self.assertEqual(facts['periods']['day']['pillar']['ganzhi'], FLOW['day'])
        self.assertFalse(facts.get('observation'))
        self.assertNotEqual(facts['periods'].get('hour', {}).get('pillar', {}).get('ganzhi'), FLOW['hour'])

    def test_unknown_birth_hour_or_expired_sample_is_not_verified(self):
        unknown = dict(PROFILE, hour_known=False,
                       pillars={key: value for key, value in PILLARS.items() if key != 'hour'})
        expired = dict(WINDOW, valid_until='2026-12-02T16:29:00+08:00')
        for profile, window in ((unknown, WINDOW), (PROFILE, expired)):
            with self.subTest(known=profile['hour_known']):
                self.turn('看看我今日的流日和当前流时', profile=profile, window=window)
                facts = self.payloads[-1].get('chart_reading', {})
                self.assertFalse(facts.get('observation'))
                for layer in ('day', 'hour'):
                    self.assertNotEqual(facts.get('periods', {}).get(layer, {}).get('status'), 'ready')

    def test_natal_day_and_birth_time_do_not_trigger_a_flow_reading(self):
        for question, field in (('我的日主是什么？', 'day_master'), ('我出生时的日柱是什么？', 'pillars'),
                                ('我的出生时辰是几点？', 'time')):
            with self.subTest(question=question):
                self.routing = {'route': 'profile', 'fields': [field]}
                self.assertTrue(self.turn(question))
                self.gateway.assert_not_called()
                self.assertFalse(self.payloads)

    def test_calendar_day_query_does_not_require_a_saved_birth_chart(self):
        self.routing = {'route': 'chat'}
        self.turn('你今日干支排不出来对么', profile=None)
        payload = self.payloads[-1]
        self.assertEqual(payload['calendar_now']['day'], FLOW['day'])
        self.assertEqual(payload['calendar_now']['timezone'], WINDOW['timezone'])
        self.assertFalse(payload['chart_reading']['natal'])
        self.gateway.assert_not_called()


if __name__ == '__main__':
    unittest.main()
