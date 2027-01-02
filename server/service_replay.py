"""Replay one synthetic account via server.save_turn, without HTTP or provider access.

Run with python3 -B service_replay.py [pack.json] or pipe this JSON to stdin:
{"turns":[{"question":"我今天报名了一个摄影课，心里有点打鼓。","proposal":{"route":"chat"},"reply":["别急，","先去看看。"],
           "expect":{"answerMode":"renli","stored":true}},
          {"thread":"next","question":"你好","reply":"你好。"}]}

Optional profile is an App profile. Each turn can supply id, thread, client_id,
body (App text metadata), proposal (routing JSON or assistant tool_calls), reply
(text, SSE pieces, or an answer JSON object), summary and fail (routing, answer,
summary or stream). The default proposal is neutral chat. Only requested replies
are used. A missing writer reply is a failure. expect matches actual fields.
check applies learning_lab rules to the returned answer, writerCheck to actual
writer inputs. firstDeltaMs is the first nonblank App delta, never the model's
first packet or the final stored message. Only the CLI process installs adapters.
Exit codes are 0 for completed checks, 1 for a mismatch or unexpected turn
failure, 2 for invalid input. A successful unscored turn has pass=null.
"""
import argparse
from contextlib import closing, ExitStack
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from learning_lab import check_rule, content_check, encode


def replay(pack):
    """Run in a separate interpreter so the caller's DB and transports stay intact."""
    process = subprocess.run(
        [sys.executable, '-B', '-E', '-s', str(Path(__file__).resolve())],
        input=encode(pack), encoding='utf-8', capture_output=True,
        env={'PATH': os.defpath, 'LANG': 'C.UTF-8'})
    if process.returncode == 2:
        raise ValueError(process.stderr.strip())
    if not process.stdout:
        raise RuntimeError(process.stderr.strip() or 'replay worker failed')
    return json.loads(process.stdout)


def _validate(pack):
    if not isinstance(pack, dict) or pack.keys() - {'profile', 'turns'} or not isinstance(pack.get('turns'), list) or not pack['turns']:
        raise ValueError('请提供合成 turns 数组和可选的 profile。')
    for i, row in enumerate(pack['turns'], 1):
        if (not isinstance(row, dict) or row.keys() - {'id','thread','client_id','question','body','proposal',
                                                       'reply','summary','fail','expect','check','writerCheck'}
                or not isinstance(row.get('question'), str)
                or any(not isinstance(row[k], str) or not row[k] for k in ('thread','client_id','id') if k in row)
                or not isinstance(row.get('proposal', {}), dict)
                or not isinstance(row.get('summary', ''), str)
                or not isinstance(row.get('body', {}), dict)
                or row.get('body', {}).keys() - {'analysis_input','observation_context','current_city','spirit_index','daily_fortune','profile_revision'}
                or not isinstance(row.get('expect', {}), dict)
                or row.get('fail') not in (None, 'routing', 'answer', 'summary', 'stream')):
            raise ValueError(f'第 {i} 轮的字段有误。')
        reply = row.get('reply', '')
        if not (isinstance(reply, (str, dict)) or isinstance(reply, list) and all(isinstance(s, str) for s in reply)):
            raise ValueError(f'第 {i} 轮需要固定答复或分片。')
        for key in ('check', 'writerCheck'):
            if key in row:
                check_rule(row[key])


