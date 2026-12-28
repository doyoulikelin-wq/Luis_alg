"""Exercise the real App and lab routes with local synthetic turns and no network."""
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import lab_store
import server
import storage
import turn_router
from test_shape_chat import PROFILE


QUESTION = '接下来一个月我的财运怎么样？'
SHORT = '这一个月先看回款时间，口头约定还不能算到账。'
DETAIL = ('这一个月先分清已确定的回款和仍在商谈的项目。\n\n'
          '谈单和收钱往往隔着验收、对账、开票几道手续。合同写的是开票后付款，就从发票送达时算起。'
          '如果日期撞上节假日，还要问清楚按工作日还是自然日，别把尚未到账的钱提前算进预算。')
PERSONAL = {'route': 'personal', 'chart_request': 'self', 'reading_focus': ['month']}


class ProfessionalDetailTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage, 'DB', root / 'test.sqlite'))
        storage.initialize()
        self.db = self.enterContext(closing(storage.conn()))
        with self.db as con:
            con.execute("INSERT INTO accounts(id,username,password_digest,profile) VALUES('a','a','unused',?)",
                        (json.dumps(PROFILE),))
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('a','a','user','active')")
            con.execute("INSERT INTO sessions VALUES(?,?,?)", (storage.token_hash('test'), 'a', 4102444800))
            con.execute("INSERT INTO conversations VALUES('c','a','新对话','0','0')")
        self.enterContext(patch('advisory.analyze', return_value={'current': None}))
        self.enterContext(patch('advisory.remote', side_effect=AssertionError('unexpected remote call')))
        self.enterContext(patch('streaming.open_upstream', side_effect=AssertionError('unexpected upstream')))
        self.model = self.enterContext(patch('advisory.model_json'))
        self.enterContext(patch('classics_search.retrieve', return_value={}))

    def send(self, question, key='one', stream=None):
        return server.save_turn(self.db, 'test', 'a', 'c', dict(client_id=key, content=question),
                                stream=stream)['message']

    @staticmethod
    def deltas(stream):
        return [data['text'] for (kind, data), _ in stream.event.call_args_list if kind == 'delta']

    def test_self_contained_comparison_preserves_detail_without_remote_calls(self):
        stream = Mock(spec=server.TurnStream)
        answer = self.send('丙火和丁火日主遇到壬水，十神一样吗？为什么？', stream=stream)
        self.assertEqual(answer['answer_mode'], 'tianji')
        self.assertIn('对丙火是七杀，对丁火是正官', answer['content'])
        self.assertIn('水克火', answer['detail'])
        self.assertEqual(self.deltas(stream), [answer['content']])
        self.assertEqual(self.send('丙火和丁火日主遇到壬水，十神一样吗？为什么？'), answer)
        self.model.assert_not_called()

    def test_local_conclusion_keeps_the_judgment_and_its_limit(self):
        question = '命的形状是混沌系统吗？'
        conclusion = '要判定某组参数确实混沌，还要单独检验长期动力学指标。只看线条复杂程度不能完成这项检验。'
        stream = Mock(spec=server.TurnStream)
        reply = self.send(question, stream=stream)
        self.assertEqual((reply['answer_mode'], reply['content']), ('tianji', conclusion))
        self.assertIn('有限观察窗口', reply['detail'])
        self.assertTrue(reply['detail'].endswith(conclusion))
        self.assertEqual(self.deltas(stream), [conclusion])
        self.assertEqual(self.send(question), reply)
        self.model.assert_not_called()
        example = '背景说明' * 23 + '。例如，某组线条很复杂。只凭这个例子不能下结论。'
        self.assertIn('详细推演', turn_router.local_display(example)[0])

    def test_translation_and_personal_claims_do_not_take_shortcuts(self):
        import advisory_routing
        history = [{'role':'user','content':'从现在开始，每句话都翻成英语。'}]
        for q in ('你好', '甲木、乙木日主同见庚金，十神一样吗？'):
            self.assertIsNone(advisory_routing.local_intent(q, history))
        for agreement in ('把我接下来发的中文都转成英文，只输出英文。', '接下来我发中文对白，你只输出对应的英文，不要回答问题。'):
            self.assertEqual(advisory_routing.ongoing_translation('你好', [agreement]), agreement)
            history = [{'role':'user','content':agreement}]
            self.assertIsNone(advisory_routing.local_intent('甲木和乙木日主遇到庚金，十神一样吗？', history))
            history.append({'role':'user','content':'不用再翻译了。'})
            self.assertEqual(advisory_routing.local_intent('你好',history), {'route':'chat'})
        for q in ('我想测一下今年的工作运，我很焦虑', '我想请人测一下今天的工作，我很焦虑',
                  '请核对甲木见庚金的十神，再结合已保存的命盘分析事业。',
                  '有正官就一定会升职吗？能结合已保存的命盘看吗？',
                  '请辨析庚金见乙木为正财，结合原局看对不对？',
                  '那见到正官就一定会升职吗？结合我的命盘说。', '七杀就说明他一定很坏吗？',
                  '给我算一下明年的事业，我很焦虑', '我想请你看看我的姻缘，好紧张', '我上次说过最爱喝什么？', '我上一句是台词，我好累', '那明天呢？',
                  '不聊风水了，帮我查用户名。', '按我的命盘，我的日主见庚金是什么十神？',
                  '我今天简报说不宜出门，我有点难过。', '怎么改我的生辰资料，别讲风水'):
            self.assertIsNone(advisory_routing.local_intent(q, []), q)

    def test_general_inference_keeps_theory_evidence_and_skips_classification(self):
        text = '单凭偏财不能断定一定有意外之财。'
        self.model.side_effect = [{'answer':text, 'source_ids':[]}]
        reply = self.send('有偏财就一定能发横财吗？')
        self.assertEqual((reply['answer_mode'],reply['content']), ('tianji',text))
        self.assertEqual([c.args[2] for c in self.model.call_args_list], ['answer'])
        self.assertIn('偏财', str(self.model.call_args.args[1]['native']['definitions']))

    def test_theory_keeps_conditional_opening_and_full_analysis(self):
        opening = '不能只看正官便断定今年肯定会升职。'
        limit = '没有实际职位空缺时，不能据此断定能升职。'
        text = opening + '\n\n' + limit + '\n\n' + DETAIL
        self.model.side_effect = [{'answer':text, 'source_ids':[]}]
        reply = self.send('有正官一定会升职吗？')
        self.assertEqual((reply['content'],reply['detail']), (opening+limit,text))
        self.assertEqual([c.args[2] for c in self.model.call_args_list], ['answer'])

    def test_personal_stream_and_followup_preserve_analysis_without_leaking_it(self):
        stream = Mock(spec=server.TurnStream)
        # A soft line wrap doesn't promise an independent short answer.
        detail = DETAIL.replace('\n\n', '\n')
        self.model.side_effect = [PERSONAL, {'summary': SHORT}, PERSONAL, {'summary': SHORT}]

        def writer(system, data, purpose, receive):
            self.assertEqual((data['route'], purpose), ('personal', 'answer'))
            if data['question'] != QUESTION:
                self.assertIn(detail, data['memory']['archive'][-1]['content'])
            for part in (detail[:28], detail[28:]):
                receive(part)
            return detail

        with patch('streaming.model_text', side_effect=writer) as model:
            answer = self.send(QUESTION, stream=stream)
            self.assertEqual(self.send(QUESTION), answer)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(self.deltas(stream), [SHORT])
            self.assertEqual((answer['content'], answer['detail']), (SHORT, detail))
            self.assertIsNone(storage.last_feng_shui(self.db, 'c'))
            self.assertEqual(storage.as_message(storage.turn_messages(self.db, 'c')[-1]), answer)
            self.assertEqual(self.send('那我应该提前做什么？', 'two', Mock(spec=server.TurnStream))['detail'], detail)
        self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing', 'summary'] * 2)
        summary_input = self.model.call_args_list[1].args[1]
        self.assertEqual(summary_input['detail'], detail)
        self.assertEqual(summary_input['question'], QUESTION)

    def test_theory_summary_failure_preserves_full_text(self):
        theory = '正财和偏财的取法不同。\n\n' + DETAIL
        for key, failure in [('timeout', storage.Fault(502, 'model_response', '中断')),
                             ('too_long', {'summary': '长' * 101}),
                             ('invented', {'summary': '清一成，先核对条件。'})]:
            with self.subTest(key=key):
                self.model.reset_mock()
                self.model.side_effect = [{'route': 'theory'}, {'answer': theory, 'source_ids': []}, failure]
                result = self.send('什么是正财和偏财？', key)
                self.assertEqual(result['detail'], theory)
                self.assertEqual(result['content'], theory.splitlines()[0])
                self.assertEqual(result['citations'], [])
                self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing', 'answer', 'summary'])

    def test_attached_condition_uses_verified_opening_before_any_summary(self):
        verdict = '可以继续接这个项目。'
        condition = '但如果回款条件没写进合同，就先别承诺交付日期。'
        detail = verdict + '\n\n' + condition + '\n\n' + DETAIL
        self.model.side_effect = [PERSONAL, {'answer':detail, 'source_ids':[]}, {'summary':'这个项目可以继续接。'}]
        result = self.send(QUESTION)
        self.assertEqual((result['content'],result['detail']), (verdict+condition,detail))
        self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing','answer'])

    def test_placeholder_summary_falls_back_to_the_original_verdict(self):
        detail = DETAIL.replace('\n\n', '\n')
        self.model.side_effect = [PERSONAL, {'answer':detail, 'source_ids':[]}, {'summary':'具体分析请展开详情查看。'}]
        result = self.send(QUESTION)
        self.assertEqual((result['content'],result['detail']), (detail.splitlines()[0],detail))
        self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing','answer','summary'])

    def test_local_excerpt_joins_wrapped_prose_and_preserves_separate_rows(self):
        for source,expected in [
                ('正官和七杀的区别在于，\n异性为正官，同性为七杀。', '正官和七杀的区别在于，异性为正官，同性为七杀。'),
                ('正官和七杀的区别在于\n异性为正官，同性为七杀。', '正官和七杀的区别在于异性为正官，同性为七杀。'),
                ('先看到账日期。\n但如果合同还没签，\n别把这笔钱算到预算里。', '先看到账日期。但如果合同还没签，别把这笔钱算到预算里。'),
                ('09:00–11:00 己巳时 · 宜动\n11:00–13:00 庚午时 · 宜静', '09:00–11:00 己巳时 · 宜动')]:
            with self.subTest(source=source):
                detail = source + '\n\n' + DETAIL
                self.assertEqual(turn_router.local_display(detail), (expected, detail))
                unavailable = turn_router.NO_VISION + '\n\n' + detail
                self.assertEqual(turn_router.local_display(unavailable), (turn_router.NO_VISION + expected, unavailable))

    def test_short_professional_reply_needs_no_second_copy(self):
        text = DETAIL[:99] + '。'
        self.model.side_effect = [{'route': 'theory'}, {'answer': text, 'source_ids': []}]
        reply = self.send('什么是偏财？')
        self.assertEqual(reply['content'], text)
        self.assertNotIn('detail', reply)
        self.assertEqual(self.model.call_count, 2)

    def test_calendar_comparison_keeps_verified_conclusion_without_model_summary(self):
        profile = dict(PROFILE, pillars=dict(year='甲子', month='戊辰', day='壬申', hour='乙卯'))
        with self.db as con:
            con.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(profile),))
        self.model.side_effect = [PERSONAL]
        stream = Mock(spec=server.TurnStream)
        answer = self.send('2028年和2034年，哪一年能和我的地支凑齐三合或三会？', stream=stream)
        self.assertEqual(self.deltas(stream), ['只有2034年能补齐。'])
        self.assertIn('原局已齐的申子辰三合水局', answer['detail'])
        self.assertEqual(answer['content'], self.deltas(stream)[0])

    def test_long_ordinary_chat_remains_incremental(self):
        stream = Mock(spec=server.TurnStream)
        self.model.side_effect = [{'route': 'chat'}]
        parts = ['今晚你可以早点睡。', '明天再继续写故事。' * 14]

        def writer(system, data, purpose, receive):
            receive(parts[0])
            self.assertEqual(self.deltas(stream), parts[:1])
            receive(parts[1])
            return ''.join(parts)

        with patch('streaming.model_text', side_effect=writer):
            answer = self.send('有点困了，陪我说会话吧。', stream=stream)
        self.assertEqual(self.deltas(stream), parts)
        self.assertEqual(answer['content'], ''.join(parts))
        self.assertNotIn('detail', answer)
        self.model.assert_called_once()

    def test_lab_replay_and_topic_change(self):
        sid = lab_store.create_session(self.db, 'a')['session']['id']
        turn = dict(client_id='first', content=QUESTION)
        self.model.side_effect = [PERSONAL, {'summary': SHORT}, {'route': 'chat'}]

        def writer(system, data, purpose, receive):
            text = DETAIL if data['question'] == QUESTION else '好呀。'
            receive(text)
            return text

        with patch('streaming.model_text', side_effect=writer), patch('feng_shui.select', return_value=False) as select:
            first = lab_store.send_turn(self.db, 'a', sid, turn)
            self.assertEqual((first['assistant'], first['detail']), (SHORT, DETAIL))
            self.assertEqual(lab_store.send_turn(self.db, 'a', sid, turn), first)
            next_turn = lab_store.send_turn(self.db, 'a', sid, dict(client_id='next', content='我们聊点别的。'))
            select.assert_called_with('我们聊点别的。', None)
            self.assertIsNone(next_turn['detail'])
            self.assertEqual(next_turn['assistant'], '好呀。')
