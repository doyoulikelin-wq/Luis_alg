"""Read chat-completion SSE and expose only the visible assistant text."""
import http.client
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from functools import wraps

from advisory_prompts import GREETING, spirit_voice
from storage import Fault
import usage_meter
import model_pool

PROVIDER = os.environ.get('GUIGUI_MODEL_PROVIDER', 'deepseek')
if PROVIDER not in ('deepseek', 'openai'):
    raise ValueError('Invalid GUIGUI_MODEL_PROVIDER')
SOL = 'gpt-6.2-sol'
FAST_MODEL = 'gpt-6-luna'
MODEL_NAME = SOL if PROVIDER == 'openai' else 'deepseek-flash'


def provider():
    turn = _turn.get()
    return turn.routes[0][1] if turn and turn.routes else PROVIDER


def writer_id():
    turn = _turn.get()
    return turn.routes[0][0] if turn and turn.routes else provider()


def model_endpoint():
    if provider() == 'openai':
        return 'https://api.openai.com/v1/chat/completions'
    return 'https://api.deepseek.com/chat/completions'


def _deepseek_key():
    from advisory import private_file
    return private_file('GUIGUI_MODEL_KEY', '/etc/example-app/provider.key')


def model_key(purpose):
    from advisory import private_file
    turn = _turn.get()
    if not turn and PROVIDER == 'deepseek':
        return _deepseek_key()
    if not turn or turn.routes is None:
        primary = private_file('GUIGUI_OPENAI_KEY', '/etc/example-app/openai.key')
        if not turn:
            return primary
        backup = _deepseek_key()
        turn.routes = [('primary', 'openai', primary)]
        if backup and backup != primary:
            turn.routes.append(('backup', 'deepseek', backup))
    if not turn.routes:
        return ''
    key_id, service, key = turn.routes[0]
    if purpose == 'summary':
        # A verified detail is available locally. Never replay photo summaries on DeepSeek.
        turn.summary = True
    if not key:
        raise TemporaryModelError(503, 'model_unconfigured', '服务尚未配置，请稍后再试。')
    if service == 'openai' and not turn.visible:
        turn.start_budget()
    turn.attempt = key_id
    return key


# The iOS client's whole-resource deadline is 230s, including routing and retrieval.
ANSWER_DEADLINE = 160
FIRST_TEXT_TIMEOUT = 30
FIRST_IMAGE_TIMEOUT = 60
_peer = ContextVar('guigui_stream_peer', default=None)
_turn = ContextVar('guigui_app_turn', default=None)
_writer_scope = ContextVar('guigui_writer_scope', default=None)


class TemporaryModelError(Fault):
    """An upstream failure that permits takeover before the first visible text."""


class ImageUnavailable(Exception):
    """Let the App rebuild a caption-only answer instead of replaying a vision request."""


def begin_photo():
    # The optional layout classifier receives text only, but spends the same photo budget.
    turn = _turn.get()
    if provider() == 'deepseek' or (turn and turn.routes == []):
        raise ImageUnavailable()
    if turn:
        turn.photo = True


def json_timeout(purpose):
    turn = _turn.get()
    if turn and turn.photo and provider() == 'openai' and purpose == 'routing':
        return FIRST_IMAGE_TIMEOUT
    return 35 if purpose == 'routing' else 20 if purpose == 'summary' else ANSWER_DEADLINE


_FILTER_CODES = ('content_filter', 'content_policy_violation', 'safety_violation')


