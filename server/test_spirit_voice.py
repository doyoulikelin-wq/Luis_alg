"""Exercise the App endpoint with synthetic messages and loopback model responses."""
import json
import unittest

import advisory_prompts
import storage
import streaming
import test_model_failover as loop


class SpiritVoiceTests(unittest.TestCase):
    def setUp(self):
        self.app = loop.AppTakeoverTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()

    def messages(self, i=-1):
        return self.app.calls[i][2]['messages']

    def test_only_integer_indices_and_no_free_form_identity(self):
        app = self.app
        for bad in (-1, 10, True, False, 1.0, None, '安如', [0], {'name': '任意名称'}):
            with self.subTest(bad=bad):
                error = app.request(stream=False, spirit_index=bad)['error']
                self.assertEqual(error['code'], 'invalid_spirit_index')
        self.assertFalse(app.calls)
        self.assertFalse(storage.turn_messages(app.db, app.cid))
        names = ('蓁蓁', '依依', '夭夭', '烛红', '安如', '知春', '如霜', '小星', '潮生', '癸癸')
        for i, name in enumerate(names):
            app.replies.append(loop.body({'answer': '你好！'}))
            app.request(stream=False, client=str(i), spirit_index=i, spirit_name='任意名称')
            system, user = self.messages()
            self.assertTrue(system['content'].startswith('你是' + name + '，'))
            self.assertNotIn('任意名称', system['content'])
            self.assertNotIn(advisory_prompts.SPIRITS[i][1], system['content'])
            self.assertNotIn('spirit_index', json.loads(user['content']))

    def test_sse_name_origin_json_replay_and_legacy_client(self):
        app = self.app
        question = '为什么你叫烛红？'
        reply = '我的名字在《守岁》里。你刚才说的是“癸癸”。'
        app.replies = [loop.body({'route': 'chat'}), loop.text(reply),
                       loop.body({'route': 'chat'}), loop.body({'answer': '我叫小星。'}),
                       loop.body({'answer': '你好！'})]
        visible, result = app.finish(app.request(question, spirit_index=3))
        self.assertEqual((visible, result['message']['answer_mode']), (reply, 'renli'))
        self.assertNotIn('你是烛红', self.messages(0)[0]['content'])
        self.assertIn('盘花卷烛红', self.messages()[0]['content'])
        self.assertEqual(json.loads(self.messages()[1]['content'])['question'], question)
        self.assertEqual(app.request(question, stream=False, spirit_index=3), result)
        self.assertEqual(len(app.calls), 2)
        app.request('你刚才说你叫什么？', client='next', stream=False, spirit_index=7)
        self.assertTrue(self.messages()[0]['content'].startswith('你是小星，'))
        self.assertIn(reply, self.messages()[1]['content'])
        app.request(client='legacy', stream=False)
        self.assertTrue(self.messages()[0]['content'].startswith(advisory_prompts.RENLI))

    def test_personal_summary_and_feng_shui_source(self):
        app = self.app
        app.personal()
        detail = '眼下不建议签约。\n' + loop.DETAIL
        app.replies = [loop.body(loop.PERSONAL), loop.text(detail), loop.body({'summary': '眼下不建议签约。'}),
                       loop.body({'detail': loop.OPENING + '字' * 120})]
        _, result = app.finish(app.request(loop.QUESTION, spirit_index=0))
        self.assertEqual(result['message']['answer_mode'], 'tianji')
        self.assertEqual(result['message']['detail'], detail)
        self.assertTrue(self.messages(1)[0]['content'].startswith('你是蓁蓁，'))
        self.assertTrue(self.messages(2)[0]['content'].startswith('你是蓁蓁。'))
        _, layout = app.finish(app.request(loop.LAYOUT, image_jpeg=loop.BLACK, client='layout', spirit_index=8))
        self.assertTrue(self.messages()[0]['content'].startswith('你是潮生，'))
        self.assertEqual(layout['message']['citations'][0]['book'], '癸癸风水规则')
        self.assertIn(loop.BLACK, str(self.messages()[1]['content']))

    def test_fallback_keeps_same_identity_and_quoted_text(self):
        app = self.app
        app.replies = [503, loop.text('你好！')]
        app.finish(app.request(spirit_index=7))
        app.expect('/gpt', '/ds')
        self.assertTrue(self.messages()[0]['content'].startswith('你是小星，'))
        self.assertEqual(self.messages(0), self.messages(1))

        payload = {'question': '请翻译“为什么你叫小星？”', 'delivery_language': 'en'}
        system = advisory_prompts.RENLI_CHAT + '\n材料：你是癸癸。'
        with streaming.request_scope(None) as writer:
            writer['spirit'] = advisory_prompts.SPIRITS[7]
            prompt, user = streaming.chat_request(system, payload, 'answer')['messages']
            self.assertTrue(prompt['content'].endswith('材料：你是癸癸。'))
            self.assertNotIn('嘒彼小星', prompt['content'])
            self.assertEqual(json.loads(user['content']), payload)
            self.assertEqual(streaming.chat_request(system, payload, 'routing')['messages'][0]['content'], system)
