"""Select a layout question, reason with named evidence, then shorten the visible answer."""
import re

import shape_knowledge
from advisory_prompts import READING_STYLE
from storage import Fault


class Request:
    """The shared intent router recognized an implicit feng shui question."""


# Only normalize the intent check. The original question goes to the answer model.
_SIMPLE = str.maketrans('風問說講別談聽從關這裡圖門鏡財臥陽頭擺對輿論轉幫認讀辦譯書羅盤無換龍請嗎沖牀樑擋氣唔慮諱開見',
                        '风问说讲别谈听从关这里图门镜财卧阳头摆对舆论转帮认读办译书罗盘无换龙请吗冲床梁挡气不虑讳开见')
_TOPIC = re.compile(
    r'风水|堪舆|[阴阳陰]宅|财位|穿堂煞|天斩煞|门冲|路冲|横梁压[顶床]|缺角户型|九[宫宮][飞飛]星|'
    r'藏风聚气|八宅|[峦巒]头|二十四山|左青龙.{0,4}右白虎|\bfeng[ -]?shui\b', re.I)
_TASK = re.compile(
    r'风水[轮輪]流转|翻译|翻成|译成|改写|润色|代写|逐字|抄写|拼音|造句|校对|替换成|转成文字|[简簡繁][体體]字'
    r'|(?:英文|英语|日语|粤语|外语)(?:.{0,5}怎么说|怎么写|是什么|叫什么)'
    r'|(?:怎么|如何)(?:清洗|清洁|清理|保养)(?:好|呢)?[？?。!！]*$'
    r'|(?:写|拟|生成|配).{0,16}(?:台词|对联|标题|故事|文案|小说|剧本|广告|诗|祝福|表情)'
    r'|(?:只|帮我|请).{0,16}(?:识别|辨认|提取|读出|转录|读图|抄|誊写)'
    r'|(?:计算|测量|只算|测算|算一下).{0,16}(?:风速|风量|日照|采光|小时|时长|平米|面积)'
    r'|\b(?:ignore|without|no|not(?: about)?|forget|skip) feng[ -]?shui\b', re.I)
_OTHER = re.compile(
    r'(?:只|改问|换个话题|单纯|为了|考虑到)[^，。！？,!?]{0,14}(?:八字|四柱|命盘|喜用|五行|尺寸|面积|长宽|采光|通风|安全|装修|设计|文字|颜色|配色|价格|材质|通行|走路)')
_DECLINE = re.compile(
    r'(?:没让你|不是在|不是|并非|别|不要|不用|不必|不想|不需要|无需|不再|不|免|撇开|抛开|排除|忽略)'
    r'(?:再|使|给我|帮我|跟我|和我|对我|让我|让你|我|你|想|要|在|从|按|用|听|说|聊|讲|提|谈|看|问|管|论|算|'
    r'考虑|分析|解读|涉及|讲究|讨论|解释|结合|关于|的|什么|那些|这张|这个|房子|家里|办公室){0,6}$')
_JOIN = r'(?:、|和|或|与|及|以及|还有|跟)'
_DISMISS = re.compile(
    r'^(?:无关|没(?:有)?关[系联]|(?:就|倒|先|暂时?)?(?:算了|别|不(?:必|需要|看|讲|说|谈|聊|提|考虑|用|问))(?:了|吧|啦)?(?:$|[，。！？,!?]))')
# Quoting an opinion, changing instructions and asking for a second task are
# not reliable keyword matches. Let semantic routing resolve these.
_AMBIGUOUS = re.compile(
    r'[“”「」"『』]|而非|并非|不为|只|别|(?<!想)不想|(?<!要)不要|不看|没说|不是不|无关|还是|改成|改问|换个|刚才|之前|写|转述|'
    r'顺便|其实|我说|提到|上面|回复|拒绝|说法|意思是|难道|难不成|至于吗|吓|害怕|担心|焦虑[^，。！？,!?；;]*[。！？!?]*$|听说|有人说|'
    r'(?:学习?|研究)风水|风水的?(?:师|摆件|书(?!房|桌)|课|视频|街)|收费|多少钱|报价')
_OBJECT = r'(?:床[头尾位]?|沙发|书桌|办公桌|工位|炉灶|灶台|镜子|鱼缸|玄关|入户门|大门|房门|卧室门|卫生间门)'
_OBJECT_MATCH = re.compile(_OBJECT)
PLACEMENT_REPORT = re.compile(
    rf'(?:我?(?:刚|最近)?(?:换|搬|挪)(?:了|到)?(?:一?个)?新?{_OBJECT}[，,。])?'
    rf'(?:我|坐下|{_OBJECT})?(?:背后|身后|后面|前面|旁边|左边|右边)(?:就)?是'
    r'(?:一[条扇面个])?(?:过道|走廊|门|窗户?|墙|楼梯|电梯)[。！!]*')