def check_model_error(packet, *, allow_retry=True):
    """Return 'refusal' on explicit safety signals, raise on retryable provider errors."""
    if not isinstance(packet, dict):
        return
    turn = _turn.get()
    error = packet.get('error')
    choices = packet.get('choices')
    choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    part = choice.get('delta') or choice.get('message')
    if (choice.get('finish_reason') == 'content_filter' or (isinstance(part, dict) and part.get('refusal'))
            or isinstance(error, dict) and (error.get('code') in _FILTER_CODES or error.get('type') in _FILTER_CODES)):
        if turn:
            turn.allow_takeover = False
        return 'refusal'
    if allow_retry and turn and isinstance(error, dict):
        code = error.get('code') or error.get('type')
        if code == 'insufficient_quota':
            raise model_quota()
        if code == 'rate_limit_exceeded':
            raise model_busy()
        if code in ('invalid_api_key', 'authentication_error', 'account_deactivated',
                    'invalid_authentication'):
            raise model_error('auth')
        if code == 'model_not_found':
            raise model_error('unavailable')
        if code in ('server_error', 'overloaded_error', 'service_unavailable'):
            raise model_error('upstream')


class _AppTurn:
    """One first-text deadline shared by routing, writing and short answers."""
    def __init__(self):
        self.pooled = model_pool is not None and model_pool.enabled()
        self.routes = list(model_pool.candidates()) if self.pooled else None
        self.attempt = None
        self.writer_choice = None
        self.summary = False
        self.total_deadline = None
        self.deadline = None
        self.photo = False
        self.allow_takeover = True
        self.visible = self.in_writer = False
        self.timer = None

    @property
    def switched(self):
        return bool(self.routes and self.routes[0][1] == 'deepseek')

    def start_budget(self):
        if self.deadline is None:
            now = time.monotonic()
            if self.total_deadline is None:
                self.total_deadline = now + (FIRST_IMAGE_TIMEOUT if self.photo else FIRST_TEXT_TIMEOUT)
            # One turn-wide GPT budget. An immediate rejection leaves unused time for later keys.
            count = sum(service == 'openai' for _, service, _ in self.routes)
            self.deadline = now + (self.total_deadline - now) / count
        self.remaining()

    def remaining(self):
        seconds = self.deadline - time.monotonic()
        if seconds <= 0:
            raise TemporaryModelError(502, 'model_unavailable', '上游服务暂时未返回答复，请稍后重试。')
        return seconds

    def watch(self, sock):
        # urllib may close its socket object while the response still owns a reader.
        # A read timeout alone is reset by SSE comments and trickled JSON.
        self.disarm()
        seconds = self.remaining()
        self.socket = socket.socket(fileno=os.dup(sock.fileno()))

        def interrupt():
            with suppress(OSError):
                self.socket.shutdown(socket.SHUT_RDWR)

        self.timer = threading.Timer(seconds, interrupt)
        self.timer.daemon = True
        self.timer.start()

    def disarm(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer.join()
            self.timer = None
            self.socket.close()


def visible_text():
    # Called only at the App delta boundary, after citation checks and buffering.
    turn = _turn.get()
    if turn and not turn.visible:
        if turn.in_writer and turn.deadline is not None:
            turn.remaining()
        turn.visible = True
        turn.disarm()


def retry_before_output(request):
    """Retry the outer writer so sentence and citation parsers restart cleanly."""
    @wraps(request)
    def run(*args, **kwargs):
        turn = _turn.get()
        if turn is None:
            if model_pool is None or not model_pool.enabled():
                return request(*args, **kwargs)
            # Lab and other standalone model calls share the production key order.
            with request_scope(None) as scope:
                scope['standalone'] = True
                return run(*args, **kwargs)
        if turn.in_writer:
            return request(*args, **kwargs)
        turn.writer_choice = None
        turn.summary = False
        while True:
            turn.attempt = None
            turn.in_writer = True
            try:
                result = request(*args, **kwargs)
                if turn.deadline is not None and not turn.visible:
                    turn.remaining()
                if turn.pooled and turn.attempt:
                    model_pool.success(turn.attempt)
                return result
            except Fault as error:
                if not turn.allow_takeover:
                    raise
                reason = {'model_quota': 'quota', 'model_busy': 'rate_limit'}.get(error.code)
                if isinstance(error, TemporaryModelError):
                    reason = getattr(error, 'reason', 'unavailable')
                    if turn.deadline is not None and time.monotonic() >= turn.deadline:
                        reason = 'timeout'
                if not reason:
                    raise
                peer = _peer.get()
                if peer is not None:
                    peer.release_upstream()
                    peer.check_connection()
                if turn.pooled and turn.attempt:
                    model_pool.failure(turn.attempt, reason)
                if turn.visible or (turn.summary and not turn.pooled):
                    raise
                if turn.routes and len(turn.routes) > 1:
                    if turn.summary and turn.photo and turn.routes[1][1] == 'deepseek':
                        raise
                    turn.routes.pop(0)
                    turn.deadline = None
                    if not turn.photo or provider() == 'openai':
                        continue
                elif not turn.photo or turn.summary:
                    raise
                else:
                    turn.routes = []
                turn.photo = False
                raise ImageUnavailable() from None
            finally:
                turn.disarm()
                turn.in_writer = False
    return run


@contextmanager
def request_scope(peer):
    marker = _peer.set(peer)
    active = _AppTurn()
    turn = _turn.set(active if active.pooled or PROVIDER == 'openai' else None)
    scope = {}
    writer = _writer_scope.set(scope)
    try:
        yield scope
    finally:
        _writer_scope.reset(writer)
        _turn.reset(turn)
        _peer.reset(marker)
        if peer is not None:
            peer.release_upstream()


class _WatchConnect:
    def connect(self):
        turn = _turn.get()
        timed = turn and turn.in_writer and turn.deadline is not None
        timeout = self.timeout
        if timed:
            self.timeout = min(timeout, turn.remaining())
        super().connect()
        if timed:
            self.sock.settimeout(timeout)
            turn.watch(self.sock)
        peer = _peer.get()
        if peer is not None:
            peer.watch_upstream(self.sock)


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
    if peer is not None or _turn.get() is not None:
        handlers.extend((_HTTPHandler, _HTTPSHandler))
    # Keep urllib's environment proxy selection, certificate validation and existing redirect policy.
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)


