"""The test workspace must send its active chart to the writer for a personal reading."""
import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import advisory
import lab_store
import storage


PILLARS = {'year': '庚辰', 'month': '壬午', 'day': '戊申', 'hour': '癸亥'}
QUESTION = '我想算一下我的婚恋'
GREETING = '你好，癸癸在。想聊什么？'


class PersonalChartTopicTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage, 'DB', root / 'fixture.sqlite'))
        storage.initialize()
        self.con = self.enterContext(contextlib.closing(storage.conn()))
        self.payloads = []
        self.plan = {'route':'chat'}
        self.reply = GREETING
        self.enterContext(patch.object(advisory, 'model_json', side_effect=self.model))
        self.enterContext(patch('streaming.model_text',side_effect=self.stream))
        self.enterContext(patch.object(advisory.classics_search, 'retrieve', return_value={}))
        self.enterContext(patch.object(advisory, 'analyze', side_effect=AssertionError('本命话题不需要喜用排序')))

    def stream(self, system, data, purpose, on_delta=None):
        self.assertEqual(purpose,'answer')
        self.payloads.append(data)
        if on_delta:
            on_delta(self.reply)
        return self.reply

    def model(self, system, data, purpose):
        if purpose == 'routing':
            return self.plan
        self.assertEqual(purpose, 'answer')
        self.payloads.append(data)
        return {'answer': self.reply, 'source_ids': []}

    def session(self, source):
        profile = {'hour_known': True, 'pillars': PILLARS} if source == 'saved_profile' else None
        with self.con:
            self.con.execute('INSERT INTO accounts(id,username,password_digest,profile) VALUES(?,?,?,?)',
                             (source, source, 'fixture', json.dumps(profile) if profile else None))
        sid = lab_store.create_session(self.con, source)['session']['id']
        if source == 'manual':
            lab_store.update_chart(self.con, source, sid, {'pillars': PILLARS})
        return sid

    def send(self, account, sid, client_id, content):
        return lab_store.send_turn(self.con, account, sid, {'client_id': client_id, 'content': content})

    def assert_pillars_delivered(self, data):
        self.assertEqual(data['route'], 'personal')
        facts = data['chart_reading']
        self.assertEqual(facts['status'], 'ready')
        natal = facts['natal']
        self.assertEqual({key: p['ganzhi'] for key, p in natal['pillars'].items()}, PILLARS)
        self.assertEqual(natal['day_master']['stem'], '戊')
        self.assertEqual(natal['pillars']['day']['branch'], '申')

    def test_workspace_replays_greeting_then_reads_displayed_chart(self):
        for source in ('manual', 'saved_profile'):
            with self.subTest(source=source):
                sid = self.session(source)
                self.plan, self.reply = {'route': 'chat'}, GREETING
                self.send(source, sid, 'hello', '你好')
                self.plan, self.reply = {'route': 'personal', 'reading_focus': []}, '此轮基于当前盘。'
                turn = self.send(source, sid, 'reading', QUESTION)
                data = self.payloads[-1]
                self.assertEqual(turn['pillars'], PILLARS)
                self.assertEqual(turn['chart_source'], source)
                self.assertEqual(data['question'], QUESTION)
                self.assertEqual([row['content'] for row in data['memory']['archive']], ['你好', GREETING])
                self.assert_pillars_delivered(data)

    def test_explicit_request_survives_wrong_chat_classification(self):
        sid = self.session('manual')
        for i, question in enumerate((QUESTION, '帮我算一下我的事业')):
            with self.subTest(question=question):
                self.plan = {'route': 'chat', 'reading_focus': []}
                self.send('manual', sid, f'reading-{i}', question)
                self.assert_pillars_delivered(self.payloads[-1])

    def test_contextual_subject_uses_the_intended_person_and_task(self):
        sid = self.session('manual')
        self.send('manual', sid, 'first', '你好')
        self.plan = {'route': 'chat', 'chart_request': 'self'}
        self.send('manual', sid, 'own', '那缘分呢？')
        self.assert_pillars_delivered(self.payloads[-1])
        for subject in ('other', 'text_task'):
            with self.subTest(subject=subject):
                self.plan = {'route': 'personal', 'chart_request': subject}
                self.send('manual', sid, subject, QUESTION)
                self.assertNotEqual(self.payloads[-1]['route'], 'personal')
                self.assertFalse(self.payloads[-1].get('chart_reading', {}).get('natal'))

    def test_known_three_pillars_still_supply_the_day_branch(self):
        sid = self.session('manual')
        known = {key: value for key, value in PILLARS.items() if key != 'hour'}
        lab_store.update_chart(self.con, 'manual', sid, {'pillars': known})
        self.plan = {'route': 'personal', 'chart_request': 'self'}
        self.send('manual', sid, 'three', QUESTION)
        facts = self.payloads[-1]['chart_reading']
        self.assertEqual(facts['status'], 'ready')
        natal = facts['natal']
        self.assertEqual({k: p['ganzhi'] for k, p in natal['pillars'].items()}, known)
        self.assertEqual(natal['day_master']['stem'], '戊')
        self.assertEqual(natal['pillars']['day']['branch'], '申')

    def test_conflicting_old_reply_does_not_override_current_chart(self):
        sid = self.session('manual')
        old = '这会儿手上没有你的盘。'
        self.reply = old
        self.send('manual', sid, 'old-record', QUESTION)
        self.plan = {'route':'personal'}
        self.send('manual', sid, 'correction', '上面已经有我的八字了，按这张盘看我的婚恋。')
        self.assertIn(old, [r['content'] for r in self.payloads[-1]['memory']['archive']])
        self.assert_pillars_delivered(self.payloads[-1])

    def test_conversation_theory_and_quoted_requests_keep_their_task(self):
        sid = self.session('manual')
        cases = (
            ('我和伴侣吵架了，想找个人听我说说。', {'route': 'personal'}, 'chat'),
            ('我不想算我的婚恋，聊点别的吧。', {'route': 'chat'}, 'chat'),
            ('一般来说，夫妻宫这个术语是什么意思？', {'route': 'theory'}, 'theory'),
            ('请把“我想算一下我的婚恋”翻译成英语。', {'route': 'chat', 'delivery_language':'en'}, 'chat'),
            ('帮我写一句台词：“我想算一下我的婚恋”。', {'route': 'chat'}, 'chat'),
        )
        for i, (question, plan, expected) in enumerate(cases):
            with self.subTest(question=question):
                self.plan = plan
                self.send('manual', sid, f'control-{i}', question)
                payload = self.payloads[-1]
                self.assertEqual(payload['route'], expected)
                self.assertFalse(payload.get('chart_reading', {}).get('natal'))
                if 'delivery_language' in plan:
                    self.assertEqual(payload['delivery_language'], plan['delivery_language'])

    def test_missing_chart_supplies_no_natal_facts(self):
        sid = self.session('empty')
        self.plan = {'route':'personal'}
        turn = self.send('empty', sid, 'reading', QUESTION)
        self.assertEqual(turn['pillars'], {})
        payload = self.payloads[-1]
        self.assertFalse(payload['profile_saved'])
        self.assertFalse(payload.get('chart_reading', {}).get('natal'))
        self.assertNotEqual(payload.get('chart_reading', {}).get('status'), 'ready')


if __name__ == '__main__':
    unittest.main()
