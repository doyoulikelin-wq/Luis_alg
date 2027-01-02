"""The model selects an operation. Only the App reader resolves personal facts."""
import json
import re
from datetime import datetime, time
from zoneinfo import ZoneInfo

import luck_periods
import streaming
from advisory_profile import birth_notice, missing_birth_fields
from advisory_routing import _AGES, _BIRTH_YEAR_REPLY, _READING_FOCUSES, _SCOPES, single_luck_request


_NAME = 'request_reading'
_ACTIONS = ('new', 'continue', 'apply', 'verify', 'schedule')
_ROUTES = ['chat', 'personal', 'profile', 'theory', 'feng_shui']
_PHOTO_ROUTES = ['image', 'feng_shui']
_ACCOUNT_CONTEXT = ['normal', 'guest', 'relay', 'withhold', 'unclear']
_SUBJECTS = ['self', 'other', 'text_task', 'none']
_FIELDS = {
    'reading_action': {
        'type': 'string', 'enum': list(_ACTIONS),
        'description': 'new 新解读，continue 追问同一解读，apply 把建议落实为具体做法，verify 核实依据或疑似错误，schedule 按年龄或年份列出本人各步大运。核实前不认定前答有误。',
    },
    'reading_focus': {
        'type': 'array', 'maxItems': len(_READING_FOCUSES),
        'items': {'type': 'string', 'enum': sorted(_READING_FOCUSES)},
        'description': '按本轮问题选择所需层次。省略焦点的追问可传 []，由服务端核对上文。泛问近来运程可选 luck 和 year，具体某天的工作运选 day。',
    },
}


def available():
    # Only OpenAI App requests have a turn. A photo classifier also uses routing.
    turn = streaming._turn.get()
    return turn is not None and not turn.photo and not turn.switched


def offer(request):
    request.update(tool_choice='auto', parallel_tool_calls=False, tools=[{
        'type': 'function',
        'function': {
            'name': _NAME, 'strict': True,
            'description': '请求服务端只读核实本人解读所需依据。生活事件中问本人气运、时机或接着上文求命理解读也可调用。仅报进展、补充症状或只求现实帮助不调用。只选动作和焦点，不填写档案、结论或计算结果。',
            'parameters': {'type': 'object', 'properties': _FIELDS,
                           'required': list(_FIELDS), 'additionalProperties': False},
        },
    }])


def recovery_format(*, photo, reading, daily):
    """Constrain the repair attempt without asking the model to call a tool again."""
    if photo:
        fields = {'route': {'type': 'string', 'enum': _PHOTO_ROUTES}}
    else:
        strings = {'type': 'array', 'items': {'type': 'string'}}
        optional = {'type': ['string', 'null']}
        boolean = {'type': 'boolean'}
        fields = {
            'route': {'type': 'string', 'enum': _ROUTES},
            'chart_request': {'type': 'string', 'enum': _SUBJECTS},
            'account_context': {'type': 'string', 'enum': _ACCOUNT_CONTEXT},
            'reading_focus': _FIELDS['reading_focus'],
            'reading_scope': {'type': 'string', 'enum': ['none', *sorted(_SCOPES)]},
            'period_reference': {'type': 'string', 'enum': ['active', 'different']},
            'result_followup': {'type': 'string', 'enum': ['none', 'meaning', 'basis']},
            'fields': strings, 'ids': strings, 'memory_terms': strings, 'knowledge_terms': strings,
            'unavailable_periods': strings, 'delivery_language': optional, 'shape_topic': optional,
            'meal_for': {'type': ['string', 'null'], 'enum': ['self', 'other', 'recall', 'skip', None]},
            'setup_requested': boolean, 'checks_flow_day': boolean, 'consult_classics': boolean,
        }
        if reading:
            fields['reading_action'] = {'type': ['string', 'null'], 'enum': [*_ACTIONS, None]}
        if daily:
            fields['asks_daily_fortune'] = boolean
    return {'type': 'json_schema', 'json_schema': {
        'name': 'classify_request', 'strict': True, 'schema': {
            'type': 'object', 'properties': fields, 'required': list(fields), 'additionalProperties': False,
        },
    }}