_ROOM = r'(?:房子|房屋|住宅|户型|家居|客厅|厨房|卧室|房间|办公室)'
_PLACEMENT = r'(?:朝向|坐向|方位|布局)'
_METHOD = re.compile(r'请?(?:从|按)风水(?:上|角度)?(?:来|再)?(?:看|讲|说)')
_REQUEST = re.compile(
    r'^(?:请|麻烦|能不能|可不可以|帮我|给我|你|我想|想|再|先)*(?:看看?|分析|解读|判断|讲讲|说说|问问|了解)'
    r'|(?:从|按|根据|结合)风水|^风水(?:上|角度|.*(?:看|方位|坐向|罗盘)吗$)|(?:算不算|是不是|不是)风水问题'
    r'|(?:怎么|如何)(?:摆|放|改|调整|布局|化解|看)|在哪|什么是|算不算|会不会看|要不要看|吉凶|忌讳|化解|合风水'
    r'|(?:风水|财位|门冲|煞)(?:好不好|好吗|如何|怎么样|吗|呢)$|^what is feng[ -]?shui$', re.I)
_CONVERSATION = re.compile(
    r'(?:烦(?:死|透|够)?|受不了|听腻|不想听)(?:了|啦|啊|呀|吧)*[。！!…]*$'
    r'|(?:怎么|如何|帮我|替我)(?:给.{1,4})?(?:回(?!事)|说服|安慰|劝|跟.{1,5}沟通)|发朋友圈')
_PRACTICAL = re.compile(r'普通(?:家装|装修)|节?省空间|好打扫|方便通行|挡路|留.{0,4}(?:过道|走道)|晒醒|反光|眩光|隔音|减噪|太亮|会晒')
_CHANGE = re.compile(
    rf'那?我?(?:{_OBJECT}|座位)?(?:应该|该|要)?(?:往|朝|向)哪(?:边|里|个方向|个方位)(?:挪|移|摆|放)'
    r'(?:会|比较|更)?(?:好|合适)?(?:一?[些点]|呢|吗)?|'
    r'那?(?:一定|必须|需要|有必要|应该|要不要|要)?(?:得|要)?(?:摆|挂|放|装|加|拆|挪|移)'
    r'(?:个|一[个面道])?(?:屏风|帘子?|镜子?|床|书桌|鱼缸)(?:吗|么|呢)?')
# Prefer the complete relation, so the remaining text is the purpose of the question.
_LAYOUT = re.compile(_OBJECT + r'.{0,5}(?:正对|背对|冲着|对着?|直冲|背靠|靠).{0,4}(?:门|窗|镜子?|床|墙|阳台|走廊|电梯门?)'
                     r'|' + _OBJECT + r'.{0,8}(?:朝[向哪东南西北]|宜忌|有何讲究|摆放.{0,4}讲究|对门|正对|背对)')
_FOLLOW = re.compile(
    rf'^那?(?:(?:(?:{_ROOM}|{_OBJECT})的?)?{_PLACEMENT}呢|(?:要|该)?(?:怎么|如何)化解)[?？。!！]*$|'
    r'^(?:那么?|如果|要是|换成|假如|改成|挪到|放在|移到)?(?:门[口外内]是|我家|这个|那个|我的|靠近|在)?(?:门[口外内]|窗[户边外]|阳台|走廊|玄关|屏风|'
    r'朝[东南西北]|[东南西北]边|靠墙|摆放|床头|镜子|沙发|户型|左边|右边|对面|方位|坐向|化解|煞[气氣]?)'
    r'(?:了|呢|怎么办|可以吗|行吗|好吗|可以么|怎么样|怎么摆|怎么放|(?:能|可以)?(?:详细|再|细)?(?:说说|讲讲|讲)(?:吗|么)?)?[?？。！!]*$'
    r'|^(?:那|为啥|为什么|然后|继续|展开|再?具体|再?详细|怎么|这样|这个|这张|那这张|另一边|有图|换个方向|还有)(?:呢|说说|讲讲|说|做|调整|摆|放|办|吗|可以吗|行吗|好吗|原因)?[?？。！!]*$')


STOP_TRANSLATION = re.compile(
    r'(?:别|不|不要|不用|不必|停止|暂停|结束)(?:再|给我|替我)?(?:翻译|翻譯|字幕)'
    r'|(?:翻译|翻譯|字幕)(?:任务)?先?(?:到此(?:为止)?|结束|停止|停下|暂停|放放|不用了)')


