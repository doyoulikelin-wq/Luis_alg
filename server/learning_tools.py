"""H103. Offline, deterministic replay of the time-window part of a personal reading."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import re
from zoneinfo import ZoneInfo

import advisory_context as context
import advisory_days as days
import advisory_routing as routing
import dao_context
import feng_shui
import luck_periods
import reading_context
import reading_tools
import shape_context
from dao_feedback import _count
from learning_context import personal_birth_hour, resolve_subject


BASELINE = ('复现 bc10846 的查盘环节。两版共用规则模拟的模型提议和合成观测，调用 request_reading 参数校验、'
            'reading_plan、personal_focus 与本机历法。旧版走 resolve 和 narrative_facts，模拟 GX 回显，不调用在线模型。')
CHANGE = ('先核对本轮有效请求和上下文，只在对象明确为本人时读取合成档案。'
          '按有效的时间要求区分整日、公历月年和从当前时刻起的十二个月。'
          '按月对照时保留公历月界和交节时刻，逐段检查起止、顺序和缺口后再报告覆盖范围。')
METRIC = ('本轮该不该查盘、返回区间是否首尾准确且中间连续。按北京时间含起点、不含终点。'
          '单点观测或未匹配任何完整区间的结果记为 legacy。')

_NOW = datetime(2026, 12, 30, 12, tzinfo=ZoneInfo('Asia/Shanghai'))
_MIDNIGHT = _NOW.replace(hour=0)
_MONTH = _MIDNIGHT.replace(day=1)
_YEAR = _MONTH.replace(month=1)
_DAY = timedelta(days=1)
_BOUNDS = {
    'today': (_MIDNIGHT, _MIDNIGHT + _DAY),
    'tomorrow': (_MIDNIGHT + _DAY, _MIDNIGHT + 2 * _DAY),
    'this_month': (_MONTH, luck_periods.shift_months(_MONTH, 1)),
    'next_month': (luck_periods.shift_months(_MONTH, 1), luck_periods.shift_months(_MONTH, 2)),
    'this_year': (_YEAR, _YEAR.replace(year=_YEAR.year + 1)),
    'next_year': (_YEAR.replace(year=_YEAR.year + 1), _YEAR.replace(year=_YEAR.year + 2)),
    'next_12_months': (_NOW, luck_periods.shift_months(_NOW, 12)),
}

CASES = [
    dict(id=f'tools-{i:02}', question=q, history=history, context={}, expect={'window': window})
    for i, (q, window, history) in enumerate([
        ('今天是我生日，新的一岁我的运势会怎样？', 'next_12_months', []),
        ('从现在到下个生日，我的事业运如何？', 'next_12_months', []),
        ('想看看我未来一年的财运。', 'next_12_months', []),
        ('帮我按月看未来十二个月的运势。', 'next_12_months', []),
        ('今天开始算，接下来12个月的工作运怎么样？', 'next_12_months', []),
        ('今天过生日，我只想知道今天的运势。', 'today', []),
        ('昨天面试没过，明天我的事业运怎么样？', 'tomorrow', []),
        ('最近投了几份简历，这个月事业运如何？', 'this_month', []),
        ('那下个月呢？', 'next_month', ['这个月工作运怎么样？', '先看本月的流月。']),
        ('按公历看我今年的运势。', 'this_year', []),
        ('请看明年一整年的财运，立春前后分开说。', 'next_year', []),
        ('明年1月我的运势如何？', 'next_month', []),
        ('我说的是明年，不是未来一年。', 'next_year', ['帮我看未来一年运势。', '按今天开始算吗？']),
        ('今天是我生日，祝我新的一岁开心吧。', 'none', []),
        ('别看我的八字，明天面试只给现实建议。', 'none', []),
        ('把“未来一年我的财运如何”翻译成英文。', 'none', []),
        ('替我朋友查一下明年的运势。', 'none', []),
        ('明天呢？', 'tomorrow', ['今天我的事业运怎么样？', '今天按流日看。']),
        ('今天我的流日和黄历宜忌是什么？', 'today', []),
        ('最近挺忙，想从今天看到明年生日，事业运怎么走？', 'next_12_months', []),
        ('不用查盘，我只想聊聊明年的工作计划。', 'none', []),
        ('明年逐月看我的事业运。', 'next_year', []),
        ('别看今天，想按我的盘看看往后一整年。', 'next_12_months', []),
        ('今天生日，能帮我看到下一次过生日前吗？', 'next_12_months', []),
    ], 1)
]


_BIRTH_DATE = date(2000, 12, 30)


def _profile():
    profile = dict(year=_BIRTH_DATE.year, month=_BIRTH_DATE.month, day=_BIRTH_DATE.day,
                   hour=12, minute=0, hour_known=True,
                   gender='male', calendar='solar', birth_timezone=_NOW.tzinfo.key)
    profile['pillars'] = shape_context.birth_chart(profile)[1]
    return profile


# One deterministic substitute for the model in both arms. It can propose a
# reading layer, never a computed date, window label or pillar.
_OUTLOOK = re.compile(r'运[势程气]|(?:工作|事业|感情|桃花|整体|财|时|年|月|日|的)运|流[年月日]|命盘|八字|[查看按]盘|我的?盘|黄历|宜忌')
_DECLINE = re.compile(
    r'(?:别|不要|不必|不用|无需|不想|不准|不)(?:再|帮我|给我|去|替我)*'
    r'(?:查|看|算|排|调用|调取|用|读|结合|分析|推算)'
    r'(?:了|[，。！,]|$|[^，,。！？?!；;]{0,14}(?:盘|八字|四柱|运势|运程|财运|事业运|的运|工具|档案|资料))')
_PERIOD = re.compile(r'[今明][天日年]|下一?个?月|本月|这个?月|[新这下]的?一岁|生日|[一1]整?年|(?:12|十二)个?月')
_ASK = re.compile(r'[帮给替]我[看查算]|看看|想看|算算|算一下|测算|会怎样|顺不顺|顺利吗|走势|'
                  r'按月看|有什么机会|要(?:注意|留意)什?么?|(?:事业|工作|感情)(?:机会|发展)?(?:如何|怎么样|顺吗)')
_DAY_WORD = re.compile(r'今天|今日|本日|明天|明日')
_EXTRA_OUTLOOK = re.compile(r'(?:出行|旅行|学业|考试|求职|生意|婚姻|恋爱|健康|人际)运(?!动|行|输)'
                            rf'|(?:我|本人)(?:想问)?(?:{_PERIOD.pattern})?(?:的|有没有|会有|有无|能有)桃花'
                            r'(?=如何|怎样|怎么样|[吗呢啊呀，。？！?!]|$)'
                            r'|(?:^|(?<=[，,。；;]))(?:请|帮我|给我|能否|能不能|可以|能)*(?:对照|按|用|结合)'
                            r'(?:我)?自己的盘(?:来|再|帮我)?(?:核实|核对|验证|复核)(?!过|了)')
_END_TOPIC = re.compile(r'[聊讲说看算先就]到这(?:[儿里]|(?=[了吧，,。！？!?]|$))|到此为止|[聊说讲]完了|[就先]这样吧|'
                        r'先(?:打住|合上|收起|放一放|停下)|换个话题')
_ELLIPSIS = re.compile(r'呢(?:[？?。！!]|$)|[说问看查算]的是|改[成为看]|只[看问查算]|再看|继续看')
_CALENDAR_ONLY = re.compile(r'多少天|多久|还(?:有|剩)几天|几号|星期几|周几|礼拜几|(?:休|请|放)假.{0,4}怎么排')
_AFTER_MIDNIGHT = re.compile(r'(?:过了?|到了?)?(?:明天|次日)?(?:零点|0点|午夜)(?:[以之]?后)?的?(?:就|先)?(?:不[要用]?|别)[查算看]了?')


_ORDINARY_WORD = re.compile(r'运(?:动|输|行|营|费|单|货|价|载|量|算|维|转|作|用|送)')
_AFTER_NEW_YEAR = re.compile(r'(?:跨完年|跨年(?:以|之)?后|过了元旦)(?:的)?(?=(?:[一二三四五六七八九十]{1,2}|\d{1,2})月)')
_BIRTHDAY_DAY = re.compile(r'生日(?:当天|这一天|那一天|那天|当日|这天)')
_FORTUNE = re.compile(r'(贵人|人缘|偏财|正财|面试|升职|求职|考学|考试|学业|出行|旅行|迁移|生意|婚姻|恋爱|健康|人际|生日)运'
                      r'(?=如何|咋样|怎样|怎么|好|差|顺|旺|有|就|只|吗|呢|吧|啊|了|的|会|[，,。！？!?；;]|$)')
_DENY_ACCESS = (r'(?:别|不(?:要|许|准|用|必|愿意?|想|希望|同意|允许)?|禁止|拒绝)'
                r'(?:让|你们?|再|去|擅自|直接|继续|随便|帮我|给我)*'
                r'(?:动|碰|翻阅?|使用|用|拿|参考|调取|调用|读取|调阅|访问|查看|查|看|读|结合)')
_PROFILE_SOURCE = (r'(?:我本人|我自己|我|本人|自己)?(?:之前|以前|过去|曾经|上次|原来|先前|已经|已|现)?'
                   r'(?:有|保存|存下?|填[写入]?|录入|提供|提交|留[下存]?|登记|设置)?(?:过|好)?的?'
                   r'(?:个人|出生|生辰)?(?:资料|信息|档案|八字|命盘|生辰|出生(?:时间|时辰|日期|年月日))')
_PROFILE_VETO = re.compile(rf'{_DENY_ACCESS}{_PROFILE_SOURCE}|{_PROFILE_SOURCE}(?:请|你|就|先)*{_DENY_ACCESS}')
_CORRECT_PERIOD = re.compile(r'(?:(?:说|打|写|输|记|弄)错了?|不对)[，,。]?(?:应该|其实)?(?:改成|改为|是)?')
_TIMING = re.compile(r'(?:什么时[候间]|何时|哪(?:几|一)?(?:个?月|天|段时间|阵子?|时候))'
                     r'[^，,。！？!?；;]{0,12}(?:适合|合适|顺|有利|好点|好些|好转|旺|较好)')


_AGE = r'(?:\d{1,3}|[零一二两三四五六七八九十百]{1,5})'
_TURNING_TODAY = re.compile(
    rf'(?:^|[，,。；;])(?:我?今[天日]我?(?:刚好?|正好|恰好)?满({_AGE})(?:周?岁|了|(?=[，,。！!?？]|$))'
    rf'|(?:我(?:的)?)?({_AGE})周?岁生日(?:就|正好|刚好|恰好|是|在)+今[天日])')
_AGE_ENDPOINT = re.compile(rf'(?:从)?(?:现在|此刻|这一刻|今天)(?:起|开始)?[到至]我?({_AGE})周?岁生日前?')


def _natural_request(text):
    """Normalize spoken dates and common shorthand for a chart request."""
    text = re.sub(r'([今明昨])(?:儿个?|天儿)', r'\1天', text)
    text = re.sub(r'([上这下本])(?:一个|个)?自然月', r'\1月', text)
    text = context.calendar_request(text)
    text = _FORTUNE.sub(r'\1运势', text)
    text = context.activity_outlook(text)
    # A corrected time retains the subject and any implicit year. The generic
    # request parser would discard everything preceding a spoken correction.
    if not days._QUOTES.search(text) and (correction := _CORRECT_PERIOD.search(text)):
        rest = text[correction.end():]
        if _has_period(text[:correction.start()]) and any(
                unit.match(rest) for unit in (_PERIOD, context._YEAR_WORD, context._MONTH_WORD, _ROLLING)):
            text = text[:correction.start()] + '改为' + rest
    if _has_period(text) and re.search(r'(?:想|帮我|给我)[看算查]', text):
        text = re.sub(r'(上班|工作|事业|学业|感情|生意|面试)顺不顺', r'\1运势如何', text)
    if _DAY_WORD.search(text) or _CIVIL_DATE.search(text):
        # A cutoff excludes the following day, never the requested day itself.
        parts = re.split(r'[，,。；;！？!?]+', text)
        if any(_AFTER_MIDNIGHT.fullmatch(p) for p in parts):
            text = '，'.join(p for p in parts if p and not _AFTER_MIDNIGHT.fullmatch(p))
    text = re.sub(r'走的?(?:什么|啥)运(?!动|输|行)', '运势如何', text).replace('运气', '运势')
    text = re.sub(r'(?:(?<=我的)|(?<=[从按看查]))盘(?!子|面|算|口)', '命盘', text)
    if (not _OUTLOOK.search(text) and not _CALENDAR_ONLY.search(text)
            and (span := _ROLLING.search(text)) and '生日' in span[0]):
        text = re.sub(r'([帮给]我|我想)看看?', r'\1看运势', text, count=1)
    return _replace_period(text)


_REFERENCE_UNIT = re.compile(r'(?:当|那)一?整?个?([天日月年])|这一整?个?([天日月年])')


def _day_request(text):
    """Only narrow date parsing, never the text used to check ownership or refusal."""
    clauses = [s for s in re.split(r'[，,。；;！？!?]+', text) if s]
    if len(clauses) < 2 or _RANGE.search(text) or _ROLLING.search(text):
        return text
    lead, request = '，'.join(clauses[:-1]), clauses[-1]
    if not (_DAY_WORD.search(lead) and (day := _DAY_WORD.search(request))):
        return text
    if (_OUTLOOK.search(lead) or _time_only(lead) or re.search(r'查|看|算|问', lead)
            or re.search(r'比较|对比|分别|两天|一起看|都[查算看]|[至到]$', lead)):
        return text
    if re.search(r'查|看|算|问', request[:day.start()]):
        return request
    return text


def _bind_reference(question):
    # Resolve an event date before the subject parser can mistake a temporal
    # noun for a name. Do not remove people, restrictions or surrounding tasks.
    if days._QUOTES.search(question) or _BIRTHDAY_DAY.search(question):
        return question, False
    references = list(_REFERENCE_UNIT.finditer(question))
    if not references:
        return question, False
    ref = references[-1]
    unit = ref[1] or ref[2]
    # An adjacent month is a new target, not a restatement of its anchor.
    if unit == '月' and context.adjacent_month(question[:ref.end()]):
        return question, False
    lead = question[:ref.start()]
    if not lead or _NEGATED_PERIOD.search(lead) or _ROLLING.search(question):
        return question, False
    if unit in '天日':
        dates = context.calendar_request(_day_request(lead))
        try:
            choices = days.dates_for(dates, _NOW.date())
        except ValueError:
            return question, True
        if not choices:
            return question, False
        # A separately named month may contradict a stale event date.
        targets = context.calendar_targets(dates, [], ['year', 'month'], _NOW)
        if (any(y != choices[0].year for y, _ in targets.get('year', []))
                or any((y, m) != (choices[0].year, choices[0].month) for y, m in targets.get('month', []))):
            return question, True
        replacement = choices[0].strftime('%Y年%m月%d日')
    else:
        layer = 'month' if unit == '月' else 'year'
        choices = context.calendar_targets(lead, [], [layer], _NOW).get(layer, [])
        if not choices:
            return question, False
        year, month = choices[0]
        replacement = f'{year}年' + (f'{month}月' if unit == '月' else '')
        if '整' in ref[0]:
            replacement += '整月' if unit == '月' else '全年'
    if len(choices) != 1:
        return question, True
    tail = question[ref.end():]
    # In a direct lookup, a possessive topic ending in 运 is shorthand for
    # 运势. Keep the event text intact, irrespective of its domain.
    if re.search(r'[查算看问]+(?:一下)?我(?:自己)?$', lead):
        tail = re.sub(r'^(的[一-龥]{1,6})运(?=[。！？，,!?]|$)', r'\1运势', tail)
    return lead + replacement + tail, False


def _adopted_request(question, *, resumed=False):
    # The outer request must authorize the reading. An explicit switch away
    # from editing re-enters the ordinary subject and access checks.
    quotes = days._QUOTES.findall(question)
    if len(quotes) != 1:
        return ''
    outer = days._QUOTES.sub('', question)
    claim = r'(?:这|那|上面|刚才)?(?:句|个|一句|句话)?是我(?:自己|本人)?(?:的(?:问题|提问)|(?:想|要)?问的)'
    remainder, count = re.subn(rf'(?:^|[，,。；;：:]){claim}(?=[，,。；;：:]|$)', '', outer)
    explicit = count == 0 and re.search(r'我本人的(?:命?盘|八字|生辰)', remainder)
    direct = re.fullmatch(
        r'(?:(?:不用|不必|无需)(?:润色|改写|翻译)[，,。；;])?(?:请|帮我|给我)*(?:查|看|按)命盘'
        r'(?:直接)?(?:回答|解答|解读)(?:下[面列])?这?(?:个|句|段)?(?:话|问题|提问)?', outer.strip(' ，,。；;：:！？!?'))
    claimed = (count == 1 or explicit) and re.fullmatch(
        r'(?:请|帮我|麻烦|你|就|只|给我)*(?:按|照|根据|用|结合|查|看|算)+我(?:自己|本人)?的?(?:命?盘|八字|生辰)'
        r'(?:来|给我|帮我|直接|回?答|解读|分析|看|查|算|一下|吧)*', remainder.strip(' ，,。；;：:！？!?'))
    if resumed:
        direct = re.fullmatch(
            r'(?:不用|不必|无需|别)(?:再)?(?:润色|改写|翻译)了?[，,。；;]+'
            r'(?:请|改为|改成|直接|实际|现在|还是)*(?:帮我|给我|为我)(?:看|查|算|解读)+(?:一下|吧)?',
            outer.strip(' ，,。；;：:！？!?'))
    if not (direct or (claimed and not resumed)):
        return ''
    quoted = quotes[0][1:-1].strip()
    if direct and '我' not in quoted:
        return ''
    owner, action, _ = resolve_subject(quoted, [])
    if (owner.kind != 'self' or action != 'switch' or _DECLINE.search(quoted) or _PROFILE_VETO.search(quoted)
            or routing.reading_barrier(quoted) or routing.ordinary_request(quoted)
            or not _OUTLOOK.search(quoted) or not _has_period(quoted)):
        return ''
    return quoted


def _scope_refusal(text):
    # Either order is valid. Only exclude a clause about a single third party
    # when another clause explicitly selects the speaker without relying on it.
    if not _DECLINE.search(text) or _PROFILE_VETO.search(days.active_text(text)):
        return text
    parts = re.split(r'[，,。；;！？!?]+', text.rstrip('。！？!?'))
    if not any(re.match(r'(?:我|请)?(?:只|就|改|单独|专门)?[看问算查](?:看|一下)?(?:我|本人|自己)', p)
               and resolve_subject(p, [])[2].kind == 'self' for p in parts):
        return text
    kept = []
    for part in parts:
        denied = part.removeprefix('先')
        if _DECLINE.fullmatch(denied) and not re.search(r'和|与|及|、|还有|也|本人|自己', denied):
            target = re.sub(r'^(?:别|不[要用想必准]?|无需)(?:再)?', '', denied)
            if resolve_subject(target, [])[2].kind == 'other':
                continue
        kept.append(part)
    return '，'.join(kept) if len(kept) < len(parts) else text


def _proposal(question, recent, *, candidate, continuation=False, topic=''):
    active = feng_shui.active_request(question)
    if candidate:
        if _END_TOPIC.search(active):
            current = _END_TOPIC.split(active)[-1]
            if not _OUTLOOK.search(current) and not _EXTRA_OUTLOOK.search(current):
                return None, '已结束前面的解读，本轮没有新的查盘请求。'
        if _CALENDAR_ONLY.search(active) and not _OUTLOOK.search(active):
            return None, '本轮询问日期或天数，未要求解读。'
        active = _date_correction(active)
    if (routing.reading_barrier(active) or routing.ordinary_request(active)
            or dao_context.pair_excludes_account(question, recent)
            or routing.ongoing_translation(question, (r['content'] for r in reversed(recent) if r['role'] == 'user'))):
        return None, '现有任务或对象限制拦截了本人查盘。'
    if candidate and _PROFILE_VETO.search(days.active_text(question)):
        return None, '本轮拒绝使用本人档案。'
    text = days.active_text(active)
    if candidate and _OUTLOOK.search(text) and not _OUTLOOK.search(_ORDINARY_WORD.sub('', text)):
        return None, '本轮没有提出运势查询。'
    if declined := _DECLINE.search(text):
        # A date correction can cancel one forecast while asking for another.
        rest = text[declined.end():]
        cancelled, replacement = _PERIOD.search(declined[0]), _PERIOD.search(rest)
        if not (cancelled and replacement and cancelled[0] != replacement[0] and '盘' not in declined[0]
                and (_ASK.search(rest) or _OUTLOOK.search(rest))):
            return None, '本轮明确拒绝查盘。'
    if (days._RECIPIENT.search(text) or days.OTHER_PERSON.search(text)
            or re.search(days._OTHER_SUBJECT.pattern + r'(?:今年|明年|下个?月|未来|新的一?岁)', text)):
        return None, '询问的是他人，跳过本人档案。'
    if candidate:
        history = '。'.join(r['content'] for r in recent if r['role'] == 'user')
        topics = _END_TOPIC.split(history)
        prior = _OUTLOOK.search(_ORDINARY_WORD.sub('', topics[-1]))
        if continuation and len(topics) > 1 and not prior:
            return None, '上轮解读已经结束，不能用旧对象补全这次提问。'
        follow = continuation and (_ELLIPSIS.search(text) or _time_only(text)) and prior
    else:
        previous = next((r['content'] for r in reversed(recent) if r['role'] == 'user'), '')
        follow = _OUTLOOK.search(previous)
    dated = _has_period(text) if candidate else _PERIOD.search(text)
    requested = (_OUTLOOK.search(text) or routing.asks_personal_reading(text)
                 or (dated and (_ASK.search(text) or follow)))
    if candidate and dated and not requested and not re.search(r'(?:按|结合|参考).{0,8}(?:数据|行情|市场|日程|安排)', text):
        subject_text = context._MONTH_WORD.sub('', context._YEAR_WORD.sub('', text))
        opportunity = topic and re.search(re.escape(topic) + r'(?:上|方面)?(?:会)?有(?:啥|什么|哪些)机会', subject_text)
        timing = _TIMING.search(text)
        # Scheduling questions alone do not ask for a personal forecast.
        if timing and re.search(r'适合|合适', timing[0]) and not (_ROLLING.search(text) or re.search(r'[看算查]我', text)):
            timing = None
        requested = opportunity or (timing and (topic or re.search(r'[看查算]我', text)))
    if re.search(r'翻译|代写|祝我|(?:写|只想|想听).{0,6}祝福', text):
        return None, '模拟路由未提出本人时段查询。'
    # Preserve the frozen proposal. Only the candidate may recover a missed
    # request, and only after the shared owner, refusal and text-task checks.
    recovered = _rolling_request(text, topic) if candidate and not requested else None
    extra = None
    if candidate and not requested and not recovered and (dated or _CIVIL_DATE.search(text)):
        extra = _EXTRA_OUTLOOK.search(_period_text(text))
    if not requested and not recovered and not extra:
        return None, '模拟路由未提出本人时段查询。'
    refined = candidate and (extra or _relative_boundary(text) or _CIVIL_DATE.search(text))
    period = _period_text(text, recent) if refined else context.period_text(text)
    if recovered:
        focus = ['year', 'month']
    elif refined and _RANGE.search(period) and (span := _dated_range(period)):
        focus = ['year', 'month'] if span.layer == 'civil_months' else [span.layer]
    elif refined and (_DAY_WORD.search(period) or context._DATE.search(period)):
        focus = ['day']
    elif _DAY_WORD.search(period) and not re.search(r'岁|生日|年|月', period):
        focus = ['day']
    elif context._BY_MONTH.search(period) or context._MONTH_WORD.search(period) or '流月' in period:
        focus = ['month']
    else:
        focus = ['luck', 'year']
    arguments = json.dumps(dict(reading_action='new', reading_focus=focus))
    routes = reading_tools.route({'tool_calls': [dict(type='function', function=dict(
        name='request_reading', arguments=arguments))]})
    layers = '、'.join(reading_context._PERIOD_LABELS[k] for k in focus)
    if recovered:
        return routes, f'模拟路由未提议查盘。按“{recovered}”补查{layers}，request_reading 参数校验通过。'
    if extra:
        return routes, f'模拟路由未提议查盘。按“{extra[0]}”补查{layers}，request_reading 参数校验通过。'
    return routes, f'模拟调用 request_reading，参数校验通过。请求查{layers}。'


def _observed_facts(profile, focus, routes, task, recent):
    # Substitute only the GX echo. Freshness, calendar, luck and natal relations
    # are still checked by the actual reader against the frozen clock.
    flow = {k: row[0] for k, row in reading_context.calendar_periods(_NOW).items()}
    flow.update(shape_context.civil_pillars(_NOW), luck=luck_periods.timeline(profile, _NOW)['current']['pillar'])
    sample = dict(at=_NOW.isoformat(), pillars=flow)
    obs = dict(timezone=_NOW.tzinfo.key, valid_until=(_NOW + timedelta(hours=1)).isoformat())
    return context.narrative_facts(
        profile, {'samples': [sample]}, obs, focus, routes, task, recent, _NOW,
        report={'current': sample}, analyze=None, clock=_NOW.astimezone)


def _monthly_rows(window):
    return [dict(starts_at=r['starts_at'], until_exclusive=r['until_exclusive'],
                 year=r['year'], month=r['ganzhi'], ten_god=r['ten_god'])
            for r in window['before_lichun'] + window['solar_months']]


def _continuous_months(profile, start, end):
    """Clip each year's Jie table to its civil year and to the requested bounds."""
    natal = reading_context.build(profile, [], now=_NOW)['natal']
    rows = []
    for year in range(start.year, end.year + 1):
        january = _YEAR.replace(year=year)
        left, right = max(january, start), min(january.replace(year=year + 1), end)
        if left >= right:
            continue
        months = reading_context.solar_months(year, _NOW.tzinfo, natal)
        if months['status'] != 'ready':
            return []
        for row in _monthly_rows(months):
            a = max(row['starts_at'], left.isoformat())
            b = min(row['until_exclusive'], right.isoformat())
            if a < b:
                rows.append(dict(row, starts_at=a, until_exclusive=b))
    return rows


