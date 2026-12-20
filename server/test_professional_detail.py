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

    def test_personal_stream_and_followup_preserve_analysis_without_leaking_it(self):
        stream = Mock(spec=server.TurnStream)
        self.model.side_effect = [PERSONAL, {'summary': SHORT}, PERSONAL, {'summary': SHORT}]

        def writer(system, data, purpose, receive):
            self.assertEqual((data['route'], purpose), ('personal', 'answer'))
            if data['question'] != QUESTION:
                self.assertIn(DETAIL, data['memory']['archive'][-1]['content'])
            for part in (DETAIL[:28], DETAIL[28:]):
                receive(part)
            return DETAIL

        with patch('streaming.model_text', side_effect=writer) as model:
            answer = self.send(QUESTION, stream=stream)
            self.assertEqual(self.send(QUESTION), answer)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(self.deltas(stream), [SHORT])
            self.assertEqual((answer['content'], answer['detail']), (SHORT, DETAIL))
            self.assertIsNone(storage.last_feng_shui(self.db, 'c'))
            self.assertEqual(storage.as_message(storage.turn_messages(self.db, 'c')[-1]), answer)
            self.assertEqual(self.send('那我应该提前做什么？', 'two', Mock(spec=server.TurnStream))['detail'], DETAIL)
        self.assertEqual([c.args[2] for c in self.model.call_args_list], ['routing', 'summary'] * 2)
        summary_input = self.model.call_args_list[1].args[1]
        self.assertEqual(summary_input['detail'], DETAIL)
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
