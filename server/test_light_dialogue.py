"""Synthetic App turns. Keep storage and dispatch real, with offline writers."""
import json
import unittest
from unittest.mock import Mock, patch

import advisory
import advisory_routing
import light_dialogue
import server
import test_feng_shui as layout
from test_chat_images import BLACK
from test_dao_context import PAIR, trial
from test_shape_chat import PROFILE


FALL = '我今天走路摔了一跤，跟我的命有没有关系？'
CHOICE = '纠结留大厂还是回老家，按我的命怎么选？'
PERSONAL = dict(route='personal', chart_request='self', reading_focus=['chart'])


class LightDialogue(unittest.TestCase):
    def setUp(self):
        self.app = layout.FengShuiTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.enterContext(patch('advisory.analyze', side_effect=AssertionError('unexpected GX')))
        self.model = self.enterContext(patch('advisory.model_json', side_effect=self.reply))
        self.route = PERSONAL

    def reply(self, system, data, purpose):
        if purpose == 'routing':
            return self.route.copy()
        self.assertEqual(purpose, 'answer')
        self.written = data
        return {'answer': '合成回答。'}

    def save(self, profile):
        with self.app.db:
            self.app.db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(profile),))

    def send(self, q, key):
        self.written = None
        return self.app.send(q, key)['message']

    def test_incident_does_not_use_a_chart_even_after_a_reading(self):
        for saved in (False, True):
            if saved:
                self.save(PROFILE)
            for i, question in enumerate((FALL, '奶茶撒了，是不是流日克我？', '打碎杯子是什么预兆？',
                                          '我右眼皮一直跳，是不是要破财？', '摔了个跟头，和我八字有关系吗？')):
                with self.subTest(saved=saved, q=question):
                    self.route = PERSONAL
                    self.assertEqual(self.send('看看我的八字', f'chart{saved}{i}')['answer_mode'], 'tianji')
                    self.route = dict(PERSONAL, reading_focus=['favorable']) if i % 2 == 0 else {'route':'chat'}
                    reply = self.send(question, f'event{saved}{i}')
                    self.assertEqual((reply['answer_mode'], reply['content']), ('renli', '合成回答。'))
                    self.assertEqual(self.written['question'], question)
                    self.assertNotIn('saved_profile', self.written)
                    self.assertNotIn('chart_reading', self.written)
                    self.assertIn('不逗趣', self.written['instruction'])

    def test_missing_birth_choice_and_explicit_chart_requests(self):
        for i, q in enumerate((CHOICE, '不知道出生时辰，按八字看我该不该转行？')):
            if i == 1:
                self.save(dict(PROFILE, hour_known=False))
            answer = self.send(q, 'choice'+str(i))
            self.assertEqual(answer['answer_mode'], 'tianji')
            self.assertIn('生辰资料', answer['content'])
            self.assertIsNone(self.written)
        self.assertEqual(self.send('最近失业很迷茫，人生怎么走？', 'choice2')['answer_mode'], 'renli')
        self.assertIn('比较', self.written['instruction'])
        self.assertNotIn('saved_profile', self.written)
        for i, q in enumerate(('我今年的事业运怎么样？', '摔了一跤，按八字看看我的喜用神。')):
            self.assertIn('生辰资料', self.send(q, 'chart'+str(i))['content'])
            self.assertIsNone(self.written)
        self.save(PROFILE)
        for i, q in enumerate((CHOICE, '刚打碎了杯子，结合我的八字分析一下事业。')):
            self.assertEqual(self.send(q, 'known'+str(i))['answer_mode'], 'tianji')
            self.assertEqual(self.written['chart_reading']['status'], 'ready')

    def test_subtitles_exit_draft_and_corrected_subject(self):
        self.save(PROFILE)
        self.route = dict(route='chat', chart_request='text_task', delivery_language='en')
        self.send('从现在起每句话翻译成英文，只发字幕。', 'start')
        self.route = PERSONAL
        for i, q in enumerate((FALL, CHOICE)):
            self.send(q, 'line'+str(i))
            self.assertTrue(self.written['text_task'])
            self.assertFalse(self.written['instruction'])
        self.send('不用翻译了，' + FALL, 'exit')
        self.assertNotIn('text_task', self.written)
        q = '说错了，摔倒的是我妹妹，不是我。别用我的档案，别开玩笑。'
        self.send(q, 'correct')
        self.assertEqual(self.written['question'], q)
        self.assertNotIn('saved_profile', self.written)
        self.send('把眼皮跳会破财的梗写成朋友圈，只要一句。', 'draft')
        self.assertTrue(self.written['text_task'])
        self.assertFalse(self.written['instruction'])

    def test_stream_and_replay(self):
        stream = Mock(spec=server.TurnStream)
        def write(system, data, purpose, emit):
            self.assertEqual(data['answer_mode'], 'renli')
            emit('摔疼了吗？')
            return '摔疼了吗？'
        with patch('streaming.model_text', side_effect=write) as writer:
            result = self.app.send(FALL, stream=stream)
            self.assertEqual(self.app.send(FALL), result)
            writer.assert_called_once()
        self.model.assert_not_called()  # An isolated mishap needs no remote classifier.
        self.assertEqual([d['text'] for (kind,d),_ in stream.event.call_args_list if kind=='delta'], ['摔疼了吗？'])

    def test_image_copy_is_not_an_interpretation(self):
        with patch('chat_images.answer', return_value='甲子') as photo:
            for i, q in enumerate(('只抄图中的四柱', '仅抄图里的八字', '麻烦把图上的干支抄一遍',
                                   '帮我看看这张图，只抄四柱', '照抄四柱，保持原顺序', '把图中四柱抄出来，不用解释')):
                reply = self.app.send(q, str(i), image_jpeg=BLACK)['message']
                self.assertEqual((reply['answer_mode'], photo.call_args.kwargs['answer_mode']), ('renli', 'renli'))
        for q in ('不要照抄图中的四柱，请解读', '先抄四柱，再分析这张命盘', '图里的正官和七杀有什么区别？'):
            self.assertFalse(advisory_routing.ordinary_request(q, photo=True), q)
        self.assertFalse(advisory_routing.ordinary_request('只抄图中的四柱'))

    def test_optional_notes_and_boundaries(self):
        for q, source in ((FALL, '定风波'), ('我打碎了碗，不吉利吗？', '后汉书'), ('左眼皮跳能预示发财吗？', '荀子')):
            note = light_dialogue.lore(q)
            self.assertEqual(set(note), {'title', 'body', 'source'})
            self.assertIn(source, note['source'])
        for q in (CHOICE, '不小心打碎杯子怎么收拾？', '摔了一跤受伤了，是不是命不好？', '打碎碗会倒霉吗，十字内回答',
                  '右眼跳灾？我很怕', '打碎杯子会倒霉吗？只说一句', '帮我翻译'+FALL,
                  '眼皮跳要破财吗？不要讲故事', '摔了一跤，结合我的八字看流年。'):
            self.assertIsNone(light_dialogue.lore(q), q)
        self.assertFalse(light_dialogue.life_choice('按合盘看我们该结婚还是分手？'))
        self.assertFalse(light_dialogue.life_choice('我哪一年适合结婚？'))
        self.assertIsNone(light_dialogue.incident('刚摔倒，先不说了。正官和七杀有什么区别？'))

    def test_pair_signals_delivery_before_its_unchanged_opening(self):
        events, held = [], []
        def begin(*, pair):
            events.append(pair)
            return held.append
        def write(system, data, purpose, emit):
            self.assertEqual(held, [data['pair_reading']['day_comparison'] + '\n\n'])
            emit('合盘正文。')
            return '合盘正文。'
        with patch('dao_compute.pair', side_effect=trial), patch('streaming.model_text', side_effect=write):
            text, _ = advisory.answer(PAIR, {}, None, None, on_reading=begin, on_mode=events.append,
                                      on_progress=Mock(), on_delta=self.fail)
        self.assertEqual(events, ['tianji', True])
        self.assertEqual(text, ''.join(held))
        self.assertTrue(text.endswith('\n\n合盘正文。'))