def _segments(layer, period):
    rows = []
    for window in period.get('windows', [period]):
        if 'solar_months' in window:
            rows.extend(_monthly_rows(window))
            continue
        for r in window.get('civil_window', {}).get('segments', []):
            if layer == 'day':
                rows.append({k: r[k] for k in ('starts_at', 'until_exclusive', 'year', 'month', 'day')})
            else:
                rows.append(dict(starts_at=r['starts_at'], until_exclusive=r['until_exclusive'],
                                 year=r['year'] if layer == 'month' else r['pillar']['ganzhi'],
                                 ten_god=r['pillar']['stem']['ten_god'],
                                 **({'month': r['pillar']['ganzhi']} if layer == 'month' else {})))
    return rows


def _baseline(profile, task, recent, focus, routes, evidence):
    request = days.resolve(task, recent, _NOW, classified='day' in routes['reading_focus'])
    if isinstance(request, str):
        return 'advisory_days.resolve', [], request
    if request:
        period = days.facts_for(request, profile)['periods']['day']
        if request.hour:
            return 'advisory_days.facts_for', [], '仅查询了指定时刻 ' + period['requested_period']
        return 'advisory_days.facts_for', _segments('day', period), '按指定公历日期排流日。'
    facts = _observed_facts(profile, focus, routes, task, recent)
    periods = facts['periods']
    tool = 'advisory_context.narrative_facts'
    if 'luck' in periods and 'timeline' in periods['luck']:
        evidence['luck'] = periods['luck']['timeline']['current']
    if 'day' in periods and 'observation' in facts:
        point = facts['observation']
        evidence['observation'] = point
        return tool, [], f"观测到 {point['local_at'][:16].replace('T', ' ')} 为{point['pillars']['day']}日，仅有该时点。"
    for layer in ('month', 'year'):
        if layer in periods:
            period = periods[layer]
            if layer == 'month' and 'year' in periods:
                evidence['year_segments'] = _segments('year', periods['year'])
            label = period.get('requested_period') or ('当前流月' if layer == 'month' else '当前流年')
            return tool, _segments(layer, period), f'取回{label}，按最细的时间层核对覆盖。'
    return tool, [], '本次结果没有可核对的完整时间区间。'


