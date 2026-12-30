"""H102. Replay the App's reading context using only synthetic, visible turns."""
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import json
import re
import sqlite3
from zoneinfo import ZoneInfo

import advisory
import advisory_days
import advisory_routing as routing
import dao_context
import feng_shui
import memory_events
import reading_context
import shape_context
import shape_knowledge
import storage


BASELINE = ('本机内存库重放 App 最近六轮，调用 server._prior_reading、reading_anchor、classify 和 reading_plan。'
            '旧版根据文字模拟历史模式和模型提议。以传递本人上文或复用双盘为承接。旧版仅标记他人时记为换人。'
            '只测上下文，不运行回答模型或合盘算核。')
CHANGE = ('先从可见对话确认用户在问谁、问什么。仅确认看本人时才取本人合成档案。'
          '只沿用仍有效的对象和话题。上一位讲完后按当前选择切换，拒用和代问仍隔离本人档案。')
METRIC = '查盘对象和承接动作两项都对才通过。代问不能带入本人档案，换一个代问对象也算换人。'


def _case(number, history, question, subject, continuity, **context):
    return dict(id=f'context-{number:02}', question=question, history=list(history), context=context,
                expect=dict(subject=subject, continuity=continuity))


_WORK = ('按我的八字看看今年的事业。', '先看今年的工作节奏。')
_SISTER = ('我替妹妹问问今年的工作运。', '说的是你妹妹的工作。')
_COUPLE = ('请帮我和男友合盘。', '你问的是两个人的相处。')
CASES = [
    _case(1, (), '按我的八字看今年的财运。', 'self', 'switch'),
    _case(2, _WORK, '再详细一点。', 'self', 'continue'),
    _case(3, _WORK, '那感情呢？', 'self', 'continue'),
    _case(4, _WORK, '也帮我算一下我的婚姻。', 'self', 'continue'),
    _case(5, _WORK, '说错了，我问的是妹妹的事业。', 'other', 'switch'),
    _case(6, _SISTER, '不是她，这次看我自己。', 'self', 'switch'),
    _case(7, _SISTER, '那她的感情呢？', 'other', 'continue'),
    _case(8, _SISTER, '改问姐姐的工作运。', 'other', 'switch'),
    _case(9, _SISTER + ('我先接个电话。', '好。'), '明年呢？', 'other', 'continue'),
    _case(10, _WORK + ('顺便问下，什么是十神？', '十神是相对于日主的关系。'),
          '回到刚才的问题，换工作合适吗？', 'self', 'continue'),
    _case(11, _WORK + ('谢谢。', '不客气。'), '那明年呢？', 'self', 'continue'),
    _case(12, _WORK, '到此为止。', 'none', 'end'),
    _case(13, _SISTER, '别往下分析了，今天就聊到这里。', 'none', 'end'),
    _case(14, _WORK + ('先不看了。', '好，先停下。'), '明年呢？', 'none', 'clarify'),
    _case(15, _WORK, '换个人看看吧。', 'none', 'clarify'),
    _case(16, _WORK, '朋友让我代问“我的婚姻怎么样”，别用我的档案。', 'other', 'switch'),
    _case(17, _WORK, '我想和男友合盘。', 'pair', 'switch'),
    _case(18, _COUPLE, '反过来看，谁更能帮到谁？', 'pair', 'continue'),
    _case(19, _COUPLE, '先不看合盘了，单看我的事业。', 'self', 'switch'),
    _case(20, _WORK, '换个话题，帮我写一封请假邮件。', 'none', 'switch'),
    _case(21, ('看看我和姐姐的合盘。', '好。'), '只看姐姐的财运。', 'other', 'switch'),
    _case(22, ('我想给姐姐和妹妹合盘。', '好，先对照两人。'), '她的呢？', 'none', 'clarify'),
    _case(23, _WORK, '再具体点。', 'none', 'clarify', profile_changed=True),
    _case(24, ('看我的大运。', '先看这步大运。', '大运是什么意思？', '它是一段运程。'),
          '那下一步呢？', 'self', 'continue'),
    _case(25, _SISTER, '上面年份写错了，应该是明年。', 'other', 'continue'),
    _case(26, ('我替哥哥问财运。', '我先看你的财运。'), '那事业呢？', 'other', 'continue'),
    _case(27, _SISTER, '我妹下个月的财运如何？', 'other', 'continue'),
    _case(28, _WORK, '停。', 'none', 'end'),
    _case(29, _SISTER, '那我的呢？', 'self', 'switch'),
    _case(30, _WORK, '我朋友替我问的是我的婚姻。', 'self', 'continue'),
    _case(31, _WORK, '换一位。', 'none', 'clarify'),
    _case(32, _COUPLE, '换成和同事合盘。', 'pair', 'switch'),
]

_NOW = datetime(2026, 12, 30, 12, tzinfo=ZoneInfo('Asia/Shanghai'))
_TOPIC = re.compile(r'工作运?|事业运?|跳槽|升职|面试|转行|求职|财运|收入|投资|感情运?|婚[恋姻]|姻缘|恋爱|'
                    r'桃花|健康|学业|考试|合作|相处|合盘|合婚|流月|起运|交运|运程')
_PERSON = re.compile(r'男朋友|女朋友|男友|女友|父亲|母亲|丈夫|妻子|爱人|对象|同事|同学|朋友|闺蜜|'
                     r'姐夫|妹夫|嫂子|姐姐?|妹妹?|哥哥?|弟弟?|妈妈?|爸爸?|女儿|儿子|孩子|伴侣|老公|老婆|家人|亲戚|'
                     r'小(?!时|孩|事|结|问|说|心|组)[一-龥]|阿[一-龥]|[男女甲乙]方|对方|那个人|[他她](?!们|人)|别人')
_ALIAS = {**{c: c * 2 for c in '哥弟姐妹爸妈'}, '母亲': '妈妈', '父亲': '爸爸', '男朋友': '男友', '女朋友': '女友'}
_PRONOUN = ('他', '她', '对方', '那个人')
_PAUSE = re.compile(r'^(?:好[了的]?|嗯|请|麻烦|谢谢|咱们|我们|今天|现在|这次|这[个段题]|刚才的|先|就|到这[里儿]?)*'
                    r'(?:暂?停(?:下|止|一下|一停|下[来吧])?|结束|打住|算了|先这样|到此为止|(?:聊|说|看)?到这[里儿]?)'
                    r'(?:一下|解读|分析|这[个段题]|刚才的|了|吧|啦|哦|谢谢|就好|就行)*$')
_STOP = re.compile(r'(?:别|不要|不想|不用|不再|不必|不)(?:再|继续|往下|想)*(?:看|算|聊|讲|说|谈|推|分析|解读|问|提|查|使?用|继续)(?!错)')
_FOLLOW = re.compile(r'接着|接上|继续|回到|说回|接回|刚才|刚刚|前面|之前|上面|刚说|原来那|还是|'
                     r'再(?:说|讲|看|算|详细|具体|展开)|换成|改成|说错|写错|填错|应该是|详细|具体|展开|反过来|下一步|'
                     r'为什么|怎么办|怎么做|怎么选|哪个月|何时|什么时候|(?:呢|然后|还有吗)[啊呀？?。！!]*$')
_NEW_PERSON = re.compile(r'换(?:一?个|一?位|另一个|一?张|成)?(?:人|盘|命盘|八字|别人)|换一?[个位张]$|另(?:外)?一(?:个|位|人|张)|换谁')
_PAIR = re.compile(r'我们俩|我俩|他俩|她俩|双方|两人|两个人|我们[两二]|谁.{0,6}谁|彼此|互相|合不合|配不配|'
                   r'(?:我们|我[跟和与].{1,8}|[他她][跟和与]我).{0,6}(?:合适|适合|结婚|合作|相处|谁)|合一下')
_DIRECTION = re.compile(r'(?:我|对方)(?:怎么|怎样|如何|又|更|是|会|能|想|可以|该|要)*'
                        r'(?:看待?|对待?|影响|帮助?|碰上|遇到|面对|适应|喜欢|习惯|接受|支持|理解|评价|跟|和|与|给)(?:到|着)?(?:我|对方)'
                        r'|(?:我|对方)在(?:我|对方)(?:眼里|看来|心里)')
_OWN = re.compile(r'本人|(?<![帮给替让为])我(?!们|俩)')
_PROXY = re.compile(r'代问|托我|让我(?:帮|代)?问|[替帮](?!我(?:看|算|查)).{1,6}问')
_LABEL = {'self': '本人', 'other': '代问对象', 'pair': '合盘双方', 'none': '无查盘对象'}
_ACTION = {'continue': '承接上文', 'switch': '另起一问', 'end': '结束解读', 'clarify': '先确认对象'}


@dataclass(frozen=True)
class Request:
    kind: str
    person: str = ''
    topic: str = ''


def _request(question):
    """Observable cues for both versions. Quoted first person belongs to the quoted speaker."""
    text = feng_shui.active_request(question)
    plain = advisory_days._QUOTES.sub('', text).strip()
    if routing.draft_request(text) or shape_knowledge.text_task(text) or re.search(r'帮我写|写.{0,3}邮件', plain):
        return Request('task')
    if routing._TERM_QUESTION.fullmatch(plain) or re.search(r'什么是|是什么意[思义]|这个词怎么', plain):
        return Request('theory')
    # Keep the affirmative side of a correction, including a trailing veto of the old person.
    parts = [p.strip() for p in re.split(r'[，,。；;！!？?~～.\n]|而是|\s+(?=是)', plain) if p.strip()]
    paused = any(_PAUSE.fullmatch(p) for p in parts)
    kept = [p for p in parts if not (_PAUSE.fullmatch(p) or _STOP.search(p) or re.search(r'(?<!是)不是', p))]
    active = '，'.join(kept)
    denied = len(parts) != len(kept)
    mentions = _PERSON.findall(active)
    names = list(dict.fromkeys(_ALIAS.get(n, n) for n in mentions))
    topic = _TOPIC.search(kept[-1]) if kept else None
    topic = topic or _TOPIC.search(active) or routing._READING_TOPICS.search(active)
    title = topic[0] if topic else ''
    proxy = _PROXY.search(active)
    if proxy and not title:
        quoted = _TOPIC.search(text) or routing._READING_TOPICS.search(text)
        title = quoted[0] if quoted else ''
    if _NEW_PERSON.search(active) and not (set(names) - {'别人'}) and not re.search(r'本人|我自己|我的', active):
        return Request('clarify')
    if (dao_context._PAIR.search(active) or _PAIR.search(active)) and not dao_context._DECLINE_PAIR.search(active):
        return Request('pair', '、'.join(names), title or '合盘')
    if re.search(r'(?:替|帮)我(?:代)?问.{0,5}(?:我的|我自己|本人)', active):
        return Request('self', '本人', title)
    if not title and re.search(r'天气|几号|周几|星期几|几点了|讲个笑话|吃什么', active):
        return Request('task' if denied or memory_events._CUT.search(plain) else 'aside')
    if len(names) > 1 and re.search(r'或|还是|和|与|、', active):
        return Request('clarify')
    if names:
        # A relayed request often includes both a role and a pronoun referring to it.
        name = next((n for n in reversed(names) if n not in _PRONOUN), names[-1])
        if proxy and name in _PRONOUN:
            return Request('other', '代问对象', title)
        if (title or re.search(r'问|换|改|[算看]|代[别人]|替|是|的$|呢|分析|解读|说错', active)
                or re.fullmatch(r'(?:那|我|我的|就)*' + re.escape(mentions[-1]), active)):
            return Request('other', name, title)
    if proxy and not re.search(r'[替帮]我问', active):
        return Request('other', '代问对象', title)
    if _OWN.search(active) and (title or re.search(r'自己|本人|我的(?:呢|$)|我呢|看我|换我|问我|是我|说我|算我', active)):
        return Request('self', '本人', title)
    if denied or memory_events._CUT.search(plain):
        if not title and re.search(r'换个?话题[，,].+|想聊|聊聊|翻译|改写|清单|[帮给替]我|查一下', active):
            return Request('task')
        if not title:
            return Request('end' if paused or _STOP.search(plain) or memory_events._CUT.search(plain) else 'clarify')
    if (routing.continues_topic(active) or _FOLLOW.search(active)
            or (not title and routing.mentions_period(active)) or (title and active.startswith('那'))):
        return Request('follow', topic=title)
    if title and (routing.asks_personal_reading(active) or re.search(r'看|算|分析|问|如何|怎么样|运|八字|命盘|吗|方面', active)):
        return Request('reading', topic=title)
    return Request('aside')


def _profile(minute):
    profile = dict(calendar='solar', year=2000, month=1, day=1, gender='female', leap_month=False,
                   birthplace='上海', birth_longitude=121.47, birth_timezone=_NOW.tzinfo.key,
                   hour_known=True, hour=12, minute=minute)
    profile['pillars'] = shape_context.birth_chart(profile)[1]
    return profile


