"""Verify explicit chart and calendar claims. Silence means no actionable mismatch."""
import re

import reading_context as rc
import reading_notes as notes


_STEM = f'[{rc._STEMS}]'
_BRANCH = f'[{rc._BRANCHES}]'
_ELEMENT = f'[{rc._ELEMENTS}]?'
_GOD = '(?:' + '|'.join(notes.DAY_HEADINGS) + ')'
_STAGE = '(?:' + '|'.join(notes.STAGES) + ')'
_LINK = '(?:也|又|就|正)?(?:是|为|透出?的?|属|作|[:：=＝])?'
# Only check direct assertions starting a clause. Keep conditions and corrections
# together across commas, so a quoted premise never becomes an assertion.
_NON_DECLARATIVE = re.compile(
    r'[?？“”‘’「」『』《》"`]|^>|假使|前提|设想|举个|例如|你提到|你问|提到过|上次说|之前说|原文|说反|'
    r'假设|假如|比如|举例|若|如果|倘|即使|要是|可能|或许|也许|未必|假定|或者|一旦|的话|未定|未明|未提供|尚未|'
    r'是否|会不会是|是不是|难道|怎么|为何|哪|吗|呢|说法|说过|你说|原话|引用|有人说|误|错|更正|纠正|撤回'
)
_NEGATED = re.compile(
    r'并非|不是|不应|不能|不对|不在|没有|并不|未透|不透|不成立|'
    r'不该|不算|不作|不认|不一定|未见|不见|还是|不符合|不准确|有疑问|存疑|不妥|不正确|不属|不为|不适用'
)
_NON_ASSERTION = re.compile(_NON_DECLARATIVE.pattern + '|' + _NEGATED.pattern)
_OTHER = re.compile(
    r'对方|他|她|朋友|男方|女方|甲方|乙方|另一|别人|双方|伴侣的|配偶的|同事的|孩子的|家人的|别的盘|'
    r'(?:父亲|母亲|父母|爸爸|妈妈|哥哥|姐姐|弟弟|妹妹|儿子|女儿|丈夫|妻子|老公|老婆|[你我][爸妈哥姐弟妹])(?!宫|星)'
)
_PERIOD = re.compile(
    r'大运|小运|流[年月日时]|岁运|今年|当年|本年|上月|下月|此时|现在|今日|去年|明年|本月|这个月|当月|今天|明天|时点|节气|这一天|当天|当日|\d+年'
)
_OTHER_TIME = re.compile(
    r'换日|交节|前后|昨天|昨日|明天|明日|前天|后天|上[一周月年]|下[一周月年]|改成|不同|以后|之前|曾经|'
    r'当年|去年|明年|前年|后年|[昨明][早晚夜晨]|那[天日年月时]|当[天日月时]|届时|过去|未来|农历|阴历|例子|假定|或是|'
    r'\d{1,4}(?:[年月日号时点]|[-/.]\d)|[一二三四五六七八九十]+[月日号时点]'
)
_PREFIX = re.compile(r'^(?:[•*#-]+)?(?:而|但|所以|还有|另外)?(?:你的?|本命|原局|命局|此盘|这盘|是|的)*')
_HOUR_ONLY = re.compile(
    r'^(?:时柱|时辰)(?:没排(?:出来)?|未知|不详|不知道|不明|没给|缺失)?[，,]?'
    r'(?:也|就)?(?:只|仅)(?:会)?(?:影响|决定|关系到)[^，,]{0,14}(?:外显|外观上显|表现方式|表达方式)(?:程度)?(?:[，,；;]|$)'
)
_UNKNOWN = '时柱未知，目前只能核对已知三柱。'

