"""An image reading belongs to a completed turn, never to the account profile."""
from hashlib import sha256
import json
import re

import advisory
import advisory_routing
import dao_context
import dao_store
import reading_context
import shape_knowledge
from storage import Fault


def initialize(con):
    con.execute("""CREATE TABLE IF NOT EXISTS image_references (
        user_message TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
        reference_json TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS image_chart_turns (
        answer TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
        source TEXT NOT NULL REFERENCES chat_images(user_message) ON DELETE CASCADE,
        charts TEXT, selected INTEGER, pair_scene TEXT, account_revision TEXT)""")


def save(con, aid, uid, chart):
    # An explicit reference can start a branch from before a later correction.
    source = chart.setdefault('message_id', uid)
    edited = chart.pop('corrected', False) or chart.get('pinned')
    charts = json.dumps(chart['charts'], ensure_ascii=False) if source == uid or edited else None
    con.execute('INSERT INTO image_chart_turns VALUES(?,?,?,?,?,?)',
                (aid, source, charts, chart.get('partner', chart['selected']),
                 chart.get('pair_scene'), chart.get('account_revision')))


def reference(body):
    if 'image_reference' not in body:
        return None
    ref = body['image_reference']
    if (not isinstance(ref, dict) or ref.keys() != {'answer_id', 'index'}
            or not isinstance(ref['answer_id'], str) or not 1 <= len(ref['answer_id'].strip()) <= 80
            or type(ref['index']) is not int or ref['index'] < 1
            or 'image_jpeg' in body or body.get('shape_context') is not None):
        raise Fault(422, 'invalid_image_reference', '请单独引用一份已有的图盘。')
    return ref


def _compatible(pillars):
    # Same year/month and day/hour checks as manual entry, including late 子时.
    try:
        dao_store._pillars(pillars)
    except Fault:
        return False
    return True


def extract(result, image_count):
    """Only retain positions and canonical pillars. Never trust a model-supplied ID."""
    items = result.get('charts') if isinstance(result, dict) else None
    if not isinstance(items, list) or not items or result.get('image_kind') != 'bazi_chart':
        return None
    charts = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            return None
        photo = item.get('image_index')
        pillars = item.get('pillars')
        if (type(photo) is not int or not 1 <= photo <= image_count or
                not isinstance(pillars, list) or len(pillars) not in (3, 4)):
            return None
        if charts and photo < charts[-1]['image_index']:
            return None
        # Preserve unreadable slots and the numbering of an incomplete neighbour.
        slots = [v if reading_context.valid_pillar(v) else None for v in pillars]
        if len(slots) == 3:
            slots.append(None)
        if all(slots[:3]) and not _compatible(slots[:3]):
            slots[1] = None
        if not all(slots) or not _compatible(slots):
            slots[3] = None
        charts.append(dict(index=i, image_index=photo, pillars=slots))
    return dict(charts=charts, selected=None)


_TOPIC = (r'(?:婚姻|婚恋|感情|财运|事业|性格|工作|健康|大运|流年|喜用|格局|月令|[年月日时][柱干支]|日主|十神|旺衰|五行|'
          r'[甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥][金木水火土])')
_ENDING = r'(?:上|方面|一点)?(?:到底|会)?(?:算好算坏|如何|怎么样?|怎样|怎么办|怎么看)?[呢吧吗？?。！!]*'
_INDEX = re.compile(rf'第\s*([一二三四五六七八九十两\d]+)\s*(张|幅|盘|人|份(?={_TOPIC}{_ENDING}$)|'
                    r'(?:个|份|位)(?=$|[盘人图的呢吧和与跟，。？? ]|朋友|命盘|同事))|图\s*([一二三四两\d])')
_CHANGE = re.compile(r'换(?:个|一|人|题|话题)|另(?:一|外)|改问|不(?:要|用|再|想)?(?:看|用|按|分析|说|聊)|别(?:看|用|按|分析|说|聊)'
                     r'|我(?:自己|本人|的|呢)|本人|档案|账号|生辰核|命的形状|风水|出生|朋友|同事|家人|爸|妈|[年月日]柱[是为：:]')
