"""Offline synthetic turns. No image transport, model key or account data."""
import json
import sqlite3
import unittest
from unittest.mock import patch

import advisory
import dao_compute
import identity
import image_chart
import server
import storage
import streaming
import turn_router
from test_chat_images import BLACK, WHITE

THREE = ['庚辰', '壬午', '戊申', None]
OTHER = ['甲子', '丙寅', '癸卯', None]
SAVED = dict(pillars=dict(year='庚午', month='乙酉', day='辛亥', hour='壬辰'), hour_known=True)
SHORT = '他可以先把自己的打算讲明白，再听听对方的顾虑。'
LONG = SHORT + '\n\n' + '图上看不到时柱，这里只按已经核对的三柱说。' * 5


def chart(*items):
    return dict(image_kind='bazi_chart', charts=[dict(image_index=i, pillars=p) for i,p in items])


class ImageChartTests(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript(storage.SCHEMA)
        image_chart.initialize(db)
        db.execute("INSERT INTO accounts(id,username,password_digest) VALUES('a','a','unused')")
        for thread in ('c', 'other'):
            db.execute("INSERT INTO conversations VALUES(?,'a','新对话','0','0')", (thread,))
        self.enterContext(patch.object(streaming, 'PROVIDER', 'openai'))
        self.enterContext(patch.object(streaming, 'open_upstream', side_effect=AssertionError('offline')))
        self.enterContext(patch.object(advisory, 'private_file', side_effect=AssertionError('offline')))
        self.enterContext(patch.object(advisory, 'model_json', side_effect=AssertionError('no extra call')))
        self.enterContext(patch('dao_compute.gx', side_effect=RuntimeError('offline')))
        self.requests = []
        self.vision = chart((1, THREE))
        self.enterContext(patch.object(streaming, 'model_text', self.writer))

    def writer(self, system, data, purpose, receive):
        self.assertEqual(purpose, 'answer')
        self.requests.append(data)
        reply = self.vision if 'image_jpeg' in data else LONG
        if isinstance(reply, dict):
            reply = json.dumps(reply, ensure_ascii=False)
        for piece in (reply[:1], reply[1:13], reply[13:]):
            receive(piece)
        return reply

    def select(self, question, body=None, thread='c', shape=None):
        return turn_router.select(self.db, thread, question, SAVED, 'test', (), body or {}, shape, None,
                                  recent=storage.recent_answers(self.db, thread))

    def send(self, question, images=None, *, stream=True, profile=SAVED, reference=None):
        body = {'image_jpeg': images} if images else {}
        if reference:
            body['image_reference'] = reference
        route = self.select(question, body)
        modes, chunks = [], []
        options = dict(on_mode=modes.append, on_delta=chunks.append if stream else None, missing_birth=(),
                       lookup=lambda _: {'current_thread': []})
        def json_reply(system, data, purpose):
            self.requests.append(data)
            self.assertEqual(purpose, 'answer')
            if 'image_jpeg' in data:
                return self.vision if isinstance(self.vision, dict) else dict(message=self.vision)
            return {'answer': LONG, 'source_ids': []}
        with patch.object(advisory, 'model_json', side_effect=json_reply):
            route, text, _, detail = turn_router.generate(route, question, profile, body, options)
        self.assertEqual(''.join(chunks), '' if detail or not stream else text)
        self.assertEqual(set(modes), {modes[-1]})
        self.record(question, text, images, modes[-1], route.image_chart)
        return modes[-1],text,detail

    def record(self, question, text, images, mode, binding):
        n = str(self.db.execute('SELECT count(*) FROM messages').fetchone()[0])
        for role, content in (('user', question), ('assistant', text)):
            self.db.execute("INSERT INTO messages VALUES(?,'c',?,?,?,'[]','0')", (role+n,n,role,content))
        if images:
            storage.save_images(self.db, 'user'+n, ['digest'], [b'fixture'])
        self.db.execute('INSERT INTO answer_modes VALUES(?,?)', ('assistant'+n,mode))
        if binding:
            image_chart.save(self.db, 'assistant'+n, 'user'+n, binding)

    def test_one_read_then_more_than_six_turns_and_explicit_hour(self):
        self.assertEqual(self.send('分析一下', BLACK), ('tianji', SHORT, LONG))
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn('account_pillars', self.requests[0])
        for question in ('他感情呢', '那工作呢', '为什么这么说？', '暂不补时', '不用我的盘，只看图里的他',
                         '那他的婚姻呢', '午火到底算好算坏', '再深入', '深入分析', '再谈谈事业呢？',
                         '再说说事业呢？', '那这位朋友的事业呢？', '他今年的工作怎么样？', '那他呢？'):
            self.assertEqual(self.send(question)[0], 'tianji')
            self.assertNotIn('hour', self.requests[-1]['chart_reading']['natal']['pillars'])
        self.assertFalse(any(r['photo'] for r in storage.recent_answers(self.db, 'c')))
        self.assertEqual(sum('image_jpeg' in d for d in self.requests), 1)
        self.assertNotIn('壬辰', str(self.requests))
        self.send('时柱是癸亥')
        self.send('为什么这么说？')
        self.assertEqual(self.requests[-1]['chart_reading']['natal']['pillars']['hour']['ganzhi'], '癸亥')
        self.assertEqual(self.requests[-1]['memory']['current_thread'][0]['content'], SHORT)
        self.assertEqual(self.db.execute('SELECT count(DISTINCT source) FROM image_chart_turns').fetchone()[0], 1)
        initial = self.db.execute("SELECT charts FROM image_chart_turns WHERE answer='assistant0'").fetchone()[0]
        self.assertIsNone(json.loads(initial)[0]['pillars'][3])
        self.assertIsNone(self.select('那他的婚姻呢', thread='other').image_chart)
        self.db.execute("DELETE FROM conversations WHERE id='c'")
        self.assertEqual(self.db.execute('SELECT count(*) FROM image_chart_turns').fetchone()[0], 0)

    def test_multiple_charts_same_photo_and_separate_photos(self):
        self.vision = chart((1, THREE), (2, OTHER))
        self.assertIn('第一张还是第二张', self.send('他最近工作怎么样', [BLACK, WHITE])[1])
        self.assertNotIn('同一张图', self.send('他感情呢？')[1])
        self.requests.clear()
        self.vision = chart((1, THREE), (1, OTHER), (2, THREE))
        self.assertIn('3 份', self.send('请帮我看看这些图片。', [BLACK, WHITE])[1])
        for q in ('他感情呢','第一张','时柱是癸亥'):
            self.send(q)
        self.assertEqual(len(self.requests), 1)
        self.send('第二份')
        self.assertEqual(self.requests[-1]['image_sources'], [dict(index=2, image_index=1)])
        self.send('这是他的时柱，癸亥')
        self.assertEqual(self.requests[-1]['chart_reading']['natal']['pillars']['hour']['ganzhi'], '癸亥')
        self.send('换成第二张')
        self.assertEqual(self.requests[-1]['image_sources'], [dict(index=3, image_index=2)])
        self.assertEqual(self.requests[-1]['memory'], {})
        self.assertNotIn('hour', self.requests[-1]['chart_reading']['natal']['pillars'])

    def test_pinned_snapshot_after_change_of_source_and_correction(self):
        self.send('这是朋友的排盘，看看他的事业。', BLACK)
        first = dict(answer_id='assistant0', index=1)
        self.send('时柱是癸亥')
        corrected = dict(answer_id='assistant2', index=1)
        self.vision = chart((1, OTHER))
        self.send('这个是另一个人', WHITE)
        self.assertIsNone(self.select('那我呢？').image_chart)
        self.send('感情呢？', reference=first)
        self.send('工作呢？')
        for data in self.requests[-2:]:
            self.assertEqual(data['chart_reading']['natal']['pillars']['day']['ganzhi'], THREE[2])
            self.assertNotIn('hour', data['chart_reading']['natal']['pillars'])
            self.assertNotIn('image_jpeg', data)
            self.assertNotIn('壬辰', str(data))
        self.send('感情呢？', reference=corrected)
        self.assertEqual(self.requests[-1]['chart_reading']['natal']['pillars']['hour']['ganzhi'], '癸亥')
        self.assertEqual(sum('image_jpeg' in data for data in self.requests), 2)

    def test_ordinal_directly_before_topic_still_selects_second_chart_on_one_photo(self):
        self.vision = chart((1, THREE), (1, OTHER))
        for stream in (False, True):
            for question in ('第二份财运呢？', '看第二份事业怎么样', '第二份工作呢？', '第二份的感情呢？'):
                with self.subTest(stream=stream, question=question):
                    self.assertIn('2 份盘', self.send('分析一下', BLACK, stream=stream)[1])
                    self.send(question, stream=stream)
                    self.assertEqual(self.requests[-1]['image_sources'], [dict(index=2, image_index=1)])
                    self.assertEqual(self.requests[-1]['chart_reading']['natal']['pillars']['day']['ganzhi'], OTHER[2])
                    self.assertNotIn('壬辰', str(self.requests[-1]))
        for q in ('第二个问题，请帮我写封请假条。', '第二份工作合同怎么写？', '别看这个盘，换个话题。'):
            self.assertIsNone(self.select(q).image_chart)

    def test_bad_references_never_redirect_to_account(self):
        self.vision = chart((1, THREE), (2, OTHER))
        self.send('请看第一张', [BLACK, WHITE])
        ref = dict(answer_id='assistant0', index=2)
        for bad in (None, {}, dict(ref, index=True), dict(ref, index=0), dict(ref, image_index=1)):
            with self.assertRaises(storage.Fault):
                image_chart.reference(dict(image_reference=bad))
        for conflict in (dict(shape_context={}),dict(image_jpeg=WHITE)):
            with self.assertRaises(storage.Fault):
                image_chart.reference(dict(image_reference=ref, **conflict))
        for thread, q, value in (('other','他呢？',ref),('c','看第一张',ref),
                                 ('c','事业呢？',dict(ref,index=3)),('c','他呢？',dict(ref,answer_id='user0'))):
            with self.assertRaises(storage.Fault):
                self.select(q,dict(image_reference=value),thread=thread)
        self.send('他最近工作怎么样？', reference=ref)
        self.assertEqual(self.requests[-1]['image_sources'], [dict(index=2,image_index=2)])
        self.assertFalse(self.requests[-1]['memory'])
        self.db.execute("DELETE FROM messages WHERE id='user0'")
        with self.assertRaises(storage.Fault):
            self.select('他呢？',dict(image_reference=ref))

    def test_pinned_friend_and_explicit_exit_conflict_before_saving(self):
        self.vision = chart((1, THREE), (2, OTHER))
        self.send('先看第一张', [BLACK, WHITE])
        ref = dict(answer_id='assistant0', index=2)
        identity.initialize(self.db)
        with self.db:
            self.db.execute("UPDATE identity_accounts SET status='active' WHERE account='a'")
            self.db.execute("INSERT INTO sessions VALUES(?,?,?)", (storage.token_hash('test'), 'a', 4102444800))
        before = len(self.requests)
        for q in ('不用这张图，只看我自己的八字。','别看第二张了，改看我自己的八字。','别看这个盘，换个话题。',
                  '不看这张了，讲讲我的工作。','不看这张了，换个话题。','别再分析了，陪我聊几句。',
                  '换个话题，聊聊周末。','换个人看事业。','改看另一位，甲子 丙寅 甲子 甲子。',
                  '这次只看我自己的八字。','取消引用，看看我的事业。','请看甲子 丙寅 甲子 甲子。',
                  '不要看图了，改看这个八字：甲子 丙寅 甲子 甲子。'):
            with self.subTest(q=q):
                with self.assertRaises(storage.Fault) as caught:
                    server.save_turn(self.db, 'test', 'a', 'c', dict(client_id='pin', content=q, image_reference=ref))
                self.assertEqual((caught.exception.status, caught.exception.code), (422,'invalid_image_reference'))
                self.assertEqual(storage.turn_messages(self.db, 'c', 'pin'), [])
        self.assertEqual(len(self.requests), before)
        for q in ('只看他自己的事业。','别用我的八字，只看他的事业。','换个角度看他的事业。'):
            self.send(q, reference=ref)
            self.assertEqual(self.requests[-1]['image_sources'], [dict(index=2, image_index=2)])

    def test_malformed_or_unreadable_never_becomes_personal(self):
        for value, notice in (('{"charts":', '核对'), (chart(), '核对'), (chart((2, THREE)), '核对'),
                              (chart((1, ['甲戌', '乙未', '丙申', None])), '看清'),
                              (chart((1, ['甲丑', None, '戊申', None])), '看清')):
            self.vision = value
            self.assertNotIn('{', self.send('分析一下', BLACK)[1])
            self.assertIn(notice, self.send('他感情呢')[1])
        self.assertEqual(len(self.requests), 5)

    def test_declining_the_account_keeps_only_the_selected_friend(self):
        self.send('这是朋友的盘', BLACK)
        for question in ('别用我的八字，只看他的事业。','不用我的八字，那他今年的事业呢？',
                         '别用我的档案，再谈谈这位朋友的事业呢？'):
            self.send(question)
            self.assertEqual(self.requests[-1]['image_sources'], [dict(index=1, image_index=1)])
            self.assertNotIn('壬辰', str(self.requests[-1]))
        self.assertIsNone(self.select('别用我的八字，陪我聊聊').image_chart)

    def test_check_own_chart_is_not_a_pair(self):
        question = '帮我对照我的八字，图里排的四柱对吗？'
        with patch.object(dao_compute, 'pair') as pair:
            for stream in (False, True):
                self.vision = chart((1, THREE))
                self.assertIn('不一致', self.send(question, BLACK, stream=stream)[1])
                self.vision = chart((1, list(SAVED['pillars'].values())))
                self.assertIn('四柱与本人档案一致', self.send(question, BLACK, stream=stream)[1])
            self.assertEqual(len(self.requests), 4)
            pair.assert_not_called()

    def test_ordinary_tasks_and_lifetime(self):
        self.vision = '照片中是傍晚的海边。'
        for q in ('分析一下','请帮我看看这张图片。','只抄图中的四柱','把图中的八字翻译成英文'):
            self.assertEqual(self.send(q, BLACK), ('renli',self.vision,None))
        self.vision = chart((1, THREE))
        self.send('分析一下', BLACK)
        for q in ('那我呢','换个人看','他去跑步了','请帮我写封辞职信','用我的八字看看工作','翻译他感情呢',
                  '别再看他的命盘','别看这个盘了','换个话题，聊聊工作','第一个月试用期被辞退了，怎么办？',
                  '换个朋友看事业','那我的事业呢？','我另一个朋友的事业怎么样？'):
            self.assertIsNone(self.select(q).image_chart, q)
        self.assertIsNone(self.select('那工作呢', shape={'mode':'explicit', 'screen':'overview'}).image_chart)
        self.assertIsNone(self.select('分析一下', {'image_jpeg':WHITE}).image_chart)
        self.vision = '只抄文字。'
        self.send('只抄四柱', BLACK)
        self.assertIsNone(self.select('深入分析').image_chart)

    def test_copy_never_exposes_or_binds_an_unrequested_scan(self):
        self.vision = chart((1, THREE))
        for stream in (False, True):
            self.assertEqual(self.send('只抄图中的四柱', BLACK, stream=stream),
                             ('renli', '年柱庚辰，月柱壬午，日柱戊申，时柱未读清', None))
            self.assertIsNone(self.select('他的事业呢？').image_chart)

    def test_recognition_stays_private_before_classification(self):
        payload = json.dumps(chart((1, THREE)), ensure_ascii=False)
        for stream in (True, False):
            for reply in ('识别结果如下。\n' + payload, '~~~\n' + payload + '\n~~~'):
                self.vision = reply
                self.assertEqual(self.send('分析一下', BLACK, stream=stream), ('tianji', SHORT, LONG))
            self.vision = '识别结果如下。\n{"image_kind":"bazi_chart","charts":['
            self.assertIn('核对', self.send('分析一下', BLACK, stream=stream)[1])
            self.vision = '两张海报印着英文单词 charts。'
            self.assertEqual(self.send('分析一下', BLACK, stream=stream), ('renli',self.vision,None))
        self.assertFalse(self.db.execute("SELECT 1 FROM messages WHERE content LIKE '%image_kind%'").fetchone())

    def test_hour_checked_before_binding_and_correction(self):
        for stream in (True, False):
            for raw in (None, '丙午'):
                self.vision = chart((1, ['甲子','丙寅','甲子',raw]))
                self.send('分析一下', BLACK, stream=stream)
                self.assertNotIn('hour', self.requests[-1]['chart_reading']['natal']['pillars'])
                self.assertIn('不符', self.send('时柱是丙午', stream=stream)[1])
                self.assertIsNone(self.select('事业呢？').image_chart['charts'][0]['pillars'][3])
                self.send('事业呢？', stream=stream)
                self.assertNotIn('hour', self.requests[-1]['chart_reading']['natal']['pillars'])
                self.send('时柱是庚午', stream=stream)
                self.assertEqual(self.select('事业呢？').image_chart['charts'][0]['pillars'][3], '庚午')
        self.assertFalse(self.db.execute("SELECT 1 FROM image_chart_turns WHERE charts LIKE '%丙午%'").fetchone())

    def test_pair_negation_and_single_chart_in_both_transports(self):
        for stream in (False, True):
            for question, images, expected in (
                    ('我不想合盘，只看第二张的事业', [BLACK, WHITE], 2),
                    ('请结合盘面分析事业', BLACK, 1),
                    ('别用我的盘，只看第二张', [BLACK, WHITE], 2)):
                self.vision = chart((1, THREE), (2, OTHER)) if expected == 2 else chart((1, THREE))
                with self.subTest(stream=stream, question=question), patch.object(dao_compute, 'pair') as pair:
                    self.assertEqual(self.send(question, images, stream=stream), ('tianji', SHORT, LONG))
                    pair.assert_not_called()
                    self.assertEqual(self.requests[-1]['image_sources'][0]['index'], expected)
                    self.assertNotIn('account_pillars', self.requests[-2])
                    self.assertNotIn('壬辰', str(self.requests[-1]))

    def test_comparison_uses_two_images_or_explicit_account_only(self):
        with patch.object(dao_compute, 'pair', side_effect=RuntimeError('offline')) as pair:
            self.vision = chart((1, THREE), (2, OTHER))
            self.send('只用这两张图合个盘', [BLACK, WHITE])
            self.assertEqual([p['pillars'] for p in pair.call_args.args[0]], [THREE[:3], OTHER[:3]])
            self.assertNotIn('account_pillars', self.requests[-1])
            self.send('我不想合盘，只看第二张的事业')
            self.assertEqual(pair.call_count, 1)
            self.assertEqual(self.requests[-1]['image_sources'][0]['index'], 2)
            self.vision = chart((1, THREE))
            self.send('请用我的档案和图中的人合盘', BLACK)
            self.assertEqual([p['pillars'] for p in pair.call_args.args[0]], [list(SAVED['pillars'].values()), THREE[:3]])
            self.assertFalse(self.db.execute("SELECT 1 FROM image_chart_turns WHERE charts LIKE '%壬辰%'").fetchone())

    def test_pair_followup_keeps_both_participants_until_an_explicit_change(self):
        me = list(SAVED['pillars'].values())
        def compute(people, scene):
            return dict(people=people, directions=[], relations=[], cross_half=[], missing_hours=[])

        with patch.object(dao_compute, 'pair', side_effect=compute) as pair, \
                patch.object(advisory, 'compose', return_value=(LONG, [])) as writer:
            def compare(question, expected, images=None):
                binding = (image_chart.extract(chart((1, THREE), (2, OTHER)), 2) if images
                           else self.select(question).image_chart)
                pair.reset_mock()
                image_chart.answer(binding, question, lambda **_: None, None, profile=SAVED)
                pair.assert_called_once()
                self.assertEqual([p['pillars'] for p in pair.call_args.args[0]], expected, question)
                if me not in expected:
                    self.assertNotIn('壬辰', str(writer.call_args))
                self.record(question, SHORT, images, 'tianji', binding)

            for switch in ('只用这两张图合盘，谁对谁的影响大？', '只看这两张图，谁对谁的影响大？',
                           '不要用我的档案，只看图里两人谁对谁有利。','这次我不参与，给他们俩合盘。',
                           '他们两个人合盘，我不参加。','那他们俩适合一起合作吗？','让两人自己合盘。',
                           '我不参加，给这两张合盘。','这次我不参与，只看他们俩。','那他们适合一起合作吗？'):
                compare('我跟第二张合盘。', [me, OTHER[:3]], [BLACK, WHITE])
                compare('我们适合在一起吗？', [me, OTHER[:3]])
                compare(switch, [THREE[:3], OTHER[:3]])
                compare('反过来呢？', [THREE[:3], OTHER[:3]])
                compare('第一张跟我合盘', [me, THREE[:3]])
                compare('我们俩适合一起合作吗？', [me, THREE[:3]])
        self.send('别用我的八字，只看他的事业。')
        self.assertEqual(self.requests[-1]['image_sources'], [dict(index=1, image_index=1)])
        self.assertNotIn('壬辰', str(self.requests[-1]))

    def test_leaving_account_pair_does_not_infer_a_second_friend(self):
        with patch.object(dao_compute, 'pair', side_effect=RuntimeError('offline')) as pair:
            for question in ('这次我不参加。', '他们俩合盘。'):
                self.send('用我的八字和图里的人合盘。', BLACK)
                pair.reset_mock()
                before = len(self.requests)
                self.send(question)
                pair.assert_not_called()
                self.assertEqual(len(self.requests), before)
                self.assertIsNone(self.db.execute('SELECT account_revision FROM image_chart_turns '
                                                  'ORDER BY rowid DESC LIMIT 1').fetchone()[0])

    def test_explicit_account_followup_never_substitutes_first_friend(self):
        self.vision = chart((1, THREE), (2, OTHER))
        for stream in (False, True):
            self.send('看看这两张盘', [BLACK, WHITE], stream=stream)
            self.assertIsNone(self.select('第二个问题，请帮我写一份请假条').image_chart)
            with patch.object(dao_compute, 'pair', side_effect=RuntimeError('offline')) as pair:
                for question in ('第二张跟我合盘', '我跟第二张合盘', '我和第二张图里的朋友合盘', '请帮我和第二张合盘'):
                    pair.reset_mock()
                    self.assertIn('本人', self.send(question, stream=stream, profile=None)[1])
                    pair.assert_not_called()
                    self.send(question, stream=stream)
                    self.assertEqual([p['pillars'] for p in pair.call_args.args[0]],
                                     [list(SAVED['pillars'].values()), OTHER[:3]])
                self.send('第二张不要跟我合盘，只看他的财运', stream=stream)
                self.assertEqual(pair.call_count, 1)
                self.assertEqual(self.requests[-1]['image_sources'][0]['index'], 2)
                self.assertNotIn('壬辰', str(self.requests[-1]))
                self.assertIn('本人', self.send('我和第二张合盘', [BLACK, WHITE], stream=stream, profile=None)[1])
                self.assertEqual(pair.call_count, 1)