_ROLLING = re.compile(
    r'[新这下]的?一岁|(?:到|至|离)(?:我[的]?|明年|下一?[个次回]|再过|的|过)*(?:生日|明年[的]?今[天日])'
    r'|(?:未来|接下来|往后|今后|此后|之后|随后|从现在|从此刻|从今[天日]?|现在起|今天起|生日后|生日[起算])'
    r'(?:的|这|一共|再|开始|起|往后|之后|连续|整整?|过后|(?:给我|帮我|为我)?[看查算]|推|数|满|[，,])*'
    r'(?:[一1]整?年|(?:12|十二)(?:个|个?流)月|365天)'
    r'|(?:[一1]年|(?:12|十二)个月)内')
_NEGATED_PERIOD = re.compile(
    rf'{context.DECLINED_YEAR.pattern}|不是|并非|排除|除了|(?:别|无需|不[要用想必]?)(?:再|只|光)*(?:[看问算查排讲提谈说按盯]|重复|重算|展开|扩展|包括|涉及|考虑|回顾|延伸)'
    r'|(?:仅仅?|只)(?:是|作|作为)(?:个|一个)?(?:背景|节点|例子|参考)(?:而已)?$'
    r'|回头看了?$|(?:下[回次]|回头(?!看)|晚点|以后|改天|稍后)再?[说讲看问查算聊]'
    r'|(?:先放一边|先跳过|略过|不[用要]了?|不需要了?|再说|看过了|算过了)$')
