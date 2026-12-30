"""Loopback-only lab requests, disposable accounts and synthetic policy inputs."""
import contextlib
import hashlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch

import identity
import lab_api
import learning_http
import learning_lab
import storage
import test_lab_api as lab

REPORT = lab.BASE + 'learning'
PROBE = REPORT + '/probe'
QUESTION = dict(axis='intent', question='换个话题，聊聊风筝。', history=['你好', '早上好'], context={})


def current_policy_version():
    sources = {axis: hashlib.sha256((learning_http.ROOT / f'learning_{axis}.py').read_bytes()).hexdigest()
               for axis in learning_lab.AXES}
    return hashlib.sha256(json.dumps(sources, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


class LocalPreview(unittest.TestCase):
    def test_opened_report_is_separate_from_public_reruns(self):
        archived = {'runId': 'archive', 'candidate': '0' * 64, 'baseline': 'older', 'cases': [{'split': 'feedback'}]}
        public = {'runId': 'fresh', 'cases': [{'split': 'dev'}]}
        with (patch.object(learning_http, 'ThreadingHTTPServer') as server, patch('webbrowser.open'),
              patch.object(learning_http, '_latest', {'runId': 'cached'}), contextlib.redirect_stdout(io.StringIO())):
            server.return_value.__enter__.return_value.server_port = 12345
            learning_http.serve(archived)
            address, handler = server.call_args.args
            self.assertEqual(address, ('127.0.0.1', 0))
            request = object.__new__(handler)
            request.headers = {'Host': '127.0.0.1:12345', 'Origin': 'http://127.0.0.1:12345', 'Content-Length': '2'}
            request.path = REPORT
            request.rfile = io.BytesIO(b'{}')
            worker = subprocess.CompletedProcess([], 0, stdout=json.dumps(public))
            with patch.object(learning_http.subprocess, 'run', return_value=worker) as run:
                request.command = 'GET'
                self.assertEqual(json.loads(request.dispatch().body), archived)
                self.assertEqual(learning_http.evaluate(), {'runId': 'cached'})
                run.assert_not_called()
                request.command = 'POST'
                self.assertEqual(json.loads(request.dispatch().body), public)
                self.assertIsNone(json.loads(run.call_args.kwargs['input']))
                request.command = 'GET'
                self.assertEqual(json.loads(request.dispatch().body), archived)
                self.assertEqual(learning_http.evaluate(), public)
                run.assert_called_once()

            # Probe the real worker while an older local report is open.
            data = json.dumps(QUESTION).encode()
            request.command, request.path = 'POST', PROBE
            request.rfile = io.BytesIO(data)
            request.headers['Content-Length'] = str(len(data))
            probe = json.loads(request.dispatch().body)
            self.assertEqual(probe['probeVersion'], current_policy_version())
            self.assertEqual(probe['probeBaseline'], learning_lab.BASE)
            request.command, request.path = 'GET', REPORT
            self.assertEqual(json.loads(request.dispatch().body), archived)


class LearningHTTP(unittest.TestCase):
    http = lab.LabHTTP.http
    sign = lab.LabHTTP.sign
    ok = lab.LabHTTP.ok

    def setUp(self):
        lab.LabHTTP.setUp(self)
        cache = patch.object(learning_http, '_latest', {'runId': 'earlier'})
        cache.start()
        self.addCleanup(cache.stop)
        self.admin, _ = self.sign('login', self.owner)

    def test_only_admin_lab_sessions_may_read_refresh_or_probe(self):
        regular, _ = self.sign('register', self.tester)
        with contextlib.closing(storage.conn()) as con:
            app = lab_api.COOKIE + '=' + identity.login(con, self.owner, None)['token']
        with patch.object(learning_http, 'evaluate') as evaluate:
            for method, path, body in [('GET', REPORT, None), ('POST', REPORT, {}), ('POST', PROBE, QUESTION)]:
                for cookie, status in [(None, 401), (regular, 403), (app, 401)]:
                    with self.subTest(method=method, path=path, status=status):
                        self.assertEqual(self.http(method, path, body, cookie)[0], status)
                if method == 'POST':
                    self.assertEqual(self.http(method, path, body, self.admin, origin='https://other.test')[0], 403)
            self.assertEqual(self.http('GET', PROBE, cookie=self.admin)[0], 405)
            self.assertEqual(self.http('PUT', REPORT, {}, self.admin)[0], 405)
            self.assertEqual(self.http('POST', REPORT, {'pack': {}}, self.admin)[0], 400)
            self.assertEqual(self.http('POST', PROBE, QUESTION | {'id': 'a'}, self.admin)[0], 400)
            self.ok('POST', 'logout', self.admin, {})
            self.assertEqual(self.http('GET', REPORT, cookie=self.admin)[0], 401)
            evaluate.assert_not_called()

    def test_public_refresh_and_read_back_one_real_worker_run(self):
        self.assertEqual(self.ok('GET', 'learning', self.admin)['runId'], 'earlier')
        report = self.ok('POST', 'learning', self.admin, {})
        self.assertNotEqual(report['runId'], 'earlier')
        self.assertEqual(self.ok('GET', 'learning', self.admin), report)
        self.assertEqual(report['schema'], 1)
        self.assertEqual([a['id'] for a in report['axes']],
                         ['intent', 'context', 'tools', 'consistency', 'memory', 'voice', 'care'])
        self.assertEqual({r['split'] for r in report['cases']}, {'dev'})
        self.assertEqual(report['summary']['errors'], [])
        for axis in report['axes']:
            cases = [r for r in report['cases'] if r['axis'] == axis['id']]
            self.assertGreaterEqual(len(cases), 10)
            for key, observation in [('before', report['rounds'][0]), ('after', report['rounds'][-1])]:
                hits = 0
                for row in cases:
                    value = row[key]
                    self.assertGreaterEqual(len(value['trace']), 2, row['id'])
                    match = value['actual'] == row['expect']
                    self.assertIs(value['pass'], match, row['id'])
                    hits += match
                self.assertEqual(observation['counts'][axis['id']], dict(passed=hits, total=len(cases)))
        seen = set()
        for event in report['events']:
            if 'parent' in event:
                self.assertIn(event['parent'], seen)
            self.assertNotIn(event['id'], seen)
            seen.add(event['id'])
        self.assertTrue(seen)

    def test_probes_are_paired_transient_and_scored_only_on_request(self):
        row = self.ok('POST', 'learning/probe', self.admin, QUESTION)
        self.assertEqual(row['split'], 'probe')
        self.assertEqual({key: row[key] for key in QUESTION}, QUESTION)
        target = {'action': 'chat'}
        scored = self.ok('POST', 'learning/probe', self.admin, QUESTION | {'expect': target})
        self.assertEqual(scored['inputHash'], row['inputHash'])
        version = current_policy_version()
        for probe in (row, scored):
            self.assertEqual(probe['probeVersion'], version)
            self.assertEqual(probe['probeBaseline'], learning_lab.BASE)
        for key in ('before', 'after'):
            self.assertNotIn('error', row[key])
            self.assertIsNone(row[key]['pass'])
            self.assertEqual(row[key]['actual'], scored[key]['actual'])
            self.assertIs(scored[key]['pass'], scored[key]['actual'] == target)
        invalid = QUESTION | {'axis': 'context', 'expect': {'subject': 'self'}}
        self.assertEqual(self.http('POST', PROBE, invalid, self.admin)[0], 400)
        self.assertEqual(self.ok('GET', 'learning', self.admin), {'runId': 'earlier'})

    def test_worker_failure_keeps_last_report_and_hides_internal_details(self):
        for failure, expected in [(subprocess.TimeoutExpired('worker', 45), 504),
                                  (subprocess.CalledProcessError(1, 'worker', stderr='internal-detail'), 503)]:
            with patch.object(learning_http.subprocess, 'run', side_effect=failure):
                status, _, error = self.http('POST', REPORT, {}, self.admin)
                self.assertEqual(status, expected)
                self.assertNotIn('internal-detail', str(error))
                self.assertEqual(self.ok('GET', 'learning', self.admin), {'runId': 'earlier'})


if __name__ == '__main__':
    unittest.main()
