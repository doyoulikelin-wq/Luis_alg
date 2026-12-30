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
import streaming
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
        self.enterContext(patch.object(streaming, 'PROVIDER', 'openai'))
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

    def test_verified_opening_stream_usage_and_replay(self):
        def response(data):
            message = {'content':json.dumps(data), 'reasoning_content':'private thoughts'}
            return {'choices':[{'finish_reason':'stop', 'message':message}], 'usage':{'total_tokens':15}}
        self.remote.return_value = response(READING)
        stream = Mock(spec=server.TurnStream)
        result = self.send(QUESTION, stream=stream, image_jpeg=BLACK)
        self.assertEqual(self.send(QUESTION, image_jpeg=BLACK), result)
        self.remote.assert_called_once()
        first = self.remote.call_args.args[2]
        self.assertEqual((first['model'], first['reasoning_effort']), ('gpt-6.2-sol','low'))
        parts = first['messages'][1]['content']
        self.assertIn('entry', json.loads(parts[0]['text'])['rules'])
        self.assertTrue(parts[1]['image_url']['url'].endswith(BLACK))
        self.assertEqual([d['text'] for (kind,d),_ in stream.event.call_args_list if kind=='delta'], [SHORT])
        reply = result['message']
        self.assertEqual((reply['content'],reply['detail'],reply['citations']), (SHORT, DETAIL, SOURCES))
        self.assertNotIn('private thoughts', str(result))
        self.assertEqual(storage.as_message(storage.turn_messages(self.db,'c')[-1]), reply)
        meter = json.loads(self.db.execute('SELECT usage_json FROM chat_attempts').fetchone()[0])
        self.assertEqual([r['purpose'] for r in meter['calls']], ['answer'])
        self.assertEqual(meter['total_tokens'], 15)

    def test_seating_concern_and_practical_request(self):
        answer = '先看座位和门的相对位置。'
        with patch.object(advisory, 'model_json', return_value={'detail':answer, 'source_ids':[]}) as model:
            reply = self.send('最近换工位后老不顺，是座位犯冲吗？')['message']
            self.assertEqual(reply['detail'], answer)
            self.assertEqual([c.args[2] for c in model.call_args_list], ['answer'])
        for q in ('最近换工位后老不顺，座位怎么调才不反光？', '翻译“是座位犯冲吗”',
                  '我同事问是不是座位犯冲，怎么回复他？'):
            self.assertFalse(feng_shui.select(q, app=True), q)

    def test_location_report_can_answer_an_active_layout_question(self):
        report = '我换了个工位，坐下背后就是走廊。'
        def answer(system, data, purpose):
            if purpose == 'routing':
                return {'route':'feng_shui'}
            return {'detail':'座位后面有走动。'} if 'rules' in data else {'answer':'新位置坐着习惯吗？'}
        with patch.object(advisory, 'model_json', side_effect=answer):
            self.assertEqual(self.send(report)['message']['answer_mode'], 'renli')
            self.assertEqual(self.send('工位这样背对过道，是不是不太好？', 'concern')['message']['answer_mode'], 'tianji')
            self.assertEqual(self.send(report, 'details')['message']['answer_mode'], 'tianji')

    def test_direction_followup_only_continues_a_layout(self):
        question = '那我往哪边挪会好些？'
        self.assertFalse(feng_shui.select(question, app=True))
        with patch.object(advisory, 'model_json', return_value={'detail':'座位背后宜有靠。'}) as model:
            self.send('换工位后总受打扰，背后是过道。帮我看看风水。')
            reply = self.send(question, 'direction')['message']
            self.assertEqual(reply['answer_mode'], 'tianji')
            self.assertEqual([c.args[2] for c in model.call_args_list], ['answer', 'answer'])
        self.assertTrue(feng_shui.select('书桌应该朝哪个方向摆？', READING, app=True))
        for q in ('那我往哪边挪才不反光？', '只看采光，往哪边挪？', '把“往哪边挪”翻译成英语'):
            self.assertFalse(feng_shui.select(q, READING, app=True), q)

    def test_implicit_routing_and_photo_follow_up(self):
        with patch.object(advisory, 'model_json', side_effect=[
                {'route':'feng_shui'}, READING, READING]) as model:
            self.send('进屋一眼望到底，会漏财吗？')
            self.send('', 'two', image_jpeg=BLACK)
        self.assertEqual([c.args[2] for c in model.call_args_list], ['routing','answer','answer'])
        data = model.call_args_list[2].args[1]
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

    def test_declines_switch_topics_but_allow_genuine_questions(self):
        for q in ('这不是风水问题，只想问八字喜用', '我不想听风水，只按八字说我喜什么五行',
                  '别再跟我说风水了', '先不談風水，只問八字', '这跟风水无关', 'No feng-shui advice please',
                  '床头靠窗，只考虑通风', '请把“风水”两个字抄写一遍', '不用风水，镜子对着窗怎么拍照？'):
            with self.subTest(q=q):
                self.assertFalse(feng_shui.select(q, READING))
                self.assertTrue(feng_shui.excluded(q))
        for q in ('这是不是风水问题？', '不是风水问题吗？', '要不要看风水', '我不懂风水，帮我看看',
                  '風水上鏡子對著床好嗎'):
            self.assertTrue(feng_shui.select(q, READING), q)

    def test_yes_no_question_and_actual_refusal_have_different_effects(self):
        for q in ('大门朝着过道算不算门冲？', '咁樣算唔算穿堂煞？', '你会不会看风水'):
            self.assertTrue(feng_shui.select(q), q)
        self.assertFalse(feng_shui.select('能不能不讲风水？'))
        self.assertTrue(feng_shui.excluded('你会不会看风水我不管，别再说风水了'))

    def test_declined_list_and_positive_purpose(self):
        for q in ('不考虑风水和财位，床头朝东会晒吗？', '跟风水没有关系，床头朝东会太亮吗？',
                  '不讨论风水、财位和门冲'):
            self.assertTrue(feng_shui.excluded(q), q)
            self.assertFalse(feng_shui.select(q, READING), q)
            self.assertFalse(feng_shui.check_photo(q, READING), q)
        for q in ('我只想按风水看卧室的配色', '我只想从风水上看大门颜色', '不看财位，改看风水'):
            self.assertFalse(feng_shui.excluded(q), q)
            self.assertTrue(feng_shui.check_photo(q, None), q)

    def test_layout_as_background_is_not_the_final_request(self):
        for q in ('书桌背对门，开会时怎么让同事听清声音？', '室友说这里是财位，怎么清理地毯污渍？'):
            self.assertFalse(feng_shui.select(q, READING))
        self.assertTrue(feng_shui.check_photo('图上圈的地方，放镇宅摆件有讲究吗？', None))
        self.assertFalse(feng_shui.check_photo('拍了张照片，看看这是什么颜色。', None))

    def test_end_translation_then_request_analysis(self):
        for i, question in enumerate(('不用再翻译了，帮我分析一下玄关的风水。', '不翻译了，帮我看这房子的风水。',
                                      '停止翻译，帮我看看卧室风水')):
            with patch.object(advisory, 'model_json', side_effect=[
                    {'route':'chat','chart_request':'text_task'}, {'answer':'OK.'}]):
                self.send('接下来的话都帮我翻译。', 'translate'+str(i))
            with patch.object(advisory, 'model_json', side_effect=[{'detail':SHORT}]) as model:
                reply = self.send(question, 'read'+str(i))['message']
                self.assertEqual((reply['detail'],reply['answer_mode']), (SHORT,'tianji'))
                self.assertEqual([c.args[2] for c in model.call_args_list], ['answer'])
                self.assertEqual(model.call_args.args[1]['question'], question)
        self.assertFalse(feng_shui.select('帮我翻译“不要看风水”，然后解释这个句子。'))

    def test_ambiguous_return_uses_semantic_routing(self):
        for i, q in enumerate(('我不是不想听风水', '我没说不看风水，现在按风水再看看')):
            with patch.object(advisory, 'model_json', side_effect=[
                    {'route':'feng_shui'}, {'detail': SHORT}]) as model:
                self.assertEqual(self.send(q, str(i))['message']['detail'], SHORT)
                self.assertEqual(model.call_args_list[0].args[2], 'routing')

    def test_ambiguous_photo_checks_caption_before_sending_pixels(self):
        with patch.object(advisory, 'model_json', side_effect=[
                {'route':'feng_shui'}, {'detail': SHORT}, {'route':'image'}]) as model:
            with patch('chat_images.answer', return_value='这是标题。') as image:
                a = self.send('图上写着“门冲”，从风水上看要改吗？',image_jpeg=BLACK)
                b = self.send('这张换个任务，帮忙读一下右下角。','b',image_jpeg=BLACK)
            self.assertEqual(a['message']['detail'], SHORT)
            self.assertNotIn('detail', b['message'])
            image.assert_called_once()
            calls = model.call_args_list
            self.assertEqual([c.args[2] for c in calls],['routing','answer','routing'])
            self.assertNotIn('image_jpeg', calls[0].args[1])
            self.assertNotIn('image_jpeg', calls[-1].args[1])
            self.assertEqual(calls[1].args[1]['image_jpeg'], BLACK)

    def test_decline_blocks_model_reroute_and_next_photo_stays_ordinary(self):
        with patch.object(advisory, 'model_json', side_effect=[
                READING, {'route':'feng_shui'},
                {'answer':'好，我们换个话题。', 'source_ids':[]}]) as model:
            self.send(QUESTION)
            reply = self.send('别再跟我说风水了', 'stop')['message']
            self.assertNotIn('detail', reply)
            self.assertIsNone(storage.last_feng_shui(self.db, 'c'))
            self.assertEqual([c.args[2] for c in model.call_args_list], ['answer','routing','answer'])
        with patch('chat_images.answer', return_value='这张照片看不出尺寸。') as photo:
            self.send('', 'next', image_jpeg=BLACK)
            self.assertEqual(photo.call_count, 1)

    def test_photo_topic_switch_wins_over_previous_layout(self):
        with patch.object(advisory, 'model_json', side_effect=[READING]):
            self.send(QUESTION)
        with patch('chat_images.answer', return_value='缺少比例尺。') as photo:
            reply = self.send('这不是风水问题，我只是想看图里的家具尺寸', 'photo', image_jpeg=BLACK)
        photo.assert_called_once()
        self.assertEqual(reply['message']['content'], '缺少比例尺。')
        self.assertNotIn('detail', reply['message'])

    def test_declined_layout_still_uses_personal_chart_path(self):
        for i, question in enumerate(('这不是风水问题，只想问八字喜用', '我不想听风水，只按八字说我喜什么五行')):
            with patch.object(advisory, 'model_json', return_value={'route':'feng_shui'}) as model:
                reply = self.send(question, str(i))['message']
                self.assertIn('生辰资料', reply['content'])
                self.assertNotIn('detail', reply)
                self.assertEqual(model.call_count, 1)

    def test_short_answer_never_introduces_a_new_decision(self):
        for altered in ('过道窄，先装屏风。', '过道窄，先别装屏风。', SHORT + '再挂一面镜子。',
                        '没有直风才试试阳台的帘子。', '《宅经》说装屏风能发财。'):
            with self.subTest(altered=altered):
                with patch.object(advisory, 'model_json', return_value={'summary':altered}):
                    self.assertEqual(feng_shui.summarize(DETAIL), SHORT)
        with patch.object(advisory, 'model_json', return_value={'summary':'先放左边。'}):
            text = '先放左边。\n但如果挡门，就放右边。'
            self.assertEqual(feng_shui.summarize(text), '先放左边。但如果挡门，就放右边。')
            unsafe = feng_shui.summarize(text.replace('挡门','挡门'*60))
            self.assertNotIn('先放左边', unsafe)
            self.assertIn('详细推演', unsafe)

    def test_long_explanation_keeps_verdict_and_exception_without_second_request(self):
        verdict = '入户门正对阳台，不必因此就买屏风。'
        reason = ('先站在门口看看视线是不是真的贯通，也看看走廊会不会被新添的家具挤得太窄。'
                  '平时两头并不常开，光是能看见阳台，也没必要担心会漏财。')
        limit = '如果家人平时都要从这里推婴儿车或搬行李，屏风就不合适。'
        detail = verdict + reason + limit
        stream = Mock(spec=server.TurnStream)
        with patch.object(advisory, 'model_json', return_value={'detail':detail}) as model:
            reply = self.send(QUESTION, stream=stream)['message']
            self.assertEqual(self.send(QUESTION)['message'], reply)
        self.assertEqual([c.args[2] for c in model.call_args_list], ['answer'])
        self.assertEqual((reply['content'],reply['detail']), (verdict+limit, detail))
        self.assertEqual([d['text'] for (kind,d),_ in stream.event.call_args_list if kind=='delta'], [verdict+limit])
        self.assertEqual(storage.as_message(storage.turn_messages(self.db,'c')[-1]), reply)

    def test_overlong_opening_keeps_the_referent_of_the_exception(self):
        question = '鞋柜和穿衣镜怎么摆比较合风水？'
        mirror = ('穿衣镜更适合挪到卧室侧墙，既能在换衣服的时候照到全身，也能避免一开门就看到人影。'
                  '站在门外和床边分别看一眼，你就能知道这面镜子平时会映到哪些地方。'
                  '如果会照到床，就把它装在衣柜门内侧。')
        detail = '鞋柜可以先放在入户门左侧。' + mirror
        stream = Mock(spec=server.TurnStream)
        with patch.object(advisory, 'model_json', return_value={'detail':detail}) as model:
            reply = self.send(question, stream=stream)['message']
            self.assertEqual(self.send(question)['message'], reply)
            model.assert_called_once()
        self.assertEqual((reply['content'], reply['detail']), (mirror, detail))
        self.assertEqual([d['text'] for (kind,d),_ in stream.event.call_args_list if kind=='delta'], [mirror])
        self.assertEqual(storage.as_message(storage.turn_messages(self.db,'c')[-1]), reply)
        unresolved = '鞋柜可以先放在入户门左侧。' + '另一个位置' * 20 + '。如果会照到床，就把它装在衣柜门内侧。'
        self.assertIn('详细推演', feng_shui.checked_excerpt(unresolved))

    def test_new_subject_is_not_ellipsis_or_a_refusal(self):
        for question in ('接着分析我的八字', '继续说我明年的事业', '刚才说的先放一放，我想看下流年',
                         '别讲风水吧', '我想不谈风水，看看我的事业', '能不能不聊风水'):
            self.assertFalse(feng_shui.select(question, READING), question)
        for question in ('我现在装修房子，想看看风水', '风水不用罗盘也能看吗', '风水不需要看方位吗',
                         '你说的门冲具体怎么改'):
            self.assertTrue(feng_shui.select(question, READING), question)

    def test_layout_refusal_respects_chart_subject(self):
        with patch.object(advisory, 'model_json', side_effect=[
                {'route':'feng_shui'}, {'answer':'想聊什么？', 'source_ids':[]},
                {'route':'feng_shui', 'chart_request':'self'}]):
            first = self.send('不聊风水，别分析我的喜用神，想问别的事')['message']
            self.assertEqual(first['content'], '想聊什么？')
            second = self.send('不聊风水，按我的八字看下事业', 'two')['message']
            self.assertIn('生辰资料', second['content'])

    def test_wrapped_condition_is_part_of_the_verdict(self):
        with patch.object(advisory, 'model_json', return_value={'summary':'先把镜子移到左边。'}):
            text = '建议放屏风。\n\n过道窄就别放，挡路比直冲更麻烦。'
            self.assertEqual(feng_shui.summarize(text), text.replace('\n', ''))
            text = '建议放屏风。\n\n过道窄的话， 不建议放。'
            self.assertEqual(feng_shui.summarize(text), '建议放屏风。过道窄的话， 不建议放。')
            self.assertEqual(feng_shui.summarize('先不放屏风。\n\n主要是通道窄。'), '先不放屏风。')
            text = '建议放屏风。\n\n过道如果太窄，不建议放。'
            self.assertEqual(feng_shui.summarize(text), '建议放屏风。过道如果太窄，不建议放。')
            text = '建议放屏风。\n\n过道窄的话不建议放。'
            self.assertEqual(feng_shui.summarize(text), '建议放屏风。过道窄的话不建议放。')
            text = '先把镜子移到左边。\n门打不开就留在原位。\n\n通行最重要。'
            self.assertEqual(feng_shui.summarize(text), '先把镜子移到左边。门打不开就留在原位。')
            text = '先放在窗边。\n\n如果有眩光，就挪回原位。\n\n这样可以减少干扰。'
            self.assertEqual(feng_shui.summarize(text), '先放在窗边。如果有眩光，就挪回原位。')

    def test_only_checked_short_answer_is_streamed_and_saved(self):
        with patch.object(advisory, 'model_json', side_effect=[READING, {'summary':'立刻装屏风。'}]):
            stream = Mock(spec=server.TurnStream)
            reply = self.send(QUESTION, stream=stream)['message']
        self.assertEqual((reply['content'],reply['detail']), (SHORT,DETAIL))
        self.assertEqual([d['text'] for (kind,d),_ in stream.event.call_args_list if kind=='delta'], [SHORT])
        self.assertEqual(storage.as_message(storage.turn_messages(self.db,'c')[-1]), reply)

    def test_plain_summary_and_conditional_limit(self):
        for n in (50,51,99,100):
            original = '字' * (n-1) + '。'
            with patch.object(advisory, 'model_json', return_value={'summary':original}):
                self.assertEqual(feng_shui.summarize(original + '\n\n判断依据。'), original)
        with patch.object(advisory, 'model_json', return_value={'summary':'先试靠墙；仍晃眼就换。'}):
            self.assertEqual(feng_shui.summarize('先试靠墙；仍晃眼就换。'), '先试靠墙。仍晃眼就换。')

    def test_limit_and_summary_failure_never_discard_detail(self):
        for response in ({'summary':'字'*101}, {'summary':' '}, storage.Fault(502,'model_response','中断')):
            with patch.object(advisory, 'model_json', side_effect=[READING, response]) as model:
                result = feng_shui.answer(QUESTION,{})
                self.assertEqual(result,(SHORT,SOURCES,DETAIL))
                model.assert_called_once()
            unpunctuated = SHORT.rstrip('。')
            with patch.object(advisory, 'model_json', side_effect=[{'detail':unpunctuated+'\n\n判断依据。'}, response]) as model:
                short, _, detail = feng_shui.answer(QUESTION,{})
                self.assertEqual((short, detail), (unpunctuated, unpunctuated+'\n\n判断依据。'))
                self.assertEqual([c.args[2] for c in model.call_args_list], ['answer','summary'])
        with patch.object(advisory, 'model_json', side_effect=[{'detail':'字'*120}]) as model:
            short, refs, detail = feng_shui.answer('看看风水',{})
            model.assert_called_once()
            self.assertLessEqual(len(short),100)
            self.assertIn('详细推演', short)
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
        with patch.object(advisory, 'model_json', side_effect=[{'detail':' '}, READING]) as model:
            with self.assertRaises(storage.Fault):
                self.send(QUESTION)
            self.assertEqual(len(storage.turn_messages(self.db,'c')),1)
            self.assertEqual(self.send(QUESTION)['message']['detail'], DETAIL)
            self.assertEqual(model.call_count,2)