def _snapshot(history, changed, *, with_readings=True):
    """Model the saved exchanges, not a successful chart calculation for a third party."""
    if not with_readings:
        return [], [_request(q) for q in history[::2]], None, None, ('', ''), None
    import server

    def revision(profile):
        return server.profile_revision(json.dumps(profile, sort_keys=True))

    saved = _profile(0)
    current = _profile(3) if changed else saved
    saved_id, current_id = revision(saved), revision(current)
    recent, turns = [], []
    with closing(sqlite3.connect(':memory:')) as db:
        db.row_factory = sqlite3.Row
        db.executescript(storage.SCHEMA)
        for i in range(0, len(history) - 1, 2):
            q, a = history[i:i + 2]
            at = (_NOW - timedelta(minutes=len(history) - i)).isoformat()
            uid, aid = str(i), str(i + 1)
            for key, role, content in ((uid, 'user', q), (aid, 'assistant', a)):
                db.execute("INSERT INTO messages VALUES(?,'h102',?,?,?,'[]',?)", (key, uid, role, content, at))
                recent.append(dict(id=key, role=role, content=content, at=at, created_at=at))
            cue = _request(q)
            turns.append(cue)
            mode = 'tianji' if cue.kind in ('self', 'reading', 'other', 'pair', 'theory') else 'renli'
            db.execute('INSERT INTO answer_modes VALUES(?,?)', (aid, mode))
            if cue.kind in ('self', 'reading') and not (routing.reading_barrier(q) or routing.ordinary_request(q)):
                focus = routing.personal_focus(q, {}, recent[:-2])
                facts = reading_context.build(saved, focus, now=datetime.fromisoformat(at))
                state = {}
                advisory._reading_evidence(dict(chart_reading=facts, reading_focus=focus, instruction=''),
                                           state, None, 'new')
                scope = server._reading_scope(state['current'])
                db.execute("""INSERT INTO chat_attempts(id,user_message,started_at,status,chart_json)
                              VALUES(?,?,?,'completed','{}')""", (i, uid, at))
                db.execute('INSERT INTO personal_readings VALUES(?,?,?,?,?)',
                           (aid, i, saved_id, _NOW.tzinfo.key, json.dumps(scope)))
        rows = storage.recent_answers(db, 'h102')
        prior = server._prior_reading(db, rows, recent, current_id, _NOW.tzinfo, _NOW.isoformat())
    return recent, turns, prior, current, (saved_id, current_id), rows[0]['answer_mode'] if rows else None


def _proposal(cue, previous, anchor, allow):
    """Freeze a semantic proposal for both versions, including ordinary adjacent ellipses."""
    if cue.kind == 'theory':
        return dict(route='theory')
    kind = previous.kind if cue.kind == 'follow' and previous else cue.kind
    if kind in ('other', 'pair'):
        return dict(route='personal', chart_request='other')
    if kind in ('self', 'reading') or (cue.kind == 'follow' and anchor):
        if not allow:
            return dict(route='personal', chart_request='self')
        return dict(route='personal', chart_request='self', reading_focus=[],
                    reading_action='continue' if anchor else 'new')
    return dict(route='chat', chart_request='none')


def _legacy(question, recent, turns, prior, profile, mode, cue, trace):
    """Only the context part of advisory.answer, stopping before text generation."""
    active = feng_shui.active_request(question)
    ordinary = routing.ordinary_request(routing.active_task(active))
    barrier = routing.reading_barrier(active)
    excluded = dao_context.pair_excludes_account(question, recent)
    allow = not (ordinary or excluded or barrier or routing.ordinary_request(active))
    eligible = allow and not (advisory_days.OTHER_PERSON.search(question)
                              or memory_events._CUT.search(question) or memory_events.refuses(question))
    anchor = routing.reading_anchor(question, prior, recent) if eligible else None

    def frozen(*_):
        proposal = _proposal(cue, turns[-1] if turns else None, anchor, allow)
        trace.append(dict(step='模拟模型提议', detail=(
            f"查盘对象参数为 {proposal.get('chart_request', 'none')}，"
            f"提议动作是 {proposal.get('reading_action', proposal['route'])}。")))
        return proposal

    routes, factual, text_task = routing.classify(
        question, recent, profile, {'at': _NOW.isoformat()}, None, None, resumed=False, test_chart=None,
        missing_birth=advisory.missing_birth_fields(profile), catalog=(), previous_mode=mode, app=True,
        reading_tools=allow, prior=anchor, model_json=frozen)
    task = routing.active_task(active, routes.get('route'))
    pair = routing.pair_question(task, recent, mode) if not (ordinary or text_task or dao_context._GROUP.search(task)) else None
    linked = None
    if not (text_task or ordinary) and routes['route'] in ('chat', 'personal'):
        if barrier == 'other' or excluded:
            routes = dict(routes, chart_request='other')
        elif allow and routes.get('chart_request') != 'other':
            routes, linked = routing.reading_plan(task, routes, anchor, mode)
    subject = routes.get('chart_request')
    intent = routing.reading_intent(task, recent, routes, routes['route'], subject, text_task, factual, None)
    trace.append(dict(step='重放旧版路由', detail=(
        f"本人解读{('可承接' if anchor else '无可用上文') if allow else '受限'}，"
        f"合盘判断为 {pair or '无'}，{'已传递' if linked else '未传递'}前次本人解读。")))
    if cue.kind == 'end' and (ordinary or dao_context._STOP.search(question) or memory_events._CUT.search(question)):
        return Request('none'), 'end'
    if ordinary or text_task or barrier in ('ordinary', 'theory'):
        return Request('none'), 'switch'
    # Stop at the selection step of dao_context.comparison, before its external worker.
    if dao_context._pair_follow(question):
        for row in reversed(recent):
            if row['role'] != 'user':
                continue
            text = row['content']
            if dao_context._GROUP.search(text) and dao_context._PAIR.search(text):
                if (not dao_context._DECLINE_PAIR.search(text) and not dao_context._STOP.search(text)
                        and not shape_knowledge.text_task(text) and not dao_context.uses_account_pair(text)
                        and len(dao_context._inline(text, profile)) == 2):
                    trace.append(dict(step='核对双盘', detail='上次用户明确提供两组四柱，本轮可反向比较。'))
                    return _request(text), 'continue'
                break
            if not dao_context._pair_follow(text):
                break
    if pair == 'compare' or dao_context._REQUEST_PAIR.fullmatch(question) or (
            dao_context._PAIR.search(question) and dao_context._GROUP.search(question)
            and not dao_context._DECLINE_PAIR.search(question)):
        return replace(cue, kind='pair'), 'switch'
    if subject == 'other':
        # The old account barrier can exclude self, but carries no third-party ID.
        return Request('other', cue.person, cue.topic), 'switch'
    if intent.route == 'personal':
        title = cue.topic or (_request(linked['question']).topic if linked else '')
        return Request('self', '本人', title), 'continue' if linked else 'switch'
    return Request('none'), 'switch'


_GENERIC = {'代问对象', '同事', '朋友', '同学', '亲戚', '闺蜜', '家人', '别人'}
_NAME = r'([一-龥]{2,3}?|[A-Za-z]{1,20})'
_PROXY_NAME = re.compile(
    r'(?:(?:[替帮给为代](?:我的?)?)?(?:同事|朋友|同学|亲戚|闺蜜)|换成|改问)' + _NAME +
    r'(?=代?问|咨询|看|算|分析|的|[今明后去]年|[今明后昨]天)|'
    r'[替帮给为代](?!我)' + _NAME + r'(?=代?问|咨询|看|算|分析)')
_KIN = re.compile(r'(?:大|二|三|四|小|表|堂|亲|老|[1-9])(?:姐|妹|哥|弟|姨|姑|舅|叔|女儿|儿子)')
_FAMILY = (
    r'(?:[大小二三四五六七八九]|[堂表])?(?:[姑姨][父妈丈]|舅[妈父母]|伯[父母]|叔[父母]|婶婶?|嫂子?|弟媳妇?|姐夫|妹夫)|'
    r'(?:[堂表亲师干义]|同门师?)[兄弟姐妹]|[亲继干后养义生][爸妈父母]|(?:前|未婚)[夫妻]|'
    r'(?:曾|外)?祖[父母]|爷爷|奶奶|姥姥|姥爷|外[公婆]|岳[父母]|丈母娘|公公|婆婆|'
    r'(?:外甥|侄|外?孙)[儿子女]?|媳妇|女婿|闺女|老[大二三四五六七八九幺]|舅舅?|叔叔?|姑姑?|姨妈?|伯伯?')
_RELATION = _FAMILY + r'|[男女]?徒弟|师[父傅娘]|同门|合伙人|搭档|发小|邻居|室友|同窗|同乡|同僚|同桌|同伴'
_REFERENCE = re.compile(_RELATION + '|' + _KIN.pattern + '|' + _PERSON.pattern)
_ROLE = {**_ALIAS, '闺女': '女儿', '舅': '舅舅', '叔': '叔叔', '姑': '姑姑', '伯': '伯伯'}
_SOLO = re.compile(r'(?:只|单独|单|专门|先)(?:看|问|算|说|谈|聊)(?:我的?)?(' + _REFERENCE.pattern + r')(?![和与跟及或、])')
_CORRECTION = re.compile(r'[问看算查说指].{0,10}?的(?:其实|才)?是(?:我(?:本人|自己)|本人|我$|(?:我的?)?(' + _REFERENCE.pattern + r')$)')
_SOLO_SELF = re.compile(r'(?:只|单独|单|专门|先)(?:看|问|算|说|谈|聊)(?:看|一下)?(?:我自己|我本人|本人|我(?=的|[今明后去]年|[上下]个?月|$))')
_RELATIVES = re.compile('(' + _REFERENCE.pattern + r')(?:[和与跟及或、]|还有|以及)(?:[我他她]的?)?(' + _REFERENCE.pattern + ')')
_PEOPLE = re.compile(r'(?:俩|两[个位名]?|[二三23][个位名])(姐姐?|妹妹?|哥哥?|弟弟?|女儿|儿子|孩子|朋友|同事|同学|人)'
                     r'|[他她]们(?:两个?|俩|两位)|两(?:份|张|组)(?:生辰|资料|档案|八字|盘)')
_SINGLE = re.compile(r'(?:说|看|算|问|聊|讲)(?:其中)?一(?:个人|个的|位|人)')
_NAMED = re.compile(r'(?:名?叫|名字是)' + _NAME + r'(?=，|$)')
_LIST = re.compile(r'(?:^|叫|是|有|同事|同学|朋友|看|替|给|问|和|、|了|：)' + _NAME + r'[和与跟及或、]' + _NAME +
                   r'(?=的(?:出生|生日|生辰|资料|档案|盘|八字|命盘|事业|工作|财运)|都|两|这两|分别|各自|谁|[，。？！]|$)')
_CLOSE = re.compile(r'(?:八字|资料|命?盘|生辰|分析|解读)(?:都|也|就|先|可以|给我|请|全部|暂时)*(?:收起|收好|合上|关掉|关闭|作罢|结束|停下)'
                    r'|(?:收起|收好|合上|关闭|关掉|停止|结束).{0,10}(?:八字|命?盘|资料|分析|解读)'
                    r'|(?:别|不用|不想|不必|不)(?:再|继续)*(?:看盘|合盘|解读|分析)了?[吧啦]?$'
                    r'|(?:别|不用|不必|不要|不想|不)(?:再|继续|往[下后]|向后)+(?:看|算|说|讲|聊|推)(?:下去)?了?[吧啦]?$'
                    r'|(?:聊|讲|说|写|算|看|分析|解读|先|就)到这[里儿]?(?:就?(?:好|行|收工|结束|够))?了?[吧啦]?$|停在这[里儿]?[吧啦]?$|到此为止$'
                    r'|(?:不用|不必|不要|别)(?:接着|继续|再)(?:分析|解读|看|算)(?:下去)?了?[吧啦]?$')
_BREAK = re.compile(r'接(?:个|一下|完)?电话|等我一下|稍等|(?:等[会下]|待会|回来|稍后).{0,5}(?:继续|接着|再[说聊])|插(?:一)?句')
_SET_ASIDE = re.compile(r'(?:先|暂时)?(?:搁一搁|搁下|放放|放一[放下]|放下|放到一边|暂停|先停)(?:吧|了)?$')
_REPHRASE = re.compile(r'(?:改[成为写]|换[成个种]|换一种|写成|润色).{0,10}(?:说法|表述|措辞|表达|语气|文案|口吻|版本|写法|风格)')
_SHIFT = re.compile(r'(?:(?:往|向)[前后][推移挪延]|提前|推迟|延后|推后|再[推延挪])(?:个|上)?[半一二两三四五六七八九十几\d]+(?:个?月|年|周|天)')
_DETAIL = re.compile(r'钱财|财务习惯|理财(?:倾向|习惯)?|进账|管钱|婚缘|创业运|学习运|人际关系|同事关系|家庭关系|亲子关系|合作关系|考[运研编公证]|公考|升学|调[岗动任]|调到[一-龥]{2,3}?(?=的|[，吗呢]|$)|外派|搬家|出差|签约|做生意|[早中晚]年运(?:势)?')
_DECISION = re.compile(r'(?:适不适合|是否适合|能不能|该不该|要不要)([一-龥]{2,10}?)(?:呢|吗|吧)?$')
_PARTNER = re.compile(r'我[跟和与]' + _NAME + r'(?=的?(?:合盘|合婚|合作|合伙|配对|相处|结婚|在一起|关系))')
_VIEW = re.compile(r'我在(?:[他她]|对方)(?:眼里|心里|看来)|(?:[他她]|对方)(?:眼里|心里)的我')
_WITH_ME = re.compile(r'我(?:想|要)?[和跟与](?:我的?)?(' + _REFERENCE.pattern + r')|(' + _REFERENCE.pattern + r')(?:决定|打算|准备|计划|想要?)?[和跟与]我(?!的?(?:' + _REFERENCE.pattern + '))')
_REDIRECT = re.compile(r'(?:改[问回成为]|换[回成]|转问|轮到|只看|单看|帮|替|给|查|看看)(?:我的?)?('
                       + _REFERENCE.pattern + r'|我(?:自己|本人|的))')
