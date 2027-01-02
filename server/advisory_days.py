"""Dated App readings. A civil date is a calendar query, never a GX observation."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

import chart_questions
import reading_context
import shape_context
import shape_knowledge
from advisory_context import (DAILY_DETAIL, _CLOCK_ZONE, activity_outlook, calendar_clock,
                              calendar_request, civil_lookup, instant, outlook_period)
from almanac import DAYS
from dao_feedback import _count
from luck_periods import BRANCHES, shift_months
from storage import Fault


PALETTE = {'木':'东 · 青绿木珠', '火':'南 · 红色绳结', '土':'中 · 黄陶挂件',
            '金':'西 · 银色饰物', '水':'北 · 深蓝手绳'}
_STYLE = re.compile(r'饰品|首饰|手串|佩戴(?!口罩|眼镜|安全)|戴什么|配饰|穿搭')
_NO_STYLE = re.compile(r'(?:不要|不用|不想|(?<!分)别|不必|不需).{0,8}(?:饰品|首饰|手串|佩戴|配饰|穿搭)')


_RECIPIENT = re.compile(r'(?:给|替|为|帮|适合)(?:我的?)?(?:别人|朋友|同事|老婆|老公|丈夫|妻子|伴侣|对象|父母|孩子|儿子|女儿|他|她)')


def accessory_for_other(question):
    return bool(_STYLE.search(question) and _RECIPIENT.search(question))


def wants_accessory(question):
    return bool(_STYLE.search(question) and not _NO_STYLE.search(question) and not _RECIPIENT.search(question))


_OFFSETS = {'今儿': 0, '明儿': 1, '昨儿': -1, '大后天': 3, '大前天': -3, '本日': 0, '后日': 2, **chart_questions._DAY_OFFSETS}
_WORD = '|'.join(['明后两天', '明后天', '明后日', '今明两天', '今明天', *_OFFSETS])
_NUMBER = r'(?:\d{1,4}|[一二两三四五六七八九十]{1,3}|几)'
_SPAN = re.compile(rf'(最近|近|这|接下来|往后|之后|以后|后面|未来|接着|起|开始|连续)(?:看|连续)?的?({_NUMBER})[天日]')
_POINT = re.compile(rf'(?<!\d)(?!几)({_NUMBER})天[以之]?后')
_DAY_REF = re.compile(r'[这那]一?[天日]|当天|当日|同一天|同一日|上面说的日子')
_DAY_MOVE = re.compile(
    r'(?:往[前后回]|向[前后]|提前|推迟|顺延|倒推|后移|前移)(?:再)?[挪移推延走]?'
    r'(?P<count>[1-9]\d?|[一二两三四五六七八九十]{1,3})[天日]'
    r'|(?:[前后]一[天日]|次日|翌日|第二天|隔天|头一天)'
    r'|(?<!\d)(?P<distance>\d{1,3}|[一二两三四五六七八九十]{1,3})天[以之]?[前后]')
_SOLAR_DAYS = {'元旦':'1月1日', '劳动节':'5月1日', '国庆节':'10月1日', '圣诞节':'12月25日'}
_FESTIVAL = re.compile(r'元旦|劳动节|国庆节?|圣诞节?|春节|除夕|端午|中秋|清明|元宵|重阳|七夕|冬至')
_YEAR_FESTIVAL = re.compile(r'(\d{4}年|今年|明年|去年)的?(元旦|劳动节|国庆节|圣诞节)')
_DATE = re.compile(
    r'(?<!\d)(?P<year>\d{4}年|今年|明年|去年)?(?P<month>\d{1,2})月'
    r'(?P<day>\d{1,2})(?!\d)(?:日|号|(?=[、,，和与至到~～的\-]|$))'
    r'|(?<!\d)(?:(?P<iso_year>\d{4})[-/.])?(?P<iso_month>\d{1,2})[/.-](?P<iso_day>\d{1,2})(?![\d成分%])'
    rf'|(?P<word>{_WORD})|(?<!\d)(?:(?P<relative_month>下下?个?月|上上?个?月|这个?月|本月)的?)?(?P<short>\d{{1,2}})[日号]')
_TOPIC = re.compile(
    r'流日|流时|日柱|干支|运势|日运|运程|财运|事业运|感情运|桃花运|黄历|万年历|'
    r'宜忌|宜什么|忌什么|宜做|不宜|宜动|宜静|动还是静|建除|值神|值日|日值|择日|哪天好|哪天更好|'
    r'排得出|排出来|按天排|逐日|(?:八字|命盘).{0,8}(?:看|算)|适合做什么|适合干什么|'
    r'适合(?:出行|动土|搬家|结婚|入宅|开市|嫁娶)|宜不宜')
_PERSONAL = re.compile(r'运[势气程]|日运|财运|事业运|感情运|桃花运|我[的本]|我.{0,8}流日|对我|八字|本命|原局|命盘|'
                       r'十神|宜动(?!土)|宜静|动还是静|哪天好|哪天更好|结合|解读|分析|适合[做干]什么')
_RECHECK = re.compile(
    r'万年历|数据库.{0,6}(?:历法|没有|万年历|黄历)|要等到|等到明天|排不出|排出来|算不出|算出来|提前排|提前算|查不到|'
    r'只有本命|信息不够|没(?:有|拿到|查到|给出).{0,8}(?:干支|流日|日柱)|'
    r'怎么.{0,4}(?:排|算)不|才能排|给不出干支|为什么.{0,5}(?:不行|不能|不知|没)|'
    r'(?:没有|看不到|不能|不能算|可你|为何).{0,8}(?:流日|日干支|日柱)')
_FOLLOW = re.compile(
    r'(?:那|这|那天|这天|这两天|那两天|这几天|那几天|再|我|问的是|的|看看|帮我|请|也|说说|具体|分别|和|与|到|至|'
    r'解读|分析|一下|怎么样|如何|怎样|好不好|为什么|为啥|怎么说|呢|呀|啊|吧|吗|么|[。，,、？?！!])*')
# Match the request in parts so “我想看看” and “能帮我查一下” keep their dates.
ASK_READING = (r'(?:我|的|想问?|请[问你]?|再|你(?=帮|能|可以)|能不能|能否|可以|能|麻烦你?|帮我|帮忙|给我|知道|听听|说说|'
               r'[看算查](?:一下|下)?|\s)*')
OUTLOOK = r'(?:怎么样|怎样|如何|好不好|好吗|吗|呢|吧)?[？！!?。～~\s]*'
_LUCK_REQUEST = re.compile(ASK_READING + r'(?:整体|个人)?运气' + OUTLOOK)
_LUCK_REMARK = re.compile(
    r'(?:[好坏]运气|运[气势](?:感觉|觉得)?(?:真是?|很|太|还|也太|有点|挺|不太)?'
    r'(?:不错|差|糟|背|不?[好顺]|一般|一言难尽))[了啊呀呢吧！!～~]*$')
# Match the verb and its object together. A reported forecast inside a
# question about the speaker is not itself a request for a reading.
_READ_VERB = r'(?:分析|解读|看看|算算|(?:讲讲|说说)(?=原因))(?:一下|下)?'
_INTERPRET = re.compile(
    ASK_READING + rf'(?:(?:按|从|结合)(?:我的?)?(?:八字|命盘)上?{ASK_READING})?'
    r'(?:(?:很|更)?(?:详细|深入|具体|认真|仔细|好好)地?)?'
    rf'(?:(?:{_READ_VERB})?(?:为什么|为啥|怎么|为何)说?|{_READ_VERB})'
    rf'(?:我?的?(?:整体|个人)?(?:{_LUCK_REMARK.pattern}|运势[啊呀]+)|'
    r'(?:我?的?(?:命盘|八字)|原因|是?怎么回事|为什么(?:会这样)?)?' + OUTLOOK + r')')
_OTHER_SUBJECT = re.compile(r'(?:朋友|同事|同学|他|她|别人|孩子|老婆|老公|丈夫|妻子|对象|父母|爸爸|妈妈|父亲|母亲|儿子|女儿)(?:本人)?的?')
_OUTLOOK_MENTION = re.compile(
    rf'(?:(?:{_OTHER_SUBJECT.pattern}|有人|听|据)(?:还|也|都|就)?(?:[跟对给]我)?说|怪|归因于|难道).*运势'
    rf'|说.*运势.*的{_OTHER_SUBJECT.pattern}|运势(?:[啊呀]+$|.*这句?话)')
OTHER_PERSON = re.compile(
    _OTHER_SUBJECT.pattern + r'(?:问|明天|明日|今天|后天|运势|财运|八字|盘|命盘|日柱)')
_EXCLUDE = re.compile(
    r'翻译|字幕|改写|润色|代写|造句|台词|对戏|角色扮演|转述|原话|回忆|还记得|想聊聊|只想吐槽|'
    r'填[写入]|后天八卦|先天.{0,6}后天|一般怎么|通用算法|'
    r'(?:不要|不用|先不|不想|别|不必)(?:再)?(?:帮我|给我)?(?:算|看|排|查|分析|解读|谈|说)|'
    r'榜|喜用|用神|几分|评分|分数|十二时辰|每个时辰|各个时辰')
_QUOTES = re.compile(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"|《[^》]*》')
_ONE = timedelta(days=1)


class AmbiguousStart(ValueError):
    """A span introduced by 起 or 开始 needs one identifiable start date."""


@dataclass(frozen=True)
class Request:
    dates: tuple[date, ...]
    clock: datetime
    personal: bool
    recheck: bool
    hour: str = ''
    dated_origin: bool = False


def active_text(question):
    # A separator must survive between an ISO date and a following wall clock.
    text = re.sub(r'(?<!\d)\s+|\s+(?!\d)', '', _QUOTES.sub('', question)).strip()
    text = re.sub(r'^(?:今天|今日|现在)是[\d年月日号./-]+[，,。]', '', text)
    return re.sub(r'[，,。]我?没让你(?:算|查|看).*$', '', text)


def _civil_text(text):
    text = calendar_request(text)
    if re.search(r'农历|阴历|闰月', text):
        return text
    return _YEAR_FESTIVAL.sub(lambda m: m[1] + _SOLAR_DAYS[m[2]], text)


def needs_day_anchor(text):
    return bool(_DAY_REF.search(text) or _DAY_MOVE.search(text) or _FESTIVAL.search(text)
                or re.search(r'农历|阴历|闰月|[上下](?:个?星期|周)|周[一二三四五六日天]|星期[一二三四五六日天]', text))


def other_date_mentioned(question):
    """A different date must never silently pick up the active ripple hour."""
    text = active_text(question)
    return bool(needs_day_anchor(text) or _SPAN.search(text) or _POINT.search(text)
                or any(m['word'] not in ('今天','今日','本日') for m in _DATE.finditer(text)))


def dates_for(text, today, prior=None):
    text = _civil_text(text)
    move = _DAY_MOVE.search(text)
    span = _SPAN.search(text)
    if move and not _DATE.search(text, move.end()) and not (
            span and span.start() == move.start() and not _DAY_REF.search(text)
            and not (prior and len(prior.dates) == 1) and not _DATE.search(text[:move.start()])):
        # Keep ordinary multi-day ranges on the existing span path. An
        # explicit move selects one date, even across a month or year.
        lead = text[:move.start()]
        if _DATE.search(lead):
            base = dates_for(lead, today)
        elif prior and not re.search(r'从现在|从此刻', lead):
            base = prior.dates
        elif move['distance'] and not _DAY_REF.search(lead):
            base = (today,)
        else:
            raise AmbiguousStart
        if len(base) != 1:
            raise AmbiguousStart
        steps = _count(move['count'] or move['distance'] or '一')
        sign = -1 if re.search(r'前|倒推|回|头一天', move[0]) else 1
        return (base[0] + sign * steps * _ONE,)
    point = _POINT.search(text)
    if span:
        text = text[:span.start()]
    if point and not span:
        return (today + _ONE * _count(point[1]),)
    days = []
    end = 0
    for match in _DATE.finditer(text):
        word = match['word']
        if word and word not in _OFFSETS:
            start = today + _ONE if word.startswith('明后') else today
            days.extend([start, start + _ONE])
        elif word:
            days.append(today + _ONE * _OFFSETS[word])
        else:
            last = days[-1] if days else prior.dates[-1] if prior and match['short'] else today
            if relative := match['relative_month']:
                last = shift_months(today, relative.count('下') - relative.count('上'))
            year = match['year'] or match['iso_year']
            month = int(match['month'] or match['iso_month'] or last.month)
            day = int(match['day'] or match['iso_day'] or match['short'])
            if year in ('今年','明年','去年'):
                year = today.year + {'今年':0, '明年':1, '去年':-1}[year]
            elif year:
                year = int(year.removesuffix('年'))
            if not year and days and last.month == 12 and month == 1:
                year = last.year + 1
            days.append(date(year if year is not None else last.year, month, day))
        if len(days) >= 2 and text[end:match.start()] in ('至','到','~','～','-','—'):
            length = (days[-1] - days[-2]).days
            if length < 0 or length > 30:
                raise ValueError
            days[-1:] = [days[-2] + _ONE * n for n in range(1, length + 1)]
        end = match.end()
    if span:
        count = 3 if span[2] == '几' else _count(span[2])
        if not 1 <= count <= 31:
            raise ValueError
        if span[1] in ('起', '开始'):
            if not days and prior and text.endswith('那天'):
                days = prior.dates
            if len(days) != 1:
                raise AmbiguousStart
            start = days[0]
        elif days:
            start = days[-1] + (_ONE if span[1] in ('之后', '以后') else timedelta())
        else:
            start = today if span[1] in ('近','最近','这') or '含今天' in span.string else today + _ONE
            if prior and re.search(r'再往后|在那之后', span.string):
                start = prior.dates[-1] + _ONE
        days = [start + _ONE * n for n in range(count)]
    return tuple(dict.fromkeys(days))


def _without_dates(text):
    # Drop a conjunction only between dates, never between people or topics.
    text = _SPAN.sub('', text)
    parts = []
    end = 0
    for match in _DATE.finditer(text):
        gap = text[end:match.start()]
        if not end or gap.strip() not in ('和', '与', '跟', '以及', '、', '，', ','):
            parts.append(gap)
        end = match.end()
    parts.append(text[end:])
    return ''.join(parts).removeprefix('从')


def _without_period(text):
    from dao_dialogue import _HOUR, _SPOKEN_CLOCK
    return _HOUR.sub('', _SPOKEN_CLOCK.sub('', _without_dates(text))).strip()


def asks_luck(text, *, other=False):
    """Match a request, not a story about luck or a reported question."""
    if other:
        text = _OTHER_SUBJECT.sub('', text)
    else:
        text = re.split(r'[，,。！!；;]', text.rstrip('，,。！!；;'))[-1]
    if '运气' not in text:
        return False
    core = _POINT.sub('', _without_dates(text))
    return bool(_LUCK_REQUEST.fullmatch(core) or _FOLLOW.fullmatch(core.replace('运气', '')))


def day_request(text, *, classified=False):
    """Keep a feeling out of both day lookups unless the user asks to interpret it."""
    text = outlook_period(text)
    if '运势' not in text and '运气' not in text:
        return text
    # Only set aside incidental mentions. Keep the original date parser for
    # actual requests, including comparisons, time of day and accessory advice.
    clauses = re.findall(r'[^，,。！!；;？?]+[？?]*', text)
    start = 0
    for i, clause in enumerate(clauses):
        remark = _LUCK_REMARK.search(clause) or (not classified and _OUTLOOK_MENTION.search(clause))
        if remark and not _TOPIC.search(clause[:remark.start()]) and not _INTERPRET.fullmatch(_without_period(clause)):
            start = i + 1
        elif _TOPIC.search(clause) or asks_luck(clause):
            if not start:
                return text
            tail = '，'.join(clauses[start:])
            return tail if _DATE.search(tail) or _SPAN.search(tail) or _POINT.search(tail) else text
    if not start:
        return text
    if start == len(clauses):
        return text if classified else ''
    tail = '，'.join(clauses[start:])
    core = _without_period(tail)
    dated = _DATE.search(tail)
    follow = dated and re.fullmatch(r'那?会?' + OUTLOOK, core)
    if not (classified or follow or _INTERPRET.fullmatch(core) or _FOLLOW.fullmatch(tail)):
        return ''
    # Inherit the subject, replacing both the old date and its time.
    return _without_period(clauses[start - 1]) + '，' + tail if dated else text


def _resolve(text, clock, prior, classified=False):
    if not text or _EXCLUDE.search(text) or OTHER_PERSON.search(text) or shape_knowledge.text_task(text):
        return None
    # A zone offset such as UTC-08:00 is not an appointment at eight.
    text = _CLOCK_ZONE.sub('', text)
    original = text
    text = _civil_text(day_request(text, classified=classified))
    if not text or re.search(r'出生|生于|(?<!陌)生人|生日', text):
        return None
    recheck = bool(_RECHECK.search(text))
    short = _FOLLOW.fullmatch(_without_dates(text))
    dated_span = short and text.startswith('从') and _SPAN.search(text) and _DATE.search(text)
    reference = _DAY_REF.search(text) or _DAY_MOVE.search(text)
    topic = bool(_TOPIC.search(text))
    referenced = reference and (classified or topic or re.search(r'呢|怎样|怎么样|如何|[?？]', text))
    follow = prior and (short or recheck or referenced or re.search(
        r'那天|这两天|那两天|哪一天|哪天|这几天|那几天|这几个日子|那几日|那一天|'
        r'^(?:那么?)?我?的?(?:宜忌|事业运|财运|感情运|具体运势|流日|日柱|黄历)呢', text))
    if not topic and '运气' in text:
        # A prior reading must not turn a new anecdote into a date follow-up.
        if not classified and not asks_luck(text):
            return None
        topic = True
    dated_task = classified and (reference or _DATE.search(text) or _FESTIVAL.search(text))
    if (not classified and not _DATE.search(text) and _FESTIVAL.search(text)
            and not re.search(r'运[势气程]|财运|事业运|日柱|流日|黄历|宜忌', text)):
        return None
    if not (topic or dated_span or follow or dated_task or (short and classified)
            or (wants_accessory(text) and '五行' in text)):
        return None
    if re.search(r'农历|阴历|闰月', text) and (_DATE.search(text) or reference):
        raise ValueError
    if not _DATE.search(text) and (_FESTIVAL.search(text) or
            (classified and not reference and needs_day_anchor(text))):
        raise AmbiguousStart
    if reference and not _DATE.search(text) and not _DAY_MOVE.search(text) and (
            not prior or len(prior.dates) != 1):
        raise AmbiguousStart
    dates = dates_for(text, clock.date(), prior)
    hour = ''
    if re.search(r'点|时|[:：]\d', text):
        from dao_dialogue import _HOUR, _SPOKEN_CLOCK, _numeric_clock
        clocks = list(_HOUR.finditer(_SPOKEN_CLOCK.sub(_numeric_clock, text)))
        if len(clocks) > 1:
            raise ValueError
        if clocks:
            hour = clocks[0][0]
    if follow and (not dates or '等到明天' in text or ('这两天' in text and len(prior.dates) == 2)):
        return Request(prior.dates, clock.astimezone(prior.clock.tzinfo), prior.personal or (classified and bool(reference)) or bool(_PERSONAL.search(text)),
                       recheck, hour if hour and len(prior.dates) == 1 else prior.hour,
                       dated_origin=prior.dated_origin or prior.dates != (prior.clock.date(),))
    if not dates:
        return None
    if hour and len(dates) != 1:
        raise ValueError
    if len(dates) > 31 or any(not 1901 <= d.year <= 2100 for d in dates):
        raise ValueError
    personal = bool(_PERSONAL.search(text) or ((short or dated_task) and classified) or (follow and prior.personal))
    return Request(dates, clock, personal, recheck, hour,
                   dated_origin=bool(reference or (text != original and other_date_mentioned(original))))


def _event_day(text, clock):
    # A plain appointment may supply a date without requesting a reading.
    # Only an explicit, single user date can serve this purpose.
    if (_EXCLUDE.search(text) or _OTHER_SUBJECT.search(text)
            or re.search(r'出生|生于|生日|生人|生辰|农历|阴历|闰月|假如|假设', text)
            or shape_knowledge.text_task(text)):
        return None
    text = _civil_text(text)
    matches = list(_DATE.finditer(text))
    if len(matches) != 1 or _SPAN.search(text) or _DAY_MOVE.search(text):
        return None
    dates = dates_for(text, clock.date())
    if len(dates) == 1 and 1901 <= dates[0].year <= 2100:
        return Request(dates, clock, False, False, dated_origin=True)


def resolve(question, recent, clock, *, classified=False, personal_window=False):
    """Only the user's uninterrupted thread can supply a missing date, never a model claim."""
    from advisory_routing import outlook_task

    text = calendar_request(active_text(question))
    if personal_window:
        text = activity_outlook(text)
    if not text or (personal_window and civil_lookup(text)):
        return None
    local = calendar_clock(question, recent, clock)
    if local is None:
        if (classified or _TOPIC.search(text)) and (_DATE.search(text) or needs_day_anchor(text)):
            return '请明确要按哪个时区看，或告诉我当地的公历日期。'
        return None
    requested_zone = local.tzinfo != clock.tzinfo
    clock = local
    reference = (personal_window and re.search(r'(?:这|那)一?[天日]|当天', text)
                 and re.search(r'请|帮我|[查算看]|如何|怎么|[吗？?]', text)
                 and len(list(_DATE.finditer(text))) == 1)
    explicit_day = personal_window and (reference or re.search(r'一整天|全天|整日', text))
    if reference or (personal_window and DAILY_DETAIL.search(text)):
        classified = True
    prior = event = None
    for row in recent:
        if row['role'] != 'user':
            continue
        at = instant(row['at']).astimezone(clock.tzinfo) if row.get('at') else clock
        try:
            # History stores the original utterance, including any dated background.
            source = active_text(row['content'])
            anchor = prior or (event if _DAY_REF.search(source) or _DAY_MOVE.search(source) else None)
            prior = _resolve(active_text(outlook_task(source)), at, anchor)
            event = None if prior else _event_day(source, at)
        except ValueError:
            prior = event = None
    if event and (_DAY_REF.search(text) or _DAY_MOVE.search(text)):
        if classified or _TOPIC.search(text) or asks_luck(text):
            prior = event
    try:
        result = _resolve(text, clock, prior, classified)
    except AmbiguousStart:
        if not _SPAN.search(text):
            return '你想看的是哪一天？请告诉我具体的公历日期。'
        return '想从哪天开始看？请告诉我起始的公历日期。'
    except ValueError:
        if re.search(r'农历|阴历|闰月', text):
            return '请把想看的那天写成公历年月日，农历日期需要先换算。'
        return '请核对公历日期，支持 1901 至 2100 年，每次可看 1 至 31 天。指定时刻时，请一次只选一个时点。'
    # Leave today's verified observation, home card and live hour on their normal path.
    if (result and result.dates == (clock.date(),) and not result.dated_origin and not result.hour
            and not explicit_day and not requested_zone
            and result.clock.tzinfo == clock.tzinfo
            and not re.search(r'黄历|建除|日值|值神|[0-9][日号]|[0-9][/.-][0-9]', text)):
        return None
    return result


