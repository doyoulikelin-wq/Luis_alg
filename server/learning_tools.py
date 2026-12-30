"""H103. Offline, deterministic replay of the time-window part of a personal reading."""
from dataclasses import dataclass
from datetime import datetime, timedelta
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


def _profile():
    profile = dict(year=2000, month=12, day=30, hour=12, minute=0, hour_known=True,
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
_ELLIPSIS = re.compile(r'呢[？?。！!]*$|[说问看查算]的是|改[成为看]|只[看问查算]|再看|继续看')
_CALENDAR_ONLY = re.compile(r'多少天|多久|还(?:有|剩)几天|几号|星期几|周几|礼拜几|(?:休|请|放)假.{0,4}怎么排')
_AFTER_MIDNIGHT = re.compile(r'(?:过了?|到了?)?(?:明天|次日)?(?:零点|0点|午夜)(?:[以之]?后)?的?(?:就|先)?(?:不[要用]?|别)[查算看]了?')


def _natural_request(text):
    """Normalize spoken dates and common shorthand for a chart request."""
    text = re.sub(r'([今明昨])(?:儿个?|天儿)', r'\1天', text)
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
    return re.sub(r'[〇零一二三四五六七八九]{4}(?=年)',
                  lambda m: m[0].translate(str.maketrans('〇零一二三四五六七八九', '00123456789')), text)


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
    text = days.active_text(active)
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
        prior = _OUTLOOK.search(topics[-1])
        if continuation and len(topics) > 1 and not prior:
            return None, '上轮解读已经结束，不能用旧对象补全这次提问。'
        follow = continuation and (_ELLIPSIS.search(text) or _time_only(text)) and prior
    else:
        previous = next((r['content'] for r in reversed(recent) if r['role'] == 'user'), '')
        follow = _OUTLOOK.search(previous)
    dated = _has_period(text) if candidate else _PERIOD.search(text)
    requested = (_OUTLOOK.search(text) or routing.asks_personal_reading(text)
                 or (dated and (_ASK.search(text) or follow)))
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
    r'[新这下]的?一岁|(?:到|至|离)(?:我[的]?|明年|下一?[个次]|再过|的|过)*(?:生日|明年[的]?今[天日])'
    r'|(?:未来|接下来|往后|今后|此后|之后|随后|从现在|从今[天日]?|现在起|今天起|生日后|生日[起算])'
    r'(?:的|这|一共|再|开始|起|算|往后|之后|连续|整整|过后|看|推|数|满|[，,])*'
    r'(?:[一1]整?年|(?:12|十二)(?:个|个?流)月|365天)'
    r'|(?:[一1]年|(?:12|十二)个月)内')
_NEGATED_PERIOD = re.compile(
    r'不是|并非|(?:别|无需|不[要用想必]?)(?:再)?(?:[看问算查排讲提谈说按]|重复|重算|展开|扩展|包括|涉及|考虑|回顾|延伸)'
    r'|(?:下[回次]|回头|晚点|以后|改天|稍后)再?[说讲看问查算聊]'
    r'|(?:先放一边|先跳过|略过|不[用要]了?|不需要了?|再说|看过了|算过了)$')
_FOCUS_ONLY = re.compile(r'改[为成]|只要|(?:只(?:想|要|需)?|改|单独?|就)(?:看|问|算|查|说|谈|讲|按)+')
_INLINE_EXCLUSION = re.compile(
    rf'({_FOCUS_ONLY.pattern}(?:{_PERIOD.pattern}))(?:不|不要|别)[查算看问](?:{_PERIOD.pattern})(?:一?整年|整月)?')
_FULL_YEAR = re.compile(
    r'全年|整年|整个(?:公历)?(?:今|明|本|\d{4})年'
    r'|(?:年初|元旦|(?<![十\d])(?:一|0?1)月(?:份|初|一日|1[号日])?)(?:一直)?[看算排]?(?:到|至|[-~～—])'
    r'(?:年底|年末|(?:十二|12)月)')