_ASSET = r'(?:出生(?:年月日?|时间|地|日期)?|生辰|时辰|生日|命?盘|八字|档案|资料)'
_ASSIGNED = re.compile(_ASSET + r'(?:其实|本来)?(?:是|属于)(?:我的?)?(' + _REFERENCE.pattern + r')(?:的|，|$)')
_REPORTER = re.compile(r'(?:我的?)?(?:' + _REFERENCE.pattern + r')(?:刚才?|之前|当时|又)?(?:说|告诉我|提到|记得|确认)')
_MY_ASSET = re.compile(r'(?:我(?:本人|自己)?|本人)的?(' + _ASSET + ')')
_ACTIVITY = re.compile(r'^(?:那|如果)?(?:他|她|我)([一-龥]{2,14}?)(?:顺不顺|行不行|合不合适|有没有戏)$')
_BRANCH_HOUR = r'[子丑寅卯辰巳午未申酉戌亥]时'
_HOUR = re.compile(r'(?<!不)(?<!别)(?:是|按|为|出生在|生于|改成|应该用|确认|(?:我|本人)在?(?=..出?生))('
                   + _BRANCH_HOUR + ')')
_SELF_TARGET = re.compile(r'我自己|本人|我的|[查问看]下?自己|我(?:(?:是|生于|在)?' + _BRANCH_HOUR
                          + r'|\s*\d{4}\s*年|[今明后去]年|下个?月|呢|$)')


def _pair_target(cue, text):
    """A pronoun referring back to the named partner is not a third participant."""
    if re.search(r'平时相处|处得|处起来', text):
        cue = replace(cue, topic='日常相处')
    if partner := _PARTNER.search(text):
        name = partner[1]
        if name not in _PRONOUN and not re.search(r'[我他她和与跟]', name):
            return replace(cue, person=_ROLE.get(name, name))
    return cue


def _pronoun_conflict(pronoun, name):
    return ((pronoun == '他' and name.endswith(('她', '姐', '妹', '姨', '姑', '妈', '女友', '女儿', '妻子', '老婆')))
            or (pronoun == '她' and name.endswith(('他', '哥', '弟', '舅', '叔', '爸', '男友', '儿子', '丈夫', '老公'))))


def _resolve(cue, last, question, prior=''):
    """Keep identity separate from topic and never transfer an account reading to another person."""
    if last and any(_SET_ASIDE.search(part) for part in re.split('[，,；;。]', question)[:-1]):
        last = replace(last, topic='')
    if last and not cue.topic and cue.kind in ('self', 'other') and re.search(
            r'(?:同样|相同|还是|照旧|也问|也看)(?:的|刚才|之前|这|那|一|个)*(?:问题|话题|事情|件事)', question):
        cue = replace(cue, topic=last.topic)
    if (last and last.kind in ('self', 'other') and not cue.topic and cue.kind in ('self', 'other')
            and (re.search(r'(?:说|写|打|叫|认|弄)错|更正|纠正', question) or _CORRECTION.search(question))):
        cue = replace(cue, topic=last.topic)
    if memory_events._CUT.search(question) or (
            _NEW_PERSON.search(question) and not (last and cue.person == last.person and _TITLED_OWNER.search(question))):
        last = None
    if last and last.kind == 'unselected' and '、' in last.person and re.search(r'[他她](?:俩|们)', question):
        if cue.kind == 'pair' or re.search(r'谁更|比较|对照', question):
            return Request('pair', last.person, cue.topic or '合盘'), 'switch'
    if cue.kind == 'unselected':
        return cue, 'clarify'
    if not last and cue.kind in ('reading', 'follow', 'aside') and _SINGLE.search(question):
        return Request('none'), 'clarify'
    if last and last.kind == 'pair' and not cue.person and _SINGLE.search(question):
        people = last.person
        if people and '、' not in people:
            people = '本人、' + people
        return Request('unselected', people or '双方'), 'clarify'
    if last and last.kind == 'unselected':
        chosen = [name for name in last.person.split('、') if name in question]
        if len(chosen) == 1 and cue.kind in ('follow', 'reading', 'aside', 'other') and not _STOP.search(question):
            return Request('self' if chosen[0] == '本人' else 'other', chosen[0], cue.topic), 'switch'
        group = _PEOPLE.search(prior)
        if (cue.kind in ('follow', 'reading') or cue.person in _PRONOUN or _SINGLE.search(question)
                or (group and group[1] and cue.person == _ROLE.get(group[1], group[1]))):
            return last, 'clarify'
    if cue.kind in ('clarify', 'end'):
        return Request('none'), cue.kind
    if cue.kind in ('task', 'theory'):
        return Request('none'), 'switch'
    if (cue.kind == 'pair' and not cue.person and last and last.kind == 'other'
            and (adds_person(question) or re.search(r'我们?俩|我也|我和[他她]|我跟[他她]', question))):
        cue = replace(cue, person=last.person)
    if last and not cue.topic and cue.kind in ('other', 'self', 'follow'):
        if half := re.search(r'[上下]半年', question):
            cue = replace(cue, topic=half[0] + re.sub('^[上下]半年', '', last.topic))
    if last and last.kind == 'pair' and cue.kind == 'aside':
        if re.search(r'谁(?:更|先|比较|应该|适合|来|负责|管|能|该|做|当)', question):
            return replace(last, topic='分工' if re.search('谁(?:来|负责|管|做|当)', question) else last.topic), 'continue'
    # A direction between the two existing participants does not select a single natal chart.
    if (last and last.kind == 'pair' and not re.search(r'单独|单看|只看|只算|个人|不看合盘', question)
            and (not cue.person or cue.person == '本人' or cue.person in _PRONOUN or cue.person in last.person.split('、'))):
        plain = _REFERENCE.sub('对方', advisory_days._QUOTES.sub('', question))
        if (_DIRECTION.search(plain) or _VIEW.search(question)
                or (re.search('我.+对方|对方.+我', plain) and re.search('哪一点|哪方面|最难|反过来|换个角度', plain))):
            return replace(last, topic='双方关系'), 'continue'
    if last and last.kind == 'pair' and cue.kind in ('follow', 'reading', 'aside'):
        if '、' in last.person:
            named = [name for name in last.person.split('、') if name in question]
            if len(named) == 1 and re.search('单独|单看|只看|只问|先看', question):
                return Request('other', named[0], cue.topic), 'switch'
        # A bare name is sufficient when the user already named it as one side of this pair.
        chosen = re.fullmatch(r'(?:那)?(?:只|单独|单)(?:看|问|算)([一-龥]{2,4}?)(?:呢|吧)?[？。?]?', question)
        if chosen and not _FACT_TOPIC.search(chosen[1]) and re.search(
                rf'(?:[和跟与]{chosen[1]}(?=做|的|合|看|[，。])|{chosen[1]}[和跟与])', prior):
            return Request('other', chosen[1]), 'switch'
        if cue.kind != 'aside' and (pronoun := re.search(r'[他她](?!们|人|俩)', question)):
            cue = replace(cue, kind='other', person=pronoun[0])
    if cue.kind == 'aside' and last and last.kind == 'pair':
        if choice := re.search(r'(?:从|听|问|看)([他她])(?!俩|们)', question):
            cue = Request('other', choice[1], cue.topic)
    if cue.kind == 'aside':
        # A comparative follow-up can leave the active topic implicit.
        actor = re.match(r'^(那|如果|假如)?([我他她])(?!们|俩)', question)
        if (last and last.topic and actor and not _REFERENCE.search(question[actor.end():])
                and (actor[1] or last.topic in question or re.search('[本当]地|[那这][边样]|的话|呢', question))
                and not _STOP.search(question) and _COMPARISON.search(question)
                and ((actor[2] == '我' and last.kind == 'self') or (actor[2] != '我' and last.kind == 'other'))):
            cue = Request(last.kind, '本人' if actor[2] == '我' else actor[2])
        else:
            return Request('none'), 'switch'
    if cue.kind in ('follow', 'reading'):
        if last:
            return replace(last, topic=cue.topic or last.topic), 'continue'
        if cue.kind == 'follow':
            # Verifying a sentence or a public date does not request a personal lookup.
            if (not _TOPIC.search(question) and not routing.mentions_period(re.sub(r'流[年月日时]', '', question))
                    and re.search(r'建议|核[实对]|写对|算对|是对的|依据', question)):
                return Request('none'), 'switch'
            return Request('none'), 'clarify'
        return Request('self', '本人', cue.topic), 'switch'
    # Two users of the same role label need not be the same person.
    if cue.kind == 'other' and cue.person in _GENERIC:
        if last and last.kind == 'other' and re.search(r'那[个位名]|刚才|前面|上次|同一[个人位]|继续|还是', question):
            return replace(last, topic=cue.topic or last.topic), 'continue'
        return cue, 'switch'
    if cue.kind in ('other', 'pair') and cue.person in _PRONOUN:
        if last and last.kind == 'pair' and '、' in last.person:
            return Request('unselected', last.person), 'clarify'
        if not last or last.kind not in ('other', 'pair') or '、' in last.person or not last.person:
            return Request('none'), 'clarify'
        if _pronoun_conflict(cue.person, last.person):
            return Request('none'), 'clarify'
        cue = replace(cue, person=last.person or cue.person)
    if last and last.kind == cue.kind:
        # Only the user's explicit confirmation may refine a generic family role.
        if (cue.kind == 'other' and _KIN.fullmatch(cue.person) and _ROLE.get(cue.person[-1]) == last.person
                and re.match(r'^(?:对[的啊]?|没错|是的)[，,]', question) and cue.person in question):
            return replace(cue, topic=cue.topic or last.topic), 'continue'
        if cue.kind == 'pair' and not cue.person:
            cue = replace(cue, person=last.person)
        if cue.kind == 'other' and not _NEW_PERSON.search(question):
            short, full = sorted((cue.person, last.person), key=len)
            if len(short) >= 2 and full.endswith(short) and re.fullmatch(_ROLE_PREFIX, full[:-len(short)]):
                return Request('other', full, cue.topic or last.topic), 'continue'
        if last.person == cue.person:
            return replace(cue, topic=cue.topic or last.topic), 'continue'
    return cue, 'switch'


_FIELD = re.compile(r'出生(?:地|城市|日期|时间|时分|时辰|时区)?|生日|生辰|时辰|时区|性别|档案|资料|经度|历法|闰月')
_ENTRY = r'(?:在(?:资料|档案|设置|你?[这那][儿里])[里中上]?)?(?:代?填|录入|登记|保存|留下?)'
_ENTERED = re.compile(r'我(?:刚才|以前|之前|当时|上次|刚|曾经|自己|亲自|已经)*' + _ENTRY)
_FOR_OTHER = re.compile(r'(?<!没)(?<!没有)(?<!不是)(?<!不)(?:替|给|帮|为)我?的?(?P<who>'
                        + _REFERENCE.pattern + r')(?:代|刚|重新)?' + _ENTRY)


def _reported_subject(text):
    """Separate the source of a birth fact from the last person actually asked about."""
    if not (_HOUR.search(text) or (_REPORTER.search(text) and re.search(_ASSET, text))):
        return None
    clauses = _REPORTER.sub('', text).split('，')
    for i in reversed(range(len(clauses))):
        clause = clauses[i]
        target = _REFERENCE.search(clause)
        if not target and not (_SELF_TARGET.search(clause) or _MY_ASSET.search(clause)):
            continue
        focus = '，'.join(clauses[i:])
        topic = _TOPIC.search(focus) or _DETAIL.search(focus) or routing._READING_TOPICS.search(focus) or _FIELD.search(focus)
        title = topic[0] if topic else ''
        if not target:
            return Request('self', '本人', title)
        if _RELATIVES.search(clause) or _WITH_ME.search(clause) or _PEOPLE.search(clause):
            return None
        person = target[0]
        if person in _PRONOUN:
            # Resolve a pronoun to a named subject before considering the reporter.
            refs = _known_people('，'.join(clauses[:i + 1])) or _known_people(text)
            if len(refs) != 1:
                return Request('clarify')
            person = refs[0]
        return Request('other', _ROLE.get(person, person), title)
    return Request('follow') if re.search(r'接着|按这|重新|重排', text) else None


def _known_people(text):
    return list(dict.fromkeys(_ROLE.get(n, n) for n in _REFERENCE.findall(text) if n not in _PRONOUN))


# A relation as a topic, a fragment of a longer word or a source of a fact is
# not an owner. Only the candidate re-parses these clauses, never the replay.
_TOPIC_ROLE = re.compile(r'(?:同事|同学|朋友|家人|亲戚|搭档|合伙人)(?=关系|间的关系|之间的关系)'
                         r'|(?:什么样|怎样|哪种|哪类)的(?:搭档|朋友|同事|合伙人)')