def model_quota():
    return Fault(503, 'model_quota', '对话额度暂时用完，请联系管理员。')


def model_busy(retry='重试'):
    return Fault(429, 'model_busy', f'服务正在处理其他请求，请稍后{retry}。')


def model_error(reason):
    error = TemporaryModelError(502, 'model_unavailable', '上游服务暂时无法完成请求，请稍后重试。')
    error.reason = reason
    return error


def model_http_error(error, retry='重试'):
    # Distinguish spent credit from rate limits, and permission failures from blocked content.
    code = kind = None
    with error:
        if error.code in (400, 403, 404, 429):
            with suppress(ValueError, OSError, http.client.HTTPException):
                data = json.loads(error.read(8192))
                info = data.get('error') if isinstance(data, dict) else None
                if isinstance(info, dict):
                    kind = info.get('type')
                    code = info.get('code') or kind
    if code in _FILTER_CODES or kind in _FILTER_CODES:
        if turn := _turn.get():
            turn.allow_takeover = False
        fault = Fault(502, 'model_unavailable', '上游服务暂时无法完成请求，请稍后重试。')
        fault.model_issue = 'refusal'
        return fault
    if error.code == 402 or code == 'insufficient_quota':
        return model_quota()
    if code == 'model_not_found':
        return model_error('unavailable')
    if error.code == 429:
        return model_busy(retry)
    if error.code in (401, 403):
        return model_error('auth')
    if error.code == 408:
        return model_error('timeout')
    if error.code >= 500:
        return model_error('upstream')
    return Fault(502, 'model_unavailable', '上游服务暂时无法完成请求，请稍后重试。')


def incomplete(*, interrupted=False):
    error = TemporaryModelError if interrupted else Fault
    return error(502, 'model_stream_incomplete', '模型回复中断，请重试。')


_CLOSING_PUNCT = frozenset('，。！？；：、,.!?;:）)】」』”’')
_TABLE_DIVIDER = re.compile(r':?-{2,}:?')


