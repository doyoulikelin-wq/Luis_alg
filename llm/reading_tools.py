"""A routing choice only. The existing App reader checks consent and resolves facts."""
import json

import streaming
from advisory_routing import _READING_FOCUSES


_NAME = 'request_reading'
_ACTIONS = ('new', 'continue', 'apply', 'verify')
_FIELDS = {
    'reading_action': {
        'type': 'string', 'enum': list(_ACTIONS),
        'description': 'new 新解读，continue 追问同一解读，apply 仅限用户明确要求把先前建议落实为具体做法，verify 核实依据或疑似错误。核实前不认定前答有误。',
    },
    'reading_focus': {
        'type': 'array', 'maxItems': len(_READING_FOCUSES),
        'items': {'type': 'string', 'enum': sorted(_READING_FOCUSES)},
        'description': '按本轮问题选择所需层次。省略焦点的追问可传 []，由服务端核对上文。泛问近来运程可选 luck 和 year，具体某天的工作运选 day。',
    },
}


def offer(request):
    # Only OpenAI App requests have a turn. A photo classifier also uses routing.
    turn = streaming._turn.get()
    if turn is None or turn.photo or turn.switched:
        return
    request.update(tool_choice='auto', parallel_tool_calls=False, tools=[{
        'type': 'function',
        'function': {
            'name': _NAME, 'strict': True,
            'description': '请求服务端只读核实本人解读所需依据。单纯报进展或抱怨时不调用。只选动作和焦点，不填写档案、结论或计算结果。',
            'parameters': {'type': 'object', 'properties': _FIELDS,
                           'required': list(_FIELDS), 'additionalProperties': False},
        },
    }])


def route(message):
    calls = message['tool_calls']
    if (not isinstance(calls, list) or len(calls) != 1 or message.get('content') not in (None, '')
            or message.get('refusal')):
        raise ValueError('expected a single routing call')
    call = calls[0]
    if call['type'] != 'function' or call['function']['name'] != _NAME:
        raise ValueError('unknown routing tool')
    args = json.loads(call['function']['arguments'])
    if not isinstance(args, dict) or args.keys() != _FIELDS.keys() or args['reading_action'] not in _ACTIONS:
        raise ValueError('invalid reading arguments')
    focus = args['reading_focus']
    if (not isinstance(focus, list) or len(focus) > len(_READING_FOCUSES)
            or not all(isinstance(item, str) and item in _READING_FOCUSES for item in focus)):
        raise ValueError('invalid reading focus')
    return dict(route='personal', chart_request='self', reading_action=args['reading_action'],
                reading_focus=list(dict.fromkeys(focus)))
