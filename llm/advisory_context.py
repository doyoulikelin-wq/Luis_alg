"""Resolve device time, civil calendar windows and verified chart observations."""
import re
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import luck_periods
import reading_context
import reading_notes
from storage import Fault
from dao_feedback import _count

_DATE = re.compile(r'(?:(\d{4})年)?(\d{1,2})月(\d{1,2})(?:日|号)|(?:(\d{4})[-/.])(\d{1,2})[-/.](\d{1,2})(?!\d)')
_OTHER_TIME = re.compile(r'上个时辰|下个时辰|上一个时辰|下一个时辰|另一个时辰|明天|昨天|昨日|明日|前天|后天|上周|下周|去年|明年|上个月|下个月|今晚|今早|今晨|今夜|早上|上午|中午|下午|晚上|凌晨|\d{1,2}\s*(?:[:：]\d{2}|点|时)|[子丑寅卯辰巳午未申酉戌亥]时')
_TODAY = re.compile(r'今天|今日|这一天')
_ALL_DAY = re.compile(r'一整天|整个白天|整个今日|整日|全天|一日之内|整天|每个时辰|各个时辰|各时辰|从早到晚|一天里都|一天都是')
_NATAL = re.compile(r'本命|原局|先天|天生|出生时的')
_CURRENT = re.compile(r'现在|目前|当下|当前|眼下|此刻|这会儿|这个时辰')
_FOLLOW = re.compile(r'^(?:那[么个]?|所以|也就是说|然后|这[个样]|为什[么麽]|为什么|为啥|怎么理解|举个例|具体呢|比如呢|能展开|继续|详细点|再说说|还有呢|我的呢|可我|你刚|刚才|前面)')


def instant(value):
    if not isinstance(value, str):
        raise ValueError('missing timestamp')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('missing time zone')
    return result


def observation_zone(context):
    name = context.get('timezone') if isinstance(context,dict) else None
    if not isinstance(name,str):
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError,ValueError):
        return None


# A fixed offset describes a civil clock, not a location or a DST rule.
_CLOCK_ZONE = re.compile(
    r'(?P<beijing>北京时间)|(?P<ew>[东西])(?P<number>\d{1,2}|十[一二三四]?|[一二两三四五六七八九])(?:时)?区'
    r'|(?:UTC|GMT)\s*(?P<sign>[+＋\-−])\s*(?P<hours>\d{1,2})(?:[:：](?P<minutes>\d{2}))?(?![\d.])'
    r'|(?P<iana>(?:Africa|America|Antarctica|Asia|Atlantic|Australia|Europe|Indian|Pacific)/[A-Za-z_]+(?:/[A-Za-z_]+)?)')
_ZONE_REQUEST = re.compile(r'(?:按|以|用|换成|改成|折算成|切换到)(?:我(?:这里|这儿|这边)?的?|当地|目的地)?$')
_ZONE_LOCATION = re.compile(r'(?:我|这里|这边|现在|当地|目的地).{0,9}(?:在|是|到了|位于|处于|到|用)$')


def calendar_clock(question, recent, now):
    """Resolve one user-selected civil zone; retain the device instant."""
    def selected(text, history):
        text = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"', '', text)
        choices, requested = set(), set()
        for m in _CLOCK_ZONE.finditer(text):
            lead = re.split(r'[。！？，,；;!?]', text[:m.start()])[-1]
            if re.search(r'不要|不用|别按|不是|假设|如果|出生|朋友|同事|他|她', lead):
                continue
            explicit = _ZONE_REQUEST.search(lead)
            if history and not _ZONE_LOCATION.search(lead) and not (
                    explicit and re.search(r'以后|今后|接下来|一直|都按', text)):
                continue
            if m['beijing']:
                name = 'Asia/Shanghai'
            elif m['iana']:
                name = m['iana']
            else:
                offset = _count(m['number'] or m['hours'])
                if m['ew'] == '西' or m['sign'] in ('-', '−'):
                    offset = -offset
                # IANA's Etc/GMT signs follow POSIX, opposite to UTC offsets.
                name = f'Etc/GMT{-offset:+d}' if offset else 'UTC'
                if m['minutes'] not in (None, '00') or not -12 <= offset <= 14:
                    name = None
            (requested if explicit else choices).add(name)
        return requested or choices

    names = selected(question, False)
    if not names and re.search(r'按设备|按手机|回国了|不在那|离开了', question):
        return now
    if not names:
        for row in reversed(recent):
            if row['role'] == 'user':
                if re.search(r'换个话题|换人了|不在那|离开了|回国了|按设备|按手机', row['content']):
                    break
                names = selected(row['content'], True)
                if names:
                    break
    if not names:
        return now
    if len(names) != 1:
        return None
    zone = observation_zone({'timezone': names.pop()})
    return now.astimezone(zone) if zone else None


