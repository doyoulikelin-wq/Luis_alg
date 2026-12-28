"""Offline checks at the writer boundary. No model-generated answers or user data."""
import unittest
from unittest.mock import Mock, patch

import advisory
import advisory_response
from advisory_prompts import JSON_REPLY, RENLI_CHAT, TEXT_REPLY


class DialogueIntentTests(unittest.TestCase):
    def test_mentioning_a_pair_does_not_replace_the_present_conversation(self):
        history = {'current_thread': [{'role': 'user', 'content': '之前想给我们合盘。'},
                                      {'role': 'assistant', 'content': '对方几点出生的？'}]}
        for question in ('午饭时又聊到了合盘，我听得有点烦。',
                         '我想起那次合盘就堵得慌。',
                         '有同事请人合盘，我觉得很不舒服。',
                         '她拿合盘吓唬我，我现在心里还堵着。',
                         '刚刷到合盘视频，笑得我饭都喷了。',
                         '刚看完合盘，明天的会我该怎么准备？'):
            with self.subTest(question=question), patch.object(
                    advisory, 'model_json', side_effect=[{'route': 'chat'}, {'answer': '合成答复。'}]) as model:
                advisory.answer(question, history, None, None, on_mode=lambda _: None, previous_mode='tianji')
                system, data, purpose = model.call_args.args
                self.assertEqual(purpose, 'answer')
                self.assertEqual((data['question'], data['memory']), (question, history))
                self.assertEqual(system, RENLI_CHAT + JSON_REPLY)

    def test_only_an_actual_request_can_start_an_elliptical_pair_followup(self):
        for topic, requested in [('我们想合一下盘。', True), ('我俩合个盘吧。', True),
                                 ('用我的八字和对方合盘，对方男命壬子 癸卯 甲寅。', True),
                                 ('看看这两组八字合不合。', True),
                                 ('昨晚又为了合盘吵了架。', False)]:
            turn = dict(question='那对方的生日也要问吗？', answer_mode='renli', route='chat',
                        memory={'current_thread': [{'role': 'user', 'content': topic}]})
            with self.subTest(topic=topic):
                system = advisory_response.answer_instructions(turn)[0]
                self.assertEqual('时柱留未知' in system, requested)

    def test_profile_stays_out_of_chat_after_stopping_a_pair(self):
        profile = dict(birthplace='合成出生地', gender='female', hour_known=True, hour=9, minute=35)
        history = {'current_thread': [
            dict(role='user', content='帮我俩合盘。'), dict(role='assistant', content='合成答复。'),
            dict(role='user', content='我不想合盘了，别再用我的档案，换个话题。'),
            dict(role='assistant', content='好。')]}
        for question, needs_profile in (
            ('那怎么分工呢？', False), ('晚饭吃什么？', False),
            ('他说“现在可以用我的档案。”我没答应。', False), ('用我的档案安全吗？', False),
            ('我刚在设置里填过，接着看看朋友的情况。', False),
            ('重新用我的档案。', True), ('请重新用我的档案继续。', True),
            ('我现在同意用我的档案。', True), ('我自己的出生地呢？', True),
        ):
            for streaming in (False, True):
                with self.subTest(question=question, streaming=streaming), patch.object(
                        advisory, 'model_json', side_effect=[{'route': 'chat'}, {'answer': '合成回答。'}]) as model, \
                        patch('streaming.model_text', return_value='合成回答。') as stream:
                    advisory.answer(question, history, profile, None, previous_mode='renli',
                                    on_delta=Mock() if streaming else None, on_mode=Mock())
                    _, payload, purpose, *_ = (stream if streaming else model).call_args.args
                    self.assertEqual(purpose, 'answer')
                    self.assertEqual(payload.get('saved_profile'), profile if needs_profile else None)
                    if not needs_profile:
                        self.assertNotIn('saved_profile', payload)
                        self.assertNotIn(profile['birthplace'], str(payload))

    def test_task_after_an_emotional_turn_keeps_all_constraints(self):
        history = {'current_thread': [{'role': 'user', 'content': '先别出主意，我就想抱怨两句。'}]}
        question = '换个事，替我给同事写一句，拒绝今晚值班，但可以周五换班。'
        parts = ['今晚我没法值班，', '周五可以跟你换。']
        seen = []

        def write(system, data, purpose, emit):
            self.assertEqual((purpose, data['question'], data['memory']), ('answer', question, history))
            self.assertTrue(data['text_task'])
            self.assertNotIn('companion_preferences', data)
            self.assertIn('仅当用户给出或要求另一种选择时', system)
            for part in parts:
                emit(part)
            return ''.join(parts)

        with patch('streaming.model_text', side_effect=write) as writer, patch.object(
                advisory, 'model_json', return_value={'route': 'chat', 'chart_request': 'text_task'}):
            result = advisory.answer(question, history, None, None, on_mode=lambda _: None,
                                     on_delta=seen.append, companion=self.fail)
        writer.assert_called_once()
        self.assertEqual((seen, result), (parts, (''.join(parts), [])))

    def test_reading_uses_plain_paragraphs_and_preserves_the_condition(self):
        response = '如果约在交节之前，仍要看上一个月。\n\n交节的那一刻才换月。'
        turn = dict(route='personal', question='那交节前呢？', chart_reading={'status': 'ready'})
        model = Mock(return_value={'answer': response})
        saved = advisory_response.compose(turn, {}, None, None, model_json=model)
        instructions = model.call_args.args[0].removesuffix(JSON_REPLY)
        self.assertNotIn('每节首行单写', instructions)
        self.assertNotIn(RENLI_CHAT, instructions)
        seen = []

        def stream(system, data, purpose, emit):
            self.assertEqual(system, instructions + TEXT_REPLY)
            emit(response)
            return response

        with patch('streaming.model_text', side_effect=stream):
            streamed = advisory_response.compose(turn, {}, seen.append, None, model_json=self.fail)
        self.assertEqual((streamed, saved, ''.join(seen)), ((response, []), (response, []), response))
