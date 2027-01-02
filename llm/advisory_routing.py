"""Select the conversational intent without writing messages or generating a reply."""
import re
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

import feng_shui
import chart_questions
import light_dialogue
import advisory_days
import reading_context
import shape_knowledge
from advisory_prompts import GREETING, ROUTING
from advisory_context import (
    _ALL_DAY, _BY_MONTH, _CURRENT, _DATE, _FOLLOW, _MONTH_WORD, _NARRATIVE_PERIODS, _OUTLOOK as _CALENDAR_OUTLOOK,
    _NATAL, _OTHER_TIME, _TODAY, _WHICH_YEAR, _YEAR_WORD, adjacent_month, instant, observation_zone, period_text,
)

_ACK = re.compile(r'(?:嗯[，, ]*)?(?:我)?(?:刚刚?|已经|早就)?(?:把)?(?:生辰资料|出生资料|资料|信息|生辰|档案)?(?:都|也)?(?:填写|填|补填|补充|补|保存)(?:(?:完|好|过)了?|了)(?:呀|啊|哦)?[。！!～~\s]*')
_BIRTH_REQUEST = re.compile(r'(?:填(?:写|入|上|好)?|补(?:全|充|齐|填)|完善|提供|还没(?:有)?保存|未(?:填|保存)|缺少).{0,20}(?:生辰|出生|时辰)|(?:生辰|出生.{0,4}|时辰).{0,16}(?:未填|没填|缺失|补充|填写|补全)')
_PERSONAL_RESULT = re.compile(r'喜用(?:神)?|用神|喜神|喜[哪什]么|喜哪个五行|(?:该|需要|应该)补(?:哪|什)么?五行')
_EXPLANATORY = re.compile(r'何为|什么是|什么叫|是什么概念|一般而言|为什么|为何|原因|怎么用|怎样用|如何运用|工作|职业|穿搭|颜色|取名|原理|是什么意思|怎么理解|如何判断|怎么判断|如何选|算准|该怎么|有何|影响|适合|关系|建议|怎样运用|怎么运用|如何使用|感情|婚姻|健康|穿什么|举例')
_SCOPES = {'natal','current','today','full_day','other_time','compare'}
_GX_DETAIL = re.compile(r'单动作|动作榜|五行方向|方向榜|双榜|两(?:个|张|份)?榜|排名|排行|排第|首位|第[一二三四五六七八九十0-9]+[名位]|尊神|佐神|尊佐|增益|净效用|delta[_ ]?J', re.I)
_GX_BASIS = re.compile(r'经典|典籍|出处|依据|取法|原文|哪[本部章]|尊神|佐神|尊佐')
_GX_ACTIONS = re.compile(r'动作|明干|藏干')
_GX_DIRECTIONS = re.compile(r'方向|五行组合|联合试算')
_GX_SCORE = re.compile(r'分数|得分|评分|增益|净效用|数值|多少分|delta[_ ]?J', re.I)
_GX_LEADER = re.compile(r'第一|第1(?!\d)|首位|榜首')
# The fast path accepts only an entire, unambiguous result question. Time
# phrases are stripped for recognition only; reading_scope gets the original.
_DIRECT_RESULT = re.compile(
    r'(?:请问|我想看看|我想看|我想问问|我想知道|想知道|想看看)?(?:我|的|和|与)*'
    r'(?:' + _PERSONAL_RESULT.pattern + r')(?:是什么|是哪些|是哪个|一样吗|呢|吗)?'
)


def direct_reading_question(question):
    text = question.strip().rstrip('。？?！!').strip()
    core = text
    for time_expression in (_DATE, _OTHER_TIME, _ALL_DAY, _TODAY, _NATAL, _CURRENT):
        core = time_expression.sub('', core)
    return ('我' in text or core != text) and _DIRECT_RESULT.fullmatch(core) is not None


def ranking_request(question):
    """Limit the ranking evidence made available to an already routed personal question."""
    if _GX_BASIS.search(question) or not (_GX_DETAIL.search(question) or _GX_SCORE.search(question)):
        return None
    actions, directions = _GX_ACTIONS.search(question), _GX_DIRECTIONS.search(question)
    both = not (actions or directions) or re.search(r'双榜|两(?:张|个|份)?榜',question)
    boards = tuple(key for key,asked in (('actions',actions),('directions',directions)) if both or asked)
    # Keep the full returned board for comparisons to other ranks or explanations.
    first_only = (_GX_LEADER.search(question) and not _EXPLANATORY.search(question)
                  and not re.search(r'第[二三四五六七八九十2-9]|前[两一二三四五六七八九十0-9]|其[余他]|全部|完整|所有|分别的名次',question))
    return boards, bool(first_only), bool(_GX_SCORE.search(question))


def reading_scope(question, proposed, context, now):
    """Choose a time range only for a request for a personal reading."""
    if proposed == 'none' or _EXPLANATORY.search(question) or _GX_DETAIL.search(question) or (proposed not in _SCOPES and not _PERSONAL_RESULT.search(question)):
        return None
    return reading_period(question,proposed,context,now) or 'natal'


def reading_period(question, proposed, context, now):
    """Identify which chart rows can support either a result or a follow-up explanation."""
    zone = observation_zone(context)
    date = _DATE.search(question)
    if date:
        year, month, day = date.groups()[:3] if date.group(2) else date.groups()[3:]
        if not zone:
            return 'other_time'
        today = now.astimezone(zone).date()
        if (int(year or today.year),int(month),int(day)) != (today.year,today.month,today.day):
            return 'other_time'
    if _OTHER_TIME.search(question):
        return 'other_time'
    if _ALL_DAY.search(question):
        return 'full_day'
    if _NATAL.search(question) and (_CURRENT.search(question) or _TODAY.search(question) or date):
        return 'compare'
    if _NATAL.search(question):
        return 'natal'
    if date or _TODAY.search(question):
        return 'today'
    if _CURRENT.search(question):
        return 'current'
    return proposed if proposed in _SCOPES else None


_CHART = re.compile(r'八字|命[盘理格局]|四柱|喜用|用神|喜神|五行|生辰|日主|时柱|日柱|本命|原局|流盘|流年|大运|十神|算命|运势|财运|桃花运|事业运|命里|命中|命数|旺衰')
_READING_TOPICS = re.compile(_CHART.pattern + r'|排盘|看盘|解盘|星图|时辰|命的形状')
_TERM = re.compile(r'是什么|什么是|什么叫|指什么|什么意思|是啥|怎么理解|解释|区别')
_TEN_GOD_NAMES = '|'.join(name for pair in reading_context._TEN_GODS for name in pair)
_CONCEPT = rf'(?:{_CHART.pattern}|喜用神|{_TEN_GOD_NAMES})'
_TERM_SUBJECT = rf'{_CONCEPT}(?:(?:[里中]的?|的|和|与|跟|、)(?:{_CONCEPT}|运气))?(?:这个(?:词|概念|术语))?'
_TERM_QUESTION = re.compile(
    rf'(?:请问|请|我想知道)?(?:(?:什么是|什么叫|怎么理解|解释一下){_TERM_SUBJECT}|'
    rf'{_TERM_SUBJECT}(?:{_TERM.pattern}|怎么看|有(?:什么|何)?区别|是什么意思|是?怎么(?:区分|计算|推算|算出来|算)的?|能信|可信))'
    r'[呢吗？?！!。，,\s]*(?:只(?:讲|说|解释)(?:这|这两个|这几个)?(?:词|术语|概念)[。！!]?)?')
_MONTH_FOLLOW = re.compile(r'(?:那|再|看|请|说说|的|运势|呢|流月|每个?月|各月|逐月|(?:1[0-2]|0?[1-9]|十[一二]?|[一二三四五六七八九])月份?|[？?！!。\s])+')
_ANNUAL_QUERY = re.compile(
    r'(?:请|帮我|给我|想|我|的|再|看|一下|分析|讲讲|算|测算|说说|那|\s)*'
    r'(?:[12]\d{3}\s*年|今年|明年|去年|后年)(?:\d{1,2}月)?(?:的|我|个人|整体|全年|每个?月|各月|每个?流月|\s)*'
    r'(?:运势|运程|流年|流月|财运|事业运|工作运势?|感情运|年运)(?:如何|怎么样|呢|吧|吗)?[？?！!。\s]*')
_READING_FOCUSES = {'chart','favorable', *_NARRATIVE_PERIODS}
_ASK_READING = advisory_days.ASK_READING
_OUTLOOK = advisory_days.OUTLOOK
_DAILY_READING = re.compile(
    _ASK_READING +
    r'(?:今天|今日|明天|明日|昨天|昨日)(?:我|我的|的)?(?:整体|个人)?(?:运势|运气|财运|事业运|工作运|感情运)'
    + _OUTLOOK)
_CURRENT_OUTLOOK = re.compile(
    r'(?:(?:癸癸|你好|您好|嗨)[，,！!。\s]{0,8}){0,2}'
    r'(?=.*(?:看|算|查|问|想知道|如何|怎么样|怎样|好不好|好吗|运势|运程))'
    + _ASK_READING + r'(?:(?:一算|一看|问问?)(?:我的?)?)?'
    r'(?:(?:近来|最近|近期|这段时间|眼下|现在)的?(?:我的?)?)?(?:整体|个人)?运[势气程]?' + _OUTLOOK)
_RECENT = r'(?:最近|近期|这阵子?|这段时间|现在)'
_PERIOD_QUESTION = re.compile(
    rf'[，,。！？!?；;\n]\s*(?:这|那)?(?:是(?:不是)?|会不会是)(?P<owner>我)?{_RECENT}的?'
    r'(?:运[势气程]?|时运|气运)(?:的?问题|不顺|不好)?[吗么呢？?][？?。！!\s]*$')
_FORTUNE_REQUEST = re.compile(
    _ASK_READING +
    rf'(?:(?:最近|近期|(?:未来|接下来)(?:一|几|\d+)个月|{_MONTH_WORD.pattern})的?)?'
    r'(?:我的?)?(?:整体|个人)?(?:运势|财运|事业运|感情运|桃花运)' + _OUTLOOK)
# A question about ability ("你能看八字吗") is not consent to read a personal chart.
_CHART_REQUEST = re.compile(
    r'(?:我?想|请你?|麻烦你?|(?:你?(?:能不能|能|可以))?(?:帮我|给我|替我)|再|只)*'
    r'(?:看(?:一?看)?|算(?:一?算)?|解读|分析)(?:一下|下)?(?:我(?:自己)?的?|本人|个人)?(?:(?:四柱|生辰)?八字|四柱|命盘|命理)' + _OUTLOOK)
_FLOW_QUESTIONED = re.compile(
    r'(?:只有|只[有能]?看[到见]?|只拿到|没(?:有|拿到|看到|读到)|缺[了少]?).{0,8}(?:本命|原局|流盘|流日|流时)'
    r'|(?:信息|资料).{0,6}(?:不够|不全|不完[善整]|缺少)')
_DAY_ANCHOR = re.compile(r'今日|今天|本日|明天|明日|昨天|昨日')
_DAY_TERMS = re.compile(r'流日|日柱|干支|运势|财运|事业运|感情运')
_DAY_SUBJECT = re.compile(_DAY_TERMS.pattern + r'|运气')
_DAY_LOOKUP = re.compile(r'干支|流日|日柱')


def ongoing_translation(question, previous):
    """A standing subtitle instruction differs from a single translation request."""
    if feng_shui.STOP_TRANSLATION.search(question):
        return None
    for text in previous:
        if not text or not feng_shui.TRANSLATION.search(text):
            continue
        if feng_shui.STOP_TRANSLATION.search(text):
            break
        if re.search(r'每一?[句条]|从现在|(?:接下来|下面|后面|之后|以后)(?:的?话|.{0,12}都|我发.{0,14}(?:只输出|只给|只用))|一直|全都', text):
            return text
    return None


def task_window(question, recent, size, agreement=None):
    # Carry just the active instruction into the bounded routing or vision window.
    turns = recent[-size:]
    if not agreement and len(recent) > size:
        agreement = ongoing_translation(question, (r['content'] for r in reversed(recent) if r['role'] == 'user'))
    if agreement and not any(r['role'] == 'user' and r['content'] == agreement for r in turns):
        return [{'role':'user', 'content':agreement}, *turns[-(size - 2):]]
    return turns


def outlook_task(question):
    """Match only an explicit outlook request. Keep the original text for the writer."""
    if '运气' not in question and '运势' not in question:
        return question
    parts = re.split(r'[，,。！？!?；;\n]+', question.rstrip('，,。！？!?；; \n'), maxsplit=1)
    if '运气' not in parts[-1] and (len(parts) == 1 or '运势' not in parts[-1]):
        return question
    if len(parts) == 2:
        # A mishap may have its own date. Don't count that as another requested day.
        own = '我' in parts[1] and _CURRENT_OUTLOOK.fullmatch(parts[1].strip())
        if (not (own or light_dialogue.incident(parts[0])) or light_dialogue.writing_task(parts[0])
                or advisory_days._OTHER_SUBJECT.search(parts[0]) or re.search(r'说|问|转述', parts[0])):
            return question
    task = parts[-1].strip().replace('运气', '运势').replace('咋样', '怎么样')
    if feng_shui.declines_reading(task, _READING_TOPICS):
        return task
    task = re.sub(r'^那么?[，,\s]*', '', task)
    if (re.search(r'看|算|查|问|想知道|分析|解读|怎么样|怎样|如何|好不好|好吗', task)
            and (_ANNUAL_QUERY.fullmatch(task) or _FORTUNE_REQUEST.fullmatch(advisory_days._without_dates(task)))):
        return task
    return question


