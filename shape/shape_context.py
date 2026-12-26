"""Validate a displayed orbit against the owner's saved chart and reproduce its visible links."""
from datetime import date, datetime, timedelta, timezone
from math import sqrt
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import luck_periods
import reading_context
from storage import Fault

ELEMENTS = '木火土金水'
SLOTS = ('year', 'month', 'day', 'hour')
NAMES = {'natal':'本命', 'dayun':'大运', 'year':'流年', 'month':'流月', 'day':'流日', 'hour':'流时'}
FIELDS = {'version','mode','profile_revision','observed_at','timezone','layer','screen',
          'pillar','channel','target_slot','element','split'}
STEMS, BRANCHES = luck_periods.STEMS, luck_periods.BRANCHES
BRANCH_ELEMENT = (4,2,0,0,2,1,1,2,3,3,2,4)
_CIVIL_DAY_ZERO = date(2000,1,7)  # 甲子日; EightChar sect 1 changes the day pillar at 23:00.
_ISO = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)\Z')


def invalid():
    raise Fault(422, 'invalid_shape_context', '这张星图的信息未能核对，请重新打开后再问。')


def elem(symbol, index):
    return STEMS.index(symbol) // 2 if index == 0 else BRANCH_ELEMENT[BRANCHES.index(symbol)]


def element_score(natal, flow):
    # E(b,c) in BaziEncodingV05, indexed by the natal element minus the flow element.
    return (0,1,-.75,.75,-1)[(natal-flow) % 5]


def signed_channels(pillars, flow, channel):
    """Signed rawChannels8 components in natal year/month/day/hour order."""
    i = 0 if channel == 'stem' else 1
    def strength(j):
        b, c = pillars[j][i], flow[i]
        e = element_score(elem(b,i), elem(c,i))
        if i == 0:
            polarity = 1 if STEMS.index(b)%2 == STEMS.index(c)%2 else -1
            value = .8*e + .2*polarity
        else:
            left, right = BRANCHES.index(b), BRANCHES.index(c)
            pair = 1 if (left+right)%12 == 1 else (-1 if (left-right)%12 == 6 else 0)
            value = .75*e + .25*pair
        return sqrt((.4,.3,.2,.1)[j])*value
    return [strength(j) for j in range(4)]


def channel_strengths(pillars, flow, channel):
    return [abs(x) for x in signed_channels(pillars, flow, channel)]


def target_slot(pillars, flow, channel):
    scores = channel_strengths(pillars, flow, channel)
    return 2*scores.index(max(scores)) + (channel == 'branch')


def civil_pillars(at):
    day=((at.date()-_CIVIL_DAY_ZERO).days + int(at.hour == 23)) % 60
    branch=((at.hour+1)//2) % 12
    return {'day':luck_periods.CYCLE[day], 'hour':STEMS[(2*(day%5)+branch)%10]+BRANCHES[branch]}


def birth_chart(profile):
    # The native orbit starts from the actual saved civil birthday, including on
    # legacy accounts that never persisted the optional derived pillars field.
    if not isinstance(profile,dict) or profile.get('hour_known') is not True or profile.get('gender') not in ('male','female'):
        invalid()
    try:
        zone=ZoneInfo(profile['birth_timezone'])
        birth=datetime.combine(luck_periods.birth_date(profile),datetime.min.time()).replace(
            hour=profile['hour'],minute=profile['minute'],tzinfo=zone)
        if birth.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)!=birth.replace(tzinfo=None):
            invalid()
        terms=reading_context.calendar_periods(birth)
        pillars={'year':terms['year'][0],'month':terms['month'][0],**civil_pillars(birth)}
        return birth,pillars
    except (KeyError,TypeError,ValueError,OverflowError,ZoneInfoNotFoundError): invalid()


def valid_period(layer, claimed, at, profile, birth):
    if layer == 'dayun':
        return luck_periods.timeline(profile, at, expected_luck=claimed, resolved_birth=birth) is not None
    if layer in ('year','month'):
        period = reading_context.calendar_periods(at).get(layer)
        return period is not None and period[0] == claimed
    return civil_pillars(at)[layer] == claimed


