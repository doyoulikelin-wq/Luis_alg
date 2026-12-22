"""App v1 takeover tests with synthetic data and two loopback model endpoints."""
import http.client
import json
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import advisory
import server
import storage
import streaming
from test_chat_images import BLACK
from test_feng_shui import QUESTION as LAYOUT, SHORT as OPENING
from test_professional_detail import DETAIL, PERSONAL, PROFILE, QUESTION, SHORT
from test_streaming import packet, wire_event


def body(obj):
    return json.dumps({'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(obj)}}],
                       'usage': {'total_tokens': 7}})


def text(content):
    return packet(content, 'stop') + 'data: {"choices":[],"usage":{"total_tokens":11}}\n\ndata: [DONE]\n\n'


class AppTakeoverTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage, 'DB', folder/'app.sqlite'))
        storage.initialize()
        self.db = self.enterContext(closing(storage.conn()))
        self.cid = str(uuid.uuid4())
        with self.db as db:
            db.execute("INSERT INTO accounts(id,username,password_digest) VALUES('a','a','unused')")
            db.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('a','a','user','active')")
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (storage.token_hash('test'),'a',4102444800))
            db.execute("INSERT INTO conversations VALUES(?,'a','新对话','0','0')", (self.cid,))
        self.keys = {'GUIGUI_OPENAI_KEY':'primary-fixture', 'GUIGUI_MODEL_KEY':'secondary-fixture'}
        self.enterContext(patch.object(advisory, 'private_file', side_effect=lambda name, _: self.keys[name]))
        self.enterContext(patch.object(streaming, 'PROVIDER', 'openai'))
        self.enterContext(patch.object(streaming, 'FIRST_TEXT_TIMEOUT', 0.25))
        self.enterContext(patch.object(advisory.classics_search, 'retrieve', return_value={}))
        self.calls = []
        self.replies = []
        self.started = threading.Event()
        self.stopped = threading.Event()
        owner = self

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                index = len(owner.calls)
                owner.calls.append((self.path, self.headers.get('Authorization'), req, time.monotonic()))
                reply = owner.replies[index] if index < len(owner.replies) else 400
                if isinstance(reply, int):
                    self.send_error(reply)
                    return
                try:
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/event-stream' if req.get('stream') else 'application/json')
                    self.end_headers()
                    if callable(reply):
                        reply(self)
                    else:
                        self.wfile.write(reply.encode())
                except OSError:
                    pass

        def serve(handler):
            httpd = ThreadingHTTPServer(('127.0.0.1', 0), handler)
            self.addCleanup(httpd.server_close)
            self.addCleanup(httpd.shutdown)
            threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
            return 'http://127.0.0.1:%d' % httpd.server_port

        loopback = serve(Upstream)
        actual = streaming.model_endpoint
        destinations = {'https://api.openai.com/v1/chat/completions': '/gpt',
                        'https://api.deepseek.com/chat/completions': '/ds'}
        def endpoint():
            return loopback + destinations[actual()]
        for module in (advisory, streaming):
            self.enterContext(patch.object(module, 'model_endpoint', side_effect=endpoint))
        self.api = serve(server.Handler).split('//')[1]

    def request(self, question='你好', *, stream=True, client='one', cancel=False, **extra):
        conn = self.enterContext(closing(http.client.HTTPConnection(self.api, timeout=4)))
        url = server.PREFIX + '/conversations/' + self.cid + '/messages'
        payload = dict(client_id=client, content=question, continue_in_background=True, **extra)
        if cancel:
            url += '/' + client + '/cancel'
            payload = {}
        headers = {'Authorization':'Bearer test', 'Content-Type':'application/json',
                   'Accept':'text/event-stream' if stream else 'application/json'}
        conn.request('POST', url, json.dumps(payload), headers)
        response = self.enterContext(closing(conn.getresponse()))
        return response if stream and not cancel else json.load(response)

    def finish(self, response, *, error=None):
        chunks = []
        while True:
            kind, data = wire_event(response)
            if kind == 'delta':
                chunks.append(data['text'])
            if kind in ('error','done'):
                if error:
                    self.assertEqual((kind, data['error']['code']), ('error',error))
                else:
                    self.assertEqual(kind, 'done')
                    self.assertEqual(''.join(chunks), data['message']['content'])
                return ''.join(chunks), data

    def expect(self, *paths):
        self.assertEqual([path for path, *_ in self.calls], list(paths))
        for path, auth, req, _ in self.calls:
            gpt = path == '/gpt'
            self.assertEqual(auth, 'Bearer primary-fixture' if gpt else 'Bearer secondary-fixture')
            self.assertEqual(req['model'].startswith('gpt-'), gpt)
            self.assertEqual('thinking' in req, not gpt)
            self.assertEqual('max_completion_tokens' in req, gpt)

    def stall(self, prefix='', heartbeat=None):
        def send(handler):
            handler.wfile.write(prefix.encode())
            self.started.set()
            handler.connection.settimeout(2)
            try:
                if heartbeat:
                    for _ in range(100):
                        handler.wfile.write(heartbeat.encode())
                        time.sleep(0.02)
                elif not handler.connection.recv(1):
                    self.stopped.set()
            except (BrokenPipeError, ConnectionResetError):
                self.stopped.set()
        return send

    def usage(self):
        return json.loads(self.db.execute('SELECT usage_json FROM chat_attempts ORDER BY id DESC LIMIT 1').fetchone()[0])

    def test_silent_image_with_history_restarts_once_and_next_turn_resets(self):
        self.replies = [text('上文。'), self.stall(), text('备用读图。'), text('新一轮。')]
        self.finish(self.request())
        args = dict(client='photo', image_jpeg=BLACK)
        chunks, result = self.finish(self.request('图中是什么颜色？', **args))
        self.assertTrue(self.stopped.wait(1))
        self.assertEqual(chunks,'备用读图。')
        self.assertEqual(self.request('图中是什么颜色？', stream=False, **args), result)
        self.expect('/gpt','/gpt','/ds')
        primary, backup = [row[2]['messages'] for row in self.calls[1:]]
        self.assertEqual(primary, backup)
        parts = backup[-1]['content']
        self.assertIn('上文。', parts[0]['text'])
        self.assertTrue(parts[1]['image_url']['url'].endswith(BLACK))
        meter = self.usage()
        self.assertEqual((meter['status'],meter['known_total_tokens']), ('partial',11))
        self.assertEqual([(c['model'],c['total_tokens']) for c in meter['calls']],
                         [(streaming.SOL,None),('deepseek-flash',11)])
        self.finish(self.request(client='new'))
        self.expect('/gpt','/gpt','/ds','/gpt')

    def test_json_route_trickle_switches_rest_of_turn(self):
        self.replies = [self.stall('{', ' '), body({'route':'chat'}), body({'answer':'完成。'})]
        result = self.request('你记得我上次喜欢喝什么吗？', stream=False)
        self.assertEqual(result['message']['content'], '完成。')
        self.expect('/gpt','/ds','/ds')
        self.assertEqual(self.calls[0][2]['messages'], self.calls[1][2]['messages'])
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['routing','routing','answer'])
        self.assertTrue(self.stopped.wait(1))

    def test_routing_spends_same_budget_as_stream_heartbeats(self):
        def route(handler):
            time.sleep(0.3)
            handler.wfile.write(body({'route':'chat'}).encode())
        self.replies = [route, self.stall(packet(reasoning_content='隐藏'), ': beat\n\n'), text('接管。')]
        with patch.object(streaming, 'FIRST_TEXT_TIMEOUT', 0.55):
            chunks, _ = self.finish(self.request('还记得上次聊了什么吗？'))
        self.assertEqual(chunks,'接管。')
        self.expect('/gpt','/gpt','/ds')
        elapsed = self.calls[-1][3] - self.calls[0][3]
        self.assertGreater(elapsed, 0.48)
        self.assertLess(elapsed, 0.8)
        self.assertTrue(self.stopped.wait(1))

    def test_late_failure_after_visible_text_does_not_splice(self):
        def late(handler):
            handler.wfile.write(packet('已经显示。').encode())
            time.sleep(0.35)
            handler.wfile.write(packet('尾句。').encode())
        self.replies = [late]
        chunks, _ = self.finish(self.request(), error='model_stream_incomplete')
        self.assertEqual(chunks, '已经显示。尾句。')
        self.expect('/gpt')
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages WHERE role='assistant'").fetchone()[0], 0)

    def personal(self):
        # Allow for the cold local calendar calculation between routing and writing.
        self.enterContext(patch.object(streaming, 'FIRST_TEXT_TIMEOUT', 1.2))
        with self.db as db:
            db.execute("UPDATE accounts SET profile=? WHERE id='a'", (json.dumps(PROFILE),))
        self.enterContext(patch.object(advisory, 'analyze', return_value={'current': None}))

    def test_buffered_reading_discards_unpublished_primary_sentences(self):
        self.personal()
        self.replies = [body(PERSONAL), self.stall(packet('未发布的草稿。')), text(SHORT)]
        chunks, result = self.finish(self.request(QUESTION))
        self.assertEqual((chunks,result['message']['answer_mode']), (SHORT,'tianji'))
        self.expect('/gpt','/gpt','/ds')
        self.assertEqual(self.calls[1][2]['messages'], self.calls[2][2]['messages'])

    def test_summary_timeout_extracts_verified_answer_without_switching(self):
        self.personal()
        detail = '眼下不建议签约。\n\n' + DETAIL
        self.replies = [body(PERSONAL), text(detail), self.stall(), body({'summary':'眼下建议签约。'})]
        chunks, result = self.finish(self.request(QUESTION))
        self.assertEqual((chunks,result['message']['detail']), ('眼下不建议签约。', detail))
        self.assertTrue(self.stopped.wait(1))
        self.expect('/gpt','/gpt','/gpt')
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['routing','answer','summary'])

    def test_layout_summary_failure_also_extracts_locally(self):
        detail = OPENING + '字' * 120
        self.replies = [body({'detail':detail}), 503, body({'summary':'先装屏风。'})]
        chunks, result = self.finish(self.request(LAYOUT))
        self.assertEqual((chunks, result['message']['detail']), (OPENING, detail))
        self.expect('/gpt','/gpt')
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['answer','summary'])

    def test_http_success_with_embedded_server_error_retries_stream_and_json(self):
        error = '{"error":{"code":"server_error"}}'
        self.replies = ['data: ' + error + '\n\n', text('备用流。'), error, body({'answer':'备用正文。'})]
        self.assertEqual(self.finish(self.request())[0], '备用流。')
        result = self.request(stream=False, client='json')
        self.assertEqual(result['message']['content'], '备用正文。')
        self.expect('/gpt','/ds','/gpt','/ds')

    def test_server_error_type_without_code_retries_stream_and_json_routing(self):
        error = '{"error":{"type":"server_error","code":null}}'
        self.replies = ['data: ' + error + '\n\n', text('备用流。'),
                        error, body({'route':'chat'}), body({'answer':'接着聊。'})]
        self.assertEqual(self.finish(self.request())[0], '备用流。')
        result = self.request('还记得上次聊了什么吗？', stream=False, client='route')
        self.assertEqual(result['message']['content'], '接着聊。')
        self.expect('/gpt','/ds','/gpt','/ds','/ds')
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['routing','routing','answer'])

    def test_refusal_and_invalid_envelopes_are_not_transient(self):
        error = '{"error":{"type":"server_error","code":"invalid_request_error"}}'
        self.replies = [packet(refusal='拒答'), packet('', 'content_filter'), 'data: ' + error + '\n\n', error]
        for client in ('refusal','filtered','invalid'):
            self.finish(self.request(client=client), error='model_stream_incomplete')
        result = self.request(stream=False, client='json')
        self.assertEqual(result['error']['code'], 'model_response')
        self.expect('/gpt','/gpt','/gpt','/gpt')

    def test_unavailable_and_backup_failure_does_not_switch_again(self):
        self.replies = [503, 503]
        with patch.object(streaming, 'FIRST_TEXT_TIMEOUT', 8):
            self.finish(self.request(), error='model_unavailable')
        self.expect('/gpt','/ds')

    def test_busy_json_writer_continues_without_repeating_routing(self):
        self.replies = [body({'route':'chat'}), 429, body({'answer':'接着聊。'})]
        result = self.request('还记得上次聊了什么吗？', stream=False)
        self.assertEqual(result['message']['content'], '接着聊。')
        self.expect('/gpt','/gpt','/ds')
        self.assertEqual(self.calls[1][2]['messages'], self.calls[2][2]['messages'])
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['routing','answer','answer'])

    def test_cancel_silent_upstream_does_not_switch(self):
        self.replies = [self.stall()]
        with patch.object(streaming,'FIRST_TEXT_TIMEOUT', 2):
            self.request()
            self.assertTrue(self.started.wait(1))
            self.assertTrue(self.request(cancel=True)['cancelled'])
            self.assertTrue(self.stopped.wait(1))
            for _ in range(100):
                row = self.db.execute('SELECT error_code FROM chat_attempts').fetchone()
                if row[0]:
                    break
                time.sleep(0.01)
        self.assertEqual(row[0], 'cancelled')
        self.expect('/gpt')

    def test_no_backup_keeps_original_timeout_and_non_app_never_switches(self):
        def slow(handler):
            time.sleep(0.35)
            handler.wfile.write(text('较慢的原答。').encode())
        self.replies = [slow, 503, 503]
        self.keys['GUIGUI_MODEL_KEY'] = ''
        self.assertEqual(self.finish(self.request())[0], '较慢的原答。')
        self.keys['GUIGUI_MODEL_KEY'] = 'secondary-fixture'
        with self.assertRaises(storage.Fault):
            advisory.model_json('非 App',{},'routing')
        with patch.object(streaming,'PROVIDER','deepseek'):
            self.finish(self.request(client='old'), error='model_unavailable')
        self.expect('/gpt','/gpt','/ds')

    def test_invalid_request_is_not_a_temporary_outage(self):
        self.replies = [400]
        self.finish(self.request(), error='model_unavailable')
        self.expect('/gpt')