def calendar_basis(question, recent, now, calendar_zone=None):
    """Fields for routing and ordinary answers, independent of device observations."""
    base = now.astimezone(calendar_zone) if calendar_zone else now
    local = calendar_clock(question, recent, base)
    if local is None:
        return {'timezone_basis':'unresolved', 'date':None, 'timezone':None, 'at':None}
    if local.tzinfo == now.tzinfo:
        return {}
    return dict(at=local.isoformat(), timezone=local.tzinfo.key, date=local.date().isoformat(),
                timezone_basis='user_calendar' if local.tzinfo != base.tzinfo else 'current_city')


def observation_label(at, context, now, today=False, flow_hour=None):
    observed = instant(at)
    zone = observation_zone(context)
    # Older apps send UTC without an observation zone. Use Beijing time only as a
    # labelled display clock; the device's local date and hour remain unknown.
    display_zone = zone
    if not display_zone and not observed.utcoffset():
        display_zone = ZoneInfo('Asia/Shanghai')
    local = observed.astimezone(display_zone) if display_zone else observed
    suffix = str(display_zone) if display_zone else 'UTC'+local.strftime('%z')
    if suffix == 'Asia/Shanghai':
        suffix = '北京时间'
    label = local.strftime('%Y年%m月%d日 %H:%M') + '（'+suffix+'）'
    if observed > now:
        return None, '收到的观测时间晚于现在，无法用来判断此刻的喜用。请刷新后再试。'
    if context is not None:
        try:
            until = instant(context['valid_until'])
        except (KeyError,TypeError,ValueError):
            return None, '没有可核对的时段有效期，请刷新排盘后再试。'
        if not zone or until <= observed or until <= now or until-observed > timedelta(hours=3):
            return None, '上次观测是'+label+'，当前时段尚未核实。请刷新排盘后再试。'
    elif now-observed > timedelta(hours=2):
        return None, '上次观测是'+label+'，当前时段需要重新排盘。'
    # UTC in legacy payloads is a transport timestamp, not the user's observation zone.
    # A nonzero legacy offset explicitly identifies the clock at the sample.
    if zone or observed.utcoffset():
        wall_now = now.astimezone(local.tzinfo)
        branches = '子丑寅卯辰巳午未申酉戌亥'
        observed_branch = branches[((local.hour+1)//2)%12]
        now_branch = branches[((wall_now.hour+1)//2)%12]
        if now_branch != observed_branch or (flow_hour and flow_hour[-1] != observed_branch):
            return None, '上次观测是'+label+'，不能核实它对应现在的时辰。请刷新排盘后再试。'
        if today and local.date() != wall_now.date():
            return None, '这个观测点落在当地前一天，还没有今天的观测结果。'
    return label, None


# Separate a quoted birth date from the period to be interpreted in the same request.
BIRTH_DATE = re.compile(
    r'(?:农历|阴历|阳历|公历)?\s*([12]\d{3})\s*年\s*(?:阳历|公历|农历|阴历)?\s*(闰?)\s*'
    r'([0-9一二三四五六七八九十正冬腊]{1,2})\s*月\s*([0-9初一二三四五六七八九十廿]{1,3})\s*[日号]')


_OUTLOOK = re.compile(r'运[势气程]|财运|事业运|感情运|工作运|桃花运|年运|月运|流[年月日时]|大运')
_RELATIVE_DAY = re.compile(r'[今明昨前后][天日]')
_OUTLOOK_PERIOD = re.compile(
    r'新的一?[岁年]|这(?:一?年|阵子?|段时间)|最近|近期|近来|流[年月]|大运|(?:未来|接下来).{0,6}[年月]')


def outlook_period(text):
    """Keep the requested period separate from a dated event in the preamble."""
    parts = re.split(r'[，,。！？!?；;\n]+', text, maxsplit=1)
    if len(parts) == 2:
        lead, task = parts
        # Only drop a narrated event. Clock qualifiers and conjunctions
        # can also follow a date when the user is comparing several days.
        event = re.search(r'生日|面试|出差|搬家|入职|定在|安排在|[了没被]|刚刚?|遇到|发生', lead)
        if (_RELATIVE_DAY.search(lead) and _RELATIVE_DAY.search(task)
                and re.search(r'(?:先|只|单独|单|就)[查算看问]', task)
                and not re.search(r'比较|对比|分别|各自|一起|[和与及、]', lead + task)):
            event = True
        # Replacing an earlier month is not a comparison. Keep the year
        # attached to the new target, even when the first date was undated.
        if (_MONTH_WORD.search(lead) and (month := _MONTH_WORD.search(task))
                and re.match(r'(?:现在|接下来|再)?(?:换|改)(?:成|为|看|问)', task)
                and not re.search(r'对比|比较|相比|分别|各自|一起', text)):
            if (month['number'] and not _YEAR_WORD.search(task) and (year := _YEAR_WORD.match(lead))
                    and _MONTH_WORD.fullmatch(lead[year.end():])):
                return task[:month.start()] + year[0] + task[month.start():]
            return task
        # A separately named month inside the requested interval supersedes
        # the background month. Bare edges still need their original anchor.
        named_month = (_MONTH_WORD.search(lead) and _MONTH_WORD.search(task) and MONTH_RANGE.search(task))
        # A narrated date followed by an explicit, larger reading interval
        # is background, even when expressed as a festival or a day reference.
        if (_OUTLOOK.search(task) and not _OUTLOOK.search(lead)
                and (_YEAR_WORD.search(task) or _MONTH_WORD.search(task))
                and re.search(r'(?:一?整(?:个)?|全)(?:这|上|下|本|明|今)?[一二三四五六七八九十0-9]*[年月]', task)
                and not re.search(r'比较|对比|分别|各自|一起', text)):
            return task
        if (event and (_DATE.search(lead) or _RELATIVE_DAY.search(lead) or named_month)
                and not _OUTLOOK.search(lead) and _OUTLOOK.search(task)
                and (_YEAR_WORD.search(task) or _MONTH_WORD.search(task) or _OUTLOOK_PERIOD.search(task)
                     or _RELATIVE_DAY.search(task) or _DATE.search(task))):
            return task
    return text


MONTH_RANGE = re.compile(r'月(?:份)?的?(?:全月|一?整个?(?:公历|自然)?月)|月初(?:一直)?[看算]?[到至~～—-](?:(?:上上?|下下?|这)个?|本|[一二三四五六七八九十0-9]{1,2})?月[底末]')
_CIVIL_RANGE = re.compile(
    r'(?<!\d)([12]\d{3})年(1[0-2]|0?[1-9])月0?1[日号](?:至|到|[~～—-])'
    r'(?:([12]\d{3})年)?(?:(1[0-2]|0?[1-9])月)?(\d{1,2})[日号]')
DAILY_DETAIL = re.compile(r'流日|(?<!\d)日运|日柱|(?:按|逐|每)[日天]|一天一天|哪[几一]?[天日]|几号|择日|黄历|宜忌|干支|时辰|点钟|\d点')


def civil_lookup(text):
    """An exact civil month or year can use a whole-period reading."""
    text = re.sub(r'\s+', '', text)
    match = _CIVIL_RANGE.search(text)
    if (not match or not _OUTLOOK.search(text) or DAILY_DETAIL.search(text)
            or re.search(r'农历|阴历|闰月', text) or len(_DATE.findall(text)) > 2):
        return None
    year, month, end_year, end_month, day = match.groups()
    y, m = int(year), int(month)
    if not 1901 <= y <= 2100 or (end_year and year != end_year):
        return None
    if m == 1 and end_month == '12' and day == '31':
        return 'year', (y, 1)
    if int(end_month or month) == m and int(day) == monthrange(y, m)[1]:
        return 'month', (y, m)


def calendar_request(text):
    """Normalize spoken and numeric civil dates before selecting a calendar layer."""
    # Normalize the year before supplying an omitted 年 or parsing its scope.
    text = re.sub(r'(?<![〇零一二三四五六七八九])[一二][〇零一二三四五六七八九]{3}'
                  r'(?=\s*(?:年|(?:这|那)?(?:全年|一?整个?(?:公历)?年)|[吧呢。？！!?]*$))',
                  lambda m: m[0].translate(str.maketrans('〇零一二三四五六七八九', '00123456789')), text)
    # A numeric year can be a complete answer to a pending time question.
    text = re.sub(r'(?<!\d)([12]\d{3})\s*(?=(?:这|那)?(?:全年|一?整个?(?:公历)?年))', r'\1年', text)
    text = re.sub(r'^([12]\d{3})(?=[吧呢。？！!?]*$)', r'\1年', text)
    text = re.sub(r'([上下])一年度?', lambda m: '明年' if m[1] == '下' else '去年', text)
    text = re.sub(r'(?<!未)来年', '明年', text)
    # In 看一下下个月 the first 下 belongs to the verb, not the month.
    text = re.sub(r'(?<=[看查算问])一下(?=下个?月)', '', text)
    if re.search(r'农历|阴历|闰月', text):
        return text
    # Convert only explicit dates. A bare 一月 can be part of a duration.
    text = re.sub(r'([一二三四五六七八九十]{1,2})月(?=[一二三四五六七八九十0-9]{1,3}[日号])',
                  lambda m: f'{_count(m[1])}月', text)
    return re.sub(r'(?<=月)(的?)([一二三四五六七八九十]{1,3})(?=[日号])',
                  lambda m: m[1] + str(_count(m[2])), text)


def activity_outlook(text):
    # A dated request can supply its own two-syllable activity label. Require
    # a complete suffix so that compounds such as 运动 and 运费 stay intact.
    if re.search(r'我(?:想|只|要|先|就)*(?:知道|看|算|查|问)|(?:[看查算问]+(?:一?下)?|复盘)我|我的'
                 r'|(?:改|照旧|继续|接着|还是)[看查算问]', text):
        text = re.sub(r'(?<=[年月日天我])的([一-龥]{2})(?<![货客转搬航海空陆水春])运'
                      r'(?=如何|怎么样|怎样|好不好|[吧呢吗呀啊]?(?:[，,。；;？！!?]|$))', r'的\1运势', text)
    return text


def period_text(text):
    text = outlook_period(calendar_request(text))
    if re.search(r'生辰|出生|生人|生日|生于|生的|八字|8字|命盘',text):
        # An endpoint or a date directly qualifying a forecast is not the
        # person's birth date, even when the request refers to a chart.
        def keep_target(m):
            tail = text[m.end():].lstrip()
            lead = text[:m.start()]
            lookup = re.search(r'(?:按|用|结合|参考|对照)(?:我(?:自己)?的?)?(?:生辰|八字|命盘)[^，,。；;]*$', lead)
            if (re.match(r'[至到~～—-]\s*\d', tail) or re.search(r'[日号]\s*[至到~～—-]\s*$', lead)
                    or (lookup and _OUTLOOK.match(tail.removeprefix('的')))):
                return m[0]
            return ''
        return BIRTH_DATE.sub(keep_target, text)
    return text


_BY_MONTH = re.compile(r'每一?个?月|各个?月|逐月|按月|月月|每一?个?流月|各流月|(?:12|十二)(?:个(?:流)?月|流月)|流月表')
_WHICH_YEAR = re.compile(r'哪一?年.{0,12}(?:结婚|婚姻|婚期|姻缘|成婚|领证)|(?:结婚|婚期|婚姻|成婚|领证).{0,12}哪一?年')
_NARRATIVE_PERIODS = {
    'luck': re.compile(r'大运|[前后上下这当]一步运|这步运'),
    'year': re.compile(r'流年|今年|明年|去年|本年|这一年|年运|[12]\d{3}\s*年'),
    'month': re.compile(r'流月|每个?月|各月|逐月|本月|这个月|这月|下个?月|上个?月|月运|\d{1,2}\s*月'),
    'day': re.compile(r'流日|日运势|(?:今日|今天|本日|当日|当天|明天|明日|昨天|昨日)(?:我)?的?(?:整体|个人)?(?:运势|运气|财运|事业运|感情运)'),
    'hour': re.compile(r'流时|(?:这个|此刻的?|当前的?|上个|下个)时辰|时辰的?运势'),
}
_YEAR_WORD = re.compile(r'(?P<year>[12]\d{3})\s*年|(?P<relative>前年|去年|今年|本年|明年|后年)')
_MONTH_WORD = re.compile(r'(?P<number>1[0-2]|0?[1-9]|十一|十二|十|[一二三四五六七八九])\s*月|(?P<relative>上上个?月|下下个?月|上个?月|下个?月|本月|这个月|这月)')
# Only directional moves change the anchor. Durations such as 未来两个月
# and ranges like 一个月内 are not a request for a single displaced month.
_MONTH_MOVE = re.compile(
    r'份?(?:结束|过完)?[，,\s]*'
    r'(?:(?:再)?(?:(?:往|向)[前后回](?:再)?[挪移推延走]?|顺延|推迟|提前|后移|前移|倒推|再过)的?'
    r'(?P<count>那一?|[1-9]\d?|十[一二]?|[一二两三四五六七八九])'
    r'|(?:之[前后]|以[前后]|[前后]面)(?:紧挨着|紧接着)?的?(?:那一?|一)'
    r'|后?(?:紧接着|紧随其后)的?(?:那一?|一)|[前后上下]一)'
    r'个(?:自然|公历)?月(?!内|里|以来|之内|时间)')
# A narrated event can separate the date from the following month.
# Bind a single named month, without skipping over another date.
_FOLLOWING_MONTH = re.compile(
    r'([^，,。；;！？!?\n]*)[，,。；;]\s*(?:紧接着|紧随其后)的?那一?个(?:自然|公历)?月(?!内|里|以来|之内|时间)')
_MONTH_NUMBERS = '一 二 三 四 五 六 七 八 九 十 十一 十二'.split()
DECLINED_YEAR = re.compile(r'^(?:先)?(?:别|不要|不用)(?!忘|漏|只|光)[^，,。；;]{0,3}(?:一?整年|全年)的?$')
_YEAR_OFFSETS = {'前年':-2,'去年':-1,'今年':0,'本年':0,'明年':1,'后年':2}


def _month_step(text, end):
    if move := _MONTH_MOVE.match(text, end):
        count = move['count']
        steps = _count(count) if count and not count.startswith('那') else 1
        return -steps if re.search(r'前|回|倒推|上一', move[0]) else steps
    if follow := _FOLLOWING_MONTH.match(text, end):
        if not (_MONTH_WORD.search(follow[1]) or _YEAR_WORD.search(follow[1]) or _RELATIVE_DAY.search(follow[1])):
            return 1
    return 0


def adjacent_month(text):
    return any(_month_step(text, m.end()) for m in _MONTH_WORD.finditer(text))


_SELECTED_MONTH = re.compile(r'(?:(?:那个月|刚才|上面|上次|之前)(?:说的|看的|的)|沿用|还是|仍用)$')


def continued_month(question, prior):
    """Only a previously computed civil window can anchor a relative follow-up."""
    target = prior.get('period_target', '')
    layer = 'month' if target.endswith('月') else 'year'
    if not target or not prior.get('summary') or layer not in prior.get('verified', ()):
        return None
    text = period_text(question)
    if (_YEAR_WORD.search(text) or _BY_MONTH.search(text) or _DATE.search(text)
            or DAILY_DETAIL.search(text) or _RELATIVE_DAY.search(text)
            or re.search(r'农历|阴历|闰月|比较|对比|相比|分别|各自|大运|流年|全年|从现在', text)):
        return None
    year = int(target[:4])
    named = list(_MONTH_WORD.finditer(text))
    if len(named) > 1:
        return None
    if named and (number := named[0]['number']):
        # A numbered replacement inherits only the checked year.
        month = int(number) if number.isdecimal() else _MONTH_NUMBERS.index(number) + 1
        offset = _month_step(text, named[0].end())
    elif layer == 'month':
        month = int(target[5:-1])
        if named:
            # Bare 本月 / 下个月 use the observation clock. A possessive or
            # explicit instruction to keep the selected period binds it.
            lead = text[:named[0].start()]
            if not _SELECTED_MONTH.search(lead):
                return None
            word = named[0]['relative']
            offset = word.count('下') - word.count('上')
        elif move := _MONTH_MOVE.search(text):
            if re.search(r'(?:别|不|不要|不用|不必)再?$', text[:move.start()]):
                return None
            offset = _month_step(text, move.start())
        elif re.search(r'(?:还是|沿用|仍然?是|同一|刚才|上面|之前|接着)(?:说的|的)?(?:这|那)?(?:一?个|段)?(?:时间|时段|期间|月份?)|那一?个月', text):
            offset = 0
        else:
            return None
    else:
        return None
    year, index = divmod(year * 12 + month - 1 + offset, 12)
    return year, index + 1


def calendar_targets(question, recent, focuses, now):
    """Resolve years from user turns in this subject, never the writer's guesses."""
    def years(text):
        return [(m.start(), int(m['year']) if m['year'] else now.year+_YEAR_OFFSETS[m['relative']])
                for m in _YEAR_WORD.finditer(text)]

    question = calendar_request(question)
    if (span := civil_lookup(question)) and span[0] in focuses:
        return {span[0]: [span[1]]}
    year_mentions = years(question)
    targets = {}
    if 'year' in focuses and year_mentions:
        targets['year'] = [(y,1) for _,y in year_mentions]
    if 'year' in focuses and not year_mentions and _WHICH_YEAR.search(question):
        targets['year'] = [(y,1) for y in range(now.year,now.year+5)]
    if 'month' in focuses and not re.search(r'农历|阴历|闰月',question):
        default_year = now.year
        inherited = False
        if not year_mentions and (_FOLLOW.search(question) or len(question.strip()) <= 14 or _BY_MONTH.search(question)):
            for row in reversed(recent):
                if row['role'] != 'user':
                    continue
                text = period_text(row['content'])
                previous = {y for _,y in years(text)}
                if len(previous) == 1:
                    default_year = previous.pop()
                    inherited = True
                    break
                if previous or not (_BY_MONTH.search(text) or _MONTH_WORD.search(text) or '流月' in text):
                    break
        if _BY_MONTH.search(question) or ('流月' in question and (year_mentions or inherited)
                                          and not _MONTH_WORD.search(question)
                                          and not re.search(r'当前|现在|这个流月|此刻', question)):
            annual = list(dict.fromkeys((y,1) for _,y in year_mentions)) or [(default_year,1)]
            return {'year':annual[:6], 'solar_months':annual[:6]}
        months = []
        for m in _MONTH_WORD.finditer(question):
            if m.start() and question[m.start()-1].isdigit():
                continue
            if m['number']:
                n = m['number']
                month = int(n) if n.isdecimal() else _MONTH_NUMBERS.index(n)+1
                year = next((v for pos,v in reversed(year_mentions) if pos < m.start()),default_year)
            else:
                word = m['relative']
                offset = word.count('下')-word.count('上')
                year, zero_based_month = divmod(now.year*12 + now.month-1 + offset,12)
                month = zero_based_month + 1
            if offset := _month_step(question, m.end()):
                year, zero_based_month = divmod(year * 12 + month - 1 + offset, 12)
                month = zero_based_month + 1
            months.append((year,month))
        if months:
            targets['month'] = months
    return {k:list(dict.fromkeys(v))[:12] for k,v in targets.items()}


def local_memory(memory, zone):
    """Display message times in the observation zone without changing stored history."""
    def local_row(row):
        if not row.get('at'):
            return row
        try:
            return dict(row,at=instant(row['at']).astimezone(zone).isoformat())
        except ValueError:
            # Older messages can have placeholder timestamps. Retain the content.
            return {k:v for k,v in row.items() if k != 'at'}

    result = memory.copy()
    for key in ('archive','current_thread','past_excerpts'):
        if key in memory:
            result[key] = [local_row(row) for row in memory[key]]
    return result


def term_window(at, kind):
    period = reading_context.calendar_periods(at).get(kind)
    if not period:
        return {'status':'unavailable'}
    pillar, start, end = period
    return {'ganzhi':pillar, **reading_context._boundaries(start, end, at.tzinfo)}


def month_progress(at, window):
    """Compare elapsed seconds to the full interval in the observation zone."""
    start = at.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    end = (start+timedelta(days=32)).replace(day=1)
    def describe(begin, finish):
        elapsed = at.timestamp()-begin.timestamp()
        total = finish.timestamp()-begin.timestamp()
        state = '未过半' if elapsed*2 < total else '恰好过半' if elapsed*2 == total else '已过半'
        return f'经过约{elapsed/86400:.1f}天，全长约{total/86400:.1f}天，{state}。'
    civil = f'公历{at.month}月' + describe(start,end)
    if 'starts_at' not in window:
        return civil
    return civil + f"节气月{window['ganzhi']}" + describe(
        datetime.fromisoformat(window['starts_at']),datetime.fromisoformat(window['until_exclusive']))


def _festival_years(text, recent, now):
    """Resolve an undated holiday in the user's local calendar."""
    upcoming = re.search(r'(?:下一?个|下一?次|即将到来|将至|快到|接下来)的?(春节|除夕)',text)
    if upcoming and str(now.year) in luck_periods.lunar_months():
        day = luck_periods.birth_date(dict(calendar='lunar',year=now.year,month=1,day=1))
        if upcoming[1] == '除夕':
            day -= timedelta(days=1)
        return [now.year + 1 if now.date() >= day else now.year]
    if recent and (_FOLLOW.search(text) or re.match(r'^(?:春节|除夕)(?:呢|那天)',text)):
        prior = next((row for row in reversed(recent) if row['role']=='user'),None)
        if prior and re.search(r'春节|除夕',prior['content']):
            previous = period_text(prior['content'])
            at = instant(prior['at']).astimezone(now.tzinfo) if prior.get('at') else now
            targets = calendar_targets(previous,[],['year'],at)
            return [y for y,_ in targets.get('year',[])] or _festival_years(previous,[],at)
    return [now.year]


def calendar_context(question, recent, now):
    """Public calendar facts, independent of the selected chart and any GX observation."""
    text = period_text(question)
    facts = calendar_basis(question, recent, now)
    if facts:
        if not facts['timezone']:
            return facts
        now = now.astimezone(ZoneInfo(facts['timezone']))
    if not (_YEAR_WORD.search(text) or _MONTH_WORD.search(text) or any(name in text for name in reading_context.TERM_NAMES)
            or re.search(r'节气|交节|春节|除夕|干支|流[年月]|[子丑寅卯辰巳午未申酉戌亥]月|年柱|月柱|什么年|什么月',text)):
        return facts
    facts.update({kind:term_window(now,kind) for kind in ('year','month')})
    if re.search('过半|一半|大半|半个?月|月中|进度|过了几天|剩[下余多几]',text):
        facts['month_progress'] = month_progress(now,facts['month'])
    targets = calendar_targets(text,recent,['year','month'],now)
    # March lies unambiguously after Lichun. Keep the full term interval, even
    # when the chart's civil_window clips it to December 31.
    years = [y for y,_ in targets.get('year',[])]
    holidays = re.search(r'春节|除夕',text)
    if holidays and not years:
        years = _festival_years(text,recent,now)
    if years:
        facts['solar_years'] = {str(y):term_window(now.replace(year=y,month=3,day=1),'year') for y in years}
    # This public calendar sees plain messages, not the account's checked
    # period. Do not attach a guessed year to an elliptical replacement
    # after a shift. The chart supplies the actual civil interval.
    if (recent and not _YEAR_WORD.search(text) and len(targets.get('month', ())) == 1
            and (token := _MONTH_WORD.search(text))
            and (_SELECTED_MONTH.search(text[:token.start()]) or
                 (token['number'] and any(_MONTH_MOVE.search(row['content'])
                                          for row in recent if row['role'] == 'user')))):
        targets.pop('month')
    for year,month in targets.get('month',[]):
        if (year,month) != (now.year,now.month):
            first = now.replace(year=year,month=month,day=1)
            facts.setdefault('civil_months',{})[f'{year:04}-{month:02}'] = [
                term_window(first,'month'), term_window(first.replace(day=20),'month')]
    if holidays:
        for year in years:
            if str(year) not in luck_periods.lunar_months():
                facts.setdefault('festivals',{})[str(year)] = {'status':'unavailable'}
                continue
            festival = luck_periods.birth_date(dict(calendar='lunar',year=year,month=1,day=1))
            for name,day in [('除夕',festival-timedelta(days=1)),('春节',festival)]:
                start = datetime.combine(day,datetime.min.time(),now.tzinfo)
                end = start + timedelta(days=1)
                rows = []
                while start < end:
                    periods = reading_context.calendar_periods(start)
                    if not periods:
                        break
                    change = datetime.fromtimestamp(reading_context.TERM_TIMES[periods['month'][2]],now.tzinfo)
                    rows.append({'from':start.isoformat(), 'year':periods['year'][0], 'month':periods['month'][0]})
                    start = change
                facts.setdefault('festivals',{})[str(year)+name] = {'date':day.isoformat(),'segments':rows}
    return facts


def civil_period(profile, layer, target, now):
    year, month = target
    name = f'{year}年' if layer == 'year' else f'{year}年{month}月'
    # Use a representative instant only to select the civil window. Its single
    # point, luck, and auxiliary readings must not appear as facts for the period.
    anchor = now.replace(year=year,month=month,day=15,hour=12,minute=0,second=0,microsecond=0)
    point = reading_context.build(profile,[layer],now=anchor)['periods'].get(layer,{})
    segments = point.get('civil_window',{}).get('segments',[])
    if not segments:
        return {'status':'unavailable','requested_period':name}
    result = {'status':'ready','requested_period':name,'civil_window':{'segments':segments}}
    if layer == 'year':
        # A civil year starts in the previous ganzhi year. Use the segment AFTER Lichun.
        result.update(pillar=segments[-1]['pillar'], interactions=segments[-1]['interactions'],
                      **term_window(anchor.replace(month=3),'year'))
    return result


def other_observation_day(question, now):
    from advisory_days import needs_day_anchor
    if needs_day_anchor(question):
        return True
    if re.search(r'明天|明日|明儿|后天|昨天|昨日|昨儿|前天|[上下](?:个?月|周|星期)|去年|明年',question):
        return True
    for date in _DATE.finditer(question):
        year, month, day = date.groups()[:3] if date.group(2) else date.groups()[3:]
        if (int(year or now.year), int(month), int(day)) != (now.year, now.month, now.day):
            return True
    return False


def narrative_facts(profile, native, observation, focuses, routes, question, recent, now, report, *, analyze, clock):
    device_zone = observation_zone(observation)
    local = calendar_clock(question, recent, now)
    changed_zone = local is not None and local.tzinfo != now.tzinfo
    if changed_zone:
        now = local
    zone = now.tzinfo
    question = period_text(question)
    span = civil_lookup(question)
    periods = [key for key in focuses if key in _NARRATIVE_PERIODS]
    if 'month' in periods and isinstance(routes.get('_continued_month'), tuple):
        span = ('month', routes['_continued_month'])
        targets = {'month': [span[1]]}
    else:
        targets = calendar_targets(question,recent,periods,now)
    month_only = ((MONTH_RANGE.search(question) or adjacent_month(question)) and not DAILY_DETAIL.search(question)
                  and not re.search(r'流年|全年|整年|大运', question))
    if (len(targets.get('month', [])) == 1
            and (month_only or any(DECLINED_YEAR.fullmatch(p) for p in re.split(r'[，,。；;！？!?]+', question)))):
        # A complete month is a single civil window. A year can qualify
        # its date without requesting an independent yearly reading.
        span = ('month', targets['month'][0])
        targets = {'month': targets['month']}
    if span and span[0] in focuses:
        # Never add the current GX observation to an exact requested window.
        periods = [span[0]]
        focuses = [key for key in focuses if key not in _NARRATIVE_PERIODS or key == span[0]]
    monthly_years = targets.pop('solar_months', [])
    other_windows = {k:v for k,v in targets.items() if span or len(v)>1 or
                     (k=='year' and (monthly_years or re.search(r'[12]\d{3}\s*年',question))) or
                     v[0] != (now.year,now.month if k=='month' else 1)}
    unavailable = []
    if routes.get('period_reference') == 'different':
        specified = routes.get('unavailable_periods')
        different = [p for p in periods if isinstance(specified,list) and p in specified] or periods
        unavailable = [p for p in different if p not in targets and not (monthly_years and p=='month')]
    if ('luck' in periods and 'luck' not in unavailable and
            re.search(r'(?:上|下|前|后)一?步.{0,2}(?:大运|运)|一生.{0,6}大运',question)):
        unavailable.append('luck')
    if ('month' in periods and 'month' not in unavailable and
            re.search(r'(?:农历|阴历|闰月).{0,12}月|闰[一二三四五六七八九十0-9]+月',question)):
        unavailable.append('month')
    short = [k for k in periods if k in ('day','hour')]
    if short:
        if local is None or changed_zone or other_observation_day(question,now):
            unavailable.extend(k for k in short if k not in unavailable)
        elif 'hour' in short and _OTHER_TIME.search(question) and 'hour' not in unavailable:
            unavailable.append('hour')
    usable = [key for key in focuses if key != 'favorable' and key not in other_windows
              and not (monthly_years and key == 'month')
              and (key not in unavailable or key == 'luck')]
    flow = observed_at = None
    if (local and not changed_zone and set(usable) & _NARRATIVE_PERIODS.keys() and isinstance(native,dict) and native.get('samples')
            and profile and profile.get('hour_known') is True):
        # Only use a supplied flow when GX matched the sample back to this
        # account's saved pillars and independently echoed its time and pillars.
        if report is None:
            try:
                report = analyze(profile,native)
            except Fault as error:
                if error.status < 500:
                    raise
        if report and report.get('current'):
            sample = native['samples'][0]
            observation_time = clock(timezone.utc).astimezone(now.tzinfo)
            _, problem = observation_label(sample['at'],observation,observation_time,
                                           flow_hour=sample['pillars']['hour'])
            if not problem and (not short or device_zone):
                flow, observed_at = sample['pillars'], sample['at']
    facts = reading_context.build(profile, usable, flow=flow, observed_at=observed_at, now=now)
    if any(k in unavailable for k in ('day','hour')):
        # A simultaneous current year/month lookup can have a valid sample, but
        # its short pillars are not observations of the requested other time.
        facts.pop('observation',None)
    if periods:
        facts['calendar_timezone'] = zone.key
        facts['timezone_basis'] = ('unresolved' if local is None else 'user_calendar' if changed_zone
                                   else 'device_observation' if device_zone else 'beijing_fallback')
    if facts['status']=='ready':
        if 'chart' in focuses:
            facts['reading_notes'] = reading_notes.references(facts['natal'])
        for layer, requested in other_windows.items():
            windows = [civil_period(profile,layer,target,now) for target in requested]
            facts['periods'][layer] = windows[0] if len(windows)==1 else {'status':'comparison','windows':windows}
        # A named current month already has complete segments. Preserve its
        # label so that the next turn can move from it like any other month.
        active = facts['periods'].get('month', {})
        if (targets.get('month') == [(now.year, now.month)] and active.get('status') == 'ready'
                and active.get('civil_window')):
            active['requested_period'] = f'{now.year}年{now.month}月'
        if monthly_years:
            windows = [reading_context.solar_months(year,zone,facts['natal']) for year,_ in monthly_years]
            facts['periods']['month'] = windows[0] if len(windows)==1 else {'status':'comparison','windows':windows}
        if _WHICH_YEAR.search(question) and not _YEAR_WORD.search(question) and 'year' in targets:
            facts['comparison_years'] = [year for year,_ in targets['year']]
    neighboring_luck = re.search(r'(?:上|下|前|后)一?步.{0,2}(?:大运|运)',question)
    if 'luck' in unavailable and neighboring_luck and facts.get('periods',{}).get('luck',{}).get('timeline'):
        facts['requested_other_luck'] = True
        unavailable.remove('luck')
    if 'luck' in periods and re.search(r'起运|(?:几岁|多少岁).{0,12}(?:大运|交运|换运)|第一步.{0,4}运|交运年龄',question):
        timeline = facts.get('periods',{}).get('luck',{}).get('timeline')
        if timeline and timeline.get('first_starts_at'):
            facts['first_luck'] = {k:timeline[k] for k in ('direction','first_starts_at','timezone') if k in timeline}
            if ('luck' not in unavailable and routes.get('chart_request') == 'self'
                    and not routes.get('selected_chart') and re.search(r'几岁|多少岁|交运年龄', question)):
                # A birthday and a transition need not fall in the same order
                # every year. Reuse the checked local-age schedule at this instant.
                schedule = luck_periods.luck_schedule(profile, now, expected_luck=flow['luck'])
                if schedule and schedule['first_starts_at'] == timeline['first_starts_at']:
                    facts['first_luck']['age_in_completed_years'] = schedule['first_age']
                    for row in schedule['periods']:
                        if row['starts_at'] == timeline['next']['starts_at']:
                            timeline['next']['age_in_completed_years'] = row['start_age']
                            break
        elif not profile or not all(profile.get(k) for k in ('year','month','day')):
            facts['first_luck'] = ('本次只给了干支，没有可换算的出生年月日。'
                                   '算起运岁月或区间还需公历或农历出生日期、出生时间范围、当地时区及排运性别，'
                                   '再按顺逆量到相应的节。不要从四柱倒推出唯一日期，不凭天色选时辰。')
    if 'luck' in unavailable:
        facts.get('periods',{}).pop('luck',None)
        facts.pop('observation',None)
    if unavailable:
        facts['unavailable_periods'] = unavailable
    return facts
