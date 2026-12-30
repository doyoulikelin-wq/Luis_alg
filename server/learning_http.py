"""Run synthetic lab policies outside the application process and its account state."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from storage import Fault

ROOT = Path(__file__).resolve().parent
ASSETS = {'learning': ('learning.html', 'text/html'),
          'learning.js': ('learning.js', 'text/javascript'),
          'learning.css': ('learning.css', 'text/css')}
_lock = threading.Lock()
_latest = None


def evaluate(body=None, *, refresh=False):
    """GET uses the last public run. Probes are transient and do not update it."""
    global _latest
    with _lock:
        if body is None and not refresh and _latest is not None:
            return _latest
        try:
            process = subprocess.run(
                [sys.executable, '-B', '-E', '-s', str(ROOT / 'learning_lab.py'), '--worker'],
                env={'PATH': os.defpath, 'LANG': 'C.UTF-8'}, cwd=ROOT, timeout=45,
                input=json.dumps(body, ensure_ascii=False, allow_nan=False), encoding='utf-8',
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            result = json.loads(process.stdout)
        except subprocess.TimeoutExpired:
            raise Fault(504, 'learning_timeout', '本次离线回放超过时限。') from None
        except (subprocess.CalledProcessError, OSError, json.JSONDecodeError):
            raise Fault(503, 'learning_failed', '离线回放未完成，请核对实验室资源。') from None
        except ValueError:
            raise Fault(400, 'invalid_input', '请核对输入中的数字。') from None
        if 'invalid' in result:
            raise Fault(400, 'invalid_input', result['invalid'])
        if body is None:
            _latest = result
        return result


def route(path, verb, body):
    if path == 'learning/probe':
        if verb != 'POST':
            raise Fault(405, 'method_not_allowed', '试问请使用 POST。')
        data = body()
        if not isinstance(data, dict) or not data or set(data) - {'axis', 'question', 'history', 'context', 'expect'}:
            raise Fault(400, 'invalid_input', '请核对试问内容。')
        return evaluate(data)
    if path != 'learning':
        raise Fault(404, 'not_found', '没有此实验。')
    if verb not in ('GET', 'POST'):
        raise Fault(405, 'method_not_allowed', '请使用 GET 或 POST。')
    if verb == 'POST' and body() != {}:
        raise Fault(400, 'invalid_input', '重跑公开题无需其他参数。')
    return evaluate(refresh=verb == 'POST')


def serve(report):
    """Local preview only. Bind an ephemeral loopback port and expose no files or database."""
    import webbrowser
    from lab_api import ROOT as PREFIX, Response, encoded

    class Preview(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def body(self):
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= 65536:
                raise Fault(400, 'invalid_input', '试问请发送 64 KB 以内的 JSON 对象。')
            return json.loads(self.rfile.read(length))

        def dispatch(self):
            if self.headers.get('Host') != address:
                raise Fault(403, 'origin_denied', '仅限本机。')
            if self.command == 'POST' and self.headers.get('Origin') != 'http://' + address:
                raise Fault(403, 'origin_denied', '请从本机学习实验室提交。')
            path = urlsplit(self.path).path
            if self.command == 'GET' and path == PREFIX + '/api/learning':
                return Response(encoded(report))
            if self.command == 'GET' and path.startswith(PREFIX + '/'):
                asset = ASSETS.get(path[len(PREFIX)+1:])
                if asset:
                    name, mime = asset
                    return Response((ROOT / name).read_bytes(), mime + '; charset=utf-8')
            if path.startswith(PREFIX + '/api/'):
                return Response(encoded(route(path[len(PREFIX + '/api/'):], self.command, self.body)))
            raise Fault(404, 'not_found', '本机实验室没有该入口。')

        def do_GET(self):
            try:
                response = self.dispatch()
            except Fault as err:
                response = Response(encoded({'error': {'message': err.message, 'code': err.code}}), status=err.status)
            except (ValueError, RecursionError):
                response = Response(encoded({'error': '输入格式有误。'}), status=400)
            response.send(self)

        do_POST = do_GET

    with ThreadingHTTPServer(('127.0.0.1', 0), Preview) as server:
        address = '127.0.0.1:' + str(server.server_port)
        url = 'http://' + address + PREFIX + '/learning'
        print('本机学习实验室，按 Ctrl+C 退出。', url, flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
