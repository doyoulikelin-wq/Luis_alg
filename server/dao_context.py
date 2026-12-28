"""Shared, limited evidence for the App and regular lab. No teaching transcripts."""
import re

import advisory_days
import advisory_routing
import dao_compute
import dao_yang
import shape_knowledge
from advisory_context import BIRTH_DATE


SINGLE_GUIDE = (
    ' position_checks 是这次选定命盘的复核。只用与问题相关的字位和条件，不念字段或编号。'
    '十二宫逐个查逐干十二宫或流层各干查此支，先说哪个干见哪个支。不可套用日主状态。'
    '已知柱逐字核实，天干透出按明干，支中藏干不当作透干。月干不是月令。历史助手回答可能说错，当前事实优先。'
    '不把性别或术语当作职业能力、态度、具体事件成因的证据。无对方盘时不得比较双方能力。'
    '问夫妻先看日位，再看其他柱的作用。帮助与争执可并存，财的负担不能归责伴侣。'
    '十神同向项只描述本命整体的两法同向，不能代替日支局部喜忌或五行排名。未列项不定喜忌。'
    '核对话题只供选择和追问，不能据此定性或当成已发生的事。日支局部方向只表示保留本气的作用，不能推成再加有利或现实吉凶。'
    '见合只说候选，不直接断成化、压力感受、婚变、健康、性取向、伴侣行为或其他现实事件。'
    '本命与流层分开，用指定期间的 periods，时点试算不能代表整天、整年。')
PAIR_GUIDE = (
    '只比较本次明确给出的两组原局，以people里的甲方和乙方标识为准，不按出现先后改换双方。'
    '系统已在开头逐字展示 day_comparison，直接接着解释双方作用和相处条件，无需重复。'
    '两向可以同为一种十神，差异另看其他柱，不能用年干、藏干或甲乙代号偷换日干。'
    'source 为作用方，receiver 为接收方，day_role 以接收方日主查来源方日干。'
    'source_pillars 中明干和藏干按受方读，本方明干才是来源方自读。讲每个十神标清谁看谁、哪一柱。'
    'cross_half 是两张本命盘间含中神的半合候选，只作位置补充，不并入数值。'
    '跨盘只记字位关系，不能把另一人的透干借来作本人成化依据，不擅定哪一组一定压过另一组。'
    '补足路径仅按 supply 的有根明干同类或相生路径，空路径不可声称已补足。'
    '时柱或排运性别未给则保持未知。缺时组合数只对应固定所给三柱、分早晚子时的枚举，不代表概率或生日重排。'
    '这里只核对本命，未给流盘、成化证据或吉凶评分。'
    '不用合婚分数、概率或单一象意预测结局、性取向或伴侣行为，不编引文。')


def _layers(facts):
    periods = facts['periods']
    slots = ('luck', 'year', 'month', 'day', 'hour')
    # Never attach today's time slice to a historical or annual window. Only
    # the checked active hour permits the 9-slot GX trial.
    if facts.get('unavailable_periods') or facts.get('requested_other_luck'):
        return None
    if any(row.get('requested_period') or row.get('windows') for row in periods.values()):
        return None
    if periods.get('hour', {}).get('status') == 'ready' and facts.get('observation'):
        return [facts['observation']['pillars'][key] for key in slots]
    result = [periods.get(key, {}).get('pillar', {}).get('ganzhi') for key in slots]
    return result if any(result) else None


def _period_links(periods, natal):
    """Evaluate each civil or solar segment on its own, without today's other layers."""
    for layer, key in (('year','流年'), ('month','流月')):
        period = periods.get(layer,{})
        for window in period.get('windows',[period]):
            for segment in window.get('civil_window',{}).get('segments',[]):
                layers = {key:segment['pillar']['ganzhi']}
                if layer == 'month':
                    layers['流年'] = segment['year']
                segment['position_links'] = dao_yang.period_links(natal,layers)
            for segment in window.get('before_lichun',[]) + window.get('solar_months',[]):
                segment['position_links'] = dao_yang.period_links(
                    natal, {'流年':segment['year'], '流月':segment['ganzhi']})


