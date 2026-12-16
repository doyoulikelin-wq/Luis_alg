"""Positional evidence for 论道. No weights, inferred personal events or private text."""
import reading_context as rc
from reading_notes import stage

VERSION = 'Y1212-positions-2.3'
_NATAL = '年月日时'
_FLOW = ('大运', '流年', '流月', '流日', '流时')
_LEVEL = ('干', '支本气', '支第二藏', '支第三藏')
# GX-120-TOPK-V2.1 convention. A target element is not evidence of completed conversion.
_TARGET = {frozenset(pair): e for pair, e in zip(
    ('甲己','乙庚','丙辛','丁壬','戊癸','子丑','寅亥','卯戌','辰酉','巳申','午未'), '土金水木火土木火金水火')}
_HARMONIES = ('亥卯未', '寅午戌', '巳酉丑', '申子辰')
# GX PUNISH_PAIRS excludes 寅申 and 丑未. Those pairs alone count only as clashes.
_PUNISH = ('子卯', '寅巳', '巳申', '丑戌', '戌未')
_THREE_PUNISH = ('寅巳申', '丑戌未')


def palace_row(branch):
    """Each stem has its own cycle on this branch, including hidden stems."""
    return {s: stage(s, branch) for s in rc._STEMS}


def _stars(pillar, master, day=False):
    row = rc._pillar(pillar, master)
    return ['日主' if day else row['stem']['ten_god'],
            *(item['ten_god'] for item in row['hidden_stems'])]


def _flanks(left, right):
    return [a + '、' + b for a, b in (('伤官','劫财'), ('劫财','伤官')) if a in left and b in right]


def _officer(stars):
    """D03: enumerate competing positional readings. None marks missing hour."""
    day = stars['日']
    if '正官' not in day:
        return {'日支正官': '未藏'}
    i = day.index('正官')
    left = stars['月']
    result = {'日支正官': _LEVEL[i], '同柱伤劫': [p for p, row in stars.items() if _flanks(row, row)]}
    if '时' not in stars:
        return {**result, '月时分居': None}
    right = stars['时']
    return {**result, '月时分居': _flanks(left, right),
            '两干': _flanks(left[:1], right[:1]),
            '两侧干或本气': _flanks(left[:2], right[:2]),
            '两支本气': _flanks(left[1:2], right[1:2]),
            '两支任意藏位': _flanks(left[1:], right[1:]),
            '三支同藏位': _flanks(left[i:i+1], right[i:i+1]),
            '隔月年时': _flanks(stars['年'], right)}


def _branch_links(positions, focus=None):
    # Preserve simultaneous relations. Group repeated branches by their actual positions.
    branches = {v[1] for v in positions.values()}
    groups = [(pair, pair + '刑') for pair in _PUNISH]
    groups.extend((trio, trio + '三刑三支齐备') for trio in _THREE_PUNISH)
    for b in '辰午酉亥':
        if sum(v[1] == b for v in positions.values()) > 1:
            groups.append((b, '自刑'))
    for trio, element in zip(_HARMONIES, '木火金水'):
        found = branches.intersection(trio)
        if len(found) == 2 and trio[1] in found:
            groups.append((found, '半合候' + element))
    for chars, label in groups:
        if focus and positions[focus][1] not in chars:
            continue
        if branches.issuperset(chars):
            yield '、'.join(p + b for p, (_, b) in positions.items() if b in chars) + ' ' + label


def _relations(positions):
    """Keep shared positions; distinguish candidate landing, half combination and full triplet."""
    lines, roots = [], {}
    principal = {p: rc._stem(rc.hidden_stems(b)[0], positions['日'][0])['element']
                 for p, (_, b) in positions.items()}
    for row in rc._interactions(positions):
        pair = row['characters']
        key = row['relation']
        at = '、'.join(p + c for p, c in zip(row['positions'], pair))
        if key in ('天干五合', '六合'):
            element = _TARGET[frozenset(pair)]
            key += '候' + element
            if row['relation'] == '天干五合':
                roots[element] = [p + b for p, (_, b) in positions.items() if principal[p] == element]
            else:
                target = [p + positions[p][1] for p in row['positions'] if principal[p] == element]
                if target:
                    key += '，合支中本属' + element + '者' + '、'.join(target)
        lines.append(at + ' ' + key)
    lines.extend(_branch_links(positions))
    return lines, roots


