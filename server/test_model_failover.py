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
import turn_router
from test_chat_images import BLACK, WHITE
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
        self.enterContext(patch.object(streaming, 'FIRST_IMAGE_TIMEOUT', 0.5))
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
            if not gpt:
                for forbidden in ('image_jpeg', 'image_url', 'data:image', 'base64', BLACK, WHITE, '本轮可以读图'):
                    self.assertNotIn(forbidden, str(req))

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
        self.replies = [text('上文。'), self.stall(), text('请描述一下你要辨认的部分。'), text('新一轮。')]
        self.finish(self.request())
        args = dict(client='photo', image_jpeg=BLACK)
        chunks, result = self.finish(self.request('图中是什么颜色？', **args))
        self.assertTrue(self.stopped.wait(1))
        self.assertEqual(chunks, '这次我看不到图片。\n\n请描述一下你要辨认的部分。')
        self.assertEqual(self.request('图中是什么颜色？', stream=False, **args), result)
        self.expect('/gpt','/gpt','/ds')
        primary, backup = [row[2]['messages'] for row in self.calls[1:]]
        self.assertIn('禁止声称看过', backup[0]['content'])
        self.assertEqual(json.loads(backup[-1]['content']), {'question':'图中是什么颜色？'})
        parts = primary[-1]['content']
        self.assertIn('上文。', parts[0]['text'])
        self.assertTrue(parts[1]['image_url']['url'].endswith(BLACK))
        meter = self.usage()
        self.assertEqual((meter['status'],meter['known_total_tokens']), ('partial',11))
        self.assertEqual([(c['model'],c['total_tokens']) for c in meter['calls']],
                         [(streaming.SOL,None),('deepseek-flash',11)])
        self.finish(self.request(client='new'))
        self.expect('/gpt','/gpt','/ds','/gpt')

    def test_normalized_multi_image_order_and_local_no_caption(self):
        images = [WHITE, BLACK, BLACK, WHITE]
        question = '请帮我看看这些图片。'
        self.replies = [body({'message':'收到四张。'}), body({'detail':OPENING}), 503]
        def generate(kind):
            with streaming.request_scope(None):
                return turn_router.generate(turn_router.Route(kind), question, None,
                    {'image_jpeg':images, 'content':''},
                    {'lookup':lambda _: {}, 'missing_birth':(), 'on_mode':lambda _: None})
        self.assertEqual(generate('image')[1], '收到四张。')
        self.assertEqual(generate('feng_shui')[1], OPENING)
        for call in self.calls:
            parts = call[2]['messages'][-1]['content']
            self.assertEqual([p['image_url']['url'].split(',')[1] for p in parts[1:]], images)
            self.assertNotIn(WHITE, parts[0]['text'])
        self.assertIn('看不到图片', generate('feng_shui')[1])
        self.expect('/gpt','/gpt','/gpt')

    def test_history_removes_media_before_routing_and_layout_excerpt(self):
        tail = 'QkJC' * 680
        caption = '客厅照片 https://example.invalid/opaque data:image/jpeg;base64,/9j/' + tail
        self.replies = [body({'message':'收到。'})]
        self.request(caption, image_jpeg=BLACK, stream=False)
        context = storage.memory(self.db, 'a', self.cid, '窗帘', 'next')
        user = next(row for row in context['archive'] if row['role'] == 'user')
        self.assertEqual(user['content'], '客厅照片')
        self.assertEqual(self.db.execute("SELECT content FROM messages WHERE role='user'").fetchone()[0], caption)

    def test_app_default_photo_prompts_are_not_captions(self):
        self.replies = [503, 503]
        chunks, _ = self.finish(self.request('请帮我看看这张图片。', image_jpeg=BLACK))
        self.assertIn('这次我看不到图片', chunks)
        result = self.request('请帮我看看这些图片。', stream=False, client='multi', image_jpegs=[BLACK, WHITE])
        self.assertIn('这次我看不到图片', result['message']['content'])
        self.expect('/gpt', '/gpt')

    def test_no_caption_never_calls_text_model_even_for_retry_or_missing_key(self):
        self.replies = [503]
        chunks, saved = self.finish(self.request('', image_jpeg=BLACK))
        self.assertIn('这次我看不到图片', chunks)
        self.assertEqual(self.request('', stream=False, image_jpeg=BLACK), saved)
        self.keys['GUIGUI_OPENAI_KEY'] = ''
        result = self.request('  ', client='missing', stream=False, image_jpeg=BLACK)
        self.assertEqual(result['message']['content'], chunks)
        with patch.object(streaming, 'PROVIDER', 'deepseek'):
            self.assertEqual(self.finish(self.request('', client='direct', image_jpeg=WHITE))[0], chunks)
        self.expect('/gpt')

    def test_direct_and_missing_gpt_key_send_only_caption(self):
        self.replies = [body({'answer':'只按文字回答。'}), text('请打出四柱。')]
        with patch.object(streaming, 'PROVIDER', 'deepseek'):
            question = '图里写了什么？ https://example.invalid/private data:image/jpeg;base64,' + BLACK
            reply = self.request(question, stream=False, image_jpeg=WHITE)['message']
        self.assertEqual(reply['content'], '这次我看不到图片。\n\n只按文字回答。')
        self.assertEqual(reply['answer_mode'], 'renli')
        self.assertEqual(json.loads(self.calls[0][2]['messages'][-1]['content']), {'question':'图里写了什么？'})
        self.keys['GUIGUI_OPENAI_KEY'] = ''
        chunks, saved = self.finish(self.request('请按图里的八字解盘', client='chart', image_jpeg=WHITE))
        self.assertEqual(chunks,'这次我看不到图片。\n\n请打出四柱。')
        self.assertEqual(saved['message']['answer_mode'], 'tianji')
        self.expect('/ds','/ds')

    def test_long_chart_caption_keeps_notice_and_verdict_without_sending_the_photo(self):
        self.keys['GUIGUI_OPENAI_KEY'] = ''
        question = '正官和七杀有什么区别？'
        opening = '正官和七杀都克日主，异性为正官，同性为七杀。'
        detail = opening + '\n\n' + ('甲木是阳木，庚金为阳金，辛金为阴金。金克木，甲木见庚金为七杀，见辛金为正官。'
                                  '乙木是阴木，乙木见庚金为正官，见辛金为七杀。区分时先找到日主，再看克它的天干。')
        self.replies = [text(detail), body({'answer':detail})]
        for client in ('stream','json'):
            args = dict(client=client, image_jpeg=WHITE)
            if client == 'stream':
                chunks, saved = self.finish(self.request(question, **args))
                self.assertEqual(chunks, turn_router.NO_VISION + opening)
            else:
                saved = self.request(question, stream=False, **args)
            answer = saved['message']
            self.assertEqual((answer['answer_mode'],answer['content']), ('tianji',turn_router.NO_VISION + opening))
            self.assertEqual(answer['detail'], turn_router.NO_VISION + '\n\n' + detail)
            self.assertEqual(storage.as_message(storage.turn_messages(self.db,self.cid)[-1]), answer)
            self.assertEqual(self.request(question, stream=False, **args), saved)
        self.expect('/ds','/ds')
        for _,_,request,_ in self.calls:
            self.assertEqual(json.loads(request['messages'][-1]['content']), {'question':question})
            self.assertNotIn(WHITE, str(request))

    def test_missing_primary_key_uses_text_model_but_never_a_missing_backup(self):
        self.keys['GUIGUI_OPENAI_KEY'] = ''
        self.replies = [text('你好。')]
        self.assertEqual(self.finish(self.request())[0], '你好。')
        self.keys['GUIGUI_MODEL_KEY'] = ''
        message, _ = self.finish(self.request(LAYOUT, client='empty', image_jpeg=BLACK))
        self.assertIn('这次我看不到图片', message)
        self.expect('/ds')

    def test_no_caption_or_pixels_in_layout_summary_fallback(self):
        opening = OPENING.rstrip('。')
        detail = opening + '\n\n' + '字' * 120
        self.replies = [body({'detail':detail}), self.stall()]
        chunks, saved = self.finish(self.request(LAYOUT, image_jpeg=BLACK))
        self.assertEqual((chunks, saved['message']['detail']), (opening, detail))
        self.assertTrue(self.stopped.wait(1))
        self.expect('/gpt','/gpt')
        self.assertNotIn(BLACK, str(self.calls[1][2]))
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['answer','summary'])

    def test_direct_text_adapter_rejects_photo_for_all_purposes(self):
        with patch.object(streaming,'PROVIDER','deepseek'):
            for purpose in ('routing','answer','summary'):
                for name, value in (('image_jpeg',BLACK), ('image_jpegs',[WHITE,BLACK]), ('image_url','/images/a')):
                    with self.assertRaises(streaming.ImageUnavailable):
                        streaming.chat_request('测试', {name:value}, purpose)
            payload = {'question':'请继续','current_thread':[{'content':BLACK+' https://example.invalid/a.jpg'}]}
            req = streaming.chat_request('测试',payload,'answer')
            self.assertNotIn(BLACK, str(req))
            self.assertNotIn('https://example.invalid', str(req))
            self.assertEqual(json.loads(req['messages'][-1]['content'])['question'], '请继续')

    def test_photo_routing_and_layout_spend_one_image_budget_and_never_replay_detail(self):
        def route(handler):
            time.sleep(0.3)
            handler.wfile.write(body({'route':'feng_shui'}).encode())
        self.replies = [route, self.stall('{', ' '), body({'answer':'按文字看，先留出过道。'})]
        q = '镜子对着床会照到换衣服的人吗？'
        message = self.request(q, stream=False, image_jpeg=WHITE)['message']
        self.expect('/gpt','/gpt','/ds')
        self.assertTrue(self.stopped.wait(1))
        self.assertLess(self.calls[-1][3]-self.calls[0][3], 0.73)
        self.assertIn(WHITE, str(self.calls[1][2]))
        self.assertEqual(json.loads(self.calls[2][2]['messages'][-1]['content']), {'question':q})
        self.assertEqual(message['answer_mode'],'tianji')
        self.assertNotIn('detail',message)
        self.assertTrue(message['content'].startswith('这次我看不到图片。'))
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['routing','answer','answer'])

    def test_photo_rejection_and_disconnect_after_output_never_switch(self):
        self.replies = [packet(refusal='拒答'), packet('已显示。')]
        self.finish(self.request(image_jpeg=BLACK), error='model_stream_incomplete')
        visible, _ = self.finish(self.request(client='late', image_jpeg=BLACK), error='model_stream_incomplete')
        self.assertEqual(visible,'已显示。')
        self.expect('/gpt','/gpt')

    def test_bad_route_is_repaired_before_one_visible_answer(self):
        self.replies = [body('模型在分类时直接写了答复'), body({'route':'chat'}), text('你说过喜欢桂花茶。')]
        question = '还记得我上次喜欢喝什么吗？'
        reply, _ = self.finish(self.request(question))
        self.assertEqual(reply, '你说过喜欢桂花茶。')
        self.expect('/gpt', '/gpt', '/gpt')
        first, retry, writer = [c[2] for c in self.calls]
        self.assertEqual(first['messages'][1], retry['messages'][1])
        self.assertEqual(retry['response_format']['type'], 'json_schema')
        # A repaired classification can still say that somebody else is eating.
        fields = retry['response_format']['json_schema']['schema']['properties']
        self.assertIn('other', fields['meal_for']['enum'])
        self.assertNotIn('tools', retry)
        self.assertNotIn('模型在分类时直接写了答复', str([retry,writer]))
        usage = self.usage()
        self.assertEqual(usage['total_tokens'], 25)
        self.assertEqual([c.get('issue') for c in usage['calls']], ['invalid_format',None,None])
        self.assertTrue(usage['calls'][1]['format_retry'])
        self.assertEqual(self.db.execute('SELECT role,content FROM messages ORDER BY rowid').fetchall()[0]['content'],
                         question)
        self.assertEqual(self.db.execute('SELECT count(*) FROM messages').fetchone()[0], 2)

    def test_broken_repair_does_not_replay_or_switch_provider(self):
        self.replies = [body({'answer':'提前写答'}), body({'route':'unsupported'})]
        visible, _ = self.finish(self.request('还记得我上次喜欢喝什么吗？'), error='model_response')
        self.assertEqual(visible, '')
        self.expect('/gpt', '/gpt')
        self.assertEqual([c.get('issue') for c in self.usage()['calls']], ['invalid_format'] * 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM messages WHERE role='assistant'").fetchone()[0], 0)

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
        detail = '眼下不建议签约。\n' + DETAIL  # No standalone first paragraph.
        self.replies = [body(PERSONAL), text(detail), self.stall(), body({'summary':'眼下建议签约。'})]
        chunks, result = self.finish(self.request(QUESTION))
        self.assertEqual((chunks,result['message']['detail']), ('眼下不建议签约。', detail))
        self.assertTrue(self.stopped.wait(1))
        self.expect('/gpt','/gpt','/gpt')
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['routing','answer','summary'])

    def test_oversize_layout_opening_uses_only_the_answer_request(self):
        detail = OPENING + '字' * 120
        self.replies = [body({'detail':detail})]
        chunks, result = self.finish(self.request(LAYOUT, image_jpeg=BLACK))
        self.assertEqual((chunks, result['message']['detail']), (OPENING, detail))
        self.expect('/gpt')
        self.assertIn(BLACK, str(self.calls[0][2]['messages']))
        self.assertEqual([c['purpose'] for c in self.usage()['calls']], ['answer'])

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

    def check_cancel(self, **request):
        self.replies = [self.stall()]
        with patch.multiple(streaming, FIRST_TEXT_TIMEOUT=2, FIRST_IMAGE_TIMEOUT=2):
            self.request(**request)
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

    def test_cancel_silent_upstream_does_not_switch(self):
        self.check_cancel()

    def test_cancel_during_photo_classification_does_not_switch(self):
        self.check_cancel(question='镜子对着床会照到换衣服的人吗？', image_jpeg=WHITE)

    def test_no_backup_text_deadline_allows_retry(self):
        self.keys['GUIGUI_MODEL_KEY'] = ''
        self.replies = [self.stall(heartbeat=': beat\n\n'), text('重试完成。')]
        chunks, _ = self.finish(self.request(), error='model_stream_incomplete')
        self.assertEqual(chunks, '')
        self.assertTrue(self.stopped.wait(1))
        self.assertEqual(self.finish(self.request())[0], '重试完成。')
        self.expect('/gpt','/gpt')

    def test_no_backup_image_deadline_uses_local_notice(self):
        self.keys['GUIGUI_MODEL_KEY'] = ''
        self.replies = [self.stall(), self.stall()]
        for client, question, notice in [('caption', '图中是什么颜色？', '请稍后重试。'),
                                         ('photo', '', '可以用文字描述一下你想让我看的内容吗？')]:
            self.stopped.clear()
            chunks, _ = self.finish(self.request(question, client=client, image_jpeg=BLACK))
            self.assertEqual(chunks, turn_router.NO_VISION + notice)
            self.assertTrue(self.stopped.wait(1))
        self.expect('/gpt','/gpt')

    def test_non_app_and_direct_deepseek_never_switch(self):
        self.replies = [503, 503]
        with self.assertRaises(storage.Fault):
            advisory.model_json('非 App',{},'routing')
        with patch.object(streaming,'PROVIDER','deepseek'):
            self.finish(self.request(client='old'), error='model_unavailable')
        self.expect('/gpt','/ds')

    def test_invalid_request_is_not_a_temporary_outage(self):
        self.replies = [400]
        self.finish(self.request(), error='model_unavailable')
        self.expect('/gpt')

    def use_pool(self):
        # The service snapshot contains all eligible keys in priority order.
        routes = [('gpt-1', 'openai', 'first-fixture'), ('gpt-2', 'openai', 'second-fixture'),
                  ('deepseek', 'deepseek', 'last-fixture')]
        self.pool = self.enterContext(patch.object(streaming, 'model_pool'))
        self.pool.enabled.return_value = True
        self.pool.candidates.return_value = routes

    def test_pool_retry_auth_preserves_writer_and_uses_next_gpt(self):
        self.use_pool()
        self.replies = [401, text('下一把成功。')]
        self.assertEqual(self.finish(self.request())[0], '下一把成功。')
        self.assertEqual([r[:2] for r in self.calls], [
            ('/gpt', 'Bearer first-fixture'), ('/gpt', 'Bearer second-fixture')])
        self.assertEqual(self.calls[0][2], self.calls[1][2])
        self.pool.failure.assert_called_once_with('gpt-1', 'auth')
        self.pool.success.assert_called_once_with('gpt-2')

    def test_pool_json_switches_stick_for_remaining_turn_and_record_last_failure(self):
        self.use_pool()
        self.replies = [402, body({'route':'chat'}), 429, 503]
        result = self.request('你记得我上次喜欢喝什么吗？', stream=False)
        self.assertEqual(result['error']['code'], 'model_unavailable')
        self.assertEqual([r[:2] for r in self.calls], [
            ('/gpt', 'Bearer first-fixture'), ('/gpt', 'Bearer second-fixture'),
            ('/gpt', 'Bearer second-fixture'), ('/ds', 'Bearer last-fixture')])
        self.assertEqual([c.args for c in self.pool.failure.call_args_list],
                         [('gpt-1', 'quota'), ('gpt-2', 'rate_limit'), ('deepseek', 'upstream')])
        self.pool.success.assert_called_once_with('gpt-2')

    def test_pool_silent_keys_share_first_text_budget(self):
        self.use_pool()
        self.replies = [self.stall(), self.stall(), text('接上了。')]
        with patch.object(streaming, 'FIRST_TEXT_TIMEOUT', 0.5):
            self.assertEqual(self.finish(self.request())[0], '接上了。')
        self.assertEqual([r[0] for r in self.calls], ['/gpt', '/gpt', '/ds'])
        self.assertLess(self.calls[-1][3] - self.calls[0][3], 0.8)
        self.assertEqual([c.args for c in self.pool.failure.call_args_list],
                         [('gpt-1', 'timeout'), ('gpt-2', 'timeout')])
        self.pool.success.assert_called_once_with('deepseek')

    def test_pool_discard_partial_vision_draft_before_second_gpt(self):
        self.use_pool()
        self.replies = [packet('未发送'), text('新的答案。')]
        self.assertEqual(self.finish(self.request('看看', image_jpeg=BLACK))[0], '新的答案。')
        self.assertEqual([r[0] for r in self.calls], ['/gpt', '/gpt'])
        self.assertEqual(self.calls[0][2], self.calls[1][2])

    def test_pool_only_sends_caption_to_last_provider(self):
        self.use_pool()
        self.replies = [401, 503, text('请说说想看哪一处。')]
        result = self.finish(self.request('图中是什么？', image_jpeg=BLACK))[0]
        self.assertTrue(result.startswith(turn_router.NO_VISION))
        self.assertEqual([r[0] for r in self.calls], ['/gpt', '/gpt', '/ds'])
        self.assertNotIn(BLACK, str(self.calls[-1][2]))
        self.assertEqual(json.loads(self.calls[-1][2]['messages'][-1]['content']), {'question': '图中是什么？'})
        self.pool.success.assert_called_once_with('deepseek')

    def test_pool_no_takeover_after_text_or_safety_refusal(self):
        self.use_pool()
        self.replies = [packet('已发送。'), packet(refusal='拒答'), 400]
        self.assertEqual(self.finish(self.request(), error='model_stream_incomplete')[0], '已发送。')
        self.finish(self.request(client='refused'), error='model_stream_incomplete')
        self.finish(self.request(client='bad'), error='model_unavailable')
        self.assertEqual([r[1] for r in self.calls], ['Bearer first-fixture'] * 3)
        self.pool.failure.assert_called_once_with('gpt-1', 'unavailable')

    def test_pool_outside_app_supports_json_and_never_splices_stream(self):
        self.use_pool()
        self.replies = ['{"error":{"code":"invalid_api_key"}}', body({'route':'chat'}), packet('已发送。')]
        self.assertEqual(advisory.model_json('分类', {}, 'routing'), {'route':'chat'})
        pieces = []
        with self.assertRaises(storage.Fault):
            streaming.model_text('消息', {}, 'answer', pieces.append)
        self.assertEqual(pieces, ['已发送。'])
        self.assertEqual([r[1] for r in self.calls], [
            'Bearer first-fixture', 'Bearer second-fixture', 'Bearer first-fixture'])

    def test_pool_real_file_cooldown_and_dashboard_with_synthetic_keys(self):
        import os
        import model_pool
        from collections import deque
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        paths = [folder / label for label in ('first', 'second', 'last')]
        for slot in paths:
            slot.write_text(slot.name + '-fixture')
        self.enterContext(patch.dict(os.environ, GUIGUI_MODEL_POOL='1', GUIGUI_OPENAI_KEY=str(paths[0]),
                                     GUIGUI_OPENAI_BACKUPS=str(paths[1]), GUIGUI_MODEL_KEY=str(paths[2])))
        self.enterContext(patch.multiple(model_pool, _HEALTH={}, _EVENTS=deque()))
        self.replies = [401, text('已接管。'), text('正常。')]
        self.assertEqual(self.finish(self.request())[0], '已接管。')
        self.assertEqual(self.finish(self.request(client='next'))[0], '正常。')
        self.assertEqual([r[1] for r in self.calls], [
            'Bearer first-fixture', 'Bearer second-fixture', 'Bearer second-fixture'])
        status = model_pool.snapshot()
        self.assertEqual([status[k] for k in ('active','standby','failed')], [1, 1, 1])
        self.assertEqual([k['status'] for k in status['keys']], ['failed', 'active', 'standby'])
        self.assertEqual(status['events'][0]['key_id'], 'gpt-1')
        self.assertNotIn('first-fixture', str(status))

    def test_pool_only_last_provider_stays_text_only_and_omits_reading_tool(self):
        self.use_pool()
        self.pool.candidates.return_value = self.pool.candidates.return_value[-1:]
        self.replies = [body({'route':'chat'}), body({'answer':'按文字继续。'}), text('只按配文回答。')]
        self.request('还记得我喜欢喝什么吗？', stream=False)
        result = self.finish(self.request('看图', client='photo', image_jpeg=BLACK))[0]
        self.assertTrue(result.startswith(turn_router.NO_VISION))
        self.assertEqual([r[0] for r in self.calls], ['/ds', '/ds', '/ds'])
        self.assertNotIn('tools', self.calls[0][2])
        self.assertNotIn(BLACK, str(self.calls[-1][2]))
        self.pool.candidates.return_value = []
        notice = self.finish(self.request('看图', client='none', image_jpeg=WHITE))[0]
        self.assertIn(turn_router.NO_VISION, notice)
        self.assertEqual(len(self.calls), 3)