def attach(data):
    facts = data.get('chart_reading')
    if not facts or facts.get('status') != 'ready':
        return
    natal = facts['natal']
    gender = natal.get('gender', 'unknown')
    values = [natal['pillars'][k]['ganzhi'] for k in ('year', 'month', 'day', 'hour') if k in natal['pillars']]
    layers = _layers(facts)
    positioned = dao_yang.yang_evidence(values, gender, layers)
    # Exclude competing interpretations of “flanked” and auspices inferred from labels.
    positions = {k: v for k, v in positioned['facts'].items() if k not in ('女命伤劫位置核对', '神煞仅列已知字位')}
    checks = {'字位': positions, '取法': [v for k, v in positioned['teaching'].items() if k != 'D03']}
    _period_links(facts['periods'],positions['已知柱'])
    data['position_checks'] = checks
    data['instruction'] += SINGLE_GUIDE
    if re.search(r'对象|配偶|婚|夫妻|恋爱|伴侣|另一半|夫星|妻星',data.get('question','')):
        star = {'male':'男命传统以财星取妻星。','female':'女命传统以官杀取夫星。'}.get(
            gender,'排运性别未知，不指定夫星或妻星。')
        data['instruction'] += '日支是夫妻宫，宫内十神按字位读，不能直接称作配偶星。' + star
    if len(values) < 4:
        checks['限制'] = ('仅确认三柱中已出现的字位。时柱可能引入新的根、十神及合冲，改变强弱、成局条件、'
                      '首选组合。不能说只影响外显，也不能用“缺时”回避已知事实。')
        return
    try:
        result = dao_compute.gx(values, gender, layers)
    except (ValueError, RuntimeError):
        # No invented replacements if the independent worker is unavailable or
        # rejects a non-calendar example. The existing chart can still be read.
        checks['限制'] = '补充算核未完成，仅按已有排盘读，不推断缺失的喜忌。'
        return
    labels = result['yang']['本命十神']
    checks['本命十神同向项'] = {k: v for k, v in labels['五项复核'].items()
                               if v in ('喜', '忌') and labels['K5'].get(k) == v}
    # Only a stable position whose sign also agrees with both whole-chart
    # readings qualifies for a local statement. This is a retention test, not
    # the result of adding another copy of the stem.
    seat = positions['日支本气']
    local = result['natal']['日支复核']
    direction = {'喜': '正', '忌': '负'}.get(checks['本命十神同向项'].get(seat))
    stable = direction and direction == local['局部保留方向'] == local['撤下判']
    if stable:
        checks['日支局部保留方向'] = {seat: direction}
    topics = result['yang']['结构议题'] | result['yang']['四读候选']
    # The seat-specific conditions cannot be replaced by counts elsewhere.
    checks['本命核对话题'] = list(dict.fromkeys(
        topic for key, topic in topics.items()
        if stable or key.split('/')[-1] not in ('日助', '日压', '互助', '争执')))
    if 'favorable' not in data['reading_focus']:
        checks['本命首选组合'] = result['natal']['首选组合']
        if result['flow']:
            checks['本时刻首选组合'] = result['flow']['首选组合']


_PAIR_VERB = r'(?<![结配])合(?:个|一下)?盘(?!面)'
_PAIR = re.compile(_PAIR_VERB + r'|合婚|配对|八字匹配|(?:可以|能否|适合|能不能)在一起|(?:他俩|她俩|我们俩|两人|两个人|两个盘|两张盘|两组八字).{0,10}(?:相处|适合|合适|匹配|合作|相配|互补)')
_SELF = re.compile(rf'我(?:的八字)?[和与跟]|[和与跟]我(?:做|来|看)?(?:{_PAIR_VERB}|合婚)|[和与跟用](?:我的八字|选中盘)')
DECLINE_CHART = re.compile(r'(?:(?:先不|别|不要|暂不|不必|不用|不)(?:再)?(?:看|用|参考|代入|结合|分析|谈)|脱离|撇开|抛开)'
                           r'(?:我|我们|自己|双方|当前|选中|保存)?的?(?:八字|四柱|命盘|本命|生辰|这[张个]盘|盘)')