def _periods(natal, flows, master, stars):
    """Report real supplied layers separately. Do not fill absent natal pillars."""
    result = {}
    for name, value in flows.items():
        gods = _stars(value, master)
        signs = value[0] + rc.hidden_stems(value[1])
        result[name] = {
            '柱': value, '日干查十二宫': stage(master, value[1]),
            '各干查此支': palace_row(value[1]),
            '财干查此支': {g + stars[g][0][-1]:stage(stars[g][0][-1], value[1])
                          for g in ('正财', '偏财') if g in stars},
            '明干': signs[0] + gods[0],
            '地支': value[1], '本气': signs[1],
            '藏干': [s + g for s, g in zip(signs[1:], gods[1:])],
            '原局再见': [g for g in dict.fromkeys(gods) if g in stars],
        }
    result['与流层有关'] = period_links(natal, flows)
    return result


def period_links(natal, flows):
    """Chinese position -> pillar maps. Add only supplied layers, from luck down to hour."""
    positions = dict(natal)
    lines = []
    for name in _FLOW:
        if not flows.get(name):
            continue
        repeated = flows[name][1] in {v[1] for v in positions.values()}
        positions[name] = flows[name]
        # A later branch can complete a half combination without rewriting the earlier window.
        groups = {}
        for row in rc._interactions(positions, focus=name):
            key = row['relation']
            if key == '同支':
                continue
            symbols = row['characters']
            if key in ('六合', '天干五合'):
                key += '候' + _TARGET[frozenset(symbols)]
            group = groups.setdefault((key, frozenset(symbols)), {})
            group.update(zip(row['positions'], symbols))
        layer = []
        for (key, _), group in groups.items():
            by_char = {}
            for p in positions:
                if p in group:
                    by_char.setdefault(group[p], []).append(p)
            layer.append('、'.join('/'.join(ps)+c for c, ps in by_char.items()) + ' ' + key)
        layer.extend(_branch_links(positions, name))
        for line in layer:
            if repeated and '三支齐备' in line:
                line += '（此层复见，前已齐支）'
            lines.append(line)
    return lines


def _routes(present):
    """Name possible checks; no channel is certified by mere co-presence."""
    wealth = bool(present & {'正财', '偏财'})
    seals = bool(present & {'正印', '偏印'})
    result = []
    if wealth and present & {'比肩', '劫财'}:
        result.append('比劫制财')
    if wealth and seals:
        result.append('财损印')
    if '七杀' in present:
        if seals:
            result.append('杀印相生')
        if '食神' in present:
            result.append('食神制杀')
    if '伤官' in present and '正官' in present:
        result.append('伤官制官')
        if wealth:
            result.append('伤官生财、财生官')
        if seals:
            result.append('印制伤官')
        if '劫财' in present:
            result.append('劫财生伤官')
    if '偏印' in present and '食神' in present:
        result.append('偏印制食')
    return result


def _markers(natal, gender):
    # Lookup positions only. No identity or relationship event follows from a marker.
    places = {}
    for src in ('年', '日'):
        b = natal[src][1]
        target = next(t for trio, t in zip(_HARMONIES, '子卯午酉') if b in trio)
        places[src+'支查桃花'] = target
    y, z = natal['年']
    idx = rc._BRANCHES.index(z)
    places['年支查红鸾'] = rc._BRANCHES[(3-idx) % 12]
    if gender != 'unknown':
        forward = (rc._STEMS.index(y) % 2 == 0) == (gender == 'male')
        places['年柱查元辰'] = rc._BRANCHES[(idx + (7 if forward else 5)) % 12]
    return {label: [p + b for p, (_, b) in natal.items() if b == target]
            for label, target in places.items()}