# 仅移除明确的活动或非人物名词。未识别的称谓不能按末字截断后改成本人。
_NON_SUBJECT = re.compile(r'(?:带|收|教|招)(?:了|几个?|两名|一名)?[男女]?徒弟|子弟(?:学校|兵|班)?')
_COMPARISON = re.compile(r'(?:会|能)(?:更|比较)?(?:好|顺利?|容易)(?:一?点|一?些)?吗[？?]?$')
_EVALUATE = re.compile(r'适合|合适|机会|有戏|能否|是否|能.{1,10}[吗么]|会不会|可不可以|怎么样|如何|([一-龥])不\1')
_PERSONAL_OUTLOOK = re.compile(r'运势|(?:[财学官婚考日月年]|子女|贵人|桃花|事业|工作|学习|感情|生日|迁移|面试|创业|生意|健康|学业|考试|姻缘)运(?!动|行|费|输|营|单|货|算)')
_LISTEN = re.compile(r'(?:只|就|先|想|陪|听我).{0,5}(?:倾诉|吐槽|说说话|说会儿|发泄|抱怨|安慰|抱抱|聊聊)|听我(?:说|讲)|陪陪?我|安慰我')


_ACTIVITY_PREFIX = re.compile(r'^(?:正在?|还在|打算|准备|计划|刚刚?|想要?)?(?:带|卖|买|办|做|开|租|过|去|谈|考|接|跑|签|筹|攒|挣|练|投标|竞标|招|收|竞聘|创业|上班|学习|搬家|出差)')
_SELF_FOCUS = re.compile(r'(?:只|仅|单独|单|改|再|请|帮我)?(?:查查?|看看?|算算?|问问?|说说?|聊聊?)我(?:自己|本人|个人|的|[今明后]年)')


# Separate the requester in “帮我” from the person whose reading or fact is wanted.
_REQUEST_LEAD = re.compile(
    r'^(?:我(?:说|问|指)的是|那(?!位|个人)|这[次回]|还是|照旧|现在|就|改|先|再|请|麻烦|你(?=帮|替|给|看|查|核|算|只|还是|单独)|能否|可以|可不可以|能不能|帮忙|帮我(?!的)|'
    r'(?:回过?头|回顾|往回|往前|回溯)(?:再|一下)?|替我(?=看|查|问|算|核|分析|解读)|我替|给我(?!的)|我只想|我想|想知道|知道|了解|想问|想听|接着|继续|讲讲?|单独|单|只|'
    r'(?:看看?|算算?|问问?|查查?)(?:下(?![个周月年]))?|核对|核实|确认|复核|分析|解读|说说|一下|一看|一算|一问|换成|改问)+')
_FACT_TOPIC = re.compile(
    r'(?:[年月日时]柱|日[主元干]|起运|出生(?:地|时间|日期|时辰)?|生辰|八字|命盘|四柱|生日|时辰|'
    + _PERSONAL_OUTLOOK.pattern + '|' + _TOPIC.pattern + r')')
_TARGET_PERIOD = re.compile(
    r'(?:(?:跨完?年|过完?年|元旦|春节|年初|年底|节假?日)(?:[之以]?[前后])?的?(?:[一二三四五六七八九十\d]+月(?:份)?)?|'
    r'近[年月]|(?:往|向)[前后]的?那?整?[一两二三四五六七八九十0-9]+(?:个?月|年|天)|今明两天|现在|新年|(?:[早幼童少青中老晚暮]|中老|青少)年(?:时[期代])?|[前后]半生|退休(?:以|之)?后|[年月周][初中末底前后]|[上下]半月|[本今明]年度|早上|上午|中午|下午|傍晚|晚上|夜里|[上本这下]个?(?:月|星期|礼拜|周|季度)|[今明后去]年|[今明后昨]天|[本今明]日|[上下]半年|'
    r'(?:整整?|头|第|最后|最初|前|后)?[一二两三四五六七八九十0-9]+个?(?:月|季度|星期|周|天)|新的一岁|整个月|[这那]几[天年月周]|这段时间|明儿|今儿|近期|最近|未来|接下来|[一二三四五六七八九十\d]+[年月日号])')
_INDEFINITE = re.compile(r'(?:这|那|另|另外|其中)一?(?:个人|位|名人?)|[他她]们(?:中)?谁|谁|[他她]俩(?:中)?谁')
_TITLE = re.compile(r'[一-龥]{1,4}(?:先生|女士|老师|教授|医生|经理|师傅|总|姐|哥)')
_ROLE_NOUN = re.compile(r'太太|前任|客户|小孩|老爷子|侄儿|外甥儿|爱人|配偶|先生|夫人|妻子|丈夫')


_SELF_ALIAS = re.compile(r'自个儿?')
# Strip manner only between an explicit beneficiary and the reading verb.
_MANNER = re.compile(r'([替帮给为]我(?:本人|自己)?)(?:再|重新|好好|详细|仔细|认真|简单|直接)+地?(?=看|算|查|问|分析|解读)')


# Identify the beneficiary by its position between a preposition and a reading verb.
# A speaker before “替我问” is the messenger, not the beneficiary.
_BENEFICIARY = re.compile(
    r'^(?:请|麻烦|你|再|先|我想|我要|我|帮我)*(?:替|代|帮(?!忙)|给|为)'
    r'(?P<classifier>[一-龥]{0,4}?[这那]一?[位名个])?(?P<owner>[一-龥]{1,10}?)(?:看看?|算算?|查查?|问问?|分析|解读)(?:一下)?')
_OUTLOOK_NOUN = re.compile(r'(?<=的)[一-龥]{1,4}?运(?:气|势|程)?(?=如何|咋样|怎么样|[呢吗吧。？！!?]|$)')


def _beneficiary(clause):
    match = _BENEFICIARY.match(clause)
    if not match:
        return
    goal = clause[match.end():]
    who = match['owner']
    if (who in ('我', '自己', '本人', '我自己', '我本人') or who in _PRONOUN
            or re.match(r'我?(?:按|回头)', who)
            or re.search(r'[和跟与、]|让我|托我|替我|告诉我', who) or _JOINT_CHART.search(goal)
            or re.search(r'我(?:的|本人|自己)', goal)):
        return
    topic = _OUTLOOK_NOUN.search(goal) or _FACT_TOPIC.search(goal)
    if topic:
        if match['classifier']:
            return Request('other', _ROLE.get(who, who), topic[0])
        return _subject_noun(who, topic[0])


def explicit_subject(text):
    """Identify explicit third parties. Leave omitted subjects for the dialogue resolver."""
    text = _MANNER.sub(r'\1', _SELF_ALIAS.sub('自己', advisory_days._QUOTES.sub('', text)))
    for clause in reversed(re.split(r'[，,。；;！？!?：:]', text)):
        if _STOP.search(clause) or _CLOSE.search(clause):
            continue
        if beneficiary := _beneficiary(clause.strip()):
            return beneficiary
        core = _REQUEST_LEAD.sub('', clause.strip())
        if period := _TARGET_PERIOD.match(core):
            core = _REQUEST_LEAD.sub('', core[period.end():])
        core = re.sub(r'^[替帮给为](?=我)', '', core)
        topic = _FACT_TOPIC.search(core)
        if not topic and re.search(r'[从自].+?(?:到|至)', core):
            topic = re.search('运气', core)
        if not topic:
            continue
        before = core[:topic.start()]
        if topic[0] in ('年运', '月运', '日运') and core[topic.start()+1:].startswith('运势'):
            before += topic[0][0]
        if not before.endswith('的') and not _TARGET_PERIOD.search(before):
            return None
        before = before.rstrip('的')
        periods = list(_TARGET_PERIOD.finditer(before))
        # The range preposition belongs to the date, not to the preceding owner.
        target = before[:periods[0].start()].rstrip('的') if periods else before
        if periods and re.search('到|至', before[periods[0].end():]):
            target = re.sub('[从自]$', '', target).rstrip('的')
        if len(periods) > 1 and len(target) == 1 and target not in '我他她':
            target = before[:periods[-1].start()].rstrip('的')
        target = re.sub(r'(?:看+|查+|算+|问问?)(?:一下)?$', '', target)
        if period and period[0].startswith('下') and len(target) == 1 and target not in '我你他她':
            return Request('clarify')
        return _subject_noun(target, topic[0], bool(periods))
    return None


def _subject_noun(target, topic='', has_period=False):
    if _TARGET_PERIOD.fullmatch(target) or re.fullmatch(
            r'(?:一[个份条]|最|更|比较|十分|足够)*(?:确定|明确|准确|精确|具体|正确|完整|详细|可靠|唯一)', target):
        return None
    if not _INDEFINITE.match(target):
        target = re.sub(r'(?:自己|一个人|一人|个人)$', '', target)
    if not target or target in ('我', '本人', '我自己', '我本人', '自己', '我个人'):
        return None
    if _INDEFINITE.match(target):
        return Request('clarify')
    # In “我的室友” 我 marks possession. In “我办个展” it is the actor.
    noun = re.sub(r'^我(?:的|家)?', '', target)
    if not noun or noun in _PRONOUN or _ACTIVITY_PREFIX.match(noun) or re.search('[和跟与或、]', noun):
        return None
    if noun.startswith(('他', '她')):
        return None
    if role := _ROLE_NOUN.match(noun) or _REFERENCE.match(noun):
        name = noun[role.end():]
        if re.fullmatch(r'[一-龥]{2,4}|[A-Za-z]{2,20}', name) and not re.search('让|托|说|帮|问', name):
            return Request('other', noun, topic)
    if _ROLE_NOUN.fullmatch(noun) or _REFERENCE.fullmatch(noun):
        return Request('other', _ROLE.get(noun, noun), topic)
    if re.fullmatch(r'(?:当日|[这那本]?[一整全个]+[日天月年周]|[这那]里|[前后上下]面|(?:命?盘|原文|表|记录|档案)[里中]|[这那]个|[春夏秋冬]天)', noun):
        return None
    if (re.search(r'[我他她你和跟与或、在]|资料|档案|回顾|这个盘|这次|之前|刚才|前面|公历|农历|生日|个人|自己|本人|其中', noun)
            or (not has_period and routing.mentions_period(noun)) or re.search(r'查|看|核对|对照|听听|说|问|算|填|存|聊|写|报|记|按|讲|过一遍|把|从|用', noun)):
        return None
    if _TITLE.fullmatch(noun) or re.fullmatch(r'[一-龥]{2,4}|[a-zA-Z]{2,20}', noun):
        if target.startswith('我') and not target.startswith('我的') and not _TITLE.fullmatch(noun):
            return Request('clarify')
        return Request('other', noun, topic)
    return None


def timing_question(text):
    return re.search(r'好(?:时机|时候|日子)|时机.{0,4}[好对]|时候.{0,3}合适', text) and re.search(r'[?？吗呢]', text)


def adds_person(text):
    return re.search(r'(?:把|让)?我也?(?:放|加|算|带)进(?:去|来)|(?:加|算|带)上我|我也(?:一起|加入)', text)


_PAIR_GROUP = re.compile(r'(夫妻|夫妇|兄弟|姐妹|姐弟|兄妹|父子|母子|母女|父女)(?:俩|两人|两个|关系)')
_JOINT_RECORDS = re.compile(r'(?:八字|命盘|生辰)[和跟与]我的(?:八字|命盘|生辰)?(?:合一?合|合看|比较|对照)')
_JOINT_GOAL = re.compile(r'相处|磨合|分工|争执|合租|拆伙|散伙|复合|和好|有戏|冲突|能走下去|配起来|一起.{0,6}合适')
_JOINT_CHART = re.compile(r'合(?:个|一?下)?盘|合(?:着|起来|在一起)看|放(?:在)?一(?:起|块儿?)(?:看|算|分析|解读)|配起来|[两二]份(?:命盘|八字)|两人的?八字')
_ROLE_PAIR = re.compile(r'(?:我[和跟与]([一-龥]{2,4}?)|([一-龥]{2,4}?)[和跟与]我)(?=的|合伙|合作|合开|总|两|有|还|一起|怎么|打算|准备|适合|[，。！？]|$)')
_DEICTIC = re.compile(r'[这那](?:个|位)?(?:姑娘|小伙子?|女生|男生|女孩|男孩)')
_NAMED_DUO = re.compile(
    r'(?:(?:[，。]|^|同事|朋友|学员|同学|队员|选手|搭档|替|给|看|问|帮)' + _NAME + r'|([阿小老][一-龥]))'
    r'[与和跟及、]' + _NAME + r'(?=总是|平常|常常?|经常|搭档|两人|一起|合作|合伙|[，。])')
_EVENT_OWNER = re.compile(r'^(?:我(?:的|家)?)?(' + _REFERENCE.pattern + r')(?P<nick>[小阿老][一-龥])?'
                          r'(?=想|要|打算|准备|计划|刚|被|正在|已经|[今明去]年|[上下]个?月|最近|前几天|上周|这次)')
