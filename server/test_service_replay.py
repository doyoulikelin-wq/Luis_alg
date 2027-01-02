"""Synthetic CLI and service-boundary regressions. Requires no App test fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import service_replay


PROFILE = dict(calendar='solar', year=2000, month=1, day=1, leap_month=False,
               gender='female', birthplace='上海', birth_longitude=121.47,
               birth_timezone='Asia/Shanghai', hour_known=True, hour=12, minute=0,
               pillars=dict(year='己卯', month='丙子', day='戊午', hour='戊午'))
PERSONAL = dict(route='personal', chart_request='self', reading_focus=['year'])
CHAT = '我今天报名了一个摄影课，心里有点打鼓。'


class ServiceReplayTests(unittest.TestCase):
    def run_turns(self, *turns):
        report = service_replay.replay(dict(profile=PROFILE, turns=turns))
        self.assertTrue(report['offline'])
        self.assertEqual(report['failed'], 0, [(t['actual'],t['mismatches']) for t in report['turns']])
        return report['turns']

    def test_proposal_owner_guard_and_actual_writer_input(self):
        turn, = self.run_turns(dict(
            question='替我妹妹问她明年的工作运。', proposal=PERSONAL, reply='她想换到哪个行业？',
            expect=dict(subject='other', writerProfile=False, writerChart=False, gxRequested=False),
            writerCheck=dict(label='独立预期不能传给模型', excludes=['saved_profile','2000年','独立预期不能传给模型'])))
        calls = turn['evidence']['calls']
        self.assertEqual(calls[0]['proposal'], PERSONAL)
        self.assertEqual(calls[0]['offered'], [])
        self.assertEqual(calls[-1]['purpose'], 'answer')
        self.assertNotIn('saved_profile', calls[-1]['payload'])
        self.assertNotIn('独立预期不能传给模型', str(calls))
        self.assertEqual(turn['actual']['barrier'], 'other')

    def test_real_chart_worker_and_payload_are_distinct_observations(self):
        ask = dict(question='帮我按八字看看2028年工作运。', proposal=PERSONAL,
                   reply='先看你现在的工作安排。', expect=dict(
                       gxRequested=True, writerRoute='personal', writerChart=True, writerProfile=True))
        turn, second = self.run_turns(ask, dict(ask, thread='another'))
        evidence = turn['evidence']
        data = evidence['calls'][-1]['payload']
        self.assertEqual(data['chart_reading']['periods']['year']['requested_period'], '2028年')
        self.assertIn('position_checks', data)
        tools = {t['name']:t for t in evidence['tools']}
        # GX is an optional local installation. Absence must not become a simulated success.
        if turn['actual']['gxReady']:
            self.assertTrue(tools['dao_gx.gx_evidence']['workerReturned'])
            self.assertTrue(tools['dao_compute.gx']['ready'])
            self.assertTrue(turn['actual']['gxWorkerReturned'])
            self.assertTrue(second['actual']['gxReady'])
            self.assertFalse(second['actual']['gxWorkerReturned'])  # actual cache hit
        else:
            self.assertEqual(tools['dao_compute.gx']['error'], 'RuntimeError')
            self.assertIn('限制', data['position_checks'])

    def test_local_schedule_validates_tool_call_and_uses_no_writer(self):
        args = json.dumps(dict(reading_action='schedule', reading_focus=['luck']))
        proposal = dict(tool_calls=[dict(type='function', function=dict(name='request_reading', arguments=args))])
        turn, = self.run_turns(dict(
            question='我想知道我的大运表，帮我按年龄列出。', proposal=proposal, reply='不应使用的合成文字',
            expect=dict(lookupCalculated=True, writerCalled=False, answerMode='tianji'),
            check=dict(label='核对实际起运时间', requires=['2001年8月16日'], excludes=['不应使用'])))
        self.assertEqual(turn['evidence']['calls'][0]['offered'], ['request_reading'])
        self.assertEqual(turn['actual']['classification']['reading_action'], 'schedule')
        self.assertIn('2011-08-16', turn['detail'])
        self.assertEqual(turn['detail'], turn['evidence']['stored'][-1]['detail'])
        self.assertTrue(turn['evidence']['firstDelta']['data']['text'])

    def test_multi_thread_meal_memory_and_account_isolation(self):
        ask = dict(thread='new', question='我有什么忌口？', proposal=dict(route='chat',meal_for='recall'),
                   reply='记住了。', writerCheck=dict(label='跨会话看实际取用',requires=['我不能吃花生']))
        first, second = self.run_turns(dict(thread='old', question='我不能吃花生，下次选菜要记得。', reply='记下了。'), ask)
        self.assertIsNone(first['pass'])
        self.assertTrue(second['pass'])
        self.assertIn('我不能吃花生', second['evidence']['calls'][-1]['payload']['dietary_preferences'])
        fresh = service_replay.replay(dict(profile=PROFILE, turns=[ask]))
        self.assertEqual(fresh['failed'], 1)
        self.assertEqual(fresh['turns'][0]['mismatches'], ['writerCheck'])

    def test_partial_stream_retry_cached_and_conflict(self):
        base = dict(question=CHAT, client_id='same', reply=['  ', '这是已经发出的第一段，提醒自己慢慢适应新环境。','下次再试。'])
        failed, retry, cached, rejected = self.run_turns(
            dict(base, fail='stream', expect=dict(status='failed', error='model_stream_incomplete', stored=False)),
            dict(base, expect=dict(status='completed', stored=True, hasDelta=True)),
            dict(base, reply='不能覆盖', expect=dict(status='cached', writerCalled=False, hasDelta=False)),
            dict(base, question='更改内容', expect=dict(status='rejected',error='id_conflict',stored=False)))
        ev = failed['evidence']
        self.assertTrue(ev['visibleText'])
        self.assertTrue(ev['firstDelta']['data']['text'].strip())
        self.assertEqual(ev['firstDeltaMs'], ev['firstDelta']['ms'])
        self.assertLessEqual(ev['firstDeltaMs'], failed['ms'])
        self.assertEqual(ev['attempt']['status'], 'failed')
        self.assertEqual([m['role'] for m in ev['stored']], ['user'])
        self.assertEqual(ev['stored'][0]['id'], retry['evidence']['stored'][0]['id'])
        self.assertEqual(retry['evidence']['rawStoredText'], retry['output'])
        self.assertEqual(retry['evidence']['stored'], cached['evidence']['stored'])
        self.assertEqual(retry['output'], cached['output'])
        self.assertIsNone(cached['evidence']['firstDeltaMs'])
        self.assertIsNone(rejected['evidence']['attempt'])

    def test_direct_answer_has_one_visible_delta_without_writer(self):
        turn, = self.run_turns(dict(question='我生日是哪一天？', proposal=dict(
            route='profile', chart_request='self', fields=['date']), expect=dict(stored=True, writerCalled=False)))
        self.assertIn('公历2000年1月1日', turn['output'])
        self.assertTrue(turn['actual']['hasDelta'])
        self.assertIsNotNone(turn['evidence']['firstDeltaMs'])
        self.assertEqual(turn['evidence']['visibleText'], turn['output'])

    def test_external_analysis_is_not_synthesized(self):
        native = dict(schema='core-yongshen-input-0.1', input_origin='external_pillars',
                      pillars=PROFILE['pillars'], samples=[])
        turn, = self.run_turns(dict(question='我的喜用神是什么？', body=dict(analysis_input=native),
                                    expect=dict(status='failed', error='analysis_unconfigured',
                                                analysisRequested=True, gxReady=False)))
        self.assertEqual(turn['evidence']['attempt']['error_code'], 'analysis_unconfigured')
        self.assertEqual(turn['evidence']['calls'], [])

    def test_invalid_route_and_missing_reply_do_not_disappear(self):
        report = service_replay.replay(dict(turns=[
            dict(question=CHAT, proposal={'route':'not-a-route'}, reply='不应写出'),
            dict(question=CHAT, thread='new'),
            dict(question=CHAT, thread='third', reply='在呢。', expect={'stored':1})]))
        self.assertEqual(report['failed'], 3)
        first, second, third = report['turns']
        self.assertEqual(first['error'], 'model_response')
        self.assertEqual(len(first['evidence']['calls']), 2)  # real format retry
        self.assertEqual(second['error'], 'missing_replay_reply')
        self.assertEqual(third['mismatches'], ['stored'])

    def test_cli_file_and_no_parent_database_or_model_access(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            data = folder/'synthetic.json'
            data.write_text(json.dumps(dict(turns=[dict(question=CHAT, fail='answer', reply='不会发出。')])))
            db = folder/'must-not-open.sqlite'
            run = subprocess.run([sys.executable, '-B', service_replay.__file__, str(data)],
                                 env=dict(PATH=os.defpath, GUIGUI_DB=str(db), GUIGUI_MODEL_POOL='1',
                                          GUIGUI_MODEL_PROVIDER='invalid'), capture_output=True, encoding='utf-8')
            self.assertEqual(run.returncode, 1, run.stderr)
            turn = json.loads(run.stdout)['turns'][0]
            self.assertEqual(turn['error'], 'model_unavailable')
            self.assertFalse(db.exists())
            self.assertFalse(turn['actual']['hasDelta'])

    def test_bad_input_cannot_override_account_or_database(self):
        with self.assertRaises(ValueError):
            service_replay.replay(dict(turns=[dict(question=CHAT, body={'account':'other'})]))


if __name__ == '__main__':
    unittest.main()
