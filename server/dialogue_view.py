"""Optional display data for an already completed answer. Never generate or rewrite it."""
import re

import advisory_routing
import dao_context
import feng_shui
import image_chart
from streaming import plain_text


# Scope only the layout. Never reconstruct a chart or change the routed mode.
_TOPIC = r'性格|事业|工作|职业|学业|财运|财务|感情|婚恋|婚姻|家庭|人际|健康|喜用神?|大运|流年'
_READ = r'(?:整体|综合|全面|详细)?(?:分析|解读|看看?|算算?|推演)(?:一下|下)?'
_ASK = r'(?:我想|请你?|麻烦你?)?(?:帮我|给我)?'
_PERSONAL = r'(?:我(?:自己|本人)?的?|本人的?)(?:已?保存的|档案里的?)?(?:本命盘|命盘|四柱八字|八字|四柱)'
_OWN = re.compile(
    rf'{_ASK}(?:{_READ}{_PERSONAL}|(?:按照?|根据|结合|用|从)?{_PERSONAL}[，,]?(?:来|帮我)?{_READ})'
    rf'(?:我的?)?(?P<topic>{_TOPIC})?'
    r'(?:怎么样|如何|吧|呢|吗)?[。！？!?]*')
_PICTURE = (r'(?:(?:这|那|第[一二三四\d]+)(?:个|份|张|幅)?)?'
            r'(?:(?:截图|图片?)(?:[中里上]?的?(?:八字|命盘|盘))?|八字|命盘|盘)')
_WHOLE_IMAGE = re.compile(
    rf'(?:[这那](?:张图|份盘)?是[\u4e00-\u9fff]{{1,10}}的{_PICTURE}[，,。])?'
    rf'{_ASK}(?:{_READ}(?:{_PICTURE})?|{_PICTURE}[，,]?{_READ})[吧呢吗。！？!?]*')
_HEADER = re.compile(rf'(?m)^(?P<title>{_TOPIC})(?:(?P<label>[：:]|[ \t]*\r?\n)|(?:上|方面)[，,])')
_TITLED_BLOCK = re.compile(
    r'(?:\A|\r?\n[ \t]*\r?\n)(?P<title>[\u4e00-\u9fff]{2,12})[ \t]*\r?\n'
    r'(?P<prose>[^\r\n]+)(?=\r?\n[ \t]*\r?\n|\Z)')
_LIST_ITEM = re.compile(r'[ \t]*(?:[-*•]|第[一二三四五六七八九十\d]+|[（(]?[一二三四五六七八九十\d]+[）)、.．])')
_PAIR_OUTPUT = re.compile(r'甲方.{0,16}乙方|乙方.{0,16}甲方|方向分|单向分|分项得分|分数|评分|总分|权重|匹配度'
                          r'|[甲乙AB]方?\s*(?:对|给|→|->)\s*[甲乙AB]方?.{0,8}\d+\s*分')


def _summary(body):
    """Quote a complete lead once, never without a qualification that follows it."""
    opening, gap, rest = body.partition('\n\n')
    if (gap and rest.strip() and len(opening) <= 85 and '\n' not in opening
            and re.search(r'[。！？.!?](?:[”」]|\[\d+\])*$', opening)
            and not _HEADER.match(opening) and body.count(opening) == 1
            and feng_shui.decision_paragraph(body) == opening):
        return opening


def _sections(body):
    """Keep the author's distinct headings and all supporting paragraphs in order."""
    # Prefer explicit labels. An in-sentence topic like “工作上，…” may just
    # continue an existing section. Keep verse and itemized lines as prose.
    heads = {m.start(): (m['title'], m.end()) for m in _HEADER.finditer(body)
             if m['label'] and not _LIST_ITEM.match(body, m.end())}
    for block in _TITLED_BLOCK.finditer(body):
        prose = block['prose']
        # A short line followed by a single couplet is not sufficient evidence.
        if (_LIST_ITEM.match(block['title']) or _LIST_ITEM.match(prose) or not re.search(r'[。！？]', prose)
                or (sum(c.isalpha() for c in prose) <= 14 and len(re.findall(r'[。！？]', prose)) < 2)):
            continue
        heads[block.start('title')] = (block['title'], block.start('prose'))
    if len(heads) < 2:
        for m in _HEADER.finditer(body):
            if not m['label']:
                heads[m.start()] = (m['title'], m.start())
    if len(heads) < 2 or len({title for title, _ in heads.values()}) != len(heads):
        return None
    boundaries = sorted(heads) + [len(body)]
    sections = []
    for head, end in zip(boundaries, boundaries[1:]):
        title, start = heads[head]
        paragraph = body[start:end].strip()
        if not any(c.isalpha() for c in paragraph):
            return None
        sections.append(dict(title=title, body=paragraph))
    bodies = {section['body'] for section in sections}
    if len(bodies) != len(sections):
        return None
    intro = body[:boundaries[0]].strip()
    return (None if intro in bodies else intro), sections


def build(question, content, detail, mode, *, chart=None, profile=None, kind='chat'):
    """Keep the v1 call signature. The visible answer is the only source of display text."""
    if mode != 'tianji':
        return None
    has_detail = bool(detail and detail.strip())
    body = plain_text(detail if has_detail else content)
    if not body or not any(c.isalpha() for c in body) or _PAIR_OUTPUT.search(body):
        return None

    # Selection and calculation stay upstream. A refusal to use the account
    # need not cancel a reading of an explicitly selected image.
    if isinstance(chart, dict) and (chart.get('pair_scene') or chart.get('paired')):
        return None
    from_image = isinstance(chart, dict) and bool(chart.get('selected'))
    task = image_chart._NO_ACCOUNT.sub('', question) if from_image else question
    if not task.strip() or advisory_routing.ordinary_request(task, photo=kind == 'image'):
        return None
    if from_image:
        if image_chart.pairing(question):
            return None
    elif dao_context._PAIR.search(question) or dao_context._PAIR.search(body):
        return None

    view = dict(version=1, layout_kind='focused_reading', body=body)
    opening = _summary(body)
    request = re.sub(r'\s+', '', task)
    own = _OWN.fullmatch(request) if kind == 'chat' and chart is None else None
    whole = (own and not own['topic']) or (from_image and _WHOLE_IMAGE.fullmatch(request))
    if whole and (parts := _sections(body)):
        intro, sections = parts
        view['sections'] = sections
        if intro:
            view['summary' if intro == opening else 'intro'] = intro
    elif opening:
        view['summary'] = opening
    elif not has_detail or body == plain_text(content):
        return None
    return view