_PILLAR = r'[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]'
_GROUP = re.compile(_PILLAR + r'(?:[年月日时柱、，, /　]*' + _PILLAR + r'){2,3}')
_FOLLOW = re.compile(r'反过来|哪个方向|互补|谁对谁|(?:刚才|继续|上面|这次).{0,5}' + _PAIR_VERB)
_PARTIES = re.compile(r'这两(?:人|位|组|张|个盘)|他俩|她俩|两人|双方|甲方|乙方')
_PAIR_TOPIC = re.compile(r'日主|月令|[年月日时][柱干支]|十神|合冲|冲合|五行|本命|原局|时辰|相处|合适|婚姻|合婚|受益|匹配')
_PAIR_DETAILS = re.compile(r'(?:两(?:张|组|个)?(?:命盘|八字|盘|人)|双方|对方|另一方|其中一人)'
                           r'.{0,12}(?:资料|信息|出生|时辰|三柱|四柱|差异|区别|比较|对照)')
_PAIR_INPUTS = re.compile(r'(?:准备|提供)(?:什么|哪些)|(?:准备|提供|需要|必须|要不要)[^，,。！？?]{0,8}(?:资料|信息|时辰|生辰|出生时间)')
_USE_ACCOUNT = re.compile(r'(?:使?用|按|拿|结合|参考|关联|根据|把|将)(?:一下)?(?:我的八字|选中盘)')
_TURN_ONLY = re.compile(r'本轮|本次|这次|这一?(?:轮|回|条消息|问)')
_ONGOING = re.compile(r'接下来|以后|之后都|今后|往后|后面都|一直')
# Subjectless requests can bridge two turns of a comparison. A named new
# subject (e.g. work, dinner) survives removal of the request words below.
_REQUEST_WORDS = re.compile(
    r'那么?|所以|然后|接下来|下一步|现在|这样|这个|具体|怎么|如何|什么|哪些|其他|是否|几个人|一?[下点些个]|[\s，,。！？!?；;呢吗啊呀吧了么的是不]'
    r'|请问?|告诉|我[们俩]?|你|他|她|对方|还|再|先|继续|可以|能否?|行|需要|要|应该|得|想|该'
    r'|补[充齐全]?|缺少?|差|准备|提供|填写?|资料|信息|材料|看|算|分析|比较|做|办|操作')
_INPUT_FIELD = re.compile(
    r'出生(?:地[点址]?)?|地址|日期|时间|生辰|生日|年月日|时辰|时分|姓名|名字|性别|男女|时区|经度|历法|[农公阴阳]历|闰月'
    r'|[年月日时三四]柱|八字|天干|地支|干支|精确|准确|精度|程度|几点')
_FIELD_FORMAT = re.compile(
    r'双方|两人|自己|如果|必须|一定|[必选]项?|提交|输入|注明|说明|知道|清楚|换成|格式|[可只也都给报写用够没有就和与或按到上合、]'
    r'|详细|几[人组]?|哪[里种]?|[年月]份?|小时|分钟?|秒|[日天时]|当地|国家|城市|[省市区县地]|级别|一样')
_UNCERTAIN = re.compile(r'不清楚|不知道|不记得|记不(?:清楚?|准|住)?|没记[清住]?|忘记?|只记得?|只知道|大概|大约|差不多|不确定|不准|不详|未知|缺少?|只有')
_DECLINE_PAIR = re.compile(r'(?:(?<!合)不|不要|不用|别|不想|不必|不需要)'
                           r'(?:再|继续|[帮给替][我他她][们俩]?|帮忙|做|算|看|排|进行){0,3}'
                           rf'(?:{_PAIR_VERB}|配对|合婚)')
_NEW_PAIR = re.compile(r'另(?:外)?(?:一|两|几|[12])(?:个|人|位|张|对)|换(?:成|个|一|人|盘|对)|不用之前|重新|我(?:的八字)?[和与跟]|[和与跟]我')
_STOP = re.compile(r'(?:别|不用|不要|不想|不再|先不)(?:再)?(?:算|看盘|推演|分析)了|换个?话题')
_MY_SIDE = re.compile(r'(?:我|本人)(?:是|为)([甲乙]方)|([甲乙]方)(?:是|为)(?:我|本人)')
_LABEL = re.compile(r'(甲方|乙方)?(?:的?(?:八字|命盘|四柱|盘))?[是为]?(男[命方]?|女[命方]?|乾造|坤造)?'
                    r'(?:的?(?:八字|命盘|四柱|盘))?[是为]?$')
