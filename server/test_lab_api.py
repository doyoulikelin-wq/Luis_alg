"""Exercise the browser testing API, isolation, restart durability and administrator exports."""
import contextlib
import http.client
import json
import tempfile
import threading
import unittest
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import identity
import lab_api
import lab_store
import server
import storage

HOST = 'lab.example.test'
BASE = '/guiguillm/api/'


class LabHTTP(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(storage, 'DB', root / 'test.sqlite'))
        stack.enter_context(patch.object(server, 'ATTEMPTS', {}))
        storage.initialize()
        self.owner = {'phone': '+12025550158', 'username': 'labowner', 'password': 'temporary-owner'}
        self.tester = {'phone': '+12025550159', 'username': 'reviewer', 'password': 'temporary-tester'}
        with contextlib.closing(storage.conn()) as con:
            identity.set_owner(con, self.owner)
        api = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.address = api.server_address
        stack.callback(api.server_close)
        worker = threading.Thread(target=api.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        worker.start()
        stack.callback(api.shutdown)

    def http(self, method, path, data=None, cookie=None, origin='https://' + HOST, bearer=None):
        headers = {'Host': HOST, 'Origin': origin}
        if cookie:
            headers['Cookie'] = cookie
        if bearer:
            headers['Authorization'] = 'Bearer ' + bearer
        body = None
        if data is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(data).encode()
        with contextlib.closing(http.client.HTTPConnection(*self.address, timeout=5)) as conn:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            raw = response.read().decode()
            if response.headers.get_content_type() == 'application/json':
                raw = json.loads(raw)
            return response.status, response.headers, raw

    def sign(self, endpoint, data):
        status, headers, user = self.http('POST', BASE + endpoint, data)
        self.assertEqual(status, 200, user)
        self.assertNotIn('token', user)
        cookies = SimpleCookie(headers['Set-Cookie'])
        cookie = cookies[lab_api.COOKIE]
        self.assertTrue(cookie['httponly'] and cookie['secure'])
        self.assertEqual(cookie['samesite'], 'Strict')
        self.assertEqual(cookie['path'], '/guiguillm/')
        self.assertEqual(int(cookie['max-age']), 8 * 3600)
        return cookie.OutputString(attrs=[]), user['user']

    def ok(self, method, path, cookie, data=None):
        status, _, value = self.http(method, BASE + path, data=data, cookie=cookie)
        self.assertEqual(status, 200, value)
        return value

    def test_lab_session_has_fixed_eight_hour_expiry(self):
        start = 1900000000
        with patch('time.time', return_value=start) as clock:
            cookie, user = self.sign('login', self.owner)
            clock.return_value = start + 8 * 3600 - 1
            self.assertEqual(self.ok('GET', 'me', cookie)['user'], user)
            clock.return_value = start + 8 * 3600
            self.assertEqual(self.http('GET', BASE + 'me', cookie=cookie)[0], 401)

    def test_front_door_and_authentication(self):
        for path in ('/guiguillm', '/guiguillm/', '/guiguillm/lab.js', '/guiguillm/lab.css'):
            status, headers, _ = self.http('GET', path)
            self.assertEqual(status, 200)
            self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertEqual(self.http('GET', BASE + 'me')[0], 401)
        self.assertEqual(self.http('POST', BASE + 'register', self.tester, origin='https://other.test')[0], 403)
        cookie, user = self.sign('register', self.tester | {'role':'admin'})
        self.assertEqual(user['role'], 'user')
        self.assertEqual(self.ok('GET', 'me', cookie)['user'], user)
        self.assertEqual(self.http('GET', BASE + 'admin/export', cookie=cookie)[0], 403)
        token = SimpleCookie(cookie)[lab_api.COOKIE].value
        self.assertEqual(self.http('GET', server.PREFIX + '/me', bearer=token)[0], 401)
        self.assertEqual(self.http('GET', server.PREFIX + '/admin/turns', bearer=token)[0], 401)
        self.assertEqual(self.http('POST', BASE + 'logout', cookie=cookie, origin='https://other.test')[0], 403)
        self.ok('POST', 'logout', cookie, {})
        self.assertEqual(self.http('GET', BASE + 'me', cookie=cookie)[0], 401)
        self.sign('login', self.tester)
        with contextlib.closing(storage.conn()) as con:
            app = identity.login(con, self.tester, None)['token']
        self.assertEqual(self.http('GET', BASE + 'me', cookie=lab_api.COOKIE+'='+app)[0], 401)

    def test_cross_account_review_export_and_isolation(self):
        tester, _ = self.sign('register', self.tester)
        owner, _ = self.sign('login', self.owner)
        app = self.http('POST', server.PREFIX + '/login', self.tester)[2]['token']
        profile = {'year':1999, 'month':1, 'day':15, 'hour':11, 'minute':10, 'gender':'male',
                   'calendar':'solar','leap_month':False,'hour_known':True,'birthplace':'上海',
                   'birth_timezone':'Asia/Shanghai','birth_longitude':121.47,'pillars':dict(year='戊寅',month='乙丑',day='丁卯',hour='丙午')}
        self.assertEqual(self.http('PUT', server.PREFIX + '/profile', {'profile':profile}, bearer=app)[0], 200)
        session = self.ok('POST', 'sessions', tester, {})['session']
        self.assertEqual(session['pillars'], profile['pillars'])
        path = 'sessions/' + session['id']
        other = self.ok('POST', 'sessions', owner, {})['session']['id']
        self.assertEqual(self.http('GET', BASE + 'sessions/' + other, cookie=tester)[0], 404)
        self.assertEqual(self.http('GET', BASE + path, cookie=owner)[0], 404)
        edited = dict(year='己卯',month='丙子',day='戊午',hour='戊午')
        self.ok('PUT', path+'/chart', tester, {'pillars':edited})
        self.assertEqual(self.http('GET', server.PREFIX+'/profile', bearer=app)[2]['profile'], profile)
        quote = '既辨门时更辨路，内路外路须兼顾'
        analysis = '原文😀与出处。\n\n《阳宅指南》“' + quote + '”说的是门内外的通路。'
        sources = [dict(book='阳宅指南',chapter='第五开门引路诀',source_kind='classic',quote=quote),
                   dict(book='癸癸风水规则',chapter='入口与通行',source_kind='rule')]
        with patch('advisory.model_json', side_effect=[
                {'detail':analysis,'source_ids':['entry','path']}, {'summary':'原文😀与出处。'}]):
            self.ok('POST', path+'/turns', tester, {'client_id':'test-1','content':'从风水看，入户门怎么选？'})
        turn = self.ok('GET', path, tester)['turns'][0]
        self.assertEqual(turn['assistant'], '原文😀与出处。')
        self.assertEqual(turn['detail'], analysis)
        self.assertEqual(turn['citations'], sources)
        anchor = self.ok('POST', path+'/anchors', tester, {'turn_id':turn['id'],'role':'assistant',
                         'start':2,'end':4,'quote':'😀','client_id':'ref-a'})
        self.ok('POST', path+'/comments', tester, {'turn_id':turn['id'],'content':'核对 #1 的解释',
                'refs':[anchor['number']],'client_id':'note-a'})
        storage.initialize()
        self.assertEqual(self.http('GET', server.PREFIX+'/conversations', bearer=app)[2]['conversations'], [])
        self.assertEqual(self.http('GET', BASE+'admin/'+path,cookie=tester)[0],403)
        detail = self.ok('GET','admin/'+path,owner)
        self.assertEqual(detail['comments'][0]['content'],'核对 #1 的解释')
        for route in ('admin/'+path+'/export','admin/export'):
            status, headers, exported = self.http('GET', BASE+route, cookie=owner)
            self.assertEqual(status, 200)
            self.assertIn('attachment;', headers['Content-Disposition'])
            item = next(x for x in exported['sessions'] if x['session']['id']==session['id'])
            self.assertEqual(item,detail)
            self.assertEqual(item['comments'][0]['session_id'],session['id'])
            self.assertTrue(item['comments'][0]['created_at'].endswith('Z'))
        with contextlib.closing(storage.conn()) as con:
            actions = {row[0] for row in con.execute('SELECT action FROM identity_audit')}
            self.assertTrue({'lab_read','lab_export'}.issubset(actions))
        self.assertEqual(self.ok('GET','sessions',tester)['sessions'][0]['id'],session['id'])

    def test_history_owner_edits_and_admin_review(self):
        tester, _ = self.sign('register', self.tester)
        admin, _ = self.sign('login', self.owner)
        sid = self.ok('POST', 'sessions', tester, {})['session']['id']
        path = 'sessions/' + sid
        self.ok('POST','sessions',admin,{'title':'管理员自己的测试'})
        with patch('advisory.answer', return_value=('回答甲', [])):
            turn = self.ok('POST',path+'/turns',tester,{'client_id':'turn-1','content':'这是第一问'})
        anchor = self.ok('POST',path+'/anchors',tester,{'turn_id':turn['id'],'role':'assistant',
                                                      'start':0,'end':2,'quote':'回答'})
        session = self.ok('GET',path,tester)['session']
        self.assertEqual(session['latest_activity']['number'],anchor['number'])
        self.assertEqual(session['latest_activity']['type'],'anchor')
        rename = {'title':'对照流层'}
        self.assertEqual(self.http('POST',BASE+path+'/title',rename,cookie=admin)[0],404)
        updated = self.ok('POST',path+'/title',tester,rename)['session']
        self.assertEqual(updated['title'],rename['title'])
        self.assertEqual(updated['latest_activity']['type'],'title')
        self.assertEqual(updated['first_question'],'这是第一问')
        original = self.ok('POST',path+'/comments',tester,{'turn_id':turn['id'],'content':'初评'})
        self.assertIsNone(original['edited_at'])
        edit_path = path + '/comments/' + original['id']
        change = {'content':'核对 #1','refs':[1]}
        self.assertEqual(self.http('POST',BASE+edit_path,change,cookie=admin)[0],404)
        self.assertEqual(self.http('POST',BASE+'admin/'+edit_path,change,cookie=admin)[0],405)
        self.assertEqual(self.http('POST',BASE+edit_path,change|{'refs':[9]},cookie=tester)[0],422)
        edited = self.ok('POST',edit_path,tester,change)
        self.assertEqual(edited,original|change|{'edited_at':edited['edited_at']})
        self.assertTrue(edited['edited_at'].endswith('Z'))
        self.assertEqual(self.ok('POST',edit_path,tester,change),edited)
        self.assertEqual(self.ok('GET','sessions',tester)['total'],1)
        history = self.ok('GET','admin/sessions?limit=1',admin)
        self.assertEqual(history['total'],2)
        top = history['sessions'][0]
        self.assertEqual((top['id'],top['turn_count'],top['comment_count']),(sid,1,1))
        self.assertEqual(top['latest_activity'],dict(type='comment',turn_id=turn['id'],
                                                     comment_id=edited['id'],number=None))
        entry, = self.ok('GET','admin/'+path+'/export',admin)['sessions']
        self.assertEqual(entry['comments'],[edited])
        self.assertEqual(entry['turns'],[turn])
        self.assertEqual(entry['session'],top)
        self.assertEqual(entry,self.ok('GET',path,tester))

    def test_export_includes_every_page(self):
        cookie, _ = self.sign('login', self.owner)
        token = SimpleCookie(cookie)[lab_api.COOKIE].value
        with contextlib.closing(storage.conn()) as con:
            uid = storage.authenticate(con, token, scope='lab')['id']
            for _ in range(105):
                lab_store.create_session(con, uid, {})
        page = self.ok('GET','admin/sessions?limit=7',cookie)
        self.assertEqual(len(page['sessions']),7)
        self.assertTrue(page['next_cursor'])
        self.assertEqual(self.http('GET',BASE+'admin/sessions?limit=-1', cookie=cookie)[0],400)
        result = self.ok('GET','admin/export',cookie)
        self.assertEqual(len({s['session']['id'] for s in result['sessions']}),105)


if __name__ == '__main__':
    unittest.main()