class _Turn:
    def __init__(self, row):
        self.row = row
        self.trace = []
        self.calls = []
        self.events = []
        self.tools = []
        self.actual = dict(entry=None, guest=None, barrier=None, classified=None, subject=None,
                           writerRoute=None, writerProfile=False, writerChart=False,
                           gxRequested=False, gxReady=False, gxWorkerReturned=False, analysisRequested=False)
        self.first = None

    def ms(self):
        return round((time.perf_counter() - self.start_time) * 1000, 3)

    def log(self, step, detail):
        self.trace.append(dict(step=step, detail=detail if isinstance(detail, str) else encode(detail), ms=self.ms()))

    # TurnStream consumer, after delivery buffering and the server's visibility check.
    def start(self, client_id):
        self.event('start', {'client_id':client_id})

    def check_connection(self):
        return True

    def release_upstream(self):
        pass

    def event(self, kind, data):
        event = dict(event=kind, ms=self.ms(), data=data)
        self.events.append(event)
        if kind == 'delta' and data['text'].strip() and self.first is None:
            self.first = event
            self.log('首段可见输出', data)

    def _model(self, request):
        import usage_meter
        from storage import Fault
        purpose = usage_meter.last_call()['purpose']
        payload = json.loads(request['messages'][-1]['content'])
        call = dict(purpose=purpose, payload=payload, streaming=request.get('stream', False),
                    offered=[t['function']['name'] for t in request.get('tools', [])])
        self.calls.append(call)
        if purpose == 'answer':
            self.actual.update(writerRoute=payload.get('route'),
                               writerProfile=self.actual['writerProfile'] or bool(payload.get('saved_profile')),
                               writerChart=self.actual['writerChart'] or bool(payload.get('chart_reading')))
            self.log('实际写答请求', dict(route=payload.get('route'), fields=sorted(payload),
                                        profile=bool(payload.get('saved_profile')), memory=list(payload.get('memory') or {})))
        if self.row.get('fail') == purpose:
            self.log('离线注入失败', purpose)
            raise Fault(502, 'model_unavailable', '离线合成故障。')
        if purpose == 'routing':
            call['proposal'] = self.row.get('proposal', {'route':'chat'})
            self.log('离线模型提议', call['proposal'])
            return call['proposal']
        if purpose == 'summary':
            call['summary'] = self.row.get('summary', '')
            return {'summary': call['summary']}
        if 'reply' not in self.row:
            raise Fault(502, 'missing_replay_reply', '本轮写答缺少合成回复。')
        call['fixedReply'] = self.row['reply']
        return call['fixedReply']

    def remote(self, url, token, payload, timeout, upstream):
        from storage import Fault
        if upstream == 'analysis':
            self.actual['analysisRequested'] = True
            self.log('外部算核未执行', '离线隔离，未提供外部算核结果。')
            raise Fault(503, 'analysis_unconfigured', '离线回放不访问外部算核。')
        if upstream != 'model':
            raise RuntimeError('unexpected upstream')
        reply = self._model(payload)
        if isinstance(reply, dict) and 'tool_calls' in reply:
            return {'choices':[dict(finish_reason='tool_calls', message=reply)]}
        if not isinstance(reply, dict):
            text = ''.join(reply)
            reply = {'answer':text, 'detail':text, 'source_ids':[]}
        return {'choices':[dict(finish_reason='stop', message=dict(content=encode(reply)))]}

    def stream(self, request, timeout):
        reply = self._model(json.loads(request.data))
        if isinstance(reply, dict):
            reply = reply.get('answer', '')
        parts = [reply] if isinstance(reply, str) else reply
        def frame(text, finish=None):
            return 'data: ' + encode({'choices':[dict(delta=dict(content=text), finish_reason=finish)]}) + '\n\n'
        body = ''.join(frame(part) for part in parts)
        if self.row.get('fail') == 'stream':
            self.log('离线注入失败', '流在结束帧前中断')
        else:
            body += frame('', 'stop') + 'data: [DONE]\n\n'
        response = BytesIO(body.encode())
        response.headers = Message()
        response.headers['Content-Type'] = 'text/event-stream'
        return response

    def observe(self, stack):
        import advisory
        import advisory_routing as routing
        import dao_compute
        import dao_gx
        import luck_periods
        import reading_context
        import reading_tools
        import storage
        import streaming
        import turn_router

        stack.enter_context(patch.object(advisory, 'private_file', lambda *_: 'offline'))
        stack.enter_context(patch.object(advisory, 'remote', self.remote))
        stack.enter_context(patch.object(streaming, 'open_upstream', self.stream))

        def watch(module, name, step, describe, *, first=False):
            original = getattr(module, name)
            seen = False
            def observed(*args, **kwargs):
                nonlocal seen
                result = original(*args, **kwargs)
                detail = describe(result)
                # The first owner check sees the full local thread. Later checks
                # on smaller windows belong in the trace, not in its place.
                if not first or not seen:
                    self.actual.update(detail)
                    seen = True
                self.log(step, detail)
                return result
            stack.enter_context(patch.object(module, name, observed))

        watch(turn_router, 'select', '业务入口', lambda r: dict(entry=r.kind, ordinary=r.ordinary))
        watch(turn_router, 'generate', '实际返回分支', lambda r: dict(returnKind=r[0].kind))
        watch(routing, 'different_speaker', '说话人', lambda b: dict(guest=bool(b)), first=True)
        watch(routing, 'resolve_reading_owner', '资料边界', lambda o: dict(barrier=o.barrier, relayed=o.relayed), first=True)
        watch(routing, 'classify', '分类校验后', lambda r: dict(classified=r[0].get('route'),
              subject=r[0].get('chart_request'), textTask=r[2], classification=json.loads(encode(r[0]))))
        watch(routing, 'reading_intent', '解读分流', lambda r: dict(intent=r.route))
        watch(storage, 'memory', '检索候选', lambda m: dict(retrieved={k:len(v) for k,v in m.items()}))
        watch(reading_tools, 'lookup', '本机查表', lambda r: dict(lookupAnswered=r is not None, lookupCalculated=bool(r and r[1])))

        def tool(module, name, describe):
            original = getattr(module, name)
            def observed(*args, **kwargs):
                record = dict(name=module.__name__+'.'+name)
                self.tools.append(record)
                if module is dao_compute and name == 'gx':
                    self.actual['gxRequested'] = True
                try:
                    result = original(*args, **kwargs)
                except (ValueError, RuntimeError, storage.Fault) as exc:
                    record['error'] = getattr(exc, 'code', type(exc).__name__)
                    raise
                else:
                    record.update(describe(result))
                    if module is dao_compute and name == 'gx':
                        self.actual['gxReady'] = bool(result)
                    if module is dao_gx:
                        self.actual['gxWorkerReturned'] = bool(result)
                    return result
                finally:
                    self.log('执行依据', record)
            stack.enter_context(patch.object(module, name, observed))
        tool(advisory, 'analyze', lambda r: dict(status=r['status']))
        tool(reading_context, 'build', lambda r: dict(status=r['status'], periods=list(r.get('periods', {}))))
        tool(luck_periods, 'luck_schedule', lambda r: dict(computed=bool(r)))
        tool(dao_compute, 'gx', lambda r: dict(ready=bool(r), flow=bool(r.get('flow'))))
        tool(dao_gx, 'gx_evidence', lambda r: dict(workerReturned=bool(r)))
        tool(dao_compute, 'pair', lambda r: dict(ready=bool(r)))

    def execute(self, con, ordinal):
        import server
        import storage as db
        row = self.row
        thread = row.get('thread', 'main')
        client = row.get('client_id', str(ordinal))
        body = dict(row.get('body', {}), content=row['question'], client_id=client)
        last = con.execute('SELECT coalesce(max(id),0) FROM chat_attempts').fetchone()[0]
        error = message = exception = None
        with ExitStack() as stack:
            self.observe(stack)
            self.start_time = time.perf_counter()
            try:
                message = server.save_turn(con, 'offline', 'synthetic', thread, body, stream=self)['message']
            except db.Fault as exc:
                error = exc.code
            except Exception as exc:
                # Keep unexpected service failures in the denominator and preserve partial output.
                exception = type(exc).__name__
                error = 'internal_error'
                self.log('执行异常', exception)
            elapsed = self.ms()
        # A fresh connection only sees committed messages, not staged inserts.
        with closing(db.conn()) as reader:
            rows = db.turn_messages(reader, thread, client)
            stored = [db.as_message(r) for r in rows]
            attempt = reader.execute('SELECT status,error_code,response_ms FROM chat_attempts WHERE id>?', (last,)).fetchone()
        status = attempt['status'] if attempt else ('rejected' if error else 'cached')
        answer = next((m for m in stored if m['role']=='assistant'), None)
        visible = ''.join(e['data']['text'] for e in self.events if e['event']=='delta')
        writers = [c['payload'] for c in self.calls if c['purpose']=='answer']
        self.actual.update(status=status, error=error, answerMode=(message or {}).get('answer_mode'),
                           stored=answer is not None and status != 'rejected', hasDelta=self.first is not None,
                           proposalReturned=any('proposal' in c for c in self.calls), writerCalled=bool(writers))
        self.log('数据库回读', dict(status=status, roles=[m['role'] for m in stored], error=error))
        evidence = dict(calls=self.calls, tools=self.tools, events=self.events, visibleText=visible,
                        firstDelta=self.first, firstDeltaMs=self.first['ms'] if self.first else None,
                        stored=stored, attempt=dict(attempt) if attempt else None,
                        rawStoredText=next((r['content'] for r in rows if r['role']=='assistant'), None))
        result = dict(id=row.get('id', str(ordinal)), thread=thread, client_id=client,
                      question=row['question'], offline=True, ms=elapsed, actual=self.actual,
                      output=(message or {}).get('content',''), detail=(message or {}).get('detail'),
                      trace=self.trace, evidence=evidence, error=error)
        expected = row.get('expect', {})
        # Neither the expectations nor the check texts are part of any model input.
        mismatches = [k for k,v in expected.items() if k not in self.actual or encode(self.actual[k])!=encode(v)]
        if exception or (error and not (expected.get('status')==status or expected.get('error')==error)):
            mismatches.append('unexpectedFailure')
        if message is not None and (message != answer or status not in ('completed','cached')):
            mismatches.append('persistence')
        if row.get('fail') and not any(s['step']=='离线注入失败' for s in self.trace):
            mismatches.append('faultNotTriggered')
        if 'check' in row and not content_check(row['check'], result):
            mismatches.append('content')
        if 'writerCheck' in row and (not writers or not content_check(row['writerCheck'], {'output':encode(writers)})):
            mismatches.append('writerCheck')
        result['mismatches'] = mismatches
        result['pass'] = not mismatches if (expected or 'check' in row or 'writerCheck' in row or mismatches) else None
        return result


