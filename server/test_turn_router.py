"""Offline App integration checks for overlapping intents and interrupted retries."""
import unittest
from unittest.mock import patch

import shape_knowledge
import storage
import test_ripple_chat as home
import test_shape_chat as orbit
from test_chat_images import BLACK


class TurnRouterTests(unittest.TestCase):
    def test_feng_shui_redirect_to_mechanism_keeps_legacy_orbit_version(self):
        fixture = orbit.ShapeChatTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.send('从现在起，每句中文都翻成英文字幕。')
        fixture.advice.return_value = (shape_knowledge.MechanismRequest('elements'), [])
        question = '风水里的五行和命的形状里五行粒子的算法一样吗？'
        reply = fixture.send(question, shape_context=orbit.ANNUAL)
        self.assertTrue(0 < len(reply['message']['content']) <= 100)
        self.assertEqual(reply['message']['detail'], shape_knowledge.TOPICS['elements']['legacy_answer'])
        self.assertEqual(fixture.usage(), 1)

    def test_image_beats_home_and_mechanism_but_must_still_validate_attachment(self):
        fixture = home.RippleChatTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.mock_writer()
        question = '命的形状是用什么算法生成的？这个时辰为什么宜动？'
        with patch('chat_images.answer', return_value='已读图片') as image:
            with self.assertRaises(storage.Fault) as invalid:
                fixture.send(question, image_jpeg=BLACK, shape_context=home.MOVE | {'settle': True})
            self.assertEqual(invalid.exception.code, 'ripple_mismatch')
            args = dict(client='photo', image_jpeg=BLACK, shape_context=home.MOVE)
            answer = fixture.send(question, **args)
            self.assertEqual(answer['message']['content'], '已读图片')
            self.assertEqual(fixture.send(question, **args), answer)
            image.assert_called_once()
            self.assertEqual(image.call_args.args[4], home.MOVE)
        fixture.compose.assert_not_called()
        fixture.normal.assert_not_called()
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM ripple_readings').fetchone()[0], 0)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM shape_daily_usage').fetchone()[0], 0)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM messages').fetchone()[0], 2)

    def test_interrupted_implicit_attachment_retries_require_the_original_wire_shape(self):
        fixture = orbit.ShapeChatTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        question = '请解释一下复利'
        attached = {'shape_context': orbit.DAILY | {'mode': 'implicit'}}
        for client, first, different in [('a', attached, {}), ('b', {}, attached)]:
            with self.subTest(client=client):
                fixture.advice.side_effect = storage.Fault(502, 'model_stream_incomplete', '模拟断流')
                with self.assertRaises(storage.Fault) as failed:
                    fixture.send(question, client=client, **first)
                self.assertEqual(failed.exception.code, 'model_stream_incomplete')
                fixture.advice.side_effect = None
                with self.assertRaises(storage.Fault) as conflict:
                    fixture.send(question, client=client, **different)
                self.assertEqual(conflict.exception.code, 'id_conflict')
                reply = fixture.send(question, client=client, **first)
                self.assertEqual(reply['message']['content'], '普通咨询')
                self.assertEqual(fixture.send(question, client=client, **first), reply)
        self.assertEqual(fixture.advice.call_count, 4)