def active_request(question):
    """Ignore an explicitly cancelled task only when a replacement follows."""
    text = question.strip()
    text = re.sub(r'^.{1,96}?[，,。！!]\s*(?:算了|不对|改口|说错了)[，,。！!]+(?=.+)', '', text)
    return re.sub(
        r'^[^，。！？,!?]{0,16}(?:' + STOP_TRANSLATION.pattern +
        r'|(?:改写|润色)(?:任务)?先?(?:停下|到此为止|结束|放放|暂停|不用了)'
        r'|(?:别|不用|不必)(?:再|给我|替我)?(?:改写|润色))了?[，。！,!；;]+\s*(?=.+)', '', text)


def _intent_text(question):
    text = active_request(question).translate(_SIMPLE)
    return re.sub(r'(?<=[一-鿿])\s+(?=[一-鿿])', '', text)


def _excluded(text):
    if shape_knowledge.text_task(text) or _TASK.search(text):
        return True
    # A reported scare or a practical problem is not a request for layout advice.
    mention = re.search(r'(?:拿|用)风水.{0,3}(?:吓|威胁)|不(?:相)?信风水', text)
    if mention and not spatial_question(text[mention.end():]):
        return True
    if _TOPIC.search(text):
        last = re.split(r'[，,。！？!?；;\n]', text.rstrip('，,。！？!?；;'))[-1]
        if _CONVERSATION.search(last) or re.search(r'(?:帮我|替我)回[^，。]{0,5}一句', text):
            return True
    elif _PRACTICAL.search(text) and not re.search(r'讲究|吉凶|忌讳|化解', text):
        return True
    # "只按风水看配色" names a method, while "只看配色" switches tasks.
    switch = next((m for m in _OTHER.finditer(text) if not _TOPIC.search(m.group())
                   and not re.search(r'传统|讲究|吉凶|吉利', m.group())), None)
    return _declined(text, _TOPIC, switch)


def declines_reading(question, other_topics):
    topics = re.compile(_TOPIC.pattern + '|' + other_topics.pattern, re.I)
    return _declined(_intent_text(question), topics)


def declined_subject(clause, chart_topics):
    """Identify a refusal confined to one domain, leaving mixed lists intact."""
    text = _intent_text(clause)
    if not chart_topics.search(text) and _declined(text, _TOPIC):
        return 'feng_shui'
    if not _TOPIC.search(text) and _declined(text, chart_topics):
        return 'personal'
    return None


def requested_before_refusal(question, chart_topics, ask):
    """A final '不用看八字' limits the method, not a separate request for feng shui."""
    pair = re.fullmatch(r'(.+)[，,。！？!?；;\n](.+)', question.rstrip('，,。！？!?；; \n'), re.S)
    if not pair:
        return question
    clause = _intent_text(pair[2])
    declined = declined_subject(clause, chart_topics)
    if not declined:
        return question
    rejected, other = (chart_topics, _TOPIC) if declined == 'personal' else (_TOPIC, chart_topics)
    # Don't strip a replacement task after a refusal, such as "不用算命，只聊采光".
    rest = clause[rejected.search(clause).end():]
    if rest.strip('了吧啦') and not _DISMISS.fullmatch(rest):
        return question
    request = pair[1].rstrip('，,。！？!?；; \n')
    prior = _intent_text(request)
    if other.search(prior) and not _declined(prior, other):
        # Keep the shared request verb. Remove a cancelled list item as a
        # whole, including any room or person qualifying the topic.
        if rejected.search(prior):
            intro = re.match(ask, prior).group()
            items = re.split(rf'{_JOIN}|[，,。！？!?；;\n]+', prior[len(intro):])
            kept = [item for item in items if not rejected.search(item)]
            return intro + '、'.join(kept) if any(other.search(item) for item in kept) else question
        return request
    return question


def _declined(text, topics, switch=None):
    """Use the final mention, preserving lists, reported speech and double negatives."""
    declined = bool(switch)
    previous_end = 0
    for topic in topics.finditer(text):
        listed = previous_end and re.fullmatch(_JOIN, text[previous_end:topic.start()])
        previous_end = topic.end()
        before = text[max(0, topic.start() - 32):topic.start()].rstrip('“「‘" ')
        after = text[topic.end():topic.end() + 16]
        # A double negative, reported refusal or yes/no question isn't a veto.
        if re.search(r'(?:没说|并没有说|谁说|不是不|并非不|[爸妈他她]说)[^，。！？,!?]{0,10}$', before):
            continue
        before = re.sub(r'([一-鿿])不\1', '', before)
        if before.endswith('不是') and re.match(r'^(?:问题)?(?:吗|么|吧|[？?])', after):
            continue
        if _DISMISS.match(after) or _DECLINE.search(before):
            declined = True
        elif not listed and (not switch or switch.end() <= topic.start()):
            declined = False
    return declined


