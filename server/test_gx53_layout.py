"""Offline App routing tests using synthetic requests and the real turn store."""
import unittest
from unittest.mock import Mock, patch

import advisory
import server
import storage
import streaming
import turn_router
import test_feng_shui as layout
import test_image_chart as images


class LayoutRoutingTests(unittest.TestCase):
    def setUp(self):
        self.app = layout.FengShuiTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.route = 'chat'
        self.calls = []
        self.enterContext(patch.object(advisory, 'model_json', self.complete))
        self.enterContext(patch.object(streaming, 'model_text', self.stream))

    def complete(self, system, data, purpose):
        self.calls.append(purpose)
        if purpose == 'routing':
            self.assertNotIn('image_jpeg', data)
            return {'route': self.route}
        if 'rules' in data:
            return layout.READING
        return {'answer': '聊聊今天的事。', 'message': '图里有一把椅子。'}

    def stream(self, system, data, purpose, receive):
        self.calls.append(purpose)
        receive('先听')
        receive('你说。')
        return '先听你说。'

    def turn(self, question, expected, *, photo=False):
        self.calls.clear()
        key = str(self.app.db.execute('SELECT count(*) FROM messages').fetchone()[0])
        body = {'image_jpeg': layout.BLACK} if photo else {}
        stream = Mock(spec=server.TurnStream)
        reply = self.app.send(question, key, stream, **body)
        answer = reply['message']
        self.assertEqual(answer['answer_mode'], expected, question)
        self.assertEqual('detail' in answer, expected == 'tianji', question)
        events = [c.args for c in stream.event.call_args_list]
        deltas = [d for kind, d in events if kind == 'delta' and d['text'].strip()]
        self.assertEqual(deltas[0]['answer_mode'], expected)
        self.assertEqual([d['answer_mode'] for d in deltas if 'answer_mode' in d], [expected])
        self.assertEqual(''.join(d['text'] for d in deltas), answer['content'])
        self.assertEqual({d['answer_mode'] for _, d in events if 'answer_mode' in d}, {expected})
        self.assertEqual(self.app.send(question, key, **body), reply)
        self.assertEqual(storage.as_message(storage.turn_messages(self.app.db, 'c')[-1]), answer)
        self.assertEqual(self.calls.count('answer'), 1)
        self.assertLessEqual(self.calls.count('routing'), 1)

    def test_complaint_and_practical_purpose_end_a_reading_even_with_stale_intent(self):
        self.route = 'feng_shui'
        for question in ('我妈天天跟我讲风水，烦死了', '我妈天天跟我讲风水烦死了',
                         '我妈说“卧室风水不好”，我该怎么回？', '帮我回一句“风水不好”',
                         '普通家装，镜子对着门合适吗？', '床头靠窗能省空间吗？',
                         '不谈风水了，陪我聊聊吧。'):
            with self.subTest(question=question):
                self.turn(layout.QUESTION, 'tianji')
                self.turn(question, 'renli')
                self.assertIsNone(storage.last_feng_shui(self.app.db, 'c'))

    def test_ambiguous_mentions_reach_one_semantic_pass(self):
        for question in ('我妈天天跟我讲风水', '今天遇到一个风水师', '她说客厅风水不好',
                         '这张风水摆件的照片好看吗？', '我准备装修，沙发靠墙合适吗？',
                         '沙发靠墙合适吗？', '床头靠窗好吗？', '我想了解风水师的收费标准。',
                         '看风水要多少钱？', '他说他家风水怎么样。'):
            with self.subTest(question=question):
                self.turn(question, 'renli')
                self.assertIn('routing', self.calls)
        self.route = 'feng_shui'
        self.turn('书桌背对门好不好？', 'tianji')
        self.turn('我妈说“风水不好”，请从风水看门冲怎么化解？', 'tianji')

    def test_continue_only_latest_layout_and_respect_photo_task(self):
        self.turn('我妈天天讲风水，烦死了。不过请按风水看看我家大门。', 'tianji')
        self.turn('那门外呢？', 'tianji')
        self.turn('再详细说说。', 'tianji')
        self.turn('卧室风水如何？', 'tianji', photo=True)
        self.route = 'feng_shui'
        self.turn('帮我把图上“卧室风水”翻译成英文。', 'renli', photo=True)
        self.route = 'chat'
        self.turn('那门外呢？', 'renli')
        self.turn('我妈天天跟我讲风水烦死了', 'renli', photo=True)

    def test_number_in_a_quote_or_photo_quality_request_does_not_read_chart(self):
        app = images.ImageChartTests()
        self.addCleanup(app.doCleanups)
        app.setUp()
        app.send('分析一下这张图的命盘。', layout.BLACK)
        for q in ('帮我把“第一张他的财运呢”改成口语', '“第一张感情呢”，这句话怎么回？',
                  '第一张拍得清楚吗？', '第一张图好看吗？', '第一张怎么拍的？',
                  '第一张的内容帮我写成一条短信。'):
            with self.subTest(question=q):
                self.assertIsNone(app.select(q).image_chart)
        self.assertIsNotNone(app.select('那他的工作呢？').image_chart)

    def test_photo_copy_task_never_opens_a_chart(self):
        for question in ('给这张八字排盘配一句朋友圈。', '请根据这张八字截图帮我写一条短信。',
                         '帮我把“从八字看事业”改成口语。', '只看这张排盘的字体配色。'):
            with self.subTest(question=question):
                self.turn(question, 'renli', photo=True)

    def test_failed_layout_photo_announces_mode_once_before_text_fallback(self):
        events = []
        with patch('feng_shui.answer', side_effect=streaming.ImageUnavailable()), \
                patch.object(streaming, 'model_key', return_value=None):
            turn_router.photo_answer(turn_router.Route('feng_shui'), layout.QUESTION, {}, None,
                                     dict(image_jpeg=layout.BLACK),
                                     dict(on_mode=events.append, on_delta=events.append))
        self.assertEqual(events[0], 'tianji')
        self.assertEqual(events.count('tianji'), 1)
        self.assertTrue(events[1].startswith(turn_router.NO_VISION))

    def test_friend_three_pillars_survive_the_short_confirmation(self):
        app = images.ImageChartTests()
        self.addCleanup(app.doCleanups)
        app.setUp()
        for stream in (False, True):
            app.requests.clear()
            app.send('这是朋友的盘，帮我分析一下她的事业。', layout.BLACK, stream=stream)
            for q in ('先按三柱看。', '那她的感情呢？', '就按三柱看吧。'):
                self.assertEqual(app.send(q, stream=stream)[0], 'tianji')
                data = app.requests[-1]
                self.assertEqual(data['image_sources'], [dict(index=1, image_index=1)])
                pillars = data['chart_reading']['natal']['pillars']
                self.assertEqual([p['ganzhi'] for p in pillars.values()], images.THREE[:3])
                self.assertNotIn('壬辰', str(data))
            self.assertEqual(sum('image_jpeg' in data for data in app.requests), 1)
            self.assertIsNone(app.select('改看我自己的八字。').image_chart)
            self.assertIsNone(app.select('把“先按三柱看”翻译成英文。').image_chart)