_FOCUS = re.compile(
    r'^(?:那|这|刚才|接着|继续|再|请|帮我|想|详细|深入|具体|重点|单独|只|按|就|看|说|聊|分析|解读|一下|[，, ])*'
    r'(?:(?:图中|图里|[这那]张[图盘]|这[份个]盘)的?)?(?:[他她]|此人|这个人|这两人)?的?'
    r'(?:(?:[去今明后]年|近期|最近|\d{4}年)的?)?'
    rf'(?:{_TOPIC}|为什么这么说)?{_ENDING}')
_HOUR = re.compile(r'^(?:这是[他她]的|[他她]的?|补(?:充|上)?|第[一二三四1-4][份张个]盘?的?)?时柱'
                   r'(?:[，,：: ]|应该|其实|改成|改为|是|为)*([甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥])[。！! ]*$')
_NO_HOUR = re.compile(r'^(?:那?就?先?(?:按|用)三柱看|(?:暂时?|先)?不补时(?:辰|柱)?(?:[，, ]*先?按三柱看)?)[吧。！!]*$')
_NO_ACCOUNT = re.compile(r'^(?:不用|别用|不要用)我(?:自己)?的(?:八字|盘|档案|命盘)[，,。 ]*')
_OTHER_TWO = r'(?:[他她](?:们(?:俩|两(?:个?人|位))?|俩)|两(?:个?人|位)自己)'
_BOTH_IMAGES = re.compile(rf'[两2](?:张|幅|份)(?:截图|图|照片|盘)|图[中里上]的?这?[两2](?:个?人|位|份盘)|{_OTHER_TWO}')
_OPT_OUT = re.compile(r'(?:我|本人)(?:这次)?不(?:想|再|要)?(?:参与|参加|加入)(?:了)?(?=[，,。；;！？!?]|$)')
_RELATION = re.compile(r'[我他她](?:们|俩).{0,8}(?:合作|共事|创业|相处|合适|适合|在一起)')
_DROP_IMAGE = re.compile(
    r'换(?:一?个?人|一位)|改看另(?:外)?一(?:个人|位)|'
    r'(?:取消|撤销|撤下|撤掉|移除|去掉|解除|别|不(?:想|要|再)?)(?:再|使用|用|看|按|参考|分析|解读)*'
    r'(?:这|那|原|上|第[一二三四1-4])?(?:[张份个幅]?(?:引用|图片?|照片|截图|盘|命盘)|[张份幅](?=了|[，,。]|$))|'
    r'(?:这张图|这份引用|引用的图)(?:先)?(?:不用|不看|不要)了')
_OWN_ONLY = re.compile(r'(?:改看|只看|只用|换成?|分析|解读|看)(?:一下)?(?:我自己|我本人|本人|我的八字|我的(?:事业|工作|感情|财运))')


def use_account(question):
    if dao_context._DECLINE_PAIR.search(question.replace('分别', '')):
        return False
    text = dao_context.account_request(re.sub(r'我(?:的)?(?:对象|朋友|同事)', '对方', question))
    if _OPT_OUT.search(text):
        return False
    return bool(re.search(r'(?:用|按|结合|参考|对照|核对|关联|根据|比较|将|把)(?:一下)?(?:我的八字|选中盘)'
                          r'|[和与跟](?:我|我的八字|选中盘)合(?:个盘|一下盘|盘|不合)', text)
                or (re.search(r'我(?:想)?[和与跟](?:第|图|这张|那张)', text) and pairing(text)))


def pairing(question):
    # Same quotation, refusal and “结合盘面” boundaries as pasted pairs.
    _, scoped = dao_context._source_scope(question)
    if _BOTH_IMAGES.search(scoped) and (dao_context._follow_topic(scoped) or _RELATION.search(scoped)
                                        or re.search(rf'只看{_OTHER_TWO}[吧呢。？?]*$', scoped)):
        return not dao_context._DECLINE_PAIR.search(question.replace('分别', ''))
    return any((dao_context._PAIR.search(part) or '合不合' in part)
               and not dao_context._DECLINE_SOURCE.search(part)
               for part in re.split('[，,。；;]', scoped))


