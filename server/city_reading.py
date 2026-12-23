"""Local-hour plans for an explicitly chosen city, independent of the birthplace."""
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo

import advisory
import advisory_days
import lab_birth
import ripple_score
import shape_context
import shape_knowledge
from storage import Fault


def location(value):
    if value is None:
        return None
    place = lab_birth.regions()
    keys = ('country', 'province', 'city')
    if not isinstance(value, dict) or set(value) != set(keys):
        raise Fault(422, 'invalid_city', '请在设置中重新选择当前城市。')
    for field in keys:
        key = value[field]
        if not isinstance(key, str) or key not in place:
            raise Fault(422, 'invalid_city', '请在设置中重新选择当前城市。')
        place = place[key]
    # Districts in each catalogue city share a time zone. No address or GPS required.
    return value['city'], ZoneInfo(next(iter(place.values()))['zone'])


_HOURS = re.compile(r'(?:十二|12|每个|各个?|逐个|一天的?|全天的?|逐|分)时辰')
_CITY = re.compile(r'所在(?:的)?城市|当前城市|现居(?:地|城市)?|当地|我这里')
_PLANNING = re.compile(r'宜忌|[宜忌]做|排一下|排个|时辰表|给我排|逐时|不宜|应做|该做|做什么|怎么安排|运势|动静|宜动|宜静|方位|开运|吉凶|建议|推荐|安排表')
def request(question):
    if shape_knowledge.text_task(question) or re.search(
            r'出生|别人|朋友|同事|老婆|老公|伴侣|父母|孩子|儿子|女儿|对象|他[的在]|她[的在]|'
            r'(?:不用|不想|不要|(?<!分)别).{0,6}(?:时辰|城市)|解释.{0,4}十二时辰的含义', question):
        return False
    local = _CITY.search(question)
    accessory = advisory_days.wants_accessory(question)
    if _HOURS.search(question):
        return bool(_PLANNING.search(question) or accessory or local)
    if local and '时辰' in question and (_PLANNING.search(question) or accessory):
        return True
    # A multi-day reading with an accessory question still needs each day's chart.
    return bool(accessory and re.search(r'五行|喜用|时辰|方位|我的八字|当前城市|所在的?城市', question)
                and not advisory_days.other_date_mentioned(question))


# Suggestions are examples for planning. The only computed classification is the
# same daily/hourly alignment used by the home screen.
_ACTIONS = (
    ('记下灵感', '放下手机', '熬夜赶工'), ('写下备忘', '安心休息', '临时开工'),
    ('舒展身体', '慢慢醒神', '打乱作息'), ('出门走走', '列好清单', '匆忙出门'),
    ('敲定日程', '理清轻重', '多头开工'), ('沟通方案', '核对细节', '仓促答应'),
    ('约人午餐', '留点空闲', '排满午休'), ('推进一件事', '拆分任务', '频繁切换'),
    ('当面沟通', '整理思路', '急着反驳'), ('确认进度', '复盘收尾', '临时加码'),
    ('联系亲友', '安静读书', '勉强应酬'), ('准备明天', '放松休息', '熬夜刷屏'),
)
def style(profile, pillars):
    # Ask for the natal combination only. A single current sample cannot stand
    # for every hour or for another time zone.
    native = dict(schema='core-yongshen-input-0.1', input_origin='external_pillars',
                  pillars=pillars, samples=[])
    try:
        natal = advisory.analyze(profile, native)['natal']
    except Fault as error:
        if error.status < 500 and error.status != 429:
            raise
        return '这次没取到本命喜用，先按日常习惯搭配即可。'
    if not natal or not natal['alternatives']:
        return '本次没有可推荐的本命五行组合，饰品照喜好选即可。'
    choices = ['、'.join(f"{e}（{advisory_days.PALETTE[e]}）" for e in row['elements'])
               for row in natal['alternatives']]
    return ('本命喜用可参考' + '，或'.join(choices) +
            '。方位取五行象征，饰品只作搭配提醒。遇到非做不可的事，预留时间、再核对一遍比换方向更有用。')


def answer(question, city, profile, missing, now):
    if advisory_days.wants_accessory(question) and not re.search(r'时辰|方位|当地|城市', question):
        if missing:
            return advisory.birth_notice(missing), None
        return style(profile, shape_context.birth_chart(profile)[1]), None
    if not city:
        return '请先到「设置 → 当前城市」选你现在所在的城市，再来问我。出生地会保留原样。', None
    name, zone = city
    if missing:
        return advisory.birth_notice(missing), None
    clock = now.astimezone(zone)
    if re.search(r'下周|农历|阴历', question):
        return '请指定一个公历日期，例如「明天的十二时辰宜忌」。', None
    try:
        dates = advisory_days.dates_for(advisory_days.active_text(question), clock.date())
    except ValueError:
        return '这个公历日期不存在或超出范围，请再核对一下月份和日期。', None
    if len(dates) > 1:
        return '一次可以按一天排十二时辰。请指定一个公历日期，例如「明天的十二时辰宜忌」。', None
    target = dates[0] if dates else clock.date() + timedelta(days=int(clock.hour == 23))
    birth, pillars = shape_context.birth_chart(profile)
    if target < birth.date() or not 1901 <= target.year <= 2100:
        return '请选出生后、1901 至 2100 年内的公历日期。', None
    hours = []
    current = (clock.hour+1)//2 % 12
    midnight = datetime.combine(target, datetime.min.time(), zone)
    day = shape_context.civil_pillars(midnight)['day']
    header = f"{name}当地 {target:%Y年%m月%d日}，{day}日。"
    summary = None
    for i, (active, quiet, avoid) in enumerate(_ACTIONS):
        # Use local wall time, including on days when a DST transition changes elapsed time.
        at = midnight + timedelta(hours=2*i)
        flow = shape_context.civil_pillars(at)
        score = ripple_score.calculate(pillars, flow['day'], flow['hour'])
        advice = f'宜静，{quiet}' if score['settle'] else f'宜动，{active}'
        optional = active if score['settle'] else quiet
        note = f"{flow['hour']}时 · {advice}，忌{avoid}，可选{optional}"
        hours.append(f"{(2*i-1)%24:02}:00–{2*i+1:02}:00  {note}")
        if i == current and target == clock.date() + timedelta(days=int(clock.hour == 23)):
            summary = header + '现在是' + note + '。'
    if not summary:
        # Give one labelled example from the requested day, away from the 23:00 boundary.
        summary = header + '例如 ' + hours[5] + '。'
    lines = [f'{header}按当地钟表时间（{zone.key}），从前一天 23 点起算。']
    lines.extend(hours)
    lines.append('动静沿用首页的日时与本命配合度。可选项按精力取舍，作息以实际需要为准。')
    if advisory_days.wants_accessory(question) or '方位' in question:
        lines.append(style(profile, pillars))
    return summary, '\n'.join(lines)