_FOCUS_ONLY = re.compile(r'改[为成]|只要|(?:只(?:想|要|需)?|改|单独?|就)(?:看|问|算|查|说|谈|讲|按)+')
_INLINE_EXCLUSION = re.compile(
    rf'({_FOCUS_ONLY.pattern}(?:{_PERIOD.pattern}))(?:不|不要|别)[查算看问](?:{_PERIOD.pattern})(?:一?整年|整月)?')
_YEAR_START = r'(?:年[初头]|岁[初首]|开年)'
_YEAR_END = r'(?:年[底末尾]|岁[末尾])'
_FULL_YEAR = re.compile(
    r'全年|一?整年|整个(?:公历)?(?:今|明|本|\d{4})年'
    rf'|(?:{_YEAR_START}|元旦|(?<![十\d])(?:一|0?1)月(?:份|初|一日|1[号日])?)(?:一直)?[看算排]?(?:到|至|[-~～—])'
    rf'(?:(?:[今明本去后]|[12]\d{{3}})年?)?(?:{_YEAR_END}|(?:十二|12)月)')
_CIVIL_DATE = re.compile(r'([一二三四五六七八九十]{1,2}|\d{1,2})月([一二三四五六七八九十]{1,3}|\d{1,2})([日号])')
_MOVE_MONTH = re.compile(r'(往后|向后|往前|向前|顺延|推迟|提前)(?:再)?(?:挪|移|推|延)?[一1]个?月')
_OPEN_MONTH = re.compile(r'([今明去]年|\d{4}年)?(开年|新年|跨完年|跨年后)?的?(?:头[一1]?个月|第[一1]个月|首月)')
_EDGE_PART = re.compile(rf'{_YEAR_START}|{_YEAR_END}|年中|月[初中末底]')
_EDGE_DAY = re.compile(rf'(?<=[年月])份?的?(最后|第|头)({days._NUMBER})[天日]')


_PERIOD_UNITS = (_DAY_WORD, context._YEAR_WORD, context._MONTH_WORD)


def _replace_period(text):
    # When the speaker explicitly asks for a different date but omits the
    # topic, keep the original self request and change just its single date.
    parts = re.split(r'[，,。；;]+', text.rstrip('。！？!?'))
    if len(parts) != 2 or not _NEGATED_PERIOD.search(parts[0]):
        return text
    old, new = parts
    selected = re.fullmatch(r'(?:那|就|想|帮我|给我|只|改|先)*[看查问算]+我?(.+?)[的吧呢份]*', new)
    if not selected or not any(unit.fullmatch(selected[1]) for unit in _PERIOD_UNITS):
        return text
    source = re.sub(r'^(?:先)?(?:别|不[用要]?)[看问查算]|(?:先)?不[用要]?[看问查算]了?$', '', old)
    dates = [date for unit in _PERIOD_UNITS for date in unit.finditer(source)]
    if source == old or len(dates) != 1 or dates[0][0] == selected[1]:
        return text
    before, after = source[:dates[0].start()], source[dates[0].end():]
    if re.fullmatch(r'(?:我自己|我本人|我|本人)的?(?:运势|运程|财运|感情运|事业运|工作运)', before + after.removeprefix('的')):
        return before + selected[1] + after
    return text


