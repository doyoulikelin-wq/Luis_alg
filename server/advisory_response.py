"""Build answer instructions and validate provider output for both JSON and SSE."""
import json
import re
from itertools import islice

import advisory_days
import classics_search
import dao_context
import dietary_preferences
import feng_shui
import position_verifier
import reading_context
import shape_knowledge
import usage_meter
from advisory_citations import CitedProse, quotation_to_verify, quote_options
from advisory_prompts import (GREETING, PERSONA, RENLI, RENLI_CHAT, PROFESSIONAL, READING_LEAD, READING_STYLE,
                              JSON_REPLY, TEXT_REPLY, _LANGUAGE_DELIVERY)
from storage import Fault

_SETUP_PATH = '右上角设置图标 → 生辰资料'
_DRAFT_FACTS = '\n代写、改写只用给定事实，不补时间、期限、理由或承诺，不擅自带入私事。'
_HOW = r'(?:怎么|怎样|如何|咋)'
_ASK_WORDING = re.compile(
    _HOW + r'(?:[和跟对向].{1,8}(?:[讲说]|开口|拒绝)|拒绝(?!被)|婉拒|回绝|'
    r'回(?:复|[他她]|对方|人家|消息|(?=$|[呢啊好才])))(?![我他她]?的)|'
    r'(?:回信|消息|[句的]话).{0,6}' + _HOW + r'[写说]|[帮替]我回(?:复|[句条个一他她])|'
    r'(?:^|[句段]能?)回(?:人家|对方|[他她])(?:的话$|一?句)')
_RECOUNT = re.compile(r'(?<![想请])问我|[跟对]我[讲说]|听[说到见]|刚问|记[得不]|来着|[问说][过了]|你猜|'
                      r'(?<![跟和对向])[他她](?:[说问]|帮我|是?' + _HOW + r')')
_NUM = r'[\d一二两三四五六七八九十百千万]'
_ITEM = r'(?:[份套盒袋箱包瓶件支张本]|个?名额)'
_COST = re.compile(r'预算|单价|[点些少]钱|' + _NUM + r'[元块]')
_STOCK = re.compile(_NUM + _ITEM + r'|每' + _ITEM + _NUM)
_ASK_ALLOCATION = re.compile(
    _HOW + r'(?:买|选|分配?|搭配|凑|下单|算)(?=$|[才最更呢好给每])|'
    r'[买选]哪|(?<![就才想])(?:[买订花选分要给差各共剩]|每人|最[多少]).{0,4}(?:几|多少)(?!都).{0,3}[呢好吗]?$|'
    r'够不够(?=$|[\d分买用付呢啊])|够.{0,8}吗$|[买选].{1,8}(?:还是|行吗)|能不能.{0,8}买|'
    r'(?:帮我|给[我个]).{0,8}(?:分配|方案|选|买法)|推荐哪')

# Keep the object with the verb so “不用给他们合个盘” keeps its negation.
_PAIR_TOPIC = re.compile(r'(?:[帮给替](?:[我他她][们俩]?|两个人))?(?<![结配])合(?:[个個]|一下)?[盘盤](?!面)'
                         r'|合婚|八字匹配|两组八字|两张命盘')
_PAIR_STOP = re.compile(r'换个?话题|先停|吐槽|只想说说|[不别][想要用再]?[算看]了|代写|改写|改成|台词|还记得|转述')
_PAIR_REPORT = re.compile(r'[“「『"]|让我|跟我说|(?<![我你说])说(?!说|明|$)|(?:他|她|朋友|同事|对方)们?告诉我')
_PAIR_DETAIL = re.compile(
    r'出生(?:时间|日期|地|城市|证|记录|资料|信息)|生辰资料|生日.{0,4}[阴阳农公]历|年月日|估填|\d{4}年\d+月\d+[日号]|'
    r'(?:知道|缺|少|没有|没填|不清楚)(?:具体|一个)?的?(?:时间|几点|时辰|时柱|八字)|'
    # Asking for a date, not for a birthday gift or celebration.
    r'(?:问|查|需要|补|填|缺|拿到|不给|[不只想]知道|推|算).{0,12}(?<!过)(?:生日|生辰|出生年月)(?:[吗呢吧呀啊了]*$|就够)|'
    r'(?:生日|生辰)[我也还]*(?:得|要|需|能|可|没|不).{0,6}(?:问|记|知道|清楚|告诉|推|算)|'
    r'还有什么要补|哪些能看|(?:照|按|从)这(?:个|些)能')
_PAIR_FOLLOW = re.compile(
    r'(?:[那这](?:会儿)?)?还?(?:(?:缺|差|需?要我?(?:补充?|准备|提供)?|能看出?)(?:什么|哪些)(?:信息|资料|条件)?|'
    r'(?:另外?一[个位]|对方)(?:不清楚)?|反过来|反着看|谁看谁|[这那]样算(?:靠谱|准)|(?:我俩)?能(?:不能)?先?[看算])[呢吗啊呀吧]*')


class InvalidJSONAnswer(Fault):
    """A completed answer was empty or could not be parsed as JSON."""


def dedupe(rows):
    found=set(); result=[]
    for row in rows:
        k=(row.get('book'),row.get('chapter'))
        if not all(isinstance(label,str) and label.strip() for label in k):continue
        k=tuple(label.strip() for label in k)
        if any(re.search(r'电子(?:版|原行|录文|工作录文)|服务器|第\s*\d+\s*[页行]|https?://|[A-Za-z0-9_-]+-L\d+',
                         label) for label in k):continue
        if k not in found:
            found.add(k);result.append({'book':k[0],'chapter':k[1]})
    return result


