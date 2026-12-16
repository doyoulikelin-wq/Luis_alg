"""Shared, limited evidence for the App and regular lab. No teaching transcripts."""
import re

import dao_compute
import dao_yang
import shape_knowledge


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
    '只比较本次明确给出的两组原局，按输入顺序为甲方和乙方，不替换为其他命盘。'
    '系统已在开头逐字展示 day_comparison，直接接着解释双方作用和相处条件，无需重复。'
    '两向可以同为一种十神，差异另看其他柱，不能用年干、藏干或甲乙代号偷换日干。'
    'source 为作用方，receiver 为接收方，day_role 以接收方日主查来源方日干。'
    'source_pillars 中明干和藏干按受方读，本方明干才是来源方自读。讲每个十神标清谁看谁、哪一柱。'
    'cross_half 是两张本命盘间含中神的半合候选，只作位置补充，不并入数值。'
    '跨盘只记字位关系，不能把另一人的透干借来作本人成化依据，不擅定哪一组一定压过另一组。'
    '补足路径仅按 supply 的有根明干同类或相生路径，空路径不可声称已补足。'
    '时柱或排运性别未给则保持未知。这里只核对本命，未给流盘、成化证据或吉凶评分。'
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


_PAIR = re.compile(r'合盘|合婚|配对|八字匹配|(?:可以|能否|适合|能不能)在一起|(?:他俩|她俩|我们俩|两人|两个人|两个盘|两张盘|两组八字).{0,10}(?:相处|适合|合适|匹配|合作|相配|互补)')
_SELF = re.compile(r'我(?:的(?:八字|四柱|命盘|盘))?[和与跟]|(?:和|与|跟)我(?:做|来|看)?合(?:盘|婚)|(?:和|与|跟|用)(?:我的(?:四柱|八字|盘|命盘)|(?:当前|选中|上方|保存的)(?:测试)?(?:四柱|八字|盘|命盘))')
DECLINE_CHART = re.compile(r'(?:(?:先不|别|不要|暂不|不必|不用|不)(?:再)?(?:看|用|参考|代入|结合|分析|谈)|脱离|撇开|抛开)'
                           r'(?:我|我们|自己|双方|当前|选中|保存)?的?(?:八字|四柱|命盘|本命|生辰|这[张个]盘|盘)')
_PILLAR = r'[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]'
_GROUP = re.compile(_PILLAR + r'(?:[年月日时柱、，, /　]*' + _PILLAR + r'){2,3}')
_FOLLOW = re.compile(r'这两|他俩|她俩|双方|两人|甲方|乙方|合盘|反过来|哪个方向|互补|谁对谁')
_GENDER = re.compile(r'(男命?|女命?|乾造|坤造)[\s，,：:的八字四柱是为]*$')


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
    for row in (cols[:split], cols[split:]):
        if not row:
            continue
        start = row[0].start()
        if not _GROUP.fullmatch(question[start:row[-1].end()]):
            return []
        who = _GENDER.search(question[:start])
        gender = 'unknown' if not who else 'male' if who[1][0] in '男乾' else 'female'
        people.append({'pillars': [col[0] for col in row], 'gender': gender})
    if len(people) == 1 and profile and _SELF.search(question) and not DECLINE_CHART.search(question):
        p = profile.get('pillars') or {}
        slots = ['year', 'month', 'day'] + (['hour'] if profile.get('hour_known') else [])
        if all(p.get(k) for k in slots):
            people.insert(0, {'pillars': [p[k] for k in slots], 'gender': profile.get('gender') or 'unknown'})
    return people


def comparison(question, recent, profile):
    """Accept explicit pasted pairs or a deliberate selection plus one pasted chart.
    Reuse only an immediately related user's supplied pair, never text from a model.
    """
    if re.search(r'(?:不要|不用|别|不想|不必|不需要).{0,4}(?:合盘|配对|合婚)', question):
        return None
    source = question
    if not re.search(_PILLAR, source) and _FOLLOW.search(question):
        previous = next((r['content'] for r in reversed(recent) if r['role'] == 'user'), '')
        if _PAIR.search(previous) and len(_inline(previous, None)) == 2 and not shape_knowledge.text_task(previous):
            source = previous
    if not _PAIR.search(source) or not _GROUP.search(source):
        return None
    people = _inline(source, profile)
    if len(people) != 2:
        return '请分两行分别给出甲方和乙方的年、月、日柱，时柱未知可留空。要用已选的盘，请明确写「用我的八字和对方合盘」。'
    scene = ('team' if re.search(r'合作|团队|共事|创业|同事', question + source)
             else 'partners' if re.search(r'合婚|伴侣|夫妻|婚恋|婚姻|恋人', question + source)
             else 'general')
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
