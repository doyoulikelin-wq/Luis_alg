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
SHORT = '过道窄，先别装屏风。真有直风再试试阳台的帘子。'
ENTRY = '既辨门时更辨路，内路外路须兼顾'
DETAIL = SHORT + '\n\n《阳宅指南》“' + ENTRY + '”讲的是门内外的通路。'
READING = {'detail': DETAIL, 'source_ids': ['entry', 'path', 'entry', 'fabricated', 'origin']}
SOURCES = [{'book':'阳宅指南', 'chapter':'第五开门引路诀', 'source_kind':'classic', 'quote':ENTRY},
           {'book':'癸癸风水规则', 'chapter':'入口与通行', 'source_kind':'rule'}]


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

    def test_plain_summary_and_conditional_limit(self):
        for n in (50,51,99,100):
            original = '字' * (n-1) + '。'
            with patch.object(advisory, 'model_json', return_value={'summary':original}):
                self.assertEqual(feng_shui.summarize(DETAIL), original)
        with patch.object(advisory, 'model_json', return_value={'summary':'先试靠墙；仍晃眼就换。'}):
            self.assertEqual(feng_shui.summarize(DETAIL), '先试靠墙。仍晃眼就换。')

    def test_limit_and_summary_failure_never_discard_detail(self):
        for response in ({'summary':'字'*101}, {'summary':' '}, storage.Fault(502,'model_response','中断')):
            with patch.object(advisory, 'model_json', side_effect=[READING, response]) as model:
                result = feng_shui.answer(QUESTION,{})
                self.assertEqual(result,(SHORT,SOURCES,DETAIL))
                self.assertEqual(model.call_count,2)
        with patch.object(advisory, 'model_json', side_effect=[{'detail':'字'*120}, {}]):
            short, refs, detail = feng_shui.answer('看看风水',{})
            self.assertLessEqual(len(short),100)
            self.assertIn('详细分析', short)
            self.assertEqual(refs,[{'book':'癸癸风水规则','chapter':'场景核对','source_kind':'rule'}])
            self.assertEqual(detail, '字'*120)
        with patch.object(advisory, 'model_json', return_value={}):
            self.assertEqual(feng_shui.summarize(SHORT + '字'*120), SHORT)

    def test_citations_follow_the_subject_and_point_of_use(self):
        recent = [dict(role='user',content=QUESTION),dict(role='assistant',content=DETAIL)]
        for q, expected in [
                ('选工位，背靠走廊还是靠墙？', {'seat'}),
                ('工位能看到大门，午后屏幕反光。', {'seat','desk'}),
                ('那床头呢？', {'rest'}),
                ('卧室有镜子正对床，躺下看得到自己。', {'mirror'}),
                ('卧室的窗外有路灯。', {'rest','lamp'}),
                ('门外是走廊呢？', {'path','entry'}),
                ('财位在哪？', {'bearing'}),
                ('罗盘上的二十四山如何分方位？', {'bearing','axis'}),
                ('风水一词的由来？', {'origin','burial'})]:
            with self.subTest(q=q):
                self.assertEqual(set(feng_shui.matched_rules(q,recent)), expected)
        self.assertEqual(set(feng_shui.matched_rules('下午又晃眼了。',
            [dict(role='user',content='我的工位背对走廊。')])), {'seat','desk'})

    def test_book_requires_verified_match_and_excerpt(self):
        q = '工位背靠墙，但电脑反光，选哪边？'
        rules = feng_shui.matched_rules(q,[])
        answer = '转一下屏幕再选。'
        ids = ['entry','desk','desk','seat','invented']
        for bad in ('', '《阳宅指南》“' + ENTRY + '”讲的是通路。',
                    '《长物志》“背墙必得贵人”。', '《长物志》要求一概朝东。',
                    '《阳宅指南》“古人置研俱在左，以墨光不闪眼”。'):
            with self.subTest(bad=bad):
                detail, refs = feng_shui.reviewed_answer(dict(detail=answer+bad,source_ids=ids),rules,q)
                self.assertEqual(detail,answer)
                self.assertEqual(refs,[dict(book='癸癸风水规则',chapter='座位与靠背',source_kind='rule')])
        quote = '古人置研俱在左，以墨光不闪眼'
        text = answer + '《长物志》“' + quote + '”讲的是放砚台时避开反光。'
        detail, refs = feng_shui.reviewed_answer(dict(detail=text,source_ids=ids),rules,q)
        self.assertEqual(detail,text)
        self.assertEqual([r['book'] for r in refs],['长物志','癸癸风水规则'])
        self.assertEqual(refs[0]['quote'],quote)
        # The final verified quotation can end the message without punctuation.
        last = answer + '《长物志》“' + quote + '”'
        self.assertEqual(feng_shui.reviewed_answer(dict(detail=last,source_ids=ids), rules,q), (last,refs))

    def test_mirror_does_not_use_cabinet_as_entrance_or_treat_app_rule_as_book(self):
        q = '衣柜镜子正对床，柜门挪不了。'
        rules = feng_shui.matched_rules(q,[])
        self.assertEqual(set(rules),{'mirror'})
        self.assertNotIn('book',rules['mirror'])
        # The entire invented self-quotation must go, including a second sentence
        # inside the closing punctuation.
        text = '先拿布遮一晚。按《癸癸风水规则》“第一句。第二句。”请遵循。睡得更踏实才考虑装帘。'
        detail, refs = feng_shui.reviewed_answer(dict(detail=text,source_ids=['mirror','entry']),rules,q)
        self.assertEqual(detail,'先拿布遮一晚。睡得更踏实才考虑装帘。')
        self.assertEqual(refs,[dict(book='癸癸风水规则',chapter='镜面与床位',source_kind='rule')])

    def test_failed_analysis_is_retryable_without_half_answer(self):
        with patch.object(advisory, 'model_json', side_effect=[{'detail':' '}, READING, {'summary':SHORT}]) as model:
            with self.assertRaises(storage.Fault):
                self.send(QUESTION)
            self.assertEqual(len(storage.turn_messages(self.db,'c')),1)
            self.assertEqual(self.send(QUESTION)['message']['detail'], DETAIL)
            self.assertEqual(model.call_count,3)