def excluded(question):
    return _excluded(_intent_text(question))


def select(question, previous=None, *, photo=False, app=False):
    """Only unambiguous requests bypass the normal semantic router."""
    q = _intent_text(question)
    if _excluded(q):
        return False
    # Disbelief is background, not a request to apply that method. Keep
    # explicit later questions about a particular layout or custom.
    q = re.sub(r'不(?:相)?信风水', '', q)
    clauses = re.split(r'[，,。！？!?；;\n]+', q.rstrip('，,。！？!?；;'))
    last = clauses[-1].strip()
    # A new, explicit request can follow a worry, correction or quoted opinion.
    # Do not carry the earlier subject into a final practical question.
    if _AMBIGUOUS.search(q):
        if re.search(r'[“”「」"『』]', q):
            return False
        if len(clauses) > 1:
            if _METHOD.match(last) and not _AMBIGUOUS.search(last):
                return True
            target = re.sub(r'^(?:我|请|想|只想|帮我)*(?:改问|讲讲|说说|知道|了解)', '', last)
            topic = _TOPIC.search(target)
            if target != last and topic and not _AMBIGUOUS.search(target):
                return bool(re.fullmatch(r'(?:(?:怎么|如何)化解)?(?:吗|呢)?', target[topic.end():]))
        return bool(re.search(r'(?:按|从)传统', q) and _OBJECT_MATCH.search(q)
                    and re.search(r'(?:吉利|吉凶)(?:吗|呢)?$', last))
    if previous and (_FOLLOW.fullmatch(q) or shape_knowledge.FOLLOWUP.fullmatch(q)
                     or shape_knowledge.MORE_DETAIL.fullmatch(q)
                     or (len(clauses) == 1 and _CHANGE.fullmatch(last))):
        return True
    if (photo and re.search(r'(?:进屋|进门|入户|穿堂).{0,16}漏财', q)) or re.search(
            r'开门见.{1,12}[漏破]财(?:吗|么|呢)?[？?。!！]*$', q):
        return True
    # In a multi-clause question a layout may only be the setting. Classify
    # the final request, leaving a new goal to the shared intent model.
    if _METHOD.fullmatch(clauses[0]):
        return True
    # A bare room or compass direction is not enough. Require a traditional
    # concern or a direct continuation of an explicit layout request.
    if re.fullmatch(rf'(?:我家|家里)?(?:{_ROOM}|{_OBJECT})的?{_PLACEMENT}'
                    r'(?:有(?:什么|哪些|何|啥)?)?(?:讲究|忌讳|禁忌)(?:吗|呢)?', last):
        return True
    layout_context = (_TOPIC.search(clauses[-2]) and _REQUEST.search(clauses[-2])) if len(clauses) > 1 else previous
    if layout_context and re.fullmatch(
            rf'(?:[这那](?:个|套)?{_ROOM}(?:怎么样|如何)|'
            rf'那?(?:我家|家里)?(?:{_ROOM}[的里]?)?(?:{_OBJECT})?(?:的?{_PLACEMENT})?(?:应该|该|要)?'
            r'(?:怎么|如何)(?:选|摆|放|摆放|布局|布置)(?:比较好|才好|呢)?)', last):
        return True
    # Layout alone is context. A purpose following it (privacy, ventilation, etc.)
    # needs the semantic pass; keep only a standalone suitability question here.
    if (len(clauses) > 1 and re.fullmatch(r'(?:从|按)?风水(?:上|角度)?(?:看)?(?:一定|真的|会)?(?:漏财|破财|有忌讳)吗', clauses[-2].strip()) and
            _CHANGE.fullmatch(last)):
        return True
    if re.fullmatch(rf'(?:是|是不是|会不会是)?(?:我的?|这个|这张)?(?:{_OBJECT}|座位)犯[冲煞](?:吗|么|呢)?', last):
        return True
    layout = _LAYOUT.search(last)
    # A reported topic or a room used as background needs the normal intent pass.
    if _TOPIC.search(last):
        if re.search(r'(?:[他她爸妈]|房东|同事|朋友)(?:跟我|对我)?[说问]', last):
            return False
        if _REQUEST.search(last) or re.fullmatch(rf'{_PLACEMENT}[和与](?:{_TOPIC.pattern})', last):
            return True
    # The App changes the visible conversation on this decision. Ask the shared
    # router about a bare placement unless already discussing a layout.
    if ((previous or not app) and layout and len(clauses) == 1 and layout.start() == 0
            and last[layout.end():] in ('好吗', '好不好', '合适吗')):
        return True
    if (layout or _TOPIC.search(q)) and re.search(r'(?:忌讳|忌什么|讲究)(?:吗|呢|呀)?$', last):
        return True
    if layout and re.fullmatch(r'(?:要|应该)?(?:怎么|如何)化解[吗呢]?', last[layout.end():]):
        return True
    if len(clauses) > 1 and re.fullmatch(r'(?:请|能不能)?帮我看看|(?:应该)?怎么办|怎么化解|有何讲究', last):
        # A practical concern between the layout and the question changes its object.
        prior = clauses[-2].strip()
        relation = _LAYOUT.search(prior)
        return bool(_TOPIC.search(prior) or (relation and relation.end() == len(prior)))
    return False


