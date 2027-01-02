"""Offline regression checks using invented inputs and a deterministic model transport."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / folder) for folder in ('llm', 'shape', 'materials', 'gx')]

import advisory
import lab_context
import storage
import streaming
from run import rank as rank_gx


ZONE = ZoneInfo('Asia/Shanghai')
NOW = datetime(2024, 4, 15, 4, 20, tzinfo=ZONE)


class FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def synthetic_lab_input():
    profile = {'calendar': 'solar', 'hour_known': True, 'gender': 'female',
               'year': 2001, 'month': 2, 'day': 9, 'hour': 11, 'minute': 15,
               'birth_timezone': ZONE.key}
    return lab_context.chart_input(profile, lab_context.saved_pillars(profile), 'saved_profile', ZONE, NOW)


def gateway_echo(native):
    """Call the actual offline ranker and supply the HTTP gateway's correlation envelope."""
    result = rank_gx(json.dumps(native, ensure_ascii=False).encode())
    return dict(result, schema='bazi-evidence-chain-0.2', request_id='offline-sample', engine_status='computed',
                native_result={'version': result['algorithm_version'], 'pillars': native['pillars']})


class ChatPipelineTest(unittest.TestCase):
    def test_day_facts_on_both_model_transports_and_expiration(self):
        profile, native, window = synthetic_lab_input()
        self.assertEqual(len(native['samples']), 1)
        expected = native['samples'][0]['pillars']['day']
        observed = []

        def render(data):
            facts = data['chart_reading']
            observed.append(facts)
            day = facts['periods']['day']
            return day['pillar']['ganzhi'] if day['status'] == 'ready' else '流日待核'

        def model_json(system, data, purpose):
            if purpose == 'routing':
                self.assertEqual(system, advisory.ROUTING)
                return {'route': 'chat', 'reading_focus': ['year']}
            self.assertIn(advisory.JSON_REPLY, system)
            return {'answer': render(data), 'source_ids': []}

        def model_text(system, data, purpose, emit):
            self.assertIn(advisory.TEXT_REPLY, system)
            text = render(data)
            emit(text)
            return text

        with (patch.object(advisory, 'datetime', FixedClock),
              patch.dict(os.environ, GUIGUI_BLESSED_URL='https://gx.invalid/offline'),
              patch.object(advisory, 'remote', return_value=gateway_echo(native)),
              patch.object(advisory, 'model_json', side_effect=model_json),
              patch.object(streaming, 'model_text', side_effect=model_text)):
            chunks = []
            for emit in (None, chunks.append):
                reply, citations = advisory.answer('我的今日运势怎么样', {'archive': []}, profile, native,
                                                  observation_context=window, on_delta=emit)
                self.assertEqual((reply, citations), (expected, []))
            self.assertEqual(''.join(chunks), expected)
            self.assertEqual(observed[0]['observation'], observed[1]['observation'])
            expired = dict(window, valid_until=(NOW - timedelta(seconds=1)).isoformat())
            reply, _ = advisory.answer('我的今日运势怎么样', {'archive': []}, profile, native,
                                       observation_context=expired)
            self.assertEqual(reply, '流日待核')
            self.assertNotIn('observation', observed[-1])

    def test_ranked_natal_winners_reach_the_model(self):
        profile, native, _ = synthetic_lab_input()
        packet = gateway_echo(native)
        wanted = packet['natal']['auxiliary']['alternatives']
        self.assertTrue(wanted)

        def model(system, data, purpose):
            self.assertEqual(purpose, 'answer')
            chart = data['native']['natal']
            self.assertEqual([row['elements'] for row in chart['alternatives']],
                             [row['elements'] for row in wanted])
            self.assertEqual(chart['algorithm_version'], packet['algorithm_version'])
            self.assertNotIn('current', data['native'])
            return {'answer': data['verified_result'], 'source_ids': []}

        with (patch.dict(os.environ, GUIGUI_BLESSED_URL='https://gx.invalid/offline'),
              patch.object(advisory, 'remote', return_value=packet),
              patch.object(advisory, 'model_json', side_effect=model) as writer):
            reply, cites = advisory.answer('我的本命喜用是什么', {'archive': []}, profile, native)
        writer.assert_called_once()
        self.assertTrue(reply)
        self.assertEqual(cites, [])

    def test_chart_mismatch_blocks_the_upstream(self):
        profile, native, _ = synthetic_lab_input()
        original = profile['pillars']['day']
        wrong = '甲子' if original != '甲子' else '乙丑'
        altered = dict(native, pillars=dict(native['pillars'], day=wrong))
        with patch.object(advisory, 'remote') as remote, self.assertRaises(storage.Fault) as ctx:
            advisory.analyze(profile, altered)
        self.assertEqual(ctx.exception.code, 'profile_changed')
        remote.assert_not_called()

    def test_professional_stream_verifies_citations_before_display(self):
        sources = {'first': {'book': '示例甲', 'chapter': '样章', 'quote': '合成测试句。',
                             'source_kind': 'classical_primary_body'}}
        payload = {'question': '解释这个示例。', 'route': 'theory', 'evidence': sources}

        def model_text(system, data, purpose, emit):
            self.assertIn('first', system)
            for part in ('["first"]\n', '原文说〖引', '1〗。', '《示例甲》云：“捏造句”。'):
                emit(part)
            return ''

        chunks = []
        with patch.object(streaming, 'model_text', side_effect=model_text):
            reply, cites = advisory.compose(payload, sources, chunks.append)
        self.assertEqual(reply, '原文说“合成测试句”。')
        self.assertEqual(''.join(chunks), reply)
        self.assertEqual(cites, [{'book': '示例甲', 'chapter': '样章'}])

    def test_unparseable_answer_retries_as_text_only_for_format_errors(self):
        data = {'route': 'chat', 'question': '给一句测试问候'}
        bad_json = advisory.InvalidJSONAnswer(502, 'model_response', 'invalid JSON')
        with (patch.object(advisory, 'model_json', side_effect=bad_json),
              patch.object(streaming, 'model_text', return_value='示例问候。') as stream):
            self.assertEqual(advisory.compose(data, {}, None), ('示例问候。', []))
            stream.assert_called_once()
        invalid = storage.Fault(502, 'model_response', 'invalid')
        with (patch.object(advisory, 'model_json', side_effect=invalid),
              patch.object(streaming, 'model_text') as stream, self.assertRaises(storage.Fault)):
            advisory.compose(data, {}, None)
        stream.assert_not_called()

    def test_bad_source_header_retried_before_any_delta(self):
        input_chunks = iter([['["absent"]\n错误首行后的正文。'], ['["S1"]\n', '用了这条。']])
        sources = {'S1': {'book': '示例甲', 'chapter': '样章'}}
        sent = []

        def scripted(system, payload, purpose, emit):
            for chunk in next(input_chunks):
                emit(chunk)
            return ''

        with patch.object(streaming, 'model_text', side_effect=scripted) as model:
            result, _ = advisory.compose({'route':'theory', 'question':'解释本条。'}, sources, sent.append)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(result, '用了这条。')
        self.assertEqual(''.join(sent), result)

    def test_app_and_lab_memory_scope(self):
        con = sqlite3.connect(':memory:')
        self.addCleanup(con.close)
        con.row_factory = sqlite3.Row
        con.executescript("""
            CREATE TABLE conversations(id TEXT, account TEXT);
            CREATE TABLE messages(id TEXT,conversation TEXT,role TEXT,content TEXT,created_at TEXT);
            CREATE VIEW memory_messages AS SELECT rowid AS rowid,* FROM messages WHERE id <> 'withdrawn';
            CREATE TABLE chat_images(user_message TEXT PRIMARY KEY);
            CREATE TABLE feng_shui_details(answer TEXT PRIMARY KEY,detail TEXT);
            INSERT INTO feng_shui_details VALUES ('2','展开内容');
            INSERT INTO conversations VALUES ('a1','a'),('a2','a'),('b1','b');
            INSERT INTO messages VALUES ('1','a1','user','甲','1'),('2','a2','assistant','乙','2'),
                                        ('3','b1','user','丙','3'),('new','a1','user','丁','4'),
                                        ('withdrawn','a1','user','撤回的偏好','5');
            CREATE TABLE lab_turns(session_id TEXT,revision INTEGER,seq INTEGER,status TEXT,
                                   user TEXT,assistant TEXT,created_at TEXT,answered_at TEXT,detail TEXT);
            INSERT INTO lab_turns(session_id,revision,seq,status,user,assistant,created_at,answered_at)
                                  VALUES ('s',1,1,'completed','旧盘','旧答','1','1'),
                                         ('s',2,2,'completed','新盘','新答','2','2'),
                                         ('t',2,3,'completed','其他会话','其他答','3','3'),
                                         ('s',2,4,'failed','未完成','无','4','4');
        """)
        rows = storage.memory(con, 'a', 'a1', '甲', 'new')['archive']
        self.assertEqual([(row['content'], row['is_current']) for row in rows], [('甲', True), ('乙\n展开内容', False)])
        rows = lab_context.test_memory(con, 's', 2, 5)['archive']
        self.assertEqual([row['content'] for row in rows], ['新盘', '新答'])

    @patch.object(streaming, 'PROVIDER', 'openai')
    def test_request_budgets(self):
        routing = streaming.chat_request(advisory.ROUTING, {'question':'合成测试'}, 'routing')
        self.assertEqual((routing['max_completion_tokens'], routing['reasoning_effort']), (1024, 'none'))
        for route, expected in [('chat', 6144), ('personal', 12288), ('theory', 12288)]:
            request = streaming.chat_request(advisory.PERSONA, {'route': route}, 'answer')
            self.assertEqual(request['max_completion_tokens'], expected)
            self.assertEqual(json.loads(request['messages'][1]['content'])['route'], route)


if __name__ == '__main__':
    unittest.main(verbosity=2)