def _drops_image(text):
    return dao_context._STOP.search(text) or _DROP_IMAGE.search(text)


def photo_task(question):
    """A request about the writing or the photo itself does not request a reading."""
    text, _ = dao_context._source_scope(question)
    return bool(re.search(r'帮我写|写成|改成(?:口语|[中英日]文)|怎么回(?!事)|(?:发|配).{0,4}朋友圈|怎么拍|(?:照片|图|拍得)好看'
                          r'|只(?:想|要)?看.{0,10}(?:字体|配色|清晰度)', text))


def followup(con, thread, question, recent):
    # Do not infer ownership from the account archive or from an assistant's prose.
    if not recent:
        return None
    task = _NO_ACCOUNT.sub('', question)
    if advisory_routing.ordinary_request(task, photo=True) or photo_task(task):
        return None
    # An ordinal inside the sentence to be rewritten is not a new selection.
    task, _ = dao_context._source_scope(task)
    if _drops_image(task):
        return None
    task = re.sub(r'[这那](?:位|个)(?:朋友|同事|人)', '此人', task)
    task = re.sub(r'^(?:那)?(?:再|继续|接着)([一-龥])\1', '', task)
    named_account = use_account(task) and (pairing(task) or re.search(r'对照|核对', task))
    if ((_CHANGE.search(task) and not named_account) or shape_knowledge.text_task(task)
            or dao_context.DECLINE_CHART.search(task) or dao_context.pasted_natal_request(task)):
        return None
    if not task or not (_INDEX.search(task) or _FOCUS.fullmatch(task) or _HOUR.search(task) or _NO_HOUR.match(task)
                        or pairing(task) or dao_context._follow_topic(task) or advisory_routing.continues_topic(task)
                        or _RELATION.search(task) or _OPT_OUT.search(task)):
        return None
    # One uninterrupted chain, even after the original photo leaves recent_answers.
    # Opening a different topic, or attaching a newer photo that failed, breaks it.
    return _load(con, thread)


def _load(con, thread, answer_id=None):
    row = con.execute("""
        SELECT t.source, (SELECT charts FROM image_chart_turns
                           WHERE source=t.source AND rowid<=t.rowid AND charts IS NOT NULL
                           ORDER BY rowid DESC LIMIT 1),
               t.selected, t.pair_scene, t.account_revision, a.content
        FROM messages a JOIN image_chart_turns t ON t.answer=a.id
        JOIN messages src ON src.id=t.source
        WHERE a.conversation=:thread AND src.conversation=:thread AND a.role='assistant'
          AND a.id=coalesce(:answer, (SELECT id FROM messages WHERE conversation=:thread
                                      AND role='assistant' ORDER BY rowid DESC LIMIT 1))
          AND (:answer IS NOT NULL OR NOT EXISTS (
              SELECT 1 FROM messages u JOIN chat_images i ON i.user_message=u.id
              WHERE u.conversation=:thread AND u.rowid>a.rowid))
        """, dict(thread=thread, answer=answer_id)).fetchone()
    if row and row[1]:
        return dict(message_id=row[0], charts=json.loads(row[1]), selected=row[2], pair_scene=row[3],
                    account_revision=row[4], previous=row[5])