_MY_ROW = re.compile(r'(?:我(?:自己)?|本人)(?:的?(?:八字|命盘|四柱|盘))?[是为]?(?:男命?|女命?|乾造|坤造)?$')
# Without a chart, require a request for the calculation itself. Mentions and
# questions about the method stay on the ordinary dialogue path.
_REQUEST_PAIR = re.compile(
    r'(?:不用之前的[，,]?)?(?:请你?|麻烦你?|我?想要?|可以|能不能)?(?:帮|给|替)?'
    r'(?:我(?:们俩?|俩)?|他俩|她俩|两人|用我的八字)?'
    r'(?:[和跟与](?:他|她|对方|朋友|[男女]友|对象|另一个人)|换一?个(?:人|对象))?[，,]?'
    rf'(?:(?:看看?|算算?|做|排)(?:一下|个)?)?(?:{_PAIR_VERB}|合婚)(?:[，,]?还缺什么)?[吗呢吧啊呀]?[？?。！!]*')
_ASK_PAIR = '请分两行分别给出甲方和乙方的年、月、日柱，时柱未知可留空。要用已选的盘，请明确写「用我的八字和对方合盘」。'


# Identify the object of a request before interpreting "我和…" as consent.
# A selected source can include both an owner and storage qualifiers.
_SOURCE = (r'(?:我(?:自己|个人)?|本人|自己|系统|账[号户]|档案|当前|上方|选中|勾选|选定|测试|以前|之前|原来|'
           r'(?:已(?:经)?)?(?:保存|存档|存储|存|录入|填写)(?:过|好)?)(?:里|中|内)?的?')
_REFERENCE = rf'(?:{_SOURCE}){{1,6}}(?:[这那]一?[张个份]?)?'
_ACCOUNT_CHART = re.compile(rf'{_REFERENCE}(?:八字|命盘|四柱|盘|档案|(?:出生)?资料|生辰|本命)')
_DECLINE_FLOW = re.compile(r'先?(?:不用|不必|不要|不|别)(?:看|算|分析|考虑)?流[年月日时盘层]')
_DECLINE_SOURCE = re.compile(
    r'(?:不(?!只|仅)|别|勿|无需|没让|禁止|忽略|撇开|抛开)[^，,。；;！？!?]{0,10}?'
    rf'(?:我的八字|档案|存档|我{_PAIR_VERB}|{_REFERENCE}(?=(?:出生)?(?:信息|数据|记录)|[，,。；;！？!?]|$))'
    r'|我的八字(?:先|暂时)?(?:别|不必|不要|不用|不再)(?:使用|用|看|参考|关联|代入)?')
_REFUSE_USE = re.compile(r'(?:不(?:要|许|准|必|想|得|能|需要)?|别|勿|无需|没让|禁止)(?:再|去|你|直接|擅自)*'
                         r'(?:使?用|看|拿|从|按|读|调|查|取|参考|结合|代入|关联|访问)|忽略|撇开|抛开')
_IMAGE = r'(?:这|那|上传的|第|[一二两三四\d]|张)*(?:截图|图片?|照片)'
_IMAGE_ONLY = re.compile(rf'(?:只|仅|都|均|全部?)(?:按|看|用|根据|比较|参考|对照){_IMAGE}|以{_IMAGE}为准')
_IMAGE_OWNER = re.compile(r'(?:(?:图片?|照片)[一二两三四\d]?|第[一二三四\d]张)(?:[中里上内](?:的|有|是|为|包含)?|的|有|是|为|包含)'
                          rf'(?:(?:他|她|对方)[和跟与、])?(?:我|本人)|(?:我的八字|本人|我)(?:在|是){_IMAGE}')


def _account_reference(match):
    # A modifier in “他以前保存的盘和…” must not create a new first-person subject.
    if match[0].startswith(('我', '本人')):
        return '我的八字'
    if match[0].startswith(('系统', '账号', '账户', '档案', '当前', '上方', '选中', '勾选', '选定', '保存', '已')):
        return '选中盘'
    return match[0]


def _source_scope(question):
    text = re.sub(r'“[^”]*”|「[^」]*」|"[^"]*"|\s+', '', question)
    text = re.sub(r'分别|能不能|可不可以', '', text)
    # Stopping a comparison or dropping the flow layer does not refuse the account.
    text = _DECLINE_PAIR.sub('，', _DECLINE_FLOW.sub('，', text))
    return text, _ACCOUNT_CHART.sub('我的八字', text)