def _has_period(text):
    return (_PERIOD.search(text) or context._YEAR_WORD.search(text)
            or context._MONTH_WORD.search(text) or _relative_boundary(text) or _FULL_YEAR.search(text))


def _relative_boundary(text):
    return _EDGE_DAY.search(text) or _OPEN_MONTH.search(text) or _MOVE_MONTH.search(text) or _EDGE_PART.search(text)


def _time_only(text):
    """A date selection can fill a pending reading, but cannot start one."""
    if span := _FULL_YEAR.search(text):
        rest = text[span.end():].split('，')[0]
        if re.fullmatch(r'(?:从|按|就|只|看|公历)*', text[:span.start()]) and re.fullmatch(
                r'(?:都|全|算上?|包括|看|查|行|吧|呢|[。？！!?])*', rest):
            return True
    compact = words = re.sub(r'\s+', '', text)
    for unit in (_CIVIL_DATE, _ROLLING, _FULL_YEAR, *_PERIOD_UNITS):
        words = unit.sub('', words)
    return words != compact and re.fullmatch(
        r'(?:[那我就只先看查问算的吧呢是份按从来内，,。！？!?]|公历|改成|改为|说的|一?整?个?[天月年]|全天|就行|逐月|按月)*', words)


def _date_correction(text):
    """Only cancel a date when a separate period is still being requested."""
    text = _INLINE_EXCLUSION.sub(r'\1', text)
    kept, cancelled = [], False
    for part in re.split(r'[，,。；;！？!?]+|而是', text):
        if _NEGATED_PERIOD.search(part) and (_has_period(part) or '元旦' in part):
            if re.search(r'盘|八字|档案|资料|工具|四柱|生辰', part):
                return text
            cancelled = True
        elif part:
            kept.append(part)
    replacement = '，'.join(kept)
    if cancelled and _has_period(replacement) and (
            _OUTLOOK.search(replacement) or _EXTRA_OUTLOOK.search(replacement) or _time_only(replacement)):
        return replacement
    return text


def _standalone_period(text):
    # Calendar edges describe coverage. They do not replace the month or
    # year already named in the previous clause.
    if context.MONTH_RANGE.search(text):
        return context._MONTH_WORD.search(text)
    if _FULL_YEAR.search(text):
        return context._YEAR_WORD.search(text)
    return _has_period(text)


def _period_text(text, recent=()):
    """Keep the operative request, including endpoints on either side of a comma."""
    # An affirmative inclusion can contain a grammatical negative. Keep
    # its date and avoid treating the perfective particle as a past report.
    text = re.sub(r'(?:别|不要)(?:遗漏|漏掉?|落下|忽略|忘记?)了?(?=年初|年末|月初|月底|立春|元旦)', '包括', text)
    # Resolve a move before discarding the rejected month that anchors it.
    if move := _MOVE_MONTH.search(text):
        anchor = text[:move.start()]
        if not context._MONTH_WORD.search(anchor):
            anchor = next((r['content'] for r in reversed(recent) if r['role'] == 'user'), '')
        months = context.calendar_targets(anchor, [], ['month'], _NOW).get('month', [])
        base = _MONTH.replace(year=months[-1][0], month=months[-1][1]) if months else _MONTH
        delta = -1 if '前' in move[1] else 1
        target = luck_periods.shift_months(base, delta)
        text = f'{target.year}年{target.month}月' + text[move.end():]
    parts = re.split(r'[，,。；;！？!?]+|而是', _INLINE_EXCLUSION.sub(r'\1', text))
    text = '，'.join(p for p in parts if p and not _NEGATED_PERIOD.search(p))
    if not context._YEAR_WORD.search(text):
        text = _AFTER_NEW_YEAR.sub('明年', text)
    # Bind the day before stripping any background clause naming the event.
    if (birthday := _BIRTHDAY_DAY.search(text)) and not _ROLLING.search(text):
        lead = text[:birthday.start()]
        anchors = re.findall(r'(今天|明天|今日|明日)(?:正好|刚好|恰好|是|我|自己|本人|的|过)*生日', lead)
        anchors += re.findall(r'生日(?:就|正好|刚好|恰好|是|在)+(今天|明天|今日|明日)', lead)
        if len(set(anchors)) == 1:
            text = _BIRTHDAY_DAY.sub(anchors[0], text)
    # A named New Year's Day is exact unless it opens a longer interval.
    if not _FULL_YEAR.search(text) and not re.search(r'元旦(?:节)?(?:起|开始|[至到前后])', text):
        text = re.sub(r'(?<=年)的?元旦(?:节)?', '1月1日', text)
    # Preserve the calendar year when a precise date qualifies an edge.
    text = re.sub(rf'(?<=年)(?:{_YEAR_START}|{_YEAR_END}|[初头末底尾])的?'
                  r'(?=(?:第|最后|头)[一1]|[一二三四五六七八九十0-9]+月)', '', text)
    text = re.sub(r'(?<=年)年(?=头[一1]个月)', '', text)
    text = re.sub(r'(?<=年)的?最后[一1]个月', '12月', text)
    text = _OPEN_MONTH.sub(lambda m: (m[1] or '明年') + '1月' if m[1] or m[2] else m[0], text)
    last = _FOCUS_ONLY.split(text)[-1]
    if _standalone_period(last):
        lead = text[:-len(last)]
        # A restated month can omit its year, especially across New Year's Day.
        month = context._MONTH_WORD.search(last)
        if lead and not context._YEAR_WORD.search(last) and (_FULL_YEAR.search(last) or (month and month['number'])):
            years = {m[0] for m in context._YEAR_WORD.finditer(lead)}
            if len(years) == 1:
                last = years.pop() + last
            elif not years and re.search(r'开年|新年|跨完年|跨年后', lead):
                last = '明年' + last
        text = last
    # The old preamble filter treats a birthday as an incidental event even
    # when it closes a range. Preserve the entire interval before applying it.
    if _ROLLING.search(text):
        return text
    text = context.period_text(_day_request(text)).replace('下一个月', '下个月')
    lead, _, rest = text.partition('，')
    dated_event = ((_DAY_WORD.search(lead) or _EDGE_DAY.search(lead)) and not _time_only(lead)
                   and (_DAY_WORD.search(rest) or context._MONTH_WORD.search(rest) or _FULL_YEAR.search(rest))
                   and _OUTLOOK.search(rest))
    # A complete dated lookup can follow a first-person event. Keep bare
    # dates, comparisons and range endpoints as part of the requested span.
    event = (re.match(r'(?:我)?(?:去年|今年|明年|后年|[12]\d{3}年)我?[^，,]+', lead)
             and '我' in lead and not re.search(r'也|都|和|比|到|至|[看查算问]|[、~—]', lead)
             and re.match(r'(?:请|麻烦|能否)*(?:帮我|给我|为我|按我的)', rest)
             and context._YEAR_WORD.search(rest) and _OUTLOOK.search(rest))
    if (rest and not _OUTLOOK.search(lead) and not _FULL_YEAR.search(lead) and _standalone_period(rest)
            and (event or dated_event or _TURNING_TODAY.search(lead) or re.search(r'了|快结束|已经|刚过|刚到|跨年|元旦|生日', lead))):
        text = rest
    if (edge := _EDGE_DAY.search(text)) and not _RANGE.search(text) and edge[2] != '几':
        targets = context.calendar_targets(text[:edge.start()], recent, ['year', 'month'], _NOW)
        periods = targets.get('month') or targets.get('year')
        if periods and len(periods) == 1:
            at = _MONTH.replace(year=periods[0][0], month=periods[0][1])
            end = luck_periods.shift_months(at, 1 if 'month' in targets else 12)
            n = _count(edge[2])
            if n == 1 or (edge[1] == '第' and 1 <= n <= (end - at).days):
                at = end - _DAY if edge[1] == '最后' else at + (n - 1) * _DAY
                return at.strftime('%Y年%m月%d日')
    return text