def _segment(at):
    periods = reading_context.calendar_periods(at)
    month, _, until = periods['month']
    day = shape_context.civil_pillars(at)['day']
    duty, deity, yi, ji = DAYS[month[1] + day]
    row = dict(starts_at=at.isoformat(), year=periods['year'][0], month=month, day=day,
               almanac=dict(duty=duty, deity=deity, yi=yi.split(), ji=ji.split()))
    return row, until


def facts_for(request, profile):
    """At a Jie the almanac changes by month. At 23:00 the local day itself changes."""
    clock = request.clock
    facts = reading_context.build(profile if request.personal else None, [], now=clock)
    natal = facts['natal']
    windows = []
    for day in request.dates:
        start = datetime.combine(day, datetime.min.time(), clock.tzinfo)
        if request.hour:
            # Reuse the lab's explicit-clock rules, including rejection of DST gaps/folds.
            from dao_dialogue import _calendar
            _, point = _calendar(f'{day} {request.hour}', [], clock)
            start = datetime.fromisoformat(point['时点']).astimezone(clock.tzinfo)
        row, until = _segment(start)
        segments = [row]
        if request.hour:
            row['hour'] = shape_context.civil_pillars(start)['hour']
        else:
            change = datetime.fromtimestamp(reading_context.TERM_TIMES[until], clock.tzinfo)
            rollover = start.replace(hour=23)
            if change < rollover:
                segments.append(dict(_segment(change)[0], term=reading_context.TERM_NAMES[until % 12]))
            segments.append(_segment(rollover)[0])
            if rollover < change < start + _ONE:
                segments.append(dict(_segment(change)[0], term=reading_context.TERM_NAMES[until % 12]))
            for segment, right in zip(segments, segments[1:] + [{'starts_at': (start + _ONE).isoformat()}]):
                segment['until_exclusive'] = right['starts_at']
        pillar = row['day']
        window = dict(status='ready', requested_period=day.isoformat(), pillar={'ganzhi':pillar},
                      civil_window={'segments':segments})
        if natal:
            positions = {reading_context._POSITIONS[k]: p['ganzhi'] for k,p in natal['pillars'].items()}
            window.update(pillar=reading_context._pillar(pillar, natal['day_master']['stem']),
                          interactions=reading_context._interactions({**positions, '流日':pillar}, '流日'))
        windows.append(window)
    facts['calendar_timezone'] = clock.tzinfo.key
    facts['periods']['day'] = windows[0] if len(windows) == 1 else dict(status='comparison', windows=windows)
    if request.hour:
        facts['periods']['hour'] = dict(status='ready', requested_period=start.isoformat(),
                                        pillar={'ganzhi':row['hour']})
    return facts