_ASKS_FOR_DATA = re.compile(r'(?:请先|请|麻烦|需要你|要你|希望你|能否|方便|愿意|不妨|可以先|可以去|可以把|请把|把你|先去|先把|告诉我|给我|提供|填写|填上|补全|补上|补充).{0,18}(?:生日|出生|生辰|生时|时辰|四柱|资料|信息|档案)|(?:生日|出生.{0,6}|生辰|出生时辰|时辰|资料|信息|档案).{0,14}(?:告诉我|发给我|给我|填一下|补一下|是什么[吗呢？?]|在哪里[？?])')
_INVITES_CHART = re.compile(r'(?:愿意|要不|不妨|可以|要是|如果想).{0,20}(?:把盘|发盘|排一盘|给我.{0,4}(?:盘|生辰)|把.{0,5}(?:盘|生辰|八字).{0,8}(?:发|给|拿来))|(?:盘|生辰|八字).{0,3}(?:发过来|发给我|给我看)|不想给也')
_RESULT_CLAIM = re.compile(r'(?:你(?:的命盘|的命局|本命|的个人喜用|的喜用神?)?|命局)(?:应(?:该)?|宜|要|需要|更|偏|是|为|属)?(?:喜|忌|补|以|属)[金木水火土]|(?:你的|本命的|此刻的)(?:喜用神?|用神)(?:就是|是|为|应取)[金木水火土]')
_HOUR_UNKNOWN_NOTE = re.compile(r'(?:时柱|时辰|出生时间).{0,7}(?:未知|不详|不明|不清|还没|没填|未填|不确定)|(?:不知|没有|缺少|没填|缺).{0,5}(?:时柱|时辰|出生时间)')
_SENTENCE = re.compile(r'[^。！？!?；;\n]*[。！？!?；;\n]+')

def limited_reply(data, on_delta, *, compose):
    # For unavailable personal results screen whole clauses before display.
    # A second request for birth data must not leak even across upstream chunks.
    buffer = ''
    shown = []
    trailing = ''
    sentence_count=0
    setup_shown = hour_disclosed = False
    needs_setup = data['allow_setup_help']
    needs_hour = data['chart_limit']=='hour_unknown'
    def accept(sentence):
        nonlocal trailing, sentence_count, setup_shown, hour_disclosed
        if sentence_count>=data.get('max_sentences',100):
            return
        if _ASKS_FOR_DATA.search(sentence) or _INVITES_CHART.search(sentence):
            # A model may append a request for birth details to a valid UI path.
            # Keep just the verified navigation when the user asked for it.
            if not data['allow_setup_help'] or _SETUP_PATH.replace(' ','') not in ''.join(sentence.split()):
                return
            sentence='生辰资料入口为「'+_SETUP_PATH+'」。'
        if data.get('chart_limit')=='missing_profile' and re.search(r'三柱|[年月日时]柱|时辰|出生时间|已(?:有|知|存|填|排).{0,5}(?:柱|生辰|档案)',sentence):
            return
        if data.get('chart_limit') and re.search(r'(?:之前|刚才|上次|先前|以前|刚刚|前面).{0,10}(?:问|提过|告诉|说过|聊)|你(?:问过|提过|说过|上次|之前|刚才)',sentence):
            return
        if data.get('profile_saved') and re.search(r'(?:还没|尚未|没有).{0,3}(?:填|保存|提供).{0,3}(?:出生资料|生辰资料|生辰档案|档案)',sentence):
            return
        if data.get('brief_repeat') and re.search(r'资料|档案|三柱|四柱|出生|填|命盘|排盘|刚说|还缺|缺少|前面|之前',sentence):
            return
        if _RESULT_CLAIM.search(sentence):
            return
        if not data['allow_setup_help'] and re.search(r'设置(?:图标)?.{0,12}(?:生辰|资料|填|档案)|(?:去|打开|点开|点).{0,5}设置(?:图标)?|填(?:一下|完|好)再',sentence):
            return
        contains_path = _SETUP_PATH.replace(' ','') in ''.join(sentence.split())
        mentions_unknown_hour = bool(_HOUR_UNKNOWN_NOTE.search(sentence))
        # Keep room for the requested navigation and a required unknown-hour caveat.
        reserved = int(needs_setup and not (setup_shown or contains_path))
        reserved += int(needs_hour and not (hour_disclosed or mentions_unknown_hour))
        if sentence_count + 1 + reserved > data.get('max_sentences',100):
            return
        if not shown:
            sentence=sentence.lstrip()
        text = trailing + sentence
        visible = text.rstrip()
        trailing = text[len(visible):]
        if visible:
            shown.append(visible)
            setup_shown = setup_shown or contains_path
            hour_disclosed = hour_disclosed or mentions_unknown_hour
            sentence_count+=1
            if on_delta:
                on_delta(visible)
    def receive(chunk):
        nonlocal buffer
        buffer+=chunk
        while match:=_SENTENCE.match(buffer):
            accept(match.group())
            buffer=buffer[match.end():]
    if on_delta:
        from streaming import model_text
        model_text(PERSONA+TEXT_REPLY,data,'answer',receive)
        accept(buffer)
    else:
        message,_=compose(data,{},None)
        receive(message)
        accept(buffer)
    if needs_hour and not hour_disclosed and (shown or needs_setup):
        accept('出生时辰未知，完整的个人喜用还不能确定。')
    if needs_setup and not setup_shown:
        accept('生辰资料入口为「'+_SETUP_PATH+'」。')
    message=''.join(shown).strip()
    if message:
        return message,[]
    if data.get('chart_limit')=='hour_unknown':
        return '你的时柱未知，现有三柱还定不下完整的个人喜用。',[]
    if data['profile_saved']:
        return '你的生辰已经保存了。这次还没拿到排盘结果，没有依据判断个人喜用。',[]
    return ('只看这个时辰，还不能说你个人喜哪一行。' if data['same_limit_discussed'] else '没有本人的命盘，个人喜用还定不下来。'),[]


def _own_pair_clause(text):
    if _PAIR_REPORT.search(text):
        return False
    # A joint request (“我跟朋友想…”) isn't a report of a friend's wish.
    other = re.search(r'(?:他|她|朋友|同事|同学|对方)们?[想要]', text)
    if other and not re.search(r'我[和跟与]', text[:other.start()]):
        return False
    # In “我想问我俩…”, the second 我 belongs to the topic. In “朋友问我…”,
    # it is the recipient of someone else's question. Check who asked.
    subject, verb, _ = text.partition('问我')
    return not verb or bool(re.search(r'(?:^|我们?)(?:[想来去得要再请问]*|[替帮为].+)$', subject))


