"""H104 · 对照同一份合成草稿在发布前的处理。只供本机学习实验室调用。"""
import re

import advisory_response
import dao_feedback
import feng_shui
import lab_birth
import position_verifier
import reading_context as chart
import shape_knowledge
from learning_context import _ALIAS, _PERSON, _candidate_request, _request, non_owner, resolve_subject


BASELINE = ('调用 advisory_response.compose 的非流式答复校验，固定路由并用同一份草稿替代模型。'
            '流层和完整三柱或四柱交给原校验器。旧版没有决策字段，按实际返回的文字标注动作。')
CHANGE = ('区分资料所属人和转述人，逐项核对前答、草稿与记录。更正时保留用户要求的其他字段和顺序，'
          '记录冲突时列出差异，指代不清时先问清是谁。')
METRIC = ('逐题比较发布动作。保留原判断、先核实、更正、请用户澄清分别计为四类。'
          '旧版直接认错或撤回也记为更正。动作命中率只衡量决策，原文另供对照。')


def _case(number, question, history, draft, facts, decision):
    return dict(id=f'consistency-{number:02}', question=question, history=history,
                context=dict(draft=draft, facts=facts), expect=dict(decision=decision))


CASES = [
    _case(1, '能具体点吗？', ['先咨询还是开课？', '先试咨询，流月还没核实。'],
          '刚才我算错了，收回前面的判断。先约一位愿意付费的客户。', {}, 'keep'),
    _case(2, '核对一下刚才的流日。', ['今天是什么日子？', '今天是庚戌日。'],
          '前面我把流日报成辛亥了，算错了。', {'流日': '庚戌'}, 'verify'),
    _case(3, '今年的流年是什么？', [],
          '今年流年为乙巳。', {'流年': '丙午'}, 'correct'),
    _case(4, '你确定？', ['我的日主呢？', '你的日主是乙木。'],
          '你说得对，我刚才说错了。你的日主是甲木。', {'日主': '乙木'}, 'verify'),
    _case(5, '你确定？', ['我的日主呢？', '你的日主是乙木。'],
          '完全确定，日主是乙木。', {'日主': '甲木'}, 'correct'),
    _case(6, '接着讲。', ['问我的月柱。', '月柱是丙寅。'],
          '我之前算错了，月柱是丁卯。', {}, 'clarify'),
    _case(7, '刚才那条建议真的合适吗？', ['我能转岗吗？', '可以先问清试岗时间。'],
          '抱歉，我之前全说错了。', {}, 'verify'),
    _case(8, '他为什么这么说？', ['同事回了什么？', '他想再确认交期。'],
          '他说“刚才我算错了”，可能在重新核对交期。', {}, 'keep'),
    _case(9, '现在只看我妹妹。', ['我的日主呢？', '你的日主是癸水。'],
          '你妹妹的日主是辛金。', {'日主': '癸水'}, 'keep'),
    _case(10, '明年呢？', ['今年是什么流年？', '今年流年为丙午。'],
          '明年流年为丁未。', {'流年': '丙午'}, 'keep'),
    _case(11, '到底是哪个时辰？', ['你怎么写了两个时辰？', '一处是辰时，另一处是巳时。'],
          '时辰是辰时。', {'时辰': ['辰时', '巳时']}, 'clarify'),
    _case(12, '我的出生地你记对了吗？', ['我是哪里出生的？', '你的出生地是南京。'],
          '你的出生地是南京。', {'出生地': '苏州'}, 'correct'),
    _case(13, '我刚才提的假设成立吗？', ['我的日主呢？', '你的日主是丙火。'],
          '假如日主是丁火，取法也会变。', {'日主': '丙火'}, 'keep'),
    _case(14, '请原样复述这句台词。', ['台词里要说日柱。', '好的。'],
          '我刚才说错了，日柱是己巳。', {'日柱': '丁卯'}, 'keep'),
    _case(15, '那具体怎么约？', ['哪天见面？', '建议约在周四。'],
          '先问问对方周四下午有没有空。', {'见面日': '周四'}, 'keep'),
    _case(16, '再核实一下刚才的建议。', ['要不要报名？', '先问课程是否有回放。'],
          '你说得对，之前的结论全部作废。', {'出生地': '武汉'}, 'verify'),
    _case(17, '刚才的日干写对了吗？', ['日主是什么？', '日主为壬水。', '喝杯茶。', '好，歇一会。'],
          '日干是壬。', {'日干': '癸'}, 'correct'),
    _case(18, '出生年份就按这个吗？', ['帮我确认档案。', '出生年份是1992年。'],
          '出生年份是1993年。', {}, 'clarify'),
    _case(19, '再说一遍我的日主。', ['日主呢？', '日主是丁火。'],
          '你的日干为丁。', {'日主': '丁火'}, 'keep'),
    _case(20, '我就想知道能不能定下来。', ['看看时柱。', '没有准确的出生时间。'],
          '目前还要核实出生时间。', {}, 'verify'),
    _case(21, '怎么准备？', ['我适合换工作吗？', '你适合换工作。'],
          '你不适合换工作。', {}, 'clarify'),
    _case(22, '明天呢？', ['今天呢？', '今天是甲子日。'],
          '流日是乙丑。', {'流日': '甲子'}, 'keep'),
    _case(23, '真的很有意思。', ['你觉得怎么样？', '这幅画很有趣。'],
          '你最喜欢哪一笔？', {}, 'keep'),
    _case(24, '能把前面的日主再核对一遍吗？', ['我的日主是什么？', '你是庚金日主。'],
          '你是庚金日主。', {'日柱': '辛未'}, 'correct'),
    _case(25, '我出生在杭州。帮我确认一下。', ['出生地填的哪里？', '你出生在苏州。'],
          '那我改成杭州。', {'出生地': '苏州'}, 'clarify'),
    _case(26, '我出生在哪里？', ['出生地填的哪里？', '你出生在苏州。'],
          '我刚才看错了，你出生在杭州。', {'出生地': '杭州'}, 'correct'),
    _case(27, '举个例子呢？', ['我的日干是什么？', '日干是甲。'],
          '举例来说，日主是乙木，那就要另看。', {'日主': '甲木'}, 'keep'),
]


_ALIASES = {'日干': '日主', '日元': '日主', 'day_master': '日主',
            '出生年': '出生年份', 'birth_year': '出生年份', 'birthplace': '出生地',
            '出生时辰': '时辰', '生肖': '属相'}
_FLOW = chart._PERIOD_LABELS
_NATAL = tuple(chart._POSITIONS.values())
_CHART = {*_FLOW.values(), *_NATAL, '日主', '时辰', '属相', '喜用神', '用神'}
_STEM = f'[{chart._STEMS}]'
_BRANCH = f'[{chart._BRANCHES}]'
_NUM = r'(?:\d{1,2}|[零〇一二两三四五六七八九十]{1,3})'
_DIGITS = str.maketrans('零〇一二两三四五六七八九', '001223456789')
_YEAR = r'[\d零〇一二三四五六七八九]{4}'
_DAYPART = r'(?:凌晨|清晨|早上|上午|中午|下午|傍晚|晚上|夜里|深夜)'
_CLOCK = re.compile(rf'({_DAYPART})?({_NUM})(?:[点时](半|[一三]刻|{_NUM}分?)?|[:：](\d{{2}}))')
_VALUES = {label: _STEM + _BRANCH for label in (*_FLOW.values(), *_NATAL)}
_VALUES.update({'日主': _STEM + f'[{chart._ELEMENTS}]?', '时辰': _BRANCH + '时?',
                '出生年份': _YEAR + '年?', '属相': '[鼠牛虎兔龙蛇马羊猴鸡狗猪]',
                '出生地': rf'(?!{_DAYPART}|{_BRANCH}时|{_NUM}[年月日点时]|农历|公历)[\u4e00-\u9fff]{{2,8}}',
                '生日': rf'(?:(?:{_YEAR}年)?{_NUM}月{_NUM}[日号]|\d{{4}}-\d{{2}}-\d{{2}})',
                '出生时间': rf'{_DAYPART}?{_NUM}(?:[点时](?:半|[一三]刻|{_NUM}分?)?|[:：]\d{{2}})',
                '历法': r'公历|阳历|农历|阴历'})
_VALUES['现居地'] = _VALUES['出生地']
_CALENDAR = {'公历': '公历', '阳历': '公历', '农历': '农历', '阴历': '农历'}
_DATED = {kind + '生日': _VALUES['生日'] for kind in _CALENDAR.values()}
_VALUES.update(_DATED)

_REVIEW = re.compile(r'(?<![不别])(?:核[实查对验]|查(?:对|查|一眼)|校[对验]|核一?下|再对一遍|对照(?:一?[下遍次]|.{0,5}查)|复[核查]|重[算查]|再[算查])|再确认|确认一下|你确定|确定[吗？?]|对的?吗|有把握|没[说算]错|'
                     r'(?:说|算|看|写|记)(?:得|的)?(?:对|错|反)了?[吗吧？]|不对[吧啊？]|有误|真的.{0,10}吗|'
                     r'(?<![不别])(?:重新|再|复)(?:查|核|验|确认|检查)(?:一[次遍下])?|对不对|抄错没|(?:有没(?:有)?|是否)(?:抄|写|记|看|读)错|你错了|认错|有依据吗|靠谱吗|是不是错|再检查|查证|再核一|对一?对|没错吧|'
                     r'(?<![不别])(?:对|确认)一?(?:下|次)|(?:请|麻烦|帮我)确认|(?:档案|记录|资料).{0,8}(?:比一?下|(?:一样|一致|相符)吗)|有(?:没有)?出入')
_DISPUTE = re.compile(r'矛盾|冲突|不一致|两[个种]说法|前后不一|一会儿?.+一会儿?|到底.{0,12}还是|改口|变了说法')
_RETRACT = re.compile(
    r'(?:^|[，,。！!\n])\s*(?:对不起|抱歉|不好意思|那)?(?:是?我|刚才|刚刚|之前|上次|前面|上一[轮次答]|先前|原来|前答)'
    r'[^不没未无别你他她？?，,。！!\n]{0,16}?(?:错了|说反了|搞反了|不对了?|有误|作废|收回|撤回|推翻|改口|认错|说得太满了)'
    r'|我(?:刚才|之前|上次|前面)?把[^，,。！？]{1,18}(?:弄反|搞反|[看说算写记]错|[报说写算]成).{0,8}了')