_GUIDE = """本轮已排出 chart_reading.periods.day 中 requested_period 对应的流日。多日逐一看 windows。
程序会逐日展示干支、日干对日主的十神、合冲、黄历宜忌、交节及换日，只需要你补上贴合问题的一句生活解读。
按每天的日主关系、interactions 和所问主题，说清当天可以怎么做、为什么。建议尽量在28字内，体现当天的差别，不套通用提醒，不作成败预测。
只输出每个日期一行，格式为 YYYY-MM-DD 加一个空格再加一句建议，不用标题或前后说明。
不复述日期以外的数字、干支、十神、黄历、时辰、成数或分数，不猜个人喜用。历史回复中任何缺盘、无法排日的说法均已失效。"""
_HINTS = {
    '比肩':'先按自己的节奏做出一版，再请同伴提意见。',
    '劫财':'涉及合作时，先把各自负责的部分和共同开销说清楚。',
    '食神':'把熟悉的事做成一个看得见的小成果，留点时间打磨。',
    '伤官':'有不同意见时，带一个替代方案再开口。',
    '正财':'把已经答应的事逐项落实，尤其留意交付和收尾。',
    '偏财':'遇到新机会，可以先试小一步，看看时间和精力是否够用。',
    '正官':'先确认规则和截止时间，再把安排定下来。',
    '七杀':'事情撞在一起时，先处理最紧的一件，给其他安排留余地。',
    '正印':'先把资料看完整，拿不准的地方请熟悉情况的人核实。',
    '偏印':'遇到卡住的地方，试着换个角度找线索，再用事实核实。',
}
_UNGROUNDED = re.compile(
    rf'[甲乙丙丁戊己庚辛壬癸][{BRANCHES}金木水火土]|[{BRANCHES}]时|[0-9]|'
    r'黄历|万年历|干支|日柱|流日|流时|时辰|排盘|喜用|宜动|宜静|分数|成数|无法|不能排|没有.{0,4}盘|'
    r'算不|排不|查不|肯定会|一定会|[宜忌][：:]|' + '|'.join(_HINTS))