def account_request(question):
    """Only active, affirmative instructions may refer to the account chart."""
    if shape_knowledge.text_task(question):
        return ''
    text, scoped = _source_scope(question)
    if (_IMAGE_ONLY.search(text) or _IMAGE_OWNER.search(scoped)
            or DECLINE_CHART.search(scoped) or _DECLINE_SOURCE.search(scoped)):
        return ''
    return _ACCOUNT_CHART.sub(_account_reference, text)


def _follow_topic(text):
    return _FOLLOW.search(text) or (_PARTIES.search(text) and _PAIR_TOPIC.search(text))


def _refused_source(question):
    if _PAIR.search(question) or _follow_topic(question):
        return not account_request(question)
    # Outside a comparison require both a named source and an instruction about
    # using it. “我不知道我的八字” is not a request to withhold the profile.
    if _ACCOUNT_CHART.search(question) or '档案' in question or '存档' in question:
        _, scoped = _source_scope(question)
        return any(m[0].startswith('我的八字') or _REFUSE_USE.match(m[0])
                   for m in _DECLINE_SOURCE.finditer(scoped))
    return False


def _continues_source_scope(text):
    if (_PAIR.search(text) or _follow_topic(text) or _PAIR_DETAILS.search(text)
            or advisory_routing.continues_topic(text)):
        return True
    remainder, uncertain = _UNCERTAIN.subn('', text)
    # Changing the other participant cancels reuse of the old pair, not the refusal.
    remainder = re.sub(r'^(?:我[和与跟]|换成?(?:另外?)?一?[个位]?)(?:人|同事|朋友|对象|伴侣)', '', remainder)
    # A form question can be entirely about fields and their required precision.
    # Leave unrelated nouns in place, and distinguish looking up one's own data.
    remainder, fields = _INPUT_FIELD.subn('', remainder)
    subject = _REQUEST_WORDS.sub('', remainder)
    if not fields:
        return not subject
    if re.search(r'我(?:填写?|保存|选)的', text):
        return False
    if (not uncertain and re.search(rf'(?:我(?:自己)?|本人)的?(?:{_INPUT_FIELD.pattern})', text)
            and not re.search(r'需|要|必|填|写|提供|精确|精度', text)):
        return False
    return not _FIELD_FORMAT.sub('', subject)


# Check the whole request before granting access. Keep quoted text and the
# speaker intact: the shorthand used for chart parsing can lose both.
_OWN_FIELD = (r'(?:我(?:自己)?|本人)(?:的?档案里)?(?:(?:当时|之前|上次)?(?:填写?|保存|录入))?的?'
              rf'(?:出生)?(?:{_INPUT_FIELD.pattern}|日主|日元|日干|档案|命盘)')
_FIELD_QUESTION = r'(?:是?(?:什么|啥|哪(?:天|年|月|里|个城市)?|几[年月日号点分时]*|多少)|呢)'
_OWN_LOOKUP = re.compile(
    rf'(?:{_DECLINE_PAIR.pattern}了?[，,。；;]?)?(?:(?:请[问你]?|能(?:不能)?|麻烦你?)[，,]?)?(?:只|直接)?(?:'
    rf'(?:告诉我?|我想知道|(?:帮我)?(?:查|看)(?:一下)?){_OWN_FIELD}{_FIELD_QUESTION}?(?:就好)?'
    rf'|{_OWN_FIELD}{_FIELD_QUESTION}|我(?:自己)?是在(?:哪个城市|哪里|什么地方)出生的?'
    rf'|我(?:{_UNCERTAIN.pattern}){_OWN_FIELD}了?[，,]?能?帮我查一下)[吗呢？?。！!]*')
_USE_SOURCE = re.compile(
    r'(?:(?:现在|这次|那)[，,]?)?(?P<speaker>我)?(?:现在)?'
    r'(?:(?P<permit>(?P<consent>允许|同意|授权)你?|请你?|你?可以|恢复)[，,]?)?'
    rf'(?:直接|重新|继续|改[为成]|就)?(?P<source>{_USE_ACCOUNT.pattern})')
_INDIRECT_SPEECH = re.compile(
    r'转述|引用|原话|假[设如]|如果|[“「‘"]|(?:帮|替|请|代)[^。！？!?]*(?:写|拟|回)'
    r'|(?:^|[。！？!?])(?:写|拟)|(?:说|问|回|写|拟)(?:了|过|的)?(?:一句话?|是)?$')
