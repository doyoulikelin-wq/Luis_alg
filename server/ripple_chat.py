"""Explain a verified 清 reading without letting an implicit tag take over normal chat."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

import advisory
import advisory_days
import reading_context
import ripple_score
import shape_context as shape
import shape_knowledge
from storage import Fault

FIELDS = {'version','mode','profile_revision','observed_at','timezone','layer','screen',
          'day','pillar','clarity','settle'}


def now():
    return datetime.now(timezone.utc)


def is_card(value):
    return isinstance(value, dict) and value.get('layer') == 'ripple'


def _score(profile, at):
    birth, pillars = shape.birth_chart(profile)
    if at < birth:
        shape.invalid()
    flow = shape.civil_pillars(at)
    score = ripple_score.calculate(pillars, flow['day'], flow['hour'])
    return dict(score, pillars=pillars, **flow, observed_at=at.isoformat(), timezone=at.tzinfo.key,
                guidance='宜静' if score['settle'] else '宜动')


def validate(card, profile, revision):
    if card.get('profile_revision') != revision:
        raise Fault(409, 'profile_changed', '生辰资料已更新，请回到首页的动静卡片重新提问。')
    if (not is_card(card) or set(card) != FIELDS or type(card['version']) is not int or card['version'] != 2
            or card['screen'] != 'ripple' or card['mode'] not in ('implicit','explicit')
            or not isinstance(card['timezone'],str) or len(card['timezone']) > 80
            or type(card['settle']) is not bool or not isinstance(card['observed_at'],str)
            or not shape._ISO.fullmatch(card['observed_at'])):
        shape.invalid()
    zone = advisory.observation_zone(card)
    if not zone:
        shape.invalid()
    try:
        at = advisory.instant(card['observed_at']).astimezone(zone)
    except (OverflowError, ValueError):
        shape.invalid()
    if at > now() + timedelta(seconds=2):
        shape.invalid()
    result = _score(profile, at)
    expected = (result['day'], result['hour'], result['clarity'], result['settle'])
    if (card['day'], card['pillar'], card['clarity'], card['settle']) != expected:
        raise Fault(422,'ripple_mismatch','画面与当前命盘不一致，请回到首页的动静卡片重新提问。')
    return result


# Direct requests without an attachment and abbreviated replies to an actual reading.
_TOPIC = re.compile(r'清(?:不足|不到|约|是|为|了|有)?(?:[一二两三四五六七八九十几\d]+成|百分之)|清(?:的)?(?:成数|百分比)|'
                    r'清[、和与]?浊(?:值|度|比|分|算法|怎么|是|指|含义|判断|指数|[，。？?]|$)|(?:首页|生辰核|小组件|时辰).{0,8}清浊|(?<!不)宜[动静](?!物|态|脉|作|画|土)|(?:该|适合|宜)动还是(?:该|适合|宜)?静')
_LINK = re.compile(r'(?:那|那么|所以|你说的|这个|这|它|刚才|具体|到底|又|我|该|是|要|[，, ]){0,5}'
                   r'(?:现在|此刻|这会儿|为什么|为啥|什么意思|怎么办|该怎么做|怎么(?:理解|做|选|看|来|得出|判断|解释|算)(?:出?来)?|'
                   r'具体点|详细点|说人话|再说说|再详细点|如何计算|怎么计算|依据是什么|怎么算的|有啥用|有什么用|有什么依据)(?:一下|的|呢|吗|呀|啊|[？?。 ])*')
_CURRENT = re.compile(r'现在|当前|今天|此刻|这会儿|重新算|最新的')
_SKIP = re.compile(r'(?:先不|别|不要|不想|不用).{0,5}(?:清浊|宜动|宜静|看图|看盘|命盘)|水质|水样|浊度计|清浊音|声母|辅音')


_POINTER = re.compile(r'这杯水|这份清|要静多久|静到什么时候|为什么要[动静]|这个(?:时辰|成数|判断|读数)|'
                      r'那.{0,6}(?:该不该|能不能|要不要|怎么办)|(?:帮我|给我|为我)?(?:解读|解释|分析|解答)(?:一下)?这(?:个|张图|条)|'
                      r'这(?:个|里)是什么意思|该怎么做|先动还是先静|是动还是静')
_ACTION = re.compile(r'能不能|要不要|可以.{0,15}吗|适合|合适|该不该|是不是该|能.{1,8}吗|怎么办|怎么做|是否|先等等|先做什么|为什么|怎么看|解释一下|帮我解读')


@dataclass
class Reading:
    result: dict | None
    clock: datetime
    frozen: bool
    fallback: bool


def select(con, thread, question, profile, revision, missing, context, attachment, captured, removed):
    """A fresh selection is authoritative. A short reply follows the last actual reading."""
    if (shape_knowledge.text_task(question) or _SKIP.search(question)
            or re.search(r'万年历|黄历|日柱排不出|排出.{0,8}流日', question)
            or advisory_days.other_date_mentioned(question)):
        return None
    direct = bool(_TOPIC.search(question))
    pointer = bool(_LINK.fullmatch(question) or _POINTER.search(question))
    explicit = is_card(attachment) and attachment.get('mode') == 'explicit'
    if not (direct or pointer or explicit and _ACTION.search(question)):
        return None
    previous = None
    if not explicit and not removed and (not attachment or is_card(attachment)):
        previous = con.execute(
            "SELECT r.observed_at,r.timezone FROM messages m LEFT JOIN ripple_readings r "
            "ON r.answer=m.id AND r.revision=? WHERE m.conversation=? AND m.role='assistant' "
            "ORDER BY m.rowid DESC LIMIT 1", (revision,thread)).fetchone()
        if previous and not previous['observed_at']:
            previous = None
    if not (direct or explicit or previous):
        return None
    zone = advisory.observation_zone(context)
    if not zone and explicit:
        zone = advisory.observation_zone(attachment)
    if not zone and previous:
        zone = ZoneInfo(previous['timezone'])
    clock = now().astimezone(zone or ZoneInfo('Asia/Shanghai'))
    if explicit:
        return Reading(captured, clock, True, False)
    if previous and not _CURRENT.search(question) and (pointer or re.search('刚才|之前|上个|那时|怎么算|什么意思|为什么',question)):
        at = advisory.instant(previous['observed_at']).astimezone(ZoneInfo(previous['timezone']))
        return Reading(_score(profile,at),clock,True,False)
    return Reading(None if missing else _score(profile,clock),clock,False,not zone)


def remember(con, answer, revision, reading):
    # Store the basis of this reply, not a copy of the user's birth details.
    if reading and reading.result:
        con.execute("INSERT INTO ripple_readings(answer,revision,observed_at,timezone) VALUES (?,?,?,?)",
                    (answer,revision,reading.result['observed_at'],reading.result['timezone']))


def _focus(point):
    if not point:
        return None
    code = 0 if point['channel'] == 'stem' else 1
    def label(symbol):
        return symbol + shape.ELEMENTS[shape.elem(symbol, code)]
    return {'本命位置': shape.NAMES[point['slot']].replace('流','') + ('干','支')[code] + label(point['natal']),
            '流日': label(point['day']), '流时': label(point['hour']),
            '日响应': round(point['day_value'], 4), '时响应': round(point['hour_value'], 4)}


def _facts(result, detailed):
    pillars = result['pillars']
    master = pillars['day'][0]
    facts = {k:result[k] for k in ('observed_at','timezone','pillars','day','hour','clarity','settle','guidance')}
    facts.update(日主=master+shape.ELEMENTS[shape.elem(master,0)], 月令=pillars['month'][1],
                 流日=reading_context._pillar(result['day'],master),
                 流时=reading_context._pillar(result['hour'],master))
    if not detailed:
        facts['日时配合'] = {'反向处数':result['opposed_count'], '同向处数':result['aligned_count']}
        return facts
    facts.update(反向处数=result['opposed_count'], 同向处数=result['aligned_count'],
                 反向代表=_focus(result['opposition']), 同向代表=_focus(result['alignment']),
                 差值最大=_focus(result['difference']),
                 分歧更小=result['lower'], 并列含自身=result['tied'],
                 分歧更大=result['total']-result['lower']-result['tied'],
                 清的原值=(1-result['rank']))
    return facts


# Short passages from the Wang Bi text. Citations go through the normal book/chapter filter.
VERSES = {
    'dao15': dict(book='道德经', chapter='第十五章', source_kind='classical_primary_body',
                  quote='孰能浊以静之徐清？孰能安以久动之徐生？'),
    'dao26': dict(book='道德经', chapter='第二十六章', source_kind='classical_primary_body',
                  quote='重为轻根，静为躁君。'),
}

INSTRUCTION = """只回应当前问题。ripple 是本次核定的首页读数，guidance 和 clarity 必须忠实，成数用汉字。source_time 是画面时按当时讲，不把旧时辰说成此刻；当前时以复算为准。若缺个人结果，只解释概念，问到本人再简要说明具体缺项。
用谈心的口吻。问动静的意思时，先把判断落在一件眼下能做的事情上。用日主、流日和流时解释本人的处境，挑一两处干支关系，说出对应十神在生活中的含义，把日的背景和时的变化连起来。十神是传统取象，实际成数比较的是同一张命盘上日、时对八个字位的作用有多协调，不能据十神或其中一处断分数。成数越高，彼此牵扯一般越少。成数是日时分歧比同一命盘多少比例的组合小，必须以本次成数为准。不要推断性格、心情或成败。
用水杯让人一下就懂，向《道德经》第十五章借一句贴合这个方向的话或化用其意，标出实际使用的书章。杯水是你举的例子，书中没有八字分数。急躁时也可选第二十六章。先接住对方的处境，没说具体事情可用一个假设。追问只说新的那一点，别再复述水杯、命盘或旧答案。不要替人拍板。"""

PLAIN = """拿日常话说，约两三小段、180到260字。把日主、当天和时辰放进同一件小事里，别像念数据、列术语。用户问成数的意思时，用一句话讲相对位置，不展开打分过程或报百分数，不写技术细节、免责声明清单或解释写作规则。"""
STILL = """讲宜静。手里一杯水浮着细沙，越想看清越去晃，细沙就越沉不下去。把杯子放下，才看得清杯底。用徐清讲明此刻该停的是哪一步、仍能核实什么，等到什么条件出现再动。"""
MOVE = """讲宜动。这杯水已经清得能看见杯底，再搁着未必更清，正好拿来沏茶。举你自己的例子，说得自然些。顺着徐生的意思，带入一个轻而能回头的起步动作，不勉强等到十成才开始。成数靠近分界时把步子说小。"""

_DETAIL = re.compile(r'算法|公式|依据|原理|计算|量化|阈值|临界|权重|排名|得分|打分|具体数字|分界|怎么.{0,5}(?:算|判|来|得|定)|同样.{0,5}成|都是清|为什么.{0,5}三成')
METHOD = """本命年、月、日、时四柱各分干支共八处，位置权重依次为0.4、0.3、0.2、0.1，响应乘权重平方根。把流日、流时分别作用到各柱。干看五行关系与阴阳，支看五行关系与六合六冲。
先比较反向的强度（相反方向时取两者绝对值较小者的平方再求和）。并列才看八处日时差的平方和，再并列看流时每柱干支响应差的平方和。越小越协调。用本人全部720种合法日时组合比较，清的原值＝（分歧更大数＋并列数的一半）÷720。原值大于三分之一宜动，其余宜静。先判动静再就近取整到一成，低于半成写清不足一成。所以同为清三成也可能一动一静。年、月流盘不参加打分。"""


def answer(question, memory, reading, missing, on_delta=None, on_progress=None):
    clock, result = reading.clock, reading.result
    calendar = {'at':clock.isoformat(), 'timezone':clock.tzinfo.key, 'date':clock.date().isoformat(),
                'timezone_basis':'beijing_fallback' if reading.fallback else 'device_observation'}
    detailed = bool(_DETAIL.search(question))
    guidance = INSTRUCTION
    if detailed:
        guidance += '\n只展开用户问的计算步骤，结合这组干支和可核实的数量讲明白。计算题不强加古文、水杯或典籍引用。不要说服务端、字段名。'
    else:
        guidance += '\n' + PLAIN
        if result:
            guidance += STILL if result['settle'] else MOVE
    sources = {} if detailed and '道德经' not in question else VERSES
    data = dict(question=question, route='personal', instruction=guidance,
                calendar_now=calendar, memory=advisory.local_memory(memory,clock.tzinfo),
                source_time='画面' if reading.frozen else '当前', evidence=sources)
    if detailed:
        data['method'] = METHOD
    if result:
        data['ripple'] = _facts(result, detailed)
        data['position_checks'] = {'字位':{
            '已知柱':dict(zip(('年','月','日','时'),result['pillars'].values())),
            '外来流层':{'流日':{'柱':result['day']},'流时':{'柱':result['hour']}}}}
    else:
        data.update(chart_limit='缺少'+'、'.join(missing), ripple=None)
    return advisory.compose(data, sources, on_delta, on_progress)