def _pair_followup(parts):
    """A second person, a clock time or a number alone can be ordinary chat."""
    text = '，'.join(parts)
    if re.search(r'(?:另一|第二)个?[人位方]|对方|两(?:个)?人', text) and re.search(
            r'资料|哪些信息|姓名|生辰|时间|填|哪几项|只记得', text):
        return True
    if re.search(r'出生|生时|时辰|时柱|钟点|零点|换日|\d[:：]\d\d', text) and re.search(
            r'记|填|估|大概|占位|跨|界|前后|哪边|两天|没|不|未知|确定', text):
        return True
    if re.search(r'匹配[分度]|图.*(?:分[数值]|得分|[\d一二三四五六七八九十]分(?!钟))', text):
        return True
    if re.search(r'(?:分[数值]|[评得]分|配对|\d+分).*(?:概率|几率|把握|可能性)', text):
        return True
    if re.search(r'时间|时刻|钟点', text) and re.search(r'估|填|随便|瞎选|猜', text):
        return True
    if re.search(r'点.{0,5}(?:估|填|随便)', parts[-1]):
        return True
    if re.match(r'(?:具体)?(?:时间|时刻|时辰|时柱|几点).{0,5}(?:不准|不知道|不清楚|不确定)', parts[-1]):
        return True
    return any(_PAIR_DETAIL.search(s) or _PAIR_FOLLOW.fullmatch(s) or shape_knowledge.FOLLOWUP.fullmatch(s)
               or shape_knowledge.MORE_DETAIL.fullmatch(s) for s in parts)


def _pair_context(questions):
    """Walk back only through consecutive user turns about the same reading."""
    if not any(_PAIR_TOPIC.search(q) for q in questions):
        return False
    for text in questions:
        if _PAIR_STOP.search(text) or shape_knowledge.text_task(text):
            return False
        # A reported remark can precede the user's own request in the same message.
        parts = [s.strip() for s in re.split(r'[，,。！？!?；;\n]', text) if s and _own_pair_clause(s)]
        topic = next((s for s in reversed(parts) if _PAIR_TOPIC.search(s)), None)
        if topic:
            if feng_shui.declines_reading(topic, _PAIR_TOPIC):
                return False
            # A mention in a story must not start a reading or lend one to a later turn.
            if dao_context._REQUEST_PAIR.fullmatch(topic) or dao_context._GROUP.search(topic):
                return True
            before, after = _PAIR_TOPIC.split(topic, maxsplit=1)
            request = not after.strip('吗呢吧呀啊') and (not before or re.search(
                r'^(?:我?想|能|请|麻烦)?(?:[帮给替]|看看|解读|分析|讲讲|按八字)|(?:想|试试|了解|能|可以|请|怎么|如何)$', before))
            return bool(request or re.match(r'[里时前的]?(?:要|需要|能|可以|得|该|还缺|怎么|如何|什么|是什|是啥|条件|资料|方法|合不合)', after)
                        or _pair_followup(parts))
        if not parts or '星盘' in text or dao_context.DECLINE_CHART.search(text) or not _pair_followup(parts):
            return False
    return False


_OPTIMUM = re.compile(r'尽(?:量|可能).{0,6}(?:[多少](?![说讲写])|省)|最省|最便宜|划算|'
                      r'最[多少].{0,5}(?:[买订花分](?:几|多少)|(?:几|多少)' + _ITEM + r')')
_SHORT_REPLY = re.compile(r'[拟写回给配][^了过，。]{0,4}(?:[句条]|回复|配文)|一句话?.{0,6}(?:拒绝|说|回|写)|帮我配文')


def _draft_condition(text, previous):
    if previous and re.fullmatch(r'[^，。！？；]{0,8}(?:[拟写回配]一?[句条]话?(?:啥|什么)?|'
                                 + _HOW + r'[回写][他她]?)(?:就好|就行)?[呢。？?]*', text):
        text = advisory_days.active_text(previous[0])
    if re.search(r'(?<![没被不])(?:拒绝|回绝|婉拒|谢绝)(?!了|过|我)|没法|无法|不(?:方便|能|想|接)|不.{1,10}(?:但|可以|改|只)', text):
        return '若要拒绝，明确说清。仅当用户给出或要求另一种选择时，把它也写进去，限一句也别省。不加条件，不假定服务能力，不替人承诺。'
    return ''


def _practical_hint(question, previous):
    """Only the current request can set a task. A follow-up may omit the quantities."""
    text = advisory_days.active_text(question)
    if re.search(r'只想说说|听我说|别帮我|想吐个?槽', text):
        return ''
    parts = [s for s in re.split(r'[，,。！？!?；;\n]', text) if s and not _RECOUNT.search(s)]
    wording = any(_ASK_WORDING.search(s) for s in parts)
    if (wording or any(_SHORT_REPLY.search(s) for s in parts)) and (hint := _draft_condition(text, previous)):
        return _DRAFT_FACTS + '沿用原来的关系。' + hint
    if wording:
        return _DRAFT_FACTS + '沿用原来的关系，不加外部条件，不替别人表态。'
    request = '，'.join(s for s in parts if _ASK_ALLOCATION.search(s) or
                       (_OPTIMUM.search(s) and re.search(r'几|多少|哪|帮我|' + _HOW, s)))
    if not request:
        return ''
    buying = re.search(r'买|订购|下单', request) and re.search(r'几|多少|哪|还是|' + _HOW, request)
    sharing = re.search(r'分[给配]|[平均]分|每[人组队]|够不够分|' + _HOW + r'分', text)
    # Only carry a prior constraint through a related or elliptical question.
    if previous and (buying or (_OPTIMUM.search(request) and re.search(r'选|组合|搭配', request))
                     or re.search(r'(?:几|多少)' + _ITEM + r'|[多少加].{0,3}' + _NUM + r'个?人', text)
                     or re.search(r'(?:各|分别|每[人组队]).{0,3}(?:几|多少)个?[呢吗]?$', request)
                     or re.fullmatch(r'那?还?(?:够不够|够吗|差多少)[呢啊？?。]*', text)):
        prior = advisory_days.active_text(previous[0])
        if not _RECOUNT.search(prior) and not re.search(r'换个?话题|只算|只问', text):
            text += '，' + prior
    distributing = sharing or re.search(r'各|容量|分[发成]|一人|给.{0,4}[人组队]|每' + _ITEM + _NUM + '+' + _ITEM, text)
    if (_COST.search(text) or (buying and re.search(_NUM, text))
            or (distributing and _STOCK.search(text))
            or (sharing and re.search(_NUM + r'个?[人组队]', text))):
        if _OPTIMUM.search(text) and re.search(r'预算|单价|[元块]|至少|最多|只能|不超|一共|总共|每[人组]', text):
            return ('\n先扣固定支出。仅当总量固定、两档中要多选高价项时，先满足必选量，用低价补足，再用余款除以每份差价向下取整求可换上限。'
                    '其余按目标比较可行组合。核对全部限制，可先列简式。首次建议就给验过的最优方案，说明为何不能再改进。无解或缺条件直说。')
        return '\n先算清数量和总价，逐一核对全部限制。首句只给可行结论，无解或缺条件就直说。验算和排除理由按需放在后面。'
    return ''


