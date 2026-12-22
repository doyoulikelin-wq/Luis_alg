"""Read chat-completion SSE and expose only the visible assistant text."""
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar

from advisory_prompts import GREETING
from storage import Fault
import usage_meter

# One provider for the entire process. No client-selected host or cross-provider retry.
PROVIDER = os.environ.get('GUIGUI_MODEL_PROVIDER', 'deepseek')
if PROVIDER not in ('deepseek', 'openai'):
    raise ValueError('Invalid GUIGUI_MODEL_PROVIDER')
SOL = 'gpt-6.2-sol'
FAST_MODEL = 'gpt-6-luna'
MODEL_NAME = SOL if PROVIDER == 'openai' else 'deepseek-flash'


def model_endpoint():
    if PROVIDER == 'openai':
        return 'https://api.openai.com/v1/chat/completions'
    return 'https://api.deepseek.com/chat/completions'


def model_key():
    from advisory import private_file
    if PROVIDER == 'openai':
        return private_file('GUIGUI_OPENAI_KEY', '/etc/example-app/openai.key')
    return private_file('GUIGUI_MODEL_KEY', '/etc/example-app/provider.key')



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


def quota_exhausted(error):
    if error.code == 402:
        error.close()
        return True
    if error.code != 429:
        return False
    # OpenAI reports both exhausted credit and transient rate limits as 429.
    try:
        with error:
            data = json.loads(error.read(8192))
    except (ValueError, OSError, http.client.HTTPException):
        return False
    info = data.get('error') if isinstance(data, dict) else None
    return isinstance(info, dict) and info.get('code') == 'insufficient_quota'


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


# Paid upgrades are shared by both transports. Only a multi-part reading can
# take the slot, and only once in ten answer requests in this service process.
_budget_lock = threading.Lock()
_until_upgrade = 0


def writer(payload):
    question = payload.get('question', '')
    professional = payload.get('route') in ('personal', 'theory') and not payload.get('chart_limit')
    complex_reading = professional and (
        payload.get('pair_reading') or
        len(set(payload.get('reading_focus') or ())) >= 3 or
        (re.search(r'交叉核对|逐项|逐年|逐月|两种|两套|分别列|两组', question) and
         re.search(r'对比|比较|矛盾|反例|分歧|证据|成立条件|漏洞', question)))
    global _until_upgrade
    with _budget_lock:
        if _until_upgrade:
            _until_upgrade -= 1
        elif complex_reading:
            _until_upgrade = 9
            return SOL, 'medium'
    if payload.get('answer_mode') != 'renli' or professional:
        return SOL, 'low'
    if payload.get('text_task') or payload.get('delivery_language'):
        if (not payload.get('delivery_language') and len(question) <= 90
                and re.search(r'改写|口语|润色|写一句|写一条', question) and
                not re.search(r'刚才|之前|上次|记得|我[哥姐弟妹]|译|他[的们]|她[的们]', question)):
            return FAST_MODEL, 'none'
        return SOL, 'low'
    if GREETING.fullmatch(question):
        return FAST_MODEL, 'none'
    if (payload.get('setup_requested') or len(question) > 100 or
            re.search(r'担心|害怕|委屈|难过|失落|焦虑|伤心|烦|想哭|孤单|孤独|沮丧|紧张|不开心|陪我|抱怨|吐槽|安慰|记得|上次|刚才|之前|记错|说过|自杀|自残', question)):
        return SOL, 'low'
    return 'gpt-6.1-terra', 'none'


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
    messages = [{'role':'system', 'content':system}, {'role':'user', 'content':content}]
    if purpose not in ('routing', 'summary', 'answer'):
        raise ValueError('unknown model request purpose')
    professional = payload.get('route') in ('theory', 'personal') and not payload.get('chart_limit')
    limit = 12288 if professional else 6144
    if PROVIDER == 'deepseek':
        data = {'model':'deepseek-flash', 'messages':messages}
        if purpose == 'summary':
            return dict(data, thinking={'type':'disabled'}, temperature=0.2, max_tokens=160)
        if purpose == 'routing':
            return dict(data, thinking={'type':'disabled'}, temperature=0.25, max_tokens=512)
        return dict(data, thinking={'type':'enabled'}, reasoning_effort='high', max_tokens=limit)
    if purpose == 'answer':
        model, effort = (SOL, 'low') if image else writer(payload)
    else:
        model, effort = FAST_MODEL, 'none'
        limit = 384 if purpose == 'summary' else 1024
    return {'model':model, 'reasoning_effort':effort, 'max_completion_tokens':limit,
            'store':False, 'messages':messages}


def model_text(system, payload, purpose, on_delta=None):
    key = model_key()
    if not key:
        raise Fault(503, 'model_unconfigured', '服务尚未配置，请稍后再试。')
    data = dict(chat_request(system, payload, purpose), stream=True, stream_options={'include_usage': True})
    request = urllib.request.Request(model_endpoint(),
        data=json.dumps(data, ensure_ascii=False).encode(),
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
                 'Accept': 'text/event-stream'})
    deadline = time.monotonic() + ANSWER_DEADLINE
    call = usage_meter.start_call(purpose, data['model'], data.get('reasoning_effort'))
    try:
        response = open_upstream(request, timeout=100)
    except urllib.error.HTTPError as error:
        if quota_exhausted(error):
            raise model_quota() from None
        error.close()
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
        finish = None
        for event in _events(response, deadline):
            if event == '[DONE]':
                if finish == 'stop' and chunks:
                    return ''.join(chunks)
                raise incomplete()
            try:
                packet = json.loads(event)
                choices = packet['choices']
                if not choices and 'usage' in packet:
                    usage_meter.record_usage(call, packet['usage'])
                    continue
                if finish is not None:
                    raise incomplete()
                choice = choices[0]
                text = choice['delta'].get('content') or ''
                finish = choice.get('finish_reason')
                if finish is not None:
                    usage_meter.record_usage(call, packet.get('usage'))
                if finish in ('length', 'content_filter'):
                    # The final usage-only packet follows the rejected choice.
                    # Never publish its content or accept this turn as complete.
                    continue
                if not isinstance(text, str) or finish not in (None, 'stop'):
                    raise incomplete()
            except (IndexError, KeyError, AttributeError, TypeError, ValueError):
                raise incomplete() from None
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