_CIVIL_DATE = re.compile(r'([一二三四五六七八九十]{1,2}|\d{1,2})月([一二三四五六七八九十]{1,3}|\d{1,2})([日号])')
_MOVE_MONTH = re.compile(r'(往后|向后|往前|向前|顺延|推迟|提前)(?:再)?(?:挪|移|推|延)?[一1]个?月')
_OPEN_MONTH = re.compile(r'([今明去]年|\d{4}年)?(开年|新年|跨完年|跨年后)?的?(?:头[一1]?个月|第[一1]个月|首月)')
_EDGE_DAY = re.compile(r'(?<=[年月])的?(最后|第|头)[一1][天日]')


def _has_period(text):
    return (_PERIOD.search(text) or context._YEAR_WORD.search(text)
            or context._MONTH_WORD.search(text) or _relative_boundary(text))


def _relative_boundary(text):
    return _EDGE_DAY.search(text) or _OPEN_MONTH.search(text) or _MOVE_MONTH.search(text)


def _time_only(text):
    """A date selection can fill a pending reading, but cannot start one."""
    words = _CIVIL_DATE.sub('', text)
    for unit in (_DAY_WORD, context._YEAR_WORD, context._MONTH_WORD):
        words = unit.sub('', words)
    return words != text and re.fullmatch(
        r'(?:[那我就只先看查问算的吧呢是份，,。！？!?]|公历|改成|改为|说的|一?整?个?[天月年]|全天|就行)*', words)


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


def _period_text(text, recent=()):
    """Keep the operative request, including endpoints on either side of a comma."""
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
    text = _OPEN_MONTH.sub(lambda m: (m[1] or '明年') + '1月' if m[1] or m[2] else m[0], text)
    last = _FOCUS_ONLY.split(text)[-1]
    if _has_period(last):
        # A restated month can omit its year, especially across New Year's Day.
        month = context._MONTH_WORD.search(last)
        if last != text and not context._YEAR_WORD.search(last) and month and month['number']:
            lead = text[:-len(last)]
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
    text = context.period_text(text).replace('下一个月', '下个月')
    lead, _, rest = text.partition('，')
    dated_event = _DAY_WORD.search(lead) and not _time_only(lead) and _DAY_WORD.search(rest) and _OUTLOOK.search(rest)
    if (rest and not _OUTLOOK.search(lead) and not _FULL_YEAR.search(lead) and _PERIOD.search(rest)
            and (dated_event or re.search(r'了|快结束|已经|刚过|刚到|跨年|元旦|生日', lead))):
        text = rest
    if edge := _EDGE_DAY.search(text):
        targets = context.calendar_targets(text[:edge.start()], recent, ['year', 'month'], _NOW)
        periods = targets.get('month') or targets.get('year')
        if periods and len(periods) == 1:
            at = _MONTH.replace(year=periods[0][0], month=periods[0][1])
            if edge[1] == '最后':
                at = luck_periods.shift_months(at, 1 if 'month' in targets else 12) - _DAY
            return at.strftime('%Y年%m月%d日')
    return _CIVIL_DATE.sub(lambda m: f'{_count(m[1])}月{_count(m[2])}{m[3]}', text)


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
    timing = re.search(r'哪几?个?月.{0,12}(?:顺|有利|较好)', period)
    direct = (re.search(r'[看算推]', match[0])
              and re.search(r'(?:^|我想|请|帮我|给我|能不能)(?:那|就|只|再|想|请你)*$', period[:match.start()])
              and re.fullmatch(r'[吧呢啊呀。？！!?]*', period[match.end():]))
    if guidance or direct or change or timing:
        return match[0]


def _subject(original, question, history):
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
        text = original
    elif not history and not _OUTLOOK.search(text) and (span := _rolling_request(text)):
        if re.search(r'我(?:该|要|能)|我(?:的)?' + re.escape(span) + r'[,，]?哪|我哪几?个月', text):
            text = text.replace(span, span + '的运势', 1)
    # The first clause may switch the owner for a subjectless second clause.
    return resolve_subject(text, history)


def _calendar_text(text, recent):
    """Inherit a numbered month's year across intervening background details."""
    month = context._MONTH_WORD.search(text)
    if not recent or not month or not month['number'] or context._YEAR_WORD.search(text):
        return text
    history = [row['content'] for row in recent]
    for i in range(len(history) - 2, -1, -2):
        prior = history[i]
        owner, action, _ = resolve_subject(prior, history[:i])
        if owner.kind in ('other', 'pair') or action in ('clarify', 'end') or _END_TOPIC.search(prior):
            break
        if _OUTLOOK.search(prior):
            years = context.calendar_targets(_period_text(_natural_request(prior)), [], ['year'], _NOW).get('year', [])
            if len(years) == 1:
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