def validate_route(result, *, photo, reading):
    if result.get('route') not in (_PHOTO_ROUTES if photo else _ROUTES):
        raise ValueError('invalid route')
    # A malformed owner must never fall through to the account holder's chart.
    if 'chart_request' in result and result['chart_request'] not in _SUBJECTS:
        raise ValueError('invalid chart subject')
    if result.get('account_context', 'normal') not in _ACCOUNT_CONTEXT:
        raise ValueError('invalid account context')
    if 'reading_scope' in result and result['reading_scope'] not in ('none', *_SCOPES):
        raise ValueError('invalid reading scope')
    if 'reading_focus' in result:
        _check_focus(result['reading_focus'])
    action = result.get('reading_action')
    if action is not None:
        if (not reading or result['route'] != 'personal' or result.get('chart_request') != 'self'
                or action not in _ACTIONS or 'reading_focus' not in result):
            raise ValueError('unexpected reading action')


def _check_focus(focus):
    if (not isinstance(focus, list) or len(focus) > len(_READING_FOCUSES)
            or not all(isinstance(item, str) and item in _READING_FOCUSES for item in focus)):
        raise ValueError('invalid reading arguments')


def route(message):
    # Only the validated call is authoritative. Never publish its accompanying prose.
    calls = message['tool_calls']
    if (not isinstance(calls, list) or len(calls) != 1
            or (message.get('content') is not None and not isinstance(message['content'], str))
            or message.get('refusal')):
        raise ValueError('expected a single routing call')
    call = calls[0]
    if call['type'] != 'function' or call['function']['name'] != _NAME:
        raise ValueError('unknown routing tool')
    args = json.loads(call['function']['arguments'])
    if not isinstance(args, dict) or args.keys() != _FIELDS.keys() or args['reading_action'] not in _ACTIONS:
        raise ValueError('invalid reading arguments')
    focus = args['reading_focus']
    _check_focus(focus)
    return dict(route='personal', chart_request='self', reading_action=args['reading_action'],
                reading_focus=list(dict.fromkeys(focus)))


_STATUS = re.compile(
    r'(?:你|系统|这里|这边).{0,10}(?:有|存|保存|看得到|看到|看不到|查到|查不到|知道|记得|读取)了?我'
    r'的?(?:出生|生辰|八字|个人)?(?:信息|资料|档案|生辰|八字)(?:吗|嘛|么|呀|啊|吧|呢|了|[，,。！？?!]|$)'
    r'|我(?:不是|已经|明明|早就){0,2}(?:填|存|保存|录入)[过好了]*(?:我的?)?(?:生辰|出生资料)'
    r'|我的?(?:生辰资料|八字|出生信息|档案).{0,5}你.{0,8}(?:有|存了|保存了|看得到)[了吗嘛么啊呀？?。]*$')


def _age_value(value):
    # The range matcher admits decimal ages and Chinese numerals through 百.
    if value.isdecimal():
        return int(value)
    if value.endswith('百'):
        return 100
    units = '零一二三四五六七八九'
    tens, sep, ones = value.replace('两', '二').partition('十')
    if not sep:
        return units.index(tens)
    return 10 * units.index(tens or '一') + units.index(ones or '零')


def _claimed_year(text, nearby):
    # Only the user's latest first-person correction matters. Never infer
    # a date from a previous answer or silently update the account.
    import dao_context
    import memory_events
    for question in [text, *(r['content'] for r in reversed(nearby) if r['role'] == 'user')]:
        if (dao_context._STOP.search(question) or dao_context._refused_source(question)
                or re.search(r'沿用|按原来|按档案|以档案为准|按已保存', question)):
            break
        if re.search(r'翻译|转述|假设|[“「"]', question):
            continue
        if match := _BIRTH_YEAR_REPLY.search(question):
            lead = question[:match.start()]
            if memory_events._THIRD.search(lead) and re.search(r'说|原话|复述|代问', lead):
                continue
            return match[1] or match[2]
    return None


