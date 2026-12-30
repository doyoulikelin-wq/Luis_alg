"""App classification only, with synthetic Chat Completions responses."""
import json
import unittest
from unittest.mock import patch

import advisory
import storage
import streaming
import usage_meter


def completion(content=None, calls=None):
    message = {'role': 'assistant', 'content': content}
    if calls is not None:
        message['tool_calls'] = calls
    return {'choices': [{'finish_reason': 'tool_calls' if calls else 'stop', 'message': message}],
            'usage': {'total_tokens': 13}}


def call(args, name='request_reading'):
    return {'type': 'function', 'id': 'synthetic',
            'function': {'name': name, 'arguments': json.dumps(args)}}


class ReadingToolTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(streaming, 'PROVIDER', 'openai'))
        self.enterContext(patch.object(advisory, 'private_file', return_value='fixture'))
        self.remote = self.enterContext(patch.object(advisory, 'remote'))
        self.payload = {'question': '帮我看看近来的运', 'recent': [], 'reading_tools': True}

    def classify(self):
        return advisory.model_json(advisory.ROUTING, self.payload, 'routing')

    def test_one_read_only_request_per_classification(self):
        for action, focus in [('new', ['luck', 'year']), ('continue', ['day']),
                              ('apply', []), ('verify', ['month'])]:
            with self.subTest(action=action), streaming.request_scope(None), usage_meter.capture_usage() as meter:
                args = dict(reading_action=action, reading_focus=focus)
                self.remote.return_value = completion(calls=[call(args)])
                self.assertEqual(self.classify(), dict(route='personal', chart_request='self', **args))
                self.assertEqual(meter.summary()['total_tokens'], 13)
                self.assertEqual(meter.summary()['call_count'], 1)
        self.assertEqual(self.remote.call_count, 4)
        request = self.remote.call_args.args[2]
        self.assertEqual(request['tool_choice'], 'auto')
        self.assertFalse(request['parallel_tool_calls'])
        tool, = request['tools']
        self.assertEqual(tool['function']['name'], 'request_reading')
        schema = tool['function']['parameters']
        self.assertEqual(set(schema['properties']), {'reading_action', 'reading_focus'})
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(json.loads(request['messages'][-1]['content']),
                         {'question': self.payload['question'], 'recent': []})

    def test_plain_json_unchanged(self):
        route = {'route': 'chat', 'chart_request': 'text_task', 'delivery_language': 'en'}
        self.remote.return_value = completion(json.dumps(route))
        with streaming.request_scope(None):
            self.assertEqual(self.classify(), route)
            self.assertEqual(self.remote.call_args.args[2]['response_format'], {'type': 'json_object'})

    def test_call_with_comment_is_not_a_second_answer(self):
        args = dict(reading_action='continue', reading_focus=['year'])
        for comment in (' ', '我来看看。'):
            with self.subTest(comment=comment), streaming.request_scope(None), usage_meter.capture_usage() as meter:
                self.remote.return_value = completion(comment, [call(args)])
                self.assertEqual(self.classify(), dict(route='personal', chart_request='self', **args))
                self.assertEqual(len(meter.calls), 1)
                self.assertNotIn('issue', meter.calls[0])

    def test_bad_tool_reclassified_once_with_original_context(self):
        wrong = completion('不要发给用户', [call(dict(reading_action='continue', reading_focus='year'))])
        route = dict(route='personal', chart_request='self', reading_action='continue', reading_focus=['year'])
        self.remote.side_effect = [wrong, completion(json.dumps(route))]
        with streaming.request_scope(None), usage_meter.capture_usage() as meter:
            self.assertEqual(self.classify(), route)
        first, second = [x.args[2] for x in self.remote.call_args_list]
        self.assertEqual(first['messages'][1], second['messages'][1])
        self.assertNotIn('不要发给用户', str(second) + str(meter.summary()))
        self.assertNotIn('tools', second)
        schema = second['response_format']['json_schema']
        self.assertTrue(schema['strict'])
        self.assertIn('reading_action', schema['schema']['properties'])
        self.assertEqual(meter.calls[0]['issue'], 'invalid_tool_call')
        self.assertTrue(meter.calls[1]['format_retry'])

    def test_refusal_or_cut_off_even_with_valid_call_is_terminal(self):
        args = dict(reading_action='new', reading_focus=['day'])
        for reason in ('refusal', 'content_filter', 'length'):
            raw = completion(calls=[call(args)])
            if reason == 'refusal':
                raw['choices'][0]['message']['refusal'] = 'private'
            else:
                raw['choices'][0]['finish_reason'] = reason
            with self.subTest(reason=reason), streaming.request_scope(None), usage_meter.capture_usage() as meter:
                self.remote.return_value = raw
                with self.assertRaises(storage.Fault) as exc:
                    self.classify()
                self.assertEqual(exc.exception.code, 'model_response')
                self.assertEqual([c['issue'] for c in meter.calls],
                                 ['truncated' if reason == 'length' else 'refusal'])
                self.assertNotIn('private', str(meter.summary()))
        self.assertEqual(self.remote.call_count, 3)

    def test_ill_typed_subject_or_focus_does_not_default_to_personal_reading(self):
        self.payload['question'] = '我父亲今年运势如何？'
        fixed = {'route':'chat', 'chart_request':'other'}
        for invalid in ({'chart_request':['other']}, {'reading_focus':'year'},
                        {'reading_focus':[{}]}, {'reading_scope':['today']}):
            with self.subTest(invalid=invalid), streaming.request_scope(None), usage_meter.capture_usage() as meter:
                self.remote.side_effect = [completion(json.dumps(dict(route='personal', **invalid))),
                                           completion(json.dumps(fixed))]
                self.assertEqual(self.classify(), fixed)
                self.assertEqual([c.get('issue') for c in meter.calls], ['invalid_format', None])

    def test_photo_intent_repair_stays_text_only_and_never_offers_a_chart(self):
        self.remote.side_effect = [completion('我看看照片'), completion('{"route":"image"}')]
        with streaming.request_scope(None):
            streaming.begin_photo()
            payload = {'question':'看看这个房间', 'recent':[]}
            self.assertEqual(advisory.model_json('附图分类', payload, 'routing'), {'route':'image'})
        first, repair = [x.args[2] for x in self.remote.call_args_list]
        self.assertNotIn('tools', repair)
        self.assertEqual(first['messages'][-1], repair['messages'][-1])
        schema = repair['response_format']['json_schema']['schema']
        self.assertEqual(schema['required'], ['route'])
        self.assertCountEqual(schema['properties']['route']['enum'], ['image', 'feng_shui'])

    def test_focus_count_matches_schema(self):
        with streaming.request_scope(None):
            self.remote.return_value = completion(calls=[call(dict(reading_action='continue', reading_focus=[]))])
            self.assertEqual(self.classify()['reading_focus'], [])
            tool, = self.remote.call_args.args[2]['tools']
            schema = tool['function']['parameters']['properties']['reading_focus']
            all_focus = schema['items']['enum']
            self.assertEqual(len(all_focus), schema['maxItems'])
            self.remote.return_value = completion(calls=[call(dict(reading_action='new', reading_focus=all_focus))])
            self.assertEqual(self.classify()['reading_focus'], all_focus)
            self.remote.return_value = completion(calls=[call(dict(reading_action='new', reading_focus=all_focus + ['day']))])
            with self.assertRaises(storage.Fault):
                self.classify()

    def test_not_offered_on_other_paths(self):
        self.remote.return_value = completion('{"route":"chat"}')
        self.classify()
        with streaming.request_scope(None):
            for purpose in ('answer', 'summary'):
                advisory.model_json('JSON', self.payload, purpose)
            for marker in ({}, {'reading_tools': 1}):
                advisory.model_json('JSON', marker, 'routing')
            streaming.begin_photo()
            self.classify()
        for request in self.remote.call_args_list:
            self.assertNotIn('tools', request.args[2])
            self.assertNotIn('reading_tools', request.args[2]['messages'][-1]['content'])

    def test_takeover_keeps_json_and_original_input(self):
        self.remote.side_effect = [streaming.TemporaryModelError(502, 'model_unavailable', '合成故障'),
                                   completion('{"route":"chat"}')]
        with patch.object(advisory, 'private_file', side_effect=lambda name, _: name), streaming.request_scope(None):
            self.assertEqual(self.classify(), {'route': 'chat'})
        primary, backup = [args.args[2] for args in self.remote.call_args_list]
        self.assertIn('tools', primary)
        self.assertNotIn('tools', backup)
        self.assertEqual(backup['messages'][0]['content'], advisory.ROUTING)
        self.assertEqual(primary['messages'][-1], backup['messages'][-1])
        self.assertIs(self.payload['reading_tools'], True)

    def test_invalid_call_cannot_become_a_personal_route(self):
        args = dict(reading_action='new', reading_focus=['day'])
        valid = call(args)
        invalid = [call(args, name='unknown'), call(dict(args, account='other')),
                   call(dict(args, reading_action='other')), call(dict(args, reading_focus='year')),
                   call(dict(args, reading_focus=None)), call(dict(args, reading_focus=['day', 'unknown'])),
                   call(dict(args, reading_focus=[{}])), dict(valid, type='unknown'),
                   call({'reading_action': 'apply'}), call(None)]
        cases = [completion(calls=[bad]) for bad in invalid]
        cases += [completion(calls=[valid, valid]), completion('{"route":"chat"}', [valid])]
        cases[-1]['choices'][0]['finish_reason'] = 'stop'
        for index, raw in enumerate(cases):
            with self.subTest(index=index), streaming.request_scope(None):
                self.remote.return_value = raw
                with self.assertRaises(storage.Fault) as error:
                    self.classify()
                self.assertEqual(error.exception.code, 'model_response')
        # The second request does not offer a tool. Repeated calls still fail closed.
        self.assertEqual(self.remote.call_count, 2 * len(cases))
