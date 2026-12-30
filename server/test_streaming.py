"""Local HTTP regression tests. Both endpoints use loopback and a temporary database."""
import contextlib
import http.client
import io
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import advisory
import server
import storage
import streaming


def packet(content=None, finish=None, **extra):
    delta = dict(extra)
    if content is not None:
        delta['content'] = content
    return 'data: ' + json.dumps({'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]},
                                 ensure_ascii=False) + '\n\n'


def wire_event(response):
    fields = {}
    while True:
        line = response.readline()
        if not line:
            raise AssertionError('EOF before complete SSE event')
        if line in (b'\r\n', b'\n'):
            if 'event' in fields:
                return fields['event'], json.loads(fields['data'])
            continue
        if not line.startswith(b':'):
            name, value = line.decode().rstrip('\r\n').split(':', 1)
            fields[name] = value.lstrip()


def event(response):
    # Earlier app builds ignore the optional waiting-state events.
    while True:
        frame = wire_event(response)
        if frame[0] != 'progress':
            return frame


class ModelHTTPErrorTests(unittest.TestCase):
    @patch.object(advisory, 'private_file', return_value='fixture-token')
    def test_model_http_errors(self, _key):
        for module, request, retry in ((streaming, streaming.model_text, '再试'),
                                       (advisory, advisory.model_json, '重试')):
            for http_code, status, code, message in (
                (402, 503, 'model_quota', '对话额度暂时用完，请联系管理员。'),
                (429, 429, 'model_busy', f'服务正在处理其他请求，请稍后{retry}。'),
                (500, 502, 'model_unavailable', '上游服务暂时无法完成请求，请稍后重试。'),
            ):
                with self.subTest(request=request.__name__, http_code=http_code):
                    body = io.BytesIO(b'private provider details')
                    error = urllib.error.HTTPError('https://example.invalid', http_code, 'private', {}, body)
                    with (patch.object(module, 'open_upstream', side_effect=error) as upstream,
                          self.assertRaises(storage.Fault) as caught):
                        request('回答', {'route': 'chat'}, 'answer')
                    upstream.assert_called_once()
                    fault = caught.exception
                    self.assertEqual((fault.status, fault.code, fault.message), (status, code, message))
                    if http_code == 402:
                        self.assertTrue(body.closed)
                    error.close()


    @patch.object(advisory, 'private_file', return_value='fixture-token')
    def test_openai_quota_is_distinct_from_rate_limiting(self, _key):
        for module, request in ((streaming, streaming.model_text), (advisory, advisory.model_json)):
            for code, expected in [('insufficient_quota', 'model_quota'), ('rate_limit_exceeded', 'model_busy')]:
                body = io.BytesIO(json.dumps({'error': {'code': code}}).encode())
                error = urllib.error.HTTPError('https://example.invalid', 429, 'private', {}, body)
                with patch.object(module, 'open_upstream', side_effect=error), self.assertRaises(storage.Fault) as caught:
                    request('model', {}, 'answer')
                self.assertEqual(caught.exception.code, expected)
                self.assertTrue(body.closed)


@patch.object(streaming, 'PROVIDER', 'openai')
class ReplyPolicyTests(unittest.TestCase):
    def test_budget_is_shared_across_sse_json_and_not_spent_by_routing(self):
        hard = {'route': 'personal', 'question': '请比较三层的关系',
                'reading_focus': ['year', 'month', 'day']}
        with patch.object(streaming, '_until_upgrade', 0):
            for j in range(21):
                streaming.chat_request('router', {}, 'routing')
                streaming.chat_request('summary', {}, 'summary')
                req = streaming.chat_request('writer', hard, 'answer')
                self.assertEqual(req['model'], 'gpt-6.2-sol')
                self.assertEqual(req['reasoning_effort'], 'medium' if j % 10 == 0 else 'low')

    def test_cheap_text_does_not_take_over_translation_memory_and_images(self):
        def route(question, **extra):
            data = dict(route='chat', answer_mode='renli', question=question, **extra)
            request = streaming.chat_request('writer', data, 'answer')
            return request['model'], request['reasoning_effort']
        self.assertEqual(route('早安'), ('gpt-6-luna', 'none'))
        self.assertEqual(route('怎么量门宽？'), ('gpt-6.1-terra', 'none'))
        for q, args in [('早安', dict(text_task=True, delivery_language='en')),
                        ('改写刚才那句。', dict(text_task=True)),
                        ('你好', dict(image_jpeg='fixture')), ('我好孤独', {}), ('我好想哭', {}), ('我有点难过。', {})]:
            self.assertEqual(route(q, **args), ('gpt-6.2-sol', 'low'))


class JSONModelTests(unittest.TestCase):
    @patch.object(streaming, 'PROVIDER', 'deepseek')
    def test_existing_provider_never_uses_openai_credentials_or_budget(self):
        with (patch.object(advisory, 'private_file', return_value='fixture') as key,
              patch.object(advisory, 'remote', return_value={'choices':[{
                  'finish_reason':'stop','message':{'content':'{"route":"chat"}'}}]}) as upstream):
            for purpose, size in [('routing',512), ('summary',160)]:
                advisory.model_json('测试', {'provider':'openai'}, purpose)
                self.assertEqual(key.call_args.args[0], 'GUIGUI_MODEL_KEY')
                url, _, request = upstream.call_args.args[:3]
                self.assertEqual(url, 'https://api.deepseek.com/chat/completions')
                self.assertEqual((request['model'],request['thinking']['type'],request['max_tokens']),
                                 ('deepseek-flash','disabled',size))
                self.assertNotIn('reasoning_effort',request)
            request = streaming.chat_request('测试', {'route':'personal'}, 'answer')
            self.assertEqual((request['thinking']['type'],request['max_tokens']), ('enabled',12288))
            self.assertNotIn('store', request)

    @patch.object(streaming, 'PROVIDER', 'openai')
    def test_openai_key_absent_never_falls_back(self):
        with (patch.object(advisory, 'private_file', return_value='') as read,
              patch.object(streaming, 'open_upstream', side_effect=AssertionError),
              patch.object(advisory, 'open_upstream', side_effect=AssertionError)):
            for fn in (advisory.model_json, streaming.model_text):
                with self.assertRaises(storage.Fault) as err:
                    fn('测试', {'provider':'deepseek'}, 'answer')
                self.assertEqual(err.exception.code,'model_unconfigured')
            self.assertEqual([c.args[0] for c in read.call_args_list], ['GUIGUI_OPENAI_KEY'] * 2)

    @patch.object(streaming, 'PROVIDER', 'openai')
    def test_classification_and_final_answer_use_separate_reasoning_settings(self):
        choice = {'finish_reason': 'stop', 'message': {
            'reasoning_content': 'private deliberation',
            'content': '{"answer":"可见正文","source_ids":[]}'}}
        with (patch.object(advisory, 'private_file', return_value='fixture'),
              patch.object(advisory, 'remote', return_value={'choices': [choice]}) as upstream):
            advisory.model_json('路由', {'question': '有什么出处？'}, 'routing')
            route_request = upstream.call_args.args[2]
            self.assertEqual((route_request['model'], route_request['reasoning_effort']), ('gpt-6-luna', 'none'))
            result = advisory.model_json('回答', {'route': 'theory'}, 'answer')
            final_request = upstream.call_args.args[2]
        self.assertEqual(upstream.call_args.args[0], 'https://api.openai.com/v1/chat/completions')
        self.assertEqual((final_request['model'], final_request['reasoning_effort']), ('gpt-6.2-sol', 'low'))
        self.assertGreater(final_request['max_completion_tokens'], route_request['max_completion_tokens'])
        for request in (route_request, final_request):
            self.assertIs(request['store'], False)
            self.assertEqual(request['response_format'], {'type': 'json_object'})
            self.assertFalse({'thinking','temperature','max_tokens'} & request.keys())
        self.assertEqual(result, {'answer': '可见正文', 'source_ids': []})

    def test_completed_whitespace_json_uses_verified_text_stream_once(self):
        empty = {'choices':[{'finish_reason':'stop','message':{'content':'  \n ', 'reasoning_content':'hidden'}}]}
        body = {'route':'chat','question':'先问我一个问题。'}
        answer = '这次会上，你最想确认哪件事？'
        def stream(system, data, purpose, emit):
            emit(answer)
            return answer
        with (patch.object(advisory, 'private_file',return_value='fixture'),
              patch.object(advisory, 'remote',return_value=empty) as first,
              patch.object(streaming,'model_text',side_effect=stream) as second):
            self.assertEqual(advisory.compose(body,{},None),(answer,[]))
        first.assert_called_once()
        second.assert_called_once()

    def test_completed_plain_reply_recollected_once_without_changing_the_question(self):
        body = {'route':'chat', 'question':'只讲怎么读，不查我的排盘。'}
        raw = {'choices':[dict(finish_reason='stop', message={'content':'旧稿不进入新请求'})]}
        with (patch.object(advisory, 'private_file', return_value='fixture'),
              patch.object(advisory, 'remote', return_value=raw) as first,
              patch.object(streaming, 'model_text', return_value='从表头的起始时间看起。') as retry):
            self.assertEqual(advisory.compose(body, {}, None), ('从表头的起始时间看起。', []))
        first.assert_called_once()
        retry.assert_called_once()
        self.assertEqual(retry.call_args.args[1]['question'], body['question'])
        self.assertNotIn('旧稿', str(retry.call_args))

    def test_blocked_or_incomplete_json_never_uses_answer_recovery(self):
        body = {'route':'chat', 'question':'晚餐吃什么？'}
        for finish, extra in [('content_filter', {}), ('stop', {'refusal':'refused'}), ('length', {})]:
            raw = {'choices':[dict(finish_reason=finish, message=dict(content='没有完成', **extra))]}
            with (self.subTest(finish=finish), patch.object(advisory, 'private_file', return_value='fixture'),
                  patch.object(advisory, 'remote', return_value=raw), patch.object(streaming, 'model_text') as retry):
                with self.assertRaises(storage.Fault):
                    advisory.compose(body, {}, None)
                retry.assert_not_called()

    def test_json_truncation_rejects_even_parseable_content(self):
        truncated = {'finish_reason': 'length', 'message': {'content': '{"answer":"partial"}'}}
        with (patch.object(advisory, 'private_file', return_value='fixture'),
              patch.object(advisory, 'remote', return_value={'choices': [truncated]})):
            with self.assertRaises(storage.Fault) as error:
                advisory.model_json('回答', {'route': 'theory'}, 'answer')
        self.assertEqual(error.exception.code, 'model_response')


class StreamingTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(storage, 'DB', root/'synthetic.sqlite'))
        storage.initialize()
        self.token = 'test-session'
        self.cid = str(uuid.uuid4())
        self.payload = {'content': '说一句简短的话。', 'client_id': 'turn-1'}
        self.archive = stack.enter_context(contextlib.closing(storage.conn()))
        with self.archive as con:
            con.execute('INSERT INTO accounts(id,username,password_digest,profile) VALUES(?,?,?,NULL)', ('mine','mine','unused'))
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('mine','mine','user','active')")
            con.execute('INSERT INTO sessions VALUES(?,?,?)', (storage.token_hash(self.token),'mine',int(time.time())+3600))
            con.execute('INSERT INTO conversations VALUES(?,?,?,?,?)', (self.cid,'mine','新对话','0','0'))
        self.release = threading.Event()
        self.responses = None
        self.upstream_requests = []
        self.route = {'route': 'chat'}
        owner = self

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.upstream_requests.append(request)
                self.send_response(200)
                if not request.get('stream'):
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    answer = {'answer': '旧版可见正文。', 'source_ids': []}
                    message = {'content': json.dumps(answer), 'reasoning_content': 'private deliberation'}
                    self.wfile.write(json.dumps({'choices': [{'message': message, 'finish_reason': 'stop'}]}).encode())
                    return
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.end_headers()
                try:
                    for chunk in owner.responses():
                        self.wfile.write(chunk.encode())
                        self.wfile.flush()
                except (OSError, ValueError):
                    pass

        def start_server(handler):
            instance = ThreadingHTTPServer(('127.0.0.1',0),handler)
            worker = threading.Thread(target=instance.serve_forever, kwargs={'poll_interval':0.02}, daemon=True)
            worker.start()
            stack.callback(instance.server_close)
            stack.callback(instance.shutdown)
            return instance.server_address

        upstream = start_server(Upstream)
        self.api = start_server(server.Handler)
        stack.callback(self.release.set)
        stack.enter_context(patch.object(advisory,'private_file',return_value='not-a-key'))
        # Only the TCP destination changes. Real urllib reads the fragmented SSE body.
        endpoint = 'http://%s:%s/completions' % upstream
        stack.enter_context(patch.object(streaming,'model_endpoint',return_value=endpoint))
        stack.enter_context(patch.object(advisory,'model_endpoint',return_value=endpoint))
        original_model_json = advisory.model_json
        def route_or_answer(system, payload, purpose):
            if purpose == 'routing':
                return self.route
            return original_model_json(system, payload, purpose)
        stack.enter_context(patch.object(advisory,'model_json',side_effect=route_or_answer))

    def request(self, *, payload=None, token=None, stream=True, suffix=''):
        connection = http.client.HTTPConnection(*self.api, timeout=4)
        self.addCleanup(connection.close)
        headers = {'Authorization':'Bearer '+(self.token if token is None else token),
                   'Content-Type':'application/json',
                   'Accept':'text/event-stream' if stream else 'application/json'}
        connection.request('POST','/guigui/api/v1/conversations/'+self.cid+'/messages'+suffix,
                           json.dumps(self.payload if payload is None else payload).encode(), headers)
        response = connection.getresponse()
        self.addCleanup(response.close)
        return response

    def saved(self):
        return [tuple(row) for row in self.archive.execute('SELECT role,content FROM messages ORDER BY rowid')]

    def save_profile(self, profile):
        with contextlib.closing(http.client.HTTPConnection(*self.api, timeout=4)) as conn:
            conn.request('PUT', server.PREFIX + '/profile', json.dumps({'profile': profile}).encode(),
                         {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'})
            with conn.getresponse() as response:
                self.assertEqual(response.status, 200)
                return json.load(response)

    def test_current_settings_reach_json_and_stream_writers_after_an_incorrect_old_reply(self):
        pillars = {'year': '甲子', 'month': '丙寅', 'day': '戊辰', 'hour': '壬子'}
        profile = dict(calendar='lunar', year=1998, month=5, leap_month=True, day=11,
                       gender='female', hour_known=True, hour=0, minute=7, birthplace='合成测试地点',
                       birth_timezone='Asia/Shanghai', birth_longitude=0, pillars=pillars)
        saved = self.save_profile(profile)
        stale = '我这里看不到你的性别。'
        with contextlib.closing(storage.conn()) as con, con:
            con.execute("INSERT INTO messages VALUES(?,?,?,'assistant',?,'[]','0')",
                        ('old-answer', self.cid, 'old-turn', stale))

        # The fixture deliberately classifies this mixed follow-up as ordinary chat.
        # A reply must still have the current fields, even if its memory says otherwise.
        response = self.request(stream=False, payload={
            'client_id': 'old-client', 'content': '我刚在设置里填过，接着看看前面这个问题吧。',
            'profile_revision': saved['profile_revision'],
        })
        self.assertEqual(response.status, 200)
        self.assertEqual(json.load(response)['message']['content'], '旧版可见正文。')
        writer = json.loads(self.upstream_requests[-1]['messages'][1]['content'])
        self.assertEqual(writer['saved_profile'], profile)
        self.assertEqual(writer['route'], 'chat')
        self.assertIn(stale, [row['content'] for row in writer['memory']['archive']])

        saved = self.save_profile(dict(profile, gender='male'))
        self.responses = self.normal
        self.release.set()
        response = self.request(payload={'client_id': 'ios', 'content': '按我的八字看看婚恋吧。',
                                         'profile_revision': saved['profile_revision']})
        self.assertEqual(response.status, 200)
        while True:
            kind, body = event(response)
            if kind == 'done':
                break
            self.assertNotEqual(kind, 'error', body)
        self.assertEqual(body['message']['content'], '嗨， 我在。')
        writer = json.loads(self.upstream_requests[-1]['messages'][1]['content'])
        self.assertEqual(writer['saved_profile'], dict(profile, gender='male'))
        self.assertEqual(writer['route'], 'personal')

    def test_unknown_birth_details_do_not_become_known_in_ordinary_chat(self):
        profile = dict(calendar='solar', year=2000, month=1, day=2, leap_month=False,
                       gender='', hour_known=False, birthplace='测试地区', birth_timezone='Asia/Shanghai')
        # Settings can carry stale clock components while the "unknown time" switch is on.
        saved = self.save_profile(dict(profile, hour=12, minute=0))
        response = self.request(stream=False, payload={
            'client_id': 'unknown-hour', 'content': '我想找点轻松的话题。',
            'profile_revision': saved['profile_revision'],
        })
        self.assertEqual(response.status, 200)
        self.assertEqual(json.load(response)['message']['content'], '旧版可见正文。')
        writer = json.loads(self.upstream_requests[-1]['messages'][1]['content'])
        self.assertNotIn('saved_profile', writer)
        self.assertNotIn('chart_reading', writer)

        response = self.request(stream=False, payload={
            'client_id': 'unknown-hour-requested', 'content': '重新用我的档案。',
            'profile_revision': saved['profile_revision'],
        })
        self.assertEqual(response.status, 200)
        json.load(response)
        writer = json.loads(self.upstream_requests[-1]['messages'][1]['content'])
        facts = writer['saved_profile']
        self.assertFalse(facts['hour_known'])
        self.assertFalse(facts.get('gender'))
        for key in ('hour', 'minute', 'birth_longitude', 'pillars'):
            self.assertNotIn(key, facts)
        self.assertEqual(facts['birthplace'], profile['birthplace'])

    def test_incomplete_birth_has_matching_stream_and_history_without_reusing_a_chart(self):
        profile = dict(calendar='solar', date_known=True, year=2000, month=1, day=2, leap_month=False,
                       gender='female', hour_known=False, birthplace='测试地区', birth_timezone='Asia/Shanghai')
        saved = self.save_profile(profile)
        self.route = {'route':'personal','chart_request':'self','reading_focus':['year']}
        response = self.request(payload={'client_id':'missing', 'content':'今年工作运势如何？',
                                        'profile_revision':saved['profile_revision']})
        self.assertEqual(event(response)[0],'start')
        kind, body = event(response)
        self.assertEqual(kind,'delta')
        for missing in ('出生时分','出生地经度'):
            self.assertIn(missing,body['text'])
        kind, final = event(response)
        self.assertEqual(kind,'done')
        self.assertEqual(final['message']['content'],body['text'])
        self.assertEqual(self.saved()[-1],('assistant',body['text']))
        self.assertFalse(self.upstream_requests)

    def test_explicit_profile_lookup_returns_only_requested_field(self):
        profile = dict(calendar='solar', year=2000, month=1, day=2, leap_month=False,
                       gender='female', hour_known=False, birthplace='测试地区',
                       birth_timezone='Asia/Shanghai', birth_longitude=-12.75)

        def lookup(field, question):
            with patch.object(advisory, 'model_json', return_value={'route': 'profile', 'fields': [field]}):
                response = self.request(stream=False, payload={'client_id': field, 'content': question})
                self.assertEqual(response.status, 200)
                answer = json.load(response)['message']['content']
            for unrelated in ('测试地区', '2000', 'Asia/Shanghai'):
                self.assertNotIn(unrelated, answer)
            return answer

        # An account name exists even before birth settings are created.
        self.assertIn('mine', lookup('username', '我的账号用户名是什么？'))
        self.save_profile(profile)
        self.assertIn('女', lookup('gender', '我的档案里性别填的是什么？'))
        longitude = lookup('longitude', '我保存的出生地经度是多少？')
        self.assertIn('12.75', longitude)
        self.assertTrue('西' in longitude or '-12.75' in longitude, longitude)

    def test_translation_and_other_person_never_use_my_birth_settings(self):
        profile = dict(calendar='solar', year=2000, month=1, day=2, leap_month=False,
                       gender='female', hour_known=False, birthplace='测试私人地点', birth_timezone='Asia/Shanghai')
        self.save_profile(profile)
        cases = (
            ('text_task', '请把“我的性别填了什么”翻译成英语。'),
            ('other', '朋友请我问她的出生地填了什么。'),
        )
        for subject, question in cases:
            with self.subTest(subject=subject):
                self.route = {'route': 'profile', 'fields': ['place'], 'chart_request': subject}
                response = self.request(stream=False, payload={'client_id': subject, 'content': question})
                self.assertEqual(response.status, 200)
                self.assertEqual(json.load(response)['message']['content'], '旧版可见正文。')
                payload = self.upstream_requests[-1]['messages'][1]['content']
                self.assertEqual(json.loads(payload)['question'], question)
                self.assertNotIn('saved_profile', json.loads(payload))
                self.assertNotIn(profile['birthplace'], payload)

    def normal(self):
        yield ': keep-alive\n\n'
        yield packet(reasoning_content='never expose')
        yield packet('  嗨， ')
        if not self.release.wait(3):
            return
        yield packet('我在。\n')
        yield packet('', 'stop')
        yield 'data: [DONE]\n\n'

    def check_chat_writer(self, request):
        if streaming.PROVIDER == 'openai':
            self.assertEqual((request['model'], request['reasoning_effort']), ('gpt-6.1-terra','none'))
            self.assertIs(request['store'], False)
        else:
            self.assertEqual((request['model'], request['reasoning_effort']), ('deepseek-flash','high'))
            self.assertNotIn('store', request)

    def test_real_eager_delta_and_durable_final_and_replay(self):
        self.responses = self.normal
        result = self.request()
        self.assertEqual(result.status, 200)
        self.assertEqual(result.headers.get_content_type(),'text/event-stream')
        self.assertEqual(result.headers['X-Accel-Buffering'],'no')
        self.assertEqual(wire_event(result), ('start',{'client_id':'turn-1'}))
        self.assertEqual(wire_event(result), ('progress',{'phase':'understanding'}))
        self.assertEqual(wire_event(result), ('progress',{'phase':'composing'}))
        # Upstream is still blocked; neither later content nor a committed assistant exists yet.
        self.assertEqual(wire_event(result), ('delta',{'text':'嗨，','answer_mode':'renli'}))
        self.assertEqual(self.saved(), [('user',self.payload['content'])])
        self.release.set()
        self.assertEqual(wire_event(result), ('delta',{'text':' 我在。'}))
        kind, reply = wire_event(result)
        self.assertEqual(kind, 'done')
        self.assertEqual(reply['message']['content'], '嗨， 我在。')
        self.assertEqual(reply['message']['answer_mode'], 'renli')
        self.assertNotIn('answer_mode', reply['user_message'])
        self.assertEqual(reply['message']['citations'], [])
        self.assertEqual(self.saved()[-1], ('assistant','嗨， 我在。'))
        replay = self.request()
        self.assertEqual(wire_event(replay)[0], 'start')
        self.assertEqual(wire_event(replay), ('done',reply))
        json_replay = self.request(stream=False)
        self.assertEqual(json.loads(json_replay.read()), reply)
        with contextlib.closing(http.client.HTTPConnection(*self.api, timeout=5)) as conn:
            conn.request('GET', server.PREFIX+'/memory/search?q='+urllib.parse.quote('我在'),
                         headers={'Authorization':'Bearer '+self.token})
            search = json.load(conn.getresponse())['messages']
        self.assertEqual(search, [dict(reply['message'], conversation_id=self.cid)])
        self.assertEqual(len(self.upstream_requests), 1)
        self.assertIs(self.upstream_requests[0]['stream'], True)
        self.check_chat_writer(self.upstream_requests[0])

    def test_feng_shui_progress_before_detail_and_retry_keeps_the_mode(self):
        import test_feng_shui as layout
        # Hold the writer so the mode must reach the wire before any detail is available.
        def write(system, data, purpose):
            self.assertEqual(purpose, 'answer')
            self.assertTrue(self.release.wait(3))
            return layout.READING

        for i, (question, phase) in enumerate((('帮我看看家居风水', 'composing'),
                                               (layout.QUESTION, 'reading'))):
            payload = dict(content=question, client_id='layout-' + str(i))
            self.release.clear()
            with patch.object(advisory, 'model_json', side_effect=write) as model:
                response = self.request(payload=payload)
                try:
                    self.assertEqual(wire_event(response)[0], 'start')
                    self.assertEqual(wire_event(response), ('progress', {'phase':'understanding'}))
                    kind, progress = wire_event(response)
                    self.assertEqual((kind, progress['phase'], progress['answer_mode']), ('progress', phase, 'tianji'))
                    self.assertEqual(bool(progress.get('sources')), phase == 'reading')
                    self.assertEqual(self.saved()[-1], ('user', question))
                finally:
                    self.release.set()
                self.assertEqual(event(response), ('delta', {'text':layout.SHORT, 'answer_mode':'tianji'}))
                kind, result = event(response)
                self.assertEqual((kind, result['message']['answer_mode']), ('done', 'tianji'))
                repeat = self.request(payload=payload)
                self.assertEqual(wire_event(repeat)[0], 'start')
                self.assertEqual(wire_event(repeat), ('done', result))
                self.assertEqual(json.load(self.request(payload=payload, stream=False)), result)
                model.assert_called_once()

    def test_feng_shui_failure_retry_and_return_to_chat(self):
        import test_feng_shui as layout
        with patch.object(advisory, 'model_json', side_effect=[{'detail':' '}, layout.READING]):
            payload = dict(self.payload, content=layout.QUESTION)
            first = self.request(payload=payload)
            self.assertEqual(event(first)[0], 'start')
            self.assertEqual(event(first)[0], 'error')
            self.assertFalse(self.archive.execute('SELECT * FROM answer_modes').fetchall())
            second = self.request(payload=payload)
            self.assertEqual(event(second)[0], 'start')
            self.assertEqual(event(second)[1]['answer_mode'], 'tianji')
            self.assertEqual(event(second)[1]['message']['answer_mode'], 'tianji')
        self.responses = self.normal
        self.release.set()
        self.route = {'route':'feng_shui'}
        reply = self.request(payload=dict(client_id='daily', content='别再讲风水了，只聊采光'))
        self.assertEqual(wire_event(reply)[0], 'start')
        while True:
            kind, data = wire_event(reply)
            if kind != 'progress':
                break
            self.assertNotIn('sources', data)
            self.assertNotEqual(data.get('answer_mode'), 'tianji')
        self.assertEqual((kind, data['answer_mode']), ('delta','renli'))
        self.assertEqual(event(reply)[0], 'delta')
        self.assertEqual(event(reply)[1]['message']['answer_mode'], 'renli')
        with contextlib.closing(http.client.HTTPConnection(*self.api, timeout=5)) as conn:
            conn.request('GET', server.PREFIX+'/conversations/'+self.cid+'/messages',
                         headers={'Authorization': 'Bearer ' + self.token})
            history = json.load(conn.getresponse())['messages']
        self.assertEqual([m.get('answer_mode') for m in history], [None,'tianji',None,'renli'])

    def test_truncated_and_retry_same_id(self):
        self.responses = lambda: iter([packet('未完成'),packet('', 'stop')])
        response = self.request()
        self.assertEqual(event(response)[0], 'start')
        self.assertEqual(event(response), ('delta',{'text':'未完成','answer_mode':'renli'}))
        kind, err = event(response)
        self.assertEqual((kind,err['status'],err['error']['code']),('error',502,'model_stream_incomplete'))
        self.assertEqual(self.saved(), [('user',self.payload['content'])])
        self.responses = self.normal
        self.release.set()
        retry = self.request()
        self.assertEqual([event(retry)[0] for _ in range(4)], ['start','delta','delta','done'])
        self.assertEqual(len(self.saved()), 2)

    def test_fresh_legacy_json_turn_uses_chat_model_and_stores_only_visible_text(self):
        response = self.request(stream=False)
        self.assertEqual(response.status, 200)
        reply = json.loads(response.read())
        self.assertEqual(reply['message']['content'], '旧版可见正文。')
        self.assertEqual(reply['message']['answer_mode'], 'renli')
        self.assertEqual(self.saved()[-1], ('assistant', '旧版可见正文。'))
        self.check_chat_writer(self.upstream_requests[0])

    def test_auth_profile_and_idempotency_conflicts_before_headers(self):
        for tok, body, status in [('invalid',self.payload,401),
                                  (self.token,dict(self.payload,profile_revision='stale'),409),
                                  (self.token,dict(self.payload,client_id='?'),400)]:
            response = self.request(token=tok,payload=body)
            self.assertEqual(response.status,status)
            self.assertEqual(response.headers.get_content_type(),'application/json')
        self.assertFalse(self.saved())
        self.responses = self.normal
        self.release.set()
        response = self.request()
        while event(response)[0]!='done':
            pass
        conflict = self.request(payload=dict(self.payload,content='另一个问题'))
        self.assertEqual(conflict.status,409)
        self.assertEqual(json.loads(conflict.read())['error']['code'],'id_conflict')

    def test_revoked_midstream_stops_before_next_delta(self):
        self.responses = self.normal
        response = self.request()
        self.assertEqual(event(response)[0], 'start')
        self.assertEqual(event(response)[0], 'delta')
        with contextlib.closing(storage.conn()) as con, con:
            con.execute('DELETE FROM sessions')
        self.release.set()
        kind, body = event(response)
        self.assertEqual((kind,body['status'],body['error']['code']),('error',401,'session_expired'))
        self.assertEqual(len(self.saved()),1)

    def disconnect(self, response):
        response.fp.raw._sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii',1,0))
        response.close()

    def test_client_disconnect_discards_partial_reply_and_releases_lock(self):
        self.responses = self.normal
        response = self.request()
        self.assertEqual(event(response)[0], 'start')
        self.assertEqual(event(response)[0], 'delta')
        self.disconnect(response)
        # The initial provider is still silent and blocked. Cancellation must wake its
        # read and release the conversation, without the provider sending another token.
        self.responses = lambda: iter([packet('重试成功','stop'),'data: [DONE]\n\n'])
        retry = self.request()
        self.assertEqual(event(retry)[0], 'start')
        self.assertEqual(event(retry), ('delta',{'text':'重试成功','answer_mode':'renli'}))
        self.assertEqual(event(retry)[1]['message']['content'],'重试成功')
        self.assertEqual(self.saved(),[('user',self.payload['content']),('assistant','重试成功')])
        self.release.set()

    def background_turn(self):
        self.payload['continue_in_background'] = True
        self.responses = self.normal
        response = self.request()
        self.assertEqual(event(response)[0], 'start')
        self.assertEqual(event(response), ('delta', {'text':'嗨，','answer_mode':'renli'}))
        return response

    def wait_for_attempt(self):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            row = self.archive.execute('SELECT status,error_code FROM chat_attempts ORDER BY id DESC LIMIT 1').fetchone()
            if row and row['status'] != 'running':
                return tuple(row)
            time.sleep(0.01)
        self.fail('Turn did not finish')

    def cancel(self, *, client='turn-1', token=None):
        return self.request(payload={}, stream=False, token=token, suffix='/'+client+'/cancel')

    def test_background_turn_without_birth_date_finishes_and_allows_next_message(self):
        from test_birth_access import PROFILE
        self.save_profile(dict(PROFILE, date_known=False))
        self.responses = self.normal
        self.release.set()
        for client in ('first', 'second'):
            response = self.request(payload=dict(self.payload, client_id=client, continue_in_background=True))
            self.assertEqual(response.status, 200)
            self.assertIn(b'event: done', response.read())
            self.assertNotIn(('mine', self.cid), server.BACKGROUND_TURNS)
        self.assertEqual([role for role, _ in self.saved()], ['user','assistant'] * 2)

    def test_background_disconnect_busy_then_replay_without_second_generation(self):
        self.disconnect(self.background_turn())
        with contextlib.ExitStack() as full:
            for _ in range(server.MODEL_LIMIT - 1):
                full.enter_context(server.gated())
            busy = self.request()
            self.assertEqual(busy.status, 409)
            self.assertEqual(json.load(busy)['error']['code'], 'conversation_busy')
        self.release.set()
        self.assertEqual(self.wait_for_attempt(), ('completed', None))
        self.assertEqual(self.saved(), [('user',self.payload['content']), ('assistant','嗨， 我在。')])
        replay = self.request()
        self.assertEqual(event(replay)[0], 'start')
        kind, done = event(replay)
        self.assertEqual((kind, done['message']['content']), ('done','嗨， 我在。'))
        self.assertFalse(json.load(self.cancel())['cancelled'])
        self.assertEqual(json.load(self.request(stream=False)), done)
        self.assertEqual(len(self.upstream_requests), 1)

    def test_background_disconnect_before_headers_still_completes(self):
        self.responses = self.normal
        self.release.set()
        with patch.object(server.Handler, 'end_headers', side_effect=BrokenPipeError):
            with self.assertRaises(http.client.RemoteDisconnected):
                self.request(payload=dict(self.payload, continue_in_background=True))
        self.assertEqual(self.wait_for_attempt(), ('completed', None))
        self.assertEqual(self.saved()[-1], ('assistant','嗨， 我在。'))

    def test_background_cancel_checks_owner_and_interrupts_silent_upstream(self):
        self.disconnect(self.background_turn())
        with self.archive as con:
            con.execute("INSERT INTO accounts(id,username,password_digest) VALUES('other','other','unused')")
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('other','other','user','active')")
            con.execute('INSERT INTO sessions VALUES(?,?,?)', (storage.token_hash('other'),'other',int(time.time())+3600))
        self.assertEqual(self.cancel(token='invalid').status, 401)
        self.assertEqual(self.cancel(token='other').status, 404)
        self.assertFalse(json.load(self.cancel(client='unrelated'))['cancelled'])
        self.assertEqual(json.load(self.cancel()), {'ok':True, 'cancelled':True})
        self.assertEqual(self.wait_for_attempt(), ('disconnected', 'cancelled'))
        self.assertEqual(self.saved(), [('user',self.payload['content'])])
        self.assertFalse(json.load(self.cancel())['cancelled'])

    def test_background_logout_after_disconnect_prevents_commit(self):
        self.disconnect(self.background_turn())
        with self.archive as con:
            con.execute('DELETE FROM sessions')
        self.release.set()
        self.assertEqual(self.wait_for_attempt(), ('failed','session_expired'))
        self.assertEqual(self.saved(), [('user',self.payload['content'])])

    def test_background_stop_while_connected_then_immediate_manual_retry(self):
        live = self.background_turn()
        self.assertTrue(json.load(self.cancel())['cancelled'])
        # The first provider is still blocked. A manual retry may reuse the original question.
        self.responses = lambda: iter([packet('重试完成','stop'),'data: [DONE]\n\n'])
        retry = self.request()
        self.assertEqual(retry.status, 200)
        self.assertEqual(live.read(), b'')
        self.assertEqual([event(retry)[0] for _ in range(3)], ['start','delta','done'])
        self.assertEqual(self.saved(), [('user',self.payload['content']),('assistant','重试完成')])

    def test_background_stop_before_commit_rolls_back_finished_answer(self):
        # Give the stop request a valid token that needs no renewal write.
        with self.archive as con:
            con.execute('UPDATE sessions SET expires=?', (int(time.time()) + storage.TTL + 60,))
        inserted = threading.Event()
        resume = threading.Event()
        save_detail = storage.save_detail

        def pause_after_insert(*args, **kwargs):
            save_detail(*args, **kwargs)
            inserted.set()
            resume.wait(4)

        with patch.object(storage, 'save_detail', pause_after_insert):
            live = self.background_turn()
            self.release.set()
            try:
                self.assertTrue(inserted.wait(2))
                self.assertTrue(json.load(self.cancel())['cancelled'])
            finally:
                resume.set()
            self.assertNotIn(b'event: done', live.read())
        self.assertEqual(self.wait_for_attempt(), ('disconnected', 'cancelled'))
        self.assertEqual(self.saved(), [('user',self.payload['content'])])
        self.assertIsNone(self.archive.execute('SELECT 1 FROM answer_modes').fetchone())

    def test_slow_peer_has_bounded_socket_writes(self):
        with contextlib.ExitStack() as stack:
            a, b = socket.socketpair()
            stack.callback(a.close)
            stack.callback(b.close)
            a.setsockopt(socket.SOL_SOCKET,socket.SO_SNDBUF,4096)
            a.settimeout(0.05)
            writer = stack.enter_context(a.makefile('wb',buffering=0))
            # BaseHTTPRequestHandler's unbuffered _SocketWriter uses sendall.
            proxy = SimpleNamespace(connection=a,wfile=SimpleNamespace(write=a.sendall,flush=writer.flush))
            output = server.TurnStream(proxy)
            with self.assertRaises(server.PeerClosed):
                output._write(b'x'*1024*1024)
            self.assertTrue(output.closed.is_set())

    def test_only_verified_citation_and_body_reach_clients(self):
        entry = advisory.CLASSICS[0]
        selected = {'route':'theory','ids':[entry['id']]}
        self.responses = lambda: iter([packet('["'+entry['id']),packet('"]\n\n  这段讲的是印。'),
                                       packet('再看条件。','stop'),'data: [DONE]\n\n'])
        with (patch.object(advisory,'model_json',return_value=selected),
              patch.object(advisory.classics_search,'retrieve',return_value={entry['id']:entry})):
            result=self.request()
            self.assertEqual(wire_event(result)[0],'start')
            self.assertEqual(wire_event(result),('progress',{'phase':'understanding'}))
            # Catalogue-only guidance contains no verified passage to display.
            self.assertEqual(wire_event(result),('progress',{'phase':'composing','answer_mode':'tianji'}))
            self.assertEqual(wire_event(result),('delta',{'text':'这段讲的是印。','answer_mode':'tianji'}))
            self.assertEqual(event(result),('delta',{'text':'再看条件。'}))
            kind,body=event(result)
            self.assertEqual(kind,'done')
            self.assertEqual(body['message']['citations'],[{'book':entry['book'],'chapter':entry['chapter']}])
            self.assertEqual(body['message']['content'],'这段讲的是印。再看条件。')
            self.responses = lambda: iter([packet('["unknown"]\n错误引用正文。','stop'),'data: [DONE]\n\n'])
            invalid=self.request(payload=dict(self.payload,client_id='unknown-source'))
            self.assertEqual(event(invalid)[0],'start')
            kind,body=event(invalid)
            self.assertEqual((kind,body['error']['code']),('error','model_response'))

    def test_reading_progress_lists_only_distinct_public_chapters_before_prose(self):
        excerpt = dict(book='穷通宝鉴', chapter='三冬戊土', quote='合成测试录文。', source_kind='classical_primary_body')
        candidates = {'a': excerpt, 'b':dict(excerpt,quote='同一章的另一句。'),
                      'c':dict(excerpt,book='三命通会',chapter='卷一'),
                      'd':dict(excerpt,chapter='电子版第 74 页'),
                      'e':{'book':'子平真诠','chapter':'目录'}}
        self.responses = lambda: iter([packet('["a"]\n这段讲的是取法。','stop'), 'data: [DONE]\n\n'])
        with (patch.object(advisory,'model_json',return_value={'route':'theory'}),
              patch.object(advisory.classics_search,'retrieve',return_value=candidates)):
            result = self.request()
            self.assertEqual(wire_event(result)[0], 'start')
            self.assertEqual(wire_event(result), ('progress', {'phase':'understanding'}))
            first = {'book':'穷通宝鉴','chapter':'三冬戊土'}
            self.assertEqual(wire_event(result), ('progress', {'phase':'reading','answer_mode':'tianji','sources':[
                first, {'book':'三命通会','chapter':'卷一'}]}))
            self.assertEqual(wire_event(result), ('delta', {'text':'这段讲的是取法。','answer_mode':'tianji'}))
            kind, done = wire_event(result)
            self.assertEqual(kind, 'done')
            self.assertEqual(done['message']['citations'], [first])
            self.assertEqual(done['message']['answer_mode'], 'tianji')
            self.assertEqual(self.saved()[-1], ('assistant','这段讲的是取法。'))

    def test_chart_progress_requires_saved_pillars(self):
        from test_gx_sync import PROFILE, WINDOW, sample
        route = {'route':'personal','reading_focus':['chart']}
        self.responses = lambda: iter([packet('先看月令。','stop'), 'data: [DONE]\n\n'])
        with patch.object(advisory,'model_json',return_value=route):
            for profile, expected in ((None,['composing']),(PROFILE,['chart','composing'])):
                phases = []
                result, citations = advisory.answer('详细分析我的八字', {}, profile, sample(),
                    observation_context=WINDOW, on_delta=lambda _:None, on_progress=phases.append)
                self.assertEqual(phases, expected)
                self.assertEqual((result,citations), ('先看月令。',[]))

    def test_invalid_model_terminal_states_and_hidden_fields(self):
        streams = [[packet('截断','length'),'data: [DONE]\n\n'],
                   [packet('短句'),'data: [DONE]\n\n'],
                   ['data: {"error":{"message":"never expose"}}\n\n'],
                   [packet(reasoning_content='hidden'),packet('', 'stop'),'data: [DONE]\n\n']]
        for i, pieces in enumerate(streams):
            with self.subTest(i=i):
                self.responses=lambda: iter(pieces)
                r=self.request(payload=dict(self.payload,client_id='turn-'+str(i)))
                self.assertEqual(event(r)[0],'start')
                kind, val=event(r)
                if kind=='delta':kind,val=event(r)
                self.assertEqual((kind,val['error']['code']),('error','model_stream_incomplete'))
        self.assertTrue(all(role=='user' for role,_ in self.saved()))

    def test_markdown_symbols_are_stripped_across_split_stream_json_and_history(self):
        sample = (
            '### 一、`戊土`本命\n'
            '> **这叫取象，是事后用命理的语言打个比方。**\n'
            '- **年干**：`庚金`食神\n'
            '* *注意*：参考[阳宅指南](https://example.invalid/book)，不用~~焦虑~~。\n'
            '---\n'
            '| 柱位 | 干支 |\n'
            '| --- | --- |\n'
            '| **日柱** | `戊申` |\n'
            '```text\n'
            '保持西经 -12.75、3 * 4 = 12、3*4=12、早呀~、a_b、[注]原意。\n'
            '```\n'
        )
        expected = (
            '一、戊土本命\n'
            '这叫取象，是事后用命理的语言打个比方。\n'
            '年干：庚金食神\n'
            '注意：参考阳宅指南，不用焦虑。\n'
            '柱位 · 干支\n'
            '日柱 · 戊申\n'
            '保持西经 -12.75、3 * 4 = 12、3*4=12、早呀~、a_b、[注]原意。'
        )
        self.assertEqual(streaming.plain_text(sample).strip(), expected)
        for step in (1, 2, 3, 7):
            out = []
            cleaner = streaming.PlainStream(out.append)
            for idx in range(0, len(sample), step):
                cleaner.feed(sample[idx:idx + step])
            cleaner.finish()
            self.assertEqual(''.join(out).strip(), expected)

        # Split ** across separate SSE packets and verify deltas match stored plain text.
        self.responses = lambda: iter([
            packet('再用「火克金」来讲。*'),
            packet('*这叫取象，不是原因。*'),
            packet('*\n\n- **先养伤**，别熬夜。', 'stop'),
            'data: [DONE]\n\n',
        ])
        res = self.request(payload={'client_id': 'md-stream', 'content': '说一句简短的话。'})
        deltas = []
        while True:
            kind, body = wire_event(res)
            if kind == 'delta':
                deltas.append(body['text'])
            elif kind == 'done':
                break
        clean_reply = '再用「火克金」来讲。这叫取象，不是原因。\n\n先养伤，别熬夜。'
        self.assertEqual(''.join(deltas), clean_reply)
        self.assertEqual(body['message']['content'], clean_reply)
        self.assertEqual(self.saved()[-1], ('assistant', clean_reply))

        # Cited streaming header line stays parseable while body Markdown is removed.
        entry = advisory.CLASSICS[0]
        self.responses = lambda: iter([
            packet('`["' + entry['id'] + '"]`\n### **核心判断**\n这段讲的是`印`。', 'stop'),
            'data: [DONE]\n\n',
        ])
        with (patch.object(advisory, 'model_json', return_value={'route': 'theory', 'ids': [entry['id']]}),
              patch.object(advisory.classics_search, 'retrieve', return_value={entry['id']: entry})):
            cited = self.request(payload={'client_id': 'md-cited', 'content': '什么是印？'})
            while True:
                kind, done = wire_event(cited)
                if kind == 'done':
                    break
        self.assertEqual(done['message']['content'], '核心判断\n这段讲的是印。')

        # Historical assistant Markdown is cleaned on read and memory, while user text stays verbatim.
        with contextlib.closing(storage.conn()) as con, con:
            con.execute("INSERT INTO messages VALUES('u-md',?,'old-md','user','**用户原样星号**','[]','0')", (self.cid,))
            con.execute("INSERT INTO messages VALUES('a-md',?,'old-md','assistant','**历史加粗回复**','[]','0')", (self.cid,))
            rows = storage.turn_messages(con, self.cid, 'old-md')
            self.assertEqual(storage.as_message(rows[0])['content'], '**用户原样星号**')
            self.assertEqual(storage.as_message(rows[1])['content'], '历史加粗回复')
            mem = storage.memory(con, 'mine', self.cid, '星号', 'none')['archive']
            by_role = {r['role']: r['content'] for r in mem if r['content'] in ('**用户原样星号**', '历史加粗回复')}
            self.assertEqual(by_role, {'user': '**用户原样星号**', 'assistant': '历史加粗回复'})


if __name__=='__main__':
    unittest.main()