def active_task(question, route=None):
    """Scope a refusal to its domain without changing the model's original input."""
    question = _single_task(question)
    question = feng_shui.requested_before_refusal(question, _READING_TOPICS, _ASK_READING)
    if route is None:
        return question
    if route in ('chat', 'personal'):
        question = outlook_task(question)
    parts = re.split(r'[，,。！？!?；;\n]+', question, maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return question
    import dao_context

    declined = feng_shui.declined_subject(parts[0], _READING_TOPICS)
    if ((dao_context._DECLINE_PAIR.search(parts[0])
         and (_READING_TOPICS.search(parts[1]) or _BACK_TO_SELF.match(parts[1].strip())))
            or (declined and re.search(dao_context._PAIR_VERB + '|合婚', parts[1]))):
        return parts[1].strip()
    if not declined or declined == route or (declined == 'personal' and route == 'chat'):
        return question
    return parts[1].strip()


# Match the whole request, so a negation, quotation or reported wish cannot
# turn a question about a reading into a request for comfort.
_SUPPORT_REQUEST = re.compile(
    r'(?:今天|现在)?(?:我|你|请|先|只|就|想|要|需要|希望|让|被|可以|能不能|能|麻烦)*'
    r'(?:安慰(?:一下|安慰)?我?|听(?:一?句|点)?安慰|抱抱我|陪[陪伴]?我(?:聊聊?天?|说说话)?|陪伴|(?:有人)?听我(?:说说?|讲讲?|吐槽)?|吐槽)'
    r'(?:一下|一?会儿?)?(?:就好|就行|好不好|好吗|行吗)?[吧吗呀啊呗~～]*')
_JUST_LISTEN = re.compile(
    r'(?:只|就)想(?:跟[你人]|找个人)?(?:说说|吐槽|倾诉|聊聊)(?:两句|一?会儿?|一下)?'
    r'(?:[，,。](?:先)?(?:别|不用|不要|不必)(?:再|给我|帮我)*(?:分析|解读|劝|给建议|列计划|想办法)[^，,。！？!?]*)?[。！!]*$')


def everyday_basis(question, previous_mode):
    """Asking where a personal observation came from can require memory, not a chart."""
    return (previous_mode != 'tianji'
            and re.search(r'你(?:之前|刚才|怎么|为什么)?(?:说|觉得|认为|判断|知道)|你是从', question)
            and re.search(r'从哪|依据|根据|怎么(?:看|得|判断|知道)|为什么|哪句|哪次|哪里', question)
            and not (re.search(_CONCEPT, question) or _GX_DETAIL.search(question)
                     or _JOINT_READING.search(question) or re.search(r'风水|合盘|喜忌|月令|典籍|古籍|哪本书', question)))


def practical_task(question, *, meal, prior=None):
    """A task about making, choosing or fixing something is not a chart request."""
    # A question about the reasoning behind a visible reading, or an
    # elliptical request to act on it, has not introduced a new task.
    if prior and not meal and (
            _expand_reading(question)
            or re.search(r'(?:怎么|如何)(?:得出|算|推|判断|看出|验证|理解|解释|落实|应用|确定|知道|核实)', question)
            or re.fullmatch(r'(?:那|所以|我|现在|接下来|具体|该|要|应该|可以|到底|，|,)*(?:怎么|如何)(?:做|选|安排|办|调整|行动)[啊呢呀？?。！!]*', question)):
        return False
    if not meal and not re.search(r'怎么(?!样|看|说|回事|办)|怎样才能|如何(?:做|买|用|选|找)|'
                                  r'选[啥哪]|挑(?:两|几|一)|推荐|教我|(?:帮|替|给).{1,8}(?:订|买|挑|选)', question):
        return False
    return not (light_dialogue._READING.search(question) or light_dialogue._READING_CUE.search(question)
                or ((method := _METHOD.search(question)) and (not meal or re.search(rf'{_OWNER}盘', method[0])))
                or _READING_TOPICS.search(question) or _OUTLOOK_TOPIC.search(question)
                or re.search(_LIFE_TOPIC, question) or light_dialogue.life_choice(question)
                or re.search(r'交运|起运|换运|算一?算|测一?测|吉凶|出生|择日|生肖|推演|缘分|生日(?:是|在|几|哪)', question))


def draft_request(question):
    """Match the requested deliverable outside quoted material."""
    text = advisory_days._QUOTES.sub('「」', question)
    return bool(re.search(
        r'(?:^|[，,。！？!?；;\n])(?:请你?|麻烦你?|能不能|可以|只要?|帮我|替我|给我|我想让你)*'
        r'(?:代写|拟一|写(?:一[条句封首]|条|封)|写一[段篇].{0,12}(?:消息|话|文案|祝福|台词|邮件)|回(?:一下|复)?[他她]|帮[我他她]回)'
        r'|(?:把|将).{0,40}(?:写成|改成|改为)(?:一[条句封段篇首份])?(?:消息|话|微信|短信|文案|祝福|台词|邮件)'
        r'|「」.{0,12}(?:语气|措辞|怎么回|怎么改|通顺|自然吗|润色)'
        r'|(?:怎么|如何)回(?:复)?(?:他|她|这句话|对方)', text))


def ordinary_request(question, *, photo=False):
    """Only explicit refusals or a replacement task can veto an App reading."""
    if shape_knowledge.text_task(question) or draft_request(question) or re.search(r'转录|转成文字|逐字抄|只(?:要|需)?(?:识别|提取|读出)', question):
        return True
    question = _single_task(question)
    if _END_READING.search(question) or _reading_inquiry(question):
        return True
    final = re.split(r'[，,。！？!?；;\n]', question.rstrip().rstrip('，,。！？!?；;'))[-1].strip()
    if re.fullmatch(r'(?:今天)?(?:请|先|就)*(?:停(?:止|下|一下)?|算了|到此为止|别说了|聊?到这[里儿]?)吧?', final):
        return True
    if photo and re.search(r'抄(?!袭)|誊写', question):
        # The last clause may only specify layout or decline interpretation.
        request = re.sub(r'(?:别|不用|不要|不必|无需|不)再?(?:解读|解释|分析|算命|看盘|推演)', '', question)
        request = re.sub(r'(?:帮我|请)?看(?:看|下|一下)(?:这张|那张)?图', '', request)
        if not re.search(r'(?:别|不用|不要|不必|无需|不是|不)(?:要你|再|只|照|光)*(?:抄|誊写)'
                         r'|解读|解盘|分析|解释|推演|算算|看盘|看看|运势如何|(?:再|顺便|请|帮我)(?:说|看|算)', request):
            return True
    if photo and re.search(r'读出|提取|(?:什么|哪)(?:[一二两三四几]个?)?字'
                           r'|(?:(?:图|照片|拍得|看得).{0,6}|个字|文字|字迹)(?:清楚|清晰|模糊)(?:吗|么|吧)?$', final):
        return True
    if _SUPPORT_REQUEST.fullmatch(final) or _JUST_LISTEN.search(question):
        return True
    if re.fullmatch(r'你?(?:能|会|可以)(?:看|算|做)?(?:八字|命盘|合盘|算命)吗', final):
        return True
    if re.fullmatch(r'(?:今天|现在|先|就|我|想|只|还是|咱们|我们)*(?:随便聊聊?|聊聊天|聊聊?点?日常|聊聊?生活|说说话|聊点(?:别的|实际的)|倾诉)[吧啊呀]?', final):
        return True
    if re.fullmatch(r'(?:先|我|现在|我们)*(?:不想|不|别|不用|不要)再?(?:合盘|合婚|算|看盘|解盘)了?[吧啊]?', final):
        return True
    if advisory_days._QUOTES.search(question) and re.search(r'(?:只是|是在)(?:引用|转述)|没让你(?:算|看|解读)', question):
        return True
    if re.search(r'说|告诉我|听说', question) and _AFFECT.fullmatch(final):
        return True
    # A new layout request after declining a chart needs its own semantic decision.
    if not _READING_TOPICS.search(final):
        if feng_shui.spatial_question(final):
            return feng_shui.excluded(question)
        if (re.search(r'(?:只想|就想|我想|我们就|只).{0,4}聊聊', final)
                and not (_DAY_SUBJECT.search(final) or re.search(_CONCEPT, final))):
            return True
    if _READING_TOPICS.search(question) or _OWN_CHART_TASK.search(question):
        # Declining one method still permits an explicit request for the other.
        return feng_shui.declines_reading(question, _READING_TOPICS)
    return feng_shui.excluded(question)


def continues_topic(question):
    period = re.sub(r'^那么?|呢$', '', question.rstrip('？?。'))
    return bool(shape_knowledge.FOLLOWUP.fullmatch(question) or shape_knowledge.MORE_DETAIL.fullmatch(question)
                or _MONTH_WORD.fullmatch(period) or _YEAR_WORD.fullmatch(period)
                or re.fullmatch(r'(?:那|那这个|那我|还有|然后|所以|那感情|那事业|那?[今明昨后]天)呢[？?。]*', question))


def chat_mode(question, previous_mode, *, ordinary=False, other_route=None, image=False):
    """Resolve remaining chat/image cases after the specialized paths have had priority."""
    if ordinary:
        return 'renli'
    question = feng_shui.active_request(question)
    if image:
        # Ignore a picture reference only for the whole-question terminology check.
        term_question = re.sub(r'(?:[这那]?[一二两三四几1-4]?张|[这那]些)?图[上里中]的?[，,]?\s*',
                               '', question, count=1)
        term_question = re.sub(r'^(?:请问|请|帮我)?解释(?:一下)?', '解释一下', term_question)
        if _READING_TOPICS.search(question) or _TERM_QUESTION.fullmatch(term_question):
            return 'tianji'
    # 'other' protects the account chart. It does not by itself request a reading.
    if (other_route == 'personal'
            or (other_route and (re.search(rf'(?:{_READING_TOPICS.pattern}|{_DAY_TERMS.pattern}){_OUTLOOK}$', question)
                                 or advisory_days.asks_luck(advisory_days.active_text(question), other=True)))
            or re.fullmatch(r'(?:请|帮我|我想|给我|麻烦你|再)*(?:看看?|解读|分析|按|结合|算算|问)'
                            r'(?:我的?|本人|一下|这个|这张)*(?:八字|命盘|四柱|运势|喜用|时辰)' + _OUTLOOK, question)):
        return 'tianji'
    if previous_mode and continues_topic(question):
        return previous_mode
    return 'renli'


def requested_flow_day(question, recent, routes):
    """Resolve the day being discussed from user turns, never from an assistant's denial."""
    def names_day(text):
        text = advisory_days.day_request(advisory_days.active_text(text))
        return (_DAY_ANCHOR.search(text) and (_DAY_TERMS.search(text) or advisory_days.asks_luck(text))
                and not advisory_days.OTHER_PERSON.search(text) and not shape_knowledge.text_task(text)
                and not re.search(r'(?:出生|本命)(?:时|那天)?的?日柱|日主|日元', text))

    if (re.search(r'出生|本命日柱|我的日柱|日主|日元|通用算法|一般怎么|一般如何', question)
            and not re.search(r'流日|(?:今天|今日|本日)的?(?:日柱|干支)',question)):
        return None
    if names_day(question):
        return {'content':question}
    refers_back = _DAY_LOOKUP.search(question) and re.search(r'^(?:那|可是|可你|所以)|才能|你.{0,5}(?:排|算|没|不)',question)
    if not (_FLOW_QUESTIONED.search(question) or refers_back or routes.get('checks_flow_day') is True):
        return None
    for turn in reversed(recent):
        if turn['role'] != 'user':
            continue
        text = turn['content']
        if names_day(text):
            return turn
        if not (_FLOW_QUESTIONED.search(text) or _DAY_LOOKUP.search(text)):
            break
    return None

# Narrow fallback for a direct request, even when the classifier misses the implied chart.
# Match the whole utterance so a quotation, a negation or a friend's chart cannot supply this intent.
_LIFE_TOPIC = r'(?:婚恋|婚姻|姻缘|感情|恋爱|桃花|事业|工作|求职|财运|学业|运势)'
_SELF_TOPIC_REQUEST = re.compile(
    r'(?:请问|请你|请|麻烦你?|能不能|能否|可以|帮我|给我|替我|我?想|我要|我希望|再|也|先|\s)*'
    r'(?:(?:算|测|推算|测算)(?:算看|一算|一测|一下|一卦|算|测|下)?'
    r'|(?:按照?|根据|结合|从|用)(?:我(?:自己)?的?|这张|本次|当前)?(?:八字|命盘|命理|四柱|盘)'
    r'(?:来|出发|角度)?(?:帮我)?(?:看|分析|解读|算)(?:看|一下|下)?)'
    r'(?:我(?:自己|本人)?的?|本人(?:的)?)?(?:今年|明年|最近|以后的|未来的)?' + _LIFE_TOPIC +
    r'(?:运势?|方面|情况|走势)?(?:怎么样|如何)?(?:吗|呢|吧|可以吗)?[。！？!?～~\s]*')

_OWNER = r'(?:我(?:自己|本人|个人|一个人)?|本人|自己)的?'
# A method explicitly requested by the speaker, not a chart mentioned in a story.
_CHOICE = r'(?:该|应不应|应该|能不能|要不要|适不适合|适合|能否|是否)'
_ENTERED_CHART = re.compile(r'(?:填|存|登记|保存|录入)(?:过|好)?的(?:八字|命?盘|四柱|生辰)')
_METHOD = re.compile(
    r'(?:^|[，,。！？!?；;\n])\s*(?:那(?:么)?|请你?|麻烦你?|能不能|能否|可以|帮我|我想|想|还是|再|只|就|这次|现在)*'
    rf'(?:(?:照|拿|用|按(?:照)?|根据|结合){_OWNER}(?:{_ENTERED_CHART.pattern}|八字|命?盘|四柱|生辰)'
    # A person may have entered someone else's birth details. Require a
    # first-person decision too, not just the person who typed the record.
    rf'(?=(?:来)?(?:看+|算+|查+|分析|解读)[，,]?(?:我自己|我本人|本人|我{_CHOICE}|[^，,。！？!?]+适合我(?=[吗呢么呀，,。！？!?]|$)))'
    rf'|(?:按(?:照)?|从|用|结合|根据)(?:{_OWNER})?(?:八字|命盘|四柱|命理|生辰|盘(?=[上里]?看))|按(?:照)?我(?:自己)?的命(?!令|名)'
    r'|(?:我的?)?(?:八字|命盘)(?:里|上)?看)'
    rf'|(?:^|[，,。；;])(?:不过|但|继续|还是|这次)*(?:只|单独|仅)(?:看|查|用){_OWNER}(?:命?盘|八字|四柱)(?=[，,。！？；;]|$)')


def asks_personal_reading(question):
    text = advisory_days._QUOTES.sub('', question)
    # “按八字看，他……” or a general question about the method doesn't authorize a personal lookup.
    method = _METHOD.search(text)
    return bool(_own_outlook(text) or (method and (re.search(r'我|本人|自己', text[method.start():])
                              or (light_dialogue.life_choice(text) and not re.search(r'他|她|对方', text))))
                or _SELF_TOPIC_REQUEST.fullmatch(text.strip())
                or re.fullmatch(r'(?:我?想|请|帮我|给我|能不能)*(?:看看?|分析|算算?|查查?|知道)(?:一下|下)?'
                                r'(?:我的?|本人)?(?:最近|近期|今年|明年)?的?(?:财运|事业运|感情运|运势|日主|日元)'
                                + _OUTLOOK, text))


_PLACEHOLDER_HOUR = re.compile(
    r'(?:那|我|能不能|可以|暂时|先|直接|随便)*(?:填|选)(?:个|成)?(?:中午|早上|晚上|凌晨|\d+点)'
    r'(?:行不行|可以|吗|呢|吧)?[？?。]*')


# The requested comparison must join two charts, not two collaborators.
_JOINT_CHARTS = re.compile(
    r'(?:^|[，,。；;])(?:请|麻烦|帮我|把|将)*(?:[他她][和跟与]我|我[和跟与][他她]|双方|两人)的(?:命?盘|八字)'
    r'(?:放|摆|合)?在?一(?:起|块儿?)(?:看|分析|解读)')


def _pair_action(text):
    """A requested comparison or a question about its reliability, not a mention in a story."""
    import advisory_response
    import dao_context

    if (advisory_response._PAIR_STOP.search(text) or shape_knowledge.text_task(text)
            or dao_context._DECLINE_PAIR.search(text)):
        return None
    if _JOINT_CHARTS.search(text):
        return 'compare'
    if not advisory_response._PAIR_TOPIC.search(text):
        return None
    for part in reversed(re.split(r'[，,。！？!?；;\n]', text)):
        if not advisory_response._own_pair_clause(part):
            continue
        match = re.fullmatch(r'(.+?)(?:' + dao_context._PAIR_VERB + r'|合婚)[吗呢吧啊]*', part.strip())
        if not match:
            continue
        before = match[1]
        if before.endswith('影响'):
            return 'method'
        if re.fullmatch(r'(?:请|我想|只|先|再)*(?:看看?|解读|分析)(?:我们?|双方|两人|这两).{0,8}|'
                        r'我(?:们俩?|俩|[和跟与].{1,6})?想(?:要|在.{1,8})?', before):
            return 'compare'


def pair_question(question, recent, previous_mode):
    """Keep method questions distinct from an instruction to compute a pair."""
    import advisory_response
    import dao_context

    if dao_context.birth_pair_request(question):
        return 'compare'
    text = advisory_days._QUOTES.sub('', question)
    parts = [s.strip() for s in re.split(r'[，,。！？!?；;\n]', text) if s.strip()]
    if not parts:
        return None
    action = _pair_action(text)
    if action == 'method':
        return action
    explicit = action == 'compare' or advisory_response._pair_context([text])
    if not explicit:
        if previous_mode == 'renli' or re.search(r'换个?话题|先停|不合盘|别合盘|不看了', text):
            return None
        # Legacy messages have no mode. Require both a specific input issue
        # and an uninterrupted, user-authored comparison task.
        if not previous_mode and not re.search(r'出生|生辰|生日|时[辰柱]|年月日|资料|填|几点|\d[:：]\d', text):
            return None
        # A proposed placeholder continues a task but cannot establish one.
        previous = [r['content'] for r in reversed(recent)
                    if r['role'] == 'user' and not _PLACEHOLDER_HOUR.fullmatch(r['content'])]
        if not (previous and (_pair_action(previous[0]) or advisory_response._pair_context(previous))):
            return None
    # A clock time, a person, or a number in isolation isn't a comparison.
    if (re.search(r'(?:能|可以|可否|是否).{0,6}(?:推断|推[出算]|看出|说明|判断|证明|断定)|'
                  r'(?:动机|心意|意图).{0,6}(?:能|看)|(?:能|可以|通过).{0,6}知道.{0,8}(?:动机|心意|想法|想什么)|'
                  r'(?:时辰|时柱|生辰|生日|出生时间|资料).{0,8}(?:信|[真假]|错|准|估|缺|不详)|'
                  r'(?:还|需要|准备|提供|填写|确认).{0,6}(?:哪些|资料|出生|时辰|信息)', text)
            or _PLACEHOLDER_HOUR.fullmatch(text)
            or (explicit and re.search(r'缺时|怎么[算看填]|有什么用|什么意思|怎么判断|能信|准吗|靠谱吗', text))
            or (not dao_context._FOLLOW.search(text) and not continues_topic(text)
                and advisory_response._pair_followup(parts))):
        return 'method'
    if action or (explicit and re.search(
            r'(?:想|请|帮|给|替|只看|我们俩?|我[和跟与]|两人)[^，,。！？!?；;]{0,10}(?<![结配])合(?:个|一下)?[盘婚]'
            r'|合(?:个|一下)?[盘婚][，,]?(?:帮我|请)?(?:看|算|分析|解读)', text)):
        return 'compare'


def personal_focus(question, routes, recent):
    """Keep the intent of a chart conversation separate from the time of a GX lookup."""
    proposed = routes.get('reading_focus')
    if isinstance(proposed,str):
        proposed = [proposed]
    focus = list(dict.fromkeys(t for t in proposed if isinstance(t,str) and t in _READING_FOCUSES)) if isinstance(proposed,list) else []
    question = period_text(question)
    named_periods = [p for p, expr in _NARRATIVE_PERIODS.items() if expr.search(question)]
    asks_gx = bool(_PERSONAL_RESULT.search(question) or _GX_DETAIL.search(question))
    if not asks_gx and _DAILY_READING.fullmatch(question.strip()):
        return ['day']
    if not asks_gx and any(layer in named_periods for layer in ('day','hour')):
        # An explicit day/hour outranks a broader classifier guess such as year.
        return list(dict.fromkeys([*(k for k in focus if k not in _NARRATIVE_PERIODS and k != 'favorable'), *named_periods]))
    if not asks_gx:
        # An explicit question about a year or month survives a generic chart classification.
        calendar_focus = []
        if _YEAR_WORD.search(question) or _WHICH_YEAR.search(question):
            calendar_focus.append('year')
        if _MONTH_WORD.search(question) or '流月' in question or _BY_MONTH.search(question):
            calendar_focus.append('month')
        if calendar_focus:
            return list(dict.fromkeys([*(k for k in focus if k != 'favorable'), *calendar_focus]))
    if focus and focus != ['favorable']:
        return focus
    if not asks_gx and named_periods:
        return named_periods
    if not asks_gx and focus == ['favorable']:
        # Only a user's request can carry an elliptical question back to their
        # favorable elements. An old assistant opening cannot define a new request.
        previous = next((r['content'] for r in reversed(recent) if r['role']=='user'), '')
        if not (_FOLLOW.search(question) and _PERSONAL_RESULT.search(previous)) or _CHART.search(question):
            return ['chart']
    return focus or (['favorable'] if asks_gx else ['chart'])


_JOINT_READING = re.compile(r'共同需要|共同入选|一起入选|联合取用|整组入选|共同取用|联合方案')
_RESULT_MEANING = re.compile(r'什么意[思义]|啥意[思义]|怎么理解|说人话|大白话|看不懂|没听懂|听不明白|意味着什么')
_RESULT_BASIS = re.compile(r'为什么|为何|怎么算|怎么选出|怎么得出|怎么判断出|计算依据|推导')


def result_followup(question, routes, recent):
    """A request to decode a chart result is distinct from a historical quotation or a fresh reading."""
    if routes.get('route') not in ('personal','theory') or '《' in question:
        return None
    classified = routes.get('result_followup')
    if _JOINT_READING.search(question):
        if _RESULT_BASIS.search(question):
            return 'basis' if routes.get('route')=='personal' or re.search(r'我(?:的|这)|你说|我的盘|我的喜用',question) else None
        if _RESULT_MEANING.search(question):
            return 'meaning'
    if classified == 'basis':
        return classified
    if classified == 'meaning' and any(_JOINT_READING.search(r['content']) for r in recent[-2:]):
        return classified
    return None


def resume_question(question, recent, *, previous_mode=None):
    acknowledgement = bool(_ACK.fullmatch(question.strip()))
    resumed = False
    if acknowledgement and len(recent)>=2 and recent[-1]['role']=='assistant' and recent[-2]['role']=='user':
        previous=recent[-2]['content']
        if (previous_mode == 'renli' or shape_knowledge.text_task(feng_shui.active_request(previous))
                or ongoing_translation(question, (r['content'] for r in reversed(recent) if r['role']=='user'))):
            return question, False, True
        prior_reading=_PERSONAL_RESULT.search(previous) and not _EXPLANATORY.search(previous)
        if prior_reading or _BIRTH_REQUEST.search(recent[-1]['content']):
            question=previous
            acknowledgement=False
            resumed=True
    return question, resumed, acknowledgement


_AFFECT = re.compile(
    r'(?:有点|好|太|很|特别|真|挺|总是|一直|真的|我|今天|最近){0,4}(?:委屈|累|烦|不开心|开心|难过|失落|紧张|害怕|孤单|孤独|焦虑|沮丧|心烦|想哭|倒霉)'
    r'(?:了|啊|呀|呢|死了|得很|的)?|(?:我|就|只|想|来|让我)*(?:吐槽|抱怨|说说|聊聊)(?:一?下|两句|一会儿?|而已)?[吧了]?')
# A complete, self-contained comparison of stems is a theory question.
_STEM_LIST = r'[甲乙丙丁戊己庚辛壬癸][金木水火土]?(?:[、和与，,][甲乙丙丁戊己庚辛壬癸][金木水火土]?){0,9}'
_STEM_QUESTION = re.compile(
    rf'(?:请问)?{_STEM_LIST}(?:日主|日元)?[，,]?(?:同|都|分别|各)?(?:遇到|见|遇){_STEM_LIST}[，,]?'
    r'(?:各|分别|对应|的|是|算|什么|哪个|哪些|有何|有什么|为|属|属于|哪种|一样|不同|区别|十神|吗|呢)+[？?。！!]*'
    r'(?:(?:为什么|怎么区分)[？?。！!]*|只用[一二两三四]句话解释(?:对应的)?阴阳关系[，,]?(?:别断吉凶)?[。！!]*)?')


def card_readback(question, card):
    """The server has checked the card date, account revision and fields."""
    match = re.fullmatch(
        r'(?:请问)?我?(?:的)?(?:今天|今日)?(?:首页|主页)(?:今天|今日)?的?(?:运势)?(?:简报)?的?(?:分数)?'
        r'是?(?:多少|几)分?[？?，,。 ]*(?:(宜|忌)(?:做)?(?:哪两件事|哪两项|什么))?[？?。]*', question)
    if not match or '分' not in question:
        return None
    result = f"今天首页显示 {card['score']} 分。"
    if match[1]:
        phrases = card['suitable' if match[1] == '宜' else 'avoid']
        result += match[1] + '、'.join(phrases) + '。'
    return result


# A complete first-person recall question. Merely mentioning a meal,
# or asking how a chart relates to food, still needs semantic routing.
_DIET_RECALL = re.compile(
    r'(?:你?还?记(?:得|不记得)|你还记着|请问|帮我回忆一下|我想知道)?'
    r'我(?:自己|本人)?(?:以前|之前|现在|过去|原来|目前|平时|一直|和|跟|、|的){0,6}'
    r'(?:(?:忌口|口味|饮食偏好|饮食习惯)(?:[和跟、](?:口味|忌口|饮食偏好))?'
    r'(?:分别|各自|都)?(?:是什么|是啥|有哪些|有什么|有啥|有什么变化|有啥变化|变了吗|呢|吗)'
    r'|(?:不爱|不喜欢|最爱|最喜欢|不能|不|爱|喜欢)吃(?:什么|啥|哪些东西)(?:来着|吗)?)'
    r'[呀呢啊？?。！!\s]*')


def local_intent(question, nearby):
    """Only skip semantic classification when its extra fields are unnecessary."""
    import dao_context

    if len(question) > 160 or feng_shui.text_agreement({'current_thread':nearby}):
        return None
    if _DIET_RECALL.fullmatch(question):
        return {'route':'chat', 'chart_request':'none'}
    if not nearby and feng_shui.PLACEMENT_REPORT.fullmatch(question):
        return {'route': 'chat'}
    if GREETING.fullmatch(question):
        return {'route': 'chat'}
    if not nearby and dao_context._REQUEST_PAIR.fullmatch(question):
        return {'route': 'chat', 'chart_request': 'other'}
    if '十神' in question and _STEM_QUESTION.fullmatch(question):
        return {'route': 'theory', 'knowledge_terms': ['十神', '日主']}
    if not nearby and re.fullmatch(
        r'(?:帮我|请|替我)?(?:把[“「][^”」]{1,64}[”」](?:改得口语一点|改得自然点|改成口语|润色一下)|'
        r'写一[条句](?:微信|短信|消息)[，,][^。！？?]{2,60})[，,。！!]*(?:只要(?:正文|一句))?[。！!]*', question
    ) and not re.search(r'英|翻|译|[文语]版|[日韩德法西俄]语|原话|上次|之前|刚才|还记得', question):
        return {'route': 'chat', 'chart_request': 'text_task'}
    if re.search(r'首页|今日|分数|宜忌|上次|之前|还记得|记不记得|刚才|你说过|我说过|原来|偏好|习惯|喜欢|还记|最爱|记错|上回|档案|资料|用户名|生辰|设置|简报|翻译|[国英法德日韩西俄]语|[英日法德韩]文|字幕|扮演|对戏|续写|转述|改写|帮我写|代写|台词|《|[“”「」"]', question):
        return None
    # Keep chart, third-person, calendar and cross-conversation requests on the full path.
    stripped = question.strip('。！!？? ')
    last = re.split(r'[，,。！？!?；;\n]', stripped)[-1].strip()
    if (not (advisory_days._QUOTES.search(question) or advisory_days._OTHER_SUBJECT.search(question)
             or shape_knowledge.text_task(question) or _METHOD.search(question)
             or light_dialogue.writing_task(question) or _READING_TOPICS.search(question)
             or re.search(r'对方|家人|亲人|[哥姐弟妹爸妈]|记得|记忆|回忆|以前|说过|原话|查|提取|依据|出处|'
                          r'合盘|风水|测算|预测|运气|日期|生日|时区', question))
            and (light_dialogue.incident(question) or _JUST_LISTEN.search(question)
                 or (_SUPPORT_REQUEST.fullmatch(last) and not re.search(r'[?？]|[算测问]', stripped)))):
        return {'route': 'chat'}
    if _SUPPORT_REQUEST.fullmatch(last) and not re.search(r'问|什么|怎么|哪|谁|为何|算一下|[？?]', stripped):
        if last == stripped or re.fullmatch(r'(?:先|暂时)?(?:别|不|不用)(?:再)?(?:聊|说|看|算|谈)(?:八字|命理|风水|这个)?了?[，,。]' + re.escape(last), stripped):
            return {'route': 'chat'}
    # Only general claims. Personal predictions, quotes and changes of task
    # still need the normal classifier and its memory / source selections.
    if not re.search(r'我|你|他|她|本人|盘|保存|已存|这张|本命|原局|四柱|结合|生辰|大运|流日|运势|喜用|婚姻|事业|年|月|今日|明天|风水'
                     r'|查|典籍|出处|原文|怎么回|安慰|害怕|担心|焦虑|不想|不要|(?<!分)别|翻|译|写|改成|[英中]文', question):
        names = list(dict.fromkeys(re.findall(_TEN_GOD_NAMES, question)))
        implication = re.fullmatch(
            rf'(?:那|所以)?(?:见到?|带有?|有)?(?:{_TEN_GOD_NAMES})(?:是[吉凶]神?)?(?:就)?'
            r'(?:说明|意味着|代表|一定|必然|肯定)[一-鿿]{1,16}(?:吗|么)[？?]*', question)
        verification = (not nearby and re.search(
                            r'(?:有问题|哪里错了?|是否成立|对不对|对吗|正确吗|成立条件|逻辑漏洞)$', last)
                        and len(set(re.findall(r'[甲乙丙丁戊己庚辛壬癸]', question))) >= 2
                        and ('十神' in question or len(names) > 1)
                        and re.match(r'有人说|据说|(?:请)?(?:交叉|逐项)?(?:核对|辨析|判断)', question))
        if implication or verification:
            return {'route':'theory', 'knowledge_terms':names or ['十神']}
    if re.search(_CONCEPT, question.replace('命理', '')):
        return None
    if re.fullmatch(r'(?:我只想知道|我想知道|只问)?(?:怎么|如何|一般怎么)[^，。？！?]{1,32}'
                    r'[，,](?:不看|不讲|别谈|别讲|不聊|不用考虑)(?:风水|命理)', stripped):
        return {'route': 'chat'}
    if (_DAY_SUBJECT.search(question) or _READING_TOPICS.search(question)
            or advisory_days.OTHER_PERSON.search(question)):
        return None
    if last != stripped:
        # Only a completed personal experience or an explicit request to listen.
        lead = stripped[:-len(last)].rstrip('，,。！？!?；;\n ')
        if not re.fullmatch(r'(?:先)?(?:别劝我|不想再算了|不用再算了)', lead):
            if (not re.fullmatch(r'(?:我|今天|最近).{0,24}(?:了|又没|已经).{0,40}', lead)
                    or re.search(r'想|求|测|算|问问|要你|能不能帮|运|今年|明年|将来|未来|会不会', lead)):
                return None
    if re.search(r'请|给我|帮|算[一算下]|推算|看看|想看|预测|解读|判断|建议|事业|婚姻|姻缘|明年|能否', question):
        return None
    if re.search(r'[？?]|怎么|为何|如何|帮我|告诉我|请问|要不要|有没有|帮忙|哪[里个]|什么|多少|算算|看下|分析|回忆|记得|以前|上个月|昨天|前天|日期|生日|运气', question):
        return None
    if (_AFFECT.fullmatch(last) or re.fullmatch(r'我(?:就|只)?是?(?:有点|很|挺)?(?:担心|害怕|发愁)[^，。]{1,25}',last)) and not feng_shui.spatial_question(question):
        return {'route': 'chat'}
    return None


# Preserve compound kinship roles before replacing their shorter suffix (表哥 → 表他).
_KINSHIP = re.compile(r'(?:[堂表亲师干义]|同门师?)[兄哥弟姐妹]|外甥[儿女]?|(?:侄|外?孙)[儿子女]|姐夫|妹夫|嫂子|弟媳妇?|姑父|姨父|舅妈|叔叔|姑姑|阿姨|舅舅')


def _reading_people(text):
    import memory_events
    return memory_events._THIRD.sub('他', _KINSHIP.sub('他', text))


_OTHER = rf'(?:{advisory_days._OTHER_SUBJECT.pattern}|对方|伴侣|家人|那个人)'
_OTHER_OWNER = rf'(?:我的?)?(?:{_OTHER}|太太|先生|爱人|搭档)'
_NAMED_OTHER = rf'(?:[小老阿][一-鿿])(?=的|本人|自己|{_RECENT}|今年|明年|下个?月|呢|吧|问|[，,。！？!?；;]|$)'
_ACCOUNT_OWNER = r'(?:[机号]主|账号(?:本人|主人|持有人))'
_OWN_SOURCE = (rf'(?:我(?:自己|本人|个人)?|本人|自己|{_ACCOUNT_OWNER})的?(?:保存的|存的|填的)?'
               r'(?:个人)?(?:信息|资料|生辰|档案|数据|生日|出生(?:日期|时间|资料|信息)|八字|命盘|四柱|盘)')
# A refusal can precede the operation, move its object with 把 or put
# the source first. Reuse the same operation for all three word orders.
_ACCESS = r'(?:查|读|取|(?:重|推|测)?算|(?:重|推)?排(?:出|列)?|[调使套]?用|调[取阅]|动用?|碰|翻|看|访问|参考|[带代]入|引用|结合|拿)(?:取|看)?'
_DENY = r'(?:别|禁止|不得|不(?:要|准|用|许|能|可以)?|(?:不|没(?:有)?|未)(?:允许|授权|同意)你?)(?:再)?'
_REFUSE_PROFILE = re.compile(
    rf'{_DENY}(?:{_ACCESS}{_OWN_SOURCE}|(?:把|将){_OWN_SOURCE}(?:再)?{_ACCESS})'
    rf'|{_OWN_SOURCE}(?:这次|这回|本次|现在|暂时|先)*{_DENY}(?:(?:被|让你)?{_ACCESS}|(?=[，,。！？；;]|$))')
_RELAYED_SPEAKER = re.compile(
    r'(?:这|下面|下边|以下)是(?!我(?:自己)?的|本人的)[^，。！？：:]{1,12}的(?:问题|原话|留言)[：:,，]'
    r'|(?:^|[，,。；;])(?!(?:我(?:自己|本人)?(?:想|要|来)?|本人|请|想|再)(?:说|问)[：:])'
    r'[^，,。；;：:！？!?]{1,12}?(?:说|问|(?:发|转|传|留)给我的)[：:]'
    r'|(?:^|[，,。；;])(?:我的?)?(?:[小老阿][一-鿿]|他|她)(?:说|问)[,，]')
_PROFILE_EDIT = re.compile(
    r'(?=.*(?:档案|个人资料|保存|填|存的))(?=.*(?:生辰|时辰|出生时间|出生日期))'
    r'(?=.*(?:清空|删除|删掉|移除))(?!.*(?:别|不要|不用|没让|不想)(?:再|帮我)?(?:清空|删除|删掉|移除))')
_CONCEPT_QUERY = re.compile(
    r'(?=.*(?:驿马|真太阳时|时辰))(?=.*(?:什么意思|含义|区别|是什么|一个时辰.{0,6}(?:多长|多久|几小时)))'
    r'(?!.*(?:我的|我自己的|查我|看我|我有|我命|我盘|档案里|设置))')
_END_READING = re.compile(
    r'(?:(?:合盘|合婚|解读|分析|[看算讲聊说])(?:就|先)?(?:停在这[儿里]?|到此为止|到这[儿里]?)'
    r'|(?:不用|不要|不必|别)(?:接着|继续|再)(?:分析|解读|推演|看盘|看我)'
    r'|(?:先|就|这次就)(?:结束|收尾|到这[里儿]?)|不往下[算讲看])'
    r'(?:就好|就行)?[了吧啦]*(?:[，,。](?:够了|谢谢|辛苦了))?[。！!]*$')
_NO_PREDICTION = re.compile(r'先?(?:不要|不用|别|不想|先不|不必)(?:再|给我|帮我)*(?:预测|推算|测算)(?:运[气势]?|未来)?[了吧]?(?=[，,。！？!?；;]|$)')
_READING_REQUIREMENTS = re.compile(
    r'(?:需要|要不要|得|必须)(?:我|先|再|提供|填写|准备|提交|补充|输入|上传){0,4}(?:哪些|什么|啥|多少)(?:出生|个人|生辰)?(?:资料|信息|数据|材料)'
    r'|(?:在?哪里|在哪儿?|怎么)(?:才能|可以|能|去)?(?:查到?|查看|打开?|关闭?|开通|设置)(?:这个功能)?[啊呀呢吗？?。！!]*$')
_FACT_REQUEST = re.compile(
    r'(?:我|只|先|就|请|想|要|麻烦|你|帮我|给我|替我)*'
    r'(?:核对|核实|查查?|列出?|排出?|确认|告诉我|显示|看看?)(?:一?下)?'
    r'(?:(?:我(?:自己|本人)?|本人)的?)?(?:大运(?:年?表|列表|时间表)|[年月日时]柱|日主|日元|四柱)'
    r'[吧呢吗？?。！!]*')


def _reading_inquiry(question):
    """A question about inputs is not consent. A ban on predictions can coexist with a facts lookup."""
    if (_READING_REQUIREMENTS.search(question) and (_READING_TOPICS.search(question) or _OUTLOOK_TOPIC.search(question))
            and not re.search(r'合盘|合婚', question)):
        return True
    if (_READING_TOPICS.search(question)
            and re.search(r'(?:教我|学会|学习)(?:怎么|如何)?(?:看懂|读懂|看|读|解读|理解|排)', question)):
        return True
    if not _NO_PREDICTION.search(question):
        return False
    remaining = _NO_PREDICTION.sub('', question).strip('，,。！？!?；; ')
    import dao_context
    lookup = re.sub(r'核对|核实|确认', '查', remaining)
    return not (_FACT_REQUEST.fullmatch(remaining) or dao_context._OWN_LOOKUP.fullmatch(lookup))


# Require an actual reading predicate. “运” by itself also appears in
# ordinary words like 运动、运输 and 运营.
_OUTLOOK_TOPIC = re.compile(
    r'运[气势程]|流[日月年]|(?<![大搬货客转托空海航春])运(?=如何|怎样|咋|怎么|好|顺|呢|吗|[啊呀吧，,。！？!?；;]|$)')
_LOOK = r'(?:查(?:一?查)?|看(?:一?看)?|瞧(?:一?瞧)?|算(?:一?算)?|测测?|问问?|复盘|分析|梳理|捋(?:一?捋)?|解读|想听(?:一?听)?|想知道)(?:一?下)?'
# A calendar convention modifies the verb, and a relationship noun
# describes the topic. Neither fills the slot for a second chart owner.
_CALENDAR_METHOD = r'(?:按(?:照)?|用|依照|根据|照)(?:公|阳|农|阴)历'
_RELATION_TOPIC = re.compile(r'(看|讲|聊|问|查|分析|侧重|关注|的)(?:同事|同学|朋友|室友|家人|亲友)(?=关系|相处|互动)')
_OTHER_TASK = re.compile(
    rf'(?:{_LOOK}|讲讲?|说说|(?:接着|继续|还|再|只)(?:说|聊|谈)|换成?|轮到|改问|改看|说的是|回到)(?:{_OTHER_OWNER}|{_NAMED_OTHER})'
    rf'|(?:^|[，,。；;])(?:那|还是|现在|这次)?{_OTHER_OWNER}(?:自己|一个人)?呢?[？?。！!]*$'
    rf'|{_OTHER_OWNER}[^我，,。！？!?；;]{{0,24}}?(?:{_OUTLOOK_TOPIC.pattern})')
_PROXY_READING = re.compile(
    r'[替帮给]([^，,。；;！？!?]{1,16}?)(?:看|查|算|分析|解读)'
    rf'[^，,。；;！？!?]*?(?:运|{_READING_TOPICS.pattern})[^，,。；;！？!?]*[。！？!?]*$')
_SINGLE_ONLY = re.compile(
    r'(?:只|单独|单|仅)(?:想|要|再)?(?:看|查|问|讲|说|算|分析|解读|排|列)+'
    r'(?:一下)?(?:我(?:本人|个人|自己|一个人)?|自己|本人)(?=的|[，,。；;]|$)')
_DROP_PAIR = re.compile(
    r'(?:合盘|合婚|两个人的事)(?:就|先)?(?:结束|收尾|不用再看了?|不看了?|放放|停[了下]?|到这[儿里]?|到此为止)'
    r'|(?:先|就)?(?:结束|暂停|停止)(?:合盘|合婚)')
_PAUSE_OTHER = re.compile(
    r'^(?:我|这次|现在|先)*(?:[^，,。！？；;]{1,8}的(?:先)?(?:放下|放放|搁置|暂停)'
    r'|(?:不再?|不用|别)(?:替|帮|给)[^，,。！？；;]{1,8}?(?:代?问|咨询)了?'
    r'|[^，,。！？；;]{1,8}说(?:先|暂时)?(?:不用|不再?|别)(?:看|问|算)了'
    r'|(?:[^，,。！？；;]{1,8}的)?(?:代问|转述|原?话|语音|留言)(?:[说讲]完了?|结束了?|到此为止))[，,。；;]')
_DROP_OTHER = re.compile(
    rf'(?:那|这次|现在|先)*(?:(?:不(?:要|用|必)?|别|不是)(?:再|加|算|看|查|问|讲|说|管|考虑|分析|解读|拿|用)*'
    rf'(?:给|替|帮)?{_OTHER_OWNER}(?:的?[^我，,。；;]{{0,8}})?|(?:把)?{_OTHER_OWNER}(?:那份|的事)?(?:先)?(?:放下|不用看了?|不看了?|不算了?))')
_DIRECTION = (r'(?:(?:应该|该|要|先|优先|重点|全力){0,3}(?:选(?:择)?|做|主攻|专攻|梭哈|押注|把精力先?放在))'
              r'(?:什么|哪一?个)(?:方向|方案|项目)?上?')
_RELAYED_READING = re.compile(
    r'(?:^|[，,。；;])\s*(?:请|我的?|我在复述|我在转述)?'
    rf'(?:代问|(?:帮|替)(?:我的?)?{_OTHER}问|{_OTHER}(?:(?:托|让)我问|(?:发来|转来)?的?(?:语音|原话|留言)))'
    r'(?:是|里问|如下)?[，,：:。\s]')
_OTHER_READING = re.compile(
    rf'{_OTHER}(?:自己|本人)?的盘(?=上|里|看|[，,。！？；;]|$)|'
    rf'{_OTHER}(?:自己|本人)?的?(?:[{reading_context._STEMS}][{reading_context._BRANCHES}])?(?:大运|起运|交运|流[年月日时]|四柱)|'
    r'换(?:一?个|一?张|成|到|另一个)?(?:新|别的)?(?:人(?:看|来|算|的|[，。！？\s]|$)|命?盘|八字)|'
    rf'{_OTHER}(?:自己|本人)?(?:今天|明天|现在|最近|今年)?的?(?:八字|命盘|生辰|出生时间|运[势气]|财运|工作运|事业运|喜用|命理|呢[？?。]*$)|'
    rf'(?:换成?|换看|算|看看|看一下|不是我[，,]是)(?:一算|一下|我的?)?{_OTHER}|'
    rf'(?:给|帮|替){_OTHER}(?:算|看)|{_OTHER}(?:会)?(?:为什么|为何|怎么|如何)|{_OTHER}{_DIRECTION}')
_PRACTICAL = re.compile(
    r'(?:只|就)(?:想|要|用|从|按|讲|谈|说|聊|看|听|分析|给我)*(?:现实|实际|具体做法|行动步骤|怎么做)|'
    r'(?:从|按)(?:现实|实际).{0,10}(?:就行|就好)|'
    r'(?:算|核对).{0,20}(?:车费|费用|工时|加班多久|小时|分钟|多少钱|工资|成本|账单|里程|路费|\d+\s*[元块钱+\-×*/])|'
    r'(?:车费|工时|费用).{0,12}(?:算|平摊|均摊)|(?:平摊|均摊|每人|一[个個]人).{0,8}多少')
_QUANTITY = re.compile(r'\d\s*(?:元|块钱|折|公里|千米|公斤)|(?:打|享)[一二三四五六七八九]折')
_RECALCULATE = re.compile(
    r'(?:为什么|为何|怎么|会|这样|回事|原因|呢|那|再|请|帮我|给我|你|能不能|[，,？?。！!\s])*'
    r'算(?:一算|算|一下|下)[吧呢吗？?。！!\s]*')
_SPECIFY = re.compile(
    r'(?:那|请|再|说得|说|能不能|能|更|讲得|讲)*(?:具体|详细|细致)(?:一点|点|些|说说|讲讲)'
    r'(?:[，,。 ]*(?:直接|说|告诉我|请问){0,3}(?:我?' + _DIRECTION + r'|怎么(?:做|落实|选)))?'
    r'[吧呢吗？?。！!\s]*')
_RESUME_CALCULATION = re.compile(
    r'^(?:那|再|请|继续|接着|我?想|给我|帮我|替我|你|[，, ]){0,8}(?:算一?算|算一下|推算|测算)'
    r'[，, ]*(?:我|的|今天|今日|现在|这次|最近){0,4}' + _LIFE_TOPIC)


def _expand_reading(text):
    # The user may add their own situation after asking for more detail.
    request, *rest = re.split(r'[？?。！!，,]\s*', text.strip(), maxsplit=1)
    return bool(_SPECIFY.fullmatch(text) or
                (_SPECIFY.fullmatch(request) and rest and re.match(r'我(?:[今明]天|[上中下]午|现在|这次|要|得|准备)', rest[0])))


def _third_report(text):
    """Separate another person's own update from the speaker's ongoing experience."""
    import dao_context
    import memory_events

    clause = re.split(r'[，,。；;！？!?]', text, maxsplit=1)[0]
    clause = re.sub(rf'^(?:{_RECENT})?(?:我的?)?', '', advisory_days._DATE.sub('', clause).strip())
    person = _KINSHIP.match(clause) or memory_events._THIRD.match(clause) or advisory_days._OTHER_SUBJECT.match(clause)
    if not person:
        return None
    predicate = clause[person.end():].strip()
    if not predicate or dao_context._FOLLOW.search(predicate):
        return None
    if re.search(r'我|咱|一起|彼此|互相', predicate):
        return 'shared'
    if re.search(r'被|遭|失业', predicate):
        return 'independent'
    # Judge the same predicate for a role and a pronoun. A no-show or a
    # simple complaint can still be about the speaker's own appointment.
    if (re.fullmatch(r'(?:又|也|还|一直|仍|都)*(?:不在(?:场|现场)?|没(?:有)?[来到](?:场|岗)?|迟到)[了呢]?', predicate)
            or re.match(r'(?:也|实在|真是)?(?:太|真|挺|很)', predicate)):
        return 'shared'
    return 'independent'


def _report_only(text):
    # A new fact is useful context for a later decision, not a decision request.
    last = re.split(r'[，,。！!；;\n]+', text.rstrip('!！。 '))[-1].strip()
    # A brief acknowledgement can precede an independent dated request.
    if (_MONTH_WORD.search(last) and re.search(rf'(?:{_CALENDAR_OUTLOOK.pattern})势?{_OUTLOOK}$', last)
            and re.match(rf'(?:{_LOOK}|排(?:一?下)?){_OWNER}', last)):
        return False
    return (not re.search(r'[？?]|[吗么][。！!]*$|怎么|如何|为什么|该不该|要不要|帮我|建议|请你?|核对|核实|复核|算一?算|看看|解读|具体|详细', text)
            and not _READING_TOPICS.search(text)
            and (light_dialogue.incident(text) or _AFFECT.fullmatch(last)
                 or _third_report(text) == 'shared'
                 or re.search(r'了|刚刚?|已经|还没|没[来到]|不在|越想越|[真好生]气', text)))


# Match the entire report or practical question. A separate request about
# timing or fortune in the same turn must still reach the shared router.
_SYMPTOM = r'(?:感冒|(?:喉咙|嗓子|咽喉|头|胃|肚子)[疼痛]|鼻塞|流鼻涕|咳嗽|发烧|发热|头晕)'
_SYMPTOM_REPORT = re.compile(
    rf'(?:(?:我|最近|这几天|今天|现在|一直|有点|又|还|也|伴有|和|[，,、。\s])*{_SYMPTOM}了?)+'
    r'(?:有?[一二两三四五六七八九十几0-9]+天了?)?(?:[，,。 ]*(?:该?怎么办|怎么缓解|怎么处理))?[？?。！!\s]*')


def _period_intent(question):
    """Resolve the subject of a recent-outlook question before using the event as context."""
    import memory_events

    period = _PERIOD_QUESTION.search(question)
    if not period:
        return None
    lead = question[:period.start()]
    if (light_dialogue.writing_task(question) or advisory_days._QUOTES.search(lead)
            or any(_JUST_LISTEN.search(part) for part in re.split(r'[，,。！？!?；;\n]', lead))):
        return 'ordinary'
    if period['owner']:
        return 'self'
    # "我发现他…" describes someone else. In "我被他…" and "我跟他…"
    # the other person is a participant in the speaker's own experience.
    speaker = re.match(rf'^(?:{_RECENT})?我(?:自己)?', lead)
    person = re.search(rf'{memory_events._THIRD.pattern}|{_OTHER}', lead)
    if person:
        participant = re.search(r'(?:被|跟|与|和|遭)(?:我的?)?$', lead[:person.start()])
        if not (speaker and participant):
            return 'ordinary'
    when = re.search(_RECENT, lead)
    if when and not speaker and lead[:when.start()].strip() not in ('', '本人'):
        return 'ordinary'
    return 'self' if speaker and not memory_events._WITNESS.search(lead) else 'implicit'


def _unresolved_recipient(text):
    """Resolve the object after the verb, including the inner possessor in 我的…的运势."""
    for clause in re.split(r'[，,。；;！？!?\n]+', text):
        verb = re.search(rf'(?:过|讲|说)一[遍次]|{_LOOK}(?:一[遍次])?', clause)
        # A demonstrative can follow a name or a role without 的. Consume
        # the whole verb first so 看 in 看看 cannot become the possessor.
        selection = re.search(r'转回|回到|换回|换成|改看', clause) or verb
        chart = selection and re.match(r'(.+?)[这那]一?[张份个](命?盘|八字|生辰|四柱)', clause[selection.end():])
        if chart and not re.fullmatch(_OWN_SOURCE, chart[1] + chart[2]):
            return True
        if verb:
            before, after = clause[:verb.start()], clause[verb.end():]
            after = after.removeprefix('的是')
            # The reflexive in “某人想知道自己的…” refers to that speaker.
            if (before and verb[0].startswith('想') and after.startswith('自己')
                    and not re.fullmatch(r'(?:我|本人|自己|这次|现在|也|还|只|就|再)+', before)):
                return True
        else:
            after = re.sub(r'^(?:(?:应该)?是|[改换][成为])', '', clause)
        # Remove the demonstrative before bounding the owner slot so that
        # a name preceding a numbered month remains visible in full.
        after = re.sub(rf'[这那]一?个(?={_MONTH_WORD.pattern})', '', after)
        obj = re.match(rf'([^的]{{0,8}}(?:的[^的]{{1,8}})?)的(?:运[气势程]|财运|{_LIFE_TOPIC}运|日主|四柱|命盘|八字)', after)
        # The named chart already identifies its owner, not another person.
        if not obj or (chart and obj[1] == chart[0]):
            continue
        # Dates and manner phrases are not names. A first-person possessive
        # only establishes ownership when nothing else occupies this slot.
        target = re.sub(r'^(?:我(?:自己|本人|个人)?|自己|本人)的?', '', obj[1])
        # Only the noun before the first date can own it. A suffix like
        # 月底 or 年尾 describes the period, not another person.
        periods = (_YEAR_WORD, _MONTH_WORD, advisory_days._DATE)
        start = min((m.start() for p in periods if (m := p.search(target))), default=len(target))
        if not verb and not obj[1].startswith(('我的', '本人的')):
            # Without a verb, require a dated subject, a familiar form of
            # address or a direct question about the possessor's outlook.
            if re.search(_OWNER, obj[1]):
                continue
            if start == len(target) and not re.match(_NAMED_OTHER, after):
                tail = after[obj.end():]
                if not re.fullmatch(_OUTLOOK, tail) or (not tail and clause != text.rstrip('。？！!?')):
                    continue
        target = target[:start]
        if (not re.fullmatch(r'[一-鿿]{2,6}', target) or re.search(_LOOK, target)
                or re.fullmatch(_LIFE_TOPIC + r'(?:上|方面)?|' + _CALENDAR_METHOD + r'|[公农阴阳]历|整个|整体|个人', target)
                or _READING_TOPICS.search(target) or re.search(_RECENT + r'|未来|接下来|[年月天周日季岁]', target)):
            continue
        return True
    return False


def _own_outlook(text, *, month_request=False):
    """The requester and the chart owner need not be the same person."""
    import memory_events
    text = _RELATION_TOPIC.sub(r'\1', text)
    if (_reading_inquiry(text) or _RELAYED_SPEAKER.search(text) or _unresolved_recipient(text)
            or not _OUTLOOK_TOPIC.search(text) or memory_events._THIRD.search(text) or re.search(_OTHER_OWNER, text)
            or re.search(r'大运|(?:没|不|别)(?:再|要|用)?(?:问|算|看|查)|[转复]述|代问|这句话', text)
            or advisory_days._QUOTES.search(text)):
        return False
    if month_request:
        # Bind the owner directly to a known outlook and its requested month.
        # A date in a separate story is not enough to start a chart.
        task = period_text(text)
        owner = re.search(rf'{_OWNER}(?:整体|个人)?(?:{_CALENDAR_OUTLOOK.pattern})势?(?:咋样)?{_OUTLOOK}$', task)
        if not owner:
            return False
        lead = task[:owner.start()].rstrip('，, ')
        return any(m.end() == len(lead) for m in _MONTH_WORD.finditer(lead)) or (
            lead.endswith('月') and adjacent_month(lead))
    for part in re.split(r'[，,。；;！？!?\n]+', text):
        topic = _OUTLOOK_TOPIC.search(part)
        if not topic or advisory_days._OUTLOOK_MENTION.search(part):
            continue
        # “我想看…” and “帮我查…” identify the speaker, not the owner.
        # Look for a first-person object or possessive in the actual request.
        lead = part[:topic.start()]
        # In 给我 + method + verb + period, the period immediately fills
        # the object slot. A name or a question about the method must not.
        if part.startswith('给我') and (method := _METHOD.match(part[2:])):
            verb = re.compile(_LOOK).match(part, 2 + method.end())
            if verb and any(p.match(part, verb.end()) for p in (_YEAR_WORD, _MONTH_WORD, advisory_days._DATE)):
                return True
        owners = re.finditer(r'我(?:本人|个人|自己|一个人|的)|本人|自己|我(?=今|明|这|下|近|最近|从|将来|未来|[12]\d{3})', lead)
        if any(re.search(_LOOK, lead[:owner.start()])
               or re.match(r'如何|怎么样|好不好|顺不顺|咋样|呢', part[topic.end():]) for owner in owners):
            return True
    return False


def _after_proxy(question):
    """Only an explicit switch of owner cancels a pending proxy turn."""
    pause = _PAUSE_OTHER.match(question)
    if pause:
        task = question[pause.end():]
        if ((_BACK_TO_SELF.match(task) and _READING_TOPICS.search(task)) or _OWN_TABLE.search(task) or _LUCK_SOURCE.search(task)
                or re.search(rf'{_OWNER}(?:八字|四柱|命盘|本命|原局|运势|大运)', task)):
            return task
    return question


def _single_task(question):
    """Drop a cancelled comparison or background person only for a clear solo request."""
    import dao_context
    import memory_events
    if not re.search(r'[，,。；;！？!?\n].', question):
        return question
    if (advisory_days._QUOTES.search(question) or dao_context._GROUP.search(question)
            or _REFUSE_PROFILE.search(question) or dao_context._refused_source(question) or dao_context.DECLINE_CHART.search(question)
            or _RELAYED_SPEAKER.search(_reading_people(question))):
        return question
    question = _after_proxy(question)
    if (_RELAYED_READING.search(_reading_people(question))
            or re.search(r'转述|代问|原话|语音|留言|让我问|[说问][：:，,]|(?:帮|替)(?!我问)[^，。！？]{1,8}问|翻译|改写|润色', question)):
        return question
    parts = [part.strip() for part in re.split(r'[，,。；;！？!?\n]+', question) if part.strip()]
    for index in range(len(parts) - 1, 0, -1):
        if _BACK_TO_SELF.match(parts[index]) and not any(
                re.search(r'拒绝|禁止|不许|不准|不授权|不用我|不要用我|别用我', t) for t in parts[:index]):
            return '，'.join(parts[index:])
    for index in range(len(parts) - 1, -1, -1):
        part = parts[index]
        if not (_LUCK_SOURCE.search(part) or _OWN_TABLE.search(part) or _own_outlook(part)
                or (_METHOD.match(part) and re.search(
                    rf'{_OWNER}(?:命?盘|八字|四柱|生辰)|看我(?:本人|自己)?{_CHOICE}', part))
                or _SINGLE_ONLY.search(part) or _BACK_TO_SELF.match(part)
                or re.search(rf'(?:{_LOOK}|给|帮|替)(?:我自己|我本人|本人)', part)
                or (re.search(rf'{_LOOK}{_OWNER}', part) and _READING_TOPICS.search(part))):
            continue
        # A trailing period or detail still belongs to the main request.
        # Keep it for both the calendar and any later change of recipient.
        tail = [t for t in parts[index+1:] if not (
            _DROP_OTHER.fullmatch(_reading_people(t)) or _DROP_PAIR.fullmatch(t))]
        request = '，'.join([part, *tail])
        for earlier in parts[:index]:
            # Resolve the person before testing for a refusal (别人 vs 别).
            people = _reading_people(earlier)
            if (_DROP_OTHER.fullmatch(people) or _DROP_PAIR.search(earlier)
                    or dao_context._DECLINE_PAIR.search(earlier)):
                continue
            if (_OTHER_READING.search(people) or dao_context._PAIR.search(earlier)
                    or re.search(r'代问|替.+问|别|不[要用许]|拒绝|禁止|问$', people)
                    or (not re.search(r'问我(?:自己|本人)', earlier) and re.search(_LOOK, earlier) and (_READING_TOPICS.search(earlier) or _OUTLOOK_TOPIC.search(earlier)))):
                return question
        if not any(memory_events._THIRD.search(t) or _KINSHIP.search(t) or re.search(_OTHER_OWNER, t) or _DROP_PAIR.search(t)
                   or dao_context._DECLINE_PAIR.search(t) for t in parts if t != part):
            return question
        if (not (mentions_period(request) or _DAY_ANCHOR.search(request))
                and (mentions_period(question) or _DAY_ANCHOR.search(question)) and not _DROP_PAIR.search(question)
                and not any(_third_report(t) == 'independent' for t in parts[:index])):
            return question
        return request
    return question


def _elliptical_reading(text):
    """Only an uninterrupted series of ownerless follow-ups may inherit a chart owner."""
    if (_BACK_TO_SELF.match(text) or _SELF_SPEAKER.search(text)
            or re.search(r'我(?:的|自己|本人|个人)|本人|^(?:那么?)?我(?!们|俩|想|要|还|再|也)|[给替帮]我排', text)
            or _own_outlook(text) or _END_READING.search(text) or _reading_inquiry(text)):
        return False
    return bool(_OUTLOOK_TOPIC.search(text) or _MONTH_FOLLOW.fullmatch(text) or continues_topic(text)
                or re.search(r'大运|交运|看盘|解盘', text)
                or (mentions_period(text) and re.search(_LOOK + r'|呢[？?。]*$', text))
                or (re.match(r'那(?:如果|要是|换成)', text) and re.search(_LIFE_TOPIC, text)))


def _other_owner_before(recent):
    for row in reversed(recent):
        if row['role'] != 'user':
            continue
        text = row['content']
        if _prior_luck_owner_excluded(text):
            return True
        if _third_report(text) == 'independent' and not _READING_TOPICS.search(text):
            continue
        if not _elliptical_reading(text):
            return False
    return False


# The speaker controls device access. The beneficiary of a request only
# controls this reading. Neither is inferred from a model's proposed tool.
_DEVICE = r'(?:(?:这[部台个]?)?(?:手机(?!号)|平板(?:电脑)?|电脑|设备|[账帐][号户])|这(?:个号|台机器))'
_DEVICE_MENTION = re.compile(rf'{_DEVICE}|{_ACCOUNT_OWNER}')
_NOW = r'(?:现在|目前|刚才?|已(?:经)?|又|正在|暂时|这会儿|先)*'
_SPEAKER = rf'{_NOW}我{_NOW}'
_MINE = r'(?:我?自己的|我的)'
_USE = r'(?:在|正)?(?:使用|借用?|用|登[录陆]?)'
# A party can be introduced by name. Its position relative to the device
# and the transfer verb determines which side of the loan it occupies.
_PARTY = r'(?!是|本人|自己|我(?!的|他))(?:我的?)?[^我你没不未想要说问借还给买的过把，,。！？；;\s]{1,7}'
_NONCURRENT = re.compile(r'^(?:如果|假如|假设|要是|曾经|以前|之前|上次|那次|昨[天晚]|上[周月]|去年)')
_INTRODUCE = re.compile(rf'{_SPEAKER}(?:叫|是)([一-鿿a-zA-Z]{{1,6}})')
_FOREIGN = rf'(?:是(?:我?借来?的|{_ACCOUNT_OWNER}的|{_OTHER_OWNER}的?|{_PARTY}的)|不是{_MINE})'
_IN_USE = r'(?:了|用一?下|(?:来|在|跟你|找你|给你|来跟你)?(?:问|提问|咨询|聊|打字|发消息|看[看下]).*)?'
# Borrowing the device itself differs from borrowing money to buy one.
_FROM = rf'(?:[跟向找]{_PARTY}|从{_PARTY}(?:那[里儿]?|手里))'
_LOAN = rf'{_FROM}?借(?:到|用|来)?了?(?:一?下)?(?:{_OTHER_OWNER}的?|{_PARTY}的)?(?:一?[部台个])?{_DEVICE}'
_HANDOFF = re.compile(
    rf'(?:{_SPEAKER}|{_NOW})(?:[把将]{_MINE}?{_DEVICE}(?:借|转?交|递)?'
    rf'|{_MINE}?{_DEVICE}{_NOW}(?:借|转?交|递)|借{_DEVICE})给了?(?!我(?:了|$)){_PARTY}了?'
    rf'|{_PARTY}{_NOW}借(?:走|用)?了?{_MINE}{_DEVICE}了?'
    rf'|{_MINE}?{_DEVICE}(?:被|给){_PARTY}借走了?'
    rf'|{_NOW}是?{_PARTY}(?:在用|拿着){_MINE}?{_DEVICE}'
    rf'|{_NOW}(?:在用|拿着){_MINE}?{_DEVICE}的是{_PARTY}')
_BORROWER = re.compile(
    rf'{_SPEAKER}(?:就?是{_ACCOUNT_OWNER}的(?=[一-鿿])|(?:并)?不是{_ACCOUNT_OWNER}'
    rf'|{_USE}(?:着|了|的)?(?:{_FOREIGN}|{_OTHER_OWNER}的?|{_PARTY}的){_DEVICE}{_IN_USE}$'
    rf'|(?:才|在|正)?{_NOW}{_LOAN}{_IN_USE}$|是{_NOW}{_LOAN}的)'
    rf'|(?=借[到了用]){_LOAN}{_IN_USE}$'
    rf'|(?:{_SPEAKER}{_USE}的)?{_DEVICE}(?:{_FOREIGN}|是{_PARTY}借给我的|是我?{_FROM}借来?的|是借{_PARTY}的){_IN_USE}$'
    rf'|{_PARTY}{_NOW}(?:(?:把(?:{_MINE}|{_PARTY}的)?)?{_DEVICE}借给?我|借给?我(?:一?[部台个])?{_DEVICE}){_IN_USE}$'
    rf'|借给?我{_DEVICE}的是{_PARTY}$')
_OWNER_RETURN = re.compile(
    rf'(?:{_SPEAKER}(?:(?:从{_PARTY}手里)?[拿接]回了?{_MINE}?{_DEVICE}|把{_MINE}?{_DEVICE}[拿接]回来?'
    rf'|[换切登]回了?{_MINE}{_DEVICE})'
    rf'|{_NOW}(?:{_PARTY}{_NOW}把)?{_MINE}?{_DEVICE}{_NOW}还给我'
    rf'|(?:{_SPEAKER}把)?{_DEVICE}{_NOW}还给{_ACCOUNT_OWNER}(?:本人)?'
    rf'|(?:{_SPEAKER}就?是(?:原来的)?|{_NOW}(?:是?我这个|换回|是)){_ACCOUNT_OWNER}(?:本人)?'
    r'(?:在(?:打字|说话|操作|提问))?)了?')
_FORWARD = (
    rf'(?:(?:{_SPEAKER}(?:只是|是|在|来)?|接下来)?(?:替|帮|代)(?!我(?:自己|本人)?[转复])[一-鿿]{{1,10}}?'
    rf'|[一-鿿]{{1,10}}?(?:让|托)我|{_SPEAKER}(?:只是|是|在|来)?)(?:转达|转述|复述|转发)')
_FORWARDING = re.compile(_FORWARD)
_REPORTED = re.compile(r'(?!我(?:自己|本人)?(?:想|要|来)?说$|你说$)([一-鿿]{1,14}?)(?:说|告诉我|留言是|原话是)$')


def _reported_clause(clause, stop, text, end):
    """A speech verb can specify how to answer. A report needs attributed content."""
    if (_FORWARDING.match(clause) or _RELAYED_READING.match(clause + stop)
            or _RELAYED_SPEAKER.match(clause + stop)):
        return True
    speaker = _REPORTED.fullmatch(clause.removesuffix('「」'))
    if not speaker:
        return False
    if clause.endswith('「」'):
        # A closed quotation can be background to a separate account request.
        return not re.search(_OWN_SOURCE, text[end:])
    if stop not in ('，', ',', '：', ':', '\n') or end == len(text):
        return False
    # Even an unfamiliar speaker's words cannot end a device loan.
    return bool(re.match(_OTHER_OWNER, _reading_people(speaker[1])) or _DEVICE_MENTION.search(text, end))


def _turn_source(text):
    """Return the last direct handover, relay status and scope for a next-turn notice."""
    if re.fullmatch(r'(?:「」[\s，,。！？!?；;]*)+', text):
        return None, True, ''
    change = None
    introduced = None
    for match in re.finditer(r'([^，,。！？!?；;：:\n]+)([，,。！？!?；;：:\n]?)', text):
        clause, stop = match[1].strip(), match[2]
        if _reported_clause(clause, stop, text, match.end()):
            return change, True, text
        if light_dialogue.writing_task(clause) or re.search(r'(?:请你?|帮我|替我|给我)转达', clause):
            return change, False, text[:match.start()]
        if stop not in ('?', '？') and _DEVICE_MENTION.search(clause) and not _NONCURRENT.match(clause):
            if introduced:
                clause = clause.replace(introduced, '我')
            if (introduced or re.match(r'现在|目前|正在|这会儿', clause)) and re.match(rf'{_NOW}(?:{_USE}|正?借|{_FROM})', clause):
                clause = '我' + clause
            person = _reading_people(clause)
            if _OWNER_RETURN.fullmatch(person):
                change = 'owner'
            elif _BORROWER.match(person) or _HANDOFF.fullmatch(person):
                change = 'guest'
        elif intro := _INTRODUCE.fullmatch(clause):
            introduced = intro[1]
        # A statement introduced as a sample cannot claim the account.
        if stop in ('：', ':') and _DEVICE_MENTION.search(text, match.end()):
            return change, True, text[:match.end()]
    return change, False, text


@dataclass
class SpeakerState:
    """Replay only user turns, including those outside the retrieval window."""
    guest: bool = False
    translating: bool = False
    quote_next: bool = False
    change: str | None = None
    relayed: bool = False
    pending: str = ''

    def observe(self, text):
        """Return whether this turn can supply the account owner's preferences."""
        self.change = None
        self.relayed = False
        text = advisory_days._QUOTES.sub('「」', text).strip()
        pending, self.pending = self.pending, ''
        if self.quote_next:
            self.quote_next = False
            if not (_PAUSE_OTHER.match(text) or (not self.guest and _BACK_TO_SELF.match(text))):
                self.relayed = True
                return False
        if feng_shui.STOP_TRANSLATION.search(text):
            self.translating = False
            text = feng_shui.active_request(text)
        if self.translating:
            return False
        self.change, self.relayed, direct = _turn_source(text)
        if self.change:
            self.guest = self.change == 'guest'
        elif (pending and not _BACK_TO_SELF.match(text) and _after_proxy(text) == text
              and _pending_proxy(pending, text)):
            self.relayed = True
        if not self.relayed and ongoing_translation(text, [text]):
            self.translating = True
            return False
        if self.relayed and text.endswith(('：', ':')):
            self.quote_next = True
        elif _NEXT_QUOTE.search(direct) and not _SELF_SPEAKER.search(direct):
            self.quote_next = bool(_QUOTE_INTRO.search(direct))
            self.pending = _after_proxy(direct)
        return not (self.guest or self.relayed)


def speaker_change(text):
    """An explicit handover or return, independent of the chart being discussed."""
    return _speaker_state(text, ()).change


def _speaker_state(question, previous):
    state = SpeakerState()
    for text in previous:
        state.observe(text)
    state.observe(question)
    return state


def different_speaker(question, previous):
    return _speaker_state(question, previous).guest


@dataclass(frozen=True)
class ReadingOwner:
    guest: bool
    change: str | None
    relayed: bool
    barrier: str | None


def resolve_reading_owner(question, recent=(), *, guest=None):
    """Combine chronological chat rows with the optional full-history guest verdict."""
    state = _speaker_state(question, (r['content'] for r in recent if r['role'] == 'user'))
    active = feng_shui.active_request(question)
    # A handover outside the visible window still applies.
    visiting = bool(guest or state.guest)
    if visiting or state.relayed:
        barrier = 'other'
    elif state.translating or shape_knowledge.text_task(active) or draft_request(active):
        barrier = 'ordinary'
    else:
        barrier = _target_barrier(active, recent)
    return ReadingOwner(visiting, state.change, state.relayed, barrier)


def reading_barrier(question, recent=(), *, guest=None):
    """Compatibility for callers that only need the tool veto."""
    return resolve_reading_owner(question, recent, guest=guest).barrier


def _target_barrier(question, recent):
    import dao_context

    if _REFUSE_PROFILE.search(question) or _RELAYED_SPEAKER.search(_reading_people(question)):
        return 'other'
    # Keep refusals and a recipient stated in a separate clause before
    # removing context. A source belongs to a chart, not necessarily its reader.
    if _EXCLUDE_SELF.search(question):
        return 'other'
    if '大运' in question:
        for proxy in _SEPARATE_RECIPIENT.finditer(question):
            if not (_SELF_BENEFICIARY.fullmatch(proxy[1]) or _READING_TOPICS.search(proxy[1])):
                return 'other'
    question = _single_task(question)
    if _CONCEPT_QUERY.match(question) and not _OUTLOOK_TOPIC.search(question):
        return 'theory'
    if _PROFILE_EDIT.match(question) or _END_READING.search(question):
        return 'ordinary'
    if (dao_context._PAIR.search(question) or _JOINT_CHARTS.search(question)) and not dao_context._DECLINE_PAIR.search(question):
        return 'pair'
    if advisory_days._OUTLOOK_MENTION.search(question) and not advisory_days.day_request(question):
        return 'ordinary'
    subject = _reading_people(_RELATION_TOPIC.sub(r'\1', question))
    if (entered := _ENTERED_CHART.search(subject)) and re.search(_OTHER_OWNER, subject[entered.end():]):
        return 'other'
    # A person in the background clause need not own the requested chart.
    # A quote or a relayed question still belongs to its original speaker.
    target = subject
    previous = next((r['content'] for r in reversed(recent) if r['role'] == 'user'), '')
    if (previous and not _SELF_SPEAKER.search(previous)
            and _elliptical_reading(question) and _other_owner_before(recent)):
        return 'other'
    if (_RELAYED_READING.search(subject) or _OTHER_TASK.search(subject)
            or _unresolved_recipient(question)
            or (re.search(r'(?:代问|托我问|让我问|[帮替][^，,。！？]{1,8}问|原话[：:])', subject)
                and not re.search(r'[帮替]我问', subject))):
        return 'other'
    # Only a competing person makes an omitted decision maker ambiguous.
    if ((method := _METHOD.search(question)) and not re.search(_OWNER, method[0])
            and re.match(rf'[上里]?看{_CHOICE}', question[method.end():])
            and (re.search(_OTHER_OWNER, subject) or _other_owner_before(recent))):
        return 'other'
    if _reading_inquiry(question):
        return 'ordinary'
    period = _period_intent(question)
    if period == 'ordinary':
        return 'ordinary'
    proxy = _PROXY_READING.search(question)
    if proxy and not (_SELF_BENEFICIARY.fullmatch(proxy[1])
                      or re.fullmatch(r'我从月初?(?:到|至)月[底末]', _MONTH_WORD.sub('月', proxy[1]))
                      or (proxy[1].startswith('我') and _METHOD.fullmatch(proxy[1][1:]))):
        return 'other'
    if '大运' in subject:
        for recipient in _LUCK_RECIPIENT.finditer(subject):
            name = recipient[1] or _AGES.sub('', recipient[2])
            if name and not (_SELF_BENEFICIARY.fullmatch(name) or _TABLE_SCOPE.fullmatch(name)):
                return 'other'
    if (not advisory_days._QUOTES.search(question)
            and not re.search(r'说|转述|代问|让我问|问[，,。！？!?]', subject)):
        target = re.split(r'[，,。；;！？!?\n]\s*(?=(?:帮我|给我|请|看看?|算算?|分析|解读|那){0,3}'
                          r'(?:我的|我自己的|本人的?)(?:命盘|八字|大运|起运|交运))', subject)[-1]
    if (_OTHER_READING.search(subject) or dao_context._GROUP.search(question)
            or re.search(r'(?:他|对方|另一个|另一张|别人|别的).{0,14}(?:大运|起运|交运|八字|命盘)', target)):
        return 'other'
    if '大运表' in question and re.search(r'什么是|是什么|什么意思|怎么说|翻译|英文|英语|怎么读|怎么写', question):
        return 'theory'
    if not period and not _READING_TOPICS.search(question) and not _own_outlook(question) and (
            _QUANTITY.search(question) or _third_report(question) == 'independent'):
        return 'ordinary'
    if _TERM_QUESTION.fullmatch(question):
        return 'theory'
    if (_SYMPTOM_REPORT.fullmatch(question) or _PRACTICAL.search(question) or dao_context.DECLINE_CHART.search(question)
            or re.search(r'(?:先|只|就)安慰我.{0,6}(?:别|不要|不用)(?:再)?分析[吧了。！!]*$', question)
            or (advisory_days._LUCK_REMARK.search(question) and not advisory_days.day_request(question))
            or re.search(r'(?:别|不要|不用|不想|先不)(?:再|给我|帮我)*算(?:命|了|[，。！？]|$)|'
                         r'(?:给|帮|替)[他她]回|(?:只是|是在)(?:引用|转述)|(?:算命的|看八字的)说', question)):
        return 'ordinary'
    return None


_GANZHI = re.compile(rf'[{reading_context._STEMS}][{reading_context._BRANCHES}]')
_BIRTH_YEAR_REPLY = re.compile(r'我(?:(?:是)?([12]\d{3}|\d{2})年(?:出生|生)的?|出?生于([12]\d{3}|\d{2})年)[呀啊呢嘛吧。！!，,]*')


def reading_bridge(text, focus):
    """Can a definition or a clarification belong to the same personal reading?"""
    import dao_context
    import memory_events

    if (memory_events._CUT.search(text) or dao_context._STOP.search(text)
            or dao_context._refused_source(text) or reading_barrier(text) not in (None, 'theory')
            or ordinary_request(text) or dao_context.pasted_natal_request(text)):
        return False
    if 'luck' in focus and (re.search(r'大运|起运|交运|这步运', text) or _BIRTH_YEAR_REPLY.fullmatch(text.strip())
                            or (_GANZHI.search(text) and re.search(r'之前|之后|前面|后面|什么|流盘|哪一步', text))):
        return True
    if 'favorable' in focus and re.search(r'喜用|用神|喜神|忌神', text):
        return True
    if 'chart' in focus and re.search(r'本命|日主|日干|日元|十神|四柱|年柱|月柱|日柱|时柱', text):
        return True
    return any(key in focus and f'流{unit}' in text
               for key, unit in (('year', '年'), ('month', '月'), ('day', '日'), ('hour', '时')))


def visible_reading(prior, recent):
    """Locate the saved exchange after recall without relying on raw row offsets."""
    if not prior or not prior.get('at'):
        return None
    gap = prior['gap']
    # Failed requests can leave a user row without a reply. Count actual
    # pairs, but still respect a withdrawal in any subsequent user row.
    pairs = [i for i, row in enumerate(recent[:-1]) if row['role'] == 'user'
             and recent[i + 1]['role'] == 'assistant']
    if not 0 <= gap <= 5 or len(pairs) <= gap:
        return None
    start = pairs[-1 - gap]
    ask, reply = recent[start:start + 2]
    if (ask['content'] != prior['question']
            or not reply['content'] or not reply['content'].startswith(prior['summary'])
            or not any(row.get('at') and instant(row['at']) == instant(prior['at']) for row in (ask, reply))):
        return None
    return start


def mentions_period(question):
    text = period_text(question)
    return (_YEAR_WORD.search(text) or _MONTH_WORD.search(text) or _WHICH_YEAR.search(text)
            or _BY_MONTH.search(text) or any(expr.search(text) for expr in _NARRATIVE_PERIODS.values()))


def reading_anchor(question, prior, recent):
    import dao_context
    import memory_events

    start = visible_reading(prior, recent)
    if (start is None or memory_events._CUT.search(question) or dao_context._STOP.search(question)
            or reading_barrier(prior['question']) == 'other'):
        return None
    bridged = False
    for row in recent[start + 2:]:
        text = row['content']
        if row['role'] != 'user':
            continue
        if reading_bridge(text, prior['focus']):
            bridged = True
            continue
        if (memory_events._CUT.search(text) or dao_context._STOP.search(text) or dao_context._refused_source(text)
                or reading_barrier(text) or ordinary_request(text) or dao_context.pasted_natal_request(text)
                or _READING_TOPICS.search(text) or '风水' in text):
            return None
    if prior['gap'] > 3 and not bridged:
        return None
    # Keep the earlier scope distinct from what was actually checked. A day/zone
    # change deliberately leaves the summary empty; never reconstruct it here.
    anchor = {'question':prior['question'], 'summary':prior['summary'], 'focus':prior['focus'],
              'verified':prior.get('verified', []) if prior['summary'] else []}
    if prior.get('period_target') and any(key in anchor['verified'] for key in ('month', 'year')):
        anchor['period_target'] = prior['period_target']
    return anchor


_QUOTE_INTRO = re.compile(r'原话|语音|转写|转文字|转述|留言|转发|转达')
_NEXT_QUOTE = re.compile(
    rf'^{_FORWARD}(?:一?下)?[：:。！!\s]*$'
    r'|(?:下一?[句条段]|接下来|下[面边]).{0,24}(?:原话|语音|代问|转写|转文字|转述|留言|的问题|问的)'
    r'|(?:转述|复述|转达)[^，,。；;！？!?：:]{0,16}(?:原话|语音|留言|问题|消息)(?:如下)?[：:。！!\s]*$'
    r'|转发.{0,16}(?:原话|问题|消息|留言)|把.{0,16}(?:原话|问题|消息|留言)(?:复制|转发|发|贴)(?:给)?你'
    r'|(?P<proxy>(?:让我|托我)代问|(?:替|帮)(?!我问|我自己)[^，。！？]{1,8}?问(?!题))'
    r'|(?:换|接下来).{0,10}自己来?问|(?:接下来|下面)让.{1,8}来?问')


def _pending_proxy(previous, question):
    """A complete proxy question is not an announcement of the next speaker."""
    notice = _NEXT_QUOTE.search(previous)
    if not notice:
        return False
    if not notice['proxy'] or _QUOTE_INTRO.search(previous) or _NEXT_QUOTE.search(previous, notice.end()):
        return True
    # Keep the restriction for a bare notice and for an implicit follow-up.
    # A fresh instruction must identify the account chart outside quotations.
    asked = previous[notice.end():]
    method = _METHOD.search(advisory_days._QUOTES.sub('', question))
    return not (method and re.search(_OWN_SOURCE, method[0])
                and _READING_TOPICS.search(asked)
                # Punctuation alone may only ask permission to relay a question.
                and re.search(r'什么|怎样|如何|怎么|哪|是否|多少|多久|何时|啥|区别|含义', asked))


_AGE = r'(?:\d{1,3}|一?百|[一二三四五六七八九]?十[一二三四五六七八九]?|[零一二两三四五六七八九])'
_AGES = re.compile(
    rf'(?<![\d零一二两三四五六七八九十百])(?:从)?({_AGE})(?:(?:周?岁)?(?:到|至|[-~～—–])({_AGE}))?周?岁'
    r'(之后|以后|起|开始|之前|以前|之间)?')
_EXCLUDE_SELF = re.compile(
    rf'(?:(?:没(?:有)?|不是?)(?:在|要|想)?(?:看|算|查|问|给|替|帮){_OWNER}'
    rf'|{_OWNER}(?:这回|这次|暂时|先)*(?:不|不用|别)(?:查|看|算|排|问)了?)(?=[，,。！？；;]|$)')
_SEPARATE_RECIPIENT = re.compile(
    r'(?:^|[，,。；;])(?:这次|现在|麻烦|请|是|要|想)*[给替帮为]([^，,。！？；;排列表查算讲看]{1,8}?)的?(?=[，,。！？；;]|$)')
# Separate the recipient in 给谁排 or 排谁的 from the requested table range.
_TABLE_VERB = r'(?:把|排|列|整理|梳理)(?:一?[下张份次遍]|出)?'
_LUCK_RECIPIENT = re.compile(
    r'(?:给|替|为|帮)([^，。！？、,]{1,10}?)(?=按|重新|从|重?[排列]|整理|梳理|把)'
    rf'|{_TABLE_VERB}([^，。！？、,]{{1,24}}?)的大运')
_TABLE_RANGE = r'(?:详细|未来|接下来|完整|一生|全部|各步|每一?步)'
_TABLE_SCOPE = re.compile(rf'(?:{_OWNER})?{_TABLE_RANGE}?')
_OWN_TABLE = re.compile(rf'{_TABLE_VERB}{_OWNER}{_TABLE_RANGE}?的?大运')
_SELF_SPEAKER = re.compile(
    r'(?:^|[，,。；;])(?:接下来|下面|下一?[句条])?是?(?:我(?:接下来)?自己|我本人|本人)(?:来?问|的问题)[。！!\s]*$')
_BACK_TO_SELF = re.compile(r'^(?:现在|这次)?(?:(?:改问|改查|改看|改算|换回?|换到|换成|说回|问回|回到|轮到)(?:我自己|我本人|本人)|轮到我了)[，,。；;]?')
_WHEN_LUCK = r'(?:什么时候|啥时候|何时|几时|哪一?[年月日天]|几号|几月几号)'
_WHICH_LUCK = r'(?:哪一?步|什么|啥|哪一?个|第几步)'
_LUCK_PERIOD = rf'(?:{_WHICH_LUCK}大运|大运(?:是|走到?)?{_WHICH_LUCK})'
_LUCK_CHANGE = rf'(?:(?:{_WHEN_LUCK}|几岁|多少岁)(?:会|要|才)?[交换]大?运|[交换]大?运(?:时间)?是?{_WHEN_LUCK})'
_LUCK_BOUNDARY = rf'(?:下一?步)?(?:还有多久|到?{_WHEN_LUCK})(?:切换|换(?:下一?步|大?运)?|交运|结束|到期|开始)'
_LUCK_QUESTION = re.compile(
    r'(?:现在|目前|眼下|当前)?(?:我|本人)?的?(?:现在|目前|眼下|当前|正在)?'
    r'(?:处于|处在|在|是)?(?:走着?|走到)?的?是?(?:这步|这一步|下一?[次回])?'
    rf'(?:{_LUCK_PERIOD}(?:[呢啊呀，,？?。；;]*{_LUCK_BOUNDARY})?'
    rf'|大运{_LUCK_BOUNDARY}|{_LUCK_CHANGE})')
_DIRECT_PERIOD = re.compile(
    rf'(?:请|麻烦你?)?(?:帮我|给我)(?:查查?|看看?|算算?|核对)(?:一?下)?'
    rf'(?:现在|目前|眼下|当前|正在)(?:在|正)?走的?是?{_LUCK_PERIOD}[啊呢吗？?。]*')
_LUCK_SOURCE = re.compile(
    r'(?:按(?:照)?|照|用|根据)(?:我(?:自己|本人)?|本人)的?(?:存好|保存|已存|已保存)?的?(?:生辰|出生资料|资料|档案|八[字自]|命盘)')


# “我” may be the beneficiary or a possessive. Only accept an entire
# first-person phrase with an optional chart source and verb modifiers.
_SELF_BENEFICIARY = re.compile(
    rf'(?:我(?:自己|本人|(?:这个)?{_ACCOUNT_OWNER})?|本人|自己)(?:{_LUCK_SOURCE.pattern}|{_CALENDAR_METHOD}|(?:按(?:照)?|用|从|根据)(?:命?盘|八字|四柱))?'
    r'(?:再|先|重新|直接|顺便|按月|逐月|按年|逐年)?(?:(?:好好|仔细|详细|认真|简单|具体|大概|快速|重点)地?)?')


def _prior_luck_owner_excluded(previous):
    """Resolve the omitted subject from the latest user task, not every mention of a person."""
    import dao_context

    source = re.sub(r'(?:不|没)授权你?', '不许', previous).replace('数据', '资料')
    if dao_context._refused_source(source):
        return True
    if _SELF_SPEAKER.search(previous) or _BACK_TO_SELF.match(previous):
        return False
    subject = _reading_people(previous)
    return reading_barrier(previous) == 'other' or bool(re.search(
        r'(?:聊|问|看)(?:我的?)?他(?=[，,。！？]|$)|(?:让|手机给)(?:我的?)?他'
        r'|(?:我是|现在是)他|他(?:的?(?:出生|资料|问题)|发给我的问题)'
        r'|(?:提?问|看)的人是(?!我自己|本人|我[。，,！!]|我$)|不问我自己', subject))


_PAUSE_READING = re.compile(
    r'(?:大运表?|命盘|排盘|[这那]张表)(?:的事)?(?:暂时|先)?(?:放下|放一边|搁置|不看)'
    r'|(?:先不|暂时不|不要|不用|别)(?:再|继续|接着)?(?:看|算|排|讲|分析|聊)(?:大运|命盘|运势)')


def pauses_reading(question):
    """A pause followed by another reading changes the scope, not the task."""
    text = advisory_days._QUOTES.sub('', question)
    pause = _PAUSE_READING.search(text)
    if not pause:
        return False
    rest = text[pause.end():].lstrip('了吧，,。！；; ')
    return not (_READING_TOPICS.search(rest) or _OUTLOOK_TOPIC.search(rest)
                or re.search(_OWN_SOURCE, rest) or _BACK_TO_SELF.match(rest))


def other_reading_window(nearby, bound_owner=None):
    """Remove owner lookups as pairs, retaining details supplied for the other person."""
    import dao_context

    keep = []
    owner = False
    for index, row in enumerate(nearby):
        if row['role'] != 'user':
            continue
        text = row['content']
        pair = nearby[index:index + 2]
        if len(pair) == 2 and pair[-1]['role'] != 'assistant':
            pair = pair[:1]
        # Direct profile readbacks do not have a personal_readings row.
        # Check the deterministic reply too. Free-form questions vary.
        readback = len(pair) == 2 and re.search(
            r'档案中的生日是|你的日主是|你保存的出生地是|出生时间是当地|保存的出生地经度是|'
            r'记录的时区是|你在设置里填的排运性别是|你的用户名是', pair[-1]['content'])
        proxy = (_prior_luck_owner_excluded(text) or _NEXT_QUOTE.search(_after_proxy(text))
                 or dao_context._PAIR.search(text))
        owner = row is bound_owner or readback or (not proxy and (
            _READING_TOPICS.search(text) or _own_outlook(text) or dao_context._OWN_LOOKUP.fullmatch(text)
            or re.search(r'(?:我(?:自己|本人)?|本人)(?:的|哪天|什么时候|哪年)?(?:生日|出生|档案|个人资料|用户名)', text)
            or re.search(r'(?:我(?:自己|本人)?|本人)(?:是|生于|出生于)?\d{2,4}年[^。！？,，]{0,12}(?:出生|生的)', text)
            or owner and _elliptical_reading(text)))
        if not owner:
            keep.extend(pair)
    return keep


def single_luck_request(question, routes):
    """Only refine a proposed lifetime table after the normal owner/task checks."""
    if (routes.get('reading_action') not in ('schedule', 'new') or routes.get('reading_focus') != ['luck']
            or routes.get('chart_request') != 'self' or routes.get('route') != 'personal'):
        return False
    text = re.sub(r'\s+', '', question).rstrip('呢啊呀吗嘛，,？?。；;')
    if birth := _BIRTH_YEAR_REPLY.match(text):
        text = text[birth.end():]
    if routes.get('direct_period') and _DIRECT_PERIOD.fullmatch(text):
        return True
    text = _BACK_TO_SELF.sub('', text)
    # Do not search past an unknown speaker, quoted instruction or birth claim.
    text = re.sub(r'^(?:请问?|麻烦你?|能否?|可以|我想知道)?(?:帮我|给我)?', '', text)
    source = _LUCK_SOURCE.match(text)
    if source:
        text = text[source.end():].lstrip('，,')
    text = re.sub(r'^(?:核实|核对|算算?|看看?|查查?)(?:一?下(?![次回]))?[，,]?', '', text)
    return bool((source or re.search(r'我|本人', text)) and _LUCK_QUESTION.fullmatch(text))


def reading_plan(question, routes, prior, previous_mode):
    """Accept only a scope/action. Get all pillars and period evidence locally."""
    if single_luck_request(question, routes):
        return dict(routes, reading_action='new'), None
    action = routes.get('reading_action')
    # The semantic route already selected the owner's chart. A bare
    # personal/self proposal still needs a period when the user explicitly
    # asked to use that record. A life decision alone grants no access.
    if (not action and routes.get('route') == 'personal' and routes.get('chart_request') == 'self'
            and _LUCK_SOURCE.search(question) and mentions_period(question)
            and light_dialogue.life_choice(question) and not re.search(r'简历|履历|履职|面试材料', question)):
        return dict(routes, reading_action='new', reading_focus=personal_focus(question, {}, [])), None
    # A clarification of the period may precede the first actual chart.
    # The current turn must itself name the owner, period and reading task.
    if (action == 'continue' and not prior and routes.get('route') == 'personal'
            and routes.get('chart_request') == 'self' and routes.get('reading_focus') == ['month']
            and _own_outlook(question, month_request=True)):
        return dict(routes, reading_action='new'), None
    # chart_answer may substitute the previous question for an elliptical
    # follow-up. Resolve a requested move before that substitution.
    if (prior and action in ('continue', 'apply', 'verify', 'new')
            and routes.get('route') == 'personal' and routes.get('chart_request') == 'self'
            and not _report_only(question)):
        from advisory_context import continued_month
        month = continued_month(question, prior)
        if month and (action != 'new' or not _MONTH_WORD.search(period_text(question))
                      or re.search(r'改[看成为问]|换[看成为]|沿用|上次|刚才', question)):
            return dict(routes, reading_focus=['month'], _continued_month=month), prior
    period = _period_intent(question)
    current = _CURRENT_OUTLOOK.fullmatch(question) or period == 'self'
    explicit = (_CHART_REQUEST.fullmatch(question) or _DAILY_READING.fullmatch(question)
                or current or asks_personal_reading(question))
    if explicit:
        routes = dict(routes, route='personal', chart_request='self')
        if current:
            routes.update(reading_focus=['luck', 'year'], period_reference='active')
        elif _CHART_REQUEST.fullmatch(question):
            routes.update(reading_focus=['chart'])
        return routes, None
    # A period can refine an accepted personal reading, never authorize one.
    if (period == 'implicit' and action == 'new' and routes.get('route') == 'personal'
            and routes.get('chart_request') == 'self'):
        routes = dict(routes, reading_focus=['luck', 'year'], period_reference='active')
    if (action or prior) and _report_only(question):
        return {'route':'chat', 'chart_request':'none'}, None
    if prior and (action in ('continue', 'apply', 'verify') or _RECALCULATE.fullmatch(question)
                  or _RESUME_CALCULATION.match(question)
                  or (previous_mode == 'tianji' and _expand_reading(question))):
        # Explicit new dates are resolved by personal_focus and the existing
        # calendar code. An elliptical continuation inherits the actual scope.
        if not mentions_period(question) and not _PERSONAL_RESULT.search(question):
            routes = dict(routes, reading_focus=prior['focus'])
        return dict(routes, route='personal', chart_request='self',
                    reading_action=action if action in ('apply', 'verify') else 'continue'), prior
    if action and action != 'new':
        return {'route':'chat', 'chart_request':'none'}, None
    return routes, None


# A first-person sentence inside a message belongs to its author. Look at
# the requested operation outside the message before considering model fields.
_EDIT_TEXT = re.compile(
    r'润色|改写|改(?:一?下)?标点|改错|校对|纠错|断句|缩写|扩写|缩短到|精简(?:这|到|成)|翻成|译成|转成文字|'
    r'换[个种](?:说法|表达)|造句|仿写|续写|(?:改|变)成.{0,8}(?:语气|口吻|问句|陈述句|人称)|'
    r'(?:这段|这句|措辞|表达|语气|句子|文案|台词).{0,10}(?:通顺|得体|自然|怎么改|合适吗|改一改)')
_MESSAGE_SOURCE = re.compile(
    r'(?:发来|发给我|转来|传来|转发|留言|转达|转述|原话|写道|捎个?话|托我问|让我问|代问)'
    r'|(?:^|[，,。；;])(?!(?:我|请|想|麻烦|帮|替|再|只|直接|现在|那|换|改问|回到|说回))'
    r'[一-鿿]{2,10}?(?:问我|想问|想知道)(?=[，,:：]|我|自己|本人|「」|生日|出生|档案|八字|日主)'
    rf'|(?:{_OTHER_OWNER}|[小老阿][一-鿿])(?:在[^，。！？]{{1,6}})?(?:想|请我)?(?:问|咨询|想知道)'
    r'|(?:说|问|发|写|回)(?:了|的)?(?:一句|一条)?[：:\s]*「」')
_PROFILE_TOPIC = re.compile(
    r'出生|生辰|生日(?!蛋糕|礼物|快乐|祝福)|档案|用户名|账号名|登录名|性别|是男是女|时区|经度|'
    r'历法|闰月|时辰|日主|日元|日干|[年月日时三四]柱|八字|干支|个人资料|基本信息|我.{0,5}(?:填|存|录入)的')


_OWN_CHART_TASK = re.compile(
    rf'(?:^|[，,。；;])(?:请你?|帮我|给我|麻烦你?|我想|想|就|只|还[是要]|再|继续|这次|先)*'
    rf'(?:{_LOOK}|排排?|推演|翻(?:一?翻|阅)?|参照|对照|按(?:照)?|用|结合|根据|从|照){_OWNER}(?:本命盘|命盘|八字|四柱|盘(?=[上里，,。！？!?；;]|$|看|查|问|推|算|说|讲|分析|解读))')
_PERIOD_MODIFIER = re.compile(
    rf'{_LOOK}|{_LIFE_TOPIC}运势?|{_LIFE_TOPIC}|{_CALENDAR_OUTLOOK.pattern}|{_OWNER}|'
    r'公历|阳历|自然月|整月|全年|整个|照旧|不变|还是|继续|接着|时间|月份|年份|改为|改成|换成|换到|改到|'
    r'怎么样|如何|怎样|咋样|好不好|[那就再先按用只换改想说讲聊是的份吧呢啊呀，,。！？!?；;\s]')


def _period_refinement(text):
    """Only a date and reading modifiers can fill a still-open period slot."""
    text = period_text(text)
    rest, months = _MONTH_WORD.subn('', text)
    rest, years = _YEAR_WORD.subn('', rest)
    if months > 1 or years > 1 or _PERIOD_MODIFIER.sub('', rest):
        return None
    return 'month' if months else 'year' if years else None


def _pending_personal(nearby):
    """Recover a user instruction only. Assistant prose never supplies a chart or a date."""
    import dao_context

    for end in range(len(nearby), 1, -2):
        user, reply = nearby[end-2:end]
        if user['role'] != 'user' or reply['role'] != 'assistant':
            break
        text = user['content'].strip()
        if (reading_barrier(text, nearby[:end-2]) or ordinary_request(text) or pauses_reading(text)
                or dao_context._STOP.search(text) or dao_context._refused_source(text)
                or _proposal_scope(text, None) in ('relay', 'withhold', 'text_task', 'foreign')):
            break
        if (asks_personal_reading(text) or _OWN_CHART_TASK.search(text)
                or _CHART_REQUEST.fullmatch(text) or _CURRENT_OUTLOOK.fullmatch(text)):
            return True
        # Defining a term in the previous request preserves that request,
        # but cannot supply a new subject, time period or computed result.
        gloss = re.fullmatch(r'(?:对|嗯|是的|没错)?[，,]?(?:我(?:说|指|提到)的|所谓的?)[“「]?([一-鿿]{2,8}?)[”」]?(?:指的?|就)?是[^？?。！!；;]+[。！!]?', text)
        if (gloss and end >= 4 and nearby[end-4]['role']=='user'
                and gloss[1] in nearby[end-4]['content']):
            continue
        if not (_period_refinement(text) or re.fullmatch(
                rf'(?:只|先|按|就|还是|用|看|说|聊)*(?:公历|阳历|自然月|{_LIFE_TOPIC})(?:算|为准)?[吧。！!]*', text)):
            break
    return False


def _proposal_scope(active, prior):
    """A proposed operation cannot itself supply the task or its subject."""
    task = _single_task(active)
    outside = advisory_days._QUOTES.sub('「」', task)
    source = r'(?:账号|账户|档案|资料|生辰|生日|个人信息)'
    if re.search(rf'{source}(?:先|暂时|这次)*{_DENY}{_ACCESS}|{_DENY}{_ACCESS}(?:我的?)?{source}', outside):
        return 'withhold'
    # Attribute the quoted clause to its author, not an independent request
    # after its closing delimiter. Account refusals apply to the whole turn.
    _, closed, tail = outside.rpartition('「」')
    if closed and re.search(rf'(?:{_LOOK}|核对|核实|确认|复核|排|用|按)(?:一下|下)?{_OWNER}', tail):
        outside = tail
    elif not closed:
        for part in reversed(re.split(r'[，,。！？!?；;]', outside)):
            if _BACK_TO_SELF.match(part):
                outside = outside[outside.rfind(part):]
                break
    if _EDIT_TEXT.search(outside) or draft_request(active) or shape_knowledge.text_task(active):
        return 'text_task'
    if _MESSAGE_SOURCE.search(_reading_people(outside)):
        return 'relay'
    if chart_questions.annual_comparison(outside) or chart_questions.is_derived(outside):
        return 'reading'
    if _PROFILE_TOPIC.search(outside):
        if re.search(rf'(?:{_OTHER_OWNER}|[小老阿][一-鿿]|我[舅姨姑叔爷奶])的?(?:{_PROFILE_TOPIC.pattern})', outside):
            return 'foreign'
        if re.search(r'(?:先不|别再?|不用)(?:说|谈|提|聊).{0,4}(?:档案|生日|出生|资料)', outside):
            return 'withhold'
        if re.search(r'(?:在哪[里儿]?|如何|怎么)(?:才能|可以|能|去)?(?:查看?|看|改|填|设置|删|录入)|'
                     r'(?:是|填|改)谁的|怎么(?:才能|可以)?(?:找到|打开)入口', outside):
            return 'ordinary'
        return 'profile'
    if (_OWN_CHART_TASK.search(outside) or _DIRECT_PERIOD.fullmatch(outside)
            or _READING_TOPICS.search(outside) or _OUTLOOK_TOPIC.search(outside)
            or light_dialogue._READING.search(outside) or light_dialogue._READING_CUE.search(outside)
            or _GX_DETAIL.search(outside) or _GX_SCORE.search(outside) or _METHOD.search(outside) or _BACK_TO_SELF.match(outside)
            or re.search(r'顺不顺|顺吗|会不会顺|好不好过|顺利|手气|发财|财气|运道|有福|会不会旺|旺我|运好|运差|'
                         r'走背字|走霉运|吉凶|吉日|择日|起运|交运|换运|喜忌|桃花|姻缘|贵人|正缘|'
                         r'好日子|有戏|时来运转|适合|前景|走势|转机|旺不旺|走运|能成|时机|宜不宜', outside)
            or re.fullmatch(rf'(?:{_LOOK})?(?:我|我的)?{_RECENT}(?:咋样|如何|怎么样|顺吗)[呢啊呀？?。]*', outside)
            or _period_intent(outside) or _own_outlook(outside)
            or re.search(_LIFE_TOPIC, outside) and mentions_period(outside)):
        return 'reading'
    if advisory_days._DAY_MOVE.search(outside) or prior or continues_topic(re.sub(r'^(那?)我', r'\1', outside)) or _elliptical_reading(outside):
        return 'followup'
    return 'ordinary'


def classify(question, nearby, profile, calendar_now, daily_fortune, card_time, *,
             resumed, test_chart, missing_birth, model_json, catalog, previous_mode=None, app=False,
             reading_tools=False, prior=None, owner=None):
    barrier = scope = refinement = None
    if app and not test_chart:
        owner = owner or resolve_reading_owner(question, nearby)
        barrier = owner.barrier
        scope = _proposal_scope(feng_shui.active_request(question), prior)
        if (reading_tools and not barrier and not resumed and scope in ('ordinary', 'followup', 'reading', 'profile')):
            task = _single_task(feng_shui.active_request(question))
            period = _period_refinement(task)
            if period and (_own_outlook(task) or prior or _pending_personal(nearby)):
                refinement = period
                scope = 'followup'
            elif period and nearby and scope == 'followup' and not re.search(_OWNER, task):
                # A bare date after an unrelated exchange cannot start a chart.
                scope = 'ordinary'
            elif _OWN_CHART_TASK.search(task) and not re.search(r'大运|起运|交运|换运', task):
                scope = 'reading'
                if _MONTH_WORD.search(period_text(task)):
                    refinement = 'month'
        if scope == 'ordinary' and daily_fortune and re.search(r'首页|主页|简报|宜忌', question):
            scope = 'card'
        if barrier or scope in ('relay', 'text_task', 'ordinary', 'withhold', 'foreign'):
            reading_tools = False
        if barrier == 'other' or scope in ('relay', 'text_task', 'withhold', 'foreign'):
            profile = daily_fortune = None
            nearby = other_reading_window(nearby)
    # Direct personal result requests need no model paraphrase. Other questions retain semantic routing.
    factual = direct_reading_question(question)
    routes = local_intent(question, nearby) if app and not (resumed or test_chart) else None
    if (resumed or not nearby) and factual:
        routes = {'route':'personal','reading_focus':['favorable']}
    if routes is None:
        saved_pillars = (profile or {}).get('pillars') or {}
        available = [k for k in ('year','month','day','hour') if reading_context.valid_pillar(saved_pillars.get(k))]
        routing = ROUTING
        if app and not test_chart:
            routing += ('\n先结合说话人和上下文判定是否需要隔离账号。借用账号的另一人发问用 account_context=guest，'
                        '替别人转述第一人称问题用 relay，明确禁止使用账号资料用 withhold，需要个人解读却分不清对象用 unclear。'
                        '这些情况只回 JSON，不调用工具。本人描述与别人有关的经历、询问自己的运程、普通聊天都省略此字段。')
        if app:
            routing += ('\n普通聊天若在选餐、选饮料、选食材或询问忌口，JSON 另给 meal_for。'
                        '结合 recent，以谁实际吃喝为准，本人用 self，代别人用 other，明确询问本人饮食偏好用 recall。'
                        '说“帮我”未必是自己吃。拒用偏好、创作、讲知识和仅提到食物时用 skip，其余任务省略此字段。')
        if light_dialogue.incident(outlook_task(question) if app else question):
            routing += ('\n只担心一次意外有无预兆时选 chat。另问自己这阵子的运或承接前文求解读时按所问判断。'
                        '若是台词或翻译、代写，仍按原任务标 text_task。')
        if previous_mode:
            domain = '命理等专业解读' if previous_mode == 'tianji' else '普通对话'
            routing += ('\n本会话上一次完成的是' + domain + '，仅在省略式追问时参考。'
                        '优先听本轮最后有效的诉求。纠正误会、拒绝解读、只求安慰或只问现实办法时选 chat，'
                        '不要沿用前文的命盘、风水或简报任务。')
        if feng_shui.spatial_question(question):
            routing += '\n' + feng_shui.SPACE_GUIDE
        if test_chart == 'selected':
            routing += ('\n这里是测试会话，四柱已由测试者在页面上选定。说“这个八字”“他”“她”并请求解盘时，'
                        '默认指选定的盘，按 personal、self 路由。明确另一个人、翻译、代写、通用术语除外。'
                        '问某年每个月的运势，reading_focus 同时选 year、month。')
        if missing_birth:
            routing += ('\n询问本人的运势简报、分数、宜忌、命盘、生辰核或承接自己的个人分析时，'
                        '标记 chart_request=self 和 route=personal，即使没有可用的四柱。')
        recent_turns = [{'role':r['role'],'content':r['content'][-650:]} for r in nearby]
        if daily_fortune:
            routing += ('\n另给 asks_daily_fortune 布尔值。仅当询问本人当前首页简报、今天的运势分数、今日宜与不宜，'
                        '或承接当天本人的这份简报追问时为 true。泛问今日运势、GX 排名、其他日期、他人、翻译或无关事项填 false。'
                        'recent 中 same_card_day 为 false 表示往日对话；不能把往日的分数或简报指代为今天的。')
            zone = ZoneInfo(daily_fortune['timezone'])
            for row, message in zip(recent_turns, nearby):
                if message.get('at'):
                    moment = instant(message['at']).astimezone(zone)
                    row['same_card_day'] = ((moment + timedelta(hours=1)).date() ==
                                            (card_time + timedelta(hours=1)).date())
        payload = {'question':question,'recent':recent_turns,'calendar_now':calendar_now,
                    'profile_saved':bool(profile),'available_pillar_positions':available,
                    'catalog':[{'id':r['id'],'chapter':r['chapter'],'scope':r['scope']} for r in catalog]}
        if app and reading_tools:
            payload['reading_tools'] = True
            if prior:
                payload['prior_reading'] = prior
            routing += ('\n若 request_reading 可用，用户要解读本人的盘，含从命理看遭遇、时机或运势，优先调用它（new）。有 prior_reading 且仍问本人，'
                        '延续或细化用 continue，明确要求把建议落实成做法才用 apply，要求复核用 verify。'
                        '询问本人各步大运年表或分年龄排列大运时，调用 schedule，焦点为 luck。'
                        '中途问过术语不改变讨论对象。再次查本人排运时核实档案，不要求重复提供。'
                        '单纯汇报进度、倾诉仍返回 chat JSON。工具不可用或其他任务仍返回 JSON。'
                        '换题、拒用、仅求安慰或现实措施、第三人、翻译代写、普通计算均不继承本人命盘。')
        routes = model_json(routing, payload, 'routing')
    if app and not routes.get('route'):
        # An empty result should use the same narrow fallbacks as a neutral one.
        routes = dict(routes, route='chat')
    route=routes.get('route')
    subject = routes.get('chart_request')
    active = feng_shui.active_request(question)
    text_task = (scope == 'text_task' or subject == 'text_task' or shape_knowledge.text_task(active)
                 or (route == 'chat' and bool(routes.get('delivery_language'))))
    if not text_task and app and draft_request(active):
        text_task = True
    if not text_task:
        casual = app and (light_dialogue.incident(active) or light_dialogue.life_choice(active))
        if casual and light_dialogue.writing_task(active):
            text_task = True
        elif app or route == 'chat':
            text_task = bool(ongoing_translation(question, (r['content'] for r in reversed(nearby) if r['role'] == 'user')))
    if app and not test_chart and routes.get('account_context', 'normal') != 'normal':
        return dict(route='chat', chart_request='other', account_context=routes['account_context'],
                    delivery_language=routes.get('delivery_language')), False, text_task
    # Apply the account boundary before any early return to the ordinary writer.
    if app and text_task and not test_chart:
        # A stale tool call carries no authority over material being rewritten.
        return dict(route='chat', chart_request='text_task',
                    delivery_language=routes.get('delivery_language')), False, True
    # Room layout does not use a natal account. Keep this independent
    # operation available after excluding an attributed quotation.
    if (scope in ('relay', 'foreign') and route == 'feng_shui'
            and not feng_shui.excluded(question)):
        return dict(route='feng_shui', chart_request='other'), False, False
    if scope == 'foreign' and barrier != 'other':
        if route == 'profile' or subject == 'self':
            return dict(route='chat', chart_request='other', account_context='withhold'), False, False
        return dict(route='chat', chart_request='other'), False, False
    if scope in ('relay', 'withhold'):
        return dict(route='chat', chart_request='other', account_context=scope), False, False
    if not text_task and not test_chart:
        task = _single_task(active) if app else question
        switched = task != active or _BACK_TO_SELF.match(task)
        active = advisory_days.active_text(task)
        if app:
            if _PROFILE_EDIT.match(active):
                return {'route':'chat', 'chart_request':'other', 'setup_requested':True}, False, False
            if barrier == 'theory':
                return {'route':'theory', 'chart_request':'none'}, False, False
            if (_END_READING.search(active) or barrier == 'other'
                    or (barrier == 'ordinary' and _OTHER_TASK.search(active))):
                return {'route':'chat', 'chart_request':'other'}, False, False
            if (refinement and route in ('personal', 'chat') and subject != 'other'
                    and not (routes.get('delivery_language') or routes.get('setup_requested'))):
                return {'route':'personal', 'chart_request':'self', 'reading_focus':[refinement],
                        'reading_action':'continue' if prior else 'new'}, factual, False
            # A profile reply bypasses the writer. It needs its own affirmative
            # field request even if the proposal says the account is the target.
            if route == 'profile' and (barrier or subject == 'other' or scope != 'profile'):
                if scope == 'reading' and not barrier and subject != 'other':
                    routes = {'route':'chat'}
                    route, subject = 'chat', None
                else:
                    return dict(route='chat', chart_request='other', account_context='withhold'), False, False
            proposes_account = (route == 'personal' and subject != 'other' or subject == 'self'
                                or routes.get('asks_daily_fortune') or routes.get('reading_action'))
            if proposes_account and (scope == 'ordinary' or barrier == 'ordinary') and not resumed:
                if light_dialogue.life_choice(active) or light_dialogue.incident(active):
                    return dict(route='chat', chart_request='other'), False, False
                return dict(route='chat', chart_request='other', account_context='withhold'), False, False
            own = (_own_outlook(active) or (not re.search(r'大运|起运|交运|换运', active)
                   and ((scope == 'reading' and _OWN_CHART_TASK.search(active))
                        or (_METHOD.search(active) and asks_personal_reading(active)))))
            if subject == 'other' and own and not switched and re.search(rf'{_LOOK}{_OWNER}', active):
                previous = next((r['content'] for r in reversed(nearby) if r['role'] == 'user'), '')
                switched = _OTHER_TASK.search(previous)
            if (reading_tools and not barrier and own and not advisory_days._QUOTES.search(question)
                    and (subject != 'other' or switched)
                    and (route != 'personal' or subject != 'self' or routes.get('reading_action') == 'schedule')
                    and not (routes.get('delivery_language') or routes.get('setup_requested'))):
                return {'route':'personal', 'chart_request':'self', 'reading_action':'new',
                        'reading_focus':personal_focus(active, {}, nearby)}, factual, text_task
        if (app and routes.get('reading_action') in ('new', 'schedule') and not _BACK_TO_SELF.match(question)
                and re.search(r'大运|交运|换运', question)):
            previous = next((r['content'] for r in reversed(nearby) if r['role'] == 'user'), '')
            # A direct request can omit the subject after ordinary conversation.
            # Preserve a previously named chart owner until the speaker changes.
            if _DIRECT_PERIOD.fullmatch(question):
                if previous and _prior_luck_owner_excluded(previous):
                    return {'route':'chat', 'chart_request':'other'}, factual, text_task
                routes = dict(routes, direct_period=True)
        if (advisory_days.accessory_for_other(active)
                or (advisory_days.OTHER_PERSON.search(active) and
                    (route == 'chat' or advisory_days.other_date_mentioned(question)))):
            routes = dict(routes, chart_request='other')
    return routes, factual, text_task


def select_chart(question, nearby, routes, test_chart):
    """Resolve a lab selection separately from the App account boundary."""
    route = routes.get('route')
    # A tester may be reading a third person's chart intentionally selected
    # in the editor. Never relax the App's own-vs-other account boundary.
    named = re.search(r'这.{0,9}(?:八字|8字|命盘|生辰|四柱)|这张盘|已保存的.{0,5}生辰',question)
    topic = re.search(r'运势|流年|流月|大运|年运|性格|原生家庭|婚姻|婚恋|感情|夫妻|格局|财运|事业|子女|第一胎|哪一?年',question)
    referring = re.search(r'他|她|这个人|此人|此命',question)
    foreign = re.search(r'另一个|另外一|换个人|对方的(?:八字|生辰)|(?:我|他|她)的?(?:朋友|同事|家人|对象|伴侣|爸|妈|父亲|母亲|儿子|女儿|哥|弟|姐|妹|老婆|老公|丈夫|妻子)',question)
    resume = re.search(r'之前的问题|刚才的问题|用.{0,6}已保存|按.{0,5}刚才.{0,6}(?:八字|8字|盘|生辰)',question)
    if test_chart=='different' and (named or topic or resume or route=='personal'
                                     or re.search(r'出生|生辰|生人|农历|阴历|八字|四柱',question)):
        return None, '我还不能确认聊天中提到的生辰和上方测试盘是同一人。请点「调整」，选择「按出生信息排盘」或「直接填八字」并保存，再问这位的情况。原有对话会保留。'
    if (test_chart=='selected' and (not foreign or named) and not re.search(r'不想算|不要算|不分析|不看盘',question)
            and (resume or _ANNUAL_QUERY.fullmatch(question.strip()) or (_BY_MONTH.search(question) and (topic or _MONTH_FOLLOW.fullmatch(question.strip()))) or
                 (topic and (named or referring)) or
                 (named and re.search(r'分析|解读|算算|测算|看一下|看看',question)))):
        route, subject = 'personal','self'
        routes = dict(routes,route=route,chart_request=subject,selected_chart=True)
        if resume and not (_YEAR_WORD.search(question) or _BY_MONTH.search(question) or _MONTH_WORD.search(question)):
            prior = next((r['content'] for r in reversed(nearby) if r['role']=='user'
                          and (_BY_MONTH.search(r['content']) or '运势' in r['content'])),None)
            if prior:
                question = prior + '（按当前选定的测试盘解读。）'
    return routes, question


@dataclass(frozen=True)
class ReadingIntent:
    route: str
    routes: dict
    day_lookup: bool
    period_question: str | None
    followup: str | None
    mechanism: str | None


def reading_intent(question, nearby, routes, route, subject, text_task, factual, observation_context):
    # Recheck a challenged daily reading against this turn's observation, even
    # when the old assistant mistakenly said only the natal chart was available.
    day_target = None if (text_task or subject == 'other' or _PERSONAL_RESULT.search(question)
                          or _GX_DETAIL.search(question)) else requested_flow_day(question,nearby,routes)
    recheck = bool(day_target and ((_DAY_LOOKUP.search(question) and re.search(r'排|算|不知|没|为何|为什么',question))
                                   or _FLOW_QUESTIONED.search(question)
                                   or routes.get('checks_flow_day') is True))
    if day_target:
        previous = day_target['content']
        focus = [k for k,expr in _NARRATIVE_PERIODS.items() if expr.search(question)]
        if 'day' not in focus:
            focus.append('day')
        routes = dict(routes, reading_focus=focus)
        if day_target.get('at') and re.search(r'今天|今日|本日', previous):
            reference_zone = observation_zone(observation_context) or ZoneInfo('Asia/Shanghai')
            prior_day = instant(day_target['at']).astimezone(reference_zone).date()
            previous = re.sub(r'今天|今日|本日', prior_day.isoformat(), previous)
    own_reading = (not text_task and subject != 'other' and
                   ((subject == 'self' and route in ('personal', 'chat'))
                    or _SELF_TOPIC_REQUEST.fullmatch(question.strip())
                    or _ANNUAL_QUERY.fullmatch(question.strip())
                    or (route=='chat' and _MONTH_FOLLOW.fullmatch(question.strip()) and
                        (_BY_MONTH.search(question) or '流月' in question or _MONTH_WORD.search(question)) and
                        any(r['role']=='user' and (_YEAR_WORD.search(period_text(r['content'])) or _BY_MONTH.search(r['content']))
                            for r in nearby[-6:]))
                    or _DAILY_READING.fullmatch(question.strip()) or day_target))
    if own_reading:
        route = 'personal'
    elif route == 'chat' and not text_task and subject != 'other':
        # Rescue only whole questions, never a term embedded in a quote or personal story.
        text = question.strip()
        theory = _TERM_QUESTION.fullmatch(text)
        if theory or _FORTUNE_REQUEST.fullmatch(text) or _CHART_REQUEST.fullmatch(text):
            route = 'theory' if theory else 'personal'
    elif route in ('personal','profile') and (text_task or subject == 'other'):
        route = 'chat'
    mechanism = None
    topic = routes.get('shape_topic')
    if (isinstance(topic,str) and topic in shape_knowledge.TOPICS and not routes.get('delivery_language')
            and not shape_knowledge.DECLINE.search(question) and not shape_knowledge.text_task(question)
            and not shape_knowledge.other_science_question(question)):
        mechanism = topic
    followup = None if recheck or text_task or subject == 'other' else result_followup(question,routes,nearby)
    if followup == 'basis':
        route = 'personal'
        routes = dict(routes,reading_focus=['favorable'])
    # A life question is not a chart reading just because it is about the user.
    if route=='personal' and not own_reading and not followup and not factual and not (_CHART.search(question) or _GX_DETAIL.search(question)):
        continues_chart = _FOLLOW.search(question) and any(_CHART.search(r['content']) or _GX_DETAIL.search(r['content']) for r in nearby[-2:])
        if (not continues_chart and not any(expr.search(question) for expr in _NARRATIVE_PERIODS.values())
                and not (routes.get('reading_focus') and any(_CHART.search(r['content']) for r in nearby[-2:]))):
            route='chat'
    if route not in ('chat','theory','personal','profile'):
        route = 'theory' if _CHART.search(question) and _TERM.search(question) else 'chat'
    return ReadingIntent(route, routes, bool(day_target and _DAY_LOOKUP.search(question)),
                         previous if recheck else None, followup, mechanism)