# A tentative transformation does not make the mapping of an element to
# two stems tentative. Keep this exception separate from other chart checks.
_TRANSFORM = re.compile(rf'^(?:若|如果)(?:真|真的)?(?:往[{rc._ELEMENTS}]走|合?化成?[{rc._ELEMENTS}])[，,]')
_VIEW = rf'对(?:于)?(?:你|日主|日元|{_STEM}{_ELEMENT}(?:日主|日元|日干)?)(?:来说|而言)?'
_ELEMENT_ROLE = re.compile(
    rf'(?:({_VIEW})[，,]?)?([{rc._ELEMENTS}])(?:五行)?({_VIEW})?(?:就|便|都|全)?(?:是|为|属于?)(?:你的)?{_GOD}(?=[，,；;]|$)'
)


def _element_issue(sentence, day):
    prefix = _TRANSFORM.match(sentence)
    claim = sentence[prefix.end():] if prefix else sentence
    match = _ELEMENT_ROLE.match(claim)
    if not match or _NON_ASSERTION.search(re.split('[；;]', claim, maxsplit=1)[0]):
        return
    before, element, after = match.groups()
    if (before and after) or (prefix and element not in prefix[0]):
        return
    tail = claim[match.end():]
    if tail and (not (before or after) or _OTHER.search(tail)
                 or re.search(rf'[?？“”「」]|{_STEM}|{_GOD}|说法|有误|错|不对', tail)):
        return
    view = re.search(_STEM, before or after or '')
    if view and view[0] != day:
        return
    index = rc._ELEMENTS.index(element) * 2
    stems = rc._STEMS[index:index + 2]
    roles = '，'.join(f"{s}{element}为{rc._stem(s, day)['ten_god']}" for s in stems)
    return f'{prefix[0] if prefix else ""}对日主{day}来说，{element}还要分阴阳，{roles}。'


_HIDDEN_ITEM = rf'({_STEM}){_ELEMENT}(?:{_LINK}({_GOD}))?'
_HIDDEN_CLAIM = re.compile(
    rf'(?:([年月日时]支|月令){_LINK}({_BRANCH})?|({_BRANCH})){_ELEMENT}(?:中|里|的)?'
    rf'(本气|藏干|藏有|藏|透出|透){_LINK}({_HIDDEN_ITEM}(?:[、及和]?{_HIDDEN_ITEM})*)'
)


def _hidden_issue(match, chart):
    label, stated, bare, kind, items = match.group(1, 2, 3, 4, 5)
    if label and label[0] not in chart:
        return _UNKNOWN
    branch = chart[label[0]][1] if label else bare
    hidden = rc.hidden_stems(branch)
    day = chart['日'][0]
    for stem, god in re.findall(_HIDDEN_ITEM, items):
        role = rc._stem(stem, day)['ten_god']
        if ((stated and stated != branch) or stem not in hidden
                or (kind == '本气' and stem != hidden[0]) or (god and god != role)):
            subject = f'本命{label}为{branch}' if label else branch
            facts = '、'.join(f"{h}（{rc._stem(h, day)['ten_god']}）" for h in hidden)
            return f'{subject}，本气为{hidden[0]}，藏干为{facts}。'
        # With an unknown hour a hidden stem may still be visible there.
        if kind.startswith('透') and len(chart) == 4 and all(p[0] != stem for p in chart.values()):
            return f'{branch}中藏{stem}，本命四柱天干未见{stem}。'