def validate(value, profile, revision):
    if not isinstance(value,dict) or set(value)-FIELDS: invalid()
    if type(value.get('version')) is not int or value['version'] not in (1,2): invalid()
    if value.get('profile_revision')!=revision:
        raise Fault(409, 'profile_changed', '生辰资料刚刚更新，请重新打开星图。')
    layer, screen, channel = (value.get(k) for k in ('layer','screen','channel'))
    if not all(isinstance(k,str) for k in (layer,screen)) or layer not in NAMES: invalid()
    if screen not in ('map','compare','all','element') or value.get('mode') not in ('implicit','explicit'): invalid()
    if 'split' in value and (screen!='all' or type(value['split']) is not bool): invalid()
    element = value.get('element')
    if screen=='element':
        if not isinstance(element,str) or len(element)!=1 or element not in ELEMENTS: invalid()
    elif element is not None: invalid()
    birth,natal=birth_chart(profile)
    raw, zone = value.get('observed_at'), value.get('timezone')
    if not isinstance(raw,str) or not _ISO.fullmatch(raw) or not isinstance(zone,str) or len(zone)>80: invalid()
    try:
        at=datetime.fromisoformat(raw.replace('Z','+00:00')).astimezone(ZoneInfo(zone))
    except (KeyError,TypeError,ValueError,OverflowError,ZoneInfoNotFoundError): invalid()
    if at < birth or at > datetime.now(timezone.utc)+timedelta(seconds=2): invalid()
    claimed, slot = value.get('pillar'), value.get('target_slot')
    if layer == 'natal':
        if screen=='compare' or at != birth or any(v is not None for v in (claimed,channel,slot)): invalid()
    else:
        if claimed is not None and not reading_context.valid_pillar(claimed): invalid()
        if not valid_period(layer,claimed,at,{**profile,'pillars':natal},birth): invalid()
        if claimed is None:
            if screen=='compare' or channel is not None or slot is not None: invalid()
        elif channel not in ('stem','branch') or type(slot) is not int or slot!=target_slot([natal[k] for k in SLOTS],claimed,channel):
            invalid()
    return {k:v for k,v in value.items() if v is not None}


_GRAPH = re.compile(r'命的形状|星图|这[张幅个]图|图[上中里]|生辰核|[木火土金水]核|本命落点|这[个处]亮点|亮的是哪一?行|(?:为什么|为何|怎么会)亮(?:的是|了)?[木火土金水]|[这那]条[线轨]|[分合]轨|五行核|亮轨|淡轨|五窗|五角星|刚才.{0,12}(?:选|点|看).{0,8}(?:年|层|行|核|盘)|我选[的了].{0,7}(?:流年|流月|流时|地支|天干)')
_FAVOR = re.compile(r'(?:喜用?|忌|缺|补|旺|弱)[金木水火土]|[金木水火土](?:偏旺|偏弱|很旺|很弱|旺|弱)|喜用神|五行强弱')
# A tag can survive an unrelated turn. Only a pointer to the selection, never
# a verb like 解释 or 解答 alone, should redirect a free-form question.
_READ = re.compile(r'(?:请|能不能|可以|麻烦你|癸癸[，, ]*)?(?:帮我|给我|为我)?(?:详细|具体|简单)?'
                   r'(?:解答|解读|解释|分析|讲讲|说说|看看)(?:一下|下)?(?:这[个条份]信息|这个|这项|这一项|这张|这个标记)'
                   r'[呢吧吗？?。！!，, ]*(?:(?:详细|具体|简单|通俗)(?:一?点|些)[吧？?。！! ]*)?')
_FOLLOW = re.compile(r'(?:那|那么|再看|换成|换到|换个|如果是|看一下|看看|我选的)?'
                     r'(?:这一?层|这个核|这个落点|这个时刻|这个信息|这条连线|这条箭头|天干|地支|另一个通道)'
                     r'(?:呢|怎么读|怎么看|是什么意思|代表什么|是怎么回事|为什么会亮|怎么解释|落在哪[里儿]?)[？?。！! ]*')
