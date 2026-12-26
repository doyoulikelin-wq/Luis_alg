"""Loopback chat API with synthetic JPEGs and stubbed model transports."""
import base64
import contextlib
import http.client
import io
import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import advisory
import advisory_prompts
import server
import storage
import streaming
from test_streaming import event, packet


# 1x1 black and white grayscale images encoded by cjpeg -optimize.
HEADER = ('/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof'
          'Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAA')
BLACK = HEADER + 'CP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AP7//2Q=='
WHITE = HEADER + 'B//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8Af3//2Q=='


def jpeg_at_size(size):
    # JPEG COM segments keep the image valid on both sides of the limit.
    raw = base64.b64decode(BLACK)
    count, rest = divmod(size - len(raw), 65536)
    def comment(n):
        return b'\xff\xfe' + (n - 2).to_bytes(2, 'big') + b'x' * (n - 4)
    return base64.b64encode(raw[:2] + comment(65536) * count + comment(rest) + raw[2:]).decode()


class ChatImageTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage, 'DB', root / 'test.sqlite'))
        storage.initialize()
        with contextlib.closing(storage.conn()) as con, con:
            for user in ('mine', 'other'):
                con.execute('INSERT INTO accounts(id,username,password_digest) VALUES(?,?,?)', (user,user,'unused'))
                con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES(?,?,'user','active')",
                            (user,user))
                con.execute('INSERT INTO sessions VALUES(?,?,?)', (storage.token_hash(user),user,int(time.time())+3600))

        self.requests = []
        def model_json(url, key, data, timeout, upstream):
            self.requests.append(data)
            result = {'route': 'chat', 'message': '黑色。', 'answer': '黑色。', 'source_ids': []}
            return {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(result)}}]}

        def model_stream(request, timeout):
            self.requests.append(json.loads(request.data))
            response = io.BytesIO((packet('黑色。') + packet(finish='stop') + 'data: [DONE]\n\n').encode())
            response.headers = http.client.HTTPMessage()
            response.headers['Content-Type'] = 'text/event-stream'
            return response

        self.enterContext(patch.object(streaming, 'PROVIDER', 'openai'))
        self.enterContext(patch.object(advisory, 'private_file', return_value='fixture'))
        self.enterContext(patch.object(advisory, 'remote', model_json))
        self.enterContext(patch.object(streaming, 'open_upstream', model_stream))
        api = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.address = api.server_address
        self.addCleanup(api.server_close)
        threading.Thread(target=api.serve_forever, kwargs={'poll_interval': .01}, daemon=True).start()
        self.addCleanup(api.shutdown)
        conversation = self.request('POST', '/conversations', {})['conversation']
        self.thread = '/conversations/' + conversation['id']
        self.messages = self.thread + '/messages'

    def request(self, method, path, body=None, *, user='mine', status=200, stream=False):
        headers = {'Authorization': 'Bearer ' + user, 'Content-Type': 'application/json'}
        if stream:
            headers['Accept'] = 'text/event-stream'
        with contextlib.closing(http.client.HTTPConnection(*self.address, timeout=5)) as conn:
            conn.request(method, server.PREFIX + path, json.dumps(body).encode() if body is not None else None, headers)
            response = conn.getresponse()
            self.assertIn(response.status, status if isinstance(status, tuple) else (status,))
            if stream:
                self.assertEqual(event(response)[0], 'start')
                delta = event(response)
                name, result = event(response)
                self.assertEqual(name, 'done')
                self.assertEqual(delta, ('delta', {'text': '黑色。', 'answer_mode': result['message']['answer_mode']}))
                return result
            if response.headers.get_content_type() == 'image/jpeg':
                self.assertIn('no-store', response.headers['Cache-Control'])
                return response.read()
            return json.loads(response.read())

    def check_image(self, question):
        parts = self.requests[-1]['messages'][-1]['content']
        self.assertIsInstance(parts, list)
        self.assertEqual([p['image_url']['url'] for p in parts if p['type'] == 'image_url'],
                         ['data:image/jpeg;base64,' + BLACK])
        text, = [p['text'] for p in parts if p['type'] == 'text']
        self.assertIn(question, text)
        self.assertNotIn(BLACK, text)

    def test_image_only_history_and_private_download(self):
        result = self.request('POST', self.messages, dict(client_id='photo', content='', image_jpeg=BLACK))
        user = result['user_message']
        self.assertEqual(user['content'], '请帮我看看这张图片。')
        self.assertEqual(result['message']['content'], '黑色。')
        self.check_image(user['content'])
        self.assertEqual(user['image_id'], user['id'])
        self.assertNotIn(BLACK, str(result))
        self.assertIsNone(result['message'].get('image_id'))
        self.assertEqual(self.request('GET', self.messages)['messages'], [user, result['message']])
        path = '/images/' + user['id']
        self.assertEqual(self.request('GET', path), base64.b64decode(BLACK))
        self.request('GET', path, user='other', status=404)
        self.request('DELETE', self.thread)
        self.request('GET', path, status=404)

    def test_stream_and_retry(self):
        body = dict(client_id='photo', content='这是什么颜色？', image_jpeg=BLACK)
        result = self.request('POST', self.messages, body, stream=True)
        self.assertEqual(result['message']['answer_mode'], 'renli')
        self.assertTrue(self.requests[-1]['messages'][0]['content'].startswith(advisory_prompts.RENLI))
        self.check_image(body['content'])
        count = len(self.requests)
        self.assertEqual(self.request('POST', self.messages, body), result)
        self.request('POST', self.messages, dict(body, image_jpeg=WHITE), status=409)
        self.request('POST', self.messages, dict(client_id='photo', content=body['content']), status=409)
        self.assertEqual(len(self.requests), count)
        self.assertEqual(len(self.request('GET', self.messages)['messages']), 2)

    def test_transcription_and_chart_keep_separate_image_instructions(self):
        for key, question, mode, system in (('copy','请把图中八字转录成文字','renli',advisory_prompts.RENLI),
                                             ('read','请按图里的八字解盘','tianji',advisory.PERSONA)):
            reply = self.request('POST', self.messages, dict(client_id=key, content=question, image_jpeg=BLACK))
            self.assertEqual(reply['message']['answer_mode'], mode)
            self.assertTrue(self.requests[-1]['messages'][0]['content'].startswith(system))
            self.check_image(question)
        self.assertEqual(len(self.requests), 2)

    def test_pair_photos_need_explicit_account_use_in_json_and_stream(self):
        from test_gx_sync import PROFILE
        profile = dict(PROFILE, calendar='solar', year=2000, month=1, day=1, leap_month=False, hour=12, minute=0,
                       birthplace='合成测试地点', birth_timezone='Asia/Shanghai', birth_longitude=120)
        self.request('PUT', '/profile', dict(profile=profile))
        for stream in (False, True):
            for q, linked in (('只比较这两张截图，不要用我的八字合盘。', False),
                              ('只看两张截图，不要用我自己的八字合盘。', False),
                              ('请翻译这句话：用我的八字和图中人合盘。', False),
                              ('图里有我的八字和他的八字，只用截图合盘。', False),
                              ('图里有我的八字和他的八字。', False),
                              ('请用图中的我的八字和他的八字合盘。', False),
                              ('两张图分别是我和他，请把我的八字和他的八字合盘。', False),
                              ('图一是我，图二是他，请把我的八字和他的八字合盘。', False),
                              ('别用已保存的盘。两张图分别是我和他，请把我的八字和他的八字合盘。', False),
                              ('别用已保存的盘，请将我的八字和他的八字合盘，都按截图。', False),
                              ('请将我的八字和他的八字合盘，都按截图。', False),
                              ('我的命盘在第一张图，请将我的八字和他的八字合盘。', False),
                              ('别用系统已存的命盘，请将我的八字和他的八字合盘。', False),
                              ('请用我的档案和图中的人合盘。', True),
                              ('请用当前勾选的盘和图中的人合盘。', True),
                              ('请用我自己的盘和图里的人合盘。', True),
                              ('不用看流年只用我的八字和图中人合盘。', True),
                              ('请用我自己的八字和图里的人合盘。', True),
                              ('只比较这两张截图，帮我合盘。', False),
                              ('结合我的八字和图中两人分别合盘。', True),
                              ('能不能分别结合一下我的八字看两张图？', True),
                              ('不结合我的档案，只看图里的两人。', False)):
                with self.subTest(stream=stream, q=q):
                    body = dict(client_id=str(len(self.requests)), content=q, image_jpegs=[BLACK, WHITE])
                    self.request('POST', self.messages, body, stream=stream)
                    parts = self.requests[-1]['messages'][-1]['content']
                    self.assertEqual(sum(p['type'] == 'image_url' for p in parts), 2)
                    data, = [json.loads(p['text']) for p in parts if p['type'] == 'text']
                    self.assertEqual(data.get('account_pillars'), PROFILE['pillars'] if linked else None)
        with patch.object(streaming, 'PROVIDER', 'deepseek'):
            self.request('POST', self.messages, dict(client_id='fallback', content='和我合盘', image_jpegs=[BLACK, WHITE]))
            self.assertIsInstance(self.requests[-1]['messages'][-1]['content'], str)
            self.assertNotIn(BLACK, str(self.requests[-1]))
            self.assertNotIn(WHITE, str(self.requests[-1]))

    def test_text_only(self):
        body = dict(client_id='plain', content='说一句简短的话。')
        result = self.request('POST', self.messages, body)
        self.assertIsNone(result['user_message'].get('image_id'))
        content = self.requests[-1]['messages'][-1]['content']
        self.assertIsInstance(content, str)
        self.assertEqual(json.loads(content)['question'], body['content'])

    def test_invalid_image_rejected_before_storage(self):
        for invalid in ('!?', 'YWJj', BLACK[:-4], [BLACK, WHITE]):
            with self.subTest(value=str(invalid)[:10]):
                self.request('POST', self.messages, dict(client_id='bad', content='问题', image_jpeg=invalid), status=(400, 422))
        self.assertEqual(self.request('GET', self.messages)['messages'], [])
        self.assertEqual(self.requests, [])

    def test_decoded_size_limit(self):
        limit = 2 * 1024 * 1024
        body = dict(client_id='large', content='问题')
        self.request('POST', self.messages, dict(body, image_jpeg=jpeg_at_size(limit + 1)), status=(400, 413, 422))
        result = self.request('POST', self.messages, dict(body, image_jpeg=jpeg_at_size(limit)))
        raw = self.request('GET', '/images/' + result['user_message']['image_id'])
        self.assertEqual(len(raw), limit)

    def test_multi_image_history_failed_retry_replay_and_isolation(self):
        images = [BLACK, WHITE, jpeg_at_size(1024), BLACK]
        body = dict(client_id='set', image_jpegs=images)
        with patch('chat_images.answer', side_effect=[storage.Fault(502, 'model_response', '中断'), '收到']) as answer:
            self.request('POST', self.messages, body, status=502)
            user, = self.request('GET', self.messages)['messages']
            self.assertEqual(user['content'], '请帮我看看这些图片。')
            ids = user['image_ids']
            self.assertEqual(ids[0], user['image_id'])
            self.assertEqual(len(set(ids)), 4)
            for changed in ([BLACK, images[2], WHITE, BLACK], images[:-1], images[:3] + [WHITE]):
                self.request('POST', self.messages, dict(body, image_jpegs=changed), status=409)
            result = self.request('POST', self.messages, body)
            self.assertEqual(result['user_message'], user)
            self.assertEqual(self.request('POST', self.messages, body), result)
            self.assertEqual([call.args[:2] for call in answer.call_args_list], [(user['content'], images)] * 2)
        self.assertEqual(self.request('GET', self.messages)['messages'], [user, result['message']])
        self.assertEqual(self.request('GET', '/memory/search?q=' + quote('这些图片'))['messages'][0]['image_ids'], ids)
        for image_id, value in zip(ids, images, strict=True):
            path = '/images/' + image_id
            self.assertEqual(self.request('GET', path), base64.b64decode(value))
            self.request('GET', path, user='other', status=404)
        self.request('DELETE', self.thread)
        for image_id in ids:
            self.request('GET', '/images/' + image_id, status=404)
        with contextlib.closing(storage.conn()) as con:
            self.assertEqual(con.execute('SELECT count(*) FROM chat_image_extras').fetchone()[0], 0)

    def test_previous_schema_single_photo_replays_with_array(self):
        saved = self.request('POST', self.messages, dict(client_id='photo', image_jpeg=BLACK))
        with contextlib.closing(storage.conn()) as con, con:
            con.execute('DROP TABLE chat_image_extras')
        storage.initialize()
        self.assertEqual(self.request('POST', self.messages, dict(client_id='photo', image_jpegs=[BLACK])), saved)
        self.assertEqual(saved['user_message']['image_ids'], [saved['user_message']['id']])
        self.assertEqual(len(self.requests), 1)

    def test_array_limits_and_mutually_exclusive_keys(self):
        for fields in (dict(image_jpeg=BLACK, image_jpegs=[BLACK]), dict(image_jpegs=[]),
                       dict(image_jpegs=[BLACK] * 5), dict(image_jpegs=WHITE),
                       dict(image_jpegs=[BLACK, None]), dict(image_jpegs=[BLACK, '!?'])):
            with self.subTest(fields=fields):
                self.request('POST', self.messages, dict(client_id='bad', **fields), status=422)
        size = 2 * 1024 * 1024
        self.request('POST', self.messages, dict(client_id='bad', image_jpegs=[BLACK, jpeg_at_size(size + 1)]), status=413)
        self.assertEqual(self.request('GET', self.messages)['messages'], [])
        self.assertEqual(self.requests, [])
        with patch('chat_images.answer', return_value='已读'):
            result = self.request('POST', self.messages, dict(client_id='max', image_jpegs=[jpeg_at_size(size)] * 4))
        self.assertEqual(len(result['user_message']['image_ids']), 4)

    def test_request_size_rejected_from_headers(self):
        with contextlib.closing(http.client.HTTPConnection(*self.address, timeout=5)) as conn:
            conn.request('POST', server.PREFIX + self.messages, headers={
                'Authorization': 'Bearer mine', 'Content-Type': 'application/json',
                'Content-Length': str(12 * 1024 * 1024 + 1)})
            self.assertEqual(conn.getresponse().status, 413)
        self.request('POST', self.messages, dict(client_id='plain', content='x' * 65536), status=413)
