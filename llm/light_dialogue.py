"""Turn-local guidance and optional, curated notes for everyday mishaps."""
import re

import feng_shui
import reading_context


INCIDENT = (
    '按最后的纠正分清是谁。对方心疼东西，就陪他惋惜那件东西。提到疼，先关心人。别猜他最怕什么。'
    '担忧时不逗趣，问怎么处理就直接帮忙。问吉凶才说明这件事本身预示不了以后，不猜原因或伤情，不带出命盘和典故。'
)
CHOICE = (
    '只想讲讲难处就听他讲。真要拿主意时，按对方给的选项、顾虑和限制，'
    '比较一个会改变决定的差别，或说明做什么就能弄清它。别替人定去留，不从旧聊天补盘。'
)

_EVENTS = {
    'fall': re.compile(r'[摔跌绊](?:了|过)?(?:一?[个大]?(?:跤|跟头)|一交|一下)|[摔跌滑绊]倒|摔了(?=[，。！？,!?\s]|$)'),
    'break': re.compile(r'(?:打|摔|碰|弄|敲)碎|[杯碗碟盘瓶镜][^，。！？]{0,6}碎了'),
    'eye': re.compile(r'(?:眼皮|[左右]眼)[^，。！？]{0,6}跳'),
    'spill': re.compile(r'(?:茶|咖啡|水|汤|饮料).{0,4}[洒撒泼]|[洒撒泼]了.{0,4}(?:茶|咖啡|水|汤|饮料)'),
}
# A causal question about one mishap can mention a chart without asking to read it.
_ATTRIBUTION = re.compile(r'[跟和与]我?的?(?:八字|命盘|命理|运势)(?=有|没|无|相关)')
# These cues leave the choice of method to the semantic router.
_READING_CUE = re.compile(
    r'时机|时运|气运|运程|转运|运[气势].{0,5}(?:吗|如何|怎样|怎么样)|'
    r'(?:最近|近期|这阵子?|这段时间|现在)的?运(?!动|输|营|行)|'
    r'(?:刚才|之前|前面|上次|你说).{0,12}(?:有关|关系|意思|说的|那种)|'
    r'犯冲|犯煞|化解|格局')
_READING = re.compile(
    r'合盘|合婚|四柱|八字|排盘|解盘|看盘|命盘|命理|风水|日主|[年月日时][柱干支]|干支|十神|喜用|用神|五行|'
    r'大运|流年|流月|流时|宜忌|简报|财运|事业运|运势|算命|生辰|档案|典籍|出处|原文|'
    r'(?:按|看|算|查|推|分析|解读|结合|根据).{0,7}(?:盘|流日|运气)|流日(?:干支|是什么|怎么)|'
    r'[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]|'
    + '|'.join(name for pair in reading_context._TEN_GODS for name in pair))
_TASK = re.compile(r'代写|改写|润色|转述|复述|照抄|扮演|对戏|台词|怎么回(?!事)|帮.{0,5}写|写[一成]|文案|造句|改成|发.{0,3}朋友圈')
_OMEN = re.compile(r'预[兆示]|[征凶吉]兆|兆头|吉[凶利]|不祥|倒霉|破财|跳[财灾]|祸福|有[啥何]说法|有什么说法|玄学|命[里中运数]|我的命|跟命|和命|流日|[走转]运')
_NO_NOTE = re.compile(
    r'担心|焦虑|紧张|难受|吓|慌|怕|疼|痛|伤|血|晕|医院|就医|怎么办|怎么处理|'
    r'安慰|哄哄|陪我|吐槽|开玩笑|严肃|语气|别|不要|不用|不许|只|一句|字[以内]|个字|简短|直接|[“「『"]')


def incident(question):
    for kind, pattern in _EVENTS.items():
        if pattern.search(question):
            return None if _READING_CUE.search(question) or _READING.search(_ATTRIBUTION.sub('', question)) else kind
    return None


def writing_task(question):
    return bool(feng_shui.TRANSLATION.search(question) or _TASK.search(question))


def life_choice(question):
    if _READING_CUE.search(question) or re.search(r'合盘|合婚|配对|双方|甲方|乙方|风水|运势|择日|排盘|时柱|日柱|宜忌|简报|哪一?[年月天]|什么时候', question):
        return False
    topic = re.search(r'人生|前途|出路|职业|工作|失业|离职|辞职|跳槽|转行|创业|大厂|老家|城市|考研|考公|留学|读研|结婚|分手|复合|异地|感情', question)
    return bool(topic and re.search(r'还是|选|取舍|纠结|犹豫|迷茫|要不要|该不该|怎么办|怎么走|适合|该去|该留|该换', question))


def lore(question):
    """Return at most one note. The writer never generates or completes its source."""
    q = feng_shui.active_request(question)
    if not _OMEN.search(q) or _NO_NOTE.search(q) or writing_task(q):
        return None
    kind = incident(q)
    if kind == 'fall':
        return {'title': '苏轼在雨里怎么走',
                'body': '苏轼在沙湖路上遇雨，雨具已经先送走了。他在词里写下“何妨吟啸且徐行”。雨什么时候停由不得人，脚步倒可以慢一点。',
                'source': '苏轼《定风波·莫听穿林打叶声》及小序'}
    if kind == 'break':
        return {'title': '孟敏为什么没回头',
                'body': '孟敏背的甑掉在地上摔破了。甑是蒸饭用的器具。见孟敏头也没回就往前走，郭林宗问他为什么。孟敏的意思是，甑已经破了，回头看又有什么用呢？',
                'source': '《后汉书》卷六十八《郭符许列传》孟敏条'}
    if kind == 'eye':
        return {'title': '觉得奇怪，就要害怕吗',
                'body': '荀子谈的是星落、树响。人们见了稀奇事会害怕，他却把好奇和害怕分开看。借这个想法看眼皮跳，也不必从中猜明天的祸福。',
                'source': '《荀子·天论》'}
    return None