def _renli_instructions(data):
    """Use local context without copying anyone's messages into system."""
    if data.get('delivery_language') or (data.get('text_task') and shape_knowledge.text_task(data['question'])):
        return RENLI + _DRAFT_FACTS
    if not data.get('text_task') and GREETING.fullmatch(data['question']):
        return RENLI + '\n顺着这句招呼、道谢或告别简短回一句。不猜对方几点起床、正在做什么，不追问。'
    memory = data.get('memory', {})
    recent = memory.get('current_thread', memory.get('archive', []))

    def latest(role, count):
        rows = (row['content'].strip() for row in reversed(recent)
                if row['role'] == role and row.get('is_current', True))
        return list(islice(rows, count))

    if data.get('text_task'):
        text = advisory_days.active_text(data['question'])
        if _SHORT_REPLY.search(text) or _ASK_WORDING.search(text):
            return RENLI + _DRAFT_FACTS + _draft_condition(text, latest('user', 1))
        return RENLI + _DRAFT_FACTS
    system = RENLI
    # A follow-up can supply just one person's time. An old assistant guess
    # or a mention in another conversation must not set the system of reading.
    previous = latest('user', 6)
    if _pair_context([data['question'], *previous]):
        system += ('\n仅当本轮仍在谈合盘时，沿用用户指定的体系。没指定按八字看，说明一次即可，不套星盘或宫位。'
                   '分开核对已给的资料，不能从一人的八字推出另一人的生日。问还缺什么只列必要缺项。生时不明或估填，时柱留未知，只看已知部分。'
                   '不猜、不倒推，不建议用任何固定时刻占位。时间跨日或跨时辰，分开核对，别臆算。'
                   '分数只解释有依据的含义，不凭盘面断动机或关系结局。')
    elif not data.get('setup_requested'):
        system = RENLI_CHAT + _practical_hint(data['question'], previous)
    if data.get('companion_preferences'):
        system += ('\ncompanion_preferences 里确认的印象和本人原话要分清。只用来调整回应，'
                   '别主动报出或追问。以当下意愿为准，不把一时心情当性格。')
    answers = latest('assistant', 2)
    if not answers:
        return system
    if answers[0].count('先') >= 2 or len(re.findall('一下|一点', answers[0])) >= 2:
        system += '\n上次回复里有重复的铺垫词。这次从具体动作或感受说起，能省的修饰就省掉。数量、原话和必要的顺序照留。'
    if len(answers) == 2 and all(text.endswith(('？', '?')) for text in answers):
        system += '\n已经连问两轮。除非对方要你提问或确实缺必要信息，这次说完就停。'
    return system