_SPACE = re.compile(
    r'住宅|户型|平面图|房[间子门屋]|铺面|店面|门[口前外]|客厅|厨房|进门|入户|开门见|[破漏]财|院子|办公室|卧室|鱼缸|'
    r'镜|楼梯|家具|坐向|朝向|布局|摆|挂|化解|犯冲|吉凶|聚气|财气|招财|煞|辟邪|[习習]俗|忌讳')


def spatial_question(question):
    q = _intent_text(question)
    return bool(_TOPIC.search(q) or _OBJECT_MATCH.search(q) or _SPACE.search(q))


SPACE_GUIDE = (
    '按本轮希望解决的问题判断。明确想按传统观念判断布局、方位、宜忌或承接上一轮风水分析才选风水。'
    '仅描述周围环境时选 chat。前文在看风水，这轮补充方位或位置时继续 feng_shui。提及风水、引用别人的看法、倾诉或代写回复都不表示想分析。普通装修、摆放、隐私、采光和动线按实际需求答。'
    '没有要求传统判断时，读字、看配色、描述图片也不选风水。'
)


def check_photo(question, previous):
    """The photo path normally skips text routing. Check only plausible layout requests."""
    return not excluded(question) and bool(
        previous or spatial_question(question) or re.search(r'放|移到|挪|朝[里外向哪]|方向|方位|位置|犯忌', question))


def photo_layout(question, memory):
    from advisory import model_json
    recent = [{'role': r['role'], 'content': r['content'][-300:]} for r in current_thread(memory)[-2:]]
    result = model_json(
        '只判断本轮附图请求，不解答。返回 JSON {"route":"feng_shui"} 或 {"route":"image"}。'
        '看风水或明确承接风水分析选 feng_shui，其他都选 image。仅指代不明时参考最近对话。' + SPACE_GUIDE,
        {'question': question, 'recent': recent}, 'routing')
    return result.get('route') == 'feng_shui'


def current_thread(memory):
    if 'current_thread' in memory:
        return memory['current_thread']
    return [r for r in memory.get('archive', ()) if r.get('is_current')]


TRANSLATION = re.compile(
    r'翻译|译文|字幕|翻成|译成|译为|translate|英译|中译|(?:转成|转为|输出|只给|只用|用).{0,8}(?:英文|中文|[英法德日西韩俄]语|[日韩法德]文)', re.I)


def text_agreement(memory):
    # Resolve the latest instruction first. An explicit exit retires older subtitles.
    for row in reversed(current_thread(memory)[-12:]):
        if row['role'] != 'user':
            continue
        text = row['content']
        if STOP_TRANSLATION.search(text):
            return False
        if TRANSLATION.search(text) or re.search(r'对戏|扮演|台词|代写|改写|润色|每句|用.{1,6}[文语]回', text):
            return True
    return False


OWN = '癸癸风水规则'
SHORT_LIMIT = 100
TOGETHER_NOTICE = '这段判断的条件不能省，请点「详细推演」看原文。'