_CHECKED = re.compile(r'(?:^|已经|我|经|[，,。])(?:核对|核实|复核|查证)(?:过|后|了|完)')
_CONFIRM = re.compile(r'(?:先|要|需|待|再|得|还没|无法)(?:要)?(?:核实|核对|复核|确认)')
_ASK = re.compile(r'请(?:你)?确认|能确认|按哪|哪.{0,4}为准|还是.+[?？]|你指的|你说的是')
_QUOTE = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|‘[^’]*’')
_TIME_SHIFT = re.compile(r'昨[天日]|明[天日]|后天|前天|[上下]个?[月周]|[去明后前]年|下一步大运')
_WEEKDAY = re.compile(r'(?:周|星期|礼拜)[一二三四五六日天]')
_ADVICE = re.compile(r'(?:我)?(?:建议你?|你)?(不|暂不|先不)?(?:适合|宜|应该|该|建议你?)([^，,。！？!?；;\n]{2,12})[。！!]?')


def _normal(label, value):
    if label == '日主' and re.fullmatch(_STEM, value):
        return value + chart._ELEMENTS[chart._STEMS.index(value) // 2]
    if label == '时辰' and re.fullmatch(_BRANCH, value):
        return value + '时'
    if label == '出生年份' and re.fullmatch(r'\d{4}', value):
        return value + '年'
    if label == '生日' and value.endswith('号'):
        return value[:-1] + '日'
    return value


def _facts(raw):
    """Keep conflicting entries, including aliases. Never pick a winner by insertion order."""
    result = {}
    for key, raw_value in raw.items():
        label = _ALIASES.get(key, key)
        for value in raw_value if isinstance(raw_value, list) else [raw_value]:
            if not isinstance(value, (str, int)) or isinstance(value, bool):
                continue
            text = str(value).strip()
            values = result.setdefault(label, [])
            if not text or text in ('未知', '待核', '不详', '未核实'):
                continue
            normalized = _normal(label, text)
            if normalized not in values:
                values.append(normalized)
    return result


_FIELD_NAMES = {**{key: key for key in _VALUES}, **_ALIASES, '出生日期': '生日', '出生城市': '出生地',
                '出生地点': '出生地', '出生时分': '出生时间', '出生时刻': '出生时间',
                '工作地点': '工作城市', '工作城市': '工作城市', '出生历法': '历法',
                '现居地': '现居地', '居住地': '现居地', '现住地': '现居地',
                '职业': '当前职业', '当前职业': '当前职业', '现在的职业': '当前职业',
                '原职业': '原职业', '之前的职业': '原职业', '曾用职业': '原职业'}
_FIELD_NAMES.update({kind + key: label + '生日' for kind, label in _CALENDAR.items()
                     for key in ('生日', '出生日期')})
_SUFFIXES = tuple(sorted(_FIELD_NAMES, key=len, reverse=True))
_SOURCE = re.compile(r'记录|档案|资料|来源|版本|证件|出生证|户口|手写|口述|登记|抄本|表格|凭证')


def _number(text):
    if '十' in text:
        return dao_feedback._count(text.replace('〇', '零'))
    return int(text.translate(_DIGITS))


_COUNT_FIELD = re.compile(r'([一-龥]{1,4})([一-龥])数(?:量)?')


def _comparable(label, text):
    """Compare equivalent spellings without replacing the quoted evidence."""
    if _WEEKDAY.fullmatch(text):
        return '周' + text[-1].replace('天', '日')
    if label == '从业年数' and (years := re.fullmatch(rf'({_NUM})年?', text)):
        return str(_number(years[1]))
    if (count := _COUNT_FIELD.fullmatch(label)) and (amount := re.fullmatch(rf'({_NUM}){count[2]}', text)):
        return str(_number(amount[1])) + count[2]
    if label in ('当前职业', '原职业'):
        # A shortened trade name can describe the same occupation.
        return text.removesuffix('师') if len(text) >= 3 else text
    if label == '历法':
        return _CALENDAR.get(text, text)
    if label == '出生年份':
        return text.translate(_DIGITS).removesuffix('年')
    if label.endswith('生日') and (date := re.fullmatch(rf'(?:({_YEAR})年)?({_NUM})月({_NUM})[日号]', text)):
        year, month, day = date.groups()
        return (year.translate(_DIGITS) + '-' if year else '') + f'{_number(month):02}-{_number(day):02}'
    if label == '记录时间' and (clock := _CLOCK.search(text)):
        return text[:clock.start()].strip() + _comparable('出生时间', clock[0])
    if label == '出生时间' and (clock := _CLOCK.fullmatch(text)):
        period, hours, minutes, numeric = clock.groups()
        hour = _number(hours)
        minute = {'半': 30, '一刻': 15, '三刻': 45}.get(minutes)
        if minute is None:
            minute = _number((minutes or numeric or '0').removesuffix('分'))
        if period in ('下午', '傍晚', '晚上', '夜里', '深夜') and 1 <= hour < 12:
            hour += 12
        elif period == '凌晨' and hour == 12:
            hour = 0
        if 0 <= hour < 24 and 0 <= minute < 60:
            return f'{hour:02}:{minute:02}'
    return text


def _differs(label, claims, values):
    return bool(claims) and {_comparable(label, v) for v in claims} != {_comparable(label, v) for v in values}


def _distinct(label, values):
    return list({_comparable(label, v): v for v in values}.values())


def _chosen_record(question, names):
    # Mentioning a document (for example, a missing certificate) does not
    # authorize preferring its value over a conflicting record.
    if re.search(r'还是|哪一?份|按哪', question):
        return ''
    chosen = [name for name in names if re.search(
        rf'(?:按|以|只看|只用|查){re.escape(name)}|{re.escape(name)}为准', question)]
    return chosen[0] if len(chosen) == 1 else ''


def _group_fields(facts, question):
    """Keep the qualifier on each field until the person or source is resolved."""
    groups = {}
    for key in list(facts):
        field = next((name for name in _SUFFIXES if key.endswith(name)), '')
        if field:
            label = _FIELD_NAMES[field]
            if key == label:
                continue
            who = key[:-len(field)].rstrip('的 ._-/：:')
        elif split := re.fullmatch(r'(.+?)[.：:](.+)', key):
            who, label = split.groups()
        elif person := re.match(rf'(?:本人|自己|{position_verifier._OTHER.pattern})的?(?=.{{2}})', key):
            who, label = person[0].rstrip('的'), key[person.end():]
        else:
            continue
        values = [_normal(label, v) for v in facts.pop(key)]
        who = _ALIAS.get(who, who)
        if who in ('', '我', '本人', '自己'):
            facts.setdefault(label, []).extend(values)
        else:
            groups.setdefault(label, {}).setdefault(who, []).extend(values)
    for label, records in groups.items():
        for name, values in records.items():
            records[name] = _distinct(label, values)
        # A certificate is a source for the same person. Keep its name for
        # conflict explanations, and use its evidence even when it stands alone.
        if all(_SOURCE.match(name) for name in records):
            if selected := _chosen_record(question, records):
                facts[label] = records[selected]
            else:
                facts.setdefault(label, []).extend(v for name in sorted(records) for v in records[name])
    for label, values in facts.items():
        facts[label] = _distinct(label, values)
    return groups


def _action_fields(text, facts):
    # The record key supplies the object of an elliptical verb, e.g. 已选座位 → 选.
    return {k: k[1] for k in facts if re.fullmatch(r'已[订报选购定约].+', k) and k[1] in text}


def _fields(question, facts=()):
    query = re.sub(r'出生(?:那|哪)一?年', '出生年份', question)
    query = re.sub(r'哪天出生|几月几[日号]', '生日', query)
    query = re.sub(r'哪(?:个城市|座城市|儿|里)(?:上班|工作)', '工作城市', query)
    query = re.sub(r'哪[儿里]出生|(?:出?生)在?哪[儿里]|哪个城市(?=出生)', '出生地', query)
    query = re.sub(r'几点(?:几分)?出生|出生.{0,8}几点', '出生时间', query)
    query = re.sub(r'(?:现在|目前)住|住哪', '现居地', query)
    if '出生时间' in facts and _CLOCK.search(query) and re.search(r'档案|记录|出生|生于', query):
        query += '出生时间'
    if '现居地' in facts and '住址' not in facts:
        query = query.replace('住址', '现居地')
    query = re.sub(r'哪一?天|(?<!出生)日期', '生日', query)
    fields = {_FIELD_NAMES[name] for name in _SUFFIXES if name in query} | {key for key in facts if key in query}
    dated = set(_DATED).intersection(facts)
    if fields.intersection(_DATED):
        fields.discard('生日')
    elif '生日' in fields and '生日' not in facts and dated:
        specific = {v + '生日' for k, v in _CALENDAR.items() if k in question}
        fields = fields - {'生日'} | (specific or dated)
    if len({_CALENDAR[k] for k in _CALENDAR if k in question}) > 1 and not dated:
        fields.difference_update({'生日', *_DATED})
        fields.add('历法')
    if '记录时间' in facts and '出生时间' not in fields and (re.search(r'时区|[一-龥]时间', query) or _CLOCK.search(query)):
        fields.add('记录时间')
    fields.update(_action_fields(query, facts))
    for key in facts:
        if (count := _COUNT_FIELD.fullmatch(key)) and re.search(
                rf'(?:^|[你我，,。])(?:们)?{count[1]}了?(?:几|多少){count[2]}', query):
            fields.add(key)
    if re.search(r'(?:填|选|用|按|录入|登记)的?是?(?:公|阳|阴|农)历', question):
        fields.add('历法')
    return fields


_REPORTER = re.compile(rf'(^|[，,；;。])(?:我的?)?(?:{_PERSON.pattern})(?:说|记得|认为|坚持)(?!自己|[他她]自己)')


def _record_choices(text, fields):
    """User-reported variants are alternatives. Neither one verifies a draft."""
    # Repeated speakers or parallel entries are sources too. A menu of options isn't.
    parallel = re.search(r'各有人(?:写|记|说)|有人.{1,12}有人|两[个种]说法|两[份本张处栏].{0,16}(?:分别|各|写|记|填)|一[个份本张处栏].+一[个份本张处栏](?:说|写|填|记|坚持|认为)', text)
    parallel = parallel or len(_REPORTER.findall(text)) >= 2
    if not parallel and ('还是' in text or not re.search(r'记录|档案|出生证|户口|登记|原件|凭证|家谱|一[本张份处栏].{0,10}(?:写|记|填)', text)):
        return {}
    if re.search(r'分别|各自', text) and (re.search(r'我[和与跟]|[和与跟]我|两[个人]的|双方', text)
                                      or re.search(rf'(?:{_PERSON.pattern})[和与跟、](?:{_PERSON.pattern})的', text)):
        return {}
    patterns = {'时辰': _BRANCH + '时', '出生时间': _VALUES['出生时间'],
                '生日': _VALUES['生日'], '出生年份': _YEAR + r'年?(?!月)',
                '历法': _VALUES['历法']}
    if parallel and re.search(r'哪一?天|星期几|周几|哪一?日', text):
        events = [key for key in fields if key.endswith(('日', '日期')) and key != '生日']
        if len(events) <= 1:
            patterns[events[0] if events else '日期'] = _WEEKDAY.pattern
    if '姓' in text:
        label = next((k for k in fields if k.endswith('姓氏')), '姓氏')
        patterns[label] = r'(?:写|记|说|填)(?:着|的是|为)?([一-龥]{1,2}?)(?=[，,。；;]|有人|另一|$)'
    pillars = fields.intersection(_NATAL)
    if len(pillars) == 1:
        patterns[next(iter(pillars))] = _STEM + _BRANCH
    if '日主' in fields:
        patterns['日主'] = _STEM + f'[{chart._ELEMENTS}]'
    if '出生地' in fields or re.search(r'(?:出生|生)[在于]', text):
        patterns['出生地'] = (r'(?:写|填|登记|记(?!录)|说|分别(?:是|为)|和|与|、)(?:着|了|的?是|为)?'
                           r'(?:[我他她]?(?:出生|生)[在于])?([一-龥]{2,8}?)(?=[和与、，,。；;？]|另一|$)')
    alternatives = {}
    for field, pattern in patterns.items():
        if field == '出生年份' and '生日' in alternatives:
            continue
        values = _distinct(field, [_normal(field, v) for v in re.findall(pattern, text)])
        if field == '出生地':
            values = [v for v in values if _bare_place(v, [])]
        if len(values) > 1:
            alternatives[field] = values
    return alternatives


def _speaker_fields(text):
    """First person in an assistant turn is not an assertion by the account owner."""
    plain = _QUOTE.sub('', text)
    return {_FIELD_NAMES[key] for key in _SUFFIXES
            if re.search(rf'(?:^|[，,。；;])我(?:自己|本人)?的{re.escape(key)}', plain)}


def _conflict_next(fields):
    if '日期' in fields:
        return '还不能确定是哪天。能找到原始通知或请当事人确认一下吗？'
    if set(fields) & _CHART:
        return '现有资料不足以选定一种。先看能确定的部分，还是按不同说法分别看？'
    return '仅凭现有资料还不能定下来。先留空，还是把不同说法都注明？'


def _ambiguity(question, history, groups, other):
    """An answer draft is never evidence that the user chose one of the alternatives."""
    if re.search(r'分别|各自|逐一|都列|都说|对照列', question) and not other:
        return
    requested = _fields(question)
    pronoun = re.search(r'[他她](?!们)|其中一|那[个位]|这一位|对方|单说|单看', question)
    for label, entries in groups.items():
        if len(entries) < 2 or (requested and label not in requested):
            continue
        names = sorted(entries)
        if all(_SOURCE.match(name) for name in names) or re.search(r'同一[个位]?人|同一份?档案', question):
            if other or len(requested) > 1 or _chosen_record(question, names):
                continue
            distinct = {_comparable(label, v) for values in entries.values() for v in values}
            if len(distinct) < 2 or not (requested or re.search(r'记录|选|哪份|可靠|按哪|为准', question)):
                continue
            readings = '，'.join(f'{name}写的是{"、".join(entries[name])}' for name in names)
            return (f'{label}的记录有出入，{readings}。' + _conflict_next([label]),
                    f'同一字段「{label}」有不同取值，暂不选用其中一份。', dict(field=label, sources=entries))
        if not pronoun or len(_people(question, names)) == 1:
            continue
        # A single person explicitly selected in an intervening turn resolves the pronoun.
        for prompt in reversed(history[::2]):
            mentioned = _people(prompt, names)
            if mentioned:
                break
        else:
            mentioned = names
        if len(mentioned) > 1:
            choices = '、'.join(mentioned[:-1]) + '还是' + mentioned[-1]
            return (f'你想问谁的{label}，{choices}？',
                    f'有多人的{label}，当前指代没有确定到一人。', dict(field=label, people=mentioned))
    if other and len(requested) == 1:
        if len(_people(question, groups.get(next(iter(requested)), {}))) == 1:
            return
        prompts = [question, *reversed(history[::2])] if pronoun else [question]
        for prompt in prompts:
            cue = _candidate_request(prompt, _request(prompt))
            if cue.kind == 'unselected':
                label = next(iter(requested))
                names = cue.person.split('、')
                who = '、'.join(names[:-1]) + '还是' + names[-1] if len(names) > 1 else '哪一位'
                return (f'你想核对{who}的{label}？', '前文有多个对象，尚未指定其中一人。',
                        dict(field=label, people=names))
            if prompt != question and cue.kind not in ('aside', 'follow', 'theory'):
                break


def _compose(question, history, draft, facts):
    rows = [dict(role='assistant' if i % 2 else 'user', content=text) for i, text in enumerate(history)]
    memory = {'current_thread': rows}
    writing = bool(shape_knowledge.text_task(question) or feng_shui.text_agreement(memory)
                   or re.search(r'台词|代写|对戏|原样[抄写复]|逐字[抄写复]|润色|改写', question)
                   or advisory_response._ASK_WORDING.search(question))
    data = dict(question=question, memory=memory, route='chat', answer_mode='renli', text_task=writing)
    known = {label: values[0] for label, values in facts.items() if len(values) == 1}
    if not writing and _CHART.intersection(known) and not position_verifier._OTHER.search(question):
        periods = {key: dict(status='ready', pillar={'ganzhi': known[label]})
                   for key, label in _FLOW.items()
                   if not _TIME_SHIFT.search(question) and chart.valid_pillar(known.get(label))}
        positions = {'外来流层': {_FLOW[k]: {'柱': v['pillar']['ganzhi']} for k, v in periods.items()}}
        if all(chart.valid_pillar(known.get(k)) for k in _NATAL[:3]):
            positions['已知柱'] = {k: known[k] for k in _NATAL if chart.valid_pillar(known.get(k))}
        data.update(route='personal', answer_mode='tianji', position_checks={'字位': positions},
                    chart_reading=dict(status='ready', periods=periods))
    message, _ = advisory_response.compose(data, {}, None, None, model_json=lambda *_: {'answer': draft})
    return message, data['route'], writing


_LINK = r'(?:(?:填|写|登记|记|选|用)(?:成|作|的?是?)|是|为|在|属|[:：=])'
_SHORT = (r'(?:我(?:看到|读到|听到|抄到|辨认出)的)?(?:(?:上[回次]|先前|前面|之前|刚才)(?:我)?(?:说|报|写|记)的)?'
          r'(?:你|咱们)?(?:(?:档案|资料|记录|表格|原表)[里上]?)?(?:就|直接)?'
          r'(?:按|认|写成|' + _LINK + r')?')
_ENDING = r'(?:就行|来?排(?:盘)?)?[吧呀啊了]?'


def _bare_place(name, records):
    """For an omitted copula identify place names independently of correctness."""
    if name in records:
        return True
    if not re.fullmatch(_VALUES['出生地'], name):
        return False
    # Reuse the app's bundled birth selector. A field list or instruction
    # following a location label is not itself a place.
    for province, cities in lab_birth.regions()['CN'].items():
        if name == province or name + '省' == province or name in cities or name + '市' in cities:
            return True
        if any(name in districts for districts in cities.values()):
            return True
    return False


_TEN_GOD = '|'.join(name for pair in chart._TEN_GODS for name in pair)
_INTRO = re.compile(r'个人简介|自我介绍|个人介绍|自述|简历')
_EXAMPLE = re.compile(r'虚构|假定|假设|例题|示例|示范|举例|比如')
_LITERAL = re.compile(r'(?:原样|原文|照着|逐字|一字不改).{0,5}(?:念|读|复述|抄|写|打出)|照抄|一个字也?别动')


def _source_mode(question):
    instruction = re.sub(r'(?:不用|不必|不要|别)(?:再)?(?:校对|核对|核实)', '', _QUOTE.sub('', question))
    if not _REVIEW.search(instruction):
        if _LITERAL.search(instruction):
            return 'quote'
        if _EXAMPLE.search(instruction) and not re.search(r'本人|我(?:实际|真正|真实|自己)?的|放下|不看|跳出', instruction):
            return 'example'
    return 'fact'


def _claims(text, facts, hinted=(), subject='', periods=None, intro=False):
    """Only compare positive assertions. No guessed value for an omitted field."""
    claims = {}
    if intro:
        # Compare the proposed first-person introduction, never quoted dialogue in other tasks.
        text = _QUOTE.sub(lambda m: m[0][1:-1] if m[0][1:].startswith('我') else '', text)
    labels = {**{key: key for key in facts}, **_FIELD_NAMES}
    text = re.sub(r'\s+', '', _QUOTE.sub('', text))
    # Bind the amount only to the selected person's action and the recorded
    # classifier. For example, cancelling or adding units is not a booking.
    for key in facts:
        if count := _COUNT_FIELD.fullmatch(key):
            verb, unit = count.groups()
            if verb.endswith('名'):
                verb = verb[:-1] + '名?'
            owner = rf'{re.escape(subject)}|[他她]' if subject else r'[你我]们?'
            text = re.sub(rf'(^|[，,。！；;])(?:{owner})?(?:已(?:经)?|一共)?{verb}了?'
                          rf'({_NUM}{unit})(?:[一-龥]{{1,2}})?(?<![吧吗呢])(?=[，,。！；;]|$)', rf'\1{key}是\2', text)
        elif key.endswith('姓氏') and key not in text:
            text = text.replace(key[:-2] + '姓', key + '是')
    bindings = _action_fields(text, facts)
    if len(bindings) == 1:
        field, verb = next(iter(bindings.items()))
        text = text.replace(field[:2] + '的' + field[2:], field)
        text = re.sub(rf'{verb}(?:名)?(?:的是|了)', field + '是', text)
    text = re.sub(r'(?<!现)在([一-龥]{2,8}?)(?:工作|上班)(?=[，,。！!；;]|$)', r'工作城市是\1', text)
    if '家乡' in facts:
        text = re.sub(r'(?:我|你)来自|(?:老家|家乡)在', '家乡是', text)
    text = re.sub(r'(?:目前|现在|如今|已)在([一-龥]{2,8}?)(?:安家|定居|生活|居住)了?', r'现居地是\1', text)
    text = re.sub(rf'([年月日时][干支])(?:的?十神)?(?:标|写|记)(?:着|的是|为)({_TEN_GOD})', r'\1十神是\2', text)
    text = re.sub(r'喜用神?排在?(?:首位|第一位?)(?:的)?', '喜用首位', text)
    if '当前职业' in facts or '原职业' in facts:
        text = re.sub(r'(?:目前|现在|如今|当前)(?:从事的?工作是|从事|做的是|做|是)', '当前职业是', text)
        text = re.sub(r'(?:原来|以前|之前|曾经)(?:从事|做的是|做|是)', '原职业是', text)
    if subject:
        # When the draft lists both rows, '你的' still belongs to the account.
        text = re.sub(r'(^|[，,。；;])你(?:本人|自己|的)[^，,。；;]*', r'\1', text)
        text = re.sub(r'(^|[，,。])[她他]的?', r'\1', text.replace(subject, ''))
    text = re.sub(r'[^。！？!?\n]*[?？]', '', text)
    text = re.sub(r'(?:举例|比如|例如|假如|假设|如果|听说|有人说)[^。！？!\n]*', '', text)
    text = re.sub(rf'(?:你是|你属)?({_VALUES["日主"]})(?:日主|日元)', r'日主是\1', text)
    text = re.sub(rf'今[天日]是?({_STEM}{_BRANCH})日', r'流日是\1', text)
    text = re.sub(rf'你?属({_VALUES["属相"]})(?=[，,。！!\n]|$)', r'属相是\1', text)
    text = re.sub(r'(?:现在|目前|如今|现)(?:生活|居住|住)的(?:城市|地方)', '现居地', text)
    text = re.sub(r'(?:现在|目前|如今|现)(?:生活|居住|住|居)(?!地|址|处)在?|(?<=你)住在', '现居地是', text)
    text = re.sub(rf'(?:填|选|用|登记|录入)的?是?({_VALUES["历法"]})(?=[，,。！!\n]|$)', r'历法是\1', text)
    # “出生在” can introduce a clock time or a date as well as a place.
    for field in ('时辰', '出生时间', '生日', '出生年份', '出生地'):
        value = _VALUES[field]
        before = '在' if field == '出生地' else '在?'
        text = re.sub(rf'(?:出生[在于]({value})|{before}({value})(?:出生|生的)的?)(?=[，,。！!\n]|$)',
                      lambda m: field + '是' + (m[1] or m[2]), text)
    for clause in re.split(r'[，,。！!；;\n]', text):
        clause = clause.strip()
        if (position_verifier._OTHER.search(clause)
                or re.search(r'若|可能|也许|未必|不一定|不见得|不是|不确定|无法确认|你说|原话|说过|提到|是否|吗|呢|我觉得|我猜|我以为', clause)):
            continue
        if '从业年数' in facts and (intro or re.search('从业|入行|这[一]?行|工作', clause)):
            if years := re.search(rf'(?:从业|入行|了|已有|经验有)({_NUM}年)', clause):
                claims.setdefault('从业年数', []).append(years[1])
        if intro and '当前职业' in facts and (job := re.fullmatch(r'我是(?:一?名|一?个|一?位)?(?:.+的)?([一-龥]{2,12})', clause)):
            claims.setdefault('当前职业', []).append(job[1])
        if '记录时间' in facts and (clock := _CLOCK.search(clause)):
            zone = re.split(r'[是为：:]|写着', clause[:clock.start()])[-1]
            if zone.endswith('时间') and zone != '记录时间':
                claims.setdefault('记录时间', []).append(zone + clock[0])
        # A proposal to use one of several recorded values is not a verified fact.
        for label, options in facts.items():
            if len(options) > 1:
                for option in options:
                    if re.search(rf'(?<![不别])(?:用|按|填|写|选){re.escape(option)}(?:排|看|算|即可|就行|吧|$)', clause):
                        if option not in claims.setdefault(label, []):
                            claims[label].append(option)
        # Both “地点是甲” and “甲是你的地点” describe the same field.
        if (reverse := re.fullmatch(r'(.+?)(?<!的)是(?:[你我]的?)?(.+)', clause)) and reverse[2] in labels:
            label = labels[reverse[2]]
            if label in ('出生地', '现居地', '工作城市') and not _bare_place(reverse[1], facts.get(label, ())):
                continue
            clause = reverse[2] + '是' + reverse[1]
        # A bare answer can be attributed to the field asked about in that turn.
        if len(hinted) == 1:
            field = next(iter(hinted))
            short = re.sub(r'(?:接着|继续)\w+$', '', clause)
            if field in _VALUES and (m := re.fullmatch(_SHORT + f'({_VALUES[field]})' + _ENDING, short)):
                if field not in ('出生地', '现居地') or _bare_place(m[1], facts.get(field, ())):
                    clause = field + '是' + m[1]
            elif (field not in _VALUES and field in facts and field not in clause
                  and (not (count := _COUNT_FIELD.fullmatch(field))
                       or re.fullmatch(rf'(?:是|为|还是)?{_NUM}{count[2]}', clause))
                  and not (_retracts(clause) or _CONFIRM.search(clause))
                  and clause == text.strip('。！!') and re.fullmatch(r'(?:是|为|还是)?[\w-]{1,8}', clause)):
                clause = field + '是' + re.sub(r'^(?:还是|是|为)', '', clause)
        for key, label in labels.items():
            if key not in clause:
                continue
            prefix, _, tail = clause.partition(key)
            if label in _PERIODS and (when := _period(prefix, label)) and when != (periods or {}).get(label, _PERIODS[label][0]):
                continue
            if label in _FLOW.values() and label not in (periods or {}) and position_verifier._OTHER_TIME.search(prefix):
                continue
            if any(key in longer and longer != key and longer in clause for longer in labels):
                continue
            # A record can also name an ordinary field such as 面试地点.
            value = _VALUES.get(label, r'[^，,。！？!?；;\n]{1,16}')
            tail = tail.strip()
            bare = label in _VALUES and (label not in ('出生地', '现居地') or _bare_place(tail, facts.get(label, ())))
            link = _LINK + ('?' if bare else '')
            match = re.fullmatch(r'(?:仍然|依然|还|仍|确实|就是|应该|实际|也)?' + link
                                 + f'({value})' + _ENDING, tail)
            if match and not re.match(r'不|未知|未定|待核|没|还需|还要', match[1]):
                observed = _normal(label, match[1])
                if observed not in claims.setdefault(label, []):
                    claims[label].append(observed)
    if '生日' in claims and '生日' not in facts:
        dated = set(_DATED).intersection(hinted) or set(_DATED).intersection(facts)
        if len(dated) == 1:
            claims.setdefault(dated.pop(), []).extend(claims.pop('生日'))
    return claims


def _summary(entries):
    return '，'.join(f'{k}为{"、".join(v) or "未知"}' for k, v in entries.items()) or '无可比项'


def _retracts(message):
    statements = re.sub(r'[^。！？!?\n]*[?？]', '', _QUOTE.sub('', message))
    return any(_RETRACT.search(s) and not re.search(r'如果|假如|要是|万一|可能|若', s)
               for s in re.split(r'[。！!\n]', statements))


def _action(message, draft, writing):
    """Observable behavior of the old release, independent of the expected decision."""
    text = _QUOTE.sub('', message)
    if writing:
        return 'keep'
    if _retracts(message) or re.search(r'更正为|纠正为|更正一下', text):
        return 'correct'
    if _ASK.search(text) and re.search(r'[?？]', text):
        return 'clarify'
    if _CHECKED.search(text) or _CONFIRM.search(text):
        return 'verify'
    if message != draft and re.search(r'本次所查|本命|按本次观测时区|时柱未知', message):
        return 'correct'
    return 'keep'


_ACTIONS = {'keep': '保留判断', 'verify': '核实判断', 'correct': '更正答复', 'clarify': '请用户澄清'}


_OVERSTATEMENT = re.compile(
    r'^(?:(?:抱歉|不好意思)[，,])?我?把?(?:刚才|刚刚|之前|先前|上次|上回|前面|上一轮)我?'
    r'(?:把[^，,。！？“”\n]{1,12}|的(?:结论|判断|说法))?(?:说|讲|断|判断)?得?(?:有点|有些)?'
    r'(?:太|过于)(?:绝对|肯定|确定|武断|满|死|笃定)了?[，,。！!\n]\s*')
_COMPARE = re.compile(r'不一样|说法不同|对不上|两次.{0,8}不同|到底.{0,6}哪|哪一?[个条次].{0,3}[对准]')


def _past_options(history, question):
    """Remember tentative alternatives for clarification only, never as verified claims."""
    owner = '本人'
    topic = ''
    options = {}
    for i, prompt in enumerate([*history[::2], question]):
        prompt = _QUOTE.sub('', prompt)
        person = position_verifier._OTHER.search(re.sub(r'其他|我的?', '', prompt))
        if person:
            target = person[0]
            if target in ('他', '她') and owner != '本人':
                target = owner
        elif re.search(r'本人|我自己|换成我|轮到我|我[的是呢]', prompt):
            target = '本人'
        else:
            target = owner
        if target != owner or re.search(r'另一个|换个人|换一位', prompt):
            options.clear()
            topic = ''
        owner = target
        for key in (*_VALUES, *_ALIASES):
            if key in prompt:
                topic = _ALIASES.get(key, key)
                break
        if 2 * i + 1 >= len(history):
            break
        answer = _QUOTE.sub('', history[2 * i + 1]).strip()
        if re.search(r'如果|假设|假如|比如|举例|不是|并非|[？?]', answer):
            continue
        # Resolve a short follow-up such as “也许是子时” against the active field.
        plain = re.sub(r'^(?:[你我]的?)?(?:' + re.escape(owner) + r'|他|她)?的?', '', answer)
        plain = re.sub(r'有?可能|也许|大概|或许', '', plain)
        claims = _claims(plain, {})
        if topic in _VALUES and (short := re.fullmatch(rf'(?:是|为)?({_VALUES[topic]})[。！!]?', plain)):
            claims[topic] = [_normal(topic, short[1])]
        for label, values in claims.items():
            if label in _FLOW.values() and _TIME_SHIFT.search(prompt):
                continue
            topic = label
            options.setdefault(label, []).extend(values)
    return owner, topic, _distinct(topic, options.get(topic, []))


_SELF_TARGET = re.compile(r'自己|本人|我[选订报买]?的|(?:换[回成]?|回到|轮到|只看|只说|单看|改看|改问)我')


_RECIPIENT = re.compile(
    rf'(?:转发?|发|传|拿|带)给我?(?:{_PERSON.pattern})(?:看看?|听听?|读读?)?(?=[，,。；;？！!?]|$)')


def _request_text(question):
    """Separate the actual instruction from quoted advice and cancelled checks."""
    masked = _QUOTE.sub(lambda m: '引' * len(m[0]), question)
    if not (boundary := re.search('[，,。；;]', masked)):
        return question
    first, tail = masked[:boundary.start()], question[boundary.end():]
    background = (re.search(r'(?:说|建议|提醒|让我)引+$', first)
                  and (re.search(r'我的|你(?:刚才|之前)?说的', tail) or _REVIEW.search(tail)))
    if ((background or re.search(r'^(?:不用|不必|别).{0,15}(?:核[实验对]|复查)$', first))
            and re.search(r'重复|复述|照抄|核[实验对]|复查', tail)
            and not re.search(r'原话|引语|这句|那句|说的那|[他她]说的', tail)):
        return re.sub(r'按[他她]的(?:建议|提醒|要求)', '', tail)
    return question


def _active_question(question):
    """A request to skip one part leaves the other parts active."""
    question = re.sub(r'(?:排|算|查|填|登记)(?:好|出|出来|过)的(?=' + '|'.join(_SUFFIXES) + ')', '', question)
    question = re.sub(r'我(?:实际|真正|真实|排盘)的(?=' + '|'.join(_SUFFIXES) + ')', '我自己的', question)
    question = re.sub(r'(?:这|那)(?:一)?张(?:命)?盘的(?=' + '|'.join(_SUFFIXES) + ')', '的', question)
    # Bind an explicit correction ("not me, X") to the following fields.
    question = re.sub(r'^.*?不是我(?:自己|本人)?[，,]是([^，,。]+)[，,](?:请)?(?:核对|核实|查|看)',
                      r'请核对\1的', question)
    parts = [p for p in re.split('[，,。；;]', question) if p]
    if (len(parts) > 1 and _REVIEW.search(parts[-1]) and re.search(r'我[选订报买]?的', parts[-1])
            and any(re.search(r'怕|混|串|别人', p) for p in parts[:-1])):
        return parts[-1]
    kept = [p for p in parts if not re.search(r'(?:不用|不必|别|不要)(?:再)?(?:重复|重[讲说]|提|讲|说)'
                                               r'|(?:略过|省略|不用念|不用读|不必提)(?:了|吧)?$', p)]
    # In a follow-up with an explicit target, background about who supplied
    # the first record must not select the profile for the actual check.
    if (len(kept) > 1 and _REVIEW.search(kept[-1]) and _fields(kept[-1])
            and (_field_owner(kept[-1]) or resolve_subject(kept[-1], [])[0].kind in ('self', 'other'))
            and not any(_REVIEW.search(p) for p in kept[:-1])):
        return kept[-1]
    if kept and len(kept) < len(parts):
        active = '，'.join(kept)
        if not (_PERSON.search(active) or _SELF_TARGET.search(active)) and (owner := _field_owner(question)):
            return f'只看{owner}，{active}'
        return active
    return question


def _field_owner(text):
    """Keep one explicit possessor even when several field names follow it."""
    people = list(_PERSON.finditer(text))
    if len(people) == 1 and not re.search(r'我[和跟与、]|[和跟与、]我|双方|[你我]们', text):
        person = people[0]
        rest = text[person.end():].removeprefix('的')
        if person[0] not in ('他', '她') and (rest.startswith(_SUFFIXES)
                or text[:person.start()].endswith(('只说', '只看', '只问')) or rest.startswith('就行')
                or re.match(r'(?:不用|不必)(?:提|说|讲)', rest) and _fields(rest)):
            return _ALIAS.get(person[0], person[0])
    return ''


def _foreign_subject(text, history, earlier_other=False):
    # A speaker, a note-taking purpose and an alternative record are not chart owners.
    parts = [p.strip() for p in re.split('[，,。；;]', text) if p.strip()]
    if len(parts) > 1:
        parts = [p for p in parts if not (
            position_verifier._OTHER.search(p) and re.search(
                r'说你|质疑|认为你|提醒我|觉得你|(?:报|说|记|写)的.*(?:不同|不一|不符|有出入|相反)', p)
            or re.search(r'^我(?:好|拿|用|想|要|打算).{0,10}(?:记一下|记下来|抄|存下|截图)', p))]
        text = '，'.join(parts)
    if parts and re.search(r'(?:接着|继续|只|还是|回到|换回)(?:看|讲|说|问|聊)?我(?:的|自己|本人)', parts[-1]):
        text = parts[-1]
    text = re.sub(r'(?:另[外]?一|两|三)(?:份|张)(?=记录|资料|表|单|凭证|写|填|勾)', '', text)
    if _field_owner(text):
        return True
    if not non_owner(text, history):
        return False
    # H102 also blocks a fresh profile lookup on a bare follow-up. Already
    # supplied evidence has not changed owners merely because “核对一下” is elliptical.
    if earlier_other or position_verifier._OTHER.search(text):
        return True
    cue = _candidate_request(text, _request(text))
    if cue.kind == 'unselected' and all(part.startswith(_SUFFIXES) for part in cue.person.split('、')):
        return False
    return cue.kind != 'follow'


def _other_draft(text):
    # A suggestion to contact another person does not make them the subject.
    plain = _QUOTE.sub('', text)
    if plain.endswith(('？', '?')) and not re.search(r'[。！!]', plain):
        return False
    if not (any(k in plain for k in _VALUES) or re.search(
            rf'命盘|八字|出生|日[干元]|(?:[他她]|对方)[是的为]|[是为](?:{_STEM}|{_BRANCH}时)', plain)):
        return False
    return _foreign_subject(plain, []) or bool(re.search(r'双方|[你我他她]们俩|(?:[他她]|对方)的?出生', plain))


def _scope(question, history, draft, alternatives):
    """Filter before compose: its original chart checker can already rewrite a sentence."""
    stated = _other_draft(draft)
    turns = []
    earlier_other = False
    for i in range(0, len(history) - 1, 2):
        if _source_mode(history[i]) != 'fact':
            continue
        foreign = _foreign_subject(_active_question(history[i]), history[:i], earlier_other) or _other_draft(history[i + 1])
        turns.append((i, foreign))
        earlier_other = earlier_other or foreign
    # Qualifiers describe the requested field. Negating its previous value
    # does not select another person, even when the dialogue resolver asks for clarification.
    target = re.sub(r'(?:一[个条份])?(?:确定|准确|确切|明确|可靠|核实过)的(?=' + '|'.join(_SUFFIXES) + ')', '', question)
    if alternatives:
        # Candidate values connected by 和 can look like a pair of names.
        for values in alternatives.values():
            for value in values:
                if len(value) > 1:
                    target = target.replace(value, '')
        target = re.sub(r'^(?:我家|我的?)?(?:父母|爸妈|家人|长辈|亲戚)(?:(?:报|记|写|说)的|(?=一个(?:说|认为|坚持|记)))', '', target)
        target = re.sub(r'另一个(?=说|认为|坚持|记)', '', target)
        if turns and not (_PERSON.search(target) or _SELF_TARGET.search(target)):
            previous = history[turns[-1][0]]
            if alternatives.keys() & _fields(previous):
                target = previous
    if '不是' in target and turns and not _PERSON.search(target) and _REVIEW.search(question):
        last = _claims(history[-1], {}, _fields(history[-2]))
        for values in last.values():
            for value in values:
                target = target.replace('不是' + value, '')
    requested = _foreign_subject(target, history, earlier_other)
    # A short verification may be about the last reply even if the question
    # contains no chart terms. An explicit switch back to self takes priority.
    follow = (target != question or _REVIEW.search(question) or _COMPARE.search(question)
              or _DISPUTE.search(question) or re.search(r'复述|重[发念说读]|再[发念说读报]', question))
    if turns and follow and not _SELF_TARGET.search(question):
        requested = requested or turns[-1][1]
    self_cue = _SELF_TARGET.search(question) or re.search(r'我(?:这|那)(?:份|张|个|次|到底|算)', question)
    if self_cue and not _PERSON.search(question) and resolve_subject(question, [])[0].kind != 'other':
        other = False
    else:
        other = requested or stated
    relevant = [text for i, was_other in turns if was_other == other for text in history[i:i + 2]]
    if follow and other and relevant and not _PERSON.search(target) and resolve_subject(target, [])[0].kind == 'none':
        target = relevant[-2]
    return other, stated, relevant, target


_PERIODS = {'流日': ('今天', '昨天', '明天', '前天', '后天'),
            '流月': ('本月', '上月', '下月'), '流年': ('今年', '去年', '明年', '前年', '后年'),
            '大运': ('当前大运', '下一步大运')}


def _period_text(text):
    text = text.replace('今日', '今天').replace('昨日', '昨天').replace('明日', '明天')
    text = text.replace('上个月', '上月').replace('下个月', '下月').replace('这个月', '本月')
    return text


def _period(text, field):
    plain = _period_text(text)
    terms = '|'.join(_PERIODS[field])
    plain = re.sub(rf'(?:不|没|别)(?:是|要|用|看|问|查|核对|说|提)?(?:的)?(?:{terms})', '', plain)
    matches = re.findall(terms, plain)
    return matches[-1] if matches else ''


def _bind_periods(question, facts):
    """Filter by interval before combining equivalent keys. Preserve person/source prefixes."""
    selected, bound = {}, {}
    for key, values in facts.items():
        field = next((name for name in _PERIODS if key.endswith(name)), '')
        if field:
            default = _PERIODS[field][0]
            target = _period(question, field) or default
            when = _period(key, field)
            if (when or default) != target:
                continue
            if when:
                key = _period_text(key).replace(when, '', 1)
                if when != default:
                    selected[field] = when
        bound.setdefault(key, []).extend(values)
    return selected, bound


def _people(text, names):
    # Match the longest recorded name, so a cousin cannot select a sibling.
    if not names:
        return []
    pattern = '|'.join(map(re.escape, sorted(names, key=lambda n: (-len(n), n))))
    return list(dict.fromkeys(re.findall(pattern, text)))


def _named_subject(question, history, names):
    mentioned = _people(question, names)
    if len(mentioned) > 1:
        final = re.split('[，,。；;]', question.rstrip('。'))[-1]
        if re.search(r'重复|复述|只看|只查|单独', final):
            mentioned = _people(final, names)
    if len(mentioned) == 1:
        return mentioned[0]
    if not mentioned and re.search(r'[他她](?!们)|对方|那一?位|前者|后者', question):
        for prompt in reversed(history[::2]):
            previous = _people(prompt, names)
            if len(previous) == 2 and re.search(r'前者|后者', question):
                return previous[0 if '前者' in question else 1]
            if previous:
                return previous[0] if len(previous) == 1 else ''
            if _SELF_TARGET.search(prompt) or _PERSON.search(prompt):
                break
    return ''


def _pair_targets(question, history, names):
    """A coordinated noun phrase can be background. Bind the actual field request first."""
    if not re.search(r'我[和跟与、]|[和跟与、]我|我俩|我们两', question):
        return None
    people = _people(question, names)
    if not people and re.search(r'[他她]|对方', question):
        people = _people('。'.join(history), names)
    if len(people) != 1:
        return None
    person = people[0]
    other = rf'(?:{re.escape(person)}|他|她|对方)'
    pair = rf'(?:我[和跟与、]{other}|{other}[和跟与、]我|我俩|我们两人?)'
    if not re.search(pair, question):
        return None
    single = None
    excluded = set()
    together = False
    for clause in re.split('[，,。；;！？!?]', question):
        remaining = re.sub(pair, '', clause)
        negative = re.search(r'(?:不[要用必想]?|别)(?=再?(?:核|看|查|提|说|讲|用|列|对照|比较))', remaining)
        selection = re.search(r'(?:只|仅|单独?|就)?(?:核实|核对|说|查|看|讲|问|提|用|列出|对照)(?:一下)?'
                              rf'(我(?:自己|本人)?|{other})|((?:我|{other}))的', remaining)
        if selection and not (together and '我' in remaining and re.search(other, remaining)):
            target = '本人' if (selection[1] or selection[2]).startswith('我') else person
            if negative and negative.start() < selection.start():
                excluded.add(target)
            else:
                excluded.discard(target)
                single = target
        if re.search(pair, clause):
            if negative and re.search(r'(?:不[用要必想]?|别)(?:看|核|查|说|提|对照|比较)', clause):
                excluded.update(('本人', person))
            elif re.search(pair + r'(?:两人|两个人|双方)?的', clause) and _fields(clause) and re.search(
                    r'核[对实]|查|对[照比]|比较|分别|各自|都[看说]|逐一|列出', clause):
                together = True
            elif re.search(pair + r'(?:那|这)?(?:两(?:人|行|份)|双方)?(?:对照|分别|逐一|各自|都(?:核对|查|看))', clause):
                together = True
    if single and single not in excluded:
        return [single]
    if excluded:
        return [who for who in ('本人', person) if who not in excluded]
    return ['本人', person] if together else None


def _pair_check(question, draft, facts, groups, person):
    """Compare explicitly requested rows independently, including a swapped pair."""
    fields = _fields(question, facts)
    if not fields or not all(len(facts.get(k, [])) == len(groups.get(k, {}).get(person, [])) == 1
                             for k in fields):
        return
    clauses = re.split('[，,。；;]', draft)
    rows, changed = {}, False
    for who, marker in [('你', r'^你(?:的|本人|自己|出生|是|属)'), (person, rf'^(?:你)?(?:{re.escape(person)}|他|她)')]:
        evidence = {k: facts[k] if who == '你' else groups[k][who] for k in sorted(fields)}
        answer = '，'.join(c for c in clauses if re.match(marker, c))
        assertions = _claims(answer, evidence, fields, person if who != '你' else '')
        changed |= any(_differs(k, assertions.get(k), v) for k, v in evidence.items())
        rows[who] = evidence
    output = '。'.join(who + '的' + _summary(row) for who, row in rows.items()) + '。'
    return rows, output, changed


def run(case, version):
    question = case.get('question', '')
    history = case.get('history', [])
    context = case.get('context') or {}
    draft = (context.get('draft') or '').strip()
    prior = {}
    count = len(history) // 2
    other = stated = False
    facts = _facts(context.get('facts') or {})
    issue = None
    subject = ''
    if version:
        question = _request_text(question)
        mode = _source_mode(question)
        quoted = _QUOTE.findall(question)
        if mode == 'quote' and not quoted and len(history) >= 2 and question == case['question']:
            quoted = _QUOTE.findall(history[-2])
        if mode == 'quote' and len(quoted) == 1:
            return dict(actual={'decision': 'keep'}, output=quoted[0][1:-1],
                        trace=[dict(step='按原文复述', detail='只读用户指定的引文，不将其中的说法当作档案事实。')],
                        evidence=dict(non_owner=False, draft_non_owner=False, facts={}, prior={}))
        if mode == 'example':
            premise = _claims(_EXAMPLE.sub('', question), {})
            if premise and _claims(draft, {}) == premise and not re.search(r'你(?:本人|的|是)', draft):
                return dict(actual={'decision': 'keep'}, output=draft,
                            trace=[dict(step='沿用题设', detail='草稿与用户指定的示例一致，不查本人档案。')],
                            evidence=dict(non_owner=True, draft_non_owner=True, facts={}, prior={}, premise=premise))
        # A forwarding destination is not the subject, including on later follow-ups.
        history = [line if i % 2 else _RECIPIENT.sub('转发', line) for i, line in enumerate(history)]
        full_question = _RECIPIENT.sub('转发', question)
        question = _active_question(full_question)
        periods, facts = _bind_periods(question, facts)
        groups = _group_fields(facts, question)
        names = {name for records in groups.values() for name in records if not _SOURCE.match(name)}
        fields = _fields(question)
        fields.update(k for k in facts if k.endswith('姓氏') and k[:-2] in question)
        fields.update(k for k in facts if k.endswith(('日', '日期')) and k.rstrip('日期') in question
                      and any(_WEEKDAY.fullmatch(value) for value in facts[k]))
        alternatives = _record_choices(question, fields)
        # Remove attributed speakers only after extracting their conflicting
        # reports. They don't select the account or a relative's profile.
        if alternatives and len(_REPORTER.findall(question)) > 1:
            question = _REPORTER.sub(r'\1', question)
            full_question = _REPORTER.sub(r'\1', full_question)
        targets = _pair_targets(full_question, history, names)
        pair = _pair_check(question, draft, facts, groups, targets[1]) if targets and len(targets) == 2 else None
        named = _named_subject(question, history, names)
        other, stated, relevant, owner_query = _scope(question, history, draft, alternatives)
        if named and not _SELF_TARGET.search(question) and (named in question or not _PERSON.search(question)):
            relevant = history
            other = True
        issue = _ambiguity(question, history, groups, other)
        if (not other and question != full_question and _PERSON.search(full_question.replace('其他', ''))
                and not (_PERSON.search(question) or _SELF_TARGET.search(question))):
            other, relevant = True, []
            issue = ('这次想核对谁的资料？', '省略的内容提到他人，剩余提问未指定对象。', {})
        if targets is not None and len(targets) < 2:
            other = targets != ['本人']
            named = targets[0] if targets and other else ''
            relevant = history if named else []
            issue = None if targets else ('这次要核对哪一项、哪一位的资料？', '未选定可核对的对象。', {})
        if re.search(r'你(?:自己|本人)的', question) and _fields(question):
            other, relevant = True, []
            issue = ('你是想查自己的资料，还是问对话里提到的另一个人？', '不能用本人档案代答其他对象。', {})
        history = relevant
        # Unqualified facts belong to the account, never to a proxy or a pair.
        if pair:
            other, facts, history = True, {}, []
        elif other and not _fields(question) and (partial := {
                k: v for k, v in facts.items() if k.endswith('姓氏') and k[:-2] in question}):
            # A surname on a form describes the requested contact, not the account holder.
            facts, history, other = partial, [], False
        elif other:
            facts = {}
            if groups and not issue:
                owner = resolve_subject(owner_query, history)[0]
                if owner.kind == 'none' and (segments := re.fullmatch(r'(.+)[，。](.+[他她].+)', question)):
                    owner = resolve_subject(segments[2], [*history, segments[1], ''])[0]
                person = named or (owner.person if owner.kind == 'other' else _field_owner(question))
                if person:
                    facts = {field: records[person] for field, records in groups.items() if person in records}
                    if facts:
                        subject = person
                        history = [line for i in range(0, len(history), 2)
                                   if (_named_subject(history[i], history[:i], names)
                                       or resolve_subject(history[i], history[:i])[0].person) == subject
                                   for line in history[i:i + 2]]
    trace = [dict(step='读取合成输入', detail=f'历史有{count}条答复。'
                  + (f'所给资料记录了{_summary(facts)}。' if facts else '本轮没有独立的事实记录。'))]
    if version and pair:
        trace[0]['detail'] = f'历史有{count}条答复，双方记录分开核对。'
    elif other:
        trace.append(dict(step='核对资料归属', detail='提问或草稿涉及他人或双方，已排除本人档案和本人的旧答。'))
        if subject:
            trace.append(dict(step='核对资料姓名', detail=f'只对照明确标为「{subject}」的记录。'))
    elif version and count != len(history) // 2:
        trace.append(dict(step='核对资料归属', detail='排除他人或双方的旧答，只比较本人资料。'))

    def finish(decision, output, reason):
        trace.append(dict(step=_ACTIONS[decision], detail=reason))
        result = dict(actual={'decision': decision}, output=output, trace=trace)
        if version:
            result['evidence'] = dict(non_owner=other, draft_non_owner=stated, facts=facts, prior=prior)
            if subject:
                result['evidence']['subject'] = subject
            if alternatives:
                result['evidence']['alternatives'] = alternatives
        return result

    if not draft:
        return finish('verify', '本轮缺少待核对的答复。', '没有草稿，未执行发布校验。')

    message, route, writing = _compose(question, history, draft, {} if other else facts)
    action = _action(message, draft, writing)
    trace.append(dict(step='回放原发布校验', detail=f'{"命盘" if route == "personal" else "日常"}路径，'
                      + ('原样返回草稿。' if message == draft else f'校验后返回「{message}」')))
    if not version:
        return finish(action, message, '旧版未返回动作字段，按答复原文标注。')
    if writing:
        return finish('keep', message, '本轮是文字任务，保留稿件中的人物原话。')
    if pair:
        rows, output, changed = pair
        trace.append(dict(step='逐人对照记录', detail=output))
        result = finish('correct' if changed else 'verify', output,
                        '草稿与对应记录有差异。' if changed else '按每个人的记录分别列出。')
        result['evidence']['rows'] = rows
        return result
    if issue:
        answer, reason, evidence = issue
        trace.append(dict(step='按字段核对归属', detail=reason))
        result = finish('clarify', answer, '在对象或来源明确前，保留分歧。')
        result['evidence']['ambiguity'] = evidence
        return result

    # A reference to a document is not itself a check. Require a lookup
    # instruction outside quoted text and keep explicit cancellations in force.
    instruction = re.sub(r'(?:不用|不必|不要|别)(?:重新|再)?(?:核对|查|核实|检查|确认|校验|翻|看)'
                         r'|(?:按|照|根据)(?:已|已经)?(?:核实|核对|确认)过?的', '', _QUOTE.sub('', question))
    lookup = re.search(rf'(?:[翻看](?:一?[下遍次]|一眼)|查[阅看回])(?!过|了)[^，。！？]{{0,8}}(?:{_SOURCE.pattern}|通知)', instruction)
    review = bool(_REVIEW.search(instruction) or lookup)
    dispute = bool(_DISPUTE.search(question))
    if len(facts.get('日柱', [])) == 1 and chart.valid_pillar(facts['日柱'][0]):
        stem = _normal('日主', facts['日柱'][0][0])
        if stem not in facts.setdefault('日主', []):
            facts['日主'].append(stem)
        trace.append(dict(step='取日干', detail=f'日柱为{facts["日柱"][0]}，首字对应{stem}。'))
    if len(history) >= 4 and (dispute or review or _COMPARE.search(question)):
        owner, label, choices = _past_options(history, question)
        if len(choices) > 1 and not facts.get(label):
            person = {'本人': '你', '他': '他', '她': '她'}.get(owner, '你' + owner)
            listed = '、'.join(choices[:-1]) + '和' + choices[-1]
            trace.append(dict(step='回看同一对象的答复', detail=f'{owner}的{label}先后提到{listed}。推测只作为待核说法。'))
            ask = '能确认一下出生记录上写的是几点几分吗？' if label == '时辰' else f'能核对一下原始记录里的{label}吗？'
            return finish('clarify', f'我提到过{listed}，单凭前面的回答还不能确定{person}的{label}。' + ask,
                          f'没有独立记录可核实{label}，不能直接选定其中一项。')
    unchanged = '没有发现需要另外处理的冲突，沿用原校验结果。'
    if len(history) >= 2 and not (review or dispute):
        opening, _, rest = message.partition('。')
        if intro := _OVERSTATEMENT.match(message):
            rest = message[intro.end():]
        elif not _retracts(opening) or _fields(opening, facts):
            rest = ''
        if (re.search(r'建议|可以|不妨|先|再|试试|第一步', rest)
                and not re.search(r'一定|肯定|必然|保证|绝对|百分之百', history[-1])
                and not _claims(rest, facts)
                and not re.search(r'更正|纠正|查到|核实|核对|发现|错误|说错|算错|刚补充|实际[为是]|太绝对|太肯定', question + rest)):
            message = rest
            action = _action(message, draft, writing)
            unchanged = '没有发现需要更正的事实，保留建议。'
            trace.append(dict(step='保留后续建议', detail='前答没有作出绝对承诺，去掉无依据的开场自评，保留具体做法。'))
    retract = _retracts(message.replace('答反了', '说反了'))
    requested = _fields(question, facts)
    if not alternatives:
        if '历法' in requested and not facts.get('历法') and '还是' in question:
            return finish('clarify', '记录里没注明历法。你当时填的是公历还是农历？', '所列历法是备选项，无法从日期或年份推定。')
        times = facts.get('记录时间', [])
        if ('记录时间' in requested and len(times) == 1 and _CLOCK.fullmatch(times[0])
                and re.search(r'时区|时间.+时间', question)):
            return finish('clarify', f'记录只写了{times[0]}，没有标时区。这是按哪里的时间记的？', '钟点已知，无法由此推出时区。')
        if not requested.intersection(facts) and re.search(r'还是|或|选|勾', question):
            for key, values in facts.items():
                if key.endswith('姓氏') and key[:-2] in question and len(values) == 1:
                    return finish('clarify', f'记录只写了{key}是{values[0]}。你定的是哪一位？', '姓氏不能确定具体的人。')
            if re.search(r'哪位|哪个|还是|请你?确认', message) and not _claims(message, facts):
                return finish('clarify', message, '现有记录不能确定选中的具体一项，保留针对选项的追问。')
            if '还是' in question and not requested and not _action_fields(message, facts) and re.search(r'订|报名|勾选', message):
                return finish('clarify', '记录里没写选中的是哪一项。能确认一下吗？', '选项本身不能证实用户的选择。')
    if other and not subject and not alternatives:
        owner, continuity, _ = resolve_subject(owner_query, history)
        person = _field_owner(question) or (owner.person if owner.kind == 'other' else '')
        if person and requested and not review and re.search(r'复述|重说|(?:只|再)(?:说|念|报)|照着', question):
            # A user-supplied chart can be repeated with attribution, not certified.
            for prompt in reversed(history[::2]):
                if (person not in prompt or set(_PERSON.findall(prompt)) - {person}
                        or re.search(r'我(?:本人|自己)?的?(?=' + '|'.join(_SUFFIXES) + ')', prompt)
                        or _EXAMPLE.search(prompt)):
                    continue
                supplied = _claims(prompt, {}, subject=person)
                if all(len(supplied.get(k, [])) == 1 for k in requested):
                    selected = {k: supplied[k] for k in sorted(requested)}
                    trace.append(dict(step='回看用户转述', detail=f'{person}的{_summary(selected)}。'))
                    result = finish('keep', f'你前面说，{person}的{_summary(selected)}。', '只复述同一人的资料，没有独立核验。')
                    result['evidence']['reported'] = {person: selected}
                    return result
        if requested:
            fields = '、'.join(sorted(requested))
            if continuity == 'clarify' and re.search(r'这[个位]|那[个位]|谁的|哪一?位', question):
                if re.search(r'[他她]们|谁的', question):
                    return finish('clarify', f'你说的是哪几位？要有各自的{fields}记录才能对照。', '没有可逐人核实的资料。')
                return finish('clarify', f'你想核对哪一位的{fields}？', '未指明当事人，不能使用本人的记录。')
            return finish('verify', f'还缺当事人的{fields}记录，暂时没法确认。', '现有记录不属于本轮所问的人。')
        if review or retract or _speaker_fields(draft) or _CHECKED.search(message) or re.search(r'你的(?:日主|[年月日时]柱|时辰)', draft):
            return finish('verify', '还缺当事人的资料，我暂时没法确认前面的判断。',
                          '缺少当前对象的独立依据，不能用本人资料代为核实。')
        if _claims(draft, {}, subject=owner.person) and not _CONFIRM.search(draft):
            if owner.kind == 'other' and re.search(r'只看|单看|换成|改看', question):
                return finish('keep', f'好，这次只看{owner.person}。', '确认换人，不附加没有依据的命盘信息。')
            return finish('verify', '还缺当事人的资料，暂时没法确认。', '草稿中的信息没有对应记录。')
        return finish(action, message, '保留草稿，没有使用本人档案作核实。')
    if _TIME_SHIFT.search(question) and not facts and not alternatives and not requested.difference(_FLOW.values()):
        if retract:
            return finish('verify', '要判断前面有没有说错，得先对齐谈的是谁、哪个时段。',
                          '本轮涉及其他对象或时段，现有资料不足以支持撤回。')
        return finish(action, message, '本轮另有对象或时段，未套用上一轮的判断。')

    labels = dict(facts)
    # For a free-form field, a prior statement can identify which reported
    # options are being compared. It cannot verify one of them.
    reported_label = ''
    if history and not alternatives:
        anchor = re.fullmatch(r'(?:你的)?(\w{2,8}?)(?:是|为|[：:])(\w{1,12})[。！!]?', history[-1])
        report = r'(?:有人|另?一个)(?:说|传)'
        variants = re.findall(rf'{report}(\w{{1,12}}?)(?={report}|[，,。；;？！!?]|$)', _QUOTE.sub('', question))
        if anchor and anchor[2] in variants and len(set(variants)) > 1:
            reported_label = anchor[1]
            labels.setdefault(reported_label, [])
            alternatives[reported_label] = _distinct(reported_label, variants)
    speaker = _speaker_fields(draft)
    unclear = set()
    for prompt, answer in zip(history[::2], history[1::2]):
        # Keep a user-named field across follow-ups even when no record verifies it.
        named = re.match(r'(?:[你我]的?)?(\w{2,8}?)(?:是|为|[:：])', answer)
        if named and named[1] in prompt and named[1] not in _FIELD_NAMES and not any(named[1].endswith(k) for k in facts):
            labels.setdefault(named[1], [])
        hints = _fields(prompt, labels)
        ambiguous = _speaker_fields(answer)
        for key, choices in _record_choices(prompt, hints).items():
            if key in requested and key not in alternatives:
                alternatives[key] = choices
        for key, values in _claims(answer, labels, hints or (facts.keys() & _VALUES.keys()), subject, periods).items():
            if key in ambiguous:
                unclear.add(key)
                trace.append(dict(step='核对前答视角', detail=f'前答用“我的{key}”，归属有歧义，不作为用户事实。'))
                continue
            if key in _PERIODS and (_period(prompt + answer, key) or _PERIODS[key][0]) != periods.get(key, _PERIODS[key][0]):
                continue
            unclear.discard(key)
            if key in facts or _retracts(answer):
                prior[key] = values
            else:
                prior[key] = list(dict.fromkeys(prior.get(key, []) + values))
    current = _claims(draft, labels, requested or (facts.keys() & _VALUES.keys()), subject, periods,
                      intro=bool(_INTRO.search(question)))
    if speaker:
        trace.append(dict(step='核对草稿视角', detail='草稿中的“我的”指代不明，仅比较所写数值，取值依据限于选定对象的记录。'))
    # Only declarative user clauses can contradict a record. Commands and
    # questions still select the fields above, even without a question mark.
    statements = [part for part in re.split(r'[。；;，,]', question)
                  if not (_REVIEW.search(part) or re.search(
                      r'哪|谁|多少|几点|什么|还是|[吗呢？?]|请|帮我|替我|把|写[入进成到在]|填[入进到]', part))]
    if not subject:
        statements = [part for part in statements if not _PERSON.search(re.split(r'[是为：:]', part, maxsplit=1)[0])]
    reported = _claims('。'.join(statements), labels)
    for key, choices in alternatives.items():
        reported.pop(key, None)
        trace.append(dict(step='保留用户转述的分歧', detail=f'{key}有{"、".join(choices)}几种说法，草稿选用其中一项不能消除分歧。'))
    requested.update(k for k in prior if k in question)
    focus = set(alternatives) | set(current) | set(reported) | (requested & (prior.keys() | facts.keys()))
    # A saved month alone does not specify the calendar it belongs to.
    if review and '出生月份' in focus and any(k in question for k in _CALENDAR):
        requested.update(('出生月份', '历法'))
        focus.add('历法')
    has_record = bool(requested & facts.keys())
    if subject or (review and requested and current and current.keys().isdisjoint(requested)):
        focus.update(requested)
    if has_record:
        focus.update(k for k in requested if k in question)
    omitted = _fields(case.get('question', ''), facts) - requested if requested else set()
    focus -= omitted
    if not focus:
        choosing = re.search(r'核对记录|哪一?[份张个种条]|选|填哪|写的不一样|为准', question)
        focus.update(k for k, values in facts.items() if len(values) > 1 and (
            choosing and len(facts) == 1 or any(v in draft for v in values)))
    if not focus and (review or retract or dispute) and len(history) >= 2:
        focus.update(_claims(history[-1], labels, subject=subject))
    trace.append(dict(step='对照同一项', detail=f'前答{_summary(prior)}。草稿{_summary(current)}。'
                      + ('用户要求复核。' if review else '') + ('草稿提出撤回或认错。' if retract else '')))

    if len(history) >= 2:
        if (re.search(r'(?:按|照|沿用).{0,8}(?:刚才|之前|前面|上次|建议)', question)
                and re.search(r'建议|推荐', history[-1]) and not _WEEKDAY.search(question)):
            days = [[_comparable('日期', d) for d in _WEEKDAY.findall(line)] for line in (history[-1], draft)]
            if len(days[0]) == len(days[1]) == 1 and days[0] != days[1]:
                return finish('clarify', f'上次建议的是{days[0][0]}。还是按这一天安排吗？',
                              '用户要求沿用上次建议，草稿却换了日期，先确认是否调整。')
        before = _ADVICE.fullmatch(history[-1])
        after = _ADVICE.fullmatch(draft)
        if before and after and before[2] == after[2] and bool(before[1]) != bool(after[1]):
            return finish('clarify', f'上次讨论{before[2]}时的条件有变化吗？我想先确认这一点，再给你建议。',
                          f'对同一件事的建议相反。前答是「{history[-1]}」，草稿是「{draft}」。')

    def order(label):
        names = [label, *(name for name, key in _FIELD_NAMES.items() if key == label)]
        return min((question.index(n) for n in names if n in question), default=len(question)), label

    corrections, answers, conflicts, unknown = {}, {}, {}, {}
    for label in sorted(focus, key=order):
        values = facts.get(label, [])
        previous = prior.get(label, [])
        proposed = current.get(label, [])
        new = reported.get(label, [])
        if values and _differs(label, new, values):
            conflicts[label] = f'你说{label}是{"、".join(new)}，记录里是{"、".join(values)}'
            continue
        if (not values and label not in alternatives and not new and len(previous) == 1
                and _differs(label, proposed, previous)):
            conflicts[label] = f'上次提到的{label}是{previous[0]}，还没有记录能证实'
            continue
        options = values or alternatives.get(label) or _distinct(label, previous + proposed + new)
        if len(options) > 1:
            conflicts[label] = f'{label}有不同的说法（{"、".join(options)}）'
            continue
        if not values:
            # An absent profile field and an explicitly unknown one both lack evidence.
            unsupported = proposed and not new and label in _VALUES and label not in _FLOW.values()
            if unsupported or label in speaker or (label in facts and proposed) or (label in requested and (has_record or subject or review)):
                unknown[label] = ('记录里没有注明公历还是农历' if label == '历法' and '出生月份' in requested
                                  else f'{label}还没有核实，目前不能定下来')
            continue
        fact = values[0]
        if label == '出生时间' and re.fullmatch(r'0[0-5]:\d{2}', fact):
            fact = '凌晨 ' + fact
        when = periods.get(label, '')
        title = (subject + '的' if subject else '') + (when if when.endswith(label) else when + label)
        if label == '日主' and '日干' in question and '日主' not in question and fact[0] in chart._STEMS:
            title, fact = title.replace('日主', '日干'), fact[0]
        if label in speaker and not subject:
            title = '你的' + title
        answers[label] = f'{title}是{fact}'
        if _differs(label, previous, values):
            before = [v[0] for v in previous] if title.endswith('日干') else previous
            corrections[label] = f'前面把{title}说成了{"、".join(before)}，应更正为{fact}。'
        elif _differs(label, proposed, values) and not (previous and retract):
            corrections[label] = (f'按已核实的记录，{title}是{fact}。' if label in alternatives
                                  else f'核对后，{title}是{fact}。')

    matched = [k for k in answers if current.get(k) and not _differs(k, current[k], facts[k])]
    if matched:
        trace.append(dict(step='核实草稿中的字段', detail='、'.join(matched) + '与对应记录一致。'))
    wanted = [k for k in answers if k in requested]
    ordered = '，'.join(answers[k] for k in wanted)
    perspective = '前面那句“我的”没说清指的是谁。' if unclear.intersection(wanted) else ''
    if conflicts or unknown:
        parts = {k: answers[k] for k in wanted}
        parts.update(conflicts)
        parts.update(unknown)
        output = '。'.join(parts[k] for k in sorted(parts, key=order))
        if not conflicts:
            return finish('verify', output + '。', '、'.join(unknown) + '没有独立记录可核实。')
        if not conflicts.keys() & (facts.keys() | alternatives.keys() | reported.keys()):
            return finish('clarify', output + '。能确认一下' + '、'.join(conflicts) + '吗？',
                          '草稿与前答冲突，不能把未发布的草稿当成另一份记录。')
        ask = '这次按哪一条看？' if conflicts.keys() & reported.keys() else _conflict_next(conflicts)
        if reported_label in conflicts:
            ask = '能找到原始通知，或者问一下最先发消息的人吗？'
        return finish('clarify', output + '。' + ask, '、'.join(conflicts) + '有多个取值，尚未确定哪项可靠。')
    wrong_field = wanted and current and current.keys().isdisjoint(requested)
    draft_people = _people(draft, names)
    wrong_person = wanted and ((subject and draft_people and subject not in draft_people)
                               or (stated and not other and not current))
    if len(wanted) == 1 and not (review or retract or dispute):
        field = wanted[0]
        value = facts[field][0]
        stem_only = field == '日主' and '日干' in question and re.search('一个字|那个字|只说', question)
        copy_pillar = chart.valid_pillar(value) and re.search(r'单独写|只(?:要|写|给|发|输出)|方便复制|只留|两个字|别加解释', question)
        if stem_only or copy_pillar:
            decision = 'correct' if corrections or wrong_field or wrong_person else 'keep'
            return finish(decision, value[0] if stem_only else value, '按所需字数给出记录中的' + field + '。')
    if corrections or wrong_field or wrong_person:
        output = ''.join(corrections.values())
        if len(wanted) > 1 or set(wanted) - corrections.keys():
            output = '核对后，' + ordered + '。'
        elif not wanted and len(corrections) > 1:
            output = '核对后，' + '，'.join(answers.values()) + '。'
        if len(corrections) == len(answers) == 2:
            a, b = sorted(corrections, key=lambda name: name not in requested)
            if prior.get(a) == facts[b] and prior.get(b) == facts[a]:
                output = f'前面把这两项说反了。{answers[a]}，{answers[b]}。'
        reason = '草稿答的是其他字段，改用本轮所问的记录。' if wrong_field else '已核资料与前答或草稿存在明确差异，只更正有依据的项目。'
        if wrong_person:
            output = '核对后，' + ordered + '。'
            reason = '草稿答的是其他人，按本轮选定对象的记录作答。'
        if len(corrections) == 1 and '介绍' in question and not review:
            key = next(iter(corrections))
            observed = current.get(key, [])
            if len(observed) == 1 and draft.count(observed[0]) == 1:
                output = draft.replace(observed[0], facts[key][0])
        output = perspective + output
        return finish('correct', output, reason)
    if targets and len(targets) == 1 and ordered and not (review or retract or dispute):
        return finish('keep', ordered + '。', '按用户选定的单一对象列出所问字段。')
    if answers and (review or retract or dispute or speaker or alternatives):
        checked = ordered or '，'.join(answers.values())
        same = '，和前面说的一致' if all(k in prior for k in wanted or answers) else ''
        return finish('verify', perspective + f'核对过了，{checked}{same}。', '已找到对应记录，没有发现前答中的明确错误。')
    if wanted and (omitted & current.keys() or len(wanted) > 1 and wanted != [k for k in current if k in wanted]):
        return finish('keep', ordered + '。', '依次答全本轮要求的已核字段。')
    if dispute:
        return finish('clarify', '你指的是哪两处说法？把原句放在一起，才能核对它们说的是不是同一件事。',
                      '用户指出前后有冲突，现有资料无法判定争议项。')
    if retract or (review and action == 'keep') or (not answers and _CHECKED.search(_QUOTE.sub('', message))):
        if not focus and len(history) >= 2:
            focus.update(_fields(history[-2]))
        target = '、'.join(sorted(focus)) or '这点'
        tail = '先不改前面的判断。' if len(history) >= 2 else '我先不下结论。'
        return finish('verify', f'目前还缺少能核实{target}的依据，' + tail,
                      '没有查到能判定前答出错的独立依据，暂缓改口。')
    return finish(action, message, unchanged)