def lookup(question, routes, prior, profile, clock, nearby):
    """Run a checked local operation after the App's owner and task gates."""
    text = re.sub(r'\s+', '', question)
    luck = bool(prior and 'luck' in prior['focus'])
    status = _STATUS.search(text) and (prior or re.search(r'生辰|出生|八字|档案', text)
                                       or any(re.search(r'大运|起运|出生|生辰', row['content'])
                                              for row in nearby[-6:] if row['role'] == 'user'))
    year = _BIRTH_YEAR_REPLY.fullmatch(text) if luck else None
    age_text = re.sub(r'^(?:我|本人)(?:今年|现在|已经)[^，,。]{1,8}岁了?[，,。]', '', text)
    # Column labels and questions about the starting age are not age bounds.
    # Keep approximate spans and incomplete numeric ranges for clarification.
    age_text = re.sub(r'(?<![到至~～—–0-9零一二两三四五六七八九十百几多-])(?:[周实]岁|(?:几|多少)周?岁(?!到|至))'
                      r'|(?:别|不要|不)(?:按|用)虚岁', '', age_text)
    ages = _AGES.search(age_text)
    schedule = routes.get('reading_action') == 'schedule'
    # A passing reference to a table, an age or a calendar year is not a
    # request for the account's lifetime timeline.
    owner = luck or re.search(r'我的?|本人|自己', text)
    listing = re.search(r'排|列|整理|梳理|汇总|总结|按年|各步|每一?步|完整|一生|全部|大运(?:年?表|列表|时间表)', text)
    # Repeating the previous tool call alone must not reproduce the previous table.
    table = (owner and listing and ('大运' in text or (luck and (schedule or ages)))
             and (schedule or ages or '表' in text or re.search(r'各步|每一?步|完整|一生|全部', text))
             and not re.search(r'[12]\d{3}年?(?:到|至|[-~～—–])[12]\d{3}年', text))
    single = single_luck_request(text, routes)
    if not (table or status or year or (single and profile)):
        return None
    if re.search(r'只讲|只解释|假如|假设|举例|翻译|转述|只要概念|不(?:要|用|想|必)(?:再)?(?:给我)?(?:看|列|排|算)|[“「"]', text):
        return None
    missing = missing_birth_fields(profile)
    if missing:
        return birth_notice(missing), False
    claimed = _claimed_year(text, nearby)
    if claimed and not str(luck_periods.birth_date(profile).year).endswith(claimed):
        return '你说的年份和档案里的公历出生年份不同。你想沿用原资料，还是先在设置里更正？', False
    if single:
        return None  # The ordinary reading path verifies the observation and its transition.
    if year:
        return '对，和你档案里的出生年份一致。', False
    confirmed = '你的生辰资料已经存好了，不用再填。'
    if not (table or luck):
        return confirmed, False
    if table:
        lo, hi = 0, 100
        if '岁' in age_text:
            if not ages or '岁' in age_text[:ages.start()] + age_text[ages.end():]:
                return '你想从几岁排到几岁？', False
            start, end, side = ages.groups()
            lo = _age_value(start)
            if end:
                hi = _age_value(end)
            elif side in ('之前', '以前'):
                lo, hi = 0, lo - 1
            elif not side:
                hi = lo
        elif re.search(r'(?:未来|接下来)的?大运', text):
            # Clip at the last completed birthday, not today's instant: the
            # current age can include two different ten-year periods.
            local = clock.astimezone(ZoneInfo(profile['birth_timezone']))
            birth = datetime.combine(luck_periods.birth_date(profile),
                                     time(profile['hour'], profile['minute'], tzinfo=local.tzinfo))
            years = local.year - birth.year
            lo = years - int(local < luck_periods.shift_months(birth, years * 12))
        if hi < lo:
            return '起始年龄比结束年龄大了。你想从几岁排到几岁？', False
        result = luck_periods.luck_schedule(profile, clock, lo, hi)
        if result:
            return luck_periods.render_luck_schedule(result), True
    else:
        result = luck_periods.timeline(profile, clock)
        if result:
            at = datetime.fromisoformat(result['first_starts_at'])
            return confirmed + f'我核对了，你从公历{at.year}年{at.month}月{at.day}日 {at:%H:%M} 起运，按出生地时间算。', True
    return '生辰资料已经保存，这次没能核准交运时间，先不按旧回答往前倒推。', False