def yang_evidence(pillars, gender='unknown', flows=None):
    """Apply 1212 follow-up distinctions to the given person's chart, never a pooled chart.

    pillars is year/month/day[/hour]; flows is luck/year/month/day/hour (None for unknown).
    The chart provider checks calendar consistency. This is a positional reading, not a scorer.
    """
    if gender not in ('male', 'female', 'unknown'):
        raise ValueError('请选择男、女或未知')
    if not isinstance(pillars, (list, tuple)) or len(pillars) not in (3, 4) or not all(map(rc.valid_pillar, pillars)):
        raise ValueError('请提供年、月、日柱和可选的时柱')
    if flows is None:
        flows = [None] * 5
    if (not isinstance(flows, (list, tuple)) or len(flows) != 5
            or not all(v is None or rc.valid_pillar(v) for v in flows)):
        raise ValueError('流层按大运、流年、流月、流日、流时给出，未知留空')
    periods = {p: v for p, v in zip(_FLOW, flows) if v}
    natal = dict(zip(_NATAL, pillars))
    master = natal['日'][0]
    rows = {p: _stars(v, master, p == '日') for p, v in natal.items()}
    stars = {}
    for p, (stem, branch) in natal.items():
        for i, (s, g) in enumerate(zip(stem + rc.hidden_stems(branch), rows[p])):
            if g != '日主':
                stars.setdefault(g, []).append(p + _LEVEL[i] + s)
    same = {}
    for s in dict.fromkeys(v[0] for v in natal.values()):
        hidden = [p + b for p, (_, b) in natal.items() if s in rc.hidden_stems(b)]
        if hidden:
            same[s] = {'明': ''.join(p for p, (a, _) in natal.items() if a == s), '藏': hidden}
    seat = rows['日'][1]
    links, roots = _relations(natal)
    stages = {p: stage(master, b) for p, (_, b) in natal.items()}
    facts = {'性别': gender, '已知柱': natal, '日支本气': seat, '明藏': stars,
             '日主': master, '十干对本日主的十神查表': {s: rc._stem(s, master)['ten_god'] for s in rc._STEMS},
             '明面五行': {p: a + rc._stem(a,master)['element'] + b +
                       rc._stem(rc.hidden_stems(b)[0],master)['element'] for p,(a,b) in natal.items()},
             '同干明藏': same, '日干查十二宫': stages, '月干自坐': stage(*natal['月']),
             '逐干十二宫': {p+'支'+b: palace_row(b) for p, (_, b) in natal.items()},
             '原局关系': links, '干合候选五行在原局本属支': roots,
             '日冲来自': [p + b for p, (_, b) in natal.items()
                       if abs(rc._BRANCHES.index(b) - rc._BRANCHES.index(natal['日'][1])) == 6],
             '神煞仅列已知字位': _markers(natal, gender)}
    teaching = {'第五问': '年看父母，月看身边同辈，日看自己与夫妻，时看子女。问夫妻先核日位喜忌。'}
    teaching['合冲刑'] = ('原局与流层分读，依大运、流年、流月、流日、流时逐层加入已知柱。'
                       '冲合刑可并见，共用字位不重复计证。半合与三支齐备分查，齐支不直接判成化或应事。')
    refs = ['《三命通会·论遁月时》宫位', '《子平真诠·论支中喜忌逢运透清》同字藏透']
    pending = ['全局喜忌不能直接指定局部喜忌。见合留作候选，成化、制化效果与应事另核。']
    paths = _routes(stars.keys())
    if paths:
        pending.append('仅据明藏共见列待查路径，未定生效或强弱。' + '、'.join(paths))
    questions = []
    if '时' not in natal:
        pending.append('时柱未知，未见只限已知三柱，运时不能补本命。')
    if roots:
        teaching['干合'] = '取化时先查本属地支，藏有同五行只作旁证。同属多支或没有本属支，取舍待核。'
    if any('六合' in line for line in links):
        pending.append('支合按本属支取人待核。两组合若共字，先区分各自取象与连续传递。')
    if any('半合' in line for line in links):
        refs.append('《三命通会·论支元三合》两支与三支分查')
        pending.append('半合不按三支齐全。共用一支的多组合保留，先后与主次待核。')
    if '正财' in stars or '偏财' in stars:
        facts['财干查月日两支'] = {g + stars[g][0][-1]:
                              [stage(stars[g][0][-1], natal[p][1]) for p in '月日']
                              for g in ('正财','偏财') if g in stars}
    if stages['月'] == '绝':
        pending.append('G10 月柱按日干取绝。重视自己的看法、能否独立执行、谁实际受益分开查。')
        questions.append('你怎样区分日位的本人和配偶？月柱的「绝」会影响取舍吗？')
    if seat == '比肩':
        teaching['BJ-D/D05'] = '喜看共同承担，忌看相持。年月多见不单独翻案，助力与分歧可以并存。'
        if gender == 'male' and ('正财' in stars or '偏财' in stars):
            pending.append('比肩帮身与制财分查，先核财星是否真受制，再谈伴侣资源和决策。')
        questions.append('你依据哪一处判日支比肩的喜忌？别处同星换了位置，具体哪句话会变？')
    if seat == '正财':
        if gender == 'male':
            teaching['ZC-D/D01'] = '财喜可谈分担。身弱、印用、坐财为忌齐备才查资源压力，不能直接归责伴侣。'
            refs.append('《三命通会·论正财》财旺身衰也有家人分担的读法')
            if '正印' in stars or '偏印' in stars:
                pending.append('印是否起用、坐下正财与别处财各自是否损印须分别核实。')
            elif '时' in natal:
                pending.append('四柱明藏未见印，排除财损原局用印这一说法。')
        elif gender == 'female':
            teaching['D01'] = '配偶支持要结合财的喜忌、官星与实际分工，日财不替代官星。'
        questions.append('涉及共同支出时，谁提议、谁决定、谁减轻了负担？实际感受怎样？')
    if gender == 'male' and '偏财' in rows['年'][1:] and rows.get('时', [None])[0] == '偏财':
        pending.append('PC-0 年支藏偏财、时干同字。交往机会、实际所得和伴侣边界分开核实。')
    if gender == 'female' and rows['月'][0] == '伤官':
        pending.append('月干伤官与日坐伤官分查。表达、财星通关、印的制约分别核实。')
    if gender == 'female':
        clip = facts['女命伤劫位置核对'] = _officer(rows)
        if '月时分居' in clip:
            if clip['月时分居']:
                teaching['D03'] = '女命伤劫相夹若成立，单凭正官为喜不消去提醒。原说未定夹法，不能断婚变。'
                pending.append('正官取本气还是兼藏、两侧能否跨层或逆序待核。劫财可生伤，不能直接说劫财克官。')
                refs.append('《三命通会·六乙鼠贵》仅对照两侧夹日的位置用法')
                if seat == '正官' and clip['两支本气']:
                    pending.append('三支本气夹官必同时见日冲，两者不能重复计证。')
                questions.insert(0, '请指出伤官、正官、劫财各取哪个字。只换一处，你还会说夹吗？')
            elif clip['月时分居'] == []:
                pending.append('按月时分居不成立。全盘两星同见或同柱共见均不自动构成夹。')
    if periods:
        facts['外来流层'] = _periods(natal, periods, master, stars)
        incoming = {g for v in periods.values() for g in _stars(v, master)}
        if '比肩' in stars and '比肩' in incoming:
            teaching['BJ-0/再见'] = '比肩再来先查强弱。身弱可兼扶助与忙碌，身强另查竞争。数量不直接定过量。'
        if '七杀' in stars and '食神' in incoming:
            pending.append('核流层食神是否实际制杀。若原杀有用，受制可能削弱其作用。')
    if '七杀' in stars:
        teaching['QS-0'] = '七杀有用仍查过旺及食制、印化、财损印。情绪与机会分开，时柱印化不可用食制替代。'
    if not questions:
        questions.append('你先取哪个位置、哪个字？换掉什么条件，你会改判？')
    return {'version': VERSION, 'facts': facts, 'teaching': teaching, 'references': refs,
            'hypotheses': pending, 'questions': questions}