def _check(clause, chart):
    day = chart['日'][0]
    match = re.fullmatch(rf'(日主|日元|[年月日时]干)?({_STEM}){_ELEMENT}(见|在|临|坐|自坐)([年月日时]支)?'
                         rf'({_BRANCH}){_LINK}({_STAGE})(?:地|位|宫)?', clause)
    if match:
        label, stem, relation, position, branch, claimed = match.groups()
        if label and not position and relation in ('坐', '自坐'):
            position = label[0] + '支'
        if label and (label[0] not in chart or chart[label[0]][0] != stem):
            return _UNKNOWN if label[0] not in chart else f'本命{label}为{chart[label[0]][0]}。'
        if position and (position[0] not in chart or chart[position[0]][1] != branch):
            return _UNKNOWN if position[0] not in chart else f'本命{position}为{chart[position[0]][1]}。'
        actual = notes.stage(stem, branch)
        if claimed != actual:
            return f'按十二宫，{stem}见{branch}为{actual}。'
        return

    match = re.fullmatch(rf'([年月日时]干|日主)(?:({_STEM}){_ELEMENT})?(?:自坐|坐下)(?:({_BRANCH}))?'
                         rf'{_LINK}({_STAGE})(?:地|位|宫)?', clause)
    if match:
        label, stem, branch, claimed = match.groups()
        if label[0] not in chart:
            return _UNKNOWN
        own_stem, own_branch = chart[label[0]]
        actual = notes.stage(own_stem, own_branch)
        if (stem and stem != own_stem) or (branch and branch != own_branch) or claimed != actual:
            return f'{label}{own_stem}自坐{own_branch}，十二宫为{actual}。'
        return

    match = re.fullmatch(rf'({_STEM}){_ELEMENT}(?:日主|日元|日干)', clause)
    if match and match[1] != day:
        return f'本命日主为{day}。'

    if match := _HIDDEN_CLAIM.fullmatch(clause):
        return _hidden_issue(match, chart)

    match = re.fullmatch(rf'([年月日时]支|月令){_LINK}({_BRANCH}|{_STEM}){_ELEMENT}', clause)
    if match:
        label, branch = match.groups()
        if label[0] not in chart:
            return _UNKNOWN
        actual = chart[label[0]][1]
        if branch != actual:
            return f'本命{label}为{actual}，本气为{rc.hidden_stems(actual)[0]}。'
        return

    repeated = re.fullmatch(rf'(?:两个?|双)({_BRANCH}){_ELEMENT}(?:分别)?(?:落)?在([年月日时])支?[和与、及]([年月日时])支', clause)
    if repeated:
        clause = f'{repeated[2]}支与{repeated[3]}支同为{repeated[1]}'
    match = re.fullmatch(rf'([年月日时])支?[和与、及]?([年月日时])(?:两支|支)(?:同|都|均|皆){_LINK}({_BRANCH}){_ELEMENT}', clause)
    if match:
        first, second, branch = match.groups()
        if first not in chart or second not in chart:
            return _UNKNOWN
        if branch != chart[first][1] or branch != chart[second][1]:
            return f'本命{first}支为{chart[first][1]}，{second}支为{chart[second][1]}。'
        return

    clause = re.sub(r'([年月日时])柱(?:的)?天干', r'\1干', clause)
    match = re.fullmatch(rf'([年月日时]干|日主|日元){_LINK}(?:({_STEM}|{_BRANCH}){_ELEMENT})?'
                         rf'(?:(?:对(?:日主|日元)(?:{day}{_ELEMENT})?来说|对你来说|就)?{_LINK}({_GOD}))?(?:透出?|当令)?', clause)
    if match and (match[2] or match[3]):
        label, stem, god = match.groups()
    else:
        match = re.fullmatch(rf'(?:({_STEM}){_ELEMENT})?({_GOD})?(?:也|又)?(?:透出?|落)?在([年月日时]干)上?', clause)
        if match and (match[1] or match[2]):
            stem, god, label = match.groups()
        else:
            match = re.fullmatch(rf'({_STEM}){_ELEMENT}{_LINK}({_GOD})(?:透出?|当令)?', clause)
            if match:
                actual = rc._stem(match[1], day)['ten_god']
                if match[2] != actual:
                    return f'按本命日主{day}，{match[1]}为{actual}。'
            return

    if label[0] not in chart:
        return _UNKNOWN
    actual = chart[label[0]][0]
    if label[0] == '日':
        if stem and stem != actual:
            return f'本命{label}为{actual}。'
        if god and god != '比肩':
            return f'本命日主为{actual}，与日主同干的十神为比肩。'
        return
    role = rc._stem(actual, day)['ten_god']
    if (stem and stem != actual) or (god and god != role):
        return f'本命{label}为{actual}，对日主{day}为{role}。'


