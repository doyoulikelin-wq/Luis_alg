"""Exercise the administrator's browser entry point with a local server and synthetic accounts."""
import base64
import contextlib
import hashlib
import http.client
import json
import tempfile
import threading
import time
import unittest
import uuid
from html.parser import HTMLParser
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

import admin_chat
import identity
import server
import storage
from test_chat_images import BLACK, WHITE


REPORTS = ('/admin/chat', '/admin/chat/logins')
HOST = 'reports.example.test'
ORIGIN = 'https://' + HOST


class LoginForm(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.method = None
        self.fields = {}
        self.hidden = {}
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'form':
            self.method = attributes.get('method', 'get').lower()
            self.action = attributes.get('action', '')
        if tag == 'input' and 'name' in attributes:
            self.fields[attributes['name']] = attributes.get('type', 'text').lower()
            if self.fields[attributes['name']] == 'hidden':
                self.hidden[attributes['name']] = attributes.get('value', '')


class AdminBrowserTest(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(storage, 'DB', root / 'browser.sqlite'))
        stack.enter_context(patch.object(server, 'ATTEMPTS', {}))
        storage.initialize()
        self.owner = dict(phone='+12025550141', username='reportOwner', password='test-owner-password')
        self.member = dict(phone='+12025550142', username='reportMember', password='test-member-password')
        with contextlib.closing(storage.conn()) as con:
            identity.set_owner(con, self.owner)
            self.owner_token = identity.login(con, self.owner, None)['token']
            self.owner_id = storage.authenticate(con, self.owner_token)['id']
            self.member_token = identity.register(con, dict(self.member, consent=True,
                privacy_version=identity.PRIVACY_VERSION), None)['token']
        api = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.address = api.server_address
        stack.callback(api.server_close)
        worker = threading.Thread(target=api.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        worker.start()
        stack.callback(api.shutdown)

    def request(self, method, path, *, form=None, origin=None, cookie=None, bearer=None, json_body=None):
        headers = {'Accept': 'text/html', 'Host': HOST, 'X-Forwarded-Proto': 'https', 'X-Real-IP': '192.0.2.41'}
        body = None
        if origin:
            headers['Origin'] = origin
        if cookie:
            headers['Cookie'] = cookie
        if bearer:
            headers['Authorization'] = 'Bearer ' + bearer
        if form is not None:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
            body = urlencode(form)
        if json_body is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(json_body)
        conn = http.client.HTTPConnection(*self.address, timeout=5)
        try:
            conn.request(method, server.PREFIX + path, body, headers)
            response = conn.getresponse()
            payload = response.read()
            if response.headers.get_content_type() != 'image/jpeg':
                payload = payload.decode('utf-8')
            return response.status, response.headers, payload
        finally:
            conn.close()

    def assert_login_redirect(self, response):
        status, headers, body = response
        self.assertEqual(status, 303)
        target = urlsplit(headers['Location'])
        self.assertFalse(target.netloc)
        self.assertEqual(target.path, server.PREFIX + '/admin/login')
        self.assertNotIn('<table', body)
        return target

    def sign_in(self):
        status, headers, _ = self.request('POST', '/admin/login', form=self.owner, origin=ORIGIN)
        self.assertEqual(status, 303)
        self.assertEqual(urlsplit(headers['Location']).path, server.PREFIX + '/admin/chat')
        cookies = SimpleCookie()
        cookies.load(headers['Set-Cookie'])
        self.assertEqual(len(cookies), 1)
        value = next(iter(cookies.values()))
        self.assertTrue(value.value)
        self.assertTrue(value['secure'])
        self.assertTrue(value['httponly'])
        self.assertEqual(value['samesite'].lower(), 'strict')
        self.assertFalse(value['domain'])
        self.assertEqual(value['path'].rstrip('/'), server.PREFIX + '/admin')
        self.assertEqual(int(value['max-age']), 3600)
        return value

    def test_app_requests_roll_ninety_days_and_me_reports_expiry(self):
        start = 1900000000
        day = 86400
        with patch('time.time', return_value=start) as clock:
            status, _, body = self.request('POST', '/login', json_body=self.member)
            self.assertEqual(status, 200)
            session = json.loads(body)
            self.assertEqual(session['expires_at'], storage.stamp(start + 90 * day))
            token = session['token']
            clock.return_value = start + 89 * day
            self.assertEqual(self.request('GET', '/conversations', bearer=token)[0], 200)
            # Only a persisted renewal lets /me succeed beyond the original deadline.
            clock.return_value = start + 91 * day
            status, _, body = self.request('GET', '/me', bearer=token)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)['expires_at'], storage.stamp(start + 181 * day))
            clock.return_value = start + 180 * day
            self.assertEqual(self.request('GET', '/me', bearer=token)[0], 200)
            self.assertEqual(self.request('POST', '/logout', bearer=token)[0], 200)
            self.assertEqual(self.request('GET', '/me', bearer=token)[0], 401)

    def test_only_live_legacy_app_sessions_can_renew(self):
        deadline = 1900000000 + 72 * 3600
        with contextlib.closing(storage.conn()) as con, con:
            con.execute('UPDATE sessions SET expires=?', (deadline,))
        with patch('time.time', return_value=deadline - 1) as clock:
            status, _, body = self.request('GET', '/me', bearer=self.member_token)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)['expires_at'], storage.stamp(deadline - 1 + 90 * 86400))
            clock.return_value = deadline
            self.assertEqual(self.request('GET', '/me', bearer=self.member_token)[0], 200)
            status, _, body = self.request('GET', '/me', bearer=self.owner_token)
            self.assertEqual(status, 401)
            self.assertEqual(json.loads(body)['error']['code'], 'session_expired')

    def test_direct_navigation_and_login_form(self):
        for path in REPORTS:
            with self.subTest(path=path):
                self.assert_login_redirect(self.request('GET', path))
        status, headers, markup = self.request('GET', '/admin/login')
        self.assertEqual((status, headers.get_content_type()), (200, 'text/html'))
        self.assertIn('no-store', headers['Cache-Control'])
        form = LoginForm(markup)
        self.assertEqual(form.method, 'post')
        self.assertTrue({'phone', 'username', 'password'}.issubset(form.fields))
        self.assertEqual(form.fields['password'], 'password')

    def test_login_records_deep_link_returns_to_the_requested_report(self):
        target = self.assert_login_redirect(self.request('GET', REPORTS[1]))
        page = target.geturl()[len(server.PREFIX):]
        status, _, markup = self.request('GET', page)
        self.assertEqual(status, 200)
        form = LoginForm(markup)
        self.assertEqual(form.action, server.PREFIX + '/admin/login')
        status, headers, _ = self.request('POST', '/admin/login', form={**form.hidden, **self.owner}, origin=ORIGIN)
        self.assertEqual(status, 303)
        self.assertEqual(urlsplit(headers['Location']).path, server.PREFIX + REPORTS[1])

    def test_successful_login_html_reports_and_scope(self):
        value = self.sign_in()
        cookie = value.OutputString(attrs=[])
        for path, expected in zip(REPORTS, ('对话记录', '登录记录')):
            status, headers, markup = self.request('GET', path, cookie=cookie)
            self.assertEqual((status, headers.get_content_type()), (200, 'text/html'))
            self.assertIn(expected, markup)
            self.assertIn('no-store', headers['Cache-Control'])
        with contextlib.closing(storage.conn()) as con:
            reads = [row[0] for row in con.execute(
                "SELECT action FROM identity_audit WHERE actor=? AND action IN ('read_turns','read_logins') ORDER BY id",
                (self.owner_id,))]
            logins = con.execute('SELECT count(*) FROM chat_logins WHERE account=? AND ip=?',
                                 (self.owner_id, '192.0.2.41')).fetchone()[0]
        self.assertEqual(reads, ['read_turns', 'read_logins'])
        self.assertEqual(logins, 1)
        for path in ('/admin/turns', '/admin/logins', '/me'):
            with self.subTest(path=path):
                self.assertEqual(self.request('GET', path, cookie=cookie)[0], 401)
                self.assertEqual(self.request('GET', path, bearer=value.value)[0], 401)
        for path in REPORTS:
            self.assertEqual(self.request('GET', path, bearer=self.owner_token)[0], 200)
            self.assertEqual(self.request('GET', path, cookie=cookie, bearer=self.member_token)[0], 403)

    def image_turn(self):
        status, _, body = self.request('POST', '/conversations', bearer=self.member_token, json_body={})
        self.assertEqual(status, 200)
        thread = json.loads(body)['conversation']['id']
        message = str(uuid.uuid4())
        jpeg = base64.b64decode(BLACK)
        at = '2026-12-05T17:00:01Z'
        with contextlib.closing(storage.conn()) as con, con:
            con.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?,?)', [
                (str(uuid.uuid4()), thread, 'first', 'user', '上一条纯文字', '[]', '2026-12-05T16:00:01Z'),
                (message, thread, 'photo', 'user', '这张图是什么颜色？', '[]', at),
                (str(uuid.uuid4()), thread, 'photo', 'assistant', '图片是黑色。', '[]', at)])
            con.execute('INSERT INTO chat_images VALUES(?,?,?)', (message, hashlib.sha256(jpeg).hexdigest(), jpeg))
            admin_chat.begin_attempt(con, message, self.member_token, '192.0.2.53', at, {})
        return thread, '/admin/chat/images/' + message

    def test_account_list_and_image_turn_details(self):
        _, path = self.image_turn()
        cookie = self.sign_in().OutputString(attrs=[])
        status, _, summary = self.request('GET', '/admin/chat', cookie=cookie)
        self.assertEqual(status, 200)
        account = '/admin/chat?account=' + self.member['username']
        for item in ('<table', self.member['username'], account, '最近活跃'):
            self.assertIn(item, summary)
        self.assertIn('datetime="2026-12-05T17:00:01Z"', summary)
        self.assertRegex(summary, r'>2(?: 条)?<')
        for private in ('上一条纯文字', '这张图是什么颜色？', '图片是黑色。', '/admin/chat/images/', BLACK, '192.0.2.53'):
            self.assertNotIn(private, summary)
        status, _, detail = self.request('GET', account, cookie=cookie)
        self.assertEqual(status, 200)
        for item in ('这张图是什么颜色？', '图片是黑色。'):
            self.assertIn(item, detail)
        self.assertLess(detail.index('这张图是什么颜色？'), detail.index('上一条纯文字'))
        self.assertRegex(detail, f'<img[^>]*src="{server.PREFIX + path}"')
        self.assertNotIn(BLACK, detail)
        self.assertRegex(detail, r'(?s)<details(?![^>]*\bopen\b)[^>]*>\s*<summary[^>]*>'
                         r'(?:(?!</summary>).)*请求(?:(?!</details>).)*192\.0\.2\.53')

    def test_multiple_photos_listed_once_with_ordered_private_links(self):
        thread, first = self.image_turn()
        uid = first.rsplit('/', 1)[1]
        extra = [str(uuid.uuid4()) for _ in range(2)]
        with contextlib.closing(storage.conn()) as con, con:
            for position, value in ((3, BLACK), (2, WHITE)):
                jpeg = base64.b64decode(value)
                con.execute('INSERT INTO chat_image_extras VALUES(?,?,?,?,?)',
                            (extra[position-2], uid, position, hashlib.sha256(jpeg).hexdigest(), jpeg))
            page, _ = admin_chat.read_report(con, 'images=1')
            self.assertEqual(page['totals'], dict(accounts=1, questions=2, images=3))
            self.assertEqual(page['accounts'][0]['conversations'], 1)
        cookie = self.sign_in().OutputString(attrs=[])
        status, _, detail = self.request('GET', '/admin/chat?images=1&conversation_id=' + thread, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(detail.count('这张图是什么颜色？'), 1)
        paths = [first] + ['/admin/chat/images/' + key for key in extra]
        positions = [detail.index('src="' + server.PREFIX + path + '"') for path in paths]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(self.request('GET', paths[1], bearer=self.member_token)[0], 403)
        self.assertEqual(self.request('GET', paths[1], cookie=cookie)[2], base64.b64decode(WHITE))
        self.assertEqual(self.request('GET', paths[2], bearer=self.owner_token)[2], base64.b64decode(BLACK))

    def test_image_permissions_audit_logout_and_deletion(self):
        thread, path = self.image_turn()
        value = self.sign_in()
        cookie = value.OutputString(attrs=[])
        self.assertEqual(self.request('GET', path)[0], 401)
        self.assertEqual(self.request('GET', path, bearer=value.value)[0], 401)
        self.assertEqual(self.request('GET', path, bearer=self.member_token)[0], 403)
        self.assertEqual(self.request('GET', path, cookie=cookie, bearer=self.member_token)[0], 403)
        unknown = '/admin/chat/images/' + str(uuid.uuid4())
        self.assertEqual(self.request('GET', unknown, cookie=cookie)[0], 404)
        for count, credentials in enumerate((dict(cookie=cookie), dict(bearer=self.owner_token)), 1):
            status, headers, image = self.request('GET', path, **credentials)
            self.assertEqual((status, headers.get_content_type()), (200, 'image/jpeg'))
            self.assertIn('no-store', headers['Cache-Control'])
            self.assertEqual(image, base64.b64decode(BLACK))
            with contextlib.closing(storage.conn()) as con:
                reads = con.execute("SELECT count(*) FROM identity_audit WHERE actor=? AND action='read_chat_image'",
                                    (self.owner_id,)).fetchone()[0]
            self.assertEqual(reads, count)
        self.assertEqual(self.request('POST', '/admin/logout', cookie=cookie, form={}, origin=ORIGIN)[0], 303)
        self.assertIn(self.request('GET', path, cookie=cookie)[0], (401, 403))
        self.assertEqual(self.request('DELETE', '/conversations/' + thread, bearer=self.member_token)[0], 200)
        self.assertEqual(self.request('GET', path, bearer=self.owner_token)[0], 404)

    def test_invalid_credentials_and_cross_site_login(self):
        trials = ((dict(self.owner, password='incorrect-password'), ORIGIN),
                  (dict(self.owner, phone=self.member['phone']), ORIGIN),
                  (self.member, ORIGIN), (self.owner, 'https://foreign.example.test'))
        for credentials, origin in trials:
            with self.subTest(username=credentials['username'], origin=origin):
                status, headers, _ = self.request('POST', '/admin/login', form=credentials, origin=origin)
                self.assertIn(status, (401, 403))
                self.assertFalse(headers.get('Set-Cookie'))

    def test_logout_is_same_origin_and_revokes_replay(self):
        cookie = self.sign_in().OutputString(attrs=[])
        self.assertEqual(self.request('POST', '/admin/logout', cookie=cookie, form={},
                                      origin='https://foreign.example.test')[0], 403)
        self.assertEqual(self.request('GET', REPORTS[0], cookie=cookie)[0], 200)
        status, headers, _ = self.request('POST', '/admin/logout', cookie=cookie, form={}, origin=ORIGIN)
        self.assertEqual(status, 303)
        cleared = SimpleCookie()
        cleared.load(headers['Set-Cookie'])
        self.assertEqual(next(iter(cleared.values()))['max-age'], '0')
        self.assert_login_redirect(self.request('GET', REPORTS[0], cookie=cookie))
        self.assertEqual(self.request('GET', '/me', bearer=self.owner_token)[0], 200)

    def test_server_expiry_and_password_change_revoke_cookie(self):
        start = int(time.time())
        with patch('time.time', return_value=start) as clock:
            cookie = self.sign_in().OutputString(attrs=[])
            clock.return_value = start + 3599
            self.assertEqual(self.request('GET', REPORTS[0], cookie=cookie)[0], 200)
            clock.return_value = start + 3600
            self.assert_login_redirect(self.request('GET', REPORTS[0], cookie=cookie))
        cookie = self.sign_in().OutputString(attrs=[])
        self.assertEqual(self.request('POST', '/password', bearer=self.owner_token, json_body={
            'old_password': self.owner['password'], 'new_password': 'changed-owner-password'})[0], 200)
        self.assert_login_redirect(self.request('GET', REPORTS[1], cookie=cookie))


if __name__ == '__main__':
    unittest.main()
