"""论道的原话摘录和用户指定的回答篇幅。"""
import re


# 先找发言中的明确表态，避免把紧随其后的追问当作研究者的主张。
_CORRECTION = (r'纠正|更正|我收回|不对(?:[，。！]|$)|说反了|算错了|你.{0,20}(?:错了|说反|弄反|漏了|漏看|混淆|搞错)|'
               r'(?:主语|对象|参照)换了|前后矛盾|和开头冲突|不是.{1,24}而是')
_SIGNALS = (
    ('纠正', _CORRECTION),
    ('反例', r'(?:^|我有|我举|我给|这里有|给你|这是)(?:一个|个)?反例|就是反例'),
    ('经验', r'我的经验|据我观察|我(?:实际|曾经|曾)?(?:见过|遇到过|观察到|做过)'),
    ('补充条件', r'我补充|^补充|再加一条|还(?:要|需)满足|只有.{1,60}才'),
    ('观点', r'我(?:认为|觉得|主张|倾向|会用|还看到|只记|保留|只取|算)|'
               r'我的(?:假说|看法|标准|定义)|就专指|按.{1,30}(?:衡量|除以|除档距)'),
)


_QUESTION = re.compile(
    r'[?？]$|^(?:请|能否|能不能|有没有|如何|是否|为什么|你能|帮我|给个|举个|我想问|我想知道)|'
    r'(?:吗|么|呢)[。！]?$|(?:能否|如何|为什么|怎么|是什么|哪一|多少|是否)[^。！？]*$')
_NEGATION = re.compile(r'不|没|未|无|非|别|但|然而|除非|否则|而是')


def _excerpt(text):
    """长句只在分句处切开。若后文含否定或转折，优先保留末尾。"""
    if len(text) <= 160:
        return text
    boundaries = [m.end() for m in re.finditer(r'[，,。；;：！？!?\n]', text)]
    end = max((i for i in boundaries if i <= 160), default=0)
    if _NEGATION.search(text[end:]) or text.endswith(('？', '?')):
        start = next((i for i in boundaries if len(text) - 160 <= i < len(text)), None)
        return text[start:].strip() if start else ''
    return text[:end].strip()


def note(raw, content):
    """有逐字证据才沿用模型摘记。回退只摘原话，不代写摘要。"""
    raw = raw if isinstance(raw, dict) else {}
    kind = raw.get('kind')
    result = {'kind': '其他' if kind else '未分类', 'status': '待复核'}
    question = raw.get('question')
    if isinstance(question, str) and question.strip():
        result['question'] = question.strip()[:360]
    parts = re.findall(r'[^。！？!?；;\n]*[。！？!?；;\n]+|[^。！？!?；;\n]+$', content.strip())
    questions, statements = [], []
    for i, s in enumerate(parts):
        if _QUESTION.search(s.strip()):
            # “你算错了，应该怎么改？”只把明确断言的前半句作为纠正。
            for comma in re.finditer(r'[，,]', s):
                claim, followup = s[:comma.start()].strip(), s[comma.end():].strip()
                if (re.search(_CORRECTION, claim)
                        and not re.search(r'如果|假如|假设|若|万一|难道|要是|是不是|会不会', claim)
                        and not _QUESTION.search(claim)
                        and re.match(r'[^，,]*(?:怎么|如何|为什么|哪里|哪一|能否|是否|可否|多少|吗|呢|请)', followup)):
                    statements.append(claim)
                    if len(followup) <= 360:
                        result['question'] = followup
                    break
            questions.append(s)
        elif i and not _QUESTION.search(parts[i-1].strip()) and re.match(
                r'^\s*(?:但|然而|不过|并非|而是|否则|除非|也不能)', s):
            statements[-1] += s
        else:
            statements.append(s)
    statements = [s.strip() for s in statements]
    quote = raw.get('quote')
    quote = quote.strip() if isinstance(quote, str) else ''
    verified = 0 < len(quote) <= 160 and quote in content
    for label, pattern in _SIGNALS:
        matching = [s for s in statements if re.search(pattern, s)]
        if matching:
            statements = matching
            if label == '观点':
                if kind:
                    result['kind'] = '补充条件'
            else:
                result['kind'] = label
            break
    else:
        statements = [s for s in statements if not re.match(
            r'^(?:先看|先说|先谈|先讲|先讨论|假如|如果|若|你说|你先说|我关心)', s)]
        if not statements or kind == '提问':
            result['kind'] = '提问'
            if kind in (None, '', '其他', '提问', '未分类'):
                # 提问同样保留原文，但不生成观点。相邻追问可一起摘录。
                text = max(questions or parts, key=len, default='').strip()
                if questions and parts[-len(questions):] == questions:
                    tail = ''.join(questions).strip()
                    if len(tail) <= 160 and tail.endswith(('？', '?')):
                        text = tail
                if excerpt := _excerpt(text):
                    result['quote'] = excerpt
                    result.setdefault('question', excerpt)
            return result
        if kind in ('纠正', '反例', '补充条件', '经验'):
            result['kind'] = kind
    sentence = next((s for s in statements if verified and quote in s), max(statements, key=len))
    before, found, after = sentence.partition(quote) if verified else ('', '', '')
    if not found or _NEGATION.search(before) or _NEGATION.search(after):
        if excerpt := _excerpt(sentence):
            result['quote'] = excerpt
        return result
    result['quote'] = quote
    point = raw.get('point')
    if isinstance(point, str) and point.strip():
        result['point'] = point.strip()[:360]
    return result


