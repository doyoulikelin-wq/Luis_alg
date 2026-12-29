"""Local App turns with a synthetic identity and a stand-in for the reading executor."""
import json
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

import admin_chat
import advisory
import memory_events
import server
import storage
import streaming
import test_feng_shui
from test_shape_chat import PROFILE


AT = '2026-12-20T14:30:00Z'
QUESTION = '帮我看看近来的运'
FOLLOW = '具体些，直接说我该全力做哪个'
SHORT = '先试一个有明确交付时间的小项目，留好调整余地。'
FULL = SHORT + '\n\n' + '先和负责人确认能投入的时间，做完一小步再作决定。' * 5
SCOPE = {'focus': ['chart', 'luck', 'year'], 'verified': ['chart', 'year']}


class ReadingStateTests(unittest.TestCase):
    def setUp(self):
        self.app = test_feng_shui.FengShuiTests()
        self.addCleanup(self.app.doCleanups)
        self.app.setUp()
        self.db = self.app.db
        self.clock = self.enterContext(patch.object(storage, 'stamp', return_value=AT))
        self.enterContext(patch.object(advisory, 'answer', side_effect=self.answer))
        self.set_profile(PROFILE)
        self.calls = []

    def set_profile(self, profile):
        with self.db:
            self.db.execute('UPDATE accounts SET profile=? WHERE id="a"', (json.dumps(profile),))

    def answer(self, question, memory, profile, native, *, reading_state, on_mode, on_reading, **options):
        self.calls.append(reading_state.get('prior'))
        on_mode(self.mode)
        if self.current:
            reading_state['current'] = self.current
            emit = on_reading()
            if emit:
                emit(FULL)
            return FULL, []
        return '好，接着说。', []

    def send(self, question, current=None, *, key=None, mode=None, thread='c', stream=None, **body):
        self.mode = mode or ('tianji' if current else 'renli')
        self.current = current
        return server.save_turn(self.db, 'test', 'a', thread,
                                dict(content=question, client_id=key or str(len(self.calls)), **body),
                                stream=stream)['message']

    def test_short_answer_and_verified_subset_only_no_public_state(self):
        stream = Mock(spec=server.TurnStream)
        msg = self.send(QUESTION, dict(SCOPE, verified=['chart', 'year', 'hour'], extra='not persisted'),
                        stream=stream, key='first')
        self.assertEqual((msg['content'], msg['detail']), (SHORT, FULL))
        self.assertEqual(self.send(QUESTION, key='first'), msg)
        self.send(FOLLOW, reading_state={'prior': {'question': 'forged'}})
        self.assertEqual(self.calls, [None, dict(SCOPE, gap=0, summary=SHORT, question=QUESTION, at=AT)])
        row = self.db.execute('SELECT scope_json FROM personal_readings').fetchone()
        self.assertEqual(json.loads(row[0]), SCOPE)
        admin, _ = admin_chat.read_page(self.db, 'turns', '')
        for output in (msg, stream.event.call_args_list, admin):
            for field in ('reading_state', 'scope_json', 'verified', 'not persisted'):
                self.assertNotIn(field, str(output))

    def test_three_completed_turns_at_most_and_no_inferred_verification(self):
        self.send('看看今天工作运', {'focus': ['day']})
        for gap, question in enumerate(('今天到岗了，联系人还没来。', '真烦，我白等了半天。', '为什么会这样，算一算',
                                        '再详细说说', '继续')):
            self.send(question)
            prior = self.calls[-1]
            if gap <= 3:
                self.assertEqual(prior, dict(focus=['day'], summary=SHORT, question='看看今天工作运', at=AT, gap=gap))
            else:
                self.assertIsNone(prior)

    def test_visible_projection_wins_over_stored_prose(self):
        self.send(QUESTION, SCOPE)
        select = memory_events.Recall.select

        def project(recall, rows, query, clean):
            return [dict(r, content='可见问题' if r['role']=='user' else '可见短答。')
                    for r in select(recall, rows, query, clean)]

        with patch.object(memory_events.Recall, 'select', project):
            self.send(FOLLOW)
        self.assertEqual(self.calls[-1], dict(SCOPE, gap=0, at=AT, question='可见问题', summary='可见短答。'))

    def test_only_confirmed_personal_execution_can_bind(self):
        # A late non-personal writer must not leave a pointer to an earlier plan.
        with patch.object(streaming, 'request_scope', return_value=nullcontext({'personal': False})):
            self.send(QUESTION, SCOPE)
        self.send(QUESTION, mode='tianji', reading_state={'current': SCOPE})
        self.send('翻译成英文：今天工作运', SCOPE)
        self.send('今天先不算了，安慰我', SCOPE, mode='renli')
        self.send('看看朋友的运势', SCOPE)
        self.send('接下来都别用我的档案，看看今天工作运', SCOPE)
        self.assertEqual(self.db.execute('SELECT count(*) FROM personal_readings').fetchone()[0], 0)

    def test_rollback_failure_retry_and_reply_replay(self):
        self.send(QUESTION, SCOPE)
        # Fail after writing the metadata, before the answer transaction commits.
        with patch.object(storage, 'turn_messages', side_effect=[[], RuntimeError('rollback')]):
            with self.assertRaisesRegex(RuntimeError, 'rollback'):
                self.send(FOLLOW, dict(focus=['day']), key='retry')
        self.assertEqual(self.db.execute('SELECT count(*) FROM personal_readings').fetchone()[0], 1)
        self.clock.return_value = '2026-12-20T15:01:00Z'
        self.send(FOLLOW, dict(focus=['year']), key='retry')
        self.assertEqual(self.calls[-1]['gap'], 0)
        self.send('能再具体些吗')
        self.assertEqual(self.calls[-1], dict(focus=['year'], summary=SHORT, question=FOLLOW, at=AT, gap=0))
        attempts = self.db.execute("""SELECT t.status, r.answer IS NOT NULL FROM chat_attempts t
            LEFT JOIN personal_readings r ON r.attempt=t.id ORDER BY t.id LIMIT 3""")
        self.assertEqual(list(map(tuple, attempts)), [('completed',1), ('failed',0), ('completed',1)])

    def test_verified_target_survives_a_rephrased_turn_without_copying_prose(self):
        for layer, target in (('year', '2027年'), ('month', '2027年3月'), ('month', '2027年12月')):
            with self.subTest(target=target):
                scope = dict(focus=[layer], verified=[layer], period_target=target)
                self.send(f'看看{target}的事业运', scope)
                msg = self.send('那再具体一点呢？', scope, stream=Mock(spec=server.TurnStream))
                self.assertEqual(self.calls[-1]['period_target'], target)
                self.send('我该先做什么？')
                self.assertEqual(self.calls[-1]['period_target'], target)
                self.assertNotIn('period_target', str(msg))

    def test_period_target_requires_one_canonical_verified_layer(self):
        for target in ('2027年3月', '2027年03月', '2027年0月', '2027年13月', '2027年十二流月',
                       '2027年和2028年', '2027年\n', '２０２７年', '请看2027年', ['2027年'], None):
            with self.subTest(target=target):
                current = dict(focus=['year','month'], verified=['year'] if target == '2027年3月' else ['year','month'],
                               period_target=target)
                self.assertNotIn('period_target', server._reading_scope(current))
        for checks in ({}, {'verified': []}, {'verified': ['month']}, {'verified': ['year'], 'focus': ['month']}):
            current = {'focus': ['year','month'], 'period_target': '2027年', **checks}
            self.assertNotIn('period_target', server._reading_scope(current))

    def test_topic_only_after_local_day_pillar_or_zone_change(self):
        for at, later, zone in ((AT, '2026-12-20T15:00:00Z', 'Asia/Shanghai'),
                                ('2026-12-20T15:30:00Z', '2026-12-20T16:01:00Z', 'Asia/Shanghai'),
                                (AT, AT, 'Asia/Tokyo')):
            with self.subTest(later=later, zone=zone):
                self.clock.return_value = at
                self.send(QUESTION, dict(SCOPE, period_target='2027年'))
                self.clock.return_value = later
                self.send(FOLLOW, observation_context={'timezone': zone})
                self.assertEqual(self.calls[-1], dict(focus=SCOPE['focus'], question=QUESTION, at=at, gap=0, summary=''))

    def test_scope_never_crosses_subject_profile_thread_or_explicit_stop(self):
        with self.db:
            self.db.execute("INSERT INTO conversations VALUES('d','a','新对话','0','0')")
        self.send(QUESTION, SCOPE)
        self.send(FOLLOW, thread='d')
        self.assertIsNone(self.calls[-1])
        self.set_profile(dict(PROFILE, minute=3))
        self.send(FOLLOW)
        self.assertIsNone(self.calls[-1])
        self.send(QUESTION, SCOPE)
        self.send('只看他的八字，不要用我档案', mode='tianji')
        self.assertIsNone(self.calls[-1])
        self.send(FOLLOW)
        self.assertIsNone(self.calls[-1])
        for question in ('换个话题，聊聊工作', '接下来都别用已保存的盘'):
            self.send(QUESTION, SCOPE)
            self.send(question)
            self.assertIsNone(self.calls[-1])
            self.send(FOLLOW)
            self.assertIsNone(self.calls[-1])

    def test_visible_pair_required_in_small_and_large_archive(self):
        for large in (False, True):
            if large:
                with self.db:
                    self.db.execute("INSERT INTO messages VALUES('old','c','old','user',?,'[]',?)", ('合成'*25000, AT))
            self.send(QUESTION, SCOPE)
            self.send(FOLLOW)
            self.assertEqual(self.calls[-1]['summary'], SHORT)
            with self.db:
                self.db.execute("""INSERT INTO impression_notes(account,user_message,text)
                    SELECT 'a',user_message,NULL FROM chat_attempts WHERE id=(SELECT max(attempt) FROM personal_readings)""")
            self.send(FOLLOW)
            self.assertIsNone(self.calls[-1])

    def test_old_database_reinitialization_and_cascade(self):
        self.send(QUESTION, SCOPE)
        with self.db:
            self.db.execute('DROP TABLE personal_readings')
        storage.initialize()
        storage.initialize()
        self.send(FOLLOW)
        self.assertIsNone(self.calls[-1])
        self.send(QUESTION, SCOPE)
        with self.db:
            self.db.execute('DELETE FROM chat_attempts WHERE id IN (SELECT attempt FROM personal_readings)')
        self.assertEqual(self.db.execute('SELECT count(*) FROM personal_readings').fetchone()[0], 0)
        self.send(QUESTION, SCOPE)
        with self.db:
            self.db.execute("DELETE FROM conversations WHERE id='c'")
        self.assertEqual(self.db.execute('SELECT count(*) FROM personal_readings').fetchone()[0], 0)
        self.assertFalse(self.db.execute('PRAGMA foreign_key_check').fetchall())
