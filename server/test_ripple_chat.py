"""Authenticated, offline turns for the home reading. Only the model and clock are simulated."""
from contextlib import ExitStack, closing
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

import advisory
import server
import storage
from test_shape_chat import PROFILE

PILLARS = dict(year='庚辰', month='戊子', day='甲寅', hour='己巳')
BIRTH = PROFILE | dict(year=2000, month=12, day=22, gender='male', hour=9, minute=36, pillars=PILLARS)
MOVE = dict(version=2, mode='explicit', layer='ripple', screen='ripple',
            profile_revision=server.profile_revision(json.dumps(BIRTH)), timezone='Asia/Shanghai',
            observed_at='2026-12-19T06:59:59+08:00', day='丁卯', pillar='癸卯', clarity='清八成', settle=False)
STILL = MOVE | dict(observed_at='2026-12-19T07:00:00+08:00', pillar='甲辰', clarity='清一成', settle=True)
ASK = '为什么这个时辰宜动？清八成是什么意思？'


class RippleChatTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(storage, 'DB', Path(root) / 'test.sqlite'))
        storage.initialize()
        self.db = stack.enter_context(closing(storage.conn()))
        with self.db as con:
            con.execute('INSERT INTO accounts(id,username,password_digest,profile) VALUES(?,?,?,?)',
                        ('one', 'one', 'unused', json.dumps(BIRTH)))
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('one','one','user','active')")
            con.execute('INSERT INTO sessions VALUES(?,?,?)', (storage.token_hash('one'), 'one', 4102444800))
            con.execute("INSERT INTO conversations VALUES('chat','one','新对话','0','0')")
        stack.enter_context(patch('ripple_chat.now', return_value=datetime.fromisoformat(STILL['observed_at'])))
        self.stack = stack

    def mock_writer(self):
        self.normal = self.stack.enter_context(patch.object(advisory, 'answer', return_value=('普通对话', [])))
        self.compose = self.stack.enter_context(patch.object(advisory, 'compose', side_effect=self.writer))

    def writer(self, data, sources, on_delta, on_progress=None):
        self.reading = data['ripple']
        self.sources = advisory.dedupe(sources.values())
        parts = ['宜静' if self.reading['settle'] else '宜动', self.reading['clarity']]
        if on_delta:
            for part in parts:
                on_delta(part)
        return ''.join(parts), self.sources

    def send(self, text, client=None, stream=None, **options):
        body = dict(content=text, client_id=client or str(uuid.uuid4()), **options)
        return server.save_turn(self.db, 'one', 'one', 'chat', body, stream=stream)

    def test_card_wins_across_hour_boundary_and_stream_replays_once(self):
        self.mock_writer()
        stream = Mock(spec=server.TurnStream)
        result = self.send(ASK, client='send1', stream=stream, shape_context=MOVE,
                           observation_context={'timezone':'America/New_York'})
        stream.start.assert_called_once_with('send1')
        chunks = [data['text'] for (kind, data), _ in stream.event.call_args_list if kind == 'delta']
        self.assertEqual(chunks, ['宜动', '清八成'])
        self.assertEqual(result['message']['content'], ''.join(chunks))
        self.assertEqual(result['user_message']['shape_context'], MOVE)
        self.assertIn({'book':'道德经', 'chapter':'第十五章'}, result['message']['citations'])
        self.assertEqual(self.reading['pillars'], PILLARS)
        self.assertEqual((self.reading['day'], self.reading['hour']), ('丁卯', '癸卯'))
        self.assertEqual(self.send(ASK, client='send1', shape_context=MOVE), result)
        self.compose.assert_called_once()
        with self.assertRaises(storage.Fault) as conflict:
            self.send(ASK, client='send1', shape_context=STILL)
        self.assertEqual(conflict.exception.code, 'id_conflict')
        reply = self.send('为什么这个时辰宜静？清一成是什么意思？', shape_context=STILL)
        self.assertEqual(reply['message']['content'], '宜静清一成')
        self.assertEqual(self.reading['hour'], '甲辰')
        self.assertEqual(self.db.execute('SELECT COALESCE(SUM(answered),0) FROM shape_daily_usage').fetchone()[0], 0)
        self.normal.assert_not_called()

    def test_direct_question_without_card_uses_current_hour(self):
        self.mock_writer()
        reply = self.send('我现在清几成，宜动还是宜静？', observation_context={'timezone':'Asia/Shanghai'})
        self.assertEqual(reply['message']['content'], '宜静清一成')
        self.assertEqual(self.reading['hour'], '甲辰')

    def test_implicit_pointer_follows_the_card_but_does_not_hijack_a_new_subject(self):
        self.mock_writer()
        self.send(ASK, shape_context=MOVE)
        ref = MOVE | dict(mode='implicit')
        self.assertEqual(self.send('那是怎么算出来的？', shape_context=ref)['message']['content'], '宜动清八成')
        for text in ('把“为什么宜动”翻译成英文', '帮我讲讲复利', '那是怎么算出来的？'):
            with self.subTest(text=text):
                self.assertEqual(self.send(text, shape_context=ref)['message']['content'], '普通对话')
        self.assertEqual(self.compose.call_count, 2)

    def test_followup_uses_latest_answer_clock_even_if_old_client_repeats_tag(self):
        self.mock_writer()
        self.send(ASK, shape_context=MOVE)
        self.assertEqual(self.send('那是怎么算出来的？')['message']['content'], '宜动清八成')
        self.assertEqual(self.send('那现在呢？')['message']['content'], '宜静清一成')
        self.assertEqual(self.send('那是怎么算出来的？',shape_context=MOVE|dict(mode='implicit'))['message']['content'],
                         '宜静清一成')
        self.assertEqual(self.send('今天清几成？')['message']['content'], '宜静清一成')
        with self.db as con:
            con.execute("DELETE FROM conversations WHERE id='chat'")
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM ripple_readings').fetchone()[0],0)

    def test_direct_explanation_and_elliptical_request_for_computation(self):
        self.mock_writer()
        self.send('清浊是什么意思？')
        self.assertNotIn('method',self.compose.call_args.args[0])
        self.send('那怎么计算的？')
        self.assertEqual(self.reading['分歧更大'],65)
        self.assertEqual(self.reading['并列含自身'],1)
        self.assertFalse(self.compose.call_args.args[1])
        self.normal.assert_not_called()

    def test_ordinary_edits_and_words_do_not_request_a_reading(self):
        self.mock_writer()
        for question in ('我想买哪一款手机？', '请把宜静翻译成英语', '说说清浊音的区别'):
            self.assertEqual(self.send(question,shape_context=MOVE)['message']['content'],'普通对话')
        self.assertEqual(self.send('帮我核对这个月已还清多少房贷？')['message']['content'],'普通对话')
        self.compose.assert_not_called()

    def test_quoted_handle_is_rendered_in_stream(self):
        def upstream(system, data, purpose, receive):
            receive('["dao15"]\n《道德经》里“〖引')
            receive('2〗”谈到徐生。')
        with patch('streaming.model_text',side_effect=upstream):
            reply = self.send(ASK,shape_context=MOVE,stream=Mock(spec=server.TurnStream))
        self.assertEqual(reply['message']['content'],'《道德经》里“孰能安以久动之徐生”谈到徐生。')

    def test_removal_ends_reference(self):
        self.mock_writer()
        self.send(ASK, shape_context=MOVE)
        self.assertEqual(self.send('这个是什么意思？', shape_context=None)['message']['content'], '普通对话')
        self.assertEqual(self.send('那是怎么算出来的？')['message']['content'], '普通对话')
        self.compose.assert_called_once()

    def test_real_stream_checks_quotation_before_releasing_and_saving_it(self):
        stream = Mock(spec=server.TurnStream)

        def upstream(system, data, purpose, receive):
            self.assertEqual(purpose, 'answer')
            self.assertEqual(data['ripple']['clarity'], '清一成')
            for chunk in ('["dao', '15"]\n这时宜静。', '《道德经》说：“孰能浊以', '静之徐清？”这句话可作比喻。',
                          '《道德经》说：“清一成必定失败”。', '先核实条件。'):
                receive(chunk)

        with patch('streaming.model_text', side_effect=upstream):
            reply = self.send('为什么这个时辰宜静？', shape_context=STILL, stream=stream)
        chunks = [data['text'] for (kind, data), _ in stream.event.call_args_list if kind == 'delta']
        self.assertGreater(len(chunks), 1)
        text = ''.join(chunks)
        self.assertEqual(text, '这时宜静。《道德经》说：“孰能浊以静之徐清？”这句话可作比喻。先核实条件。')
        self.assertEqual(reply['message']['content'], text)
        self.assertEqual(reply['message']['citations'], [{'book':'道德经','chapter':'第十五章'}])

    def test_long_reading_summarizes_only_verified_prose(self):
        stream = Mock(spec=server.TurnStream)
        short = '清一成，宜静，先核对条件。'
        checked = ('清一成，这时宜静。《道德经》说：“孰能浊以静之徐清？”这句话可作比喻。'
                   '先核实条件，再看事情还有多少回旋余地。手里的消息越杂，越应该把亲眼见到的和听别人转述的分开。'
                   '如果一个决定做完就很难撤回，你可以先把没问清楚的几条列出来，明天再问一遍。')

        def upstream(system, data, purpose, receive):
            receive('["dao15"]\n' + checked[:30])
            receive(checked[30:] + '《道德经》说：“清一成必定失败”。')

        with patch('streaming.model_text', side_effect=upstream), \
             patch.object(advisory, 'model_json', return_value={'summary': short}) as model:
            reply = self.send('为什么这个时辰宜静？', shape_context=STILL, stream=stream)['message']
        model.assert_called_once()
        self.assertEqual(model.call_args.args[2], 'summary')
        self.assertEqual(model.call_args.args[1]['detail'], checked)
        self.assertEqual(reply['detail'], checked)
        self.assertEqual(reply['content'], short)
        self.assertEqual(reply['citations'], [{'book':'道德经', 'chapter':'第十五章'}])
        self.assertEqual([d['text'] for (kind,d),_ in stream.event.call_args_list if kind == 'delta'], [short])

    def test_no_birth_data_allows_concept_question_without_inventing_a_chart(self):
        with self.db as con:
            con.execute("UPDATE accounts SET profile=NULL WHERE id='one'")

        def upstream(system, data, purpose, receive):
            self.assertIsNone(data['ripple'])
            self.assertNotIn('position_checks', data)
            self.assertIn('出生日期', data['chart_limit'])
            receive('[]\n清八成指日时作用相对协调。')

        with patch('streaming.model_text', side_effect=upstream) as model:
            result = self.send('清八成是什么意思？', stream=Mock(spec=server.TurnStream))
        model.assert_called_once()
        self.assertEqual(result['message']['content'], '清八成指日时作用相对协调。')
        self.assertEqual(result['message']['citations'], [])

    def test_invalid_card_rejected_before_save_or_model_call(self):
        self.mock_writer()
        for changes in (dict(day='戊辰'), dict(pillar='甲辰'), dict(clarity='清九成'), dict(settle=True),
                        dict(settle=0), dict(timezone='Unknown/Zone'), dict(observed_at='2026-12-19T06:59:59'),
                        dict(observed_at='2026-12-19T07:30:00+08:00', pillar='甲辰', settle=True, clarity='清一成'),
                        dict(rank=0), dict(profile_revision='stale')):
            with self.subTest(changes=changes):
                with self.assertRaises(storage.Fault) as invalid:
                    self.send(ASK, shape_context=MOVE | changes)
                self.assertEqual(invalid.exception.status, 409 if 'profile_revision' in changes else 422)
        with self.db as con:
            con.execute("UPDATE accounts SET profile=NULL WHERE id='one'")
        with self.assertRaises(storage.Fault) as missing:
            self.send(ASK, shape_context=MOVE)
        self.assertEqual(missing.exception.code, 'incomplete_profile')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM messages').fetchone()[0], 0)
        self.normal.assert_not_called()
        self.compose.assert_not_called()


if __name__ == '__main__':
    unittest.main()
