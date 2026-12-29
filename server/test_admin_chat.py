"""Exercise the real chat/admin HTTP handlers with disposable local accounts and a test DB."""
import base64
import contextlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import identity
import admin_chat
import advisory
import server
import storage
import usage_meter


def basic(name, password):
    return 'Basic ' + base64.b64encode((name + ':' + password).encode()).decode()


class AdminChatTest(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.object(storage, 'DB', root / 'fixture.sqlite'))
        self.stack.enter_context(patch.object(server, 'ATTEMPTS', {}))
        self.username = '测试账号'
        self.phone = '+12025550112'
        self.userpass = 'synthetic-fixture-password'
        storage.initialize()
        with contextlib.closing(storage.conn()) as con, con:
            self.admin_username = 'fixtureManager'; self.admin_password = 'private-fixture-admin'
            owner_credentials={'username':self.admin_username,'phone':'+12025550111','password':self.admin_password}
            identity.set_owner(con,owner_credentials)
            owner=identity.login(con,owner_credentials,None)
            self.admin='Bearer '+owner['token']
            identity.register(con,{'username':self.username,'phone':self.phone,'password':self.userpass,
                'consent':True,'privacy_version':identity.PRIVACY_VERSION},None)
        api = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.address = api.server_address
        worker = threading.Thread(target=api.serve_forever, kwargs={'poll_interval':0.015}, daemon=True)
        worker.start()
        self.stack.callback(api.server_close)
        self.stack.callback(api.shutdown)
        self.login_ip = '203.0.113.18'
        status, _, session = self.http('POST', '/login', body={'username':self.username,'password':self.userpass,'phone':self.phone},
                                       headers={'X-Real-IP':self.login_ip, 'X-Forwarded-For':'192.0.2.99'})
        self.assertEqual(status, 200)
        self.app_token = session['token']
        self.app = 'Bearer ' + self.app_token

    def http(self, method, path, auth=None, body=None, headers=None):
        request_headers = dict(headers or {})
        if auth:
            request_headers['Authorization'] = auth
        if body is not None:
            request_headers['Content-Type'] = 'application/json'
        con = http.client.HTTPConnection(*self.address, timeout=5)
        try:
            con.request(method, server.PREFIX + path,
                        None if body is None else json.dumps(body).encode(), request_headers)
            response = con.getresponse()
            raw = response.read()
            content = json.loads(raw) if response.headers.get_content_type() == 'application/json' else raw.decode()
            return response.status, response.headers, content
        finally:
            con.close()

    def page(self, path='/admin/turns', **filters):
        if filters:
            path += '?' + urlencode(filters)
        status, headers, data = self.http('GET', path, self.admin)
        self.assertEqual((status, headers.get('Cache-Control')), (200, 'no-store'))
        return data

    def new_conversation(self, title='fixture'):
        status, _, created = self.http('POST', '/conversations', self.app, {'title':title})
        self.assertEqual(status, 200)
        return created['conversation']['id']

    def test_independent_admin_auth_and_no_store(self):
        for route in ('/admin/chat','/admin/turns','/admin/logins','/admin/chat/logins'):
            for auth in (None, self.app, basic(self.username, self.userpass), basic(self.admin_username, 'wrong')):
                with self.subTest(route=route, scheme=(auth or '').partition(' ')[0]):
                    status, headers, reply = self.http('GET', route, auth)
                    expected=(403,'admin_only') if auth==self.app else (401,'session_required')
                    self.assertEqual((status,reply['error']['code']),expected)
                    self.assertEqual(headers['Cache-Control'],'no-store')
                    self.assertIsNone(headers['WWW-Authenticate'])
                    self.assertNotIn(self.username, str(reply))
            for method in ('POST','PUT','DELETE'):
                self.assertEqual(self.http(method, route, self.admin)[0], 405)
        status, headers, _ = self.http('GET', '/admin/chat', self.admin)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), 'text/html')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['Referrer-Policy'], 'no-referrer')
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertEqual(self.http('GET','/me',self.admin)[2]['role'], 'admin')
        logins=self.page('/admin/logins',account=self.username)['logins']
        self.assertEqual(len(logins),2)
        self.assertEqual(logins[0]['ip'], self.login_ip)
        self.assertEqual(set(logins[0]), {'ip','account','at'})
        self.assertEqual(admin_chat.source_ip('198.51.100.1',
                             {'X-Real-IP':'192.0.2.11', 'X-Forwarded-For':'192.0.2.12'}), '198.51.100.1')

    def test_admin_logout_revokes_archive_access_and_old_basic_is_disabled(self):
        self.assertEqual(self.http('GET','/admin/turns',self.admin)[0],200)
        self.assertEqual(self.http('GET','/admin/turns',basic(self.admin_username,self.admin_password))[0],401)
        self.assertEqual(self.http('POST','/logout',self.admin)[0],200)
        self.assertEqual(self.http('GET','/admin/turns',self.admin)[0],401)

    def test_public_recovery_limits_and_retired_credentials(self):
        body={'username':self.username,'phone':self.phone,'message':'请求核对'}
        for path in ['/admin-activation','/account/recover']:
            self.assertEqual(self.http('POST',path,body={})[0],410)
        for _ in range(5):
            status,_,response=self.http('POST','/account/recovery-requests',body=body)
            self.assertEqual((status,response),(200,{'ok':True}))
        self.assertEqual(self.http('POST','/account/recovery-requests',body=body)[0],429)
        req=self.page('/manage/recovery-requests')['items'][0]
        self.assertEqual(self.http('GET','/manage/recovery-requests',self.app)[0],403)
        path='/manage/recovery-requests/'+req['id']+'/resolve'
        self.assertEqual(self.http('POST',path,self.app,{'new_password':'unused-test-new'})[0],403)
        self.assertEqual(self.http('POST',path,self.admin,{'new_password':'fixture-new-password'})[2],{'ok':True})
        self.assertEqual(self.http('GET','/me',self.app)[0],401)
        self.assertEqual(self.http('POST','/login',body=body|{'password':'fixture-new-password'})[0],200)

    def test_retry_metering_chart_at_send_time_and_cascade(self):
        cid = self.new_conversation()
        chart = dict(year='己卯', month='丙子', day='戊午', hour='戊午')
        flow = dict(luck='甲戌', year='丙午', month='己亥', day='庚戌', hour='甲申')
        profile = dict(calendar='solar',gender='male',year=2000,month=1,day=1,leap_month=False,
                       hour_known=True,hour=12,minute=0,birthplace='上海',birth_timezone='Asia/Shanghai',birth_longitude=121.47,pillars=chart)
        self.assertEqual(self.http('PUT','/profile',self.app,{'profile':profile})[0],200)
        observed = '2026-12-02T16:28:00+08:00'
        body = {'client_id':'try-1','content':'fixture chat','analysis_input':{
            'schema':'core-yongshen-input-0.1','input_origin':'external_pillars','pillars':chart,
            'samples':[{'at':observed,'pillars':flow}]}}
        status_log = []
        def run_answer(*args, **kwargs):
            result = advisory.model_json('fixture', {}, 'answer')
            return result['answer'], []
        first = {'choices':[{'finish_reason':'length'}],
                 'usage':{'prompt_tokens':4,'completion_tokens':2,'total_tokens':6}}
        second = {'choices':[{'finish_reason':'stop','message':{'content':'{"answer":"fixture reply"}'}}],
                  'usage':{'prompt_tokens':9,'completion_tokens':5,'total_tokens':14}}
        msg_path = '/conversations/' + cid + '/messages'
        msg_ip = '198.51.100.17'
        with (patch.object(advisory,'answer',side_effect=run_answer),
              patch.object(advisory,'private_file',return_value='unused'),
              patch.object(advisory,'remote',side_effect=[first,second]) as model):
            for _ in range(3):
                status, _, reply = self.http('POST',msg_path,self.app,body,{'X-Real-IP':msg_ip})
                status_log.append(status)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(status_log, [502,200,200])
            self.assertEqual(reply['message']['content'], 'fixture reply')
        revised = dict(profile, pillars=dict(chart, day='庚寅'))
        self.assertEqual(self.http('PUT','/profile',self.app,{'profile':revised})[0],200)
        self.assertEqual(self.http('POST','/logout',self.app)[0],200)
        turns = self.page(account=self.username, conversation_id=cid)['turns']
        self.assertEqual(len(turns),1)
        turn = turns[0]
        self.assertEqual((turn['account'],turn['user']['content'],turn['assistant']['content']),
                         (self.username,'fixture chat','fixture reply'))
        failed, success = turn['attempts']
        self.assertEqual([x['status'] for x in turn['attempts']], ['failed','completed'])
        self.assertEqual(failed['error_code'], 'model_response')
        self.assertEqual([x['usage']['total_tokens'] for x in turn['attempts']], [6,14])
        for attempt in (failed,success):
            self.assertEqual(attempt['chart']['natal'], chart)
            self.assertEqual(attempt['chart']['submitted_natal'], chart)
            self.assertEqual(attempt['chart']['flow'], flow)
            self.assertEqual(attempt['chart']['observation_at'], observed)
            self.assertEqual(attempt['request_ip'], msg_ip)
            self.assertEqual(attempt['login_ip'], self.login_ip)
            self.assertEqual(attempt['login_at'], self.page('/admin/logins')['logins'][0]['at'])
            self.assertGreaterEqual(attempt['response_ms'],0)
            self.assertIsNotNone(attempt['finished_at'])
        _,_,new_login = self.http('POST','/login',body={'username':self.username,'password':self.userpass,'phone':self.phone})
        self.assertEqual(self.http('DELETE','/conversations/'+cid, 'Bearer '+new_login['token'])[0],200)
        self.assertFalse(self.page()['turns'])
        with contextlib.closing(storage.conn()) as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM chat_attempts').fetchone()[0],0)
            self.assertEqual(con.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_streamed_turn_telemetry_is_visible_only_to_admin(self):
        cid = self.new_conversation()
        def answer(*args, on_delta, **kwargs):
            use = usage_meter.start_call('answer', 'synthetic-stream')
            on_delta('合成')
            on_delta('流式回答')
            usage_meter.record_usage(use, {'prompt_tokens':8, 'completion_tokens':3})
            return '合成流式回答', []
        with patch.object(advisory,'answer',side_effect=answer):
            status, headers, events = self.http('POST','/conversations/'+cid+'/messages',self.app,
                         {'client_id':'stream','content':'合成问题'}, {'Accept':'text/event-stream'})
        self.assertEqual((status, headers.get_content_type()), (200, 'text/event-stream'))
        self.assertIn('event: delta', events)
        self.assertIn('event: done', events)
        self.assertNotIn('total_tokens', events)
        self.assertNotIn('login_ip', events)
        turn = self.page()['turns'][0]
        self.assertEqual(turn['assistant']['content'],'合成流式回答')
        self.assertEqual(turn['attempts'][0]['usage']['total_tokens'], 11)

    def test_login_attribution_is_specific_to_the_session(self):
        cid = self.new_conversation()
        status, _, _ = self.http('POST','/login',body={'username':self.username, 'password':self.userpass,'phone':self.phone},
                                 headers={'X-Real-IP':'192.0.2.17'})
        self.assertEqual(status, 200)
        older_session = 'issued-before-login-telemetry'
        with contextlib.closing(storage.conn()) as con, con:
            con.execute('INSERT INTO sessions SELECT ?,id,? FROM accounts WHERE username=?',
                        (storage.token_hash(older_session), 4102444800, self.username))
        with patch.object(advisory,'answer',return_value=('local reply', [])):
            for client, tok in [('original',self.app),('legacy','Bearer '+older_session)]:
                status, _, _ = self.http('POST','/conversations/'+cid+'/messages',tok,
                                         {'client_id':client,'content':'fixture'}, {'X-Real-IP':'198.51.100.24'})
                self.assertEqual(status, 200)
        rows = {r['client_id']: r['attempts'][0] for r in self.page()['turns']}
        self.assertEqual(rows['original']['login_ip'], self.login_ip)
        self.assertIsNone(rows['legacy']['login_ip'])
        self.assertIsNone(rows['legacy']['login_at'])
        self.assertEqual(rows['legacy']['request_ip'], '198.51.100.24')
        self.assertEqual(rows['legacy']['usage']['status'], 'no_calls')

    def test_legacy_history_date_boundaries_and_cursor(self):
        cid = self.new_conversation()
        # These messages predate per-request telemetry; seed the same archive shape as a legacy installation.
        with contextlib.closing(storage.conn()) as con, con:
            for idx, stamp in enumerate(('2026-12-04T15:59:59Z','2026-12-04T16:00:00Z',
                                         '2026-12-05T15:59:59Z','2026-12-05T16:00:00Z')):
                for role in ('user','assistant'):
                    con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',(
                        str(uuid.uuid4()),cid,str(idx),role,f'{role}-{idx}','[]',stamp))
        day = {'account':self.username,'from':'2026-12-05','to':'2026-12-05','limit':1}
        first = self.page(**day)
        self.assertIsNotNone(first['next_cursor'])
        second = self.page(**day, cursor=first['next_cursor'])
        self.assertIsNone(second['next_cursor'])
        self.assertEqual([p['turns'][0]['client_id'] for p in (first,second)], ['2','1'])
        self.assertEqual(first['turns'][0]['attempts'], [])
        self.assertEqual(first['turns'][0]['assistant']['content'],'assistant-2')
        self.assertEqual(self.page(account='missing')['turns'],[])
        self.assertEqual(self.page('/admin/logins', account='missing')['logins'],[])
        for bad in ('limit=999','cursor=-1','limit=1&limit=2','from=not-a-date','account=x&password=x'):
            self.assertEqual(self.http('GET','/admin/turns?'+bad,self.admin)[0],400)

    def test_admin_app_archive_search_images_and_private_history(self):
        cid = self.new_conversation('叠山')
        user, answer, pending = (str(uuid.uuid4()) for _ in range(3))
        with contextlib.closing(storage.conn()) as con, con:
            for mid, key, role, text in ((user, '1', 'user', '两人合盘'), (answer, '1', 'assistant', '相处建议'),
                                         (pending, '2', 'user', '还在吗')):
                con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',
                            (mid, cid, key, role, text, '[]', storage.stamp()))
            storage.save_images(con, user, ['private-hash']*4, [b'jpg1', b'jpg2', b'jpg3', b'jpg4'])
            con.execute("INSERT INTO answer_modes VALUES(?,'tianji')", (answer,))
            con.execute('INSERT INTO feng_shui_details VALUES(?,?,?)', (answer, '详细推演'*200, 'professional'))
        first = self.page(full=1, limit=1)
        self.assertEqual(first['total'], 2)
        self.assertIsNone(first['turns'][0]['assistant'])
        second = self.page(full=1, cursor=first['next_cursor'])
        self.assertEqual(second['total'], 2)
        turn, = second['turns']
        self.assertEqual((turn['id'], turn['phone']), (user, self.phone))
        self.assertNotIn('private-hash', str(second))
        self.assertEqual(turn['assistant']['answer_mode'], 'tianji')
        self.assertEqual(turn['assistant']['detail'], '详细推演'*200)
        for term in (self.phone, '试账', '叠山', '合盘', '相处建议', '推演'):
            filtered = self.page(full=1, q=term, images=1, conversation_id=cid)
            self.assertEqual((filtered['total'], filtered['turns']), (1, [turn]))
        self.assertEqual(self.page(full=1, q='%')['total'], 0)
        login = self.page('/admin/logins', full=1, q=self.login_ip)
        self.assertEqual(login['total'], 1)
        self.assertEqual(login['logins'][0]['account_id'], turn['account_id'])
        self.assertEqual(login['logins'][0]['phone'], self.phone)
        self.assertNotIn(self.app_token, str(login))
        logins = self.page('/admin/logins', full=1, q=self.phone, limit=1)
        older = self.page('/admin/logins', full=1, q=self.phone, cursor=logins['next_cursor'])
        self.assertEqual(older['total'], 2)
        self.assertNotEqual(logins['logins'][0]['id'], older['logins'][0]['id'])
        route = '/manage/users/' + turn['account_id'] + '/conversations/' + cid + '/messages'
        history = self.page(route, limit=1)
        images = turn['user']['image_ids']
        self.assertEqual(len(images), 4)
        self.assertEqual(history['items'][0]['image_ids'], images)
        details = self.page(route, cursor=history['next_cursor'])['items'][0]
        self.assertEqual(details['detail'], turn['assistant']['detail'])
        self.assertEqual(details['answer_mode'], 'tianji')
        for i, image_id in enumerate(images, 1):
            image_path = '/admin/chat/images/' + image_id
            status, headers, data = self.http('GET', image_path, self.admin)
            self.assertEqual((status, headers['Cache-Control'], data), (200, 'no-store', f'jpg{i}'))
            self.assertEqual(self.http('GET', image_path, self.app)[0], 403)
        for path in ('/admin/turns?full=1', '/admin/logins?full=1', route):
            self.assertEqual(self.http('GET', path, self.app)[0], 403)

    def test_report_accounts_and_image_turns(self):
        first, second = self.new_conversation(), self.new_conversation()
        with contextlib.closing(storage.conn()) as con, con:
            def report(**filters):
                return admin_chat.read_report(con, urlencode(filters))[0]

            self.assertEqual(report(), dict(accounts=[], totals=dict(accounts=0, questions=0, images=0),
                                            next_cursor=None))
            latest = '2026-12-05T15:59:59Z'
            earlier = '2026-12-04T15:59:59Z'
            con.execute("INSERT INTO conversations SELECT 'other',id,'test',?,? FROM accounts WHERE username=?",
                        (latest, latest, self.admin_username))
            for mid, cid, role, at in [('photo', first, 'user', latest), ('other-user', 'other', 'user', latest),
                                       ('reply', first, 'assistant', latest), ('text', second, 'user', earlier)]:
                con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',
                            (mid, cid, 'pair', role, 'private text', '[]', at))
            con.execute('INSERT INTO chat_images VALUES(?,?,?)', ('photo', 'private digest', b'private jpeg'))
            for _ in range(2):
                admin_chat.begin_attempt(con, 'photo', self.app_token, self.login_ip, latest, {})

            # Deny reads of private fields even if the query were to discard them later.
            def authorize(action, table, column, *_):
                if action == sqlite3.SQLITE_READ and (table in ('chat_attempts', 'chat_logins')
                        or column in ('content', 'title', 'digest', 'jpeg')):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            con.set_authorizer(authorize)
            one = report(limit=1)
            self.assertTrue(one['next_cursor'])
            two = report(limit=1, cursor=one['next_cursor'])
            self.assertIsNone(two['next_cursor'])
            for page in (one, two):
                self.assertEqual(page['totals'], dict(accounts=2, questions=3, images=1))
            self.assertEqual({p['accounts'][0]['account'] for p in (one, two)}, {self.username, self.admin_username})
            pictured = report(images=1)
            self.assertEqual(pictured['accounts'], [dict(account=self.username, questions=2,
                              conversations=2, images=1, latest=latest)])
            self.assertEqual(pictured['totals'], dict(accounts=1, questions=2, images=1))
            self.assertEqual(report(q='试账'), pictured)
            self.assertEqual(report(q='%')['accounts'], [])
            day = report(q='测试', **{'from':'2026-12-05', 'to':'2026-12-05'})
            self.assertEqual(day['totals'], dict(accounts=1, questions=1, images=1))
            self.assertEqual(report(to='2026-12-04', images=1)['accounts'], [])
            con.set_authorizer(None)

            detail = report(account=self.username, limit=1)
            turn = detail['turns'][0]
            self.assertEqual(turn['user']['image_id'], 'photo')
            self.assertEqual(len(turn['attempts']), 2)
            self.assertNotIn('private jpeg', str(detail))
            self.assertNotIn('private digest', str(detail))
            older = report(account=self.username, cursor=detail['next_cursor'])
            self.assertEqual(older['turns'][0]['conversation_id'], second)
            self.assertNotIn('image_id', older['turns'][0]['user'])
            self.assertEqual(report(account=self.username, images=1)['turns'], [turn])
            self.assertEqual(report(conversation_id=first, images=1)['turns'], [turn])
            self.assertEqual(report(account=self.admin_username, images=1)['turns'], [])
            legacy, _ = admin_chat.read_page(con, 'turns', 'conversation_id=' + first)
            self.assertEqual(legacy['turns'][0]['user'], dict(at=latest, content='private text'))
            with self.assertRaises(storage.Fault):
                report(images=2)