def answer_instructions(data):
    language = data.get('delivery_language')
    professional = data['route'] in ('theory','personal') and 'chart_limit' not in data
    renli = data.get('answer_mode') == 'renli' and data['route'] == 'chat'
    system = _renli_instructions(data) if renli else PERSONA + (PROFESSIONAL if professional else '')
    if data.get('dietary_preferences'):
        if dietary_preferences.preference_recall(data['question']):
            system += ('\n本人正在询问自己的饮食偏好。根据 dietary_preferences 直接说出所问的配料、口味或变化。'
                       '问题限定某一项时，只说该项，不列其他偏好。缺少对应记录时不要猜。')
        else:
            system += ('\ndietary_preferences 是本人说过的饮食偏好，只用于选择合适的菜品和食材。'
                       '先按本轮要求选好合适的食物，回答只写用到的食材、做法或理由。'
                       '只让你选时，即使排除项出现在候选里，也只说选中的那样和它的优点，不解释淘汰原因。'
                       '用户本轮没提的忌口名称不要出现在回复中，连“不放、避开、换掉”的备注也省去。'
                       '明确要求比较或追问原因时答到所问。涉及过敏原或食品安全，直接说明相关风险。')
    if data['route'] == 'chat' and not renli and not language:
        system += ('\n日常问题直接给可执行的简短回答，先检查用户的限制和必要条件。'
                   '数量、用具和步骤要前后一致。避免引入未说明的特殊材质，盛过食物的用具仍要洗，别让生熟食混用。')
    if professional and not language:
        system += ('\n先区分是谁的说法，不猜转述者看过什么、算过什么。'
                   '盘面基础核对优先用已知字位和排盘规则，别为了佐证一般定义强行引书。'
                   '引用或转述须逐项核对本次对应原文，不把自己的延伸理解归于书中。换月以交节瞬间为准。')
        known_chart = data.get('chart_reading', {}).get('status') == 'ready'
        # Pair readings already have a verified opening. Never prepend prose to a source check.
        if ('pair_reading' not in data and not data.get('text_task')
                and (data['route'] == 'theory' or known_chart or data.get('verified_result') or data.get('native'))
                and not quotation_to_verify(data['question'])):
            system += READING_LEAD
            if known_chart:
                system += ('\n综合解读确有多个主题才分节，节间空一行。用每段开头的判断点明主题，'
                           '无需单列标题。只问一点就只答这一点。')
        if re.search('性格|心理|习惯|动不动|忍不住|纠结|老是|我总|慢热|怕别人|敏感',data['question']):
            system += ('\n实际感受、反应先后以本人自述为准。传统取象只作解释角度，别拿盘面印证经历。'
                       '要举例就说一个能分辨不同解释的观察点，不要求对方作答。')
    checks = None
    if (not language and data.get('calendar_now') and data['route'] == 'chat'
            and not data.get('text_task') and not shape_knowledge.text_task(data['question'])
            and re.search(r'日历|公历|几月|几号|哪天|日期|哪一天|几日|节气|春节|除夕',data['question'])):
        checks = {'calendar':data['calendar_now'], 'calendar_only':True}
    if professional and not language:
        positions = data.get('position_checks',{}).get('字位',{})
        checks = {'pillars':list(positions.get('已知柱',{}).values()),
                  'calendar':data.get('calendar_now',{}), 'pair':data.get('pair_reading')}
        if positions:
            times = positions.get('外来流层',{})
            checks['flow'] = {k:times[name]['柱'] for k,name in zip(
                ('year','month','day','hour'),('流年','流月','流日','流时')) if name in times}
            system += ('\n以下只供核对，正文只写与所问有关的判断和理由。以本轮字位和历表核对相应时段。'
                       '十干表供换算，实际出现哪些字以已知柱为准。转述的干支和十神按柱位、日主查表。'
                       '明面五行看天干和地支本属，藏干另计。透干须在天干见到该字。时柱未知就保留未知。'
                       '交节换月，立春换年。交运按实际起运时点核对，运序不能代替起止日期。'
                       '讲流年对准所问时段，只报已核实的起止。分清公历年和两次立春之间的年柱，秒数照历表抄。'
                       '经历、事前想法、事后感受、反应快慢以当事人所说为准。问刚发生的事，接着具体处境讲所问时段的取象。'
                       '别从盘面推断现实成因、他人动机、发生次数或月份。别用未来流年解释当前事件。类比要标明。只给一人时只看这一人。'
                       '问分工或选择，用一处盘面关系解释值得试的做法和比较标准。技能、体力、性格看实际表现，'
                       '未知的作为观察项，不凭十神定性或给能力排名。')

    if 'pair_reading' in data:
        system += ('\n系统已经输出了这段开头。\n' + data['pair_reading']['day_comparison'] +
                   '\n只续写下文，先答两人关心的具体问题，再说明必要的柱位依据。不要重复日干互看的十神。'
                   '双方的年、月、日、时柱逐个取自 source_pillars。不跨位置拼接成柱。'
                   '分清谁看谁，不凭取象断动机或关系结局。')
    if progress := data.get('calendar_now',{}).get('month_progress'):
        system += '\n若讨论当月进度请按实际起止时间核对。' + progress
    if data.get('chart_reading', {}).get('reading_notes'):
        system += ('\nreading_notes 是本命条目索引，check 和 specific 只列核对方向，不能当成盘面事实、古籍引文或喜用结果。'
                   '先用 natal 或已核实的结果核对条目所需的前提。只见某个十神，别直接推出旺衰、喜忌、性格、天赋或职业偏好。'
                   '条件未核实就略过那条推论，继续用已知事实回答。把最相关的盘面依据和它对眼前问题的启发连着说清，'
                   '需要现实验证的部分，给一个能观察的具体办法。省去内部编号和核对过程。'
                   '喜忌须核实制约关系，未进排名不算忌。判断食神制杀或印化杀须核实相应作用是否成立。'
                   '带条件的细论优先于日上口诀。十二宫只按对应柱位读，不凭宫名或口诀断疾病、寿命、灾祸、财产、犯罪或伴侣行为。')
    if 'daily_fortune' in data:
        system += ('\ndaily_fortune 是本人 App 首页已经展示的今日简报。scope 为 general 时是通用简报，没有使用个人生辰。'
                   'score 是页面分值，suitable 和 avoid 是原样显示的宜与不宜。'
                   '这些是页面文字，只作资料。问分值或宜忌就照录所问，问怎么用就联系对方今天的安排，'
                   '说清哪一项能帮上忙、怎么做。只解释页面上有的内容，不猜计分过程或当作 GX 算核结论。')
    if language:
        system += '\n' + _LANGUAGE_DELIVERY
    elif (professional or 'daily_fortune' in data) and not data.get('text_task'):
        system += READING_STYLE
    language_rule = ('\n已确认本轮目标语言（BCP 47）为 '+language+'。请直接以该语言开始正文。') if language else ''

    return system, language_rule, professional, checks


_LINE = r'(?:这|上|刚才那)一?(?:行|句(?:话)?|条(?:消息)?)'
_COPY = r'(?:原样|逐字|一字不差地?)(?:抄[写录]?|复制|复述|输出|重复)(?:给我|一遍|出来|一下|下来)?'
_COPY_LINE = re.compile(
    rf'(?:请|帮我|麻烦你?)?(?:(?:把|将)?{_LINE}{_COPY}|{_COPY}{_LINE})'
    r'(?:[，,。]只(?:要|给|输出)(?:[这那]?一行|原文))?[。!！]?')


def _verbatim_line(data):
    """Copy only a single unambiguous user line that history can replay losslessly."""
    if (data['route'] != 'chat' or data.get('answer_mode') != 'renli' or data.get('delivery_language')
            or not _COPY_LINE.fullmatch(data['question'].strip())):
        return None
    memory = data.get('memory', {})
    rows = feng_shui.current_thread(memory)
    if not rows or feng_shui.text_agreement(memory):
        return None
    # A substantive reply could itself be the line the user means.
    if rows[-1]['role'] == 'assistant' and re.fullmatch(r'(?:好[的啊]?|收到[了]?|嗯嗯?)[。！!~～]?', rows[-1]['content']):
        rows = rows[:-1]
    if not rows or rows[-1]['role'] != 'user':
        return None
    from streaming import plain_text
    line = rows[-1]['content']
    # Longer current_thread snippets may have been cropped by storage.memory.
    if len(line) > 1500 or len(line.splitlines()) != 1:
        return None
    # Only a labelled, single quotation has delimiters we can safely remove.
    if label := re.match(r'原[文句]\s*(?:[是为]\s*[:：]?|[:：])\s*', line):
        quoted = re.fullmatch(r'(?:“([^“”]+)”|「([^「」]+)」|"([^"]+)")[。.]?', line[label.end():])
        if not quoted:
            return None
        line = quoted[quoted.lastindex]
    if plain_text(line) == line:
        return line


