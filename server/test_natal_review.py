"""Production checks on a public synthetic GX example, with fixed writer drafts."""
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import advisory
import streaming
from test_gx_sync import PROFILE, WINDOW, ObservationClock, sample


class NatalReviewTests(unittest.TestCase):
    def chart_input(self, question, prior):
        thread = [dict(role='user', content='我的本命盘呢？'), dict(role='assistant', content=prior)]
        with patch.object(advisory, 'model_json', return_value={'answer': prior}) as writer:
            advisory.chart_answer(question, {'current_thread': thread}, PROFILE, sample(), WINDOW, [], {}, [], None,
                                  recent=thread, report={'current': True},
                                  clock=ObservationClock.now(ZoneInfo('Asia/Shanghai')), calendar_now={})
        return writer.call_args.args[1]

    def compare(self, data, draft, expected):
        visible = []

        def write(system, payload, purpose, emit):
            for i, char in enumerate(draft):
                emit(char)
                if i == draft.find('。') and '“' not in draft:
                    self.assertTrue(visible, 'first complete sentence must already be visible')
            return draft

        with patch.object(streaming, 'model_text', side_effect=write), \
             patch.object(advisory, 'model_json', return_value={'answer': draft}):
            streamed, _ = advisory.compose(data, {}, visible.append)
            saved, _ = advisory.compose(data, {}, None)
        self.assertEqual(''.join(visible), expected)
        self.assertEqual(streamed, saved)
        self.assertEqual(saved, expected)

    def test_verified_prior_does_not_need_an_apology_or_claim_of_missing_data(self):
        data = self.chart_input('帮我再核对一下我的时柱。', '你的时柱是戊午。')
        self.compare(data, '抱歉，之前算错了。你的时柱是戊午。', '核对过了，和上一答一致。你的时柱是戊午。')
        self.compare(data, '我暂时无法确认你的时柱。', '你的时柱是戊午。')
        self.compare(data, '按这张盘，时柱不变。', '按这张盘，时柱不变。')
        day = self.chart_input('请核实我的日主。', '你的日主是戊土。')
        self.compare(day, '你说得对，我刚才说错了。你的日主是乙木。', '核对过了，和上一答一致。本命日主为戊。')

    def test_actual_error_and_non_assertions_are_kept(self):
        raw = '我刚才说错了。你的时柱是戊午。'
        data = self.chart_input('核实我的时柱。', '你的时柱是癸未。')
        self.compare(data, raw, raw)
        data = self.chart_input('核实我的时柱。', '你的时柱是戊午。')
        for question in ('只复述我的时柱。', '核实妹妹的时柱。', '假如时柱是午时呢？', '核实我的时柱和月柱。'):
            self.compare(dict(data, question=question), raw, raw)
        for text in ('“我刚才说错了。”是他的原话。', '如果我刚才说错了，就再看一次。', '我刚才说错了，漏了另一种情况。'):
            self.compare(data, text, text)
        self.compare(data, '  “我刚才说错了。”是他的原话。', '“我刚才说错了。”是他的原话。')
        self.compare(dict(data, memory={}), raw, raw)
        self.compare(dict(data, text_task=True), raw, raw)
        for chart in (dict(data['chart_reading'], status='pending'), {'status': 'ready', 'periods': {}}):
            self.compare(dict(data, chart_reading=chart), raw, raw)