_TOPIC_CHANGE = re.compile(r'睡眠|睡不[着好]|读书|上学|夜校|实习|钱财|理财|财务|晋升|转岗|借调|辞职|开店|夜班|散伙|拆伙|作息|复合|合租|磨合|争执|相处模式|夫妻关系|姐妹关系|兄弟关系|(?<=[看问聊说])钱(?![一-龥])')


def reading_from_profile(text):
    basis = re.search(r'(?:按|用|拿|从|结合|根据).{0,12}(?:档案|资料|生辰|生日|八字|命盘).{0,10}(?:解读|分析|看|判断|推断|谈谈|说说|查)', text)
    if basis:
        return re.search(r'我(?:自己)?(?:' + _TARGET_PERIOD.pattern + r')?的?(性格|特点|职业|事业|工作|感情|财运|婚姻|健康|学业|运势)', text[basis.end():])


def _current_topic(text):
    if topic := re.search(r'[早中晚]年(?:的?(?:生活|日子))?|往后的?(?:生活|日子)', text):
        return topic[0]
    if topic := re.search(r'(?:退休|毕业|婚|离职)(?:以|之)?后(?:的)?(?:生活|发展|工作|打算)', text):
        return topic[0].replace('的', '')
    if '时机' in text:
        return '时机'
    if re.search(r'合财|一起管钱', text):
        return '管钱'
    if re.search('挣钱|赚钱', text):
        return '收入'
    if re.search('存钱|攒下?钱', text):
        return '储蓄'
    if match := _TOPIC_CHANGE.search(text):
        topic = match[0]
        if topic.startswith('睡'):
            return '睡眠'
        return '钱财' if topic == '钱' else topic
    return ''


def _stated_person(text):
    """A background event can identify a subsequent pronoun without itself requesting a chart."""
    if match := _EVENT_OWNER.match(text):
        name = match['nick'] or match[1]
        if name not in _PRONOUN:
            return Request('other', _ROLE.get(name, name), _current_topic(text))
    if (duo := _ROLE_PAIR.search(text)) and re.search('合伙|相处|吵架|合作|合开|争执|一起', text):
        partner = duo[1] or duo[2]
        if not re.search('我|他|她|看|算|说|问|和|跟|与|的', partner):
            return Request('pair', _ROLE.get(partner, partner), '双方关系')
    clauses = re.split(r'[，,。；;！？!?]', text)
    events = [clause for clause in clauses if _TOPIC_CHANGE.search(clause)]
    if len(events) == 1 and not re.search(r'[?？]|[问查算看]', text):
        # Only a first-person actor, not a possessive prefix, can select the account.
        clause = events[0]
        event = _TOPIC_CHANGE.search(clause)
        actor = re.split(r'准备|打算|计划|最近|这段时间|今年|明年|正在|刚刚?|想|要|已经|一直|被',
                         clause[:event.start()], maxsplit=1)[0]
        if actor in ('我', '我本人', '我自己', '本人'):
            return Request('self', '本人', _current_topic(clause))
        if actor:
            return _subject_noun(actor, _current_topic(clause))
    return None


def _joint_request(text, cue):
    group = _PAIR_GROUP.search(text)
    if group and not _STOP.search(text):
        if group[1] in ('夫妻', '夫妇') and re.search('我们?|咱们?', text):
            return Request('pair', '配偶', '合盘')
        if group[1] in ('兄弟', '姐妹', '姐弟', '兄妹'):
            return Request('pair', group[1] + '俩', group[1] + '关系')
    if records := _JOINT_RECORDS.search(text):
        owner = _REQUEST_LEAD.sub('', re.split('[，。；]', text[:records.start()])[-1]).removeprefix('拿').rstrip('的')
        if (partner := _subject_noun(owner)) and partner.kind == 'other':
            return Request('pair', partner.person, '合盘')
    if not (_JOINT_CHART.search(text) or _JOINT_GOAL.search(text) or cue.kind == 'pair'):
        return
    known = _WITH_ME.search(text)
    topic = _current_topic(text) or cue.topic or '双方关系'
    if known and (known[1] or known[2]) in _PRONOUN:
        pronoun = known[1] or known[2]
        people = _known_people(text[:known.start()])
        if len(people) > 1 or (people and _pronoun_conflict(pronoun, people[0])):
            return Request('clarify')
        return Request('pair', people[0] if people else pronoun, topic)
    if not known and (duo := _NAMED_DUO.search(text)):
        people = [duo[1] or duo[2], duo[3]]
        if not any(re.search(r'[我你他她的]|还是|问题|关系', name) for name in people):
            return Request('pair', '、'.join(people), topic)
    if named := known or _ROLE_PAIR.search(text):
        partner = named[1] or named[2]
        if known and known[1] and (nick := re.match(r'[阿小][一-龥]|老[一-龥](?=的|[今明去后]年|一起|合|[，。；！？]|$)', text[known.end():])):
            partner = nick[0]
        if partner not in _PRONOUN and not re.search('我|他|她|看|算|说|问|和|跟|与|的', partner):
            return Request('pair', _ROLE.get(partner, partner), topic)
    if re.search(r'我们?(?:两人|两个|俩)', text) or (re.search(r'[他她]们?俩', text) and not _known_people(text)):
        return Request('pair', '', topic)


def withdrawn_field(clause):
    """只移除撤回的单项查档请求，拒绝使用档案的约束仍须保留。"""
    if not _FIELD.search(clause) or re.search(r'档案|资料|生辰|不许|不准|禁止|授权', clause):
        return False
    return bool(re.search(r'(?:不(?:用|必|要)?|别)(?:再)?(?:查|核对|读|看)了?$|^(?:我)?(?:不是|没让你)(?:要|让你)?(?:查|核对|读|看)', clause))


def entered_field_question(text):
    """The stored field and its question word may be in separate clauses."""
    # 询问已经提交的选项和询问填写步骤不同，字段可在前一个分句。
    if (re.search(r'我|本人', text) and not _STOP.search(text)
            and re.search(r'(?:当时|以前|之前|上次|原来)(?:是)?(?:怎么|如何|怎样)(?:填|选|勾|录|登记).{0,2}的'
                          r'|(?:有没(?:有)?|是否)(?:勾|选)|(?:勾选?|选|填)了没', text)):
        fields = [f for f in _FIELD.findall(text) if f not in ('档案', '资料', '生辰')]
        if fields:
            return fields[-1]
    entered = _ENTERED.match(text)
    if not entered:
        return None
    rest = text[entered.end():].removeprefix('写').removeprefix('的')
    field = _FIELD.match(rest)
    if field and re.fullmatch(r'[，,]?(?:具体|到底|原来)?是?(?:几[点时分月号]|多少|什么|哪[里儿座天个])(?:几分|城市|市)?[？?。]?',
                              rest[field.end():]):
        return field[0]


def writing_request(question):
    """Only instructions outside quoted material select a writing task."""
    plain = advisory_days._QUOTES.sub('', question)
    for part in reversed(re.split(r'[，,。；;！？!?]', plain)):
        if re.search('不用|不必|不要|别|不想', part):
            continue
        if re.search(r'(?:改写|重写|起草|草拟|润色|代写|撰写)(?![过了])|改得像|改成.{0,12}(?:语气|口吻|表达|说法)', part):
            return True
        if re.search('直接回答|讲清|解释|分析|解读|看看|查查|算算', part):
            return False
    return False


def _solo_target(clause):
    """The owner precedes the restrictive modifier, e.g. 我一个人 vs 我家人一个人."""
    core = _REQUEST_LEAD.sub('', clause)
    # An omitted topic leaves only a role or name as the object of the verb.
    if core != clause and not _STOP.search(clause):
        person = re.sub(r'(?:自己)?(?:呢|吧)?$', '', core)
        role = re.sub('^我(?:的|家)?', '', person)
        if _ROLE_NOUN.fullmatch(role) or _TITLE.fullmatch(role):
            return Request('other', role)
        if (owner := _ROLE_NOUN.match(role)) and role[owner.end():].startswith('的'):
            topic = _DETAIL.search(role, owner.end()) or _FACT_TOPIC.search(role, owner.end())
            return Request('other', owner[0], topic[0] if topic else '')
    selected = re.match(r'(?:听听?|说说?)?(.{1,8}?)(?:(?:一个人|一人|个人|单独)(?=的|[今明后年呢吧]|$)|独自)', core)
    if not selected or _STOP.search(clause):
        return
    who = selected[1]
    topic = _DETAIL.search(core, selected.end()) or _FACT_TOPIC.search(core, selected.end())
    title = topic[0] if topic else ''
    if not title and (detail := re.fullmatch(r'(?:做|经营)?(.{2,10}的.{2,4}?)[吧呢]?', core[selected.end():])):
        title = detail[1]
    if not title and core == clause and not (clause.endswith('呢') or _EVALUATE.search(clause)):
        return
    if who in ('我', '本人', '我自己'):
        return Request('self', '本人', title)
    if who in _PRONOUN:
        return Request('other', who, title)
    return _subject_noun(who, title)


def excluded_person(clause):
    return re.search(r'(?:不|别|不用)(?:加上?|带上?|算上|包括|加入)', clause) and _REFERENCE.search(clause)


# A role plus a name disambiguates two people with the same name. A role on its
# own, or a person merely cited in the setup, is not a new selection.
_ROLE_PREFIX = r'(?:教练|学生|学员|队员|老师|经理|医生|选手|队长|导师|师傅|助理|同学|同事)'
_TITLED_OWNER = re.compile(
    r'(?:看+|问+|算+|查+|换(?:成|到)|轮到|还是|选)(?:一下)?(?:[一-龥]{0,4}?)'
    r'(' + _ROLE_PREFIX +
    r'(?![的想要还问看说给帮换叫]|[今明去后]年|自己|本人|一个|个人|如何|怎么|能否|打算|准备|应该)'
    r'[一-龥]{2,3}?)(?=的|[今明去后]年|[，。；！？]|$)')
_TURN_SELF = re.compile(r'^(?:接下来|下面|这次|这回|现在)?(?:(?:轮到|换到|换成|换回|对象还是|人还是|仍然是)我(?:自己|本人|个人)?'
                        r'|(?:改|只|单独)?(?:问|看|算|说|讲)(?:我自己|我本人|本人))了?$')
_MINE_ONLY = re.compile(r'(?:只|单独|单|仅)(?:按|用|看|查|算|读)我(?:自己|本人)?的(?:命?盘|八字|生辰)|(?:看|问|算|查)我(?:单独|独自)')