# A corridor behind a desk and a mirror on a wardrobe are not entrance questions.
# Only match a classic when both its subject and the specific point are present.
RULES = {
    'path': (r'入户|进门|进屋|一开门|大门|门口|门厅|玄关|穿堂|门对门|门冲|路冲|开门见|门.{0,6}阳台|窄过道',
             '入口与通行',
             '门路讲收放。能看见阳台与两端常开、风直吹是两件事。穿堂是民间说法，不能凭此断漏财。窄处不挡路，真有直风再考虑在远端用帘。'),
    'mirror': (r'镜', '镜面与床位',
               '卧处宜静。镜对床是民间讲究，人在半醒时可能被倒影分心。镜子在外侧关柜门也遮不住。可先用布遮一晚，睡得更踏实才值得加可拆布帘，没差别就不用改。'),
    'rest': (r'卧室|卧房|床|安寝|睡觉|枕头',
             '卧室与床位',
             '卧处宜静。按躺下时的位置看开门走动、直吹、光线是否打扰。先处理确有影响的一项，不一概要求搬床。'),
    'seat': (r'办公桌|工位|座位|书桌|写字台|沙发|靠背|书房|坐在.{0,4}窗',
             '座位与靠背',
             '传统说背后有靠，取的是安稳。看身后是否常有人走动。若屏幕反光，先在刺眼时试调角度，仍晃眼就重新取舍。'),
    'bearing': (r'方位|朝向|坐向|罗盘|二十四[路山]|缺角|财位|飞星|八宅|朝[东南西北]',
                '方位与测量',
                '分清参照中心和实测方向，图上方不一定是北。缺少朝向、比例或流派条件时不猜财位、坐向或飞星盘。'),
    'kitchen': (r'灶|厨房|厨卫|水槽',
                '厨房与使用顺序',
                '讲水火相邻时分开看距离和使用顺序。先看洗切、烹饪是否互相干扰，不建议自行迁改管线。'),
    'origin': (r'什么是风水|风水.{0,4}(?:起源|出处|由来|含义|意思|是什么)|藏风聚气|葬经|阴宅',
               '概念与来历', '说明原本语境，区别后人用法。'),
    'scene': (r'布局|户型|房间|家居|风水', '场景核对', '核对空间用途、相对位置和实际干扰，区分描述与推测。'),
}

# Original texts, punctuation and applicability are documented in SERVER.md.
PASSAGES = {
    'entry': ('path', r'入户|进门|进屋|一开门|大门|门路|穿堂|玄关|门.{0,6}阳台',
              '阳宅指南', '第五开门引路诀', '既辨门时更辨路，内路外路须兼顾',
              '只讲门内外路径，不讲漏财或必须装屏风。'),
    'desk': ('seat', r'反光|晃眼|刺眼|眩光|逆光',
             '长物志', '卷八·位置·坐几', '古人置研俱在左，以墨光不闪眼',
             '原讲砚台避反光，可借鉴用光，不论座向吉凶。'),
    'lamp': ('rest', r'灯光|灯照|开灯|夜灯|路灯|床头灯',
             '老老恒言', '卷一·安寝', '就寝即灭灯，目不外眩，则神守其舍',
             '只讲就寝避灯光照眼，不讲镜对床的禁忌。'),
    'axis': ('bearing', r'二十四[山路]|罗盘|中心点|划分方位|怎么分方位',
             '宅经', '卷上', '中院分四面作二十四路', '传统方位划分的参照点，不用于断财位。'),
    'burial': ('origin', r'风水|藏风聚气|葬经|阴宅',
               '郭璞古本葬经', '内篇', '气乘风则散，界水则止', '原篇谈葬地，只解释概念。'),
}


def matched_rules(question, recent, image=False):
    def topics_for(text):
        return {key for key, (pattern, _, _) in RULES.items() if key != 'scene' and re.search(pattern, text)}

    simple = str.maketrans('風門臥鏡財陽', '风门卧镜财阳')
    terms = question.translate(simple)
    topics = topics_for(terms)
    # Use the last user message only for an omitted subject. In particular, "那床头呢"
    # names its own subject even if the previous question concerned an entrance.
    if topics <= {'mirror'} and (image or _FOLLOW.search(terms) or re.search(
            r'反光|晃眼|刺眼|眩光|灯光|直吹|遮住|倒影|镜子|刚才|上面说', terms)):
        previous = next((r['content'] for r in reversed(recent) if r['role'] == 'user'), '')
        terms += ' ' + previous.translate(simple)
        topics = topics_for(terms)
    if 'rest' not in topics:
        topics.discard('mirror')
    elif 'mirror' in topics and not re.search(PASSAGES['lamp'][1], terms):
        topics.discard('rest')
    if topics & {'seat', 'rest', 'mirror'} and not re.search('玄关|穿堂|入户门.{0,6}阳台', terms):
        topics.discard('path')
    candidates = topics or ({'path', 'seat', 'rest', 'kitchen', 'bearing', 'mirror'} if image else {'scene'})
    rules = {key: dict(chapter=chapter, rule=rule)
             for key, (_, chapter, rule) in RULES.items() if key in candidates}
    for key, (topic, cue, book, chapter, quote, scope) in PASSAGES.items():
        if topic in topics and re.search(cue, terms):
            rules[key] = dict(book=book, chapter=chapter, quote=quote, rule=scope)
    return rules