class PlainStream:
    """Strip Markdown syntax incrementally so SSE deltas match stored plain text."""

    def __init__(self, emit):
        self._out = emit
        self.line_mode = 'start'
        self.line_buf = ''
        self.marker = ''
        self.raw = ''
        self.count = 0
        self.pipe_buf = ''
        self.link_state = None
        self.link_text = ''
        self.link_url = ''
        self.run_char = ''
        self.run_count = 0
        self.in_italic = False
        self.prev_char = '\n'
        self._newlines = 0
        self._chunk = None

    def _emit(self, text):
        for ch in text:
            if ch == '\n':
                if self._newlines >= 2:
                    continue
                self._newlines += 1
            else:
                self._newlines = 0
            if self._chunk is not None:
                self._chunk.append(ch)
            else:
                self._out(ch)

    def feed(self, text):
        if not text:
            return
        self._chunk = []
        for ch in text:
            self._step(ch)
        piece = ''.join(self._chunk)
        self._chunk = None
        if piece:
            self._out(piece)

    def finish(self):
        self._chunk = []
        mode = self.line_mode
        self.line_mode = 'inline'
        indent = self.line_buf
        self.line_buf = ''
        if mode == 'start':
            if indent:
                self._emit(indent)
        elif mode == 'hash':
            if self.count == 1:
                for ch in indent + '#':
                    self._inline(ch)
        elif mode == 'pipe':
            self._flush_pipe(newline=False)
        elif mode == 'marker':
            if not (
                (self.marker in ('-', '*', '_') and len(self.raw) >= 3)
                or (self.marker in ('*', '_') and len(self.raw) == 2)
                or (self.marker == '*' and len(self.raw) == 1)
            ):
                for ch in indent + self.raw:
                    self._inline(ch)
        if self.link_state == 'text':
            pending = '[' + self.link_text
        elif self.link_state == 'after_bracket':
            pending = '[' + self.link_text + ']'
        elif self.link_state == 'url':
            pending = '[' + self.link_text + '](' + self.link_url
        else:
            pending = ''
        self.link_state = None
        for ch in pending:
            self._inline_char(ch)
        self._flush_run('')
        piece = ''.join(self._chunk)
        self._chunk = None
        if piece:
            self._out(piece)

    def _flush_pipe(self, *, newline):
        raw = self.pipe_buf
        self.pipe_buf = ''
        cells = [c.strip() for c in raw.strip().strip('|').split('|')]
        non_empty = [c for c in cells if c]
        if non_empty and all(_TABLE_DIVIDER.fullmatch(c) for c in non_empty):
            self.line_mode = 'start'
            return
        if '|' in raw[1:]:
            cleaned = [plain_text(c.lstrip('|').strip()) for c in non_empty]
            line = ' · '.join(c for c in cleaned if c)
            if line:
                self._emit(line)
                if newline:
                    self._emit('\n')
        else:
            for ch in raw:
                self._inline_char(ch)
            if newline:
                self._inline_char('\n')
        self.line_mode = 'start'

    def _enter_inline(self, prefix=''):
        self.line_mode = 'inline'
        self.line_buf = ''
        for ch in prefix:
            self._inline(ch)

    def _step(self, ch):
        mode = self.line_mode
        if mode == 'inline':
            self._inline(ch)
            return
        if mode == 'start':
            if ch in (' ', '\t'):
                self.line_buf += ch
            elif ch == '\n':
                self.line_buf = ''
                self._emit('\n')
            elif ch == '#':
                self.line_mode = 'hash'
                self.count = 1
            elif ch == '>':
                self.line_mode = 'quote'
                self.line_buf = ''
            elif ch == '`':
                self.line_mode = 'tick'
                self.count = 1
            elif ch in ('-', '*', '+', '_'):
                self.line_mode = 'marker'
                self.marker = ch
                self.raw = ch
            elif ch == '|':
                self.line_mode = 'pipe'
                self.pipe_buf = '|'
                self.line_buf = ''
            else:
                self._enter_inline(self.line_buf + ch)
            return
        if mode == 'eat_space':
            if ch in (' ', '\t'):
                return
            if ch == '\n':
                self.line_mode = 'start'
                self.line_buf = ''
                self._emit('\n')
                return
            self._enter_inline(ch)
            return
        if mode == 'hash':
            if ch == '#' and self.count < 6:
                self.count += 1
            elif ch in (' ', '\t'):
                self.line_buf = ''
                self.line_mode = 'eat_space'
            elif ch == '\n':
                self.line_buf = ''
                self.line_mode = 'start'
            elif self.count >= 2:
                self._enter_inline(ch)
            else:
                self._enter_inline(self.line_buf + '#' + ch)
            return
        if mode == 'quote':
            if ch in ('>', ' ', '\t'):
                return
            if ch == '\n':
                self.line_mode = 'start'
                self._emit('\n')
                return
            self._enter_inline(ch)
            return
        if mode == 'tick':
            if ch == '`':
                self.count += 1
                if self.count == 3:
                    self.line_buf = ''
                    self.line_mode = 'fence'
            elif ch == '\n':
                self.line_buf = ''
                self.line_mode = 'start'
                self._emit('\n')
            else:
                self._enter_inline(self.line_buf + ch)
            return
        if mode == 'fence':
            if ch == '\n':
                self.line_mode = 'start'
            return
        if mode == 'pipe':
            if ch == '\n':
                self._flush_pipe(newline=True)
            elif len(self.pipe_buf) < 512:
                self.pipe_buf += ch
            else:
                raw = self.pipe_buf + ch
                self.pipe_buf = ''
                self._enter_inline(raw)
            return
        if mode == 'marker':
            if len(self.raw) == 1 and self.marker in ('-', '*', '+') and ch in (' ', '\t'):
                self.line_buf = ''
                self.line_mode = 'eat_space'
                return
            if ch == self.marker and self.marker in ('-', '*', '_'):
                self.raw += ch
                return
            if ch == '\n':
                indent = self.line_buf
                self.line_buf = ''
                self.line_mode = 'start'
                if self.marker in ('-', '*', '_') and len(self.raw) >= 3:
                    return
                if self.marker == '*' or (self.marker == '_' and len(self.raw) == 2):
                    self._emit('\n')
                    return
                self._emit(indent + self.raw + '\n')
                return
            indent = self.line_buf
            raw = self.raw
            if (self.marker == '*' and len(raw) >= 2) or (self.marker == '_' and len(raw) == 2):
                self._enter_inline(indent + ch)
            elif self.marker == '*' and len(raw) == 1:
                self._enter_inline(indent)
                self._inline('*')
                self._inline(ch)
            else:
                self._enter_inline(indent + raw + ch)

    def _inline(self, ch):
        state = self.link_state
        if state is None:
            if ch == '[':
                self._flush_run('[')
                self.link_state = 'text'
                self.link_text = ''
                return
            self._inline_char(ch)
            return
        if state == 'text':
            if ch == ']':
                self.link_state = 'after_bracket'
            elif ch in ('\n', '[') or len(self.link_text) >= 80:
                buf = '[' + self.link_text
                self.link_state = None
                for c in buf:
                    self._inline_char(c)
                self._inline(ch)
            else:
                self.link_text += ch
            return
        if state == 'after_bracket':
            if ch == '(':
                self.link_state = 'url'
                self.link_url = ''
            else:
                buf = '[' + self.link_text + ']'
                self.link_state = None
                for c in buf:
                    self._inline_char(c)
                self._inline(ch)
            return
        if state == 'url':
            if ch == ')':
                url = self.link_url.strip()
                self.link_state = None
                if url.startswith(('http://', 'https://', 'mailto:')):
                    target = self.link_text if self.link_text.strip() else url
                else:
                    target = '[' + self.link_text + '](' + self.link_url + ')'
                for c in target:
                    self._inline_char(c)
            elif ch in ('\n', ' ', '\t') or len(self.link_url) >= 240:
                buf = '[' + self.link_text + '](' + self.link_url
                self.link_state = None
                for c in buf:
                    self._inline_char(c)
                self._inline(ch)
            else:
                self.link_url += ch

    def _flush_run(self, next_ch):
        if not self.run_count:
            return
        ch, n = self.run_char, self.run_count
        self.run_char = ''
        self.run_count = 0
        if ch == '*':
            if n >= 2:
                return
            if self.prev_char.isdigit() and next_ch.isdigit():
                self.prev_char = '*'
                self._emit('*')
            elif self.in_italic:
                self.in_italic = False
            elif next_ch and not next_ch.isspace() and next_ch not in _CLOSING_PUNCT:
                self.in_italic = True
            elif not (next_ch in ('', '\n') and self.prev_char in _CLOSING_PUNCT):
                self.prev_char = '*'
                self._emit('*')
        elif ch == '_':
            if n != 2 or (self.prev_char.isascii() and self.prev_char.isalnum()
                          and next_ch.isascii() and next_ch.isalnum()):
                self.prev_char = '_'
                self._emit('_' * n)
        elif ch == '~':
            if n == 1:
                self.prev_char = '~'
                self._emit('~')

    def _inline_char(self, ch):
        if self.run_count and ch != self.run_char:
            self._flush_run(ch)
        if ch in ('*', '_', '~'):
            self.run_char = ch
            self.run_count += 1
            return
        if ch == '`':
            return
        if ch == '\n':
            self.in_italic = False
            self.prev_char = '\n'
            self.line_mode = 'start'
            self.line_buf = ''
            self._emit('\n')
            return
        self.prev_char = ch
        self._emit(ch)