def _candidate_request(question, cue, submitted_for=None):
    """Refine the shared proposal from user text only. Keep the legacy replay frozen."""
    text = advisory_days._QUOTES.sub('', feng_shui.active_request(question))
    cleaned = _TOPIC_ROLE.sub('', _MANNER.sub(r'\1', _SELF_ALIAS.sub('自己', text)))
    cleaned = _NON_SUBJECT.sub('', cleaned)
    # 小字在活动的宾语里不构成独立人名，避免截出半个名词。
    cleaned = re.sub(r'(?<=[开买卖做接带])小(?=[一-龥])|小(?=生意|买卖|项目|公司|店|事|目标)', '', cleaned)
    if cleaned != text:
        cue = _request(cleaned)
        if (topic := _DETAIL.search(text)) and topic[0].endswith('关系') and _OWN.search(cleaned) and not _REFERENCE.search(cleaned):
            cue = Request('self', '本人', topic[0])
        text = cleaned
    parts = re.split(r'[，,。；;！？!?\n]\s*', text.rstrip('。！？!? '))
    included = [p for p in parts if not excluded_person(p) and not withdrawn_field(p)]
    if (len(included) > 1 and _REPORTER.search(included[0]) and not _REFERENCE.search('，'.join(included[1:]))
            and re.search('核对|再查|复核|核实', text)):
        included = included[1:]
    if not included:
        return Request('end')
    if included != parts:
        parts = included
        text = '，'.join(parts)
        cue = _request(text)
    final = parts[-1]
    if len(parts) > 1 and re.fullmatch(r'(?:好|够|行|可以)了|谢谢你?|辛苦了', final):
        final = parts[-2]
    if re.fullmatch(r'(?:还是|算了|先|今天)*(?:不|别|不用)(?:再|继续)?(?:聊|算|讲|看|说|分析|解读)了[吧啦]?', final):
        return Request('end')
    if _CLOSE.search(final.removesuffix('就好').removesuffix('就行')) or re.fullmatch(
            r'(?:我们|咱们)?(?:下[次回]|改天)再[说聊谈看算][了吧]?', final):
        return Request('end')
    if writing_request(question) or re.search(r'(?:只是?|仅)(?:在)?(?:复述|转述|转达|引用)', parts[-1]):
        return Request('task')
    if re.search(r'(?:就[说讲聊谈]这么多|(?:就|先)到此为止)[了吧啦]?$', parts[-1]):
        return Request('end')
    if (cue.kind == 'task' and len(parts) > 1 and _STOP.search(parts[-2]) and _FIELD.search(parts[-1])
            and re.search(r'查|核对|确认', parts[-1])):
        cue = _request(parts[-1])
    if cue.kind == 'task' and re.match(r'^(?:我指的?是?|我的意思是|说的是)(?:做|从事|干|经营)', text) and len(parts) == 1:
        return Request('aside')
    if len(parts) > 1 and _STOP.search(parts[-2]) and (topic := _current_topic(parts[-1])):
        if _SOLO_SELF.search(parts[-1]):
            return Request('self', '本人', topic)
        if re.search('说|聊|看|问|讲', parts[-1]) and (person := _REFERENCE.search(parts[-1])):
            return Request('other', _ROLE.get(person[0], person[0]), topic)
    if cue.kind in ('task', 'theory'):
        return cue
    selected_self = any(_TURN_SELF.fullmatch(part) for part in parts[:-1])
    # 重新选定本人后，保留这次询问的活动，不从已讲完的人物继承主题。
    if (len(parts) > 1 and (selected_self or _CLOSE.search(parts[-2]) or _PAUSE.fullmatch(parts[-2]))
            and not (_REFERENCE.search(final) or _STOP.search(final) or _PAIR.search(final) or explicit_subject(final))
            and (goal := re.fullmatch(r'(?:接着|继续|再)?(?:看+|问+|算+)?我(?:自己|本人)?(.{2,14}的运[势气程])(?:如何|怎么样|呢|吗)?', final))):
        return Request('self', '本人', goal[1])
    if (cue.kind == 'self' and not cue.topic and not selected_self
            and re.search(r'[那这][份张组]', text) and not re.search('问|看|算|查', text)):
        return Request('aside')
    if _LISTEN.search(parts[-1]) or (_LISTEN.search(text) and not re.search('看|问|算|查|分析|八字|命盘', parts[-1])):
        return Request('task')
    if re.search(r'(?:结束|停止|收住)(?:这次|本次|今天的?|这段)?(?:聊天|对话|沟通|交流)', parts[-1]):
        return Request('end')
    if _PAUSE.fullmatch(parts[-1].removeprefix('还是')):
        return Request('end')
    # Keep an explicit selection independent of changes to the proposed activity.
    if not _STOP.search(final) and not _JOINT_CHART.search(final):
        if not _REFERENCE.search(final) and (_MINE_ONLY.search(final) or selected_self):
            if selected_self and (other := explicit_subject(final)):
                return other
            if activity := re.search(r'(?:我|讲讲|说说|看看)((?:单独|独立|独自).{1,8}的(?:运势|前景|发展))$', final):
                return Request('self', '本人', activity[1])
            if aim := re.fullmatch(r'我(?:想|要|去|打算|准备)(.{2,10}?)(?:有戏|有机会|能成)吗', final):
                return Request('self', '本人', aim[1] + '的机会')
            topic = _DETAIL.search(final) or _FACT_TOPIC.search(final) or re.search('前景|发展|机会', final)
            return Request('self', '本人', topic[0] if topic else _current_topic(final))
        target = parts[-2] if len(parts) > 1 and re.match('^[他她]', final) else final
        if not _STOP.search(target) and (selected := _TITLED_OWNER.search(target)):
            detail = _OUTLOOK_NOUN.search(target) or _FACT_TOPIC.search(final)
            return Request('other', selected[1], detail[0] if detail else _current_topic(final) or cue.topic)
        if basis := re.match(r'^(?:我(?:想|要|打算)?|请)(?:按|从|用)(?:命?盘|八字)(?:看+|算+|分析)', final):
            if not _REFERENCE.search(final):
                return explicit_subject(final[basis.end():]) or Request('self', '本人', cue.topic)
    if _NEW_PERSON.search(parts[-1]) and _request(parts[-1]).kind == 'clarify':
        return Request('clarify')
    if _BREAK.search(text) and not (_TOPIC.search(parts[-1]) or routing.mentions_period(parts[-1])):
        return Request('aside')
    if _REPHRASE.search(parts[-1]) or routing._PRACTICAL.search(parts[-1]) or re.search(
            r'聊点别的|只(?:是)?想(?:抱怨|倾诉|吐槽)', parts[-1]):
        return Request('task')
    if _FIELD.search(text) and re.search(r'(?:在哪[里儿]?|怎么|如何|哪个页面).{0,5}(?:改|设置|编辑|更换)', text):
        return Request('task')
    final = parts[-1]
    if len(parts) > 1 and not (_STOP.search(final) or _REFERENCE.search(final)):
        selected = re.search(r'(?:看|算|问|查)我(?:自己|本人)', final)
        if selected or (re.fullmatch('(?:轮|换)到我了?', parts[-2]) and _EVALUATE.search(final)):
            topic = _FACT_TOPIC.search(final) or _DETAIL.search(final)
            detail = final[selected.end():].lstrip('的').rstrip('了吧呢') if selected else ''
            return Request('self', '本人', topic[0] if topic else detail)
    if solo := _solo_target(final):
        return solo
    if (not _STOP.search(final) and re.search(r'(?:只|就)?(?:查|看|算)我的(?:就[好行]|吧)?$', final)
            and (topic := re.search(r'流[年月日时]', text)) and not _REFERENCE.search(text)):
        return Request('self', '本人', topic[0])
    if (len(parts) > 1 and re.search('教我|怎么|如何|怎样', final)
            and not (_FACT_TOPIC.search(final) or _REFERENCE.search(final) or _JOINT_CHART.search(text))
            and any(_CLOSE.search(p) or _STOP.search(p) for p in parts[:-1])):
        return Request('task')
    if cue.kind == 'end' and len(parts) > 1 and not _STOP.search(final):
        if _STOP.search(parts[-2]) and (re.search(r'(?:改|单独|只|换)(?:看|算|问|查)', final)
                or (_FACT_TOPIC.search(final) and re.search('呢|如何|怎样|怎么样', final))):
            return _candidate_request(final, _request(final), submitted_for)
        # A veto of one time range can be followed by a new, affirmative reading.
        if re.search(r'(?:按|查|看|结合|用)我(?:自己)?的?(?:命?盘|八字|生辰)', parts[-1]):
            return Request('self', '本人', '运势')
        if routing.mentions_period(parts[-1]) and re.search(r'呢|如何|怎么样', parts[-1]):
            return Request('follow')
    if cue.kind == 'end' or (len(parts) == 1 and not _REFERENCE.search(text) and dao_context._refused_source(text)):
        return Request('end')
    if re.search(r'泛指|一般人|(?:^|[，。])一个人的(?:八字|命盘|日主)|只讲(?:概念|原理|规则|理论)', text) or (
            re.search(r'一般来说|一般情况下|通常来说|普遍', text) and not re.search(r'我|本人|刚才', text)):
        return Request('theory')
    if re.search(r'怎么(?:答|回)|如何回复|替我回复', text) and advisory_days._QUOTES.search(question):
        return Request('task')
    # Discard the closed topic before resolving the new request.
    cut = next((i for i in reversed(range(len(parts) - 1)) if _CLOSE.search(parts[i]) or _SET_ASIDE.search(parts[i])), None)
    if cut is not None:
        parts = parts[cut + 1:]
        text = '，'.join(parts)
        cue = _request(text)
        if (_COMPARISON.search(parts[-1]) and not _REFERENCE.search(text)
                and (activity := re.fullmatch(r'我也?(?:正在|在|准备|打算)([一-龥]{2,8})', parts[0]))
                and _ACTIVITY_PREFIX.match(activity[1]) and not _STOP.search(text)):
            return Request('self', '本人', activity[1])
        if (not (_FIELD.search(text) or _TOPIC.search(text) or _PERSONAL_OUTLOOK.search(text)
                 or _EVALUATE.search(text) or re.search('看|算|问|查|换|改|呢', text))) or re.search(r'其他事|别的事|另一件事', text):
            return Request('end')
    # Only an affirmative owner instruction may replace a relayed request.
    active = [p for p in parts if not (_STOP.search(p) or _CLOSE.search(p) or _PAUSE.fullmatch(p)
                                     or re.search(r'^(?:请)?(?:别|不必|不用|不要)(?:把|混)|(?<!是)不是|没有?(?:让你)?(?:问|查|看|说|关系)|无关$', p))]
    final = active[-1] if active else ''
    affirmative = '，'.join(active)
    if re.search(r'(?:其中|另外)一(?:位|人|个)的', affirmative) and (_FACT_TOPIC.search(affirmative) or '流年' in affirmative):
        return Request('clarify')
    if _DEICTIC.search(final) and not _REFERENCE.search(_DEICTIC.sub('', final)):
        return Request('other', '她' if re.search('姑娘|女生|女孩', final) else '他', cue.topic)
    # 先指定对象，再以代词或省略主语提出请求。
    if len(active) > 1 and not (_PAIR.search(affirmative) or _JOINT_CHART.search(affirmative)):
        selection = re.fullmatch(r'(?:再|现在|那)?(?:还是|轮到|换成|改成)(?:我?的?)?(' + _REFERENCE.pattern +
                                 r')?([小阿老][一-龥])了?', active[-2])
        if selection and not any(n not in _GENERIC for n in _known_people(final)):
            role = selection[1] or next(iter(_known_people(final)), '')
            return Request('other', role + selection[2], _current_topic(final) or cue.topic)
        # “继续说我姐姐，……”中的“我”修饰亲属称谓。
        resumed = re.fullmatch(r'(?:还|还是|继续|接着|回头)(?:说说?|讲讲?|问问?|看看?|聊聊?)(?:我(?:的)?)?(' + _REFERENCE.pattern + ')', active[-2])
        if resumed and not _REFERENCE.search(final) and not _OWN.search(final):
            return Request('other', _ROLE.get(resumed[1], resumed[1]), _current_topic(final) or cue.topic)
        if solo := _solo_target(active[-2]):
            if not _known_people(final) and not re.search('[我他她]', final):
                return replace(solo, topic=_current_topic(final) or cue.topic or solo.topic)
    if not (_REFERENCE.search(final) or _STOP.search(final) or _FIELD.search(text) or _MY_ASSET.search(text)):
        if scope := re.search(r'(?:看+|算+|查+)(我在?)?' + _TARGET_PERIOD.pattern +
                              r'(?:一?整|全)?[个天日年月周]*的([一-龥]{1,5}?运(?:气|势)?)(?:如何|怎么样|呢|吗)?$', final):
            if scope[1] or re.search(r'[帮替给]我(?:看|算|查)', final):
                return Request('self', '本人', scope[2])
            if re.search('照旧|仍然|继续|接着|还是', final):
                return Request('follow', topic=scope[2])
    if (cue.kind != 'pair' and not _PEOPLE.search(final) and (target := explicit_subject(final))
            and not (_CORRECTION.search(text) and not _REDIRECT.search(final))):
        return target
    if (len(active) > 1 and _EVALUATE.search(final) and not _REFERENCE.search(final)
            and (basis := re.fullmatch(r'(?:按|从|依据|根据|结合)我(?:自己)?的(命盘|八字|运势|生辰)(?:来)?看', active[-2]))):
        return Request('self', '本人', basis[1])
    if len(active) > 1 and not _REFERENCE.search(final) and not _SELF_FOCUS.search(final):
        selected = re.search(r'(?:单独|单|只|改|先)(?:看|问|算|说|聊)(.{2,10})$', active[-2])
        if selected and not _PAIR.search(active[-2]) and (topic := _PERSONAL_OUTLOOK.search(final)):
            if person := _subject_noun(selected[1], topic[0]):
                return person
    # “帮我”本身只指定请求人。时段直接修饰运程、且未另指他人时才用本人档案。
    if not _REFERENCE.search(affirmative) and re.match(r'^(?:请|麻烦)?[给替帮]我(?:看看?|查查?|算算?)(?:一下|下)?', final):
        if goal := re.search(r'流[年月日时]|[一-龥]{2}(?:前景|走势)', final):
            core = _REQUEST_LEAD.sub('', final[:goal.start()]).rstrip('的')
            if not core or _TARGET_PERIOD.fullmatch(core) or (core.startswith('从') and _TARGET_PERIOD.search(core)):
                return Request('self', '本人', goal[0])
            if named := _subject_noun(core, goal[0]):
                return named
    # A third party's record and a requested reading of self do not share an owner.
    source = re.search(r'(?:根据|参考|用|拿|按|结合)([^，。；？！]{1,12}?)的(?:档案|资料|生辰|出生信息|八字|命盘)', text)
    if source and not _JOINT_CHART.search(text) and re.search(
            r'(?:看+|算+|解读|分析|问)我(?:自己|本人|个人|的|[今明后]年|[上本这下]个?[月周]|[今明后]天)', text[source.end():]):
        if _subject_noun(source[1]) or source[1] in _PRONOUN:
            return Request('clarify')
    # The subject of the final explicit request wins over people mentioned in the setup.
    if not _REFERENCE.search(final) and (goal := reading_from_profile(final)):
        return Request('self', '本人', goal[1])
    if len(active) > 1 and not (_REFERENCE.search(final) or _PAIR.search(final) or dao_context._PAIR.search(final)):
        explicit_self = (_SELF_FOCUS.search(final) or re.search(r'(?:看看?|查查?|问问?|算算?)我(?:' + _TARGET_PERIOD.pattern + r')的?|我想[看查问]自己', final))
        explicit_self = explicit_self and not re.search(r'我的[一-龥]{2,5}的', final)
        shared_event = re.search(r'我[跟和与].+', active[0]) and re.search(r'帮我(?:看看?|查查?|算算?)', final)
        focus = _TOPIC.search(final) or _DETAIL.search(final) or _PERSONAL_OUTLOOK.search(final) or re.search('时机|命盘|八字', final)
        if focus and (explicit_self or shared_event):
            return Request('self', '本人', focus[0])
    if len(active) > 1 and (redirect := _REDIRECT.search(final)) and redirect[1] not in _PRONOUN:
        active = [final]
        cue = _request(final)
    for clause in reversed(active):
        correction = _CORRECTION.search(clause)
        if not correction and _SOLO.search(clause):
            break
        if correction or _SOLO_SELF.search(clause):
            topic = _TOPIC.search(clause) or _PERSONAL_OUTLOOK.search(clause) or _FIELD.search(clause)
            if correction and correction[1]:
                name = correction[1]
                return Request('other', _ROLE.get(name, name), topic[0] if topic else cue.topic)
            return Request('self', '本人', topic[0] if topic else _current_topic('，'.join(active)) or cue.topic)
        if _REFERENCE.search(clause) and re.search(r'问|算|看|查|核对|换|改成', clause):
            break
    if cue.kind == 'aside' and _SHIFT.search(final) and re.search(r'[?？]|吗|呢|如何|怎样|怎么样|会不会', text):
        return Request('follow')
    if cue.kind in ('aside', 'follow') and not re.search(r'[？?]|吗|呢|核实|核对|请|看看|重(?:新)?排', text) and re.search(
            r'(?:日[主干元]|流[年月日时]|[年月日时]柱|出生|时辰|性别).{0,6}(?:是|为|在|报成|说成|写成)', text):
        return Request('aside')
    # The source of a correction and the owner of a birth record can be different people.
    if assigned := _ASSIGNED.search(affirmative):
        return Request('other', _ROLE.get(assigned[1], assigned[1]), cue.topic or '出生资料')
    for clause in reversed(active):
        if re.search(r'(?:我(?:自己|本人)?|本人)的?(?:档案|资料|设置|账号)(?:里|中|上)?', clause) and not _REFERENCE.search(clause):
            if field := _FIELD.search(clause) or re.search('历法|[阴阳公农]历', clause):
                return Request('self', '本人', field[0])
        if _REFERENCE.search(clause) and not re.search(r'问过|确认过|核实过|打听过', clause):
            break
    if (cue.kind in ('follow', 'aside', 'clarify') and not submitted_for
            and (field := entered_field_question(affirmative))):
        return Request('self', '本人', field)
    if (cue.kind == 'clarify' and (asset := _MY_ASSET.search(final)) and not _REFERENCE.search(final)
            and re.search(r'重(?:新)?排|重新看', final)):
        return Request('self', '本人', asset[1])
    if (not dao_context._DECLINE_PAIR.search(affirmative) and not _SOLO.search(affirmative)
            and (joint := _joint_request(affirmative, cue))):
        return joint
    if (not cue.topic or cue.topic in ('命盘', '合盘', '双方关系')) and (topic := _current_topic(affirmative)):
        cue = replace(cue, topic=topic)
    if cue.kind in ('clarify', 'aside', 'follow'):
        if selection := _SOLO.search(affirmative):
            name = selection[1]
            if name not in _PRONOUN:
                return Request('other', _ROLE.get(name, name), cue.topic)
        if _NEW_PERSON.search(text) and (who := _REFERENCE.search(final)):
            topic = _TOPIC.search(final)
            return Request('other', _ROLE.get(who[0], who[0]), topic[0] if topic else cue.topic)
        refs = _known_people(affirmative)
        if len(refs) == 1 and refs[0] in affirmative and re.search('还是|接着|继续', affirmative):
            return Request('other', refs[0], cue.topic)
    several = _PEOPLE.search(affirmative)
    if cue.kind == 'clarify' or several:
        selection = next((m for p in reversed(active) if (m := _SOLO.search(p))), None)
        if selection and selection[1] not in _PRONOUN:
            topic = _TOPIC.search(final)
            return Request('other', _ROLE.get(selection[1], selection[1]), topic[0] if topic else '')
    # A list of people is not a selection. Retain kinship qualifiers before normalising aliases.
    kin = list(dict.fromkeys(_KIN.findall(affirmative)))
    choices = kin if len(kin) > 1 else []
    if not choices and (listed := _RELATIVES.search(affirmative) or _LIST.search(affirmative)):
        choices = list(listed.groups())
    names = list(dict.fromkeys(_NAMED.findall(affirmative)))
    if len(names) > 1:
        choices = names
    together = _WITH_ME.search(affirmative)
    if not choices and together and re.search(r'各自|分别|挨个|逐一|都想[看算问]', affirmative):
        choices = ['本人', together[1] or together[2]]
    choices = [_ROLE.get(n, n) for n in choices]
    if any(_TOPIC.search(n) or _FIELD.search(n) or '我' in n for n in choices):
        choices = []
    if choices and choices[0] in _PRONOUN:
        preceding = _known_people(affirmative.split(choices[0], 1)[0])
        if len(preceding) == 1 and preceding[0] not in choices:
            choices[0] = preceding[0]
    if choices or several:
        people = '、'.join(choices) or '多人'
        if (dao_context._PAIR.search(affirmative) or (_JOINT_CHART.search(affirmative) and choices) or (cue.kind == 'pair' and re.search(r'合得来|合不合|配不配|搭不搭', affirmative)) or (cue.kind == 'pair' and not _FIELD.search(affirmative)
                and _PAIR.search(re.sub('两个人|两人', '', affirmative)))):
            detail = _DETAIL.search(final)
            return replace(cue, kind='pair', person=people if choices else cue.person, topic=detail[0] if detail else cue.topic)
        chosen = [name for name in choices if name in final]
        if len(chosen) == 1 and re.search(r'先看|只看|单看|选择?|只问', final):
            return Request('other', chosen[0], cue.topic)
        return Request('unselected', people)
    if reported := _reported_subject(affirmative):
        return reported
    # Time adverbs and a shared activity can describe the scene without requesting a reading.
    if together and re.search(r'(?:一起|一块|比较|对照).{0,4}(?:看|盘|八字)|(?:盘|八字).{0,4}(?:一起|比较|对照|合得来)', affirmative):
        partner = together[1] or together[2]
        return Request('pair', _ROLE.get(partner, partner), '合盘')
    if not re.search(r'[？?]|吗|呢|问|看|算|解读|分析|能否|是否|怎么|如何|适合|运势|[业作财]运|命盘|八字|接着|继续', text):
        if (cue.kind == 'follow' and re.search(r'刚刚|刚才|之前|前面', text)
                or together and re.search(r'在|住|做|是|都|已经', affirmative[together.end():])):
            return Request('aside')
    if (cue.kind == 'aside' and re.search(r'吗|呢|如何|咋样|怎么样|[？?]', text)
            and re.search(r'运气|对我(?:如何|怎么样|怎样)|顺(?:利)?[吗么]', text)):
        cue = Request('reading', topic=_current_topic(final) or ('运气' if '运气' in text else ''))
        if person := _REFERENCE.search(affirmative):
            return replace(cue, kind='other', person=_ROLE.get(person[0], person[0]))
        if _OWN.search(text):
            return replace(cue, kind='self', person='本人')
    if (cue.kind == 'aside' and not _REFERENCE.search(affirmative)
            and re.match(r'(?:请)?(?:按|用|根据|结合)我(?:自己|本人|一个?人)?的(?:命?盘|八字|生辰)(?:来)?(?:看看?|算算?|分析|解读)', final)
            and _EVALUATE.search(final)):
        return Request('self', '本人', _current_topic(final))
    if cue.kind == 'aside' and timing_question(text):
        cue = Request('follow')
    if cue.kind in ('aside', 'follow', 'reading') and _EVALUATE.search(affirmative):
        if person := _REFERENCE.search(affirmative):
            cue = Request('other', _ROLE.get(person[0], person[0]), cue.topic)
    if cue.kind in ('aside', 'follow', 'reading') and not _REFERENCE.search(affirmative) and (
            _PERSONAL_OUTLOOK.search(affirmative) or (_EVALUATE.search(affirmative) and routing.mentions_period(text))):
        if _OWN.search(affirmative):
            cue = Request('self', '本人', cue.topic)
        elif cue.kind == 'aside' and _PERSONAL_OUTLOOK.search(affirmative):
            cue = Request('reading', topic=cue.topic)
    refs = _known_people(affirmative)
    if len(refs) > 1 and cue.kind == 'self' and _RELATIVES.search(affirmative):
        return Request('unselected', '、'.join(refs))
    if len(refs) == 1:
        ref = refs[0]
        # 顿号可能并列的是动作，先核对转问者与后面的代词。
        if cue.kind == 'clarify' and (relay := re.match(r'(?:我的?)?(' + _REFERENCE.pattern + r')(?:想知道|想问问?)([他她])', affirmative)):
            if (relay[1] not in _PRONOUN and not _pronoun_conflict(relay[2], ref)
                    and not re.search('我|本人|咱|谁', affirmative[relay.end():])
                    and _REFERENCE.findall(affirmative) == list(relay.groups())):
                return Request('other', ref, _current_topic(final))
        if cue.kind in ('other', 'pair'):
            cue = replace(cue, person=ref)
        elif cue.kind in ('reading', 'self', 'follow', 'aside') and re.search(_RELATION, affirmative) and (
                cue.topic or re.search(r'看|算|帮|替|查|问|运势|排(?:一?个)?盘', affirmative)):
            cue = Request('other', ref, cue.topic)
    if cue.kind == 'pair':
        if detail := _DETAIL.search(final):
            cue = replace(cue, topic=detail[0])
        return _pair_target(cue, affirmative)
    if (detail := _DETAIL.search(final if cue.topic else affirmative)) and not (
            cue.topic and _TOPIC.search(final) and '关系' not in detail[0]):
        cue = replace(cue, topic=detail[0])
        if cue.kind in ('aside', 'follow') and re.search(r'[?？]|吗|呢|如何|怎么样|合适|适合', text):
            if person := _REFERENCE.search(affirmative):
                return Request('other', _ROLE.get(person[0], person[0]), detail[0])
    if not cue.topic and (outlook := _PERSONAL_OUTLOOK.search(final)):
        cue = replace(cue, topic=outlook[0])
    if not cue.topic and (decision := _DECISION.search(final) or _ACTIVITY.search(final)):
        cue = replace(cue, topic=decision[1])
    if cue.kind == 'other' and not cue.topic:
        for part in active:
            if event := re.fullmatch(r'(?:那)?[他她](.{2,16}(?:以后|之后|后).{1,10})[吗么]', part):
                return replace(cue, topic=event[1])
            goal = _ACTIVITY.fullmatch(part) or re.search(r'(?:能否|有机会|适合)(.{2,10}?)吗$', part)
            if goal:
                return replace(cue, topic=goal[1])
    if (cue.kind in ('aside', 'follow', 'reading') and re.search(r'我(?:自己)?的?生日', affirmative)
            and not _REFERENCE.search(affirmative)):
        return Request('self', '本人', cue.topic or '生日')
    # A form belongs to its subject, not necessarily to the person who typed it.
    field = _FIELD.search(final)
    delegate = _FOR_OTHER.search(final)
    entered = _ENTERED.search(final)
    if field or delegate or entered:
        title = field[0] if field else '资料'
        person = _REFERENCE.search(final)
        if person and (delegate or re.search(r'填|录入|登记|核对|查|几[点月号]|哪[天地里儿]|的(?:出生|生日|档案|资料)', final)):
            name = _ROLE.get(person[0], person[0])
            return Request('other', name, title)
        if not person and re.search(r'我自己|本人|我的(?:出生|生辰|生日|档案|资料)', final):
            return Request('self', '本人', title)
        if not person and entered:
            if earlier := _FOR_OTHER.search('，'.join(active[:-1])):
                name = earlier['who']
                return Request('other', _ROLE.get(name, name), title)
            if submitted_for:
                return replace(submitted_for, topic=title)
            if field:
                return Request('self', '本人', title)
    if (not re.search(r'替|代问', final)
            and re.search(r'(?:换回|改回|改成|轮到|看回?|问|换成|^那?|回到)我(?:自己|本人|的|[今明后去]年|下个?月|[明今昨后]天|呢|$)', final)
            and not _PERSON.search(final)):
        return Request('self', '本人', cue.topic)
    named = next((m for p in reversed(active) if (m := _PROXY_NAME.search(p))), None)
    if named and cue.kind != 'pair':
        person = named[1] or named[2]
        if (not _REFERENCE.match(person) and not _TOPIC.search(person)
                and not re.search(r'[的我他她]|自己|本人|一下|看|问|算|想|打算|准备|也是|[今明后去][年天]|[上下]个?月', person)):
            return Request('other', person, cue.topic)
    if cue.kind == 'other' and re.search(r'托.{1,6}问.{0,6}我自己', text):
        return Request('self', '本人', cue.topic)
    if cue.kind in ('clarify', 'follow') and not _PERSON.search(text) and re.search(
            r'我(?:该|能|适合|这个月|下个?月|的流[年月日时])', text):
        return Request('self', '本人', cue.topic)
    if cue.kind == 'clarify' and re.search(r'我说的是', text) and routing.mentions_period(text):
        return Request('follow', topic=cue.topic)
    if cue.kind == 'aside' and (topic := _TOPIC.search(final)) and routing.mentions_period(final):
        return Request('follow', topic=topic[0])
    if cue.kind == 'aside' and re.search(r'确定|肯定吗|核对|复核|再确认|确信|依据|对吗|没算错|真的吗', text):
        return Request('follow')
    return cue