def _profile_requested(question):
    """An ordinary follow-up is not consent to resend the account's birth details."""
    text = re.sub(r'\s+', '', question)
    return bool(dao_context._OWN_LOOKUP.fullmatch(text) or dao_context._authorizes_account(text)
                or re.fullmatch(r'(?:现在)?(?:重新|继续)使?用(?:我|本人)的?(?:档案|生辰资料|命盘|八字)[吧。！!]*', text)
                or re.fullmatch(r'我(?:刚刚?|已经)?(?:在设置里?|把生辰资料)(?:填|改|更新)(?:过|好了?|完了?)[，,。]'
                                r'(?:请你?)?(?:接着|继续|再)(?:看看?|查|核对)(?:一下)?(?:前面|刚才|上次|之前)'
                                r'的?[这那]?个?(?:问题|资料|档案)[吧。！!]*', text))


# Match whole, direct assertions only. A quoted, conditional or explained change
# of mind is not an unsupported withdrawal.
_EARLIER = ('刚才', '之前', '前面', '上一轮', '上次')
_LAYER = r'(?:大运|流[年月日时])'
_READING_CONTEXT = re.compile(
    rf'命盘|八字|日主|四柱|{_LAYER}|[{reading_context._STEMS}][{reading_context._BRANCHES}][年月日时]')
_RETRACT = re.compile(
    r'我?(?:算错|说错|判断错)了?[，,]我?收回(?:前面|刚才|之前|原来)的?(?:说法|判断|结论|建议)'
    rf'|我?把(?:命盘|八字|盘面|{_LAYER})[^，,。！？\n]{{0,10}}(?:说|讲)得?(?:有点)?(?:太满|太绝对|过头)了?')
_LAYERS = rf'{_LAYER}(?:[、和及]{_LAYER}){{0,4}}'
_REPORTED = re.compile(
    rf'我?把({_LAYER})(?:说|写|报|算|看)(?:成|作|为)(..)了?(?:[，,]我?(?:算|说|报|写)错了?)?')
_CURRENT = {'流年': '今年', '流月': '本月', '流日': '今[天日]', '流时': '此刻', '大运': '当前'}
_ABSENT = r'(?:还|尚)?(?:没有?|未)(?:拿到|核实|排(?:出来?)?|查到)'
_MISSING_LAYER = re.compile(
    rf'(?:这次|本轮|这轮|目前|现在)?我?{_ABSENT}(?:你的?)?({_LAYERS})(?:干支)?'
    rf'|(?:你的?)?({_LAYERS})(?:干支)?(?:这次|本轮|这轮|目前|现在)?{_ABSENT}')


_NATAL_SLOT = {name: key for key, name in reading_context._POSITIONS.items()}
_MASTER = ('日主', '日干', '日元')
_FIELD = '|'.join((*_NATAL_SLOT, *_MASTER, *reading_context._PERIOD_LABELS.values()))
_VALUE = rf'[{reading_context._STEMS}][{reading_context._BRANCHES}{reading_context._ELEMENTS}]?'
_REQUEST = r'(?:请|麻烦|能不能)?你?(?:再?帮我)?(?:再|重新)?(?:核[对实]|复[核查]|校验|确认|确定)(?:一下|下|一遍)?'
_TARGET = rf'(?P<owner>我(?:本人|自己)?的?|本人的?)?(?P<field>{_FIELD})(?:(?:是不是|是否为){_VALUE})?'
_SINGLE_CHECK = (re.compile(_REQUEST + '[，,]?' + _TARGET), re.compile(_TARGET + '[，,]?' + _REQUEST))
_PRIOR_FACT = re.compile(rf'(?:核对过了，)?你的({_FIELD})(?:是|为|[：:])({_VALUE})(?:，和上一答一致)?[。！!]?')


