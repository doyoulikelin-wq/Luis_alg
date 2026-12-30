"""Collect provider-reported usage for the model calls within one chat attempt."""
from contextlib import contextmanager
from contextvars import ContextVar

_current = ContextVar('guigui_usage', default=None)
_FIELDS = ('prompt_tokens', 'completion_tokens', 'total_tokens')


class UsageMeter:
    def __init__(self):
        self.calls = []

    def summary(self):
        calls = [dict(call) for call in self.calls]
        for call in calls:
            if call['total_tokens'] is None and call['prompt_tokens'] is not None and call['completion_tokens'] is not None:
                call['total_tokens'] = call['prompt_tokens'] + call['completion_tokens']
        reported = sum(any(call[field] is not None for field in _FIELDS) for call in calls)
        totals = [call['total_tokens'] for call in calls if call['total_tokens'] is not None]
        if not calls:
            status = 'no_calls'
        elif len(totals) == len(calls):
            status = 'complete'
        else:
            status = 'partial' if reported else 'unknown'

        # A missing provider response makes its share of the total unknown.
        summary = {
            'status': status, 'call_count': len(calls), 'reported_calls': reported,
            'known_total_tokens': sum(totals) if totals or not calls else None,
            'calls': calls,
        }
        for field in _FIELDS:
            values = [call[field] for call in calls]
            summary[field] = sum(values) if None not in values else None
        return summary


@contextmanager
def capture_usage():
    meter = UsageMeter()
    marker = _current.set(meter)
    try:
        yield meter
    finally:
        _current.reset(marker)


def start_call(purpose, model, effort=None):
    meter = _current.get()
    if meter is None:
        return None
    call = {'purpose': purpose, 'model': model, **dict.fromkeys(_FIELDS)}
    if effort:
        call['reasoning_effort'] = effort
    meter.calls.append(call)
    return call


def record_usage(call, usage):
    if call is None or not isinstance(usage, dict):
        return
    # Stream finish and usage-only packets can describe the same call.
    # Replace its counters in place so repeated totals are counted only once.
    for field in _FIELDS:
        value = usage.get(field)
        if type(value) is int and value >= 0:
            call[field] = value
    # These are subsets of the reported totals, never additional tokens.
    for group, fields in (('prompt_tokens_details', ('cached_tokens', 'cache_write_tokens')),
                          ('completion_tokens_details', ('reasoning_tokens',))):
        details = usage.get(group)
        if isinstance(details, dict):
            for field in fields:
                value = details.get(field)
                if type(value) is int and value >= 0:
                    call[field] = value


def record_issue(call, issue, finish_reason=None):
    """Keep only known diagnostic labels. Never store upstream text."""
    if call is None:
        return
    if issue in ('invalid_format', 'invalid_tool_call', 'truncated', 'refusal'):
        call['issue'] = issue
    if finish_reason in ('stop', 'tool_calls', 'content_filter', 'length', 'function_call',
                         'insufficient_system_resource'):
        call['finish_reason'] = finish_reason


def last_call():
    meter = _current.get()
    return meter.calls[-1] if meter and meter.calls else None
