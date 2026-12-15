"""论道 storage regression tests with a real SQLite file and stub model calls."""
from contextlib import closing
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import dao_store as dao
import lab_store
import storage as db
import usage_meter


BIRTH = dict(calendar='solar', year=2000, month=1, day=1, leap_month=False, hour_known=True,
             hour=12, minute=0, gender='female', birth_country='CN', birth_province='上海市',
             birth_city='上海市', birth_district='黄浦区')
MANUAL = dict(name='甲', gender='male', pillars=['丙戌', '庚子', '己亥', '癸酉'])
MESSAGE = dict(client_id='m1', content='子辰半合怎么理解？', input_mode='voice',
               at='2028-05-12T02:00:00Z', timezone='Asia/Shanghai')
ANSWER = dict(assistant='先看地支。', citations=[{'id': 'C1'}], insights={'topic': '合'},
              evidence={'display': {'rule': '子辰'}, 'version': 'test'})


class DaoStoreTest(unittest.TestCase):
    def setUp(self):
        path = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(db, 'DB', Path(path) / 'dao.sqlite'))
        self.con = self.enterContext(closing(db.conn()))
        self.con.executescript(db.SCHEMA)
        lab_store.initialize(self.con)
        dao.initialize(self.con)
        self.saved = json.dumps(dict(BIRTH, birth_timezone='Asia/Shanghai', birth_address='app-secret'))
        with self.con:
            self.con.executemany('INSERT INTO accounts(id,username,password_digest,profile) VALUES(?,?,?,?)',
                                 [('a','tester','x',self.saved), ('b','reader','y',None)])
        self.answer = Mock(return_value=ANSWER)
        self.enterContext(patch.dict(sys.modules, {'dao_dialogue': SimpleNamespace(answer=self.answer)}))

    def create(self, *people, account='a'):
        return dao.create_session(self.con, account, dict(mode='pair' if len(people)==2 else 'basic',
                                                        people=list(people) or [MANUAL]))['session']

    def assert_fault(self, code, func, *args, **kwargs):
        with self.assertRaises(db.Fault) as caught:
            func(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_gates_for_charts_and_unknown_hour(self):
        self.assertEqual(self.create(MANUAL | {'pillars': MANUAL['pillars'][:3]})['people'][0]['pillars'],
                         MANUAL['pillars'][:3])
        for hour in ('甲子', '丙子'):
            self.create(MANUAL | {'pillars': [*MANUAL['pillars'][:3], hour]})
        for raw in (['丙辰','甲子','己亥'], ['丙辰','庚子','己亥','乙酉'], ['丙辰','庚子','己子'], ['', '', '']):
            self.assert_fault('invalid_pillars', self.create, MANUAL | {'pillars': raw})
        self.assert_fault('invalid_person', self.create, MANUAL | {'profile': True})
        self.assert_fault('invalid_people', dao.create_session, self.con, 'a', dict(mode='pair', people=[MANUAL]))
        self.assert_fault('missing_profile', self.create, {'profile': True}, account='b')
        self.assert_fault('duplicate_name', self.create, MANUAL, MANUAL)

    def test_profile_snapshot_birth_privacy_and_scope(self):
        session = self.create({'name':'一', 'profile':True}, {'name':'二', 'birth':BIRTH | {'hour_known':False}})
        sid = session['id']
        left, right = session['people']
        self.assertEqual(left['pillars'], ['己卯','丙子','戊午','戊午'])
        self.assertEqual(right['pillars'], left['pillars'][:3])
        self.assertNotIn('birth', left)
        self.assertIn('birth', right)
        self.assertNotIn('app-secret', self.con.execute('SELECT people FROM dao_sessions').fetchone()[0])
        self.assertEqual(dao.list_sessions(self.con, 'b')['total'], 0)
        self.assert_fault('session_not_found', dao.get_session, self.con, 'b', sid)
        self.assert_fault('session_not_found', dao.send_turn, self.con, 'b', sid, MESSAGE)
        self.assert_fault('session_not_found', dao.update_title, self.con, 'b', sid, {'title':'edit'})
        for public in (dao.list_sessions(self.con, 'a')['sessions'][0],
                       dao.get_session(self.con, 'b', sid, all_users=True)['session'],
                       dao.get_session(self.con, 'a', sid, export=True)['session']):
            self.assertEqual(public['username'], 'tester')
            for p in public['people']:
                self.assertEqual(set(p), {'source','name','gender','pillars'})
        with self.con:
            self.con.execute("UPDATE accounts SET profile=NULL WHERE id='a'")
        dao.send_turn(self.con, 'a', sid, MESSAGE)
        people = self.answer.call_args.args[0]
        self.assertEqual(people[0]['profile']['year'], 2000)
        self.assertIsNone(people[1]['profile'])
        self.assertNotIn('birth', people[1])
        self.assertNotIn('birth_address', people[0]['profile'])
        self.assertEqual(self.con.execute('SELECT count(*) FROM lab_sessions').fetchone()[0], 0)
        self.assertEqual(self.con.execute('SELECT count(*) FROM conversations').fetchone()[0], 0)

    def test_disagreeing_saved_chart_does_not_borrow_luck(self):
        saved = json.loads(self.saved) | {'pillars': dict(zip(lab_store.POSITIONS, MANUAL['pillars']))}
        with self.con:
            self.con.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(saved),))
        sid = self.create({'profile': True})['id']
        dao.send_turn(self.con, 'a', sid, MESSAGE)
        self.assertIsNone(self.answer.call_args.args[0][0]['profile'])

    def test_paging_rename_and_reinitialize(self):
        s1 = self.create()['id']
        self.create(account='b')
        s2 = self.create()['id']
        self.create(MANUAL, {'name':'乙','birth':BIRTH})
        dao.initialize(self.con)
        dao.update_title(self.con, 'a', s1, {'title':'改名'})
        first = dao.list_sessions(self.con, 'a', mode='basic', limit=1)
        self.assertEqual(first['total'], 2)
        self.assertEqual(first['sessions'][0]['title'], '改名')
        second = dao.list_sessions(self.con, 'a', mode='basic', limit=1, cursor=first['next_cursor'])
        self.assertEqual(second['sessions'][0]['id'], s2)
        self.assertIsNone(second['next_cursor'])
        self.assertEqual(dao.list_sessions(self.con, 'b', all_users=True)['total'], 4)
        self.assert_fault('invalid_page', dao.list_sessions, self.con, 'a', cursor='x')

    def test_usage_history_scoped_export_and_retry(self):
        sid = self.create()['id']
        def reply(*args):
            usage_meter.record_usage(usage_meter.start_call('dao','stub'), {'prompt_tokens':5, 'completion_tokens':4})
            return ANSWER
        self.answer.side_effect = reply
        turn = dao.send_turn(self.con, 'a', sid, MESSAGE)
        self.assertEqual(turn['at'], '2028-05-12T10:00:00+08:00')
        self.assertEqual(turn['usage']['total_tokens'], 9)
        self.assertEqual(turn['input_mode'], 'voice')
        self.assertGreaterEqual(turn['response_ms'], 0)
        self.assertEqual(turn['display'], ANSWER['evidence']['display'])
        self.assertNotIn('evidence', turn)
        self.assertEqual(dao.get_session(self.con, 'b', sid, all_users=True, export=True)['turns'][0]['evidence'],
                         ANSWER['evidence'])
        self.assertEqual(dao.send_turn(self.con, 'a', sid, MESSAGE), turn)
        self.assert_fault('client_conflict', dao.send_turn, self.con, 'a', sid, MESSAGE | {'content':'另一条'})
        self.answer.assert_called_once()
        dao.send_turn(self.con, 'a', sid, dict(client_id='m2', content='庚子月呢？', input_mode='mixed'))
        self.assertEqual(self.answer.call_args.args[4], [{'user': MESSAGE['content'], 'assistant': ANSWER['assistant'],
                                                         'insights': ANSWER['insights']}])
        dao.send_turn(self.con, 'a', self.create()['id'], MESSAGE)
        self.assertEqual(self.answer.call_args.args[4], [])

    def test_invalid_time_and_input_rejected_before_model(self):
        sid = self.create()['id']
        for changes, code in (({'at':'2026-12-10T01:00'}, 'invalid_at'), ({'timezone':'bad'}, 'invalid_timezone'),
                              ({'input_mode':'audio'}, 'invalid_input_mode')):
            self.assert_fault(code, dao.send_turn, self.con, 'a', sid, MESSAGE | changes)
        self.answer.assert_not_called()
        self.assertFalse(dao.get_session(self.con, 'a', sid)['turns'])

    def test_auth_expiry_and_safe_retry(self):
        sid = self.create()['id']
        check = Mock(side_effect=[None, db.Fault(401, 'expired', '过期')])
        self.assert_fault('expired', dao.send_turn, self.con, 'a', sid, MESSAGE, check_access=check)
        failed = dao.get_session(self.con, 'a', sid)['turns'][0]
        self.assertIsNone(failed['assistant'])
        self.assertEqual(failed['error_code'], 'expired')
        self.assertEqual(failed['user'], MESSAGE['content'])
        done = dao.send_turn(self.con, 'a', sid, dict(client_id='m1', content=MESSAGE['content']))
        self.assertEqual((done['id'], done['at']), (failed['id'], failed['at']))
        self.assertIsNone(done['error_code'])
        self.assertEqual(dao.get_session(self.con, 'a', sid)['session']['turn_count'], 1)

    def test_other_connection_sees_running_recovery_cancels_stale_write(self):
        sid = self.create()['id']
        def recover(*args):
            with closing(db.conn()) as other:
                self.assertEqual(dao.get_session(other, 'a', sid)['turns'][0]['status'], 'running')
                self.assert_fault('session_busy', dao.send_turn, other, 'a', sid, MESSAGE | {'client_id':'m2'})
                with other:
                    dao.recover_attempts(other)
            return ANSWER
        self.answer.side_effect = recover
        self.assert_fault('turn_replaced', dao.send_turn, self.con, 'a', sid, MESSAGE)
        failed = dao.get_session(self.con, 'a', sid)['turns'][0]
        self.assertEqual(failed['error_code'], 'interrupted')
        self.answer.side_effect = None
        dao.send_turn(self.con, 'a', sid, MESSAGE | {'client_id':'m2'})
        self.assertEqual(self.answer.call_args.args[4], [])
        self.assert_fault('turn_superseded', dao.send_turn, self.con, 'a', sid, MESSAGE)

    def test_empty_answer_and_retry_preserve_turn_and_original_observation(self):
        sid = self.create()['id']
        self.answer.side_effect = [ANSWER | {'assistant':' '}, ANSWER]
        self.assert_fault('empty_answer', dao.send_turn, self.con, 'a', sid, MESSAGE)
        failed = dao.get_session(self.con, 'a', sid)['turns'][0]
        self.assertEqual((failed['status'], failed['error_code']), ('failed', 'empty_answer'))
        self.assert_fault('client_conflict', dao.send_turn, self.con, 'a', sid,
                          MESSAGE | {'at': '2028-05-12T02:00:01Z'})
        done = dao.send_turn(self.con, 'a', sid, MESSAGE)
        self.assertEqual((done['status'], done['id'], done['at']), ('completed', failed['id'], failed['at']))
        self.assertEqual(self.answer.call_count, 2)