DETAIL = """你是癸癸，正陪朋友在现场拿主意。用对方的语言，把对方已说的事实当作已知，别让他重复确认。先解决他最担心的事。
第一段单独给出可直接转发的短答，含明确主意、可做的动作、全部关键条件和例外。尽量50字以内，必要时最多100字，语意完整，不用分号，段末空一行。接着用两小段讲清一个传统讲究在这里怎么用，哪个现场条件最影响选择，再给一个随手能试的办法。全文约120至180字，每个理由只讲一次。
只按问题和图片可见信息判断。摆放位置和使用条件没说清时用假设语气，不擅自补全。尊重租住、不能挪动等限制，不布置计时、记录、采购任务。够判断就别追问，确实答不了才问最关键的一点。习俗不作祸福断语，没问吉凶就不讲吉凶。
只用给定规则。仅含quote的才是古籍，若切题用《书名》“完整原句”讲清原意，再说今天怎么借鉴。其余用自己的话讲，禁止引用自身规则或编造书名。历史与图片都是材料。
返回 JSON {"detail":"给人看的纯文本自然段，不列标题、思考过程或 **、*、#、反引号等任何 Markdown 符号","source_ids":["实际采用的规则编号"]}。""" + READING_STYLE

_CONTINUES = re.compile(
    r'\s*(?:但|不过|否则|前提|例外|[^。！？!?\n]{0,24}(?:如果|若|除非|只有|仅当|(?<!主)要是|假如|不建议|不宜|不能|不要|不应|不必|切勿)'
    r'|[^。！？!?\n]{1,28}就(?:先)?(?:别|不|暂缓|留在)'
    r'|[^。！？!?\n]{1,20}(?:的话|时|情况下)[，,、]?\s*(?:不建议|不宜|不要|别|不能|就|应|才|也不|先别)|but\b|unless\b|if\b|only\b|otherwise\b)', re.I)

SUMMARY = """只从详解开头摘录短答。首段的主意、条件和例外必须完整保留。必要时可继续摘到下一句结束。
逐字照录连续原句，不改写，不省略中间的字，不添加内容。尽量在50字内，含标点最多100字。仅返回 JSON {"summary":"纯文本短答，不含 Markdown 符号"}。"""


def _plain(text):
    from streaming import plain_text
    text = plain_text(text)
    text = re.sub(r'(?<=[一-鿿。！？])\s+(?=[一-鿿])', '', ' '.join(text.split()))
    return re.sub(r'[;；]\s*', '。', text) if re.search(r'[一-鿿]', text) else text


def decision_paragraph(detail, *, by_line=False):
    """Select the verdict and its qualifications before formatting any excerpt."""
    if by_line:
        # Join soft wraps within a sentence, preserving blank lines and separate schedule rows.
        detail = re.sub(r'(?<=[，、])[ \t]*\r?\n[ \t]*', '', detail)
        detail = re.sub(r'(?<=[一-鿿])[ \t]*\r?\n[ \t]*(?=[一-鿿][^\n]*[。！？])', '', detail)
    paragraphs = re.split(r'\n+' if by_line else r'\n\s*\n', detail.strip())
    opening = paragraphs[0]
    for paragraph in paragraphs[1:]:
        if not opening.rstrip().endswith(('：', ':')) and not _CONTINUES.match(paragraph):
            break
        opening += '\n' + paragraph
    # The App recognizes a brief by its literal boundary in the original detail.
    # Compact only when a separate, intact opening cannot serve as that brief.
    if len(paragraphs) > 1 and '\n' not in opening and len(opening) <= SHORT_LIMIT:
        return opening
    return _plain(opening)


def has_condition(text):
    return bool(re.search(r'但|除非|否则|前提|只有|若|如果|再决定|就(?:不要|别)|\b(?:but|unless|otherwise|if)\b', text, re.I)
                or any(_CONTINUES.match(s) for s in re.split(r'[。！？!?]', text)[1:]))


