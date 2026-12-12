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


def target_slot(pillars, flow, channel):
    """Equivalent to rawChannels8 followed by the native bridge's first absolute maximum."""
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
        return sqrt((.4,.3,.2,.1)[j])*abs(value)
    return 2*max(range(4), key=strength)+i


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


def valid_period(layer, claimed, at, profile):
    if layer == 'dayun':
        return luck_periods.timeline(profile, at, expected_luck=claimed) is not None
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
        if not valid_period(layer,claimed,at,{**profile,'pillars':natal}): invalid()
        if claimed is None:
            if screen=='compare' or channel is not None or slot is not None: invalid()
        elif channel not in ('stem','branch') or type(slot) is not int or slot!=target_slot([natal[k] for k in SLOTS],claimed,channel):
            invalid()
    return {k:v for k,v in value.items() if v is not None}


_GRAPH = re.compile(r'命的形状|星图|这[张幅个]图|图[上中里]|生辰核|[木火土金水]核|本命落点|这[个处]亮点|亮的是哪一?行|(?:为什么|为何|怎么会)亮(?:的是|了)?[木火土金水]|[这那]条[线轨]|[分合]轨|五行核|亮轨|淡轨|五窗|五角星|刚才.{0,12}(?:选|点|看).{0,8}(?:年|层|行|核|盘)|我选[的了].{0,7}(?:流年|流月|流时|地支|天干)')
_FAVOR = re.compile(r'(?:喜用?|忌|缺|补|旺|弱)[金木水火土]|[金木水火土](?:偏旺|偏弱|很旺|很弱|旺|弱)|喜用神|五行强弱')
_READ = re.compile(r'读[读下图]|解[读释]|看一下|怎么看|说说|讲讲|什么(?:意思|关系)|帮我看看|哪一?[年层行]|哪[个条]核|这一?层|这个时刻')
_EVENT = re.compile(r'换.{0,3}(?:工作|职业)|调[组岗]|离[职婚]|结婚|生病|患病|升职|失业|赚[钱了]|破财|怀孕|发生.{0,5}(?:事|过)|现实.{0,6}(?:事|经历)|能(?:看出|判断|推断|证明|预测).{0,4}我')
_SKIP = re.compile(r'(?:别|不要|不用|不必|先不)(?:再|谈|讲|看|提|聊|说|论|看这|讲这|说这|聊这){0,3}(?:命理|星图|图|命盘)|只问我|先问我')


_HISTORICAL = re.compile(r'(?:上次|刚才|之前).{0,5}那[张幅](?:星图|图)|(?:上(?:一)?(?:条|个|次)|先前|之前|这段对话).{0,11}(?:发|带|附|引|分享|记录).{0,10}(?:图|图卡)|(?:图卡|星图).{0,12}(?:上一条|之前发|之前引用)')
_DEICTIC = re.compile(r'这(?:个|张|幅|套|条)?(?:图|模型|轨迹|曲线|算法|粒子|方案|算法)|图[上中里]|[这那]条(?:线|轨)|这个核|它(?:是)?怎么')


def refers_to_history(question):
    return bool(_HISTORICAL.search(question))


def asks_about_model(question, selected):
    return bool(selected and (_DEICTIC.search(question) or
                selected['mode']=='explicit' and re.fullmatch(r'[请问讲说一下能否可以]*[这其背后]*的?(?:算法|机理|数学原理|底层原理)[呢吗是什怎算样来回事？?。 ]*',question)))


def asks_element_origin(question, selected):
    if not selected or selected['screen']!='element':
        return False
    if re.search(r'算法|原理|公式|采样|怎[么样]分配|如何分配|着色规则|配色规则',question):
        return False
    return bool(re.search(r'[木火土金水](?:核|色|的星尘|的粒子)?(?:是)?(?:从哪来|从哪[里儿]来|哪里来的|怎么来的)|哪[一几]?柱.{0,8}(?:贡献|藏|提供)|哪[里个支].{0,6}藏[了着有]?[甲乙丙丁戊己庚辛壬癸木火土金水]',question))