def pinned(con, thread, ref, question):
    chart = _load(con, thread, ref['answer_id'])
    index = ref['index']
    if not chart or index > len(chart['charts']) or not all(chart['charts'][index-1]['pillars'][:3]):
        raise Fault(404, 'image_chart_not_found', '这份图盘不可用，请重新选择。')
    # Only the requested subject is carried over, never the other side of a pair.
    if chart['selected'] != index or chart['pair_scene']:
        chart.pop('previous')
    chart.pop('pair_scene')
    chart.pop('account_revision')
    chart.update(selected=index, pinned=True)
    task = _NO_ACCOUNT.sub('', question)
    text, scoped = dao_context._source_scope(task)
    if (_drops_image(text) or (_OWN_ONLY.search(scoped) and not pairing(question))
            or advisory_routing.ordinary_request(task, photo=True) or photo_task(task) or dao_context._GROUP.search(task)
            or (pairing(question) and not use_account(question))
            or (_INDEX.search(question) and choose(chart.copy(), question, True) != [chart['charts'][index-1]])):
        raise Fault(422, 'invalid_image_reference', '问题和引用的图盘不一致，请重新确认。')
    return chart


def choose(chart, question, account=False):
    charts = chart['charts']
    # A preceding caption can label every photo. Select from the actual comparison request.
    last = re.split(r'[，,。；;]', question.rstrip('。'))[-1]
    refs = _INDEX.findall(last if account and pairing(last) and _INDEX.search(last) else question)
    if account or refs or dao_context._DECLINE_PAIR.search(question.replace('分别', '')):
        chart.pop('pair_scene', None)
    if refs:
        picked = set()
        for ordinal, unit, image in refs:
            key = 'image_index' if image or unit in ('张', '幅') else 'index'
            raw = image or ordinal
            number = int(raw) if raw.isdecimal() and len(raw) < 4 else '〇一二三四五六七八九十'.find(raw.replace('两', '二'))
            matching = {c['index'] for c in charts if c[key] == number}
            if not matching:
                chart['selected'] = None
                return []
            picked.update(matching)
        chart['selected'] = picked.pop() if len(picked) == 1 else None
    elif len(charts) == 1 and not chart.get('message_id'):
        chart['selected'] = 1
    if not account and pairing(question):
        if len(charts) == 2:
            chart['pair_scene'] = chart.get('pair_scene') or 'general'
        chart['selected'] = None
    if chart.get('pair_scene'):
        chart['pair_scene'] = dao_context._scene(question) or chart['pair_scene']
        return charts
    if chart['selected']:
        return [charts[chart['selected'] - 1]]
    return []


def _compare(slots, account):
    mismatches = [name + '柱' for name, a, b in zip('年月日时', slots, account) if a and b and a != b]
    count = '四' if slots[3] and len(account) == 4 else '三'
    result = ('图中' + '、'.join(mismatches) + '与本人档案不一致。' if mismatches else
              '图中' + count + '柱与本人档案一致。')
    return result + ('时柱资料不全，未作比较。' if count == '三' else '')


