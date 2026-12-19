"""Offline chat turns. No credentials, real photos or provider requests."""
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import closing
from unittest.mock import Mock, patch

import advisory
import feng_shui
import server
import storage
from test_chat_images import BLACK


QUESTION = '入户门正对阳台，风水上需要装屏风吗？'
SHORT = '不一定要装屏风，先看门口能否直视卧室。'
DETAIL = SHORT + '\n\n先站在门外确认视线，再看实际进出路线。遮挡时也要留出通道。'
READING = {'detail': DETAIL, 'source_ids': ['entry', 'path', 'entry', 'fabricated', 'origin']}
SOURCES = [{'book':'阳宅指南', 'chapter':'第五开门引路诀'}, {'book':'癸癸风水规则', 'chapter':'入口与通行'}]


class FengShuiTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage, 'DB', root / 'test.sqlite'))
        storage.initialize()
        self.db = self.enterContext(closing(storage.conn()))
        with self.db as con:
            con.execute("INSERT INTO accounts(id,username,password_digest) VALUES('a','a','unused')")
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('a','a','user','active')")
            con.execute("INSERT INTO sessions VALUES(?,?,?)", (storage.token_hash('test'), 'a', 4102444800))
            con.execute("INSERT INTO conversations VALUES('c','a','新对话','0','0')")
        self.enterContext(patch.object(advisory, 'private_file', return_value='unused'))
        self.remote = self.enterContext(patch.object(advisory, 'remote'))
        self.enterContext(patch('streaming.open_upstream', side_effect=AssertionError('unexpected upstream')))

    def send(self, question, key='one', stream=None, **extra):
        return server.save_turn(self.db, 'test', 'a', 'c', dict(client_id=key,content=question,**extra), stream=stream)

    def test_intent_and_ordinary_chat(self):
        for q in (QUESTION, '今天的财位在哪', '床头靠窗好吗', '坐向与阳宅', '能不能帮我看风水？',
                  '这是不是风水问题？', '我不懂风水，帮我看看', 'What is feng shui?'):
            self.assertTrue(feng_shui.select(q), q)
        for q in ('帮我翻译“风水好不好”', '不看风水，只看采光', '风水轮流转是什么意思',
                  '写一首风水诗', '高铁座位靠窗怎么买', '我对着镜子练口语有用吗', '窗户怎么清洗', '那我今天运势呢'):
            self.assertFalse(feng_shui.select(q, READING), q)
        self.assertFalse(feng_shui.select('那这张呢？'))
        self.assertTrue(feng_shui.select('那这张呢？', READING))
        self.assertTrue(feng_shui.select('门外是走廊呢？', READING))
        with patch.object(advisory, 'answer', return_value=('你好', [])):
            self.assertNotIn('detail', self.send('你好')['message'])
        self.remote.assert_not_called()

    def test_two_pass_stream_usage_and_replay(self):
        def response(data):
            message = {'content':json.dumps(data), 'reasoning_content':'private thoughts'}
            return {'choices':[{'finish_reason':'stop', 'message':message}], 'usage':{'total_tokens':15}}
        self.remote.side_effect = [response(READING), response({'summary':SHORT})]
        stream = Mock(spec=server.TurnStream)
        result = self.send(QUESTION, stream=stream, image_jpeg=BLACK)
        self.assertEqual(self.send(QUESTION, image_jpeg=BLACK), result)
        self.assertEqual(self.remote.call_count, 2)
        first, second = [call.args[2] for call in self.remote.call_args_list]
        self.assertEqual((first['thinking']['type'], second['thinking']['type']), ('enabled','disabled'))
        parts = first['messages'][1]['content']
        self.assertIn('entry', json.loads(parts[0]['text'])['rules'])
        self.assertTrue(parts[1]['image_url']['url'].endswith(BLACK))
        self.assertEqual(json.loads(second['messages'][1]['content']), {'detail':DETAIL})
        self.assertEqual([d['text'] for (kind,d),_ in stream.event.call_args_list if kind=='delta'], [SHORT])
        reply = result['message']
        self.assertEqual((reply['content'],reply['detail'],reply['citations']), (SHORT, DETAIL, SOURCES))
        self.assertNotIn('private thoughts', str(result))
        self.assertEqual(storage.as_message(storage.turn_messages(self.db,'c')[-1]), reply)
        meter = json.loads(self.db.execute('SELECT usage_json FROM chat_attempts').fetchone()[0])
        self.assertEqual([r['purpose'] for r in meter['calls']], ['answer','summary'])
        self.assertEqual(meter['total_tokens'], 30)

    def test_implicit_routing_and_photo_follow_up(self):
        with patch.object(advisory, 'model_json', side_effect=[
                {'route':'feng_shui'}, READING, {'summary':SHORT}, READING, {'summary':SHORT}]) as model:
            self.send('进屋一眼望到底，会漏财吗？')
            self.send('', 'two', image_jpeg=BLACK)
        self.assertEqual([c.args[2] for c in model.call_args_list], ['routing','answer','summary','answer','summary'])
        data = model.call_args_list[3].args[1]
        self.assertIn(DETAIL, data['current_thread'][-1]['content'])
        self.assertEqual(data['image_jpeg'], BLACK)

    def test_existing_subtitle_task_stays_with_shared_router(self):
        with patch.object(advisory, 'answer', return_value=('好。', [])):
            self.send('从现在起，每句中文都翻成英文字幕。')
        with patch.object(advisory, 'model_json', side_effect=[
                {'route':'chat','chart_request':'text_task','delivery_language':'en'},
                {'answer':'How is the feng shui?', 'source_ids':[]}]) as model:
            reply = self.send('这儿风水如何？','two')['message']
        self.assertEqual(reply['content'], 'How is the feng shui?')
        self.assertNotIn('detail', reply)
        self.assertEqual(model.call_args_list[0].args[2], 'routing')

    def test_limit_and_summary_failure_never_discard_detail(self):
        for response, expected in [({'summary':'字'*49+'。'}, '字'*49+'。'), ({'summary':'字'*51}, SHORT),
                                   ({'summary':' '}, SHORT), (storage.Fault(502,'model_response','中断'), SHORT)]:
            with patch.object(advisory, 'model_json', side_effect=[READING, response]) as model:
                result = feng_shui.answer(QUESTION,{})
                self.assertEqual(result,(expected,SOURCES,DETAIL))
                self.assertEqual(model.call_count,2)
        with patch.object(advisory, 'model_json', side_effect=[{'detail':'字'*72}, {}]):
            short, refs, detail = feng_shui.answer('看看风水',{})
            self.assertLessEqual(len(short),50)
            self.assertEqual(refs,[{'book':'癸癸风水规则','chapter':'场景核对'}])
            self.assertEqual(detail, '字'*72)

    def test_failed_analysis_is_retryable_without_half_answer(self):
        with patch.object(advisory, 'model_json', side_effect=[{'detail':' '}, READING, {'summary':SHORT}]) as model:
            with self.assertRaises(storage.Fault):
                self.send(QUESTION)
            self.assertEqual(len(storage.turn_messages(self.db,'c')),1)
            self.assertEqual(self.send(QUESTION)['message']['detail'], DETAIL)
            self.assertEqual(model.call_count,3)