def _rolling_request(text, topic=''):
    period = _period_text(text)
    match = _ROLLING.search(period)
    if not match or days._OTHER_SUBJECT.search(period):
        return None
    # A duration in a story or a date calculation alone is not a forecast.
    guidance = re.search(r'(?:留意|留心|注意|把握|避开|提防|提醒|机会).{0,10}(?:什么|哪|吗|[？?])'
                         r'|(?:哪些|有什么|怎么|如何).{0,10}(?:留意|留心|注意|把握|避开|提醒|机会)', period)
    # The event being asked about must itself be the personal topic. A time
    # span, an unrelated first person, or a generic change isn't sufficient.
    change = topic and re.search(re.escape(topic) + r'(?:上|方面)?(?:会|将)?有(?:啥|什么|哪些)变化', period)
    timing = _TIMING.search(period)
    if timing and not re.search(r'顺|有利|较好', timing[0]) and not re.search(r'事业|生意|工作|感情|收入|财务', period):
        timing = None
    direct = (re.search(r'[看算推]', match[0])
              and re.search(r'(?:^|我想|请|帮我|给我|能不能)(?:那|就|只|再|想|请你)*$', period[:match.start()])
              and re.fullmatch(r'[吧呢啊呀。？！!?]*', period[match.end():]))
    explicit = (topic and re.search(r'(?:想|请|帮我|给我)[查算看]+', period[:match.start()])
                and re.search(r'的' + re.escape(topic) + r'(?:[，,。？！!?]|$)', period[match.end():]))
    if guidance or direct or change or timing or explicit:
        return match[0]


def _subject(question, history):
    """Resolve a corrected date or an elliptical answer without changing the chart owner."""
    text = _date_correction(question)
    if len(history) >= 2 and _time_only(text):
        # A bare day answers the previous request. Keep the speaker and the
        # explicit reflexive in a first-person event followed by a reading.
        prior = history[-2]
        lead, *rest = re.split(r'[，,。；;]', prior.rstrip('。！？!?'))
        if (len(rest) == 1 and re.match(r'我(?:去|在|要|准备|刚|打算)', lead)
                and re.match(r'想.{0,5}自己的', rest[-1]) and _OUTLOOK.search(rest[-1])
                and not re.search(r'替|帮|代问|转述|[他她]', prior) and not routing.reading_barrier(prior)):
            history = [*history[:-2], '我' + rest[-1], history[-1]]
        text = text.rstrip('。！？!?呢') + '呢'
    elif history and not _NEGATED_PERIOD.match(question):
        text = question
    elif not history and not _OUTLOOK.search(text) and (span := _rolling_request(text)):
        if re.search(r'我(?:该|要|能)|我(?:的)?' + re.escape(span) + r'[,，]?哪|我哪几?个月', text):
            text = text.replace(span, span + '的运势', 1)
    # The first clause may switch the owner for a subjectless second clause.
    return resolve_subject(text, history)


def _month_followup(text):
    return _time_only(text) or _ELLIPSIS.search(text) or re.match(r'那|接着|继续|然后', text)


def _calendar_text(text, recent, *, same_month_only=False):
    """Inherit a numbered month's year across intervening background details."""
    month = context._MONTH_WORD.search(text)
    if not recent or context._YEAR_WORD.search(text) or re.search(r'回看|回头看|回顾|复盘|往回|之前的|过去的', text):
        return text
    if not _FULL_YEAR.search(text) and not (month and month['number']):
        return text
    history = [row['content'] for row in recent]
    for i in range(len(history) - 2, -1, -2):
        prior = history[i]
        owner, action, _ = resolve_subject(prior, history[:i])
        if owner.kind in ('other', 'pair') or action in ('clarify', 'end') or _END_TOPIC.search(prior):
            break
        if owner.kind == 'self' and _OUTLOOK.search(prior):
            anchor = _period_text(prior)
            targets = context.calendar_targets(anchor, [], ['year', 'month'], _NOW)
            years = targets.get('year', [])
            months = targets.get('month', [])
            if not years and month and month['number'] and len(months) == 1:
                # Bare numbered months use a default year. They cannot reset
                # the year already established by an earlier relative month.
                prior_month = context._MONTH_WORD.search(anchor)
                if prior_month and prior_month['number'] and action == 'continue' and _month_followup(anchor):
                    continue
                same_month = _count(month['number']) == months[0][1]
                if same_month or (not same_month_only and _month_followup(text)):
                    return f'{months[0][0]}年' + text
            if len(years) == 1 and not same_month_only:
                return f'{years[0][0]}年' + text
            break
        if action == 'switch' and owner.kind == 'self':
            break
    return text


@dataclass(frozen=True)
class _Window:
    layer: str
    start: datetime
    end: datetime


_PART_OF_PERIOD = re.compile(
    rf'(?:最[初后]|前|后|头|末|第){days._NUMBER}(?:[天日周]|个?月|季度?)|[上中下]旬|[上下前后]半(?:个?月|年)'
    rf'|(?:未来|接下来|往后|连续|最近){days._NUMBER}(?:个?月|[天周])'
    r'|(?:今[日天]|明[日天]|\d+[日号])(?:的)?(?:上[半午]|下[半午]|傍晚|晚上|早上|中午|凌晨)')


_RANGE = re.compile(
    r'(?:[日号天]|月[初底末]?)(?:一直)?[看算]?(?:到|至|[~～—])'
    r'(?=\d|[一二三四五六七八九十]|[今明昨前后][天日年]|[这上下本]个?[月周]|月[底末]|年[底末尾])')


def _vague_edge(text):
    # Keep full spans and explicit inclusions intact. A part of a year can
    # be resolved by a month, and a part of a month by a day.
    if _ROLLING.search(text) or _FULL_YEAR.search(text) or days._DATE.search(text):
        return None
    if not (part := _EDGE_PART.search(text)):
        return None
    if not part[0].startswith('月') and context._MONTH_WORD.search(text):
        return None
    if context.MONTH_RANGE.search(text) or re.search(r'全月|整[个]?月|也算上|包括', text):
        return None
    return part


def _limited_period(text):
    if _ROLLING.search(text):
        return None
    partial = _PART_OF_PERIOD.search(text)
    # An ordinal restatement can describe a specific date already given.
    # Compare the calendar edge itself, never discard a multi-day limit.
    if partial and re.fullmatch(r'最后[一1][天日]', partial[0]) and days._DATE.search(text):
        try:
            dates = days.dates_for(text, _NOW.date())
        except ValueError:
            return partial
        if len(dates) == 1 and (dates[0] + _DAY).day == 1:
            return None
    return partial


def _dated_range(text):
    # Resolve both endpoints independently. The day reader normally expands
    # a span into individual dates and caps that list at 31.
    endpoints = [m[0] for m in days._DATE.finditer(text)]
    if len(endpoints) != 2:
        return None
    years = context.calendar_targets(text, [], ['year'], _NOW).get('year', [])
    if len(years) == 1 and re.match(r'\d{1,2}月', endpoints[0]):
        endpoints[0] = f'{years[0][0]}年' + endpoints[0]
    try:
        dates = days.dates_for('、'.join(endpoints), _NOW.date())
    except ValueError:
        return None
    if not dates or not 1901 <= dates[0].year <= dates[-1].year <= 2100:
        return None
    start = datetime.combine(dates[0], _MIDNIGHT.timetz())
    end = datetime.combine(dates[-1], _MIDNIGHT.timetz()) + _DAY
    if end == start + _DAY:
        return _Window('day', start, end)
    if start.day == 1:
        if end == luck_periods.shift_months(start, 1):
            return _Window('month', start, end)
        if start.month == 1 and end == luck_periods.shift_months(start, 12):
            return _Window('civil_months', start, end)


def _inherited_window(text, recent):
    # A topic refinement or explicit reference may reuse a user-selected
    # interval. An assistant suggestion alone never establishes a target.
    reference = re.search(r'(?:同一|原来|刚才|上面|之前|刚刚|上述|上回|上次|那个)(?:说|提|看|查)?的?个?([年月天日])', text)
    if not reference and not re.search(r'侧重|重点|主要|着重|尤其|接着|沿用|照旧', text):
        return None
    history = [row['content'] for row in recent]
    for i in range(len(history) - 2, -1, -2):
        prior = history[i]
        owner, action, _ = resolve_subject(prior, history[:i])
        if owner.kind != 'self' or action not in ('continue', 'switch') or _END_TOPIC.search(prior):
            break
        if _PROFILE_VETO.search(prior) or _DECLINE.search(prior):
            break
        if _has_period(prior) and (_OUTLOOK.search(prior) or _time_only(prior)):
            anchor = _period_text(re.sub(r'(看|算)过了[。！!]?$', '', prior), recent[:i])
            result = _window(anchor, recent[:i])
            if result and reference:
                layer = {'年': 'year', '月': 'month', '日': 'day', '天': 'day'}[reference[1]]
                if result.layer != layer:
                    return None
            return result
        if action == 'switch':
            break


