"""Server-owned GPT credentials, in priority order, with a text-only last resort."""
import os
from collections import deque
from pathlib import Path
import threading
import time
import uuid

from storage import Fault, stamp


_LOCK = threading.Lock()
_HEALTH = {}
_EVENTS = deque(maxlen=50)
# Wait before offering a failed credential to a subsequent real request.
_FAILURES = {
    'auth': ('密钥认证失败', 900),
    'quota': ('额度不足', 600),
    'rate_limit': ('请求受限（429）', 60),
    'timeout': ('等待模型超时', 30),
    'network': ('无法连接模型服务', 30),
    'upstream': ('上游服务异常', 30),
    'unavailable': ('模型暂时无法使用', 30),
    'missing': ('未读到密钥文件', 0),
}


def enabled():
    return os.getenv('GUIGUI_MODEL_POOL') == '1'


def _name(key_id):
    return 'DeepSeek' if key_id == 'deepseek' else 'GPT ' + key_id.split('-')[1]


def _files():
    first = os.getenv('GUIGUI_OPENAI_KEY', '/etc/example-app/openai.key')
    extra = os.getenv('GUIGUI_OPENAI_BACKUPS', '').split(os.pathsep) if enabled() else []
    if enabled() or os.getenv('GUIGUI_MODEL_PROVIDER') == 'openai':
        for index, path in enumerate(dict.fromkeys(filter(None, [first, *extra])), 1):
            yield f'gpt-{index}', 'openai', Path(path)
    fallback = Path(os.getenv('GUIGUI_MODEL_KEY', '/etc/example-app/provider.key'))
    if enabled() or fallback.is_file() or os.getenv('GUIGUI_MODEL_PROVIDER') != 'openai':
        yield 'deepseek', 'deepseek', fallback


def _credentials():
    seen = set()
    for key_id, provider, path in _files():
        try:
            secret = path.read_text('ascii').strip()
        except (OSError, UnicodeError):
            secret = ''
        if secret and secret in seen:
            continue
        if secret:
            seen.add(secret)
            if not secret.isprintable() or ' ' in secret:
                secret = ''
        yield key_id, provider, path.name, secret


def candidates():
    """Snapshot the order for one turn. Only real upstream calls update health."""
    rows = list(_credentials())
    with _LOCK:
        now = time.time()
        return [(i, p, key) for i, p, _, key in rows if key and (
            p == 'deepseek' or _HEALTH.get(i, {}).get('retry', 0) <= now)]


def _record(key_id, kind, message, now):
    _EVENTS.appendleft(dict(id=uuid.uuid4().hex, key_id=key_id, name=_name(key_id),
                            at=stamp(now), kind=kind, message=message))


def failure(key_id, code):
    message, seconds = _FAILURES.get(code, _FAILURES['unavailable'])
    with _LOCK:
        now = time.time()
        state = _HEALTH.setdefault(key_id, {})
        if state.get('error') != message or state.get('retry', 0) <= now:
            _record(key_id, 'failure', message, now)
        state.update(error=message, failed_at=stamp(now), retry=now + seconds)


def success(key_id):
    with _LOCK:
        now = time.time()
        state = _HEALTH.setdefault(key_id, {})
        # A concurrent request started before another one triggered a cooldown.
        if key_id != 'deepseek' and state.get('retry', 0) > now:
            return
        if state.pop('error', None):
            _record(key_id, 'recovery', '已恢复正常', now)
        state.pop('retry', None)
        state['success_at'] = stamp(now)


def snapshot():
    import streaming
    keys = []
    counts = dict(active=0, standby=0, failed=0)
    rows = list(_credentials())
    with _LOCK:
        for key_id, provider, source, secret in rows:
            state = _HEALTH.get(key_id, {})
            error = state.get('error') if secret else _FAILURES['missing'][0]
            status = 'failed' if error else ('standby' if counts['active'] else 'active')
            counts[status] += 1
            models = ([streaming.FAST_MODEL, 'gpt-6.1-terra', streaming.SOL]
                      if provider == 'openai' else ['deepseek-flash'])
            keys.append(dict(id=key_id, provider=provider, name=_name(key_id), source=source,
                             suffix=secret[-4:] if len(secret) > 4 else '', status=status, error=error,
                             models=models, failed_at=state.get('failed_at'), success_at=state.get('success_at'),
                             retry_at=stamp(state['retry']) if state.get('retry') and secret else None))
        return dict(**counts, updated_at=stamp(), keys=keys, events=list(_EVENTS))


def reveal(key_id):
    # Only choose an existing configured slot, never interpret a request value as a path.
    for current, _, _, secret in _credentials():
        if current == key_id and secret:
            return {'key': secret}
    raise Fault(404, 'missing_model_key', '该线路未配置密钥。')