def issue(text: str, pillars: list[str]) -> str | None:
    if len(pillars) not in (3, 4) or not all(map(rc.valid_pillar, pillars)):
        return None
    chart = dict(zip('年月日时', pillars))
    alternate = rf'(?:以|按|换成|对|换作)({_STEM}){_ELEMENT}(?:为|当|的|作)?(?:日元|日主|日干)'
    for sentence in re.findall(r'[^。！？!?\n]+[？?]?', re.sub(r'[ \t*]', '', text)):
        if result := _element_issue(sentence, chart['日'][0]):
            return result
        if any(rule.search(sentence) for rule in (_NON_ASSERTION, _OTHER, _PERIOD, _OTHER_TIME)):
            continue
        if (in_view := re.search(alternate, sentence)) and in_view[1] != chart['日'][0]:
            continue
        if len(chart) == 3 and _HOUR_ONLY.match(_PREFIX.sub('', sentence)):
            return '时柱未知，不能把其影响限定在外显程度，补入时柱还可能改变强弱和组合。'
        sentence = re.sub(rf'[（(]({_GOD})[）)]', r'\1', sentence)
        sentence = re.sub(rf'([年月日时]干{_STEM}{_ELEMENT})[，,](?=(?:也?是|为|属){_GOD})', r'\1', sentence)
        for part in re.split('[，,；;]', sentence):
            # A list of hidden stems or two linked positions must stay together.
            clause = _PREFIX.sub('', part)
            if result := _check(clause, chart):
                return result
            if '、' in clause and not _HIDDEN_CLAIM.fullmatch(clause):
                for item in clause.split('、'):
                    if result := _check(_PREFIX.sub('', item), chart):
                        return result
            # Unqualified year/month/day pillars often describe calendar periods.
            pillar = re.fullmatch(rf'(?:你的?|本命|原局|命局)([年月日时]柱){_LINK}({_STEM}{_BRANCH})', part)
            if pillar:
                label, value = pillar.groups()
                if label[0] not in chart:
                    return _UNKNOWN
                if chart[label[0]] != value:
                    return f'本命{label}为{chart[label[0]]}。'
            if len(chart) == 3 and re.fullmatch(rf'时柱{_LINK}{_STEM}{_BRANCH}', clause):
                return _UNKNOWN
    return None


_TODAY = re.compile(r'(?:今天|今日)(?:公历)?(?:是|为|算|按|，)?(?:公历)?(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[号日]')
_OTHER_HOUR = re.compile(r'今[早晚夜晨]|早上|上午|中午|下午|晚上|凌晨|[上下]一?个时辰|\d{1,2}[:：]\d{2}')
_FLOW = re.compile(
    rf'(?:^(?:你的?)?今年的?(?=流年)|(?:^|[，,；;、：:])(?:本次|当下|此刻|现在|今天的?|今日的?|你的?)?)'
    rf'流([年月日时])(?:的)?(柱|天干|地支|干支|支|干)?'
    rf'(?:是|为|见|落在|走到|取|[：:])?({_STEM}{_BRANCH}|{_BRANCH}|{_STEM})'
    rf'(?=[，,。；;、！!]|[木火土金水冲合害刑为是与和跟又日时年月]|$)'
)
_POS = {'年':'year', '月':'month', '日':'day', '时':'hour'}
_IDENT = r'(?:甲方|乙方|男方|女方)'
_PAIR_STEM = re.compile(rf'({_IDENT})(?:本命|原局|的)?([年月日时])(?:柱天干|干)(?:是|为|透)?({_STEM})')
_PAIR_ROLE = re.compile(rf'({_IDENT})(?:的)?(?:日主|日干)?({_STEM})?{_ELEMENT}(?:看|见|论)'
                        rf'({_IDENT})(?:的)?([年月日时])?(?:柱天干|干)?({_STEM}){_ELEMENT}[，,]?{_LINK}({_GOD})')


