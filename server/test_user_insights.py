"""Verify real SQLite account ownership, usage consent, aggregation and directory pagination."""
import concurrent.futures
import contextlib
import json
import sqlite3
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch

import identity
import storage as db
import user_insights as directory


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.override = patch.object(db, 'DB', Path(self.tmp.name) / 'test.sqlite3')
        self.override.start()
        self.addCleanup(self.override.stop)
        db.initialize()
        self.con = db.conn()
        self.addCleanup(self.con.close)
        identity.initialize(self.con)
        directory.initialize(self.con)
        self.admin, self.owner_token = self.account('Admin', '+15555550100', 'admin')
        self.a, self.token = self.account('星辰_demo', '+8613800000132')
        self.b, self.other = self.account('星辰b', '+8613800000133')
        self.payload = {'version': '1.0', 'build': '13', 'batch_id': str(uuid.uuid4()),
                        'events': [{'code': 'shape.open', 'count': 2}, {'code': 'birth.open', 'count': 1}]}

    def account(self, name, phone, role='user'):
        uid = str(uuid.uuid4())
        with self.con:
            self.con.execute('INSERT INTO accounts(id,username,password_digest,profile) VALUES(?,?,?,NULL)', (uid, name, 'never-return-digest'))
            self.con.execute("""INSERT INTO identity_accounts(account,username_key,phone,role,status,created_at,
                password_changed_at) VALUES(?,?,?,?,'active',?,?)""",
                (uid, identity.name_key(name), phone, role, db.stamp(), db.stamp()))
            token = identity.issue(self.con, uid, None)['token']
        return uid, token

    def call(self, token, verb, path, query='', body=None):
        return directory.route(self.con, token, verb, path, query, body or {})

    def directory(self, tail='', query=''):
        return self.call(self.owner_token, 'GET', '/manage/users' + tail, query)

    def fail(self, number, function, *args, **kwargs):
        with self.assertRaises(db.Fault) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.status, number)

    def seed_history(self, user, threads=1):
        profile = {'year': 2000, 'pillars': {'year': '庚辰', 'day': '甲寅'}, 'hour_known': False}
        result = []
        with self.con:
            self.con.execute('UPDATE accounts SET profile=? WHERE id=?', (json.dumps(profile), user))
            for _ in range(threads):
                tid = str(uuid.uuid4())
                result.append(tid)
                self.con.execute('INSERT INTO conversations VALUES(?,?,?,?,?)', (tid, user, '查看我的日柱', db.stamp(), db.stamp()))
                for role, text in [('user', '日柱是什么？'), ('assistant', '档案所存日柱为甲寅。')]:
                    mid = str(uuid.uuid4())
                    self.con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)', (mid, tid, 'same-turn', role, text, '[]', db.stamp()))
                    if role == 'user':
                        self.con.execute("""INSERT INTO chat_attempts(user_message,started_at,status,chart_json,response_ms)
                                           VALUES(?,?,'completed','{}',450)""", (mid, db.stamp()))
        return result

    def test_authority_and_scope(self):
        (one,) = self.seed_history(self.a)
        (two,) = self.seed_history(self.b)
        for path in ('/manage/users', f'/manage/users/{self.a}', f'/manage/users/{self.a}/conversations/{one}/messages'):
            self.fail(403, self.call, self.token, 'GET', path)
            self.fail(401, self.call, 'invalid-token', 'GET', path)
        self.fail(404, self.directory, f'/{self.a}/conversations/{two}/messages')
        self.fail(405, self.call, self.owner_token, 'POST', '/manage/users')
        self.fail(404, self.directory, '/' + str(uuid.uuid4()))
        with self.con:
            self.con.execute("UPDATE identity_accounts SET status='disabled' WHERE account=?", (self.admin,))
        self.fail(401, self.directory)

    def test_directory_and_indexed_search(self):
        (first, recent) = self.seed_history(self.a, 2)
        page = self.directory(query='limit=1')
        self.assertEqual([i['id'] for i in page['items']], [self.b])
        next_ = self.directory(query=urlencode({'limit': '1', 'cursor': page['next_cursor']}))
        self.assertEqual(next_['items'][0]['id'], self.a)
        for prefix in ('星辰_', '13800000132', '+8613800000132', self.a):
            found = self.directory(query=urlencode({'q': prefix}))
            self.assertEqual([i['id'] for i in found['items']], [self.a])
        self.assertEqual(self.directory(query='status=pending')['items'], [])
        for query in ('limit=0', 'limit=51', 'cursor=-1', 'q=a&q=b', 'status=missing', 'cursor=9223372036854775808'):
            self.fail(400, self.directory, query=query)
        data = self.directory('/' + self.a)
        self.assertEqual(data['user']['question_count'], 2)
        self.assertEqual((data['answer_count'], data['conversation_count'], data['active_days']), (2, 2, 1))
        self.assertEqual((data['login_count'], data['failed_attempt_count'], data['average_response_ms']), (1, 0, 450))
        self.assertEqual(data['profile']['pillars']['day'], '甲寅')
        self.assertNotIn('never-return-digest', json.dumps(data))
        self.assertEqual(data['password_state'], 'set')
        with self.con:
            self.con.execute('INSERT INTO identity_needs_password VALUES(?)',(self.a,))
        self.assertEqual(self.directory('/' + self.a)['password_state'], 'needs_reset')
        threads = self.directory(f'/{self.a}/conversations', 'limit=1')
        self.assertEqual(threads['items'][0]['id'], recent)
        more = self.directory(f'/{self.a}/conversations', 'cursor=' + threads['next_cursor'])
        self.assertEqual(more['items'][0]['id'], first)
        route = f'/{self.a}/conversations/{first}/messages'
        questions = self.directory(route, 'limit=1')
        answers = self.directory(route, 'cursor=' + questions['next_cursor'])
        self.assertEqual([questions['items'][0]['role'], answers['items'][0]['role']], ['user', 'assistant'])
        logins = self.directory(f'/{self.a}/logins')
        self.assertEqual(set(logins['items'][0]), {'id', 'at', 'ip'})
        audit = list(self.con.execute('SELECT actor,target,action FROM identity_audit'))
        self.assertTrue(any(r[0] == self.admin and r[1] == self.a and r[2] == 'directory_messages' for r in audit))

    def test_account_default_follows_upgrade_and_preserves_explicit_settings(self):
        def read(token, build):
            return directory.route(self.con, token, 'GET', '/analytics/consent', '', {}, build)['enabled']

        for build in (None, '14', 'invalid'):
            self.assertFalse(read(self.token, build))
        self.assertFalse(self.directory('/' + self.a)['analytics_enabled'])
        self.assertTrue(read(self.token, '15'))
        self.assertTrue(self.directory('/' + self.a)['analytics_enabled'])
        self.assertTrue(read(self.token, None))
        self.assertIsNone(self.con.execute('SELECT 1 FROM usage_consent WHERE account=?',(self.a,)).fetchone())
        self.call(self.token, 'POST', '/analytics/events', body=self.payload)
        self.call(self.token, 'PUT', '/analytics/consent', body={'enabled': False})
        with self.con:
            another_device = identity.issue(self.con, self.a, None)['token']
        self.assertFalse(read(another_device, '15'))
        self.fail(403, self.call, another_device, 'POST', '/analytics/events', body=self.payload)
        self.assertEqual(self.directory('/' + self.a)['events'], [])

        self.call(self.other, 'PUT', '/analytics/consent', body={'enabled': False})
        self.assertFalse(read(self.other, '15'))
        self.call(self.other, 'PUT', '/analytics/consent', body={'enabled': True})
        self.assertTrue(read(self.other, None))
        with contextlib.closing(db.conn()) as reopened:
            self.assertFalse(directory.consent(reopened, self.a))
            self.assertTrue(directory.consent(reopened, self.b))

    def test_consent_retry_and_purge(self):
        get = lambda: self.call(self.token, 'GET', '/analytics/consent')
        put = lambda flag: self.call(self.token, 'PUT', '/analytics/consent', body={'enabled': flag})
        post = lambda body: self.call(self.token, 'POST', '/analytics/events', body=body)
        self.assertEqual(get(), {'enabled': False})
        self.fail(403, post, self.payload)
        self.fail(422, put, 1)
        self.assertEqual(put(True), {'enabled': True})
        new = {**self.payload, 'batch_id': str(uuid.uuid4())}
        for altered in ({**new, 'text': 'extra'}, {**new, 'version': 'a'}, {**new, 'build': 13},
                        {**new, 'events': [{'code': 'unknown', 'count': 5}]},
                        {**new, 'events': [{'code': 'chat.send', 'count': True}]},
                        {**new, 'events': [{'code': 'home.open', 'count': 0}]}):
            self.fail(422, post, altered)
        post(self.payload)
        post({**self.payload, 'events': list(reversed(self.payload['events']))})
        self.fail(409, post, {**self.payload, 'build': '14'})
        def retry(_):
            with contextlib.closing(db.conn()) as con:
                return directory.route(con, self.token, 'POST', '/analytics/events', '', new)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(retry, range(4))), [{'ok': True}] * 4)
        data = self.directory('/' + self.a)
        self.assertEqual(data['events'], [{'code': 'shape.open', 'count': 4}, {'code': 'birth.open', 'count': 2}])
        self.assertEqual(data['days'], [{'day': directory.day_now().isoformat(), 'count': 6}])
        self.assertEqual(data['user']['interaction_count'], 6)
        self.assertEqual(data['last_client_version'], '1.0 (13)')
        self.assertFalse(self.directory('/' + self.b)['analytics_enabled'])
        self.fail(403, self.call, self.other, 'POST', '/analytics/events', body=self.payload)
        put(False)
        self.assertFalse(get()['enabled'])
        self.assertEqual(self.directory('/' + self.a)['events'], [])
        self.assertEqual(self.con.execute('SELECT count(*) FROM interaction_batches').fetchone()[0], 0)
        self.fail(403, post, new)


if __name__ == '__main__':
    unittest.main()