_LIMIT = re.compile(
    r'(?P<clear>不限字数|字数不限|不限制字数|不设字数限制|(?:取消|去掉|解除|不用|不再|无需)(?:限(?:制)?)?字数(?:限制)?|不限篇幅)'
    r'|(?P<prefix>不(?:要|得)?超过|最多|至多|限|控制在|答在|改为|改成|用|[本这](?:次|轮)|字数为?)?\s*'
    r'(?P<count>\d{1,5}|[零一二两三四五六七八九十百千]{1,9})\s*个?字\s*(?P<suffix>以?内|以下)?')
_REPEAT = re.compile(r'每(?:一)?(?:轮|次|条|回|个回答)|以后|后面|后续|接下来|接着都|之后|始终|一律|全程|从现在起')


def _count(value):
    if value.isdecimal():
        return int(value)
    total = digit = 0
    for ch in value.replace('两', '二'):
        if ch in '十百千':
            total += (digit or 1) * {'十': 10, '百': 100, '千': 1000}[ch]
            digit = 0
        else:
            digit = '零一二三四五六七八九'.index(ch)
    return total + digit


def word_limit(content, history):
    """单轮指定只覆盖当轮。只读用户发言，按时间顺序处理调整和取消。"""
    limit = None
    for turn in [r['user'] for r in history] + [content]:
        current = limit
        for clause in re.split(r'[。！？!?；;\n]', turn):
            start = 0
            for match in _LIMIT.finditer(clause):
                scope = clause[start:match.start()]
                if match['clear']:
                    current = None
                elif (match['count'] == '八' and match['suffix'] in (None, '内')
                      and match['prefix'] in (None, '用', '本轮', '这轮', '本次', '这次')):
                    continue  # “每轮用八字分析”“八字内部”指四柱。
                elif (not match['suffix'] and match['prefix'] in (None, '用')
                      and _count(match['count']) <= 10
                      and (re.search(r'[这那哪]$', scope.rstrip())
                           or re.match(r'相|合|冲|作|为|之间|的|组合|关系|(?:来)?(?:算|判断|分析|推算|推断|定性)',
                                       clause[match.end():]))):
                    continue
                elif match['prefix'] or match['suffix'] or _REPEAT.search(scope):
                    current = _count(match['count']) or None
                else:
                    continue
                start = match.end()  # 只有实际篇幅指令才消耗“每轮”等作用域。
                single = re.split(r'[本这](?:轮|次)', scope + (match['prefix'] or ''))
                if _REPEAT.search(single[-1]) or (match['clear'] and len(single) == 1):
                    limit = current
    return current


def _sentences(message):
    # 引文内的句号不能作为断点。限定或反转前句的后句必须一起保留。
    depth = start = 0
    units = []
    message = message.rstrip()
    for i, ch in enumerate(message):
        if ch in '“「『（【《(':
            depth += 1
        elif ch in '”」』）】》)':
            depth = max(0, depth - 1)
        if i + 1 < len(message) and (depth or ch not in '。！？!?'):
            continue
        s = message[start:i+1]
        start = i+1
        if units and not units[-1].endswith(('？', '?')) and re.match(
                r'\s*(?:但|然而|不过|除非|否则|并非|并不|却|只是|而是|也不能|反过来|不能|不可|不是|这不|仍需|仅当)', s):
            units[-1] += s
        else:
            units.append(s)
    return units


def fit_answer(message, limit, content=''):
    """模型已按篇幅作答后才使用的兜底。过短的预算优先保留完整答句。"""
    if not limit or len(message) <= limit:
        return message
    units = [s for s in _sentences(message) if not s.endswith(('？', '?'))]
    if not units:
        return message
    # 先留直接回答，再优先保留与主问有共同词语的句子，最终恢复原顺序。
    terms = set(zip(content, content[1:]))
    # 最后一句常是用户在背景说明后真正要追问的内容。
    last = re.split(r'[。！？!?]', content.rstrip('。！？!?'))[-1]
    focus = set(zip(last, last[1:]))
    numerical = re.search(r'数值|差值|多少|几档|分数|基准', content)

    def relevance(i):
        s = units[i]
        hits = terms.intersection(zip(s, s[1:]))
        has_numbers = bool(numerical and re.search(r'\d', s))
        return has_numbers, len(hits & focus) / len(s) ** 0.5, len(hits) / len(s) ** 0.5

    kept = {0}
    remaining = limit - len(units[0].strip())
    for i in sorted(range(1, len(units)), key=relevance, reverse=True):
        if len(units[i]) <= remaining:
            kept.add(i)
            remaining -= len(units[i])
    return ''.join(units[i] for i in sorted(kept)).strip()