def asks_reading(question, selected=None):
    if _SKIP.search(question): return False
    if _GRAPH.search(question) or refers_to_history(question) or asks_element_origin(question,selected): return True
    if selected and selected['screen']=='element' and re.search(r'从哪来|哪里来的|藏干|藏了|藏着|一点.{0,2}没有|怎么.{0,5}没有',question):
        return True
    if selected and _FAVOR.search(question) and re.search(r'所以|代表|说明|是不是缺|难道|这一点',question):
        return True
    if selected and re.search(r'为什么是[木火土金水][？?。 ]*$|哪一?行(?:在亮|亮了)|[木火土金水]生[木火土金水].*[吗？?]',question):
        return True
    if selected and selected['mode']=='explicit':
        return bool(_READ.search(question) or _EVENT.search(question)) and not re.search(r'今年|本月|今天|现在的运势',question)
    return False


def element_reading(chosen, pillars, version):
    origins=[]
    for column, (stem,branch) in zip('年月日时',pillars):
        if ELEMENTS[elem(stem,0)]==chosen:
            origins.append(column+'干'+stem+chosen)
        if ELEMENTS[elem(branch,1)]==chosen:
            origins.append(column+'支'+branch+chosen)
        if version>=2:
            origins.extend(column+'支'+branch+'藏'+s+chosen for s in reading_context.hidden_stems(branch)
                           if ELEMENTS[elem(s,0)]==chosen)
    if origins:
        return '，'.join(origins)+'。'
    if version==1:
        return '这张旧版星图按显性干支着色，本命显性干支中没有'+chosen+'，这行暂无轨迹。'
    return '本命四柱及藏干均未见'+chosen+'。'


def describe(question, context, profile):
    caveat = '单凭这张图无法判断当时实际发生了什么，需要你自己的经历来核对。' if _EVENT.search(question) else ''
    if _FAVOR.search(question):
        caveat+='个人喜用要看全盘取用。单独这个标记无法判断喜哪一行、缺哪一行，或哪一行偏旺。'
    if not context:
        return '我这里没有你刚才看的星图记录。可以从「命的形状」把那张图带入聊天，或告诉我观测时间、选中的层和通道。'+caveat
    layer=context['layer']
    _,natal=birth_chart(profile)
    pillars=[natal[key] for key in SLOTS]
    if layer=='natal':
        screen=context['screen']
        if screen=='element':
            detail=element_reading(context['element'],pillars,context['version'])
        elif screen=='all':
            detail='五行轨迹分开展示。' if context.get('split') else '中央合核把本命的五行轨迹放在一起。'
        else: detail='外圈连接依次相生的五行，内侧五角星连接相克的五行。'
        return '你选的是本命生辰核。'+detail+caveat
    at=datetime.fromisoformat(context['observed_at'].replace('Z','+00:00')).astimezone(ZoneInfo(context['timezone']))
    clock=at.strftime('%Y-%m-%d %H:%M')
    if 'pillar' not in context:
        return f'你选的是 {clock} 的大运。当时尚未起运，中央保留本命轨迹。'+caveat
    pillar=context['pillar']; slot=context['target_slot']; i=slot%2
    part=('干','支')[i]; channel=('天干','地支')[i]; target_symbol=pillars[slot//2][i]
    source_element,target_element=elem(pillar[i],i),elem(target_symbol,i)
    source=NAMES[layer]+part+pillar[i]+ELEMENTS[source_element]
    target='本命'+'年月日时'[slot//2]+part+target_symbol+ELEMENTS[target_element]
    diff=(target_element-source_element)%5
    if diff==0: relation=source+'与'+target+'同气'
    elif diff in (1,2): relation=source+('生' if diff==1 else '克')+target
    else: relation=target+('克' if diff==3 else '生')+source
    result=f'你选的是 {clock} 的{NAMES[layer]}（{pillar}），通道是{channel}「{pillar[i]}{ELEMENTS[source_element]}」。{relation}，图中的本命落点是{ELEMENTS[target_element]}核。'
    if context['screen']=='element':
        chosen=context['element']
        result+='当前选中'+chosen+'。'+element_reading(chosen,pillars,context['version'])
    elif context['screen']=='compare':
        result+='对照视图中，淡轨是本命，亮轨是这一时间层单独作用后的轨迹。'
    return result+caveat