def _parties(pair):
    parties = {label: p['pillars'] for label, p in zip(('甲方','乙方'),pair['people'])}
    genders = {p.get('gender') for p in pair['people']}
    if genders == {'male','female'}:
        for p in pair['people']:
            parties['男方' if p['gender']=='male' else '女方'] = p['pillars']
    return parties


_PAIR_SELF = re.compile(
    rf'({_IDENT}|甲|乙)(?:自读|看自己|看自身)(?:这|那)?([两二三四234])(?:枚|个|处)?({_STEM}){_ELEMENT}'
    rf'(?:都|全|均|皆)?(?:是|为|算作|算){_GOD}'
)
_PAIR_SEAT = re.compile(
    rf'(?:({_IDENT})(?:的|本命|原局)?)?([年月日时]干|日主|日元)({_STEM}){_ELEMENT}'
    rf'(?:自坐|坐下?|坐在)({_BRANCH}){_ELEMENT}(?:{_LINK}({_STAGE})(?:地|位|宫)?)?'
)


def _pair_clause(clause, parties, named):
    if match := _PAIR_SELF.fullmatch(clause):
        name, count, stem = match.groups()
        if name in ('甲', '乙'):
            name += '方'
        pillars = parties.get(name)
        if not pillars or pillars[2][0] != stem:
            return
        positions = [pos + '干' for pos, p in zip('年月日时', pillars) if p[0] == stem]
        if len(positions) == int(count.translate(str.maketrans('两二三四', '2234'))):
            positions.remove('日干')
            return f'{name}自读时，日干{stem}是日主，{"、".join(positions)}的{stem}为比肩'
    if match := _PAIR_SEAT.fullmatch(clause):
        name, label, stem, branch, stage = match.groups()
        index = '年月日时'.index(label[0])
        if not name:
            # A labelled stem identifies its owner only when both positions are known.
            owners = ('甲方', '乙方')
            if any(len(parties[n]) <= index for n in owners):
                return
            candidates = [n for n in owners if parties[n][index][0] == stem]
            if len(candidates) != 1 or any(parties.get(n) != parties[candidates[0]] for n in named):
                return
            name = candidates[0]
        pillars = parties.get(name)
        if not pillars or len(pillars) <= index or pillars[index][0] != stem:
            return
        actual = pillars[index][1]
        expected = notes.stage(stem, actual)
        if branch != actual or (stage and stage != expected):
            return f'{name}{label}{stem}坐{actual}' + (f'，十二宫为{expected}' if stage else '')


def _pair_repair(text, parties):
    # A denial before a semicolon does not negate the next independent claim.
    named = re.findall(_IDENT, text)
    sections = re.split(r'([；;])', text)
    for i in range(0, len(sections), 2):
        if _NEGATED.search(sections[i]):
            continue
        parts = re.split(r'([，,。！!\n])', sections[i])
        for j in range(0, len(parts), 2):
            if replacement := _pair_clause(parts[j].strip(), parties, named):
                parts[j] = parts[j].replace(parts[j].strip(), replacement)
        sections[i] = ''.join(parts)
    repaired = ''.join(sections)
    return repaired if repaired != text else None


def _pair_issue(sentence, parties):
    sentence = re.sub(rf'({_IDENT})(的)?日(?:主|元)', r'\1\2日干', sentence)
    for name, pos, stem in _PAIR_STEM.findall(sentence):
        if name not in parties:
            continue
        pillar = dict(zip('年月日时',parties[name])).get(pos)
        if not pillar:
            return f'{name}时柱未知，暂不判断时干。'
        if pos == '日' and pillar[0] != stem:
            return f'{name}本命日主为{pillar[0]}。'
        if pillar[0] != stem:
            return f'{name}本命{pos}柱是{pillar}，{pos}干为{pillar[0]}。'
    for target, day, src, pos, stem, claimed in _PAIR_ROLE.findall(sentence):
        if target not in parties or src not in parties:
            continue
        actual_day = parties[target][2][0]
        if day and day != actual_day:
            return f'{target}本命日主为{actual_day}。'
        if pos:
            p = dict(zip('年月日时',parties[src])).get(pos)
            if not p:
                return f'{src}时柱未知，不能推定时干。'
            if stem != p[0]:
                return f'{src}本命{pos}柱是{p}，{pos}干为{p[0]}。'
        actual = rc._stem(stem, actual_day)['ten_god']
        if claimed != actual:
            return f'以{target}日主{actual_day}看{src}{pos+"干" if pos else "的"}{stem}，是{actual}。'