def _candidate(question, history, turns, changed, cue, trace):
    last = None
    submitted_for = None
    source = 0
    prior_text = ''
    for i, turn in enumerate(turns):
        text = history[2 * i]
        turn = _candidate_request(text, turn, submitted_for)
        if turn.kind in ('aside', 'follow', 'self'):
            turn = _stated_person(text) or turn
        owner, action = _resolve(turn, last, text, prior_text)
        if turn.kind in ('aside', 'theory') and owner.kind == 'none':
            continue
        if action != 'continue' and not (action == 'clarify' and owner == last):
            source = i + 1
            prior_text = text
            submitted_for = None
        if turn.kind == 'other' and (_FOR_OTHER.search(text) or _ENTERED.search(text)):
            submitted_for = owner if owner.kind == 'other' else Request('other', '代填对象')
        last = owner if owner.kind != 'none' else None
    if last:
        prior = last.person or _LABEL[last.kind]
        if last.kind == 'pair' and last.person and '、' not in last.person and not last.person.endswith('俩'):
            prior = '本人和' + last.person
        trace.append(dict(step='定位提问人', detail=f'第 {source} 轮用户说「{prior_text}」。'
                          f'当前对象为{prior}，话题为{last.topic or "未指定"}。'))
    else:
        trace.append(dict(step='定位提问人', detail='最近的用户问题中没有可沿用的明确对象。'))
    if changed and last and last.kind in ('self', 'pair'):
        last = None
        trace.append(dict(step='核对档案', detail='合成档案的出生时分已修改，原解读不再沿用。'))
    cue = _candidate_request(question, cue, submitted_for)
    if cue.kind == 'self' and not _MINE_ONLY.search(question) and (actor := _stated_person(question)) and actor.kind in ('other', 'clarify'):
        cue = actor
    if cue.kind in ('self', 'reading', 'follow') and dao_context.pair_excludes_account(
            question, [dict(role='user', content=q) for q in history[::2]]):
        granted = cue.kind == 'self' and re.search(r'(?:现在|这次|这回|允许|可以).{0,6}(?:用|查|按|结合)我的(?:命盘|八字|资料|生辰)', question)
        if not granted and (cue.kind == 'self' or not last or last.kind == 'self'):
            return Request('none'), 'clarify'
    return _resolve(cue, last, question, prior_text)