def plain_text(text):
    if not isinstance(text, str) or not text:
        return text
    parts = []
    cleaner = PlainStream(parts.append)
    cleaner.feed(text)
    cleaner.finish()
    return ''.join(parts)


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
        raise incomplete(interrupted=True) from None
    raise incomplete(interrupted=True)


# Paid upgrades are shared by both transports. Only a multi-part reading can
# take the slot, and only once in ten answer requests in this service process.
_budget_lock = threading.Lock()
_until_upgrade = 0


_QUANTITY = re.compile(r'\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万]+')
_COST = re.compile(r'预算|[元块钱价费]|(?:花|付).{0,4}(?:多|少|低)')
_OPTIMIZE = re.compile(r'最优|最省(?!时)|最便宜|(?<!不)划算|尽(?:量|可能)[^，,。；]{0,5}[多少](?![说写讲])|'
                       r'能([多少][买分装配拿给花用])就\1|'
                       r'最[多少][^，,。；]{0,5}(?:几|多少)|上限[是为]?多少|求.{0,5}上限|'
                       r'(?:花|付|费用|成本|总价).{0,4}最[少低]')


def _constrained_choice(payload):
    """A live allocation or cost question, a numerical problem and an explicit objective."""
    q = payload.get('question', '')
    revision = re.fullmatch(r'[^，,。？！]{0,6}(?:预算|费用?|容量|总量)[^，,。？！]{1,12}[。？?]?', q)
    if (not (revision or re.search(r'几|多少|哪|怎么|怎样|如何|方案|组合|买法|总价|求|帮我', q))
            or re.search(r'只(?:想)?[算问]|不需要最|翻译|代写|问我|[他她]说|听我说|[“「]|分钟|小时|时间|秒|多少度', q)):
        return False
    # Do not carry the last objective into a new self-contained calculation.
    amounts = sum(n != '一' for n in _QUANTITY.findall(q))
    split = re.search(r'各|分别|[每两几][种类样]|搭配|组合|容量', q)
    if not split and re.search(r'哪[种类样]', q):
        split = amounts or _COST.search(q) or re.search(r'几|多少|数量|分配|配比|配置|[多少]配|怎么配|便宜|划算', q)
    if (split or (amounts < 2 and _COST.search(q))) and not re.search(r'换个?(?:话题|问题)|不用考虑|不算了', q):
        memory = payload.get('memory', {})
        rows = memory.get('current_thread', memory.get('archive', []))
        prior = next((r['content'] for r in reversed(rows) if r['role'] == 'user'
                      and r.get('is_current', 'current_thread' in memory)), '')
        if not re.search(r'问我|[他她]说|[“「]', prior):
            q += '，' + prior
            amounts += sum(n != '一' for n in _QUANTITY.findall(prior))
    if amounts < 3 or not _OPTIMIZE.search(q):
        return False
    return bool(_COST.search(q) or re.search(r'容量|总量|分[给配]', q) and re.search(r'每|各|组合', q))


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
    if payload.get('route') == 'chat' and _constrained_choice(payload):
        return SOL, 'low'
    return 'gpt-6.1-terra', 'none'


