import io
import json
import threading
import unittest
from email.message import Message
from unittest.mock import patch

import advisory
import streaming
from storage import Fault
from usage_meter import capture_usage, record_usage, start_call


def frame(packet):
    return ('data: ' + json.dumps(packet) + '\n\n').encode()


class Response(io.BytesIO):
    def __init__(self, packets, done=True):
        super().__init__(b''.join(frame(packet) for packet in packets) +
                         (b'data: [DONE]\n\n' if done else b''))
        self.headers = Message()
        self.headers['Content-Type'] = 'text/event-stream'


def packet(content='', finish=None, usage=None):
    return {'choices': [{'delta': {'content': content}, 'finish_reason': finish}], 'usage': usage}


class UsageTests(unittest.TestCase):
    @patch.object(streaming, 'PROVIDER', 'openai')
    def test_json_routing_plus_stream_finish_and_duplicate_usage(self):
        routing = {'choices': [{'message': {'content':'{"route":"chat"}'}, 'finish_reason':'stop'}],
                   'usage': {'prompt_tokens':15, 'completion_tokens':5, 'total_tokens':20}}
        stats = {'prompt_tokens':31, 'completion_tokens':7, 'total_tokens':38,
                 'completion_tokens_details': {'reasoning_tokens':4}}
        upstream = Response([packet('答复', usage={'total_tokens':1}), packet(finish='stop', usage=stats),
                             {'choices':[], 'usage':stats}])
        with (capture_usage() as meter, patch.object(advisory, 'private_file', return_value='unused'),
              patch.object(advisory, 'remote', return_value=routing),
              patch.object(streaming, 'open_upstream', return_value=upstream) as opened):
            advisory.model_json('s', {}, 'routing')
            self.assertEqual(streaming.model_text('s', {}, 'answer'), '答复')
        self.assertTrue(json.loads(opened.call_args.args[0].data)['stream_options']['include_usage'])
        report = meter.summary()
        self.assertEqual(report['status'], 'complete')
        self.assertEqual((report['prompt_tokens'], report['completion_tokens'], report['total_tokens']), (46,12,58))
        self.assertEqual([c['purpose'] for c in report['calls']], ['routing', 'answer'])
        self.assertEqual((report['call_count'],report['reported_calls']), (2,2))
        self.assertEqual(report['calls'][1]['reasoning_tokens'], 4)
        self.assertEqual(report['calls'][0]['reasoning_effort'], 'none')

    def test_interruption_then_retry_counts_reports_and_unknowns(self):
        stats = {'prompt_tokens':13, 'completion_tokens':4}
        interrupted = Response([packet('部分')], done=False)
        retried = Response([packet('完成', finish='stop'), {'choices':[], 'usage':stats}])
        with (capture_usage() as meter, patch.object(advisory, 'private_file', return_value='unused'),
              patch.object(streaming, 'open_upstream', side_effect=[interrupted, retried])):
            with self.assertRaises(Fault):
                streaming.model_text('s', {}, 'answer')
            self.assertEqual(meter.summary()['status'], 'unknown')
            self.assertIsNone(meter.summary()['known_total_tokens'])
            self.assertEqual(streaming.model_text('s', {}, 'answer'), '完成')
        report = meter.summary()
        self.assertEqual((report['status'], report['known_total_tokens']), ('partial', 17))
        self.assertIsNone(report['total_tokens'])
        self.assertEqual((report['call_count'], report['reported_calls']), (2,1))

    def test_rejected_stream_counts_final_usage_without_publishing_terminal_text(self):
        stats = {'prompt_tokens': 31, 'completion_tokens': 11, 'total_tokens': 42}
        for reason in ('length', 'content_filter'):
            visible = []
            upstream = Response([packet('未完成', finish=reason), {'choices': [], 'usage': stats}])
            with (self.subTest(reason=reason), capture_usage() as meter,
                  patch.object(advisory, 'private_file', return_value='unused'),
                  patch.object(streaming, 'open_upstream', return_value=upstream)):
                with self.assertRaises(Fault) as caught:
                    streaming.model_text('s', {}, 'answer', visible.append)
                self.assertEqual(caught.exception.code, 'model_stream_incomplete')
                self.assertEqual(visible, [])
                self.assertEqual(meter.summary()['total_tokens'], 42)

    def test_measured_truncation_and_local_no_calls(self):
        raw = {'choices':[{'finish_reason':'length'}],
               'usage':{'prompt_tokens': 3, 'completion_tokens': 19, 'total_tokens':22}}
        with (capture_usage() as meter, patch.object(advisory, 'private_file', return_value='unused'),
              patch.object(advisory, 'remote', return_value=raw)):
            with self.assertRaises(Fault):
                advisory.model_json('s', {}, 'answer')
        self.assertEqual(meter.summary()['total_tokens'], 22)
        with (capture_usage() as no_calls, patch.object(advisory, 'private_file', return_value='')):
            with self.assertRaises(Fault):
                advisory.model_json('s', {}, 'answer')
            with self.assertRaises(Fault):
                streaming.model_text('s', {}, 'answer')
        self.assertEqual(no_calls.summary()['status'], 'no_calls')
        self.assertEqual(no_calls.summary()['total_tokens'], 0)

    def test_partial_counters_and_isolated_parallel_requests(self):
        barrier = threading.Barrier(2)
        reports = {}
        def worker(label, raw):
            with capture_usage() as meter:
                call = start_call(label, 'unit-test')
                barrier.wait(timeout=2)
                record_usage(call, raw)
            reports[label] = meter.summary()
        first = threading.Thread(target=worker,args=('first',{'prompt_tokens':0, 'completion_tokens':True}))
        second = threading.Thread(target=worker,args=('second',{'total_tokens':18}))
        first.start()
        second.start()
        first.join()
        second.join()
        self.assertEqual((reports['first']['status'], reports['first']['prompt_tokens']), ('partial', 0))
        self.assertIsNone(reports['first']['completion_tokens'])
        self.assertEqual((reports['second']['status'], reports['second']['total_tokens']), ('complete', 18))
        self.assertIsNone(reports['second']['prompt_tokens'])
        self.assertIsNone(start_call('outside', 'fixture'))