_BOTH = r'(?:两种|两套|两个|两)(?:取法|算法|判法|方法|读法|法)'
_AGREE = r'(?:都|均|一致|同样)(?:判(?:作|为|成)?|视为|是|为)(喜用|喜|忌|待核)(?:神)?'
_JOINT = re.compile(
    rf'{_BOTH}(?:对|把|看)({_GOD})(?:本身)?{_AGREE}'
    rf'|({_GOD})(?:在|按|用)?{_BOTH}(?:中|里|下)?{_AGREE}'
)


def _check_agreement(text, votes):
    # Only a claim of unanimity is testable here. Keep a proposed reading intact.
    def clarify(match):
        a, x, b, y = match.groups()
        name, claim = a or b, x or y
        first = votes.get('五项复核',{}).get(name)
        second = votes.get('K5',{}).get(name)
        if not first or not second or first == second == claim.removesuffix('用'):
            return match[0]
        if first == second:
            return f'两种取法对{name}都判{first}'
        return f'{name}按五项复核为{first}，按第二种取法为{second}，两法未形成一致判断'
    changed = _JOINT.sub(clarify, text)
    return changed if changed != text else None


def check_sentence(text, checks):
    """Only replace a demonstrably wrong statement. Never check a quote or hypothetical as a fact."""
    compact = re.sub(r'[\s*]', '', text)
    pair = checks.get('pair')
    if not compact or (_NON_DECLARATIVE if pair else _NON_ASSERTION).search(compact):
        if not pair and _TRANSFORM.match(compact):
            return issue(text, checks.get('pillars') or [])
        return None
    if not _OTHER.search(compact) and not (pair and _NEGATED.search(compact)):
        if (not pair and checks.get('natal_verdicts') and not _PERIOD.search(compact)
                and not _OTHER_TIME.search(compact)):
            corrected = _check_agreement(text,checks['natal_verdicts'])
            if corrected:
                return corrected
        cal = checks.get('calendar', {})
        match = cal.get('date') and _TODAY.search(compact)
        context = compact[:match.start()] + compact[match.end():] if match else compact
        if not _OTHER_TIME.search(context):
            if match:
                y, m, d = map(int, cal['date'].split('-'))
                if (int(match[1] or y), int(match[2]), int(match[3])) != (y, m, d):
                    return f'按本次观测时区，今天是{y}年{m}月{d}日。'
            flow = checks.get('flow', {})
            for pos, field, value in _FLOW.findall(compact):
                if pos == '时' and _OTHER_HOUR.search(compact):
                    continue
                actual = flow.get(_POS[pos])
                if not rc.valid_pillar(actual):
                    continue
                if field in ('天干', '干'):
                    valid = value == actual[0]
                elif field in ('地支', '支'):
                    valid = value == actual[1]
                elif field in ('柱', '干支'):
                    valid = value == actual
                else:
                    valid = value in actual
                if not valid:
                    return f'本次所查流{pos}为{actual}。'
    if pair:
        if _PERIOD.search(compact) or _OTHER_TIME.search(compact) or _OTHER.search(re.sub(_IDENT, '', compact)):
            return None
        if len(pair['people']) != 2 or not all(
            len(person.get('pillars', [])) in (3, 4) and all(map(rc.valid_pillar, person['pillars']))
            for person in pair['people']
        ):
            return None
        parties = _parties(pair)
        if repair := _pair_repair(text, parties):
            return repair
        if not _NEGATED.search(compact):
            return _pair_issue(compact, parties)
        return None
    return issue(text, checks.get('pillars') or [])