_MEDIA = re.compile(
    r'(?:data:image/[^;,\s]+;base64,|base64,|/9j/|iVBORw0KGgo|R0lGOD|UklGR)[a-zA-Z0-9+/]+=*|'
    r'(?:https?://[^\s"\\<>，。！？]*/|/)(?:v1/)?images/[^\s"\\<>，。！？]+|'
    r'https?://[^\s"\\<>，。！？]+\.(?:jpe?g|png|gif|webp|heic)(?:[?#][^\s"\\<>，。！？]*)?', re.I)


def without_media(text):
    return _MEDIA.sub('', text)


def caption_text(text):
    # A pasted link may be an opaque image URL without an extension.
    return re.sub(r'(?:https?://|file:|blob:)[^\s"<>，。！？]+', '', without_media(text), flags=re.I).strip()


def chat_request(system, payload, purpose):
    # Bind optional display facts to the actual writer, not a guess from the
    # question or the routing model. Never copy its prompt or profile here.
    scope = _writer_scope.get()
    if purpose == 'answer' and scope is not None:
        scope['task'] = bool(payload.get('text_task') or payload.get('delivery_language'))
        scope['personal'] = (payload.get('route') == 'personal' and bool(payload.get('saved_profile'))
                             and not payload.get('pair_reading') and not payload.get('chart_limit'))
    if purpose in ('answer', 'summary') and scope and 'spirit' in scope:
        question = '' if scope.get('task') else payload.get('question') or ''
        system = spirit_voice(system, scope['spirit'], question, purpose)
    # Only the trusted photo adapter sets this top-level field. Keep pixels out of text.
    text_only = provider() == 'deepseek'
    if text_only and any(k in payload for k in ('image_jpeg', 'image_jpegs', 'image_url', 'image_id', 'image_ids')):
        raise ImageUnavailable()
    images = payload.get('image_jpeg')
    if images:
        if purpose != 'answer':
            raise ImageUnavailable()
        payload = payload.copy()
        del payload['image_jpeg']
        if isinstance(images, str):
            images = [images]
    content = json.dumps(payload, ensure_ascii=False)
    if text_only:
        # Text memory can also contain a pasted data URI from an earlier caption.
        content = without_media(content)
    if images:
        content = [{'type': 'text', 'text': content}]
        content.extend({'type': 'image_url', 'image_url': {
            'url': 'data:image/jpeg;base64,' + image, 'detail': 'high'}} for image in images)
    messages = [{'role':'system', 'content':system}, {'role':'user', 'content':content}]
    if purpose not in ('routing', 'summary', 'answer'):
        raise ValueError('unknown model request purpose')
    professional = payload.get('route') in ('theory', 'personal') and not payload.get('chart_limit')
    limit = 12288 if professional else 6144
    if text_only:
        data = {'model':'deepseek-flash', 'messages':messages}
        if purpose == 'summary':
            return dict(data, thinking={'type':'disabled'}, temperature=0.2, max_tokens=160)
        if purpose == 'routing':
            return dict(data, thinking={'type':'disabled'}, temperature=0.25, max_tokens=512)
        return dict(data, thinking={'type':'enabled'}, reasoning_effort='high', max_tokens=limit)
    if purpose == 'answer':
        turn = _turn.get()
        if images:
            model, effort = SOL, 'low'
        elif turn and turn.in_writer:
            # A key retry must not spend another reasoning upgrade or change the model.
            if turn.writer_choice is None:
                turn.writer_choice = writer(payload)
            model, effort = turn.writer_choice
        else:
            model, effort = writer(payload)
    else:
        model, effort = FAST_MODEL, 'none'
        limit = 384 if purpose == 'summary' else 1024
    return {'model':model, 'reasoning_effort':effort, 'max_completion_tokens':limit,
            'store':False, 'messages':messages}