_ORIGIN = re.compile(r'([木火土金水])(?:核|色|的星尘|的粒子)?(?:是)?(?:从哪来|从哪[里儿]来|哪里来的|怎么来的)')
_EVENT = re.compile(r'换.{0,3}(?:工作|职业)|调[组岗]|离[职婚]|结婚|生病|患病|升职|失业|赚[钱了]|破财|怀孕|发生.{0,5}(?:事|过)|现实.{0,6}(?:事|经历)|能(?:看出|判断|推断|证明|预测).{0,4}我')
_SKIP = re.compile(r'(?:别|不要|不用|不必|先不)(?:再|谈|讲|看|提|聊|说|论|看这|讲这|说这|聊这){0,3}(?:命理|星图|图|命盘)|只问我|先问我')


_HISTORICAL = re.compile(r'(?:上次|刚才|之前).{0,5}那[张幅](?:星图|图)|(?:上(?:一)?(?:条|个|次)|先前|之前|这段对话).{0,11}(?:发|带|附|引|分享|记录).{0,10}(?:图|图卡)|(?:图卡|星图).{0,12}(?:上一条|之前发|之前引用)')
_DEICTIC = re.compile(r'这(?:个|张|幅|套|条)?(?:图|模型|轨迹|曲线|算法|粒子|落点|箭头)|图[上中里]|[这那]条(?:线|轨)|这个核|它(?:是)?怎么')
_OTHER_DIAGRAM = re.compile(r'(?:地|截|插|配|拼|草|路线|导航|流程|示意|设计|效果|平面|结构|统计|思维导)图')
_ORBIT = re.compile(r'命的形状|星图|图卡|生辰核|五行核|[木火土金水]核|本命落点|[分合亮淡]轨')


def _shape_references(question):
    """A pointer such as 这条线 belongs to the diagram named in its own clause."""
    if not _OTHER_DIAGRAM.search(question):
        return question

    def visible(match):
        clause = match[0]
        rest = _OTHER_DIAGRAM.sub(' ', clause)
        if rest == clause or _ORBIT.search(rest) or _HISTORICAL.search(rest):
            return rest
        return ' '

    return re.sub(r'[^，,。！？!?；;：:\n]+', visible, question)


def refers_to_history(question):
    return bool(_HISTORICAL.search(_shape_references(question)))


def asks_about_model(question, selected):
    return bool(selected and (_DEICTIC.search(_shape_references(question)) or
                selected['mode']=='explicit' and re.fullmatch(r'[请问讲说一下能否可以]*[这其背后]*的?(?:算法|机理|数学原理|底层原理)[呢吗是什怎算样来回事？?。 ]*',question)))


def asks_element_origin(question, selected):
    if not selected:
        return False
    if re.search(r'算法|原理|公式|采样|怎[么样]分配|如何分配|着色规则|配色规则',question):
        return False
    return bool(_ORIGIN.search(question) or (selected['screen']=='element' and
                re.search(r'哪[一几]?柱.{0,8}(?:贡献|藏|提供)|哪[里个支].{0,6}藏[了着有]?[甲乙丙丁戊己庚辛壬癸木火土金水]',question)))


def personal_detail(question, selected):
    # “能证明我升职了吗” asks about an event, whereas “这个算法有科学证据吗” asks about the model.
    return asks_element_origin(question, selected) or (
        selected and _EVENT.search(question) and not re.search(r'算法|原理|公式|模型|科学', question))


def asks_reading(question, selected=None):
    if _SKIP.search(question): return False
    question = _shape_references(question)
    if _GRAPH.search(question) or _HISTORICAL.search(question) or asks_element_origin(question,selected): return True
    if selected and selected['screen']=='element' and re.search(r'从哪来|哪里来的|藏干|藏了|藏着|一点.{0,2}没有|怎么.{0,5}没有',question):
        return True
    if selected and _FAVOR.search(question) and re.search(r'所以|代表|说明|是不是缺|难道|这一点',question):
        return True
    if selected and re.search(r'为什么是[木火土金水][？?。 ]*$|哪一?行(?:在亮|亮了)|[木火土金水]生[木火土金水].*[吗？?]',question):
        return True
    if selected:
        if _READ.fullmatch(question) or _FOLLOW.fullmatch(question) or re.search(r'为什么落在这个位置|为什么是这个落点', question):
            return True
        if selected['mode']=='explicit':
            return bool(re.fullmatch(r'(?:请|帮我|给我|为我)?(?:详细|具体)?(?:解读|解释|看看|讲讲|分析)(?:一下|下)?[吧呢？?。 ]*', question)
                        or (_EVENT.search(question) and re.search(r'看出|当时|那年|那天|当年|那时候',question)))
    return False