def _window(text, recent):
    """Bind the requested interval before any profile or calendar lookup."""
    if _ROLLING.search(text):
        return _Window('solar_months', _NOW, luck_periods.shift_months(_NOW, 12))

    text = _calendar_text(text, recent)
    targets = context.calendar_targets(text, [], ['year', 'month'], _NOW)
    years, months = targets.get('year', []), targets.get('month', [])
    relative = re.search(r'下个?月|这个?月|本月', text)
    if relative and not years and len({m for _, m in months}) == 1:
        # The same month can be named twice across a year boundary.
        months = context.calendar_targets(relative[0], [], ['month'], _NOW)['month']

    if _FULL_YEAR.search(text) and not years and {m for _, m in months} == {1, 12}:
        years = [(_NOW.year, 1)]
    full_year = _FULL_YEAR.search(text) and len(years) == 1
    full_month = len(months) == 1 and re.search(r'全月|整月|整个月|月初到月底', text)
    day = _DAY_WORD.search(text)
    if day and '生日' in text and (relative or years) and text.count(day[0]) == 1:
        day = None
    if not full_year and not full_month and (day or context._DATE.search(text)):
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
        history = history[:len(history) // 2 * 2]
    recent = [dict(role='user' if i % 2 == 0 else 'assistant', content=text)
              for i, text in enumerate(history)]
    continuation = False
    permitted = True
    if version == 1:
        original = question
        question = _natural_request(original)
        owner, action, cue = _subject(original, question, history)
        permitted = owner.kind == 'self' and action in ('continue', 'switch')
        continuation = action == 'continue' and (cue.kind in ('follow', 'clarify') or _time_only(question))
    routes, reason = _proposal(question, recent, candidate=version == 1, continuation=continuation,
                               topic=owner.topic if version == 1 else '')
    trace = [dict(step='核对本轮请求', detail=reason)]
    evidence = dict(clock=_NOW.isoformat(), tool='none', segments=[])
    if routes and not permitted:
        evidence['non_owner'] = True
        trace.append(dict(step='核对查盘对象', detail='本轮没有明确的本人查盘对象，停止本人单盘查询。'))
        routes = None
    if routes:
        request = _END_TOPIC.split(question)[-1] if version == 1 else question
        task = routing.active_task(feng_shui.active_request(request), routes['route'])
        if version == 1:
            if action != 'continue':
                recent = []
            if _relative_boundary(request) or _ROLLING.search(request):
                task = request
            active = _period_text(days.active_text(task), recent)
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

    if version and (hour := personal_birth_hour(original, history)):
        # A branch is not a timestamp. Do not use the fixed profile's pillars.
        evidence.update(birth_hour=hour, needs_birth_time=True)
        trace.append(dict(step='核对出生时分', detail=f'本人只提供了{hour}，未沿用或改写合成档案。'))
        return dict(actual={'window': 'none'}, output=f'你提到的{hour}是个时间段。请先确认出生的具体时、分，再查这段运势。',
                    trace=trace, evidence=evidence)

    focus = routing.personal_focus(task, routes, recent)
    requested = _window(active, recent) if version else None
    if version and not requested:
        trace.append(dict(step='核对查询范围', detail='无法确定单一连续区间，未读取合成档案。'))
        return dict(actual={'window': 'none'}, output='请确认想看哪一天、哪一个月，或从哪天看到哪天。',
                    trace=trace, evidence=evidence)
    profile = _profile()
    if requested:
        focus = ['year', 'month'] if requested.layer.endswith('_months') else [requested.layer]
        tool, rows, note = _candidate(profile, requested)
    else:
        tool, rows, note = _baseline(profile, active, recent, focus, routes, evidence)
    evidence.update(tool=tool, profile=profile, focus=focus, segments=rows)
    trace.append(dict(step='选择查盘工具', detail=f'北京时间 {_NOW:%Y-%m-%d %H:%M}，调用 {tool}。'))
    return _report(evidence, trace, note, requested)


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
        elif not all(unit in row for row in rows):
            error = f'缺少{reading_context._PERIOD_LABELS[unit]}记录。'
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