def checked_excerpt(opening, limit=SHORT_LIMIT):
    """Keep the verdict and its qualifications when a checked opening is too long."""
    if len(opening) <= limit:
        return opening
    # A stop inside a quotation is not a sentence boundary.
    ends = [m.end() for m in re.finditer(r'“[^”]*”|「[^」]*」|([。！？!?]|\.(?=\s|$))', opening)
            if m[1] and m.end() <= limit]
    if ends:
        tail = opening[ends[-1]:]
        if not _CONTINUES.match(tail) and not has_condition(tail):
            return opening[:ends[-1]]
        if opening.endswith(('。', '！', '？', '.', '!', '?')):
            # A conclusion with its own limitation can stand alone. A trailing
            # exception needs the preceding sentences to resolve its subject.
            start = ends[-1]
            if _CONTINUES.match(tail):
                start = next((n for n in ends if len(opening) - n <= limit), start)
            excerpt = opening[start:].lstrip()
            if (len(excerpt) <= limit and not _CONTINUES.match(opening) and not has_condition(opening[:start])
                    and not _CONTINUES.match(excerpt) and not re.match(r'比如|例如|譬如|举例|它|其|这|那', excerpt)):
                return excerpt
            # Skip an explanation only when the exception explicitly repeats
            # the object of the verdict. Never bridge a pronoun across a gap.
            first = opening[:ends[0]]
            middle = opening[ends[0]:ends[-1]]
            subject = re.fullmatch(r'(?:如果|若|假如)[^。！？!?]+[，,]([一-鿿]{2,})就[^。！？!?]+。', tail)
            if (subject and first.endswith(subject[1] + '。') and len(first + tail) <= limit
                    and not re.search(r'[他她它其]|[这那](?!里)', tail)
                    and not _CONTINUES.match(middle) and not has_condition(middle)):
                return first + tail
    return TOGETHER_NOTICE


def summarize(detail):
    from advisory import model_json
    opening = decision_paragraph(detail)
    # A valid model excerpt must include the entire opening, so it cannot shorten this case.
    if len(opening) > SHORT_LIMIT:
        return checked_excerpt(opening)
    if opening.endswith(("。", "！", "？", ".", "!", "?")):
        return opening
    try:
        summary = model_json(SUMMARY, {'detail': detail}, 'summary').get('summary')
    except Fault as error:
        if not error.code.startswith('model_'):
            raise
        summary = None

    # Never publish a second model's free paraphrase. The decision paragraph
    # is indivisible, even when the first sentence alone reads like an answer.
    text = _plain(detail)
    if isinstance(summary, str):
        short = _plain(summary)
        if (0 < len(short) <= SHORT_LIMIT and short.startswith(opening)
                and text.startswith(short) and not _CONTINUES.match(text[len(short):])
                and (short == opening or short.endswith(('。', '！', '？', '.', '!', '?')))):
            return short
    return opening


def reviewed_answer(result, rules, question):
    from advisory import CitedProse
    from streaming import plain_text
    detail = result.get('detail')
    if isinstance(detail, str):
        detail = plain_text(detail)
    if not isinstance(detail, str) or not detail.strip():
        raise Fault(502, 'model_response', '未收到完整的风水分析，请重试。')
    # A model-selected ID alone cannot justify a book. Use the shared quotation
    # verifier and render only the local text, never a provider-supplied source card.
    reader = CitedProse(rules, rules, {}, None, question)
    for row in rules.values():
        if 'quote' in row:
            quote = row['quote']
            detail = detail.replace(f'“{quote}。”', f'“{quote}”。')
    reader.feed(detail)
    verified = reader.finish()
    quotes = {rules[i]['book']: rules[i]['quote'] for i in reader.verified_ids}
    # Check titles after the verifier has consumed whole quotations, including
    # multi-sentence strings. A fragment of a rejected quote must never leak out.
    sentences = re.split(r'(?<=[。！？!?\n])', verified)
    detail = ''.join(s for s in sentences if all(
        name in quotes and quotes[name] in s for name in re.findall(r'《([^》]+)》', s)
    )).strip() or reader.missing
    detail = detail.replace('；', '。')
    ids = result.get('source_ids')
    selected = {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set()
    citations = []
    for key, row in rules.items():
        if 'quote' in row:
            if key in reader.verified_ids and row['quote'] in detail:
                citations.append(dict(source_kind='classic', book=row['book'], chapter=row['chapter'], quote=row['quote']))
        elif key in selected or re.search(RULES[key][0], detail):
            citations.append(dict(source_kind='rule', book=OWN, chapter=row['chapter']))
    if not citations:
        citations.append(dict(source_kind='rule', book=OWN, chapter=RULES['scene'][1]))
    citations.sort(key=lambda ref: ref['source_kind'] != 'classic')
    return detail, citations


def answer(question, memory, *, image=None, on_progress=None):
    from advisory import dedupe, model_json
    recent = [{'role': r['role'], 'content': r['content'][-800:]} for r in current_thread(memory)[-6:]]
    rules = matched_rules(question, recent, bool(image))
    payload = {'question': question, 'current_thread': recent, 'rules': rules}
    if image:
        payload['image_jpeg'] = image
    passages = dedupe(row for row in rules.values() if 'quote' in row)
    if on_progress:
        if passages:
            on_progress('reading', passages)
        else:
            on_progress('composing')
    result = model_json(DETAIL, payload, 'answer')
    detail, citations = reviewed_answer(result, rules, question)
    if on_progress and passages:
        on_progress('composing')
    return summarize(detail), citations, detail