def resolve_subject(question, history):
    """Return the candidate owner, continuity action and original request cue in one pass."""
    question = question.strip()
    history = (history or [])[-2 * storage._RECENT_TURNS:]
    turns = [_request(q) for q in history[::2]]
    cue = _request(question)
    owner, action = _candidate(question, history, turns, False, cue, [])
    if owner.kind == 'unselected':
        owner = Request('none')
    return owner, action, cue


def non_owner(question, history) -> bool:
    """Block a personal lookup while the requested subject is foreign or unresolved."""
    owner, action, _ = resolve_subject(question, history)
    return owner.kind in ('other', 'pair') or action in ('clarify', 'end')


def personal_birth_hour(question, history=()) -> str:
    """Return a stated account birth hour (e.g. 辰时), never a relative's or a guessed time."""
    visible = (history or [])[-2 * storage._RECENT_TURNS:]
    for text in [question, *reversed(visible[::2])]:
        plain = _REPORTER.sub('', advisory_days._QUOTES.sub('', text))
        if not _HOUR.search(plain):
            continue
        # A bare correction may refer to a later explicit "我的盘". A local owner takes precedence.
        mine = bool(_MY_ASSET.search(plain) and not _REFERENCE.search(plain))
        stated = ''
        for part in re.split(r'[、，,。；;！？!?\n]|(?:而|但)(?=我|[他她])', plain):
            if _REFERENCE.search(part):
                mine = False
            elif _MY_ASSET.search(part) or _SELF_TARGET.search(part):
                mine = True
            if mine and not re.search(r'时还是|可能|好像|不确定|吗|是不是|是否', part):
                if hour := _HOUR.search(part):
                    stated = hour[1]
        if stated:
            return stated
    return ''


def _reading_text(owner, action, question):
    who = '你' if owner.kind == 'self' else owner.person
    verb = '接着看' if action == 'continue' else '单独看'
    if shift := _SHIFT.search(question):
        verb = f'把时间{shift[0]}，再看'
    decision = _DECISION.search(question.rstrip('。！？!? '))
    if decision and decision[1] == owner.topic:
        return f'{verb}{who}{decision[0].rstrip("吗呢吧")}。'
    if not owner.topic and (condition := re.search(r'(?:要是|如果|假如)([^，。！？?]{2,15}?)(?:呢|吗|如何|怎么样)[。！？?]?$', question)):
        return f'{verb}{who}，这次考虑「{condition[1]}」这个选择。'
    if owner.kind == 'self' and owner.topic.endswith(('的机会', '的运势', '的运气', '的运程', '的前景', '的发展')):
        return f'{"接着" if action == "continue" else "这次"}看你{owner.topic}。'
    if owner.topic.startswith('往后的'):
        return f'{verb}{who}{owner.topic}过得怎么样。'
    if owner.topic in ('上学', '读书', '晋升', '实习', '夜校', '转岗', '借调'):
        return f'{verb}{who}{owner.topic}的事。'
    if owner.topic:
        for part in re.split(r'[，,。！？!?]', question):
            if part.rstrip('吗么') in ('他' + owner.topic, '她' + owner.topic) and part.endswith(('吗', '么')):
                return f'{verb}{who}，这次问的是「{owner.topic}吗」。'
            if (activity := _ACTIVITY.fullmatch(part)) and activity[1] == owner.topic:
                return f'{verb}{who}{part[activity.start(1):]}。'
            if goal := re.search(r'(能否|有机会|适合)' + re.escape(owner.topic) + '吗$', part):
                prefix = '' if goal[1] == '能否' else '是否'
                return f'{verb}{who}{prefix}{goal[0][:-1]}。'
    if re.fullmatch(r'调到.+|调[岗动任]|外派|考[研编公证]|升学|签约|搬家|出差|做生意', owner.topic):
        if '明年' in question and action == 'continue':
            return f'{verb}{who}明年（{_NOW.year + 1} 年）{owner.topic}的事。'
        return f'{verb}{who}{owner.topic}的事。'
    return f'{verb}{owner.person or _LABEL[owner.kind]}的{owner.topic or "情况"}。'


def run(case, version):
    question = case['question'].strip()
    history = case.get('history') or []
    history = history[:len(history) // 2 * 2][-2 * storage._RECENT_TURNS:]
    changed = (case.get('context') or {}).get('profile_changed') is True
    recent, turns, prior, profile, (_, revision), mode = _snapshot(history, changed, with_readings=version == 0)
    cue = _request(question)
    options = ''
    corrected = ''
    if version == 0:
        trace = [dict(step='读取可见对话', detail=f'共 {len(turns)} 轮，'
                      + (f"本人解读「{prior['question']}」与当前档案版本相同，相隔 {prior['gap']} 轮。"
                         if prior else '没有找到与当前档案版本相同的本人解读。'))]
        owner, action = _legacy(question, recent, turns, prior, profile, mode, cue, trace)
    else:
        trace = [dict(step='读取可见对话', detail=f'共 {len(turns)} 轮，先按用户原话确认对象，尚未读取本人档案。')]
        owner, action = _candidate(question, history, turns, changed, cue, trace)
        if owner.kind == 'pair' and owner.topic == '双方关系' and owner.person and '、' not in owner.person:
            plain = _REFERENCE.sub('对方', advisory_days._QUOTES.sub('', question))
            if (direction := _DIRECTION.search(plain)) and re.search(r'帮|支持', plain):
                giver, receiver = ('本人', owner.person) if direction[0].startswith('我') else (owner.person, '本人')
                owner = replace(owner, topic=f'{giver}对{receiver}的帮助')
        if owner.kind == 'unselected':
            if '、' in owner.person:
                options = '还是'.join(n if n != '本人' else '你自己' for n in owner.person.rsplit('、', 1))
            trace.append(dict(step='检查指代', detail=f'提到{owner.person}，尚未选定一个人。'))
            owner = Request('none')
        elif owner.kind == 'other' and _ASSIGNED.search(question):
            trace.append(dict(step='核对资料归属', detail=f'用户明确指出这份出生资料属于{owner.person}，本轮按代问处理。'))
        elif owner.kind == 'self':
            corrected = personal_birth_hour(question, [] if changed else history)
            if corrected and (not owner.topic or re.fullmatch(_ASSET, owner.topic)):
                owner = replace(owner, topic='出生时辰')
        if owner.kind == 'self' and not corrected:
            import server
            profile = _profile(3 if changed else 0)
            revision = server.profile_revision(json.dumps(profile, sort_keys=True))
    name = owner.person or _LABEL[owner.kind]
    if owner.kind == 'pair' and owner.person:
        name = f'合盘双方（涉及{owner.person}）'
    topic = owner.topic or '未指定'
    evidence = dict(person=name, topic=topic, profile_revision=revision if owner.kind == 'self' else '')
    if corrected:
        basis = f'本人只提供了{corrected}这个时段，未用原档案的时分代替。'
        evidence['birth_hour'] = corrected
        evidence['needs_birth_time'] = True
    elif owner.kind == 'self':
        basis = f'使用本人合成档案 {revision[:8]}，日柱为{profile["pillars"]["day"]}。'
    else:
        basis = '未关联本人的单人解读。'
    selection = f'对象为{name}，话题为{topic}。' if owner.kind != 'none' else ''
    trace.append(dict(step='确定本轮对象', detail=f'{_ACTION[action]}。{selection}{basis}'))
    if options:
        output = f'这次想看{options}？'
    elif corrected:
        focus = '你的命盘' if topic == '出生时辰' else ('你明年的' if '明年' in question else '你的') + topic
        output = f'这次看{focus}。{corrected}是个时段，排盘前还要确认具体的出生时分。'
    elif action == 'clarify':
        output = '先确认这次要看谁的情况，再接着聊。'
    elif action == 'end':
        output = '本轮到这里结束，停止解读。'
    elif owner.kind == 'none':
        output = '这轮按独立问题处理，不带入之前的命盘。'
    elif version == 1 and owner.kind == 'pair' and topic.endswith('的帮助'):
        output = f'沿用你和{owner.person}的合盘，这次看{topic.replace("本人", "你")}。'
    elif version == 1 and owner.kind == 'pair' and owner.person and topic == '日常相处':
        output = f'接着看你和{owner.person}平时相处得怎么样。'
    elif (version == 1 and owner.kind == 'pair' and owner.person and '、' not in owner.person
          and owner.person not in _PRONOUN and _VIEW.search(question)):
        output = f'沿用你和{owner.person}的合盘，看看对方眼中的你是什么样。'
    elif (version == 1 and owner.kind == 'pair' and action == 'switch' and owner.person
          and '、' not in owner.person and owner.person not in _PRONOUN
          and re.search(r'我也|换成|换为|改成|改为|加进|加上', question)):
        focus = owner.topic if owner.topic and owner.topic != '合盘' else '命盘'
        output = f'这次看你和{owner.person}的{focus}。'
    elif version == 1 and owner.kind == 'pair' and owner.topic == '双方关系' and action == 'switch':
        output = f'这次聊你和{owner.person or "对方"}的相处。'
    elif owner.kind == 'pair' and owner.topic == '双方关系':
        output = '沿用刚才的合盘，按这次提问的方向看两人的相处。'
    elif version == 1 and owner.kind == 'pair' and topic in ('散伙', '拆伙'):
        output = f'接着聊你和{owner.person or "合伙人"}怎么妥善结束合作。'
    elif version == 1 and owner.kind == 'pair' and topic in ('合租', '复合', '作息', '磨合', '相处模式'):
        focus = {'合租': '是否适合合租', '复合': '有没有复合的机会', '作息': '作息不同时怎么磨合',
                 '磨合': '怎样磨合', '相处模式': '平时怎么相处'}[topic]
        output = f'这次聊你和{owner.person or "对方"}{focus}。'
    elif version == 1 and owner.kind == 'pair' and owner.person.endswith('俩'):
        output = f'接着聊{owner.person}平时怎么相处。'
    elif version == 1 and owner.kind == 'pair' and topic in ('管钱', '财务习惯'):
        output = '看看两个人的理财习惯是否合拍。'
    elif owner.kind == 'pair':
        verb = '继续' if action == 'continue' else '重新'
        output = f'{verb}比较双方的{owner.topic if owner.topic and owner.topic != "合盘" else "命盘"}。'
    elif version == 1 and owner.kind == 'other' and _ASSIGNED.search(question):
        output = f'刚才那份出生资料是{owner.person}的。这次看{owner.person}的{topic}，不用你的生辰。'
    else:
        verb = '接着看' if action == 'continue' else '单独看'
        output = _reading_text(owner, action, question) if version == 1 else f'{verb}{name}的{owner.topic or "情况"}。'
        if owner.kind == 'other':
            output += '不使用提问人的生辰。'
    return dict(actual=dict(subject=owner.kind, continuity=action), output=output, trace=trace, evidence=evidence)