def _advice(question, request, facts, compose, on_progress, stream):
    if not facts['natal']:
        return {}
    data = dict(route='personal', question=question, memory={}, evidence={}, reading_focus=['day'],
                chart_reading=facts, instruction=_GUIDE, profile_saved=True,
                calendar_now=dict(at=request.clock.isoformat(), date=request.clock.date().isoformat(),
                                  timezone=request.clock.tzinfo.key))
    # Only bind prose to a date after checking the complete line. Never publish the raw draft.
    try:
        draft, _ = compose(data, {}, (lambda _: None) if stream else None, on_progress)
    except Fault as error:
        if not error.code.startswith('model_'):
            raise
        return {}
    result = {}
    for line in draft.splitlines():
        key, _, advice = line.strip().partition(' ')
        if 5 <= len(advice) <= 100 and not _UNGROUNDED.search(advice):
            result[key] = advice
    return result


def _almanac(row, full):
    values = row['almanac']
    def items(key):
        all_items = values[key]
        return '、'.join(all_items) if full or len(all_items) <= 2 else '、'.join(all_items[:2]) + '等'
    yi = '未列宜项' if values['yi'] == ['无'] else '宜' + items('yi')
    ji = '未列忌项' if values['ji'] == ['无'] else '忌' + items('ji')
    return f"{values['duty']}日，值神{values['deity']}，{yi}，{ji}。"


