import io
import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import advisory
import advisory_response
import streaming
import usage_meter
from storage import Fault
from test_usage_meter import Response, packet


class StreamDiagnostics(unittest.TestCase):
    def test_allowlist(self):
        usage_meter.record_issue(None, 'refusal')
        call = {}
        usage_meter.record_issue(call, 'secret', {'secret': 'private'})
        self.assertEqual(call, {})
        usage_meter.record_issue(call, 'invalid_tool_call', 'tool_calls')
        self.assertEqual(call, {'issue': 'invalid_tool_call', 'finish_reason': 'tool_calls'})

    def test_rejections_drop_text_count_usage_and_never_switch(self):
        rejected = packet('secret')
        rejected['choices'][0]['delta']['refusal'] = 'private'
        for packets, done, issue, finish in [
            ([rejected, packet('private', 'stop')], True, 'refusal', 'stop'),
            ([rejected, {'error': {'code': 'server_error'}}], True, 'refusal', None),
            ([rejected], False, 'refusal', None),
            ([{'choices': [{'finish_reason': 'content_filter'}]}], True, 'refusal', 'content_filter'),
            ([{'error': {'code': 'content_policy_violation'}}], True, 'refusal', None),
            ([packet('private', 'length')], True, 'truncated', 'length'),
            ([packet('private', 'secret')], True, 'invalid_format', None),
        ]:
            upstream = Response(packets + [{'choices': [], 'usage': {'total_tokens': 8}}], done=done)
            seen = []
            with (self.subTest(issue=issue, finish=finish), usage_meter.capture_usage() as meter,
                  patch.object(streaming, 'PROVIDER', 'openai'), streaming.request_scope(None),
                  patch.object(advisory, 'private_file', side_effect=['primary', 'backup']),
                  patch.object(streaming, 'open_upstream', return_value=upstream) as opened,
                  self.assertRaises(Fault) as caught):
                streaming.model_text('s', {}, 'answer', seen.append)
            self.assertEqual(caught.exception.code, 'model_stream_incomplete')
            self.assertEqual(caught.exception.model_issue, issue)
            opened.assert_called_once()
            self.assertEqual(seen, [])
            call, = meter.summary()['calls']
            self.assertEqual((call['issue'], call.get('finish_reason')), (issue, finish))
            self.assertEqual(call['total_tokens'], 8)
            self.assertNotRegex(json.dumps(call), 'secret|private')

    def test_filter_http_and_json(self):
        data = {'error': {'type': 'content_filter'}}
        self.assertEqual(streaming.check_model_error(data), 'refusal')
        for code in (400, 403):
            error = HTTPError('https://example.invalid', code, '', {}, io.BytesIO(json.dumps(data).encode()))
            with (usage_meter.capture_usage() as meter, patch.object(advisory, 'private_file', return_value='unused'),
                  patch.object(streaming, 'open_upstream', side_effect=error), self.assertRaises(Fault) as caught):
                streaming.model_text('s', {}, 'answer')
            self.assertEqual((caught.exception.code, caught.exception.model_issue), ('model_unavailable', 'refusal'))
            self.assertEqual(meter.calls[0]['issue'], 'refusal')

    def test_chart_rejection_is_final(self):
        data = {'question': '看我的八字', 'route': 'personal', 'chart_reading': {'status': 'ready'}}
        for issue in ('refusal', 'truncated'):
            error = Fault(502, 'model_response', 'test')
            error.model_issue = issue
            with patch.object(streaming, 'model_text') as fallback, self.assertRaises(Fault):
                advisory_response.compose(data, {}, None, None, model_json=Mock(side_effect=error))
            fallback.assert_not_called()

    def test_source_header_recovery_marks_only_first_attempt(self):
        seen = []
        data = {'question': '解释月令', 'route': 'theory'}
        responses = [Response([packet('不存在的键\n错误内容'), packet('[]\n仍需丢弃', 'stop'),
                               {'choices': [], 'usage': {'total_tokens': 7}}]),
                     Response([packet('[]\n先看月令。', 'stop')])]
        with (usage_meter.capture_usage() as meter, patch.object(advisory, 'private_file', return_value='unused'),
              patch.object(streaming, 'open_upstream', side_effect=responses)):
            advisory_response.compose(data, {'a': {}}, seen.append, None, model_json=None)
        self.assertEqual(''.join(seen), '先看月令。')
        first, second = meter.calls
        self.assertEqual((first['issue'], first['finish_reason'], first['total_tokens']), ('invalid_format', 'stop', 7))
        self.assertNotIn('issue', second)
        self.assertNotIn('format_retry', first)
        self.assertIs(second['format_retry'], True)

    def test_source_header_retry_can_fail(self):
        data = {'question': '解释月令', 'route': 'theory'}
        for final, issue in [('stop', 'invalid_format'), ('content_filter', 'refusal')]:
            replies = [Response([packet('不存在的键', 'stop')]), Response([packet('错误内容', final)])]
            with (usage_meter.capture_usage() as meter, patch.object(advisory, 'private_file', return_value='unused'),
                  patch.object(streaming, 'open_upstream', side_effect=replies), self.assertRaises(Fault)):
                advisory_response.compose(data, {'a': {}}, self.fail, None, model_json=None)
            first, second = meter.calls
            self.assertNotIn('format_retry', first)
            self.assertEqual((second['format_retry'], second['issue']), (True, issue))

    def test_invalid_answer_fields_mark_only_the_json_answer(self):
        data = {'question': '解释月令', 'route': 'theory'}
        for content in [{'answer': 3}, {'answer': '好', 'source_ids': 'a'},
                        {'answer': '好', 'source_ids': ['unknown']}]:
            response = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(content)}}]}
            with (usage_meter.capture_usage() as meter, patch.object(advisory, 'private_file', return_value='unused'),
                  patch.object(advisory, 'remote', return_value=response), self.assertRaises(Fault) as caught):
                usage_meter.start_call('routing', 'test')
                advisory_response.compose(data, {'a': {}}, None, None, model_json=advisory.model_json)
            self.assertEqual(caught.exception.code, 'model_response')
            routing, answer = meter.calls
            self.assertNotIn('issue', routing)
            self.assertEqual((answer['issue'], answer['finish_reason']), ('invalid_format', 'stop'))

    def test_length_overrides_late_provider_error_but_not_refusal(self):
        for extra, issue, reason in [([], 'truncated', 'length'),
                                     ([packet('secret', 'content_filter')], 'refusal', 'content_filter')]:
            packets = [packet('secret', 'length'), {'error': {'code': 'server_error'}}, *extra,
                       {'choices': [], 'usage': {'total_tokens': 9}}]
            replies = [Response(packets), Response([packet('OK', 'stop')])]
            with (usage_meter.capture_usage() as meter, patch.object(streaming, 'PROVIDER', 'openai'),
                  streaming.request_scope(None), patch.object(advisory, 'private_file', side_effect=['primary', 'backup']),
                  patch.object(streaming, 'open_upstream', side_effect=replies) as opened,
                  self.assertRaises(Fault) as caught):
                streaming.model_text('s', {}, 'answer', self.fail)
            opened.assert_called_once()
            self.assertEqual(caught.exception.model_issue, issue)
            call, = meter.calls
            self.assertEqual((call['issue'], call['finish_reason'], call['total_tokens']), (issue, reason, 9))

    def test_disconnect_before_finish_and_output_still_switches(self):
        replies = [Response([packet()], done=False), Response([packet('OK', 'stop')])]
        with (usage_meter.capture_usage() as meter, patch.object(streaming, 'PROVIDER', 'openai'),
              streaming.request_scope(None), patch.object(advisory, 'private_file', side_effect=['primary', 'backup']),
              patch.object(streaming, 'open_upstream', side_effect=replies)):
            self.assertEqual(streaming.model_text('s', {}, 'answer'), 'OK')
        self.assertEqual([call['model'] for call in meter.calls], [streaming.SOL, 'deepseek-flash'])
        self.assertNotIn('issue', meter.calls[0])