def answer(chart, question, begin, progress, *, profile=None):
    """Use the selected chart and only the preceding answer about that same subject."""
    previous = chart.pop('previous', None)
    selected = chart['selected']
    if not chart['charts']:
        return '没有能核对的图盘。请重新发一张清晰的排盘图，或按顺序写出年、月、日柱。', []
    prior = chart.pop('account_revision', None)
    scene = chart.get('pair_scene')
    if prior:
        chart.pop('pair_scene', None)
        previous = None
    # A saved account pair identifies exactly one partner by index. Reuse it
    # for relationship questions only if the user has not changed the sources.
    text, _ = dao_context._source_scope(question)
    if _OPT_OUT.search(text) and not pairing(question) and not _INDEX.search(text):
        chart['selected'] = None
        chart.pop('pair_scene', None)
        return '这次不用你的资料。你想看谁的盘？', []
    resume = (prior and not _INDEX.search(question) and not _BOTH_IMAGES.search(text) and not _OPT_OUT.search(text)
              and not dao_context._DECLINE_PAIR.search(question) and dao_context.account_request(question)
              and (pairing(question) or dao_context._follow_topic(question) or _RELATION.search(question)))
    account = None
    if use_account(question) or resume:
        values = (profile or {}).get('pillars') or {}
        account = [values.get(k) for k in ('year', 'month', 'day')]
        if values.get('hour') and profile.get('hour_known') is not False:
            account.append(values['hour'])
        revision = sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()
        if not all(account) or (resume and prior != revision):
            chart['selected'] = None
            chart.pop('pair_scene', None)
            return '本人档案已经变更，请重新确认要合盘的双方。' if resume else '还没有可核对的本人命盘，请先补全本人资料。', []
    chosen = choose(chart, question, account is not None)
    correction = chart.get('message_id') and _HOUR.search(question)
    if correction:
        if not selected or chart['selected'] != selected or len(chosen) != 1:
            chart['selected'] = selected
            return '请先确认要补的是哪一份盘，再告诉我这份盘的时柱。', []
    if not chosen:
        if len(chart['charts']) == 1:
            return '目前只确认了一份盘。请说明要看哪份，合盘还需要另一人的资料。', []
        photos = [c['image_index'] for c in chart['charts']]
        if len(set(photos)) == len(photos):
            labels = ['第' + '〇一二三四'[n] + '张' for n in photos]
            return '你想看' + '、'.join(labels[:-1]) + '还是' + labels[-1] + '图里的那位？', []
        return f"我看到了 {len(photos)} 份盘。你想看第几份？同一张图里按从左到右、从上到下数。", []
    if any(not all(c['pillars'][:3]) for c in chosen):
        return '这份盘的年、月、日柱没能全部看清。请补一张清晰的图，或按顺序打出这三柱。', []
    if account and not resume and not pairing(question):
        return _compare(chosen[0]['pillars'], account), []
    if correction:
        if not _compatible(chosen[0]['pillars'][:3] + [correction[1]]):
            return '这个时柱与日干不符，请核对后再补。', []
        chosen[0]['pillars'][3] = correction[1]
        chart['corrected'] = True
    data = dict(question=question, route='personal', memory={}, evidence={},
                image_sources=[dict(index=c['index'], image_index=c['image_index']) for c in chosen])
    if previous and selected and selected == chart['selected'] and not correction:
        data['memory'] = {'current_thread': [dict(role='assistant', content=previous)]}
    instruction = ('只看指定图盘，不默认属于提问人。不猜姓名、出生年份、性别、缺失的时柱或大运。'
                   '先用不超过85字的一段白话直接回答，保留关键条件，不以抄柱开头。空一行再按所问解释依据。')
    if len(chosen) == 2 or account is not None:
        chart['paired'] = True
        lines = [' '.join(filter(None, c['pillars'])) for c in chosen]
        if account is not None:
            chart['selected'] = None
            lines.insert(0, ' '.join(account))
        # Preserve the business question without letting pasted text supply a third chart.
        scene = dao_context._scene(question) or (scene if resume else chart.get('pair_scene'))
        topic = {'team': '合作', 'partners': '婚恋'}.get(scene, '')
        pair = dao_context.comparison(topic + '合盘\n甲方：' + lines[0] + '\n乙方：' + lines[1], [], None)
        if not isinstance(pair, dict):
            return pair or '两份盘没有通过核对，请确认双方的年、月、日柱。', []
        if account:
            chart.update(partner=chosen[0]['index'], pair_scene=pair['scene'], account_revision=revision)
        data.update(pair_reading=pair, instruction=instruction + dao_context.PAIR_GUIDE +
                    ('甲方为本轮明确指定的本人档案，乙方为图盘。' if account else '甲乙按两份图盘的先后顺序。'))
        opening = pair['day_comparison'] + '\n\n'
        delta = begin(pair=True)
        if delta:
            delta(opening)
        text, citations = advisory.compose(data, {}, delta, progress)
        return opening + text, citations
    slots = chosen[0]['pillars']
    pillars = dict(zip(('year', 'month', 'day', 'hour'), filter(None, slots)))
    facts = reading_context.build(dict(pillars=pillars, hour_known=bool(slots[3])), [])
    data.update(chart_reading=facts, reading_focus=['chart'], instruction=instruction)
    dao_context.attach(data)
    return advisory.compose(data, {}, begin(), progress)
