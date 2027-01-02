"""Short, single-purpose questions about the active chart, after subject routing."""
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

import reading_context
from luck_periods import BRANCHES, CYCLE

# Pure two-way comparisons use the same polarity and generation table as natal readings.
_NAMED_STEM = '|'.join(stem + reading_context._ELEMENTS[i // 2] + '?' for i, stem in enumerate(reading_context._STEMS))
_COMPARE_STEMS = re.compile(
    rf'(?:请问)?({_NAMED_STEM})[和与、跟]({_NAMED_STEM})(?:日主|日元)?[，,]?(?:同|都|分别)?(?:遇到|见|遇)({_NAMED_STEM})'
    r'[，,]?(?:各是(?:什么|哪个)十神|十神(?:一样吗|相同吗|有什么区别|有何区别))[？?。！!]*(?:为什么|怎么区分)?[？?。！!]*')


def stem_comparison(question):
    match = _COMPARE_STEMS.fullmatch(question)
    if not match:
        return None
    left, right, target = (word[0] for word in match.groups())
    if left == right:
        return None
    subject = reading_context._stem(target, target)
    other = target + subject['element']
    results, reasons, polarities = [], [], []
    for master in (left, right):
        ref = reading_context._stem(master, master)
        relation = reading_context._stem(target, master)
        role = relation['ten_god']
        name = master + ref['element']
        same = '同' if ref['polarity'] == subject['polarity'] else '异'
        results.append(f'对{name}是{role}')
        polarities.append(same)
        source, dest = ref['element'], subject['element']
        delta = (reading_context._ELEMENTS.index(dest) - reading_context._ELEMENTS.index(source)) % 5
        action = ('五行相同', f'{source}生{dest}', f'{source}克{dest}', f'{dest}克{source}', f'{dest}生{source}')[delta]
        reasons.append(f"{name}为{ref['polarity']}，{action}，两干阴阳相{same}，所以{target}为{role}。")
    # For a fixed target the ten stems map to ten distinct roles.
    if polarities[0] == polarities[1]:
        reason = '这两个日主五行不同，和' + other + '的生克关系也不同。'
    else:
        reason = f"{other}与{left}阴阳相{polarities[0]}，与{right}阴阳相{polarities[1]}。"
    short = f"不一样。{other}{results[0]}，{results[1]}。" + reason
    method = f"判断十神，先看五行之间的生克关系，再看两个天干的阴阳同异。这里比较的都是{other}，属{subject['polarity']}。"
    return short + '\n\n' + method + '\n' + '\n'.join(reasons)


_ANIMALS = '鼠牛虎兔龙蛇马羊猴鸡狗猪'
_ANIMAL = f'[{_ANIMALS}]'
_CHART = r'(?:我(?:的)?|这[个张份]?|当前|本)(?:命盘|盘|八字|四柱|年柱)'
_ZODIAC = re.compile(
    rf'(?:(?:按|看|根据|从)?{_CHART}(?:来看|看|算|上)?)?'
    rf'(?:我(?:自己|本人)?的?|本人|自己)?(?:到底|究竟|应该)?(?:是|算)?'
    rf'(?:属(?:什么|啥|哪种|哪只)(?:的|生肖|动物)?|(?:生肖|属相)(?:是|为|属)?(?:什么|啥|哪个)(?:动物)?'
    rf'|(?:是不是|是否)属{_ANIMAL}的?|(?:真的|难道|应该|不是)?属{_ANIMAL}的?(?:对吗|对不对|吗|吧|么))'
    r'[呀啊呢嘛]?')
# A recollection or correction can precede the question. Never drop an
# arbitrary earlier clause, which may contain another request or a new chart.
_BELIEF = re.compile(
    rf'(?:我(?:一直|以前|原来)?(?:以为|觉得|记得|听说)?(?:自己|我)?(?:是)?属{_ANIMAL}的?'
    rf'|(?:我爸|我妈|家里人?|父母|有人|别人)说我属{_ANIMAL}的?'
    r'|(?:可|可是|但|但是|怎么)?(?:家里人|家人|别人|有人|你)(?:却)?说我(?:看|记|弄|搞)错(?:地方)?了?[呢啊]?)')
_DAY_ANIMAL = re.compile(
    rf'(?:可是?|但是?)?(?:我看到?)?(?:我的?|自己的?)?日[柱支](?:对应的?|是|属){_ANIMAL}')
_REPORT_ANIMAL = re.compile(
    r'(?:那|所以)?我?(?:到底|究竟)?(?:平时|一般)?(?:应该|该|要)?(?:报|说|用|按|看)(?:哪一?个|哪个属相|哪个生肖)[呢呀啊]?')
_RECALL = (r'我(?:只|就|还)?记得(?:自己|我)?是?(?:天刚亮|天亮|天快亮|天黑|早上|清晨|晚上|凌晨|中午|上午|下午|傍晚|夜里)'
           r'(?:的?时候)?(?:出生的?|生的)')
_CLOCK = re.compile(
    rf'(?:{_RECALL})?'
    r'(?:我)?(?:能不能|能否|可以|能|可不可以)?(?:只|光|单)?(?:从|根据|凭|看|靠|用|知道)?'
    r'(?:我的?|这个|这张盘的|已知的|已知)?(?:时柱|时辰|时支)'
    r'(?:能不能|能否|可以|能|可不可以)?(?:倒推|反推|推算|推出|推断|看出|确定|知道|精确到|锁定)(?:出|到)?'
    r'(?:我的?)?(?:出生的?(?=具体|准确|精确))?(?:具体|准确|精确)?的?(?:出生的?)?'
    r'(?:几点几分|几点|时间|时刻|钟点|分钟|时分|哪一分钟)(?:出生的?)?[吗么呢]?')
_TIME_WINDOW = r'(?:几点(?:钟)?(?:到|至)几点(?:钟)?|哪个时段|什么时间段|哪个时间段)(?:之间|左右)?'
_RANGE = re.compile(
    r'(?:(?:按|看|根据|从)我的?时[柱支辰](?:来看|看|算)?)?'
    r'(?:我的?)?(?:出生(?:的?时间|时辰|那会儿?|的时候|时)?|时柱|时支|时辰)'
    r'(?:大约|大概|大致|通常)?(?:是|在|对应|相当于|落在)?(?:从)?'
    rf'{_TIME_WINDOW}[呢啊呀]?|我(?:大概|大约|大致)?是?在?{_TIME_WINDOW}出生的?[呢啊呀]?')
_VAGUE_HOUR = re.compile(
    r'(?:家里人?|家人|我)?(?:只|就|仅)?(?:知道|记得|记着|能确定|说)(?:我|自己)?是?'
    r'(上午|早上|清晨|凌晨|下午|傍晚|晚上|夜里)(?:的?时候)?(?:出生|生)的?'
    r'(?:这样|那|这)?(?:能不能|能否|可以|能|可不可以)(?:直接|就)?'
    r'(?:把(?:我的?)?时柱(?:补上|补全|填上|补齐|定下来)|(?:补上|补全|填上|补齐|确定|推算出)(?:我的?)?时柱)[吗么呢呀]?')
_SEASON = re.compile(
    r'(?:(?:按|从|根据)节气(?:来看|看|算|划分)?)?(?:我|本人)的?'
    r'(?:出生(?:的?时候|那会儿?|时)?(?:是|在|属于|落在)?|是(?=.*生的?))'
    r'(?:哪个|哪一?个?|什么|啥)季(?:节)?(?:的?哪一?段|的?哪个阶段)?(?:出生的?|生的)?[呢啊呀]?')
_REPEATED = re.compile(
    r'(?:(?:我(?:的|这)?|这[张个]?|本命|原局)?(?:命盘|盘|八字|四柱)(?:里|中|里面)?)?'
    r'(?:有)?(?:哪些|哪一?个|哪一?支|什么)?地支'
    r'(?:(?:一共|恰好|正好)?出现了?([两二2三3四4])(?:回|次|遍)|(?:有|是)?重复(?:出现)?了?的?)[吗呢啊呀]?')
_BIRTH = (r'(?:同一天|同日|同年同月同日)?(?:同一个?时辰|同时辰|同时|同一时刻|同一时间)?(?:出生的?)?')
_GENDER = re.compile(
    rf'(?:如果|假如)?(?:两个人|两人|双胞胎)?{_BIRTH}'
    r'(?:性别(?:不同|不一样)?|男女(?:生|命|有别)?|(?:一个|一)?男[生命]?(?:一个|一|和|与)?女[生命]?)'
    rf'{_BIRTH}'
    r'(?:(?:会不会|是否|会|能)?(?:影响|改变)(?:四柱|八字|排盘)'
    r'|(?:排出来的|排的|的)?(?:四柱|八字|排盘)(?:会不会|是否|是不是|会|就|一定)?'
    r'(?:有区别|有差别|有不同|不同|不一样|一样|相同|变|有变化|有没有区别))[吗么呢]?')

_GENDER_ANSWER = ('性别本身不改变四柱。用同一地点、计时和换日规则排盘，同一天同一时辰内若没跨过交节或换日时刻，四柱相同。'
                  '若两人出生在交节前后，月柱会变，遇到立春年柱也会变。'
                  '排大运才看性别和年干阴阳，阳男阴女顺排，阴男阳女逆排。顺逆不同，起运年龄未必不同。')


def personal_claim(question):
    """Keep a reported belief about the speaker's own chart open to verification."""
    if re.search(r'假设|假如|举例|如果我是|如果我的|不看我的|别看我的|不结合|不要结合|不代入|例如',question):
        return False
    return bool(re.search(
        rf'我(?:自己)?属{_ANIMAL}.{{0,20}}(?:{_ELEMENT}命|日主|日元|五行|年柱|纳音)|'
        r'(?:我的?|本人)(?:这(?:个|张|份)?|命盘里|盘里|本命)?(?:日元|日主|月令|八字里|命盘里|[年月日时][柱干支])'
        r'|我(?:原来|一直|以前|曾经|老)?(?:把|将|以为|记得)(?:自己|我的?|本命)?(?:的)?(?:日元|日主|月令|[年月日时][柱干支])',
        question))


def is_derived(question):
    """A profile-field lookup alone would miss a request for interpretation."""
    return bool(re.search(
        rf'生肖|属相|属(?:什么|啥|哪种|哪只)(?:动物|的)?(?=[啊呢呀，,。？！?!\s]|$)|属{_ANIMAL}(?:吗|么|吧|对吗)'
        r'|日[主元干].{0,10}(?:哪一?行|五行|什么命)|[年月时]干.{0,12}(?:十神|标成|标为)'
        r'|五行.{0,8}缺|(?:八字|命盘|藏干|地支|四柱|[六八68]个字).{0,20}(?:缺|藏|有没有)[金木水火土]'
        rf'|(?:出生|时柱|时支|时辰).{{0,12}}{_TIME_WINDOW}|{_TIME_WINDOW}出生'
        r'|出生.{0,12}季节|地支.{0,6}(?:出现|重复)|时柱(?:补|填|定下)|(?:补上|补全|填上|补齐|确定|推算出)(?:我的?)?时柱'
        r'|(?:时柱|时支|时辰).{0,12}(?:反推|倒推|推算|推回|推断|精确到|确定到|看出|锁定)'
        r'|(?:性别|男.{0,4}女).{0,16}(?:(?:影响|改变)(?:排盘|四柱|八字)|(?:排盘|四柱|八字).{0,5}(?:同|变|区别|一样))', question))


# Only a request fully accounted for by the displayed position and the lookup table.
_HIDDEN_QUERY = (
    r'(?:里|中|的|有|都|面)*'
    r'(?:藏(?:着|了|干|的)?(?:哪些(?:天干|干)?|什么|啥|有谁)|藏干(?:都|有|各|是|分别|为|叫|算)*(?:哪些|什么|啥|哪几(?:个)?|哪几位)?(?:天干|十神)?)'
    r'(?:放在我的?盘里|在我盘中|对我来说|换成十神|以我的日主看)?'
    r'(?:它们|这些|各自|分别|各|都)*(?:(?:对应|叫|为|属于|算|是)(?:什么|啥|哪些|哪几个)?十神)?[呀啊呢吗]?')


_HIDDEN = re.compile(
    rf'(?:(?:按|看)?(?:我(?:的)?|本命|这(?:个|张)?盘(?:的)?))?([年月日时])(?:柱|支)'
    rf'(?:的|下面|底下|里|中|那个|这个)*([{BRANCHES}])?' + _HIDDEN_QUERY)
_MULTI_HIDDEN = re.compile(
    rf'(?:我(?:的|这)?|这张)(?:命|命盘|盘|八字|四柱)(?:里面?|中|上)?'
    rf'(?:有|那|这)?([两二2三3四4])个([{BRANCHES}])' + _HIDDEN_QUERY)


def _hidden_answer(match, pillars, known):
    pos, named = match.groups()
    key = ('year','month','day','hour')['年月日时'.index(pos)]
    pillar, day = pillars.get(key), pillars.get('day')
    if (pillar not in CYCLE or day not in CYCLE or
            (key == 'hour' and not known) or (named and named != pillar[1])):
        return None
    roles = reading_context._pillar(pillar,day[0])['hidden_stems']
    parts = [f"{v['stem']}为{v['ten_god']}" for v in roles]
    return (f"{pos}柱是{pillar}，{pillar[1]}中藏{'、'.join(v['stem'] for v in roles)}，"
            f"本气是{roles[0]['stem']}。以日主{day[0]}来看，{'，'.join(parts)}。")


def _first_luck(text, profile):
    """A manual chart cannot locate the interval from the actual birth to a Jie."""
    if not profile or any(profile.get(key) for key in ('year','month','day')):
        return
    if not re.search('起运|第一步大运|开始走大运|交运',text) or not re.search('几岁|多大|几个月|岁数|年龄',text):
        return
    if re.search(r'和|顺便|还想|另外|为什么|原理|公式|依据|举例|如果|假设|朋友|对方|他|她|公历|农历|阳历|阴历|\d|[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]',text):
        return
    # Allow a single recollection before a standalone calendar question.
    text = re.sub(rf'^{_RECALL}[，,。]?', '', text).replace('，', '').replace(',', '')
    if not re.fullmatch(r'(?:我|能否?|可以|帮|请|想|推算|算|看|知道|告诉|问|一下|出|到|自己|的|是|从|大概)*'
                        r'(?:几岁|几个月|多大|几周岁)+(?:起|就|才|开始|走|上|交|入|起运|交运|运|第一步|大运|的|呢|吗|呀|啊)+',text):
        return
    year = profile.get('pillars',{}).get('year')
    if year not in CYCLE:
        return
    gender=profile.get('gender')
    known = gender in ('male','female')
    missing = '出生日期、当地出生时间和时区' + ('、排运性别' if not known else '')
    direction = ''
    if known:
        yang = CYCLE.index(year)%2 == 0
        fwd = yang == (gender=='male')
        direction = (f"年干{year[0]}属{'阳' if yang else '阴'}，按{'男' if gender=='male' else '女'}命"
                     f"{'顺' if fwd else '逆'}行，要量出生时刻到{'下一' if fwd else '上一'}个节的时间。")
    return (f'单凭这张盘的干支，算不准几岁几个月起运。{direction}还需要{missing}。'
            '若只知道大致出生时段，资料补齐后可以给出范围。')


def _branch_places(pillars, known):
    places = {}
    for key, name in reading_context._POSITIONS.items():
        if key == 'hour' and not known:
            continue
        pillar = pillars.get(key)
        if pillar not in CYCLE:
            return None
        places.setdefault(pillar[1], []).append(name[0] + '支')
    return places


_COUNTS = str.maketrans('两二三四', '2234')


def _multi_hidden_answer(match, pillars, known):
    count, branch = match.groups()
    names = (_branch_places(pillars, known) or {}).get(branch, [])
    if len(names) != int(count.translate(_COUNTS)):
        return
    master = pillars['day'][0]
    stems = reading_context.hidden_stems(branch)
    roles = '，'.join(f"{s}为{reading_context._stem(s, master)['ten_god']}" for s in stems)
    scope = '' if known else '时柱未知，先看已知三柱。'
    return (scope + '、'.join(name + branch for name in names) + f"都藏{'、'.join(stems)}，本气是{stems[0]}。"
            f"以日主{master}来看，{roles}。")


def _repeated_answer(count, pillars, known):
    places = _branch_places(pillars, known)
    if not places:
        return
    target = int(count.translate(_COUNTS)) if count else None
    matches = [f'{branch}出现了{len(names)}次，在{"、".join(names)}'
               for branch, names in places.items()
               if len(names) > 1 and (not target or len(names) == target)]
    scope = '四柱里，' if known else '时柱未知，只看已知的年、月、日三柱，'
    wanted = f'恰好出现{target}次' if target else '重复'
    return scope + ('。'.join(matches) if matches else f'没有{wanted}的地支') + '。'


_ELEMENT = f'[{reading_context._ELEMENTS}]'
_MASTER_ELEMENT = re.compile(
    rf'(?:(?:人家|别人|有人|大家)(?:都)?说自己是(?:{_ELEMENT}命[、或和]?)+)?'
    r'(?:那)?(?:我的?|本人)?(?:要是)?(?:按|看|从)?(?:我的?)?日[主元干]'
    r'(?:来看|来算|算|看)?我?(?:到底)?(?:属(?:于)?|是|算)?'
    r'(?:哪一?行|哪种五行|什么五行|什么命|啥命|的?五行(?:属|是)什么|属什么|呢)[呢啊呀]?')
_GODS = '|'.join(g for pair in reading_context._TEN_GODS for g in pair)
_STEM_LABEL = re.compile(
    rf'(?:[和与、及]|还有)?(?:把|将)?(?:我的?)?([年月时])(?:干|柱的?(?:天干|明干))'
    rf'(?:的?([{reading_context._STEMS}]))?(?:(?:标成|标为|写成|算作|算成|是|为|对应)({_GODS}))?')
_CHECK_LABELS = re.compile(r'(?:这(?:俩|两[个处]|样)|这些|这么标)?(?:都)?(?:对吗|对不对|正确吗|没错吧|吗)')
_ASK_LABELS = re.compile(r'(?:分别|各自|各)?(?:对应|是|算|为)?(?:什么|啥|哪些|哪个)十神[呢呀啊]?')


def _stem_answer(text, pillars, known):
    day = pillars.get('day')
    if day not in CYCLE:
        return
    master = day[0]
    if _MASTER_ELEMENT.fullmatch(text) and ('命' in text or '行' in text or '属什么' in text):
        info = reading_context._stem(master, master)
        return (f"按日主算，你属{info['element']}。日柱是{day}，取天干{master}作日主，"
                f"{master}属{info['polarity']}{info['element']}。")
    # Parse each visible stem separately. Quoted stems and labels are claims
    # to compare with the chart, never inputs to the ten-god calculation.
    text = re.sub(r'^(?:(?:有人|别人)(?:说)?(?=(?:把|将)?我)|我(?:觉得|认为|把|将))', '', text)
    claims = []
    while match := _STEM_LABEL.match(text):
        claims.append(match.groups())
        text = text[match.end():]
    if not claims:
        return
    if any(god for _, _, god in claims):
        if not _CHECK_LABELS.fullmatch(text) or not all(god for _, _, god in claims):
            return
    elif not _ASK_LABELS.fullmatch(text):
        return
    answers = []
    for pos, named, god in claims:
        pillar = pillars.get({'年':'year', '月':'month', '时':'hour'}[pos])
        if pos == '时' and not known:
            answers.append('时柱未知，无法核对时干')
            continue
        if pillar not in CYCLE:
            return
        stem = pillar[0]
        actual = reading_context._stem(stem, master)['ten_god']
        result = f'{pos}干{stem}为{actual}'
        if named and named != stem:
            result = f'{pos}干应为{stem}，对应{actual}，请先核对原盘'
        elif god:
            result += '，标对了' if god == actual else '，标错了'
        answers.append(result)
    return f'以日主{master}来看，' + '。'.join(answers) + '。'


_TARGETS = rf'{_ELEMENT}(?:[、和与及或]?{_ELEMENT})*'
_CHART_WORDS = r'(?:[六八68]个字|八字|四柱|三柱|命盘|盘|命|地支|藏干|五行)'
_COUNTING = re.compile(
    rf'^我?(?:把|将)?(?:(?:我?填(?:进去|上|的)?的?|这)?{_CHART_WORDS})?'
    r'(?:挨个|一个个|仔细|反复)?(?:数|看|找|查)了?(?:半天|[一两几]遍|一下)')
_ELEMENT_OVERVIEW = re.compile(
    r'(?:(?:看|按|从)?(?:我(?:的|这)?|这张|这个|本)?(?:[六八68]个字|八字|四柱|三柱|命盘|盘)(?:里|中|上|来看)?|我的?)?'
    r'(?:(?:只|光|单)?看明面上?(?:和|跟|与|对比|再)?(?:算上藏干|'
    r'(?:把|将)?(?:地支里?的?藏干|藏干|地支里藏的)(?:也|都)?(?:算进去|算上|算入|计入))(?:后|以后)?)?'
    r'(?:五行(?:有没有缺(?:失|少)?|有缺(?:失)?|是否有?缺|缺不缺|齐不齐|齐全|缺什么|缺哪几行)'
    r'|(?:缺的五行|五行缺什么|五行缺的)(?:有没有区别|有区别|有差别|一样|会变|有变化|有什么不同))'
    r'[吗么呢呀啊]?')
_ELEMENT_QUERY = re.compile(
    rf'(?:那|还有)?(?:我(?:的|这)?|这张|这个|本)?(?:{_CHART_WORDS}(?:里(?:面)?|中|上)?)?'
    r'(?:这(?:样)?|到底|真的|究竟)?(?:就)?(?:算不算|是不是|是否|会不会|算是|算|是)?'
    r'(?:真的|完全|彻底|也|还)?(?:五行)?'
    rf'(?:(?:缺不缺|缺少?)(?:什么|啥|哪一?行|哪些(?:五行)?|哪几行|{_TARGETS})'
    rf'|(?:有没有|有没|有|没有)?(?:藏没藏|藏着?|藏有|藏了){_TARGETS}'
    rf'|(?:有没有|有|没有){_TARGETS})[吗么呢呀啊嘛]?')


def _element_answer(text, pillars, known):
    if not re.search(rf'缺(?:不缺|少)?{_ELEMENT}|藏|八字|命盘|五行|四柱|三柱|[六八68]个字|盘里|命里|地支', text):
        return
    if _ELEMENT_OVERVIEW.fullmatch(text):
        targets = reading_context._ELEMENTS
    else:
        # Only strip a counting preface and a reported observation. Every remaining
        # clause must ask about presence, including elliptical follow-ups like 金呢.
        query = _COUNTING.sub('', text)
        query = re.sub(rf'^(?:我)?(?:{_CHART_WORDS}[里中上]?)?(?:没(?:有)?[看瞧找][到见]|看不到|找不到){_TARGETS}', '', query)
        first = _ELEMENT_QUERY.match(query)
        if not first:
            return
        query = query[first.end():]
        while query:
            match = _ELEMENT_QUERY.match(query) or re.match(rf'(?:那|还有)?{_TARGETS}呢', query)
            if not match:
                return
            query = query[match.end():]
        targets = list(dict.fromkeys(re.findall(_ELEMENT, text)))
        if not targets or re.search('什么|啥|哪', text):
            targets = reading_context._ELEMENTS
    locations = {e: ([], [], []) for e in reading_context._ELEMENTS}
    columns = []
    if pillars.get('day') not in CYCLE:
        return
    master = pillars['day'][0]
    for key, label in reading_context._POSITIONS.items():
        if key == 'hour' and not known:
            continue
        if pillars.get(key) not in CYCLE:
            return
        data = reading_context._pillar(pillars[key], master)
        stem, branch, hidden = data['stem'], data['branch'], data['hidden_stems']
        locations[stem['element']][0].append(f"{label[0]}干{stem['stem']}")
        # The first hidden stem is the principal qi, also the branch's own element.
        locations[hidden[0]['element']][1].append(f'{label[0]}支{branch}')
        column_hidden = []
        for item in hidden:
            detail = f"{item['stem']}{item['element']}（{item['ten_god']}）"
            column_hidden.append(detail)
            locations[item['element']][2].append(f"{label[0]}支{branch}藏{detail}")
        columns.append(f"{label}{pillars[key]}，{stem['stem']}属{stem['element']}，{branch}属{hidden[0]['element']}，"
                       f"{label[0]}支{branch}藏{'、'.join(column_hidden)}。")
    lines = []
    missing = '、'.join(e for e in targets if not any(locations[e]))
    if not known and (missing or len(targets) > 1):
        lines.append('时柱未知，只核对年、月、日三柱。')
    if len(targets) == 5:
        visible_missing = '、'.join(e for e in targets if not any(locations[e][:2]))
        lines.append(('两种看法的结果相同。' if visible_missing == missing else '两种看法的结果不同。')
                     + '明面只看天干和地支本属，' + (f'未见{visible_missing}。' if visible_missing else '五行都有。'))
        lines.append('算入藏干，' + (f'仍未见{missing}。' if missing else '五行都有。'))
        for element in targets:
            stems, branches, hidden = locations[element]
            if hidden and not stems and not branches:
                lines.append(f"{element}只见于藏干，{'、'.join(hidden)}。")
        lines.extend(columns)
    for element in targets:
        stems, branches, hidden = locations[element]
        if not any((stems, branches, hidden)):
            lines.append(f'{element}在天干、地支本属和藏干中都没见到。')
            continue
        if len(targets) == 5:
            continue
        partial = not known and len(targets) == 1
        if not stems and not branches:
            limit = '时柱未知，已知三柱的' if partial else ''
            lines.append(f'有{element}，{"、".join(hidden)}。{limit}天干和地支本属都未见{element}。')
            continue
        visible = [f'{"、".join(names)}属{element}' if names else f'{layer}未见{element}'
                   for names, layer in ((stems, '天干'), (branches, '地支本属'))]
        lines.append(('时柱未知，' if partial else '') + '，'.join(visible) + '。'
                     + ('、'.join(hidden) or f'藏干未见{element}') + '。')
    if not known and missing:
        lines.append(f'时柱里还可能有{missing}，要等补齐时柱再判断。')
    return '\n'.join(lines)


_REPEAT_CHECK = re.compile(
    r'(?:我(?:看到|看见|发现)?)?(?:自己|我)?的?(?:盘|八字|四柱|命盘)(?:里|中|上)?'
    r'(?:有|怎么有)?(?:两|二|2|三|3)?(?:[组个柱]|[年月日时]柱?和?[年月日时]柱?)?(?:字|干支|柱子)?'
    r'(?:完全|一模)?(?:一样|重复|相同|重了)(?:了|的)?(?:是|会|会不会|是不是|是我)?(?:排盘?|填|写|录|输)错了?[吗么吧]?')


def _duplicates(pillars, known):
    positions = {}
    for key,label in reading_context._POSITIONS.items():
        if key == 'hour' and not known:
            continue
        value = pillars.get(key)
        if value not in CYCLE:
            return
        positions.setdefault(value,[]).append(label)
    groups = ['、'.join(names)+'同为'+value for value,names in positions.items() if len(names)>1]
    if not groups:
        return '已知柱里没有整柱相同的情况。天干相同或地支相同可以分别出现。'
    return ('。'.join(groups) + '。不同柱可以恰好取到同一组干支，重复本身不足以判断排错。'
            '排月干要看年干和月支，排时干要看日干和时支。要查是否录错，还得核对原始生日、钟点和地点。')


_YEAR_PAIR_ITEM = r'(今年|明年|[12]\d{3}年?)'
_ANNUAL_GROUP = re.compile(
    rf'{_YEAR_PAIR_ITEM}(?:和|跟|与|、|比){_YEAR_PAIR_ITEM}(?:相比)?哪一?年'
    r'(?:更容易|能|会)?(?:跟|和|与)我(?:的|原来的|本命的?|原局的?|八字里?的?)?'
    r'([三四34])?个?地支(?:更容易|能|会)?(?:凑成|凑齐|补齐|组成|形成)'
    r'(一组|(?:一组)?三合(?:局|或三会)?|(?:一组)?三会(?:局)?)[呢啊呀]?')


_DAY_OFFSETS = {'前天':-2, '昨天':-1, '昨日':-1, '今天':0, '今日':0, '明天':1, '明日':1, '后天':2}
_DAY_WORD = '|'.join(_DAY_OFFSETS)
_DAY_LIST = re.compile(rf'(?:{_DAY_WORD})(?:[和与跟及或、]?(?:{_DAY_WORD}))*')
_DAY_QUERY = re.compile(
    r'(?:分别|各自|各)?(?:是什么(?:干支日?|日干支|日柱|流日)|(?:流日干支|流日|干支|日干支|日柱)(?:分别|各)?是什么)[呢呀]?')
_DAY_CLASH = re.compile(
    r'(?:哪一?[天日]|哪几天)?(?:的?流日(?:地支|日支|支)?)?(?:会不会|是否|会)?'
    r'(?:(?:和|跟|与)我的?([年月日时])(?:支|柱的?地支)(?:会不会|是否|会)?(?:相冲|冲不冲|冲)'
    r'|(?:冲不冲|冲)我的?([年月日时])(?:支|柱的?地支))[吗么呢]?')


_CURRENT_MONTH = re.compile(
    r'我?(?:(?:现在|当前|眼下)?(?:这个月|本月|当月)|(?:现在|当前)的?流月)'
    r'(?:按节气(?:算|看)?)?(?:是|算|属于)?(?:什么月|哪个月|什么干支|哪一个月|干支是什么)[呢啊呀]?'
    r'(?:这个月的?|流月的?)?月干(?:对我来说|在我盘里|对我而言)?'
    r'(?:(?:叫|算|是|对应)(?:什么|哪个|啥)十神|叫什么)[呢啊呀]?')


def current_month_answer(question, profile, clock):
    text = re.sub(r'[\s，,。？！?!]', '', question).removeprefix('请问')
    day = ((profile or {}).get('pillars') or {}).get('day')
    if not _CURRENT_MONTH.fullmatch(text) or day not in CYCLE or not clock.tzinfo:
        return
    periods = reading_context.calendar_periods(clock)
    if not periods:
        return
    month, start, end = periods['month']
    left, right = (reading_context.TERM_NAMES[i % 12] for i in (start, end))
    god = reading_context._stem(month[0], day[0])['ten_god']
    return (f'按节气，当前流月是{month}月，从{left}交节起到{right}交节前。'
            f'以你的日主{day[0]}来看，这个月的月干{month[0]}为{god}。')


def relative_day_answer(question, profile, clock):
    """Look up named civil dates and, optionally, compare one known natal branch."""
    text = re.sub(r'[\s，,。？！?!]', '', question).removeprefix('请问')
    beijing = re.match(r'(?:按|以)?北京时间(?:为准|来算|算)?', text)
    if beijing:
        text = text[beijing.end():]
    dates = _DAY_LIST.match(text)
    if not dates or not clock.tzinfo:
        return
    words = re.findall(_DAY_WORD, dates[0])
    rest = text[dates.end():].removeprefix('的')
    lookup = _DAY_QUERY.match(rest)
    if lookup:
        rest = rest[lookup.end():]
    clash = _DAY_CLASH.fullmatch(rest)
    if not clash:
        if rest or not lookup:
            return
        if len(words) == 1 and (not profile or profile.get('hour_known') is not False):
            return
    if clash:
        position = clash[1] or clash[2]
        key = dict(年='year', 月='month', 日='day', 时='hour')[position]
        pillar = ((profile or {}).get('pillars') or {}).get(key)
        if pillar not in CYCLE or (key == 'hour' and profile.get('hour_known') is not True):
            return

    from shape_context import civil_pillars
    if beijing:
        clock = clock.astimezone(ZoneInfo('Asia/Shanghai'))
    zone = '北京时间' if str(clock.tzinfo) == 'Asia/Shanghai' else str(clock.tzinfo)

    def describe(at):
        day = civil_pillars(at)['day']
        if not clash:
            return f'{day}日'
        relation = reading_context._PAIRINGS.get(frozenset((day[1], pillar[1])))
        result = '相冲' if relation == '六冲' else '不相冲'
        return f'{day}日，{day[1]}与{position}支{pillar[1]}{result}'

    lines = [f'你的{position}柱是{pillar}，{position}支为{pillar[1]}。'] if clash else []
    for word in words:
        at = clock.replace(hour=12) + timedelta(days=_DAY_OFFSETS[word])
        lines.append(f'{word}（{at.date()}）是{describe(at)}。')
    lines.append(f'按{zone}，每天23点起算次日的干支。')
    if clock.hour == 23 and any(_DAY_OFFSETS[w] == 0 for w in words):
        lines[-1] += f'现在是{clock:%H:%M}，已进入{describe(clock)}。'
    return '\n'.join(lines)


def annual_comparison(question):
    text = re.sub(r'[\s，,]', '', question).removeprefix('请问').rstrip('。？！?!')
    return _ANNUAL_GROUP.fullmatch(text)


def annual_group_answer(question, profile, clock):
    """Compare only newly completed natal triples, one Lichun year at a time."""
    match = annual_comparison(question)
    if not match or not profile:
        return
    first, second, count, kind = match.groups()
    relative = {'今年': clock.year, '明年': clock.year + 1}
    years = [relative[word] if word in relative else int(word.rstrip('年')) for word in (first, second)]
    if years[0] == years[1]:
        return
    known = profile.get('hour_known') is True
    if count and count not in ('四4' if known else '三3'):
        return
    pillars = profile.get('pillars') or {}
    natal = [pillars.get(key) for key in reading_context._POSITIONS if known or key != 'hour']
    if any(p not in CYCLE for p in natal):
        return
    branches = [p[1] for p in natal]
    base = set(branches)
    scope = kind.removeprefix('一组').removesuffix('局') or '三合或三会'
    # Both kinds of triple are conventionally displayed in 孟、仲、季 order.
    groups = {}
    for triple, label in reading_context._TRIPLES.items():
        if label[:2] in scope:
            chars = ''.join(sorted(triple, key=lambda b: '孟仲季'.index(reading_context._SEASONS[b][0])))
            groups[triple] = chars + label.removesuffix('三支齐备')
    lines = [('' if known else '时柱未知，') + f"按原局{'、'.join(branches)}，看各年立春至次年立春能新增哪些{scope}。"]
    existing = [name for triple, name in groups.items() if triple <= base]
    if existing:
        lines.append('原局已齐的' + '、'.join(existing) + '不计入新增。')
    totals = []
    for year in years:
        # A date well inside this solar year avoids the January carry-over.
        periods = reading_context.calendar_periods(clock.replace(year=year, month=6, day=1))
        if not periods:
            return
        pillar = periods['year'][0]
        branch = pillar[1]
        added = [name for triple, name in groups.items() if triple - base == {branch}]
        totals.append(len(added))
        reason = f'{branch}与原局同支，' if branch in base else ''
        detail = f"{branch}补齐{'、'.join(added)}" if added else reason + '没有新增组合'
        lines.append(f'{year}年{pillar}，{detail}。')
    if totals[0] == totals[1]:
        conclusion = f'两年各新增{totals[0]}组。' if totals[0] else '两年都没有新增组合。'
    else:
        winner = years[totals.index(max(totals))]
        conclusion = f'{winner}年新增的组合更多。' if min(totals) else f'只有{winner}年能补齐。'
    lines.insert(0, ('' if known else '只看已知三支，') + conclusion)
    if any(totals) or existing:
        lines.append('三支齐备，是否成化还需另看。')
    return '\n'.join(lines)


_UNKNOWN_HOUR = re.compile(
    r'(?:我(?:家里人?|家人)?|家里人?)(?:都|也)?(?:记不清|不记得|不知道|忘了)(?:我|自己)?'
    r'(?:几点出生|出生的?时间|出生的?时辰)了?'
    r'还?(?:能不能|能否|能|可以)(?:看出|知道|看|确定)(?:我的?)?'
    r'(?:日[主元干][和与、]月令|月令[和与、]日[主元干])[吗么呢]?')
_ZODIAC_SOURCE = re.compile(
    r'(?:(?:大家|平时|平常)说的)?(?:生肖|属相)是?看(?:出生的?)?(?:那年|年份|年支|年)'
    r'还是看?(?:出生的?)?(?:那天|日支|哪天|日子|日)[呢啊呀]?'
    r'(?:拿我举个?例子?|以我为例|用我的?盘举例)[吧呢]?')
_ZODIAC_MASTER = re.compile(
    rf'我(?:明明|不是|一直)?属{_ANIMAL}的?(?:吗|么)?(?:怎么|为什么)(?:又|还)?(?:说)?我?是'
    rf'(?:日主|日元)?[{reading_context._STEMS}]{_ELEMENT}[呢啊呀]?'
    r'(?:(?:这俩|这两个|两者|它们)(?:看的)?是同一个字吗)?')
_YEAR_BOUNDARY = '这张盘按立春换年，民俗生肖常按春节换年。只有出生在两者之间，这两种算法的生肖才会不同。'


def direct_answer(question, profile):
    """Return None when any part needs context beyond the single known fact."""
    text = re.sub(r'\s+', '', question).removeprefix('请问').rstrip('。？！?!')
    parts = re.split(r'[，,。？！?!]', text)
    compact = ''.join(parts)
    if answer := _first_luck(text,profile):
        return answer
    if _GENDER.fullmatch(compact):
        return _GENDER_ANSWER
    pillars = (profile or {}).get('pillars') or {}
    year, hour = pillars.get('year'), pillars.get('hour')
    known = (profile or {}).get('hour_known') is True
    if _REPEAT_CHECK.fullmatch(compact):
        return _duplicates(pillars,known)
    if (claim := re.fullmatch(rf'(?:我(?:妈|爸|家人|朋友)|有人|别人)说我(?:五行)?缺({_TARGETS})'
                              r'(?:是|他|她|到底)*(?:连|把|有)?(?:藏在|藏|地支里|地支|的|干|也|都)*'
                              r'(?:算过|算进去|算上|考虑|计入)了?吗',compact)):
        actual = _element_answer('五行缺'+claim[1]+'吗',pillars,known)
        if actual:
            return '从这句转述看不出对方有没有算藏干。按这张盘重新查，' + actual
    if answer := _stem_answer(compact, pillars, known):
        return answer
    if answer := _element_answer(compact, pillars, known):
        return answer
    if match := _REPEATED.fullmatch(compact):
        return _repeated_answer(match[1], pillars, known)
    if pillars.get('month') in CYCLE and _SEASON.fullmatch(compact):
        month = pillars['month']
        branch = month[1]
        phase, season = reading_context._SEASONS[branch]
        stage = {'孟':'初段', '仲':'中段', '季':'末段'}[phase]
        # Solar terms begin with 小寒 (丑月), while BRANCHES begins with 子.
        i = BRANCHES.index(branch)
        start, end = reading_context.TERM_NAMES[i - 1], reading_context.TERM_NAMES[i]
        return (f'按这张盘，你生在{phase}{season}，也就是{season}季的{stage}。'
                f'月柱是{month}，月支为{branch}，{branch}月从{start}交节起，到{end}交节前。')
    day, month = pillars.get('day'), pillars.get('month')
    if (profile and profile.get('hour_known') is False and day in CYCLE and month in CYCLE
            and _UNKNOWN_HOUR.fullmatch(compact)):
        return (f'可以先看已排出的三柱。日柱是{day}，日干{day[0]}就是日主。'
                f'月柱是{month}，月支{month[1]}就是月令。时柱先留空。'
                '按这张盘的规则，从23点起算次日，若可能生在这时，就要复核日主。'
                '若生日恰逢交节，月令要分交节前后看。只有立春交节时才同时换年。')
    if match := _VAGUE_HOUR.fullmatch(compact):
        status = (f'盘上已有时柱{hour}，仍需核对原始记录。' if known and hour in CYCLE
                  else '时柱先留空。')
        return (f'只记得“{match[1]}”还不能直接定时柱。一个时辰约两小时，这段时间可能跨几个时辰。'
                f'{status}先找出生证明或向家人核实当地钟点，能确定时支后，再按日干推时干。')
    if match := _HIDDEN.fullmatch(compact):
        return _hidden_answer(match,pillars,(profile or {}).get('hour_known'))
    if match := _MULTI_HIDDEN.fullmatch(compact):
        return _multi_hidden_answer(match, pillars, known)
    first = 0
    source_example = _ZODIAC_SOURCE.fullmatch(compact)
    compare_day = bool(source_example)
    compare_master = bool(_ZODIAC_MASTER.fullmatch(compact))
    while first < len(parts) - 1:
        if _DAY_ANIMAL.fullmatch(parts[first]):
            compare_day = True
        elif not _BELIEF.fullmatch(parts[first]):
            break
        first += 1
    request = ''.join(parts[first:])
    if year in CYCLE and (compare_master or source_example
                          or _ZODIAC.fullmatch(request) or (compare_day and _REPORT_ANIMAL.fullmatch(request))):
        animal = _ANIMALS[BRANCHES.index(year[1])]
        result = f'按这张盘，你属{animal}。定生肖看年支，你的年柱是{year}，年支{year[1]}对应{animal}。'
        if compare_master:
            if day not in CYCLE:
                return
            element = reading_context._stem(day[0], day[0])['element']
            return (result + f'日主看的是另一个字。日柱是{day}，日干{day[0]}属{element}，所以日主叫{day[0]}{element}。'
                    + _YEAR_BOUNDARY)
        if compare_day:
            if day not in CYCLE:
                return
            day_animal = _ANIMALS[BRANCHES.index(day[1])]
            return (result + f'日柱是{day}，日支{day[1]}对应{day_animal}，平时报生肖看出生年，不取日支。'
                    + _YEAR_BOUNDARY)
        for guess in dict.fromkeys(re.findall('属(' + _ANIMAL + ')', text)):
            if guess == animal:
                continue
            branch = BRANCHES[_ANIMALS.index(guess)]
            places = [name for key, name in (('month','月支'), ('day','日支'), ('hour','时支'))
                      if (key != 'hour' or profile.get('hour_known')) and pillars.get(key) in CYCLE
                      and pillars[key][1] == branch]
            if places:
                result += f'{branch}对应{guess}，但在这张盘里是{"、".join(places)}，不拿来定生肖。'
        return result
    asks_range = _RANGE.fullmatch(compact)
    if asks_range and profile and not known:
        return '时柱未知，单靠年、月、日三柱推不出出生时间在几点到几点之间。'
    if hour in CYCLE and known and (asks_range or _CLOCK.fullmatch(compact)):
        branch = hour[1]
        start = (BRANCHES.index(branch) * 2 - 1) % 24
        end = (start + 2) % 24
        interval = f'{start:02d}:00 到 {"次日" if start == 23 else ""}{end:02d}:00 前'
        if asks_range:
            return f'你的时柱是{hour}，对应{branch}时，按排盘采用的时间算是 {interval}。单凭时柱无法确定具体分钟。'
        return (f'不能从时柱倒推出具体几点几分。时柱{hour}只能定到{branch}时，按排盘采用的时间算是 {interval}。'
                '时干由日干和时支推出，不含分钟信息。若用真太阳时排盘，这个范围还需换算成当地钟表时间。')
    return None