_ACCOUNT_PAIR = re.compile(
    r'(?:[和与跟](?:对方|同事|朋友|[甲乙]方|他|她|对象)(?:的?(?:八字|命盘|盘))?|[给帮]我们俩?)?'
    rf'来?(?:做|算)?(?:{_PAIR_VERB}|合婚|配对)(?:了|吧)?'
    rf'(?:[，,。；;]?(?:对方|他|她)?{_LABEL.pattern.removesuffix("$")}[:：]?{_GROUP.pattern})?')


def _authorizes_account(text):
    command = _ACCOUNT_CHART.sub(_account_reference, re.sub(r'\s+', '', text)).rstrip('。！!')
    grant = _USE_SOURCE.match(command)
    # Only an independent first-person declaration can follow a preamble.
    # Keep the full ending for the same task and permission checks below.
    last = re.search(r'[。！？!?]([^。！？!?]+)$', command)
    if last and (declaration := _USE_SOURCE.match(last[1])):
        # Closed quotes in a reminder are separate. An open quote still
        # covering the declaration makes its speaker ambiguous.
        context = re.sub(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"', '…', command[:last.start()])
        if (declaration['speaker'] and declaration['consent']
                and not _INDIRECT_SPEECH.search(context)):
            command, grant = last[1], declaration
    if not grant:
        return False
    task = command[grant.end():].lstrip('，,。')
    if (_ACCOUNT_PAIR.fullmatch(task) or _OWN_LOOKUP.fullmatch(task)
            or advisory_routing._SELF_TOPIC_REQUEST.fullmatch(command)
            or advisory_routing._CHART_REQUEST.fullmatch(task)
            or advisory_routing._FORTUNE_REQUEST.fullmatch(task)):
        return True
    # A bare mention leaves the restriction in place. Standalone permission
    # must be complete, including any instruction to continue.
    if not grant['permit'] or grant['source'].startswith(('把', '将')):
        return False
    return bool(re.fullmatch(r'(?:了|吧)?(?:[，,。]?(?:帮我们?)?继续'
                             r'|[，,。](?:接下来|下一步)(?:看|做)什么[呢？?]*)?', task))


_OTHER_PAIR = re.compile(
    rf'(?:[替帮为给](?:我的?)?|[两二2][个位名]){advisory_days._OTHER_SUBJECT.pattern}'
    rf'|[他她](?:们|俩|两[个人位])|{advisory_days._OTHER_SUBJECT.pattern}[和与跟]{advisory_days._OTHER_SUBJECT.pattern}')


def _other_pair_topic(turns):
    """Follow the participants only through an uninterrupted exchange, newest first."""
    if not any(_PAIR.search(text) for text in turns):
        return False
    for text in turns:
        active = advisory_days.active_text(text)
        if (not active or shape_knowledge.text_task(text) or _STOP.search(active)
                or _DECLINE_PAIR.search(active) or _OWN_LOOKUP.fullmatch(active)
                or _SELF.search(account_request(active)) or _MY_SIDE.search(active)
                or re.search(r'我们?俩|(?:看|算|查)自己的', active)):
            return False
        if _PAIR.search(active) and (advisory_days.OTHER_PERSON.search(active) or _OTHER_PAIR.search(active)):
            return True
        # A reply may supply the actual birth details instead of asking for a field.
        if not (_continues_source_scope(active) or _GROUP.search(active) or BIRTH_DATE.search(active)
                or re.search(r'^(?:[他她]们?|[男女甲乙]方|另一位|双方)?的?(?:出生[地日时在于]|生于|生在|时辰)'
                             r'|[点时分日号]出生|^\d{4}[-./]\d{1,2}[-./]\d{1,2}', active)):
            return False
    return False


def pair_excludes_account(question, recent):
    """A standing refusal survives ambiguous turns within the existing task window."""
    turns = [question, *(row['content'] for row in reversed(recent) if row['role'] == 'user')]
    same_topic = True
    for index, text in enumerate(turns):
        if shape_knowledge.text_task(text):
            same_topic = False
            continue
        if _refused_source(text):
            if not index:
                return True
            if _ONGOING.search(text):
                return not _OWN_LOOKUP.fullmatch(re.sub(r'\s+', '', question))
            if same_topic and not _TURN_ONLY.search(text):
                return True
            continue
        if (_STOP.search(text) or _DECLINE_PAIR.search(text)
                or re.fullmatch(r'(?:先|就)?(?:算了|停(?:止|下|一下)?)[吧。！!]*', text)):
            # Ending the comparison releases a topic-only limit, not a standing refusal.
            same_topic = False
        request = account_request(text)
        if _USE_ACCOUNT.search(request):
            if _authorizes_account(text):
                # A grant releases earlier restrictions, not a later change of participants.
                turns = turns[:index]
                break
            same_topic = False
        same_topic = same_topic and _continues_source_scope(text)
    return _other_pair_topic(turns)


def uses_account_pair(question):
    return bool(_PAIR.search(question) and len(re.findall(_PILLAR, question)) in (3, 4)
                and _SELF.search(account_request(question)))


def pasted_natal_request(question):
    """An excluded source or flow layer can coexist with an explicit natal request."""
    if _PAIR.search(question) and not _DECLINE_PAIR.search(question) and not _STOP.search(question):
        rest = _DECLINE_FLOW.sub('', question)
        if rest != question and uses_account_pair(question):
            return rest
        if len(_inline(question, None)) == 2:
            return _DECLINE_SOURCE.sub('', _ACCOUNT_CHART.sub('我的八字', rest))
    return None


def _inline(question, profile):
    # Seven pillars allow both 3+4 and 4+3. Honour a visible separator;
    # never assign a missing birth hour by trying each possible chart.
    cols = list(re.finditer(_PILLAR, question))
    n = len(cols)
    if n not in (3, 4, 6, 7, 8):
        return []
    if n == 7:
        def boundary(i):
            gap = question[cols[i-1].end():cols[i].start()]
            if re.search(r'[^年月日时柱、，, /　]', gap):
                return 3
            if re.search(r'[、，,/]', gap):
                return 2
            return int(bool(gap.strip('年月日时柱')))
        left, right = boundary(3), boundary(4)
        if left == right:
            return []
        split = 3 if left > right else 4
    else:
        split = n if n < 5 else n // 2
    people = []
    labels = []
    cursor = 0
    for row in (cols[:split], cols[split:]):
        if not row:
            continue
        start = row[0].start()
        if not _GROUP.fullmatch(question[start:row[-1].end()]):
            return []
        prefix = question[cursor:start]
        if re.search(r'(?:流[年月日时]|大运)[：:是为\s]*$', prefix):
            return []
        header = re.sub(r'([甲乙])\s*[:：]', r'\1方', prefix)
        header = re.sub(r'[\s，,：:（()）]', '', header)
        side, who = _LABEL.search(header).groups()
        cursor = row[-1].end()
        after = re.match(r'\s*(?:是|为|属于)\s*([甲乙]方)', question[cursor:])
        if after:
            if side and side != after[1]:
                return []
            side = after[1]
            cursor += after.end()
        labels.append(side)
        gender = 'unknown' if not who else 'male' if who[0] in '男乾' else 'female'
        people.append({'pillars': [col[0] for col in row], 'gender': gender})
    if len(people) == 2:
        if labels[0] and labels[0] == labels[1]:
            return []
        if labels[0] == '乙方' or labels[1] == '甲方':
            people.reverse()
        return people
    if len(people) == 1 and profile and _SELF.search(account_request(question)):
        # A pasted chart identified as the user's own leaves the other person unknown.
        identities = {m[1] or m[2] for m in _MY_SIDE.finditer(re.sub(r'\s+', '', question))}
        if len(identities) > 1 or labels[0] in identities or _MY_ROW.search(_ACCOUNT_CHART.sub('我的八字', header)):
            return []
        p = profile.get('pillars') or {}
        slots = ['year', 'month', 'day'] + (['hour'] if profile.get('hour_known') else [])
        if all(p.get(k) for k in slots):
            people.insert(1 if labels[0] == '甲方' or '乙方' in identities else 0,
                          {'pillars': [p[k] for k in slots], 'gender': profile.get('gender') or 'unknown'})
    return people


def _scene(text):
    if re.search(r'合作|团队|共事|创业|同事', text):
        return 'team'
    if re.search(r'合婚|伴侣|夫妻|婚恋|婚姻|恋人', text):
        return 'partners'
    return None


def _pair_follow(text):
    if (_NEW_PAIR.search(text) or _STOP.search(text) or _DECLINE_PAIR.search(text)
            or _PAIR_INPUTS.search(text) or not account_request(text)):
        return False
    return _follow_topic(text)


def birth_pair_request(question):
    """A request about us with a birth date, not a chart or consent to read one."""
    if not _PAIR.search(question) or re.search(_PILLAR, question) or shape_knowledge.text_task(question):
        return False
    # A leading topic change ends the old pair. Only a new, complete command counts.
    text = advisory_days.active_text(question.replace('\n', '，'))
    text = re.sub(r'^换个?话题[，,。；;！!]+', '', text)
    if _STOP.search(text) or _DECLINE_PAIR.search(text) or not re.search(r'出生|生于|生辰|生日|生的', text):
        return False
    # ISO dates and lunar dates without a final 日 are input cues only.
    if not (BIRTH_DATE.search(text) or re.search(
            r'\d{4}(?:[-./]\d{1,2}[-./]\d{1,2}|年.{1,3}月[初廿一二三四五六七八九十]{2,3})', text)):
        return False
    clauses = re.split(r'[，,。！？!?；;]', text)
    if any(_INDIRECT_SPEECH.search(part) for part in clauses):
        return False
    for clause in clauses:
        if '我' not in clause:
            continue
        request = _ACCOUNT_CHART.sub(_account_reference, clause)
        request = re.sub(r'(?:按|用|根据)(?:生辰)?八字', '', request)
        request = re.sub(r'([和跟与])(?:[男女]?朋友|同事|同学|伴侣)', r'\1对方', request)
        if _REQUEST_PAIR.fullmatch(request):
            return True
    return False


def comparison(question, recent, profile, *, same_profile=None):
    """Accept explicit pasted pairs or a deliberate selection plus one pasted chart.
    Follow only uninterrupted requests by the same user, never text from a model.
    """
    if birth_pair_request(question):
        # Free text cannot confirm a place/time zone. Let the user select both
        # people in the existing form; do not infer, access or bind a chart.
        note = '' if pair_excludes_account(question, recent) else '你的生辰如果已存好，直接选就行，不用重填。'
        return note + '在合盘页点右上角「＋」添加对方，核对你们两人的生辰后，点「开始合盘」。'
    if _DECLINE_PAIR.search(question) or _STOP.search(question) or shape_knowledge.text_task(question):
        return None
    people = None
    scene = _scene(question)
    if re.search(_PILLAR, question):
        if not _PAIR.search(question):
            return None
        if uses_account_pair(question) and pair_excludes_account(question, recent):
            return _ASK_PAIR.split('。')[0] + '。'
        people = _inline(question, profile)
    elif _pair_follow(question):
        for row in reversed(recent):
            if row['role'] != 'user':
                continue
            previous = row['content']
            if re.search(_PILLAR, previous):
                if (_PAIR.search(previous) and not _DECLINE_PAIR.search(previous)
                        and not _STOP.search(previous) and not shape_knowledge.text_task(previous)):
                    if uses_account_pair(previous):
                        if pair_excludes_account(question, recent):
                            return None
                        if same_profile and not same_profile(previous):
                            return '请重新确认本人的资料。若要按当前档案看，请写「用我的八字和对方合盘」，并附上对方的三柱或四柱。'
                    people = _inline(previous, profile)
                    scene = scene or _scene(previous)
                break
            if not _pair_follow(previous):
                break
            scene = scene or _scene(previous)
    if people is None:
        if _REQUEST_PAIR.fullmatch(re.sub(r'\s+', '', question)):
            return _ASK_PAIR
        return None
    if len(people) != 2:
        return _ASK_PAIR if account_request(question) else _ASK_PAIR.split('。')[0] + '。'
    scene = scene or 'general'
    try:
        result = dao_compute.pair(people, scene)
    except ValueError:
        return '这两组干支没有通过核对。请按年、月、日、时的顺序分两行填写，时柱不清楚可省略。'
    except RuntimeError:
        return '双向匹配暂时没有算完，请稍后重试。'
    # Expose exact structural checks only. Omit calibration, sensitivity weights,
    # text alignment scores and unresolved marriage rules even in partner mode.
    directions = [{k: d[k] for k in ('source', 'receiver', 'perspective', 'day_role', 'source_pillars', 'supply') if k in d}
                  for d in result['directions']]
    return {'scene': scene, 'people': result['people'], 'directions': directions,
            'day_comparison': dao_compute.day_comparison(result),
            'relations': result['relations'], 'cross_half': result['cross_half'],
            'missing_hours': result['missing_hours']}