def _worker(pack, root):
    import server
    import storage as db
    db.DB = root / 'synthetic.sqlite'
    db.initialize()
    profile = pack.get('profile')
    if profile is not None:
        try:
            profile = encode(server.validate_profile(profile))
        except db.Fault as exc:
            raise ValueError(exc.code) from None
    with closing(db.conn()) as con:
        with con:
            con.execute("INSERT INTO accounts(id,username,password_digest,profile) VALUES('synthetic','synthetic','unused',?)", (profile,))
            con.execute("INSERT INTO identity_accounts(account,username_key,role,status) VALUES('synthetic','synthetic','user','active')")
            con.execute("INSERT INTO sessions VALUES(?,'synthetic',4102444800)", (db.token_hash('offline'),))
            for thread in dict.fromkeys(row.get('thread','main') for row in pack['turns']):
                con.execute("INSERT INTO conversations VALUES(?,'synthetic','新对话','0','0')", (thread,))
        results = [_Turn(row).execute(con, i) for i,row in enumerate(pack['turns'], 1)]
    return dict(schema='service-replay-v1', offline=True, source='server.save_turn',
                limits='合成账户和临时库。模型提议与写答为固定替身。外部算核关闭。计时仅为本机回放，不含模型及网络延迟。',
                turns=results, passed=sum(r['pass'] is True for r in results),
                failed=sum(r['pass'] is False for r in results), unscored=sum(r['pass'] is None for r in results))


if __name__ == '__main__':
    # Only the standalone interpreter installs these guards. All App imports
    # happen below, with no ambient provider, pool, account or archive settings.
    def deny_network(event, args):
        if event in ('socket.connect','socket.getaddrinfo','socket.sendto'):
            raise RuntimeError('offline replay forbids network access')
    sys.addaudithook(deny_network)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('pack', nargs='?', type=argparse.FileType('r', encoding='utf-8'), default=sys.stdin)
    args = parser.parse_args()
    try:
        pack = json.load(args.pack)
        _validate(pack)
        with tempfile.TemporaryDirectory() as folder:
            os.environ.clear()
            os.environ.update(PATH=os.defpath, LANG='C.UTF-8', GUIGUI_MODEL_PROVIDER='openai',
                              GUIGUI_CLASSICS_DB=str(Path(folder)/'no-classics'))
            report = _worker(pack, Path(folder))
    except ValueError as exc:
        parser.error(str(exc))
    print(encode(report))
    sys.exit(1 if report['failed'] else 0)