@retry_before_output
def model_text(system, payload, purpose, on_delta=None):
    key = model_key(purpose)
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
        fault = model_http_error(error, '再试')
        usage_meter.record_issue(call, getattr(fault, 'model_issue', None))
        raise fault from None
    except (OSError, http.client.HTTPException) as error:
        raise model_error('timeout' if isinstance(error, TimeoutError) else 'network') from None

    with response:
        def rejected(issue, reason=None):
            usage_meter.record_issue(call, issue, reason)
            fault = incomplete()
            fault.model_issue = issue
            return fault

        if response.headers.get_content_type() != 'text/event-stream':
            if response.headers.get_content_type() == 'application/json':
                with suppress(ValueError, OSError, http.client.HTTPException):
                    packet = json.loads(response.read(65536))
                    if isinstance(packet, dict):
                        usage_meter.record_usage(call, packet.get('usage'))
                    if check_model_error(packet) == 'refusal':
                        raise rejected('refusal')
            raise rejected('invalid_format')
        chunks = []
        trailing = ''
        chars = 0
        finish = None

        # Trim the overall reply while preserving all interior whitespace. This makes
        # concatenated display deltas identical to the text eventually stored.
        def publish(piece):
            nonlocal trailing
            piece = trailing + piece
            if not chunks:
                piece = piece.lstrip()
            visible = piece.rstrip()
            trailing = piece[len(visible):]
            if visible:
                chunks.append(visible)
                if on_delta is not None:
                    if (_writer_scope.get() or {}).get('standalone'):
                        visible_text()
                    on_delta(visible)

        cleaner = PlainStream(publish)
        issue = None
        try:
            for event in _events(response, deadline):
                if event == '[DONE]':
                    if not issue and finish == 'stop':
                        cleaner.finish()
                        if chunks:
                            return ''.join(chunks)
                    break
                try:
                    packet = json.loads(event)
                    # After rejection only a stronger safety signal can change the outcome.
                    if check_model_error(packet, allow_retry=issue is None) == 'refusal':
                        issue = 'refusal'
                    choices = packet.get('choices')
                    if not choices and ('usage' in packet or issue):
                        usage_meter.record_usage(call, packet.get('usage'))
                        continue
                    choice = choices[0]
                    if finish is not None:
                        issue = issue or 'invalid_format'
                    if finish is None or choice.get('finish_reason') == 'content_filter':
                        finish = choice.get('finish_reason')
                    if finish is not None or issue:
                        usage_meter.record_usage(call, packet.get('usage'))
                    if finish == 'length' and issue != 'refusal':
                        issue = 'truncated'
                    # Drain trailing usage and stop frames without emitting rejected content.
                    if issue:
                        continue
                    text = choice['delta'].get('content')
                    if text is None:
                        text = ''
                    if not isinstance(text, str) or finish not in (None, 'stop'):
                        issue = 'invalid_format'
                        continue
                except (IndexError, KeyError, AttributeError, TypeError, ValueError):
                    issue = issue or 'invalid_format'
                    break
                chars += len(text)
                if chars > 65536:
                    issue = 'truncated'
                    break
                cleaner.feed(text)
        except Fault as error:
            if not issue or error.code != 'model_stream_incomplete':
                raise
        raise rejected(issue or 'invalid_format', finish)