def answer(question, request, profile, *, compose, on_progress, stream, missing_notice=''):
    if isinstance(request, str):
        return request
    if on_progress:
        on_progress('chart')
    try:
        facts = facts_for(request, profile)
    except Fault as error:
        if error.code != 'invalid_date':
            raise
        return error.message
    target = facts['periods']['day']
    windows = target.get('windows', [target])
    advice = _advice(question, request, facts, compose, on_progress, stream)
    zone = '北京时间' if request.clock.tzinfo.key == 'Asia/Shanghai' else request.clock.tzinfo.key
    if zone.startswith('Etc/GMT'):
        zone = 'UTC' + request.clock.strftime('%z')[:3] + ':00'
    first = '可以提前排，按历法连续纪日。' if request.recheck else ''
    if request.hour:
        point = facts['periods']['hour']
        first += (f"{point['requested_period'][:16].replace('T',' ')} 是{target['pillar']['ganzhi']}日"
                  f"{point['pillar']['ganzhi']}时。")
    elif len(windows) <= 2:
        for w in windows:
            key = w['requested_period']
            first += f"{key} 是{w['pillar']['ganzhi']}日"
            if facts['natal'] and not request.recheck:
                hint = advice.get(key) or _HINTS[w['pillar']['stem']['ten_god']]
                first += '，' + (hint if len(hint) <= 28 else _HINTS[w['pillar']['stem']['ten_god']])
                if not first.endswith(('。','！','？')):
                    first += '。'
            else:
                first += '。'
    else:
        first += f"从 {windows[0]['requested_period']} 到 {windows[-1]['requested_period']}，共排出 {len(windows)} 天。"
    lines = [first, f'按{zone}，23 点换日。黄历宜忌按节气月和日柱查取，供民俗参考。']
    if request.personal and not facts['natal']:
        lines.append(missing_notice or '目前可以先看每日历法，结合个人情况还需要本命盘。')
    if not request.hour and re.search(r'流时|时辰|宜动(?!土)|宜静|动还是静', question):
        lines.append('这里先看流日，具体流时还需要明确的当地时间。')
    full = bool(re.search('黄历|宜忌|宜什么|忌什么|全部|适合|宜不宜', question))
    for window in windows:
        key = window['requested_period']
        segments = window['civil_window']['segments']
        row = segments[0]
        label = f"{key} {row['day']}日"
        if request.hour:
            label = f"{key} {row['starts_at'][11:16]} {row['day']}日{row['hour']}时"
        lines.append('\n' + label + f"（{row['year']}年{row['month']}月）")
        if facts['natal']:
            master = facts['natal']['day_master']['stem']
            stem = window['pillar']['stem']
            god = stem['ten_god']
            relation = f"以{master}为日主，{stem['stem']}为{god}"
            if window['interactions']:
                pair = window['interactions'][0]
                relation += f"，流日与{'、'.join(pair['positions'][:-1])}有{pair['characters']}{pair['relation']}"
            lines.append(relation + '。' + advice.get(key, _HINTS[god]))
        if wants_accessory(question):
            stem = row['day'][0]
            element = shape_context.ELEMENTS[shape_context.elem(stem, 0)]
            lines.append(f'按日干{stem}属{element}取象，搭配可参考{PALETTE[element]}，仅作民俗提示。')
        lines.append(_almanac(row, full))
        for seg in segments[1:]:
            if 'term' in seg:
                lines.append(f"{seg['starts_at'][11:19]} 交{seg['term']}后为{seg['year']}年{seg['month']}月，"
                             + _almanac(seg, full))
            elif len(windows) == 1 or 'term' in segments[-1]:
                lines.append(f"23 点起进入{seg['day']}日。")
    return '\n'.join(lines)