def element_origins(chosen, pillars, version):
    visible, hidden = [], []
    for column, (stem,branch) in zip('年月日时',pillars):
        if ELEMENTS[elem(stem,0)]==chosen:
            visible.append(column+'干'+stem+chosen)
        if ELEMENTS[elem(branch,1)]==chosen:
            visible.append(column+'支'+branch+chosen)
        if version>=2:
            hidden.extend(column+'支'+branch+'藏'+s+chosen for s in reading_context.hidden_stems(branch)
                          if ELEMENTS[elem(s,0)]==chosen)
    return visible, hidden


def element_reading(chosen, pillars, version, *, explain=False):
    visible, hidden = element_origins(chosen, pillars, version)
    if visible or hidden:
        prefix = ''
        if explain:
            prefix = f'本命{chosen}轨的粒子来自' if visible else f'{chosen}只在藏干里出现，图上的细星尘来自'
        return prefix + '，'.join(visible+hidden)+'。'
    if version==1:
        return '这张旧版星图按显性干支着色，本命显性干支中没有'+chosen+'，这行暂无轨迹。'
    return '本命四柱及藏干均未见'+chosen+'。'


def ten_god_note(master, stem):
    day, other = elem(master, 0), elem(stem, 0)
    a, b = master + ELEMENTS[day], stem + ELEMENTS[other]
    god = reading_context._stem(stem, master)['ten_god']
    if stem == master:
        return f'{b}与你的日主相同，按十神看是{god}。'
    relation = (f'{a}与{b}同属{ELEMENTS[day]}', f'{a}生{b}', f'{a}克{b}',
                f'{b}克{a}', f'{b}生{a}')[(other-day) % 5]
    polarity = '相同' if STEMS.index(master)%2 == STEMS.index(stem)%2 else '相异'
    return f'以你的日主{a}来看，{relation}，两干阴阳{polarity}，所以{stem}为{god}。'


def natal_reading(context, pillars):
    screen = context['screen']
    if screen == 'element':
        return element_reading(context['element'], pillars, context['version'], explain=True)
    if screen == 'all':
        guide = ('五行轨迹分开展示，沿着同一种颜色，就能看到它在整条本命轨迹里占了哪些段。'
                 if context.get('split') else '中央合核把五行放回同一条轨迹。展开后，同色粒子仍对应原来的干支。')
    else:
        guide = '外圈的箭头沿相生方向走，内侧五角星标出相克的两端。'
    master = pillars[2][0]
    branch = pillars[1][1]
    qi = reading_context.hidden_stems(branch)[0]
    opening = (f'这张生辰核由{"、".join(pillars)}四柱生成。先看月令{branch}，{branch}中本气为{qi}。'
               + ten_god_note(master, qi))
    # Explain something the reader can actually locate on this particular chart.
    details = []
    if context['version'] >= 2:
        for e in ELEMENTS:
            visible, hidden = element_origins(e, pillars, 2)
            if not visible:
                details.append(element_reading(e, pillars, 2, explain=True) if hidden else
                               f'四柱及藏干均未见{e}，所以本命{e}位留空。')
    if not details:
        details.append(element_reading(ELEMENTS[elem(master,0)], pillars, context['version'], explain=True))
    return opening + '\n\n' + guide + ''.join(details)


def view_note(context, pillars, target):
    screen = context['screen']
    if screen == 'element':
        chosen = context['element']
        location = ('圆环标出的落点就在这一行。' if chosen == target else
                    f'你打开的是{chosen}行分轨，连线落在{target}核，两处要分开看。')
        return location + element_reading(chosen, pillars, context['version'], explain=True) + '淡轨显示这一时间层的完整轨迹。'
    if screen == 'all' and context.get('split'):
        return '分轨时，中央是这一时间层的轨迹，外围是拆开显示的本命五行。'
    if screen in ('compare','all'):
        return '淡轨是本命，亮轨是这一时间层单独作用后的轨迹。'
    return ''