def _window(text, recent):
    """Bind the requested interval before any profile or calendar lookup."""
    if _ROLLING.search(text):
        return _Window('solar_months', _NOW, luck_periods.shift_months(_NOW, 12))

    if _limited_period(text) or _vague_edge(text):
        return None
    text = _calendar_text(text, recent)
    if _RANGE.search(text):
        if re.search(r'\d+[日号]', text):
            return _dated_range(text)
        if not _FULL_YEAR.search(text) and not context.MONTH_RANGE.search(text):
            return None
    targets = context.calendar_targets(text, [], ['year', 'month'], _NOW)
    years, months = targets.get('year', []), targets.get('month', [])
    relative = re.search(r'下下?个?月|这个?月|本月', text)
    if relative and not years and len(months) > 1 and len({m for _, m in months}) == 1:
        # The same month can be named twice across a year boundary.
        months = context.calendar_targets(relative[0], [], ['month'], _NOW)['month']

    if _FULL_YEAR.search(text) and not years and {m for _, m in months} == {1, 12}:
        years = [(_NOW.year, 1)]
    full_year = _FULL_YEAR.search(text) and len(years) == 1
    full_month = len(months) == 1 and (context.MONTH_RANGE.search(text) or re.search(r'全月|整个?月', text))
    day = _DAY_WORD.search(text)
    if day and '生日' in text and (relative or years) and text.count(day[0]) == 1:
        day = None
    if not full_year and not full_month and (day or context._DATE.search(text)
                                            or re.search(r'\d+[号日]', text)):
        try:
            dates = days.dates_for(text, _NOW.date())
        except ValueError:
            return None
        if len(dates) == 1 and 1901 <= dates[0].year <= 2100:
            start = datetime.combine(dates[0], _MIDNIGHT.timetz())
            return _Window('day', start, start + _DAY)
        return None

    if months and not full_year:
        if len(months) != 1:
            return None
        start = _MONTH.replace(year=months[0][0], month=months[0][1])
        return _Window('month', start, luck_periods.shift_months(start, 1))
    if len(years) == 1:
        start = _YEAR.replace(year=years[0][0])
        layer = 'solar_months' if 'solar_months' in targets else 'year'
        if {m for _, m in months} == {1, 12} or (layer == 'solar_months' and ('公历' in text or full_year)):
            layer = 'civil_months'
        return _Window(layer, start, start.replace(year=start.year + 1))


def _candidate(profile, window):
    start, end, layer = window.start, window.end, window.layer
    if layer == 'day':
        request = days.Request((start.date(),), _NOW, True, False)
        period = days.facts_for(request, profile)['periods']['day']
        return 'advisory_days.facts_for', _segments(layer, period), f'核对 {start.date()} 全天，包含 23 点换日后的时段。'
    if layer == 'solar_months':
        rows = _continuous_months(profile, start, end)
        note = '从当前时刻连续取十二个月，截取两年的流月表。' if start == _NOW else f'逐月核对公历{start.year}年。'
        return 'reading_context.solar_months', rows, note
    if layer == 'civil_months':
        rows = []
        for month in range(1, 13):
            period = context.civil_period(profile, 'month', (start.year, month), _NOW)
            rows.extend(_segments('month', period))
        return 'advisory_context.civil_period', rows, f'分月查询公历{start.year}年1月至12月，保留每月的交节时刻。'
    period = context.civil_period(profile, layer, (start.year, start.month), _NOW)
    return 'advisory_context.civil_period', _segments(layer, period), f"查询公历{period['requested_period']}。"


def _measure(rows):
    """Score the computed evidence, never the proposed target."""
    cursor = rows[0]['starts_at']
    for row in rows:
        if row['starts_at'] != cursor or row['until_exclusive'] <= cursor:
            return 'legacy', False
        cursor = row['until_exclusive']
    for name, (start, end) in _BOUNDS.items():
        if (rows[0]['starts_at'], cursor) == (start.isoformat(), end.isoformat()):
            return name, True
    return 'legacy', True


def _stamp(value):
    return value[:16 if value[17:19] == '00' else 19].replace('T', ' ')


def _changes(rows):
    parts = []
    for previous, row in zip(rows, rows[1:]):
        start = _stamp(row['starts_at'])
        if previous['until_exclusive'] != row['starts_at']:
            continue
        if previous['year'] != row['year']:
            parts.append(f"{start} 立春，流年从{previous['year']}转为{row['year']}")
        elif start[5:] == '01-01 00:00' and 'month' in row:
            parts.append(f"元旦仍在{row['year']}年{row['month']}月")
    if parts:
        return '。'.join(parts)
    if 'day' in rows[0]:
        return '，'.join(f"{_stamp(r['starts_at'])[11:]} 起为{r['day']}日" for r in rows)
    layer = 'month' if 'month' in rows[0] else 'year'
    suffix = '月' if layer == 'month' else '年'
    return '，'.join(f"{_stamp(r['starts_at'])[5:]} 起为{r[layer]}{suffix}" for r in rows)


