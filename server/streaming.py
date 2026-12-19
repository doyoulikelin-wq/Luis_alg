"""Read DeepSeek chat-completion SSE and expose only the visible assistant text."""
import http.client
import json
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar

from storage import Fault
import usage_meter

MODEL_NAME = 'deepseek-flash'
MODEL_ENDPOINT = 'https://api.deepseek.com/chat/completions'
# The iOS client's whole-resource deadline is 230s, including routing and retrieval.
ANSWER_DEADLINE = 160
_peer = ContextVar('guigui_stream_peer', default=None)


@contextmanager
def request_scope(peer):
    marker = _peer.set(peer)
    try:
        yield
    finally:
        _peer.reset(marker)
        if peer is not None:
            peer.release_upstream()


class _WatchConnect:
    def connect(self):
        super().connect()
        _peer.get().watch_upstream(self.sock)


class _HTTP(_WatchConnect, http.client.HTTPConnection):
    pass


class _HTTPS(_WatchConnect, http.client.HTTPSConnection):
    pass


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTP, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPS, req, context=self._context)


def open_upstream(request, timeout):
    from advisory import NoRedirect
    handlers = [NoRedirect]
    peer = _peer.get()
    if peer is not None:
        peer.check_connection()
        handlers.extend((_HTTPHandler, _HTTPSHandler))
    # Keep urllib's environment proxy selection, certificate validation and existing redirect policy.
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)


def model_quota():
    return Fault(503, 'model_quota', '对话额度暂时用完，请联系管理员。')


def incomplete():
    return Fault(502, 'model_stream_incomplete', '模型回复中断，请重试。')


def _events(response, deadline):
    fields = []
    event_bytes = wire_bytes = 0
    try:
        while time.monotonic() < deadline:
            line = response.readline(65537)
            if not line:
                break
            wire_bytes += len(line)
            # Each reasoning token can arrive in its own SSE envelope.
            if len(line) > 65536 or wire_bytes > 16 * 1024 * 1024:
                raise incomplete()
            line = line.rstrip(b'\r\n')
            if not line:
                if fields:
                    yield b'\n'.join(fields).decode('utf-8')
                fields = []
                event_bytes = 0
            elif line.startswith(b'data:'):
                data = line[5:].removeprefix(b' ')
                event_bytes += len(data) + 1
                if event_bytes > 65536:
                    raise incomplete()
                fields.append(data)
    except (OSError, UnicodeError, http.client.HTTPException):
        raise incomplete() from None
    raise incomplete()


def chat_request(system, payload, purpose):
    # Only the trusted photo adapter sets this top-level field. Keep pixels out of text.
    image = payload.get('image_jpeg') if purpose == 'answer' else None
    if image:
        payload = payload.copy()
        del payload['image_jpeg']
    content = json.dumps(payload, ensure_ascii=False)
    if image:
        content = [{'type': 'text', 'text': content},
                   {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + image, 'detail': 'high'}}]
    data = {'model': MODEL_NAME, 'messages': [
        {'role': 'system', 'content': system},
        {'role': 'user', 'content': content}]}
    if purpose == 'summary':
        return dict(data, thinking={'type': 'disabled'}, temperature=0.2, max_tokens=160)
    if purpose == 'routing':
        # This short classification never becomes an answer; avoid two reasoning passes.
        return dict(data, thinking={'type': 'disabled'}, temperature=0.25, max_tokens=512)
    if purpose != 'answer':
        raise ValueError('unknown model request purpose')
    # DeepSeek charges reasoning and final prose to the same generation budget.
    professional = payload.get('route') in ('theory', 'personal') and not payload.get('chart_limit')
    return dict(data, thinking={'type': 'enabled'}, reasoning_effort='high',
                max_tokens=12288 if professional else 6144)


def model_text(system, payload, purpose, on_delta=None):
    # Import shared credential and redirect handling when used, after advisory is loaded.
    from advisory import private_file
    key = private_file('GUIGUI_MODEL_KEY', '/etc/example-app/provider.key')
    if not key:
        raise Fault(503, 'model_unconfigured', '服务尚未配置，请稍后再试。')
    data = dict(chat_request(system, payload, purpose), stream=True, stream_options={'include_usage': True})
    request = urllib.request.Request(MODEL_ENDPOINT,
        data=json.dumps(data, ensure_ascii=False).encode(),
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
                 'Accept': 'text/event-stream'})
    deadline = time.monotonic() + ANSWER_DEADLINE
    call = usage_meter.start_call(purpose, data['model'])
    try:
        response = open_upstream(request, timeout=100)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 402:
            raise model_quota() from None
        if error.code == 429:
            raise Fault(429, 'model_busy', '服务正在处理其他请求，请稍后再试。') from None
        raise Fault(502, 'model_unavailable', '上游服务暂时无法完成请求，请稍后重试。') from None
    except (OSError, http.client.HTTPException):
        raise Fault(502, 'model_unavailable', '暂时无法连接对话服务，请稍后重试。') from None

    with response:
        if response.headers.get_content_type() != 'text/event-stream':
            raise incomplete()
        chunks = []
        trailing = ''
        chars = 0
        stopped = False
        for event in _events(response, deadline):
            if event == '[DONE]':
                if stopped and chunks:
                    return ''.join(chunks)
                raise incomplete()
            try:
                packet = json.loads(event)
                choices = packet['choices']
                if not choices and 'usage' in packet:
                    usage_meter.record_usage(call, packet['usage'])
                    continue
                choice = choices[0]
                text = choice['delta'].get('content') or ''
                finish = choice.get('finish_reason')
                if finish is not None:
                    usage_meter.record_usage(call, packet.get('usage'))
                if not isinstance(text, str) or stopped or finish not in (None, 'stop'):
                    raise incomplete()
            except (IndexError, KeyError, AttributeError, TypeError, ValueError):
                raise incomplete() from None
            stopped = finish == 'stop'
            chars += len(text)
            if chars > 65536:
                raise incomplete()
            # Trim the overall reply while preserving all interior whitespace. This makes
            # concatenated display deltas identical to the text eventually stored.
            text = trailing + text
            if not chunks:
                text = text.lstrip()
            visible = text.rstrip()
            trailing = text[len(visible):]
            if visible:
                chunks.append(visible)
                if on_delta is not None:
                    on_delta(visible)