def describe(question, context, profile):
    caveat = '单凭这张图无法判断当时实际发生了什么，需要你自己的经历来核对。' if _EVENT.search(question) else ''
    if _FAVOR.search(question):
        caveat += '个人喜用要看全盘取用。亮点标明连线落在哪一行，不能据此断旺衰或喜忌。'
    if not context:
        return '我这里没有你刚才看的星图记录。可以从「命的形状」把那张图带入聊天，或告诉我观测时间、选中的层和通道。'+caveat
    birth, natal = birth_chart(profile)
    pillars = [natal[key] for key in SLOTS]
    layer = context['layer']
    origin = _ORIGIN.search(question)
    if origin:
        return element_reading(origin[1], pillars, context['version'], explain=True) + caveat
    if layer == 'natal':
        return natal_reading(context, pillars) + caveat

    at = datetime.fromisoformat(context['observed_at'].replace('Z','+00:00')).astimezone(ZoneInfo(context['timezone']))
    clock = at.strftime('%Y-%m-%d %H:%M')
    if 'pillar' not in context:
        schedule = luck_periods.timeline({**profile, 'pillars':natal}, at, resolved_birth=birth)
        start = datetime.fromisoformat(schedule['first_starts_at']).astimezone(at.tzinfo)
        return (f'{clock} 尚未起运，第一步大运从{start:%Y-%m-%d %H:%M}开始。'
                '此时没有大运干支落点，画面保留本命轨迹。\n\n' + natal_reading(context, pillars) + caveat)

    pillar = context['pillar']
    slot = context['target_slot']
    if _FOLLOW.fullmatch(question):
        if '另一个通道' in question:
            slot = target_slot(pillars, pillar, 'branch' if slot % 2 == 0 else 'stem')
        elif '天干' in question or '地支' in question:
            slot = target_slot(pillars, pillar, 'stem' if '天干' in question else 'branch')
    i = slot % 2
    part, channel = ('干','支')[i], ('天干','地支')[i]
    target_symbol = pillars[slot//2][i]
    source_element, target_element = elem(pillar[i],i), elem(target_symbol,i)
    source = NAMES[layer]+part+pillar[i]+ELEMENTS[source_element]
    end = ELEMENTS[target_element]
    target = '本命'+'年月日时'[slot//2]+part+target_symbol+end
    diff = (target_element-source_element)%5
    if diff == 0:
        relation = source+'与'+target+'同气'
    elif diff in (1,2):
        relation = source+('生' if diff==1 else '克')+target
    else:
        relation = target+('克' if diff==3 else '生')+source
    focus = '切到' if slot != context['target_slot'] else '看'
    opening = (f'{clock} 的{NAMES[layer]}（{pillar}），{focus}{channel}「{pillar[i]}{ELEMENTS[source_element]}」。'
               f'{relation}，图中的本命落点是{end}核。')
    if diff == 0:
        opening += '两端同属一行，所以在同一处闪耀。'
    elif diff in (3,4):
        opening += f'箭头从{end}指向{ELEMENTS[source_element]}，亮的是本命这一端。'
    note = view_note(context, pillars, end)
    if re.search(r'为什么|为何|怎么会|凭什么|落在哪', question):
        scores = channel_strengths(pillars, pillar, ('stem','branch')[i])
        if scores.count(max(scores)) > 1:
            note += f'有几个本命{channel}并列，图上按年月日时的顺序取排在前面的{target}。'
        else:
            note += f'四个本命{channel}里，{target}与{source}的连线权重最高，所以标在这里。'
    elif not caveat:
        hidden = reading_context.hidden_stems(pillar[1])
        source_note = f'{pillar[1]}中藏{"、".join(hidden)}，取本气{hidden[0]}来看。' if i else ''
        note = source_note + ten_god_note(natal['day'][0], hidden[0] if i else pillar[0]) + note
        if layer in ('day','hour') and at.hour == 23:
            note += '图上保留当地日期，日柱已按晚子时从 23 点换日。'
    return opening + ('\n\n' + note if note else '') + caveat
