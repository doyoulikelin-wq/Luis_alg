"""Optional display data for an already completed answer. Never generate or rewrite it."""
import re

import advisory_routing
import dao_context
import feng_shui
import image_chart
import light_dialogue
import reading_context
from streaming import plain_text


# Route.kind == 'chat' is shared by personal, theory and other people's questions.
# Require an entire affirmative request naming the speaker's own chart. A pronoun
# in a quotation, a story or an instruction about another person is insufficient.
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
_BASIS = re.compile(r'^(?:[年月日时][干支柱]|日主|月令|原局|本命|命局|从盘面|盘里|因为)')
_PAIR_OUTPUT = re.compile(r'甲方.{0,16}乙方|乙方.{0,16}甲方|方向分|单向分|分项得分|分数|评分|总分|权重|匹配度'
                          r'|[甲乙AB]方?\s*(?:对|给|→|->)\s*[甲乙AB]方?.{0,8}\d+\s*分')


def _card(chart, profile):
    """Only carry the selected natal positions and their provenance into history."""
    if chart is not None:
        if not isinstance(chart, dict):
            return None
        index, charts = chart.get('selected'), chart.get('charts')
        if type(index) is not int or index < 1 or not isinstance(charts, list):
            return None
        matches = [c for c in charts if isinstance(c, dict) and type(c.get('index')) is int and c['index'] == index]
        if len(matches) != 1:
            return None
        item = matches[0]
        slots = item.get('pillars')
        if not isinstance(slots, list) or len(slots) not in (3, 4):
            return None
        profile = dict(pillars=dict(zip(('year', 'month', 'day', 'hour'), slots)),
                       hour_known=len(slots) == 4 and slots[3] is not None)
        source = dict(source='image', index=index)
        photo = item.get('image_index')
        if type(photo) is int and photo > 0:
            source['image_index'] = photo
    else:
        if not isinstance(profile, dict) or profile.get('date_known') is False:
            return None
        source = dict(source='profile')
    facts = reading_context.build(profile, [])
    if facts['status'] != 'ready':
        return None
    pillars = facts['natal']['pillars']
    return dict(source, hour_known='hour' in pillars, pillars=pillars)


def _summary(body, *, section=False):
    # Do not paraphrase the original, clip a sentence or detach its exception.
    opening, gap, rest = body.partition('\n\n')
    if len(opening) > 85 or '\n' in opening or not re.search(r'[。！？.!?](?:[”」]|\[\d+\])*$', opening):
        return None
    if section and rest:
        # Only detach paragraphs introducing evidence. A caution against using
        # one factor alone qualifies the evidence, not the opening advice.
        for paragraph in rest.split(gap):
            if not _BASIS.match(paragraph):
                return None
            premise = re.sub(r'(?<=[，,])(?:不能|不宜|不要|不应)(?=[只单仅][看凭用按])', '', paragraph)
            if feng_shui.has_condition(premise):
                return None
        return opening
    if feng_shui.decision_paragraph(body) == opening:
        return opening


def _sections(body):
    """Fold only the author's distinct, named topics, preserving the intervening prose."""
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
        item = dict(title=title, body=paragraph)
        if summary := _summary(paragraph, section=True):
            item['summary'] = summary
        sections.append(item)
    overview = dict(sections=sections)
    intro = body[:boundaries[0]].strip()
    if intro:
        overview['intro'] = intro
    return overview


def build(question, content, detail, mode, *, chart=None, profile=None, kind='chat'):
    """Project final text only. None keeps the original reply and references in charge."""
    has_detail = bool(detail and detail.strip())
    body = plain_text(detail if has_detail else content)  # same text as storage.as_message
    if mode not in ('tianji', 'renli') or not body or not any(c.isalpha() for c in body):
        return None
    if (_PAIR_OUTPUT.search(body)
            or (isinstance(chart, dict) and (chart.get('pair_scene') or chart.get('paired')))):
        return None
    # Selection resolves a single subject before writing. Prose can still mention
    # a declined comparison or cooperation without turning it back into a pair.
    card = _card(chart, None) if chart is not None and mode == 'tianji' and kind in ('chat', 'image') else None
    # Match image_chart.followup/pinned: declining the account only scopes the
    # source. The remaining request can still decline the reading itself.
    task = image_chart._NO_ACCOUNT.sub('', question) if card else question
    if not task.strip() or advisory_routing.ordinary_request(task, photo=kind == 'image'):
        return None
    if card:
        if image_chart.pairing(question):
            return None
    elif dao_context._PAIR.search(question) or dao_context._PAIR.search(body):
        return None
    if kind == 'chat' and chart is None:
        note = light_dialogue.lore(question)
        if note and all(isinstance(note.get(k), str) and note[k].strip() for k in ('title', 'body', 'source')):
            return dict(version=1, layout_kind='lore_note', title=note['title'], body=body,
                        lore_card={key: note[key] for key in ('title', 'body', 'source')})
    if mode != 'tianji':
        return None

    request = re.sub(r'\s+', '', task)
    own = _OWN.fullmatch(request) if kind == 'chat' and chart is None else None
    if own:
        card = _card(None, profile)
    if not card and not has_detail:
        return None
    view = dict(version=1, layout_kind='focused_reading', title='详细推演', body=body)
    if card:
        view['chart'] = card
        whole = not own['topic'] if own else _WHOLE_IMAGE.fullmatch(request)
        if whole and (overview := _sections(body)):
            view.update(layout_kind='full_chart', title='命盘解读', **overview)
    opening = _summary(body)
    if opening and opening != body and not _HEADER.match(opening):
        view['summary'] = opening
    return view
