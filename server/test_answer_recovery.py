"""Offline answer recovery through the JSON adapter and the SSE parser."""
import io
import json
import unittest
from unittest.mock import patch

import admin_view
import advisory
import streaming
import usage_meter
from storage import Fault
from test_usage_meter import Response, packet


def completion(content, finish='stop', **fields):
    message = dict(content=content, **fields)
    return {'choices': [{'message': message, 'finish_reason': finish}],
            'usage': {'prompt_tokens': 5, 'completion_tokens': 2}}


def stream(text, finish='stop'):
    return Response([packet(text, finish), {'choices': [], 'usage': {'total_tokens': 11}}])


class AnswerRecovery(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(streaming.model_pool, 'enabled', return_value=False))
        self.enterContext(patch.object(streaming, 'PROVIDER', 'openai'))
        self.key = self.enterContext(patch.object(advisory, 'private_file', return_value='fixture'))
        self.enterContext(patch.object(advisory, 'open_upstream', self.transport))
        self.enterContext(patch.object(streaming, 'open_upstream', self.transport))

    def transport(self, request, timeout):
        body = json.loads(request.data)
        self.requests.append(body)
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        if body.get('stream'):
            self.assertIsInstance(response, Response)
            return response
        return io.BytesIO(json.dumps(response).encode())

    def write(self, *responses, data=None, sources=None, delta=None, visible=False):
        self.responses = iter(responses)
        self.requests = []
        with streaming.request_scope(None), usage_meter.capture_usage() as meter:
            self.meter = meter
            if visible:
                streaming.visible_text()
            return advisory.compose(data or {'route': 'chat', 'question': '先看哪一页？'}, sources or {}, delta)

    def test_completed_bad_content_reuses_only_original_inputs(self):
        for content in [None, '', ' \n ', '{}', '[]', 'null', '"旧稿"', '{"other":"旧稿"}',
                        '{"answer":null}', '{"answer":" "}', '{"answer":"**"}',
                        '{"answer":3}', '{"answer":[]}', '{"answer":{"value":"旧稿"}}', '旧稿']:
            with self.subTest(content=content):
                result = self.write(completion(content), stream('**从第一页开始。**'))
                self.assertEqual(result, ('从第一页开始。', []))
                first, second = self.requests
                self.assertEqual(first['messages'][-1], second['messages'][-1])
                self.assertEqual(first['model'], second['model'])
                self.assertEqual(first['reasoning_effort'], second['reasoning_effort'])
                self.assertNotIn('旧稿', str(second) + str(self.meter.summary()))
                self.assertNotIn('format_retry', self.meter.calls[0])
                self.assertEqual(self.meter.calls[0]['issue'], 'invalid_format')
                self.assertEqual(self.meter.calls[0]['finish_reason'], 'stop')
                self.assertIs(self.meter.calls[1]['format_retry'], True)
                self.assertEqual(self.meter.summary()['total_tokens'], 18)
                admin = admin_view.usage_info(self.meter.summary())
                self.assertIn('输出格式错误', admin)
                self.assertEqual(admin.count('自动重试'), 1)

    def test_valid_answer_is_not_replayed(self):
        self.assertEqual(self.write(completion('{"answer":"**第一页。**"}')), ('第一页。', []))
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn('format_retry', self.meter.calls[0])

    def test_chart_does_not_override_terminal_provider_signals(self):
        data = {'route': 'personal', 'question': '今年呢？', 'chart_reading': {'status': 'ready'}}
        for raw, issue in [
                (completion('', 'length'), 'truncated'),
                (completion('{}', 'content_filter'), 'refusal'),
                (completion('{}', refusal='blocked'), 'refusal'),
                (completion([{'type': 'refusal', 'refusal': 'blocked'}]), 'refusal'),
                (completion('{"refusal":"blocked"}'), 'refusal'),
                (completion('', 'tool_calls'), 'invalid_tool_call'),
                (completion('{}', tool_calls=[{'type': 'function'}]), 'invalid_tool_call'),
                (completion('', function_call={}), 'invalid_tool_call'),
                (completion('', 'function_call'), 'invalid_tool_call'),
                (completion('', None), 'invalid_format'),
                ({'error': {'code': 'unknown'}}, None),
                ({'choices': []}, 'invalid_format')]:
            with self.subTest(raw=raw):
                with self.assertRaises(Fault):
                    self.write(raw, data=data)
                self.assertEqual(len(self.requests), 1)
                self.assertEqual(self.meter.calls[0].get('issue'), issue)

    def test_source_validation_uses_one_budget_for_json_and_header(self):
        data = {'route': 'theory', 'question': '解释这一句。'}
        sources = {'k': {'book': '合成书', 'chapter': '例一', 'quote': '青山如画。'}}
        with self.assertRaises(Fault):
            self.write(completion('{}'), stream('["other"]\n不能采用。'), data=data, sources=sources)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual([c['issue'] for c in self.meter.calls], ['invalid_format'] * 2)
        self.assertTrue(self.meter.calls[-1]['format_retry'])
        text, cited = self.write(completion('[]'), stream('["k"]\n原文是〖引1〗。'), data=data, sources=sources)
        self.assertEqual(text, '原文是“青山如画”。')
        self.assertEqual([row['book'] for row in cited], ['合成书'])
        with self.assertRaises(Fault):
            self.write(completion('{"answer":"旧稿","source_ids":["unknown"]}'), data=data, sources=sources)
        self.assertEqual(len(self.requests), 1)

    def test_rejected_retry_is_metered_and_does_not_trigger_a_third_request(self):
        for reason, issue in [('content_filter', 'refusal'), ('length', 'truncated')]:
            with self.subTest(reason=reason):
                with self.assertRaises(Fault):
                    self.write(completion('旧稿'), stream('不可见', reason))
                self.assertEqual(len(self.requests), 2)
                self.assertEqual(self.meter.calls[-1]['issue'], issue)
                self.assertTrue(self.meter.calls[-1]['format_retry'])
                self.assertEqual(self.meter.summary()['total_tokens'], 18)

    def test_visible_text_is_never_replayed(self):
        with self.assertRaises(Fault):
            self.write(completion('旧稿'), visible=True)
        self.assertEqual(len(self.requests), 1)
        seen = []
        interrupted = Response([packet('第一句。'), packet('只写了一半', 'length')])
        with self.assertRaises(Fault):
            self.write(interrupted, delta=seen.append)
        self.assertEqual(''.join(seen), '第一句。')
        self.assertEqual(len(self.requests), 1)

    def test_recovery_does_not_reset_first_text_deadline(self):
        def clock():
            return streaming.FIRST_TEXT_TIMEOUT + 1 if self.requests else 0
        with patch.object(streaming.time, 'monotonic', side_effect=clock), self.assertRaises(Fault):
            self.write(completion('{}'))
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn('format_retry', self.meter.calls[0])

    def test_transport_failover_does_not_renew_format_recovery(self):
        self.key.side_effect = lambda name, path: name
        with self.assertRaises(Fault):
            self.write(completion('{}'), OSError('offline'), completion('[]'))
        self.assertEqual([bool(c.get('format_retry')) for c in self.meter.calls], [False, True, False])
        self.assertEqual(len(self.requests), 3)


if __name__ == '__main__':
    unittest.main()