def _natal_facts(data, positions):
    """Each checked slot has a preferred display value and equivalent spellings."""
    pillars = data['chart_reading'].get('natal', {}).get('pillars', {})
    recorded = positions.get('已知柱', {})
    facts = {}
    for label, slot in _NATAL_SLOT.items():
        pillar = pillars.get(slot, {}).get('ganzhi')
        if reading_context.valid_pillar(pillar) and recorded.get(label[0], recorded.get(label, pillar)) == pillar:
            facts[label] = (pillar,)
    if (data.get('saved_profile') or {}).get('hour_known') is False:
        facts['时柱'] = ()
    if '日柱' in facts:
        stem = facts['日柱'][0][0]
        full = stem + reading_context._ELEMENTS[reading_context._STEMS.index(stem) // 2]
        facts.update(日主=(full, stem), 日元=(full, stem), 日干=(stem, full))
    return facts


def _fact_receipt(data, prior, periods, checks):
    """Answer a closed, single-field check from this turn's chart, before generation."""
    question = re.sub(r'\s+', '', data['question']).rstrip('吧吗呢。？！!?')
    request = _SINGLE_CHECK[0].fullmatch(question) or _SINGLE_CHECK[1].fullmatch(question)
    claim = _PRIOR_FACT.fullmatch(prior.strip())
    if not request and not claim:
        return
    positions = data.get('position_checks', {}).get('字位', {})
    natal = _natal_facts(data, positions)
    if claim and claim[2] in natal.get(claim[1], ()):
        # CitedProse also preserves a quoted opening in an open-ended follow-up.
        checks['confirmed_natal'] = claim.groups()
    # An elliptical check can only inherit a single direct assertion, never
    # the subject of a quoted, conditional or multiple-field answer.
    if request:
        label = request['field']
    elif claim and re.fullmatch(_REQUEST, question):
        label = claim[1]
    else:
        return
    previous = claim[2] if claim and (claim[1] == label or claim[1] in _MASTER and label in _MASTER) else None
    if request and not request['owner'] and not previous:
        return
    if label in periods:
        layer = positions.get('外来流层', {}).get(label, {})
        if layer.get('柱', periods[label]) == periods[label]:
            return f'本次核对的{label}是{periods[label]}。'
        return
    if label not in natal:
        return
    if not natal[label]:
        return '出生时辰未确定，暂时无法核实时柱。'
    value = natal[label][0]
    if previous in natal[label]:
        return f'核对过了，你的{label}是{value}，和上一答一致。'
    if previous and (label in _MASTER and previous[-1] not in reading_context._BRANCHES
                     or label in _NATAL_SLOT and reading_context.valid_pillar(previous)):
        return f'上一答把你的{label}说成了{previous}，应更正为{value}。'
    return f'核对过了，你的{label}是{value}。'


def _review_claims(data, checks, emit):
    question = data['question']
    if (data['route'] not in ('personal', 'theory') and data.get('answer_mode') != 'renli'):
        return
    if (data.get('text_task') or data.get('delivery_language') or data.get('chart_limit')
            or data.get('pair_reading') or shape_knowledge.text_task(question)
            or _COPY_LINE.fullmatch(question.strip()) or _ASK_WORDING.search(question)
            or _SHORT_REPLY.search(question) or feng_shui.text_agreement(data.get('memory', {}))):
        return
    chart = data.get('chart_reading', {})
    known = {}
    for name, period in chart.get('periods', {}).items():
        pillar = period.get('pillar', {}).get('ganzhi')
        if (name in reading_context._PERIOD_LABELS and period.get('status') == 'ready'
                and name not in chart.get('unavailable_periods', ()) and not period.get('requested_period')
                and not period.get('windows')
                and not (name == 'luck' and chart.get('requested_other_luck')) and reading_context.valid_pillar(pillar)):
            known[reading_context._PERIOD_LABELS[name]] = pillar

    rows = feng_shui.current_thread(data.get('memory', {}))
    prior = rows[-1]['content'] if rows and rows[-1]['role'] == 'assistant' and rows[-1].get('is_current', True) else ''
    receipt = None
    if data['route'] == 'personal' and checks and chart.get('status') == 'ready':
        receipt = _fact_receipt(data, prior, known, checks)
    if receipt or known or _READING_CONTEXT.search(prior):
        verify = re.search(r'核实|重算|核对|复查|说错|算错|不对|有误|纠正|你确定|是不是错|你记错', question)
        return _ClaimReview(known, prior, checks, emit, verify, receipt)


class _ClaimReview:
    """Hold candidate sentences only. Ordinary text can stream from the first chunk."""
    def __init__(self, known, prior, checks, emit, verify, receipt):
        self.receipt = receipt
        self.known, self.prior, self.checks = known, prior, checks
        self.emit, self.verify = emit, verify
        self.fallback = None
        self.pending = self.spacing = ''
        self.inside = False
        self.shown = self.changed = False

    def check(self, text):
        line = text.rstrip().rstrip('。！!')
        if self.known and (missing := _MISSING_LAYER.fullmatch(line)):
            labels = re.split('[、和及]', missing[1] or missing[2])
            if all(label in self.known for label in labels):
                return '本次所查' + '，'.join(f'{label}为{self.known[label]}' for label in labels) + '。'
        prefix = line.removeprefix('我')
        if self.prior and prefix.startswith(_EARLIER):
            tail = next(prefix[len(p):] for p in _EARLIER if prefix.startswith(p))
            if report := _REPORTED.fullmatch(tail):
                label, claimed = report.groups()
                actual = self.known.get(label)
                if actual and reading_context.valid_pillar(claimed) and claimed not in self.prior:
                    # The earlier answer must itself positively state the checked value.
                    now = _CURRENT[label]
                    if re.search(rf'(?:^|[。！？\n])\s*(?:(?:{now})的?{label}|{label}|{now})'
                                 rf'(?:是|为|[：:])?{actual}{label[-1]}?(?=[。！,，\n]|$)', self.prior):
                        self.fallback = f'核对过了，{label}是{actual}，和上一答一致。'
                        return ''
            elif not self.verify and _RETRACT.fullmatch(tail):
                if self.checks and any(position_verifier.check_sentence(s, self.checks)
                                       for s in re.split(r'(?<=[。！？\n])', self.prior)):
                    return text
                return ''
        return text

    def render(self, chunk, *, final):
        chunk, self.pending = self.pending + chunk, ''
        output = []
        for piece in re.split(r'(?<=[。！？!?\n])', chunk):
            if not piece:
                continue
            end = final or piece[-1] in '。！？!?\n'
            if not self.inside:
                start = piece.lstrip()
                prefix = start.removeprefix('我')
                if not end and len(start) < 48 and (self.known or self.prior and (
                        prefix.startswith(_EARLIER) or any(p.startswith(prefix) for p in _EARLIER))):
                    self.pending = piece
                    break
                reviewed = self.check(start) if len(start) <= 48 else start
                if reviewed != start:
                    self.changed = True
                    piece = piece[:len(piece) - len(start)] + reviewed if reviewed else ''
            self.inside = not end
            output.append(piece)
        return ''.join(output)

    def feed(self, chunk, *, final=False):
        text = self.spacing + self.render(chunk, final=final)
        if not self.shown:
            text = text.lstrip()
        visible = text.rstrip()
        self.spacing = text[len(visible):]
        if visible:
            self.shown = True
            self.emit(visible)

    def finish(self, message):
        if self.pending:
            self.feed('', final=True)
        if self.emit and not self.changed:
            return message
        self.inside = self.shown = False
        result = self.render(message, final=True).strip()
        if not result and self.changed:
            # Only a verified fact can replace a complete answer.
            result = self.fallback or message.strip()
            if self.emit:
                self.emit(result)
        return result


def compose(data, sources, on_delta, on_progress, *, model_json):
    if not sources and (line := _verbatim_line(data)):
        if on_delta:
            on_delta(line)
        return line, []
    if (data.get('answer_mode') == 'renli' and data['route'] == 'chat'
            and 'saved_profile' in data and not _profile_requested(data['question'])):
        data = {k: v for k, v in data.items() if k != 'saved_profile'}
    if on_progress:
        # A catalogue entry alone does not mean the writer has a passage to read.
        passages = dedupe(row for row in sources.values() if row.get('quote')
                          and row.get('source_kind') in classics_search.SOURCE_KINDS)
        if passages:
            on_progress('reading', passages)
        else:
            on_progress('composing')
    system, language_rule, professional, checks = answer_instructions(data)
    if data.get('profile_saved') and not data.get('text_task') and 'saved_profile' not in data:
        system += ('\n账号已有生辰档案，本轮只传保存状态。不要推断用户没有填写、索要重填或要求上传排盘截图。'
                   '闲聊不主动提档案，解释术语时不从前文推算个人日期。')
    review = _review_claims(data, checks, on_delta)
    if review and review.receipt:
        if on_delta:
            on_delta(review.receipt)
        return review.receipt, []
    if review and on_delta:
        on_delta = review.feed
    # Use short turn-local handles for archive record identifiers. GX result
    # handles (such as natal_0) also occur inside native and retain their names.
    if any(k.startswith(('gx-', 'tx-')) for k in sources):
        sources = {(f'S{n}' if k.startswith(('gx-', 'tx-')) else k): value
                   for n, (k, value) in enumerate(sources.items(), 1)}
        data = dict(data, evidence=sources)
    options = quote_options(sources)
    if options:
        data = dict(data, quote_options=options)
    require_source = sources and bool(quotation_to_verify(data['question'])) and data['route']=='theory'
    missing_basis = '这处说法，我还没有找到能直接印证的篇章。'
    import streaming

    # One format repair for the whole write, including a restarted writer after
    # a transport failover. Never start a second write after visible output.
    scope = streaming._writer_scope.get()
    retry = False
    call = None

    def write(rule, emit=None):
        nonlocal call
        previous = usage_meter.last_call()
        try:
            if emit is None:
                return model_json(system + rule, data, 'answer')
            return streaming.model_text(system + rule, data, 'answer', emit)
        finally:
            call = usage_meter.last_call()
            if call is previous:
                call = None
            elif retry and call is not None:
                call['format_retry'] = True

    def invalid_format(error, *, repair=True):
        nonlocal retry
        error.model_issue = 'invalid_format'
        usage_meter.record_issue(call, 'invalid_format', 'stop')
        turn = streaming._turn.get()
        if (not repair or retry or (scope and scope.get('answer_format_retry'))
                or (turn and (turn.visible or not turn.allow_takeover))):
            raise error
        retry = True
        if scope is not None:
            scope['answer_format_retry'] = True

    result = None
    month = data.get('chart_reading',{}).get('periods',{}).get('month',{})
    if on_delta is None and any(row.get('solar_months') for row in month.get('windows',[month])):
        # Collect the same checked text as iOS. A long monthly response in a
        # JSON string can cost a second full generation if the JSON is empty.
        on_delta = lambda chunk: None
    if on_delta is None:
        try:
            result = write(JSON_REPLY + language_rule)
        except Fault as error:
            # Legacy chart writers can signal an unreadable response without a
            # typed fault. Never recover a transport rejection or failed tool.
            issue = getattr(error, 'model_issue', None)
            chart_format = (error.code == 'model_response' and issue is None
                            and data.get('chart_reading', {}).get('status') == 'ready')
            if not (chart_format or (isinstance(error, InvalidJSONAnswer) and issue in (None, 'invalid_format'))):
                raise
            invalid_format(error)
        else:
            message = streaming.plain_text(result.get('answer')) if isinstance(result, dict) else None
            ids = result.get('source_ids', []) if isinstance(result, dict) else []
            if not isinstance(ids, list) or (sources and any(not isinstance(i, str) or i not in sources for i in ids)):
                invalid_format(Fault(502, 'model_response', '模型返回的依据无法核对，请重试。'), repair=False)
            if not isinstance(message, str) or not message.strip():
                # A supplied, wrongly typed evidence-bearing answer stays a
                # contract error. Never reinterpret the field as cited prose.
                invalid_format(Fault(502, 'model_response', '模型答复不完整，请重试。'),
                               repair=not sources or message is None or isinstance(message, str))
        if retry:
            result = None
            on_delta = lambda chunk: None
    if result is not None:
        if require_source and not ids:
            return missing_basis,[]
        if professional or checks:
            prose = CitedProse(sources, [i for i in ids if isinstance(i,str) and i in sources], options, None, data['question'], checks=checks)
            prose.feed(message)
            message = prose.finish()
            ids = prose.citations(ids)
    else:
        if not sources:
            if professional or checks:
                prose = CitedProse({}, [], {}, on_delta, data['question'], checks=checks)
                write(TEXT_REPLY + language_rule, prose.feed)
                message = prose.finish()
            else:
                message = write(TEXT_REPLY + language_rule, on_delta)
            ids = []
        else:
            # Only IDs validated against this turn can authorize a quotation.
            header = ''
            ids = None
            prose = None
            cleaner = None
            def receive(part):
                nonlocal header, ids, prose, cleaner
                # Ignore rejected prose while the stream supplies its finish reason and usage.
                if header is None:
                    return
                if ids is None:
                    header += part
                    if '\n' not in header:
                        if len(header) > 768:
                            header = None
                        return
                    line,part = header.split('\n',1)
                    try:
                        parsed = json.loads(line.strip().strip('`'))
                    except ValueError:
                        parsed = None
                    if not isinstance(parsed,list) or not all(isinstance(i,str) and i in sources for i in parsed):
                        header = None
                        return
                    ids = parsed
                    prose = CitedProse(sources, ids, options, on_delta, data['question'], checks=checks)
                    cleaner = streaming.PlainStream(prose.feed)
                if part and (ids or not require_source):
                    cleaner.feed(part)
            format_rule = '\n第一行仅写 JSON 数组，列出本次实际使用的 evidence 键（见本轮数据）；没有用到就写 []。换行后写展示给用户的中文正文。正文只用纯文本，禁用 **、*、#、反引号、> 等 Markdown 符号，不加来源编号、JSON 或代码块。'
            format_rule += ' 可用来源键为 '+json.dumps(list(sources),ensure_ascii=False)+'。引文占位符用于正文。'
            # A malformed first line has sent no prose. One retry can safely
            # correct it without replaying any text already shown in the app.
            while ids is None:
                header = ''
                write(format_rule, receive)
                if ids is not None:
                    break
                invalid_format(Fault(502, 'model_response', '模型返回的依据无法核对，请重试。'))
                format_rule += ' 上次首行未通过核对，请从上面清单原样选键，第一行只输出其 JSON 数组。'
            if require_source and not ids:
                on_delta(missing_basis)
                return missing_basis,[]
            if cleaner is not None:
                cleaner.finish()
            message = prose.finish()
            ids = prose.citations(ids)
    if review:
        message = review.finish(message)
    if not message.strip():
        raise Fault(502,'model_response','模型未返回完整答复，请重试。')
    return message.strip(),dedupe([sources[i] for i in ids if isinstance(i,str) and i in sources])