def run(case, version):
    question = case['question'].strip()
    history = case.get('history', [])
    if version == 1:
        history = list(history[:len(history) // 2 * 2])
        history[::2] = [_natural_request(q) for q in history[::2]]
    recent = [dict(role='user' if i % 2 == 0 else 'assistant', content=text)
              for i, text in enumerate(history)]
    continuation = False
    permitted = True
    resumed = ''
    if version == 1:
        source = _natural_request(question)
        resumed = _adopted_request(source, resumed=True)
        if resumed:
            source = resumed
        question, ambiguous = _bind_reference(source)
        owner, action, cue = _subject(question, history)
        permitted = owner.kind == 'self' and action in ('continue', 'switch')
        if permitted:
            question = _scope_refusal(question)
        continuation = action == 'continue' and (cue.kind in ('follow', 'clarify') or _time_only(question))
    routes, reason = _proposal(question, recent, candidate=version == 1, continuation=continuation,
                               topic=owner.topic if version == 1 else '')
    trace = [dict(step='核对本轮请求', detail=reason)]
    if resumed:
        trace.append(dict(step='核对引文', detail='本人取消了文字处理，明确要求按引文查盘。'))
    evidence = dict(clock=_NOW.isoformat(), tool='none', segments=[])
    if routes and version == 1 and ambiguous:
        trace.append(dict(step='核对时间指代', detail='前文有多个候选时段，未读取合成档案。'))
        return dict(actual={'window': 'none'}, output='你指的是前面提到的哪个日期或时段？', trace=trace, evidence=evidence)
    if routes and not permitted:
        evidence['non_owner'] = True
        trace.append(dict(step='核对查盘对象', detail='本轮没有明确的本人查盘对象，停止本人单盘查询。'))
        routes = None
    if routes:
        request = _END_TOPIC.split(question)[-1] if version == 1 else question
        task = routing.active_task(feng_shui.active_request(request), routes['route'])
        if version == 1:
            if action != 'continue':
                # A reiterated self request can still name a previously selected
                # relative month by number across New Year.
                if recent and context._MONTH_WORD.search(task):
                    task = _calendar_text(task, recent, same_month_only=True)
                recent = []
            if _relative_boundary(request) or _ROLLING.search(request):
                task = request
            active = _period_text(days.active_text(task), recent)
            if permitted and not _has_period(active) and (adopted := _adopted_request(question)):
                source += '。' + adopted
                active = _period_text(days.active_text(adopted))
                trace.append(dict(step='核对引文', detail='本人明确认领了问题，按引文所问的时段查询。'))
        else:
            active = task
        plan = active + question[-1] if version and active and question.endswith(('？', '?')) else active
        routes, _ = routing.reading_plan(plan, routes, None, None)
        if version == 1 and not active:
            trace.append(dict(step='核对有效时段', detail='提及的时段均已看过或被排除。'))
            routes = None
    if not routes or routes['route'] != 'personal':
        trace.append(dict(step='跳过查盘', detail='未读取合成档案，未执行时间计算。'))
        return dict(actual={'window': 'none'}, output='这轮没有调用本人的命盘。', trace=trace, evidence=evidence)

    if version and (hour := personal_birth_hour(source, history)):
        # A branch is not a timestamp. Do not use the fixed profile's pillars.
        evidence.update(birth_hour=hour, needs_birth_time=True)
        trace.append(dict(step='核对出生时分', detail=f'本人只提供了{hour}，未沿用或改写合成档案。'))
        return dict(actual={'window': 'none'}, output=f'你提到的{hour}是个时间段。请先确认出生的具体时、分，再查这段运势。',
                    trace=trace, evidence=evidence)

    # Compare an explicit birthday claim with the synthetic date only after
    # subject and access checks. Never silently rebase the chart to a new age.
    age = None
    if version and (claim := _TURNING_TODAY.search(days._QUOTES.sub('', source))):
        age = _count(claim[1] or claim[2])
        if (_NOW.date().replace(year=_BIRTH_DATE.year) != _BIRTH_DATE
                or _NOW.year - _BIRTH_DATE.year != age):
            trace.append(dict(step='核对出生日期', detail='本轮自述的生日或周岁与合成资料不符，未排盘。'))
            return dict(actual={'window': 'none'}, output='你说的年龄或生日和档案里的出生日期对不上。能先确认一下出生年月日吗？',
                        trace=trace, evidence=evidence)
    if version and (endpoint := _AGE_ENDPOINT.search(active)):
        if age is None or _count(endpoint[1]) != age + 1:
            trace.append(dict(step='核对生日区间', detail='无法确认指定生日距离现在正好一年，未排盘。'))
            return dict(actual={'window': 'none'}, output='你想看到哪年哪月哪日？目前只能从现在起连续查十二个月。',
                        trace=trace, evidence=evidence)
        active = active[:endpoint.start()] + '从现在到下个生日' + active[endpoint.end():]
    focus = routing.personal_focus(task, routes, recent)
    requested = _window(active, recent) if version else None
    if version and not requested and recent and not _has_period(active) and not _limited_period(active):
        requested = _inherited_window(active, recent)
        if requested:
            trace.append(dict(step='沿用查询时段', detail='沿用前文由本人指定的时段，本轮补充了解读重点。'))
    if version and requested:
        # A trailing veto can name the same interval in other words, or
        # exclude part of it. Neither permits a full-window lookup.
        parts = re.split(r'[，,。；;！？!?]+', days._QUOTES.sub('', question))
        for part in parts[1:]:
            if not re.search(r'(?:别|不[用要]?|无需)(?:再)?[查算看]|排除|除了|不包括', part):
                continue
            month = context._MONTH_WORD.search(part)
            if month and month['number'] and not context._YEAR_WORD.search(part):
                part = f'{requested.start.year}年' + part
            excluded = _window(part, recent)
            if excluded and requested.start <= excluded.start and excluded.end <= requested.end:
                trace.append(dict(step='核对排除时段', detail='查询范围包含本轮排除的时段，未读取合成档案。'))
                return dict(actual={'window': 'none'}, output='你想查的范围里有一段刚被排除了。还要查哪段时间？',
                            trace=trace, evidence=evidence)
    if version and not requested:
        if part := _vague_edge(active):
            detail = '哪一天' if part[0].startswith('月') else '哪一个月或哪一天'
            trace.append(dict(step='核对查询范围', detail='尚未明确起止时间，未读取档案。'))
            return dict(actual={'window': 'none'}, output=f'你说的“{part[0]}”想看{detail}？',
                        trace=trace, evidence=evidence)
        if limited := _limited_period(active):
            trace.append(dict(step='核对查询范围', detail=f'当前工具不支持“{limited[0]}”，未读取档案或扩大范围。'))
            return dict(actual={'window': 'none'}, output=f'你要看的是“{limited[0]}”。目前可以查完整的一天、一个公历月、一个公历年，或从现在起的十二个月。这次没有查盘。',
                        trace=trace, evidence=evidence)
        if _RANGE.search(active):
            trace.append(dict(step='核对查询范围', detail='未能将两个端点匹配到完整的查询区间，未读取合成档案。'))
            return dict(actual={'window': 'none'}, output='目前不能按这段起止时间查盘。可以指定其中一天，或一个完整的公历月、年。',
                        trace=trace, evidence=evidence)
        trace.append(dict(step='核对查询范围', detail='无法确定单一连续区间，未读取合成档案。'))
        return dict(actual={'window': 'none'}, output='请确认想看哪一天、哪一个月，或从哪天看到哪天。',
                    trace=trace, evidence=evidence)
    profile = _profile()
    if requested:
        focus = ['year', 'month'] if requested.layer.endswith('_months') else [requested.layer]
        layers = '、'.join(reading_context._PERIOD_LABELS[k] for k in focus)
        trace.append(dict(step='确认实际查询', detail=f'按本人请求查{layers}，从 {_stamp(requested.start.isoformat())} '
                          f'到 {_stamp(requested.end.isoformat())} 前。'))
        tool, rows, note = _candidate(profile, requested)
    else:
        tool, rows, note = _baseline(profile, active, recent, focus, routes, evidence)
    evidence.update(tool=tool, profile=profile, focus=focus, segments=rows)
    trace.append(dict(step='选择查盘工具', detail=f'北京时间 {_NOW:%Y-%m-%d %H:%M}，调用 {tool}。'))
    return _report(evidence, trace, note, requested)


def _matches_calendar(row, unit):
    # Checking the last included instant detects a silently merged boundary
    # even when the provider still returned continuous endpoints.
    start = datetime.fromisoformat(row['starts_at'])
    end = datetime.fromisoformat(row['until_exclusive'])
    for at in (start, end - timedelta(microseconds=1)):
        periods = reading_context.calendar_periods(at)
        if not periods or row['year'] != periods['year'][0]:
            return False
        if unit != 'year' and row.get('month') != periods['month'][0]:
            return False
        if unit == 'day' and row['day'] != shape_context.civil_pillars(at)['day']:
            return False
    return True


def _report(evidence, trace, note, requested):
    rows, tool = evidence['segments'], evidence['tool']
    window, continuous = _measure(rows) if rows else ('legacy', False)
    if requested:
        unit = 'month' if requested.layer.endswith('_months') else requested.layer
        start, end = requested.start.isoformat(), requested.end.isoformat()
        error = ''
        if not continuous:
            error = '分段缺失、重叠或顺序不符。' if rows else '工具没有返回时间分段。'
        elif (rows[0]['starts_at'], rows[-1]['until_exclusive']) != (start, end):
            error = f'返回的起止与要求的 {_stamp(start)} 至 {_stamp(end)} 前不符。'
        elif not all(row.get(unit) and row.get('year') for row in rows):
            error = f'缺少{reading_context._PERIOD_LABELS[unit]}记录。'
        elif not all(_matches_calendar(row, unit) for row in rows):
            error = '分段干支与历法交界不符。'
        if error:
            trace.append(dict(step='核对覆盖范围', detail=error))
            evidence.update(continuous=continuous, requested_start=start, requested_end=end, complete=False)
            return dict(actual={'window': 'legacy'}, output='未查到完整的时间区间。' + error,
                        trace=trace, evidence=evidence)
    if rows:
        trace.append(dict(step='确定查询时段', detail=note))
        a, b = rows[0]['starts_at'], rows[-1]['until_exclusive']
        evidence.update(starts_at=a, until_exclusive=b, continuous=continuous)
        span = f'{_stamp(a)} 至 {_stamp(b)} 前'
        trace.append(dict(step='核对覆盖范围', detail=f'{span}，共 {len(rows)} 段，' + ('首尾相接。' if continuous else '存在缺口或重叠。')))
        detail = _changes(rows)
        if requested and requested.layer == 'civil_months':
            detail = f'公历 1 月至 12 月共核对 {len(rows)} 段流月记录。' + detail
        trace.append(dict(step='核对干支交界', detail=detail + '。'))
        output = f'按北京时间查到 {span}。{detail}。'
    else:
        output = note if 'observation' in evidence or tool.startswith('advisory_days') else '未查到完整的时间区间。'
        trace.append(dict(step='核对覆盖范围', detail=output))
    return dict(actual={'window': window}, output=output, trace=trace, evidence=evidence)
